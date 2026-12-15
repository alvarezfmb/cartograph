import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
import io

from render_video import (
    adapt_change_model,
    build_subtitle_cues,
    main as render_cli_main,
    render_storyboard_to_video,
)
from storyboard import validate_storyboard
from tts import TTSError, TTSSettings, synthesize_speech


def _generate_dummy_mp3(text: str, output_path: str | Path, settings: TTSSettings) -> Path:
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.6",
            "-q:a",
            "9",
            "-acodec",
            "libmp3lame",
            str(dest),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg dummy audio generation failed: {result.stderr}")
    return dest


class TTSConfigAndSafetyTests(unittest.TestCase):
    def test_missing_tts_api_key_raises_actionable_error(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(TTSError, "TTS_API_KEY"):
                TTSSettings.from_env()

    def test_invalid_tts_url_raises_actionable_error(self):
        with patch.dict(os.environ, {"TTS_API_KEY": "secret-key", "TTS_API_URL": "not-a-url"}, clear=True):
            with self.assertRaisesRegex(TTSError, "TTS_API_URL"):
                TTSSettings.from_env()

    def test_credentials_not_exposed_in_repr_or_errors(self):
        secret = "sk-super-secret-tts-token-12345"
        settings = TTSSettings(api_key=secret, api_url="https://api.example.com/v1/audio/speech")
        self.assertNotIn(secret, repr(settings))

        err = HTTPError(
            settings.api_url,
            401,
            "Unauthorized",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(f"Invalid key {secret}".encode("utf-8")),
        )
        with patch("tts.urlopen", side_effect=err):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(TTSError) as ctx:
                    synthesize_speech("Hello world", Path(tmp) / "out.mp3", settings)
                self.assertNotIn(secret, str(ctx.exception))
                self.assertIn("HTTP 401", str(ctx.exception))

    def test_cli_fails_fast_when_tts_key_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            with tempfile.TemporaryDirectory() as tmp:
                sb_path = Path(tmp) / "sb.json"
                sb_path.write_text(json.dumps({"opening_summary": "Hi", "sections": []}), encoding="utf-8")
                stderr_buf = io.StringIO()
                with patch("sys.stderr", stderr_buf):
                    code = render_cli_main(["--storyboard", str(sb_path)])
                self.assertEqual(code, 2)
                self.assertIn("TTS_API_KEY", stderr_buf.getvalue())


class AdapterAndSubtitlesTests(unittest.TestCase):
    def test_adapt_change_model_links_evidence_ids(self):
        raw = {
            "selected_range": "HEAD~1..HEAD",
            "commits": ["abc123"],
            "groups": [
                {
                    "intent": "Add video rendering",
                    "purpose": "Generate MP4 output",
                    "likely_impact": "New CLI available",
                    "claims": [
                        {
                            "claim": "Adds render_video.py",
                            "evidence": [{"file": "render_video.py", "hunk": "@@ -0,0 +1,10 @@"}],
                        }
                    ],
                }
            ],
        }
        adapted = adapt_change_model(raw)
        self.assertEqual(len(adapted["intent_groups"]), 1)
        self.assertEqual(adapted["evidence"][0]["id"], "e1")

        sb = {
            "opening_summary": "Added local video rendering.",
            "sections": [
                {
                    "relevance": "Turns storyboards into narrated videos.",
                    "scenes": [
                        {
                            "layer": "overview",
                            "visual": {"type": "diagram", "description": "Storyboard -> TTS -> Remotion -> MP4"},
                            "narration": "The pipeline turns storyboards into narrated MP4 videos.",
                            "evidence_ids": ["e1"],
                        }
                    ],
                }
            ],
        }
        validate_storyboard(sb, adapted)

    def test_build_subtitle_cues_covers_full_duration(self):
        cues = build_subtitle_cues(
            "First sentence explains the intent. Second sentence shows the architecture and implementation details.",
            duration_frames=120,
        )
        self.assertGreaterEqual(len(cues), 2)
        self.assertEqual(cues[0]["startFrame"], 0)
        self.assertEqual(cues[-1]["endFrame"], 120)
        for prev, nxt in zip(cues, cues[1:]):
            self.assertEqual(prev["endFrame"], nxt["startFrame"])


class EndToEndRenderTests(unittest.TestCase):
    def test_renders_playable_mp4_with_all_visual_types(self):
        storyboard_data = {
            "opening_summary": "This change adds narrated video rendering.",
            "sections": [
                {
                    "relevance": "Delivers local narrated and subtitled change videos.",
                    "scenes": [
                        {
                            "layer": "overview",
                            "visual": {
                                "type": "graphic",
                                "description": "Storyboard input, TTS narration, synchronized subtitles, MP4 output",
                            },
                            "narration": "Overview of the local video rendering pipeline.",
                            "evidence_ids": ["e1"],
                        },
                        {
                            "layer": "intent",
                            "visual": {
                                "type": "chart",
                                "description": "Narration: 40, Visuals: 35, Subtitles: 25",
                            },
                            "narration": "Each scene balances narration, visuals, and subtitles.",
                            "evidence_ids": ["e1"],
                        },
                        {
                            "layer": "architecture",
                            "visual": {
                                "type": "semantic_map",
                                "description": "TTS client, Remotion composition, Subtitle overlay, CLI",
                            },
                            "narration": "Components connect cleanly from storyboard to MP4.",
                            "evidence_ids": ["e1"],
                        },
                        {
                            "layer": "implementation",
                            "visual": {
                                "type": "diagram",
                                "description": "Analyze Git -> Build Storyboard -> Synthesize Audio -> Render MP4",
                            },
                            "narration": "The CLI orchestrates analysis, audio synthesis, and rendering.",
                            "evidence_ids": ["e1"],
                        },
                    ],
                }
            ],
        }
        settings = TTSSettings(api_key="test-key", api_url="https://api.example.com/v1/audio/speech")

        with tempfile.TemporaryDirectory() as tmp:
            out_mp4 = Path(tmp) / "test-output.mp4"
            result_path = render_storyboard_to_video(
                storyboard_data,
                output_path=out_mp4,
                title="Test Commit Walkthrough",
                tts_settings=settings,
                synthesizer=_generate_dummy_mp3,
            )
            self.assertTrue(result_path.is_file())
            self.assertGreater(result_path.stat().st_size, 1000)

            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type",
                    "-of",
                    "json",
                    str(result_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            streams = [s["codec_type"] for s in json.loads(probe.stdout)["streams"]]
            self.assertIn("video", streams)
            self.assertIn("audio", streams)


if __name__ == "__main__":
    unittest.main()
