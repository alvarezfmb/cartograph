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
