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
