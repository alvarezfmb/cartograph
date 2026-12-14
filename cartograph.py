#!/usr/bin/env python3
"""Analyze local Git commits into an evidence-linked JSON change model."""
import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request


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


def request_model(prompt, evidence):
    key = os.environ.get("CARTOGRAPH_API_KEY")
    if not key:
        raise AnalysisError("Set CARTOGRAPH_API_KEY to use the configured AI service.")
    endpoint = os.environ.get("CARTOGRAPH_API_URL", "https://api.openai.com/v1/chat/completions")
    model = os.environ.get("CARTOGRAPH_MODEL", "gpt-4o-mini")
    body = {"model": model, "response_format": {"type": "json_object"}, "messages": [
        {"role": "system", "content": "Create an evidence-grounded change model. Return JSON with groups: array of objects containing intent, purpose, likely_impact, claims (array of objects with claim and evidence (array of objects with file and hunk)). For hunk use the exact provided hunk header. Cite only files and hunk headers present in the evidence. Group related changes by intent."},
        {"role": "user", "content": prompt + "\nEvidence:\n" + json.dumps(evidence)}]}
    request = urllib.request.Request(endpoint, data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(json.loads(response.read())["choices"][0]["message"]["content"])
    except (urllib.error.URLError, KeyError, ValueError, IndexError) as exc:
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
    try:
        model = request_model("Selected commits:\n" + raw, evidence)
    except AnalysisError:
        raise
    valid_refs = {(item["file"], hunk["header"]) for item in evidence for hunk in item["hunks"]}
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
