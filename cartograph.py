#!/usr/bin/env python3
"""Analyze local Git commits into an evidence-linked JSON change model."""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

DEFAULT_GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
PR_URL_RE = re.compile(r"^https?://github\.com/[^/]+/[^/]+/pull/\d+(?:/.*)?$")


LOCKFILE_NAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "uv.lock",
    "Cargo.lock",
    "poetry.lock",
    "composer.lock",
    "Gemfile.lock",
}
MAX_HUNK_LINES = 80
MAX_TOTAL_DIFF_LINES = 1200


class AnalysisError(Exception):
    pass


def git(root, *args):
    result = subprocess.run(["git", "-C", root, *args], text=True, capture_output=True)
    if result.returncode:
        raise AnalysisError(result.stderr.strip() or "Git command failed")
    return result.stdout


def resolve(root, ref):
    try:
        return git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    except AnalysisError:
        raise AnalysisError(f"Cannot resolve commit reference '{ref}'. Check the SHA/range and that the commit exists in this repository.")


def _is_lockfile(path):
    return os.path.basename(path) in LOCKFILE_NAMES


def prepare_evidence(evidence):
    """Filter noisy lockfiles (when code changes exist) and cap huge hunk bodies while preserving headers."""
    non_lock = [item for item in evidence if not _is_lockfile(item["file"])]
    selected = non_lock if any(item["hunks"] for item in non_lock) else evidence
    remaining_budget = MAX_TOTAL_DIFF_LINES
    prepared = []
    for item in selected:
        hunks = []
        for hunk in item["hunks"]:
            lines = hunk["diff"]
            cap = min(MAX_HUNK_LINES, max(10, remaining_budget)) if remaining_budget > 0 else 0
            if cap <= 0:
                trimmed = ["... (diff omitted due to size limit)"]
            elif len(lines) > cap:
                trimmed = lines[:cap] + [f"... ({len(lines) - cap} lines truncated)"]
            else:
                trimmed = lines
            remaining_budget = max(0, remaining_budget - len(trimmed))
            hunks.append({"header": hunk["header"], "diff": trimmed})
        if hunks:
            prepared.append({"file": item["file"], "hunks": hunks})
    return prepared


def _strip_code_fences(text):
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return cleaned


def _parse_json_lenient(text):
    cleaned = _strip_code_fences(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Remove trailing commas before closing } or ] outside quoted strings.
        fixed = re.sub(r",(\s*[}\]])", r"\1", cleaned)
        return json.loads(fixed)


def _hunk_range_prefix(header):
    match = re.match(r"^(@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@)", str(header or "").strip())
    return match.group(1) if match else ""


