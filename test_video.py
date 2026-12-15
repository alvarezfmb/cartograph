import base64
import io
import json
import os
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import cartograph
from render_video import (
    _build_code_block,
    adapt_change_model,
    build_subtitle_cues,
    extract_evidence_map,
    main as render_cli_main,
    render_storyboard_to_video,
    run_end_to_end,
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

    def test_extract_evidence_map_resolves_files(self):
        cm = {
            "intent_groups": [{"id": "g1", "evidence": [{"id": "e1", "file": "app.py", "hunk": "@@ -1,2 +1,3 @@"}]}],
            "evidence": [{"id": "e1", "file": "app.py", "hunk": "@@ -1,2 +1,3 @@"}],
        }
        self.assertEqual(extract_evidence_map(cm)["e1"]["file"], "app.py")

    def test_prepare_evidence_skips_lockfiles_and_truncates_large_hunks(self):
        evidence = [
            {"file": "renderer/package-lock.json", "hunks": [{"header": "@@ -1,100 +1,100 @@", "diff": ["+line"] * 50}]},
            {"file": "src/main.py", "hunks": [{"header": "@@ -10,5 +10,95 @@", "diff": [f"+x{i}" for i in range(150)]}]},
        ]
        prepared = cartograph.prepare_evidence(evidence)
        self.assertEqual([item["file"] for item in prepared], ["src/main.py"])
        self.assertEqual(prepared[0]["hunks"][0]["header"], "@@ -10,5 +10,95 @@")
        self.assertLess(len(prepared[0]["hunks"][0]["diff"]), 150)

    def test_tts_settings_falls_back_to_openai_api_key(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-shared"}, clear=True):
            settings = TTSSettings.from_env()
        self.assertEqual(settings.api_key, "sk-shared")
        self.assertFalse(settings.is_gemini)

    def test_tts_settings_defaults_to_gemini_with_gemini_api_key(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "gm-shared"}, clear=True):
            settings = TTSSettings.from_env()
        self.assertEqual(settings.api_key, "gm-shared")
        self.assertTrue(settings.is_gemini)
        self.assertIn("generativelanguage.googleapis.com", settings.resolved_url)
        self.assertIn("gemini", settings.model)

    def test_gemini_tts_writes_wav_from_pcm_or_wav_inline_data(self):
        class _FakeResp:
            def __init__(self, body: bytes):
                self._body = body
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return self._body

        pcm = b"\x00\x00" * 2400
        payload = json.dumps({
            "candidates": [{
                "content": {
                    "parts": [{
                        "inlineData": {
                            "mimeType": "audio/L16;rate=24000",
                            "data": base64.b64encode(pcm).decode("ascii"),
                        }
                    }]
                }
            }]
        }).encode("utf-8")

        settings = TTSSettings(api_key="gm-secret")
        captured_headers: dict[str, str] = {}

        def _fake_urlopen(req, timeout=90):
            captured_headers.update({k.lower(): v for k, v in req.header_items()})
            return _FakeResp(payload)

        with patch("tts.urlopen", side_effect=_fake_urlopen):
            with tempfile.TemporaryDirectory() as tmp:
                out_wav = synthesize_speech("Hello Gemini TTS.", Path(tmp) / "out.wav", settings)
                self.assertEqual(captured_headers.get("x-goog-api-key"), "gm-secret")
                with wave.open(str(out_wav), "rb") as wf:
                    self.assertEqual(wf.getframerate(), 24000)
                    self.assertEqual(wf.getnchannels(), 1)

    def test_parse_diff_evidence_and_pr_url_detection(self):
        self.assertTrue(cartograph.is_pr_url("https://github.com/alvarezfmb/cartograph/pull/2"))
        self.assertFalse(cartograph.is_pr_url("HEAD~1..HEAD"))
        diff = (
            "diff --git a/foo.py b/foo.py\n"
            "index 111..222 100644\n"
            "--- a/foo.py\n"
            "+++ b/foo.py\n"
            "@@ -1,2 +1,3 @@\n"
            " a = 1\n"
            "+b = 2\n"
        )
        ev = cartograph.parse_diff_evidence(diff)
        self.assertEqual(ev[0]["file"], "foo.py")
        self.assertEqual(ev[0]["hunks"][0]["header"], "@@ -1,2 +1,3 @@")

    def test_adapt_change_model_propagates_hunk_diffs_and_highlights_code(self):
        raw = {
            "selected_range": "HEAD",
            "commits": ["abc123"],
            "groups": [{
                "intent": "Add API key header",
                "purpose": "Authenticate Gemini requests",
                "likely_impact": "Requests succeed",
                "claims": [{"claim": "Adds x-goog-api-key", "evidence": [{"file": "tts.py", "hunk": "@@ -10,2 +10,3 @@"}]}],
            }],
            "hunk_diffs": [{
                "file": "tts.py",
                "hunk": "@@ -10,2 +10,3 @@",
                "diff": [" headers = {", '+     "x-goog-api-key": settings.api_key,', " }"],
            }],
        }
        adapted = adapt_change_model(raw)
        ev_map = extract_evidence_map(adapted)
        block = _build_code_block(
            {"type": "code", "description": "Auth header", "file": "tts.py", "highlight": ["x-goog-api-key"]},
            ["e1"],
            ev_map,
        )
        self.assertIsNotNone(block)
        assert block is not None
        self.assertEqual(block["file"], "tts.py")
        self.assertFalse(block["lines"][0]["highlight"])
        self.assertTrue(block["lines"][1]["highlight"])

    def test_run_end_to_end_saves_storyboard_json(self):
        raw = {
            "selected_range": "HEAD",
            "commits": ["abc123"],
            "groups": [{
                "intent": "Add feature",
                "purpose": "Explain feature",
                "likely_impact": "Better UX",
                "claims": [{"claim": "Adds x", "evidence": [{"file": "x.py", "hunk": "@@ -1 +1 @@"}]}],
            }],
        }
        sb = {
            "opening_summary": "Summary.",
            "sections": [{"relevance": "Relevant.", "scenes": [{"layer": "overview", "visual": {"type": "diagram", "description": "A -> B"}, "narration": "Explains.", "evidence_ids": ["e1"]}]}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            sb_out = Path(tmp) / "saved.json"
            mp4_out = Path(tmp) / "out.mp4"
            with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}, clear=True), \
                 patch("cartograph.analyze", return_value=raw), \
                 patch("storyboard.create_storyboard", return_value=sb), \
                 patch("render_video.render_storyboard_to_video", return_value=mp4_out) as mock_render:
                result = run_end_to_end("HEAD", output_path=mp4_out, save_storyboard_path=sb_out)
            self.assertEqual(result, mp4_out)
            self.assertEqual(json.loads(sb_out.read_text(encoding="utf-8")), sb)
            self.assertEqual(mock_render.call_args.kwargs["evidence_map"]["e1"]["file"], "x.py")
            self.assertEqual(mock_render.call_args.kwargs["title"], "Add feature")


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
                        {
                            "layer": "implementation",
                            "visual": {
                                "type": "code",
                                "description": "Highlights the new code diff view.",
                                "file": "render_video.py",
                                "highlight": ["render_storyboard_to_video"],
                            },
                            "narration": "Real diff lines are highlighted directly inside the video.",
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
                evidence_map={
                    "e1": {
                        "file": "render_video.py",
                        "hunk": "@@ -1,10 +1,20 @@",
                        "diff": [" def main():", "+    render_storyboard_to_video(sb)", "     return 0"],
                    }
                },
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
