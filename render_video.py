#!/usr/bin/env python3
"""End-to-end local CLI to turn Git changes or storyboards into narrated, subtitled MP4 videos."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import cartograph
import storyboard
from tts import TTSError, TTSSettings, probe_audio_duration, synthesize_speech

FPS = 30
SCENE_PADDING_SECONDS = 0.35
DEFAULT_OUTPUT = "out/cartograph-video.mp4"
REPO_ROOT = Path(__file__).resolve().parent
RENDERER_DIR = REPO_ROOT / "renderer"


class VideoRenderError(RuntimeError):
    """Raised when analysis, storyboard generation, TTS, or Remotion rendering fails."""


def adapt_change_model(raw_model: dict[str, Any]) -> dict[str, Any]:
    """Convert cartograph.py output into the schema expected by storyboard.py."""
    if "intent_groups" in raw_model:
        return raw_model

    groups = raw_model.get("groups")
    if not isinstance(groups, list) or not groups:
        raise VideoRenderError("Change analysis produced no intent groups to narrate.")

    hunk_diff_lookup: dict[tuple[str, str], list[str]] = {}
    for item in raw_model.get("hunk_diffs", []):
        if isinstance(item, dict) and item.get("file") and item.get("hunk"):
            hunk_diff_lookup[(str(item["file"]), str(item["hunk"]))] = list(item.get("diff") or [])

    intent_groups: list[dict[str, Any]] = []
    all_evidence: list[dict[str, Any]] = []
    seen_refs: dict[tuple[str, str], str] = {}

    for group_index, group in enumerate(groups, start=1):
        group_evidence: list[dict[str, Any]] = []
        for claim in group.get("claims", []):
            for ref in claim.get("evidence", []):
                file_path = str(ref.get("file", ""))
                hunk = str(ref.get("hunk", ""))
                key = (file_path, hunk)
                if key not in seen_refs:
                    ev_id = f"e{len(seen_refs) + 1}"
                    seen_refs[key] = ev_id
                    ev_obj: dict[str, Any] = {"id": ev_id, "file": file_path, "hunk": hunk}
                    if key in hunk_diff_lookup:
                        ev_obj["diff"] = hunk_diff_lookup[key]
                    all_evidence.append(ev_obj)
                    group_evidence.append(ev_obj)
                else:
                    ev_id = seen_refs[key]
                    if all(item["id"] != ev_id for item in group_evidence):
                        dup_obj: dict[str, Any] = {"id": ev_id, "file": file_path, "hunk": hunk}
                        if key in hunk_diff_lookup:
                            dup_obj["diff"] = hunk_diff_lookup[key]
                        group_evidence.append(dup_obj)

        intent_groups.append({
            "id": f"g{group_index}",
            "intent": group.get("intent", ""),
            "purpose": group.get("purpose", ""),
            "likely_impact": group.get("likely_impact", ""),
            "claims": group.get("claims", []),
            "evidence": group_evidence,
        })

    return {
        "selected_range": raw_model.get("selected_range", ""),
        "commits": raw_model.get("commits", []),
        "intent_groups": intent_groups,
        "evidence": all_evidence,
    }


def _split_subtitle_chunks(text: str, max_words: int = 12) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    chunks: list[str] = []
    for sentence in sentences:
        words = sentence.split()
        if len(words) <= max_words:
            chunks.append(sentence)
        else:
            for i in range(0, len(words), max_words):
                chunks.append(" ".join(words[i : i + max_words]))
    return chunks or [text.strip()]


def build_subtitle_cues(text: str, duration_frames: int) -> list[dict[str, Any]]:
    """Split narration text into proportional frame-timed subtitle cues."""
    chunks = _split_subtitle_chunks(text)
    total_chars = sum(max(1, len(c)) for c in chunks)
    cues: list[dict[str, Any]] = []
    cursor = 0
    for idx, chunk in enumerate(chunks):
        if idx == len(chunks) - 1:
            end_frame = duration_frames
        else:
            span = max(1, round((len(chunk) / total_chars) * duration_frames))
            end_frame = min(duration_frames - (len(chunks) - idx - 1), cursor + span)
        cues.append({
            "startFrame": cursor,
            "endFrame": max(cursor + 1, end_frame),
            "text": chunk,
        })
        cursor = max(cursor + 1, end_frame)
    return cues


def _seconds_to_frames(seconds: float) -> int:
    return max(FPS, math.ceil((seconds + SCENE_PADDING_SECONDS) * FPS))


def _synthesize_and_time(
    text: str,
    rel_audio_path: str,
    audio_root: Path,
    tts_settings: TTSSettings,
    synthesizer: Callable[[str, str | Path, TTSSettings], Path],
) -> tuple[str, int]:
    dest = audio_root / rel_audio_path
    synthesizer(text, dest, tts_settings)
    duration_sec = probe_audio_duration(dest)
    return rel_audio_path, _seconds_to_frames(duration_sec)


def extract_evidence_map(change_model: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build an id -> {file, hunk, diff?} lookup map from a change model."""
    mapping: dict[str, dict[str, Any]] = {}
    for item in change_model.get("evidence", []):
        if isinstance(item, dict) and item.get("id") is not None:
            entry: dict[str, Any] = {
                "file": str(item.get("file", "")),
                "hunk": str(item.get("hunk", "")),
            }
            if isinstance(item.get("diff"), list):
                entry["diff"] = list(item["diff"])
            mapping[str(item["id"])] = entry
    for group in change_model.get("intent_groups", []):
        if isinstance(group, dict):
            for item in group.get("evidence", []):
                if isinstance(item, dict) and item.get("id") is not None:
                    entry = {
                        "file": str(item.get("file", "")),
                        "hunk": str(item.get("hunk", "")),
                    }
                    if isinstance(item.get("diff"), list):
                        entry["diff"] = list(item["diff"])
                    mapping.setdefault(str(item["id"]), entry)
    return mapping