def request_model(prompt, evidence):
    cartograph_key = os.environ.get("CARTOGRAPH_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    ai_key = os.environ.get("AI_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    key = cartograph_key or gemini_key or ai_key or openai_key
    if not key:
        raise AnalysisError("Set GEMINI_API_KEY (or CARTOGRAPH_API_KEY / AI_API_KEY / OPENAI_API_KEY) to use the configured AI service.")

    explicit_url = os.environ.get("CARTOGRAPH_API_URL", "").strip()
    explicit_model = os.environ.get("CARTOGRAPH_MODEL", "").strip()
    if explicit_url:
        endpoint = explicit_url
        default_model = DEFAULT_GEMINI_MODEL if "generativelanguage.googleapis.com" in endpoint else DEFAULT_OPENAI_MODEL
        model = explicit_model or default_model
    elif not cartograph_key and not gemini_key and not ai_key and openai_key:
        endpoint = DEFAULT_OPENAI_API_URL
        model = explicit_model or DEFAULT_OPENAI_MODEL
    else:
        endpoint = DEFAULT_GEMINI_API_URL
        model = explicit_model or DEFAULT_GEMINI_MODEL

    body = {"model": model, "response_format": {"type": "json_object"}, "messages": [
        {"role": "system", "content": "Create an evidence-grounded change model. Return JSON with title (concise 5-12 word descriptive title of what the change does) and groups: array of objects containing intent, purpose, likely_impact, claims (array of objects with claim and evidence (array of objects with file and hunk)). For hunk use the exact provided hunk header. Cite only files and hunk headers present in the evidence. Group related changes by intent."},
        {"role": "user", "content": prompt + "\nEvidence:\n" + json.dumps(evidence)}]}
    request = urllib.request.Request(endpoint, data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            content = json.loads(response.read())["choices"][0]["message"]["content"]
            parsed = _parse_json_lenient(content)
            if isinstance(parsed, list):
                parsed = {"groups": parsed}
            if not isinstance(parsed, dict):
                raise AnalysisError("AI returned a non-object JSON payload.")
            return parsed
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace").strip().replace(key, "[REDACTED]")
        except OSError:
            detail = ""
        suffix = f": {detail[:240]}" if detail else ""
        raise AnalysisError(f"AI request failed with HTTP {exc.code}{suffix}")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, IndexError) as exc:
        raise AnalysisError(f"AI request failed or returned invalid JSON: {exc}")


def _extract_diff_path(diff_header_line):
    rest = diff_header_line[len("diff --git "):]
    if " b/" in rest:
        return rest.split(" b/", 1)[1].strip('"')
    return rest.strip()


def parse_diff_evidence(diff, changed_paths=None):
    path_iter = iter(path for path in changed_paths if path) if changed_paths is not None else None
    evidence = []
    current = None
    hunk = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            file = next(path_iter) if path_iter is not None else _extract_diff_path(line)
            current = {"file": file, "hunks": []}
            evidence.append(current)
            hunk = None
        elif current is not None and path_iter is None and line.startswith("+++ b/"):
            current["file"] = line[len("+++ b/"):]
        elif current is not None and line.startswith("@@"):
            hunk = {"header": line, "diff": []}
            current["hunks"].append(hunk)
        elif hunk is not None and (line.startswith(("+", "-", " ")) or line.startswith("\\")):
            hunk["diff"].append(line)
    return evidence


def _hunk_start_line(header):
    match = re.match(r"^@@ -(\d+)", str(header or "").strip())
    return int(match.group(1)) if match else None


def _validate_and_normalize_refs(model, prompt_evidence):
    if not isinstance(model, dict) or not isinstance(model.get("groups"), list):
        raise AnalysisError("AI response did not contain a valid 'groups' list.")
    valid_refs = {(item["file"], hunk["header"]) for item in prompt_evidence for hunk in item["hunks"]}
    prefix_map = {}
    file_hunks = {}
    for item in prompt_evidence:
        headers = [hunk["header"] for hunk in item["hunks"]]
        file_hunks[item["file"]] = headers
        for header in headers:
            prefix = _hunk_range_prefix(header)
            if prefix:
                prefix_map.setdefault((item["file"], prefix), header)

    for group in model.get("groups", []):
        for claim in group.get("claims", []):
            for reference in claim.get("evidence", []):
                file_path = reference.get("file")
                hunk_header = reference.get("hunk")
                if (file_path, hunk_header) in valid_refs:
                    continue
                prefix = _hunk_range_prefix(hunk_header)
                canonical = prefix_map.get((file_path, prefix)) if prefix else None
                if canonical:
                    reference["hunk"] = canonical
                    continue
                candidates = file_hunks.get(file_path)
                start_line = _hunk_start_line(hunk_header)
                if candidates and start_line is not None:
                    best = min(
                        candidates,
                        key=lambda h: abs((_hunk_start_line(h) or 0) - start_line),
                    )
                    best_line = _hunk_start_line(best)
                    if best_line is not None and abs(best_line - start_line) <= 25:
                        reference["hunk"] = best
                        continue
                raise AnalysisError("AI returned an evidence reference that does not match the supplied diff.")


def _compact_hunk_lines(diff_lines, max_lines=18):
    if len(diff_lines) <= max_lines:
        return list(diff_lines)
    # Keep changed lines and immediate context around the first cluster of edits.
    first_change = next((i for i, l in enumerate(diff_lines) if l.startswith(("+", "-"))), 0)
    start = max(0, first_change - 2)
    end = min(len(diff_lines), start + max_lines)
    return list(diff_lines[start:end])


def _attach_hunk_diffs(model, evidence):
    lookup = {
        (item["file"], hunk["header"]): hunk["diff"]
        for item in evidence
        for hunk in item["hunks"]
    }
    cited = {}
    for group in model.get("groups", []):
        for claim in group.get("claims", []):
            for ref in claim.get("evidence", []):
                key = (ref.get("file"), ref.get("hunk"))
                if key in lookup and key not in cited:
                    cited[key] = _compact_hunk_lines(lookup[key])
    model["hunk_diffs"] = [
        {"file": file_path, "hunk": hunk_header, "diff": lines}
        for (file_path, hunk_header), lines in cited.items()
    ]


def _analyze_evidence(raw_prompt, evidence, selected, commits):
    prompt_evidence = prepare_evidence(evidence)
    if not prompt_evidence:
        raise AnalysisError("The selected range contains no text diff hunks to analyze.")
    last_error = None
    for attempt in range(2):
        prompt = raw_prompt if attempt == 0 else raw_prompt + "\nIMPORTANT: Return strictly valid JSON and copy exact file paths and exact @@ hunk headers verbatim from Evidence."
        try:
            model = request_model(prompt, prompt_evidence)
            _validate_and_normalize_refs(model, prompt_evidence)
            _attach_hunk_diffs(model, evidence)
            model.update({"selected_range": selected, "commits": commits})
            return model
        except AnalysisError as exc:
            last_error = exc
            msg = str(exc)
            if "Set GEMINI_API_KEY" in msg or "HTTP 40" in msg:
                raise
    raise last_error


def is_pr_url(spec):
    return bool(spec and PR_URL_RE.match(spec.strip()))


def analyze_pr(pr_ref, repo="."):
    """Analyze a GitHub Pull Request (URL or number) using the gh CLI."""
    cwd = None if is_pr_url(str(pr_ref)) else os.path.abspath(repo)
    try:
        view_res = subprocess.run(
            ["gh", "pr", "view", str(pr_ref), "--json", "number,url,title,body,commits"],
            cwd=cwd,
            text=True,
            capture_output=True,
        )
    except FileNotFoundError:
        raise AnalysisError("GitHub CLI ('gh') is required to analyze pull requests directly.")
    if view_res.returncode != 0:
        raise AnalysisError(view_res.stderr.strip() or f"Failed to inspect PR '{pr_ref}' via gh CLI.")
    pr_meta = json.loads(view_res.stdout)
    diff_res = subprocess.run(
        ["gh", "pr", "diff", str(pr_ref)],
        cwd=cwd,
        text=True,
        capture_output=True,
    )
    if diff_res.returncode != 0:
        raise AnalysisError(diff_res.stderr.strip() or f"Failed to fetch PR diff for '{pr_ref}' via gh CLI.")

    pr_commits = pr_meta.get("commits") or []
    commits = [c.get("oid", "") for c in pr_commits if c.get("oid")]
    commit_lines = "\n".join(
        f"{c.get('oid', '')}\n{c.get('messageHeadline', '')}\n{c.get('messageBody', '')}".strip()
        for c in pr_commits
    )
    raw = (
        f"Pull Request #{pr_meta.get('number', pr_ref)}: {pr_meta.get('title', '')}\n"
        f"{(pr_meta.get('body') or '')[:1200]}\n\nCommits:\n{commit_lines}"
    )
    evidence = parse_diff_evidence(diff_res.stdout)
    selected = pr_meta.get("url") or f"PR #{pr_meta.get('number', pr_ref)}"
    model = _analyze_evidence(raw, evidence, selected, commits)
    if pr_meta.get("title"):
        model["title"] = f"PR #{pr_meta.get('number', pr_ref)}: {pr_meta['title']}"
    return model


def analyze(root, spec):
    if is_pr_url(spec):
        return analyze_pr(spec, repo=root)
    root_commit = False
    if "..." in spec:
        parts = spec.split("...")
        if len(parts) != 2 or not all(parts):
            raise AnalysisError("Use a commit SHA, A..B, or A...B range.")
        left, right = map(lambda ref: resolve(root, ref), parts)
        git(root, "merge-base", left, right)
        base, head = (git(root, "merge-base", left, right).strip(), right)
        selected = f"{parts[0]}...{parts[1]}"
    elif ".." in spec:
        parts = spec.split("..")
        if len(parts) != 2 or not all(parts):
            raise AnalysisError("Use a commit SHA, A..B, or A...B range.")
        left, right = map(lambda ref: resolve(root, ref), parts)
        base, head = left, right
        selected = f"{parts[0]}..{parts[1]}"
    else:
        commit = resolve(root, spec)
        parents = git(root, "rev-list", "--parents", "-n", "1", commit).split()
        if len(parents) > 1:
            base, head = parents[1], commit
        else:
            base = subprocess.run(["git", "-C", root, "mktree"], input="", text=True, capture_output=True, check=True).stdout.strip()
            head = commit
            root_commit = True
        selected = spec
    commits = [head] if root_commit else git(root, "rev-list", "--reverse", f"{base}..{head}").split()
    if not commits:
        raise AnalysisError("The selected range contains no commits to analyze.")
    raw = git(root, "show", "-s", "--format=%H%n%s%n%b", head) if root_commit else git(root, "log", "--format=%H%n%s%n%b", f"{base}..{head}")
    diff = git(root, "diff", "--no-ext-diff", "--unified=3", base, head)
    changed_paths = git(root, "diff", "--no-ext-diff", "--name-only", "-z", base, head).split("\0")
    evidence = parse_diff_evidence(diff, changed_paths=changed_paths)
    model = _analyze_evidence("Selected commits:\n" + raw, evidence, selected, commits)
    if not str(model.get("title") or "").strip():
        subject = git(root, "show", "-s", "--format=%s", commits[-1]).strip()
        if subject:
            model["title"] = subject
    return model


def main():
    parser = argparse.ArgumentParser(description="Explain local Git commits or GitHub PRs as evidence-linked JSON")
    parser.add_argument("revision", nargs="?", help="commit SHA, A..B, A...B, or GitHub PR URL")
    parser.add_argument("--pr", help="GitHub PR number or URL (fetched via gh CLI)")
    parser.add_argument("--repo", default=".", help="local Git repository (default: current directory)")
    args = parser.parse_args()
    try:
        if args.pr:
            output = analyze_pr(args.pr, repo=os.path.abspath(args.repo))
        elif args.revision:
            output = analyze(os.path.abspath(args.repo), args.revision)
        else:
            parser.error("revision or --pr is required")
    except AnalysisError as exc:
        print(f"cartograph: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
