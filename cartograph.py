#!/usr/bin/env python3
"""Analyze local Git commits into an evidence-linked JSON change model."""
import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request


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


def request_model(prompt, evidence):
    key = (
        os.environ.get("CARTOGRAPH_API_KEY", "").strip()
        or os.environ.get("AI_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
    )
    if not key:
        raise AnalysisError("Set CARTOGRAPH_API_KEY (or AI_API_KEY / OPENAI_API_KEY) to use the configured AI service.")
    endpoint = os.environ.get("CARTOGRAPH_API_URL", "https://api.openai.com/v1/chat/completions")
    model = os.environ.get("CARTOGRAPH_MODEL", "gpt-4o-mini")
    body = {"model": model, "response_format": {"type": "json_object"}, "messages": [
        {"role": "system", "content": "Create an evidence-grounded change model. Return JSON with groups: array of objects containing intent, purpose, likely_impact, claims (array of objects with claim and evidence (array of objects with file and hunk)). For hunk use the exact provided hunk header. Cite only files and hunk headers present in the evidence. Group related changes by intent."},
        {"role": "user", "content": prompt + "\nEvidence:\n" + json.dumps(evidence)}]}
    request = urllib.request.Request(endpoint, data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(json.loads(response.read())["choices"][0]["message"]["content"])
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


def analyze(root, spec):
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
    changed_paths = iter(path for path in changed_paths if path)
    evidence = []
    current = None
    hunk = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            file = next(changed_paths)
            current = {"file": file, "hunks": []}
            evidence.append(current)
            hunk = None
        elif current is not None and line.startswith("@@"):
            hunk = {"header": line, "diff": []}
            current["hunks"].append(hunk)
        elif hunk is not None and (line.startswith(("+", "-", " ")) or line.startswith("\\")):
            hunk["diff"].append(line)
    prompt_evidence = prepare_evidence(evidence)
    if not prompt_evidence:
        raise AnalysisError("The selected range contains no text diff hunks to analyze.")
    try:
        model = request_model("Selected commits:\n" + raw, prompt_evidence)
    except AnalysisError:
        raise
    valid_refs = {(item["file"], hunk["header"]) for item in prompt_evidence for hunk in item["hunks"]}
    for group in model.get("groups", []):
        for claim in group.get("claims", []):
            for reference in claim.get("evidence", []):
                if (reference.get("file"), reference.get("hunk")) not in valid_refs:
                    raise AnalysisError("AI returned an evidence reference that does not match the supplied diff.")
    model.update({"selected_range": selected, "commits": commits})
    return model


def main():
    parser = argparse.ArgumentParser(description="Explain local Git commit changes as evidence-linked JSON")
    parser.add_argument("revision", help="commit SHA, A..B, or A...B")
    parser.add_argument("--repo", default=".", help="local Git repository (default: current directory)")
    args = parser.parse_args()
    try:
        output = analyze(os.path.abspath(args.repo), args.revision)
    except AnalysisError as exc:
        print(f"cartograph: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
