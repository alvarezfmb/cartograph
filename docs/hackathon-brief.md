# Cartograph — Turn Any Git PR or Commit Into a Narrated Walkthrough Video

![Cartograph Pipeline Overview](./images/cartograph-pipeline-hero.png)

## The Problem
Code reviews, release notes, and onboarding onto unfamiliar PRs all hit the same bottleneck: **diffs show *what* lines changed, not *why* they changed or how the pieces fit together**. Reading a 50-file PR takes time and mental context-switching—especially when changes span interfaces, implementations, and tests.

## The Solution
**Cartograph** takes a Git commit, commit range, or GitHub Pull Request URL and programmatically generates a **narrated, subtitled MP4 walkthrough video**—complete with structured diagrams, concept maps, change metrics, and file-level evidence links.

Every claim in the video is grounded directly in the actual diff (`file` + `@@` hunk headers), organized by intent, and taught progressively from **Overview → Intent → Architecture → Implementation**.

---

## How It Works (4-Stage Local Pipeline)

1. **Evidence-Grounded Diff Analysis (`cartograph.py`)**
   Fetches the diff from a local Git checkout or directly from GitHub (`gh`), filters noisy lockfiles, and groups changes by developer intent with strict citations back to real files and `@@` hunks.
2. **Instructional Storyboarding (`storyboard.py`)**
   Runs a two-step AI workflow (change explanation + instructional design) using **Gemini 3.8 Flash** (`gemini-3.8-flash`) that selects the right visual per scene (`code` diff view, `diagram`, `semantic_map`, `chart`, or `graphic`) instead of forcing mismatched layouts.
3. **Voice-Over Synthesis (`tts.py`)**
   Generates narration audio per scene using **Gemini Flash-Lite TTS** (`gemini-3.8-flash-lite-tts`), probes exact audio durations with `ffprobe`, and calculates frame-accurate subtitle cues.
4. **Programmatic Video Rendering (`render_video.py` + `renderer/`)**
   Compiles the storyboard, audio tracks, synchronized subtitles, and animated React/SVG visuals into a `1280x720` 30fps MP4 via **Remotion**.

---

## Showcase Examples

### Example 1: Self-Hosted Commit Walkthrough (`cartograph` commit `254024f`)
Cartograph explaining its own commit that migrated the pipeline to Gemini APIs and added GitHub PR ingestion (**8 files**, **4 intent groups**, **3m 04s** 720p MP4):

```sh
python3 render_video.py 254024f --output out/cartograph-commit-254024f.mp4
```

| Opening Summary & Subtitles | Component Relationships | Highlighted Code Diff View |
| :---: | :---: | :---: |
| ![Opening slide for commit 254024f](./images/sample-05-commit-opening.png) | ![Component relationships for commit 254024f](./images/sample-06-commit-semantic-map.png) | ![Highlighted code diff for commit 254024f](./images/sample-07-code-diff.png) |

---

### Example 2: Large Real-World PR (`kubernetes/kubernetes#116884`)
Generated directly from a **53-file, 170-hunk** Kubernetes scheduler PR (`+287 / -218`) with a single CLI command (**12 narrated scenes**, **2m 54s** 720p MP4):

```sh
python3 render_video.py https://github.com/kubernetes/kubernetes/pull/116884 --output out/k8s-pr-116884.mp4
```

| PR Title Opening Slide | Architecture & Flow Diagram |
| :---: | :---: |
| ![Opening slide for Kubernetes PR #116884](./images/sample-01-opening.png) | ![Flow diagram generated from Kubernetes PR #116884](./images/sample-02-diagram.png) |

| Semantic Concept Map | Change Metrics Breakdown Chart |
| :---: | :---: |
| ![Semantic concept map generated from Kubernetes PR #116884](./images/sample-03-semantic-map.png) | ![Metrics chart generated from Kubernetes PR #116884](./images/sample-04-chart.png) |

---

## Try It in 60 Seconds

Requires Python 3.9+, Git, Node.js, `ffmpeg`/`ffprobe`, and a Google AI Studio `GEMINI_API_KEY` (plus `gh` CLI for GitHub PR URLs).

```sh
cd renderer && npm install && cd ..
export GEMINI_API_KEY=...

# Explain a local commit or range
python3 render_video.py HEAD

# Or explain any GitHub Pull Request
python3 render_video.py https://github.com/kubernetes/kubernetes/pull/116884 --output out/pr-walkthrough.mp4
```
