# cartograph

Analyze commits in a local Git checkout and emit an evidence-linked JSON change model.

## Run

Requires Python 3.9+ and Git. Set `CARTOGRAPH_API_KEY` in your shell; configure the OpenAI-compatible service with `CARTOGRAPH_API_URL` (defaults to `/v1/chat/completions`) and `CARTOGRAPH_MODEL` (defaults to `gpt-4o-mini`). Credentials remain outside the repository.

```sh
export CARTOGRAPH_API_KEY=...
python3 cartograph.py <commit-sha>
python3 cartograph.py main..feature --repo /path/to/checkout
python3 cartograph.py main...feature
```

The command writes JSON to stdout. `selected_range` identifies the requested revision and `commits` lists the analyzed commits. Each intent group has a purpose, likely impact, and claims linked to file paths and diff hunk headers. Invalid or empty revisions return a diagnostic on stderr and a nonzero exit status without JSON output.

## Storyboards

`storyboard.py` turns the evidence-backed change model into a renderer-ready storyboard. It runs a change explanation role followed by an instructional design role, then validates all generated content before returning it.

Configure an OpenAI-compatible chat completions service with environment variables; credentials stay outside the repository:

```sh
export AI_BASE_URL=https://api.example.com/v1
export AI_API_KEY=...
export AI_MODEL=...
```

Call `create_storyboard(change_model)`. The model must contain `intent_groups` (each may include evidence objects) and/or top-level `evidence` objects, each with a stable `id`. Each intent group produces one section. The storyboard JSON contract is:

```json
{
  "opening_summary": "...",
  "sections": [{
    "relevance": "...",
    "scenes": [{
      "layer": "overview | intent | architecture | implementation",
      "visual": {"type": "graphic | chart | semantic_map | diagram", "description": "..."},
      "narration": "...",
      "evidence_ids": ["stable evidence id"]
    }]
  }]
}
```

Scenes must progress through abstraction layers in ascending order, provide specific visual descriptions and narration, and cite known evidence IDs. `validate_storyboard` raises `StoryboardValidationError` with the failing field and correction guidance. `AISettings` and an optional `role_runner` can be passed to `create_storyboard` for configured services and deterministic integration tests.

Run focused validation with `python -m unittest test_storyboard`.

## Video Rendering (End-to-End Local PoC)

`render_video.py` turns a Git commit or commit range (or a pre-generated storyboard JSON) into a narrated, subtitled MP4 video using Remotion and a configurable AI text-to-speech (TTS) service.

### Setup

1. Ensure Python 3.9+, Git, Node.js, and `ffmpeg` / `ffprobe` are installed.
2. Install the Remotion renderer dependencies:

```sh
cd renderer
npm install
cd ..
```

### AI & TTS Configuration

Keep all credentials in environment variables outside source control. By default, Cartograph uses **Google Gemini APIs for all three stages** (`gemini-3.8-flash` for analysis/storyboarding and `gemini-3.8-flash-lite-tts` with voice `Kore` for voice-over synthesis) using a single `GEMINI_API_KEY` from Google AI Studio:

```sh
# Shared Gemini API key for analysis, storyboard, and TTS:
export GEMINI_API_KEY=...

# Optional stage-specific overrides (Gemini or OpenAI-compatible):
# export CARTOGRAPH_API_KEY=... CARTOGRAPH_API_URL=... CARTOGRAPH_MODEL=gemini-3.8-flash
# export AI_API_KEY=... AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai AI_MODEL=gemini-3.8-flash
# export TTS_API_KEY=... TTS_API_URL=... TTS_MODEL=gemini-3.8-flash-lite-tts TTS_VOICE=Kore
```

Missing or invalid TTS configuration fails immediately with an actionable error, and credentials are never written to logs or output artifacts.

### End-to-End Examples

By default, the rendered video is written to `out/cartograph-video.mp4` (override with `--output`).

GitHub Pull Request (via `gh` CLI):

```sh
python3 render_video.py https://github.com/owner/repo/pull/123 --output out/pr-123.mp4
python3 render_video.py --pr 123 --repo /path/to/checkout --output out/pr-123.mp4
```

Single commit:

```sh
python3 render_video.py HEAD
python3 render_video.py <commit-sha> --repo /path/to/checkout --output out/commit.mp4
```

Commit range:

```sh
python3 render_video.py main..feature
python3 render_video.py main...feature --repo /path/to/checkout --output out/range.mp4
```

Render directly from an existing storyboard JSON (or save one during an end-to-end run with `--save-storyboard`):

```sh
python3 render_video.py HEAD --save-storyboard out/storyboard.json
python3 render_video.py --storyboard out/storyboard.json --output out/storyboard.mp4
```

Run all unit and end-to-end rendering tests:

```sh
python3 -m unittest test_storyboard test_video
```
