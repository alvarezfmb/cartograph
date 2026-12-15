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
                    ev_obj = {"id": ev_id, "file": file_path, "hunk": hunk}
                    all_evidence.append(ev_obj)
                    group_evidence.append(ev_obj)
                else:
                    ev_id = seen_refs[key]
                    if all(item["id"] != ev_id for item in group_evidence):
                        group_evidence.append({"id": ev_id, "file": file_path, "hunk": hunk})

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


def render_storyboard_to_video(
    storyboard_data: dict[str, Any],
    output_path: str | Path,
    title: str = "Repository Change Walkthrough",
    tts_settings: TTSSettings | None = None,
    synthesizer: Callable[[str, str | Path, TTSSettings], Path] = synthesize_speech,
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
        opening_rel, opening_frames = _synthesize_and_time(
            storyboard_data["opening_summary"],
            (run_audio_rel / "opening.mp3").as_posix(),
            public_audio_dir,
            settings,
            synthesizer,
        )

        rendered_sections: list[dict[str, Any]] = []
        for sec_idx, section in enumerate(storyboard_data["sections"]):
            rendered_scenes: list[dict[str, Any]] = []
            for scene_idx, scene in enumerate(section["scenes"]):
                rel_path = (run_audio_rel / f"s{sec_idx}_c{scene_idx}.mp3").as_posix()
                audio_rel, frames = _synthesize_and_time(
                    scene["narration"],
                    rel_path,
                    public_audio_dir,
                    settings,
                    synthesizer,
                )
                rendered_scenes.append({
                    "layer": scene["layer"],
                    "visual": scene["visual"],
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

        props = {
            "title": title,
            "opening": {
                "summary": storyboard_data["opening_summary"],
                "audioFile": opening_rel,
                "durationInFrames": opening_frames,
                "subtitles": build_subtitle_cues(storyboard_data["opening_summary"], opening_frames),
            },
            "sections": rendered_sections,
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
    revision: str,
    repo: str = ".",
    output_path: str | Path = DEFAULT_OUTPUT,
) -> Path:
    """Analyze Git commits, generate storyboard, synthesize TTS, and render video."""
    # Validate TTS configuration upfront before running AI analysis.
    tts_settings = TTSSettings.from_env()
    ai_settings = storyboard.AISettings.from_env()

    raw_model = cartograph.analyze(os.path.abspath(repo), revision)
    change_model = adapt_change_model(raw_model)
    storyboard_data = storyboard.create_storyboard(change_model, settings=ai_settings)
    title = f"Changes: {raw_model.get('selected_range', revision)}"
    return render_storyboard_to_video(
        storyboard_data,
        output_path=output_path,
        title=title,
        tts_settings=tts_settings,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a narrated, subtitled change video from a Git revision or storyboard JSON."
    )
    parser.add_argument("revision", nargs="?", help="commit SHA, A..B, or A...B")
    parser.add_argument("--repo", default=".", help="local Git repository (default: current directory)")
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"output MP4 path (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--storyboard",
        help="path to a pre-generated storyboard JSON file (skips Git/AI analysis)",
    )
    parser.add_argument(
        "--change-model",
        help="optional change model JSON path to validate against when using --storyboard",
    )
    args = parser.parse_args(argv)

    try:
        if args.storyboard:
            tts_settings = TTSSettings.from_env()
            sb_data = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
            if args.change_model:
                cm_data = json.loads(Path(args.change_model).read_text(encoding="utf-8"))
                storyboard.validate_storyboard(sb_data, cm_data)
            out = render_storyboard_to_video(
                sb_data,
                output_path=args.output,
                tts_settings=tts_settings,
            )
        else:
            if not args.revision:
                parser.error("revision is required unless --storyboard is provided")
            out = run_end_to_end(args.revision, repo=args.repo, output_path=args.output)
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