def _build_code_block(
    visual: dict[str, Any],
    evidence_ids: list[str],
    evidence_map: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    target_file = str(visual.get("file") or "").strip()
    candidates = [evidence_map[eid] for eid in evidence_ids if eid in evidence_map and evidence_map[eid].get("diff")]
    if target_file and candidates:
        matching = [c for c in candidates if c.get("file") == target_file or Path(c.get("file", "")).name == Path(target_file).name]
        if matching:
            candidates = matching

    raw_highlights = visual.get("highlight")
    if isinstance(raw_highlights, str):
        highlight_terms = [raw_highlights.strip()] if raw_highlights.strip() else []
    elif isinstance(raw_highlights, list):
        highlight_terms = [str(x).strip() for x in raw_highlights if str(x).strip()]
    else:
        highlight_terms = []

    if candidates:
        chosen = candidates[0]
        raw_lines = [str(l) for l in chosen["diff"]]
        file_label = str(chosen.get("file", target_file))
        hunk_label = str(chosen.get("hunk", ""))
    elif isinstance(visual.get("snippet"), str) and visual["snippet"].strip():
        raw_lines = visual["snippet"].splitlines()
        file_label = target_file or "code"
        hunk_label = ""
    else:
        return None

    parsed: list[dict[str, Any]] = []
    for line in raw_lines:
        if line.startswith("+"):
            kind = "add"
        elif line.startswith("-"):
            kind = "remove"
        else:
            kind = "context"
        lower = line.lower()
        is_hl = any(term.lower() in lower for term in highlight_terms) if highlight_terms else False
        parsed.append({"text": line, "kind": kind, "highlight": is_hl})

    if not any(item["highlight"] for item in parsed):
        for item in parsed:
            if item["kind"] in ("add", "remove"):
                item["highlight"] = True

    max_visible = 12
    if len(parsed) > max_visible:
        first_hl = next((i for i, item in enumerate(parsed) if item["highlight"]), 0)
        start = max(0, first_hl - 2)
        end = min(len(parsed), start + max_visible)
        if end - start < max_visible:
            start = max(0, end - max_visible)
        parsed = parsed[start:end]

    return {"file": file_label, "hunk": hunk_label, "lines": parsed}


def _enrich_visual(
    visual: dict[str, Any],
    evidence_ids: list[str],
    evidence_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    enriched = dict(visual)
    if enriched.get("type") == "code" and not enriched.get("codeBlock"):
        code_block = _build_code_block(enriched, evidence_ids, evidence_map)
        if code_block:
            enriched["codeBlock"] = code_block
    if enriched.get("type") == "semantic_map" and not enriched.get("center"):
        names: list[str] = []
        for eid in evidence_ids:
            f = evidence_map.get(eid, {}).get("file", "")
            base = Path(f).name if f else ""
            if base and base not in names:
                names.append(base)
        if names:
            enriched["center"] = " & ".join(names[:2]) if len(names) <= 2 else f"{names[0]} (+{len(names) - 1})"
    return enriched


def render_storyboard_to_video(
    storyboard_data: dict[str, Any],
    output_path: str | Path,
    title: str = "Repository Change Walkthrough",
    tts_settings: TTSSettings | None = None,
    synthesizer: Callable[[str, str | Path, TTSSettings], Path] = synthesize_speech,
    evidence_map: dict[str, dict[str, Any]] | None = None,
) -> Path:
    """Synthesize narration, generate subtitle timings, and render MP4 via Remotion."""
    if not (RENDERER_DIR / "node_modules").is_dir():
        raise VideoRenderError(
            f"Remotion dependencies are not installed in {RENDERER_DIR}. "
            "Run 'npm install' inside the renderer/ directory first."
        )

    settings = tts_settings or TTSSettings.from_env()
    run_id = uuid.uuid4().hex[:10]
    public_audio_dir = RENDERER_DIR / "public"
    run_audio_rel = Path("audio") / run_id
    run_audio_dir = public_audio_dir / run_audio_rel
    run_audio_dir.mkdir(parents=True, exist_ok=True)

    output_file = Path(output_path).resolve()
    output_file.parent.mkdir(parents=True, exist_ok=True)

    try:
        audio_ext = "wav" if settings.is_gemini else "mp3"
        tasks: list[tuple[str, str]] = [
            (storyboard_data["opening_summary"], (run_audio_rel / f"opening.{audio_ext}").as_posix()),
        ]
        for sec_idx, section in enumerate(storyboard_data["sections"]):
            for scene_idx, scene in enumerate(section["scenes"]):
                tasks.append((
                    scene["narration"],
                    (run_audio_rel / f"s{sec_idx}_c{scene_idx}.{audio_ext}").as_posix(),
                ))

        worker_cap = 2 if settings.is_gemini else 4
        with ThreadPoolExecutor(max_workers=min(worker_cap, len(tasks))) as pool:
            futures = [
                pool.submit(_synthesize_and_time, text, rel_path, public_audio_dir, settings, synthesizer)
                for text, rel_path in tasks
            ]
            results = [fut.result() for fut in futures]

        opening_rel, opening_frames = results[0]
        scene_results = iter(results[1:])

        ev_lookup = evidence_map or {}
        rendered_sections: list[dict[str, Any]] = []
        for section in storyboard_data["sections"]:
            rendered_scenes: list[dict[str, Any]] = []
            for scene in section["scenes"]:
                audio_rel, frames = next(scene_results)
                rendered_scenes.append({
                    "layer": scene["layer"],
                    "visual": _enrich_visual(scene["visual"], scene["evidence_ids"], ev_lookup),
                    "narration": scene["narration"],
                    "evidence_ids": scene["evidence_ids"],
                    "audioFile": audio_rel,
                    "durationInFrames": frames,
                    "subtitles": build_subtitle_cues(scene["narration"], frames),
                })
            rendered_sections.append({
                "relevance": section["relevance"],
                "scenes": rendered_scenes,
            })

        slim_evidence_map = {
            eid: {"file": info.get("file", ""), "hunk": info.get("hunk", "")}
            for eid, info in ev_lookup.items()
        }
        props = {
            "title": title,
            "opening": {
                "summary": storyboard_data["opening_summary"],
                "audioFile": opening_rel,
                "durationInFrames": opening_frames,
                "subtitles": build_subtitle_cues(storyboard_data["opening_summary"], opening_frames),
            },
            "sections": rendered_sections,
            "evidenceMap": slim_evidence_map,
        }

        with tempfile.TemporaryDirectory() as tmp_dir:
            props_path = Path(tmp_dir) / "props.json"
            props_path.write_text(json.dumps(props), encoding="utf-8")

            cmd = [
                "npx",
                "remotion",
                "render",
                "src/index.ts",
                "ChangeVideo",
                str(output_file),
                f"--props={props_path}",
            ]
            result = subprocess.run(
                cmd,
                cwd=str(RENDERER_DIR),
                text=True,
                capture_output=True,
            )
            if result.returncode != 0:
                stderr = (result.stderr or result.stdout or "").strip()
                raise VideoRenderError(f"Remotion render failed: {stderr[-800:]}")
    finally:
        shutil.rmtree(run_audio_dir, ignore_errors=True)

    if not output_file.is_file() or output_file.stat().st_size == 0:
        raise VideoRenderError(f"Renderer did not produce output video at {output_file}")
    return output_file


def run_end_to_end(
    revision: str | None = None,
    repo: str = ".",
    output_path: str | Path = DEFAULT_OUTPUT,
    save_storyboard_path: str | Path | None = None,
    pr: str | None = None,
    title: str | None = None,
) -> Path:
    """Analyze Git commits or a GitHub PR, generate storyboard, synthesize TTS, and render video."""
    # Validate TTS and AI configuration upfront before running expensive steps.
    tts_settings = TTSSettings.from_env()
    ai_settings = storyboard.AISettings.from_env()

    if pr:
        raw_model = cartograph.analyze_pr(pr, repo=os.path.abspath(repo))
    elif revision:
        raw_model = cartograph.analyze(os.path.abspath(repo), revision)
    else:
        raise ValueError("Provide a Git revision/PR URL or --pr.")

    change_model = adapt_change_model(raw_model)
    storyboard_data = storyboard.create_storyboard(change_model, settings=ai_settings)
    if save_storyboard_path:
        dest = Path(save_storyboard_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(storyboard_data, indent=2), encoding="utf-8")
    first_intent = str((raw_model.get("groups") or [{}])[0].get("intent") or "").strip()
    target_label = raw_model.get("selected_range") or pr or revision or "Changes"
    resolved_title = (
        (title or "").strip()
        or str(raw_model.get("title") or "").strip()
        or first_intent
        or f"Changes: {target_label}"
    )
    return render_storyboard_to_video(
        storyboard_data,
        output_path=output_path,
        title=resolved_title,
        tts_settings=tts_settings,
        evidence_map=extract_evidence_map(change_model),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a narrated, subtitled change video from a Git revision, GitHub PR, or storyboard JSON."
    )
    parser.add_argument("revision", nargs="?", help="commit SHA, A..B, A...B, or GitHub PR URL")
    parser.add_argument("--pr", help="GitHub PR number or URL (fetched via gh CLI)")
    parser.add_argument("--repo", default=".", help="local Git repository (default: current directory)")
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"output MP4 path (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--title",
        help="override the video opening title",
    )
    parser.add_argument(
        "--storyboard",
        help="path to a pre-generated storyboard JSON file (skips Git/AI analysis)",
    )
    parser.add_argument(
        "--change-model",
        help="optional change model JSON path to validate against when using --storyboard",
    )
    parser.add_argument(
        "--save-storyboard",
        help="optional path to save the generated storyboard JSON for reuse with --storyboard",
    )
    args = parser.parse_args(argv)

    try:
        if args.storyboard:
            tts_settings = TTSSettings.from_env()
            sb_data = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
            evidence_map: dict[str, dict[str, Any]] | None = None
            if args.change_model:
                cm_data = json.loads(Path(args.change_model).read_text(encoding="utf-8"))
                storyboard.validate_storyboard(sb_data, cm_data)
                evidence_map = extract_evidence_map(cm_data)
            out = render_storyboard_to_video(
                sb_data,
                output_path=args.output,
                title=args.title or sb_data.get("title") or "Repository Change Walkthrough",
                tts_settings=tts_settings,
                evidence_map=evidence_map,
            )
        else:
            if not args.revision and not args.pr:
                parser.error("revision or --pr is required unless --storyboard is provided")
            out = run_end_to_end(
                revision=args.revision,
                repo=args.repo,
                output_path=args.output,
                save_storyboard_path=args.save_storyboard,
                pr=args.pr,
                title=args.title,
            )
    except (
        TTSError,
        VideoRenderError,
        cartograph.AnalysisError,
        storyboard.StoryboardValidationError,
        ValueError,
        RuntimeError,
        OSError,
    ) as exc:
        print(f"render_video: {exc}", file=sys.stderr)
        return 2

    print(str(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
