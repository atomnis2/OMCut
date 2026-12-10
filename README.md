<p align="center">
  <img src="docs/assets/omcut-logo.png" alt="OMCut logo" width="520">
</p>

# OMCut

**Local AI edit assistant for DaVinci Resolve Studio.**  
Built by [OriginalMotion](https://github.com/atomnis2).

[![tests](https://github.com/atomnis2/OMCut/actions/workflows/tests.yml/badge.svg)](https://github.com/atomnis2/OMCut/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

OMCut reads the active Resolve timeline transcript, asks a local MLX model for an edit plan, then applies safe timeline actions on a **duplicate timeline** (original untouched).

No Ollama. No LM Studio. No cloud API keys and no per-token bill. The model runs on the Apple GPU through [MLX](https://github.com/ml-explore/mlx).

![OMCut desktop window](docs/assets/omcut-window.png)

*OMCut desktop window (macOS Apple Silicon alpha, v0.2.0). Run `omcut gui` for the live app.*

> **Early-stage software.** OMCut suggests edits; it does not make final creative decisions. Always review the duplicated timeline before applying or exporting.

## Download

- **Releases (always include DMG):** https://github.com/atomnis2/OMCut/releases
- macOS release asset: `OMCut-<version>-macOS-AppleSilicon.dmg` (contains branded `OMCut.app` — drag to Applications, then open).
- Source zip/tar.gz are GitHub auto-archives. Future macOS releases must attach a `.dmg` (see `docs/RELEASING.md`).

## What it does (v0.2.0 alpha)

- **Viral hooks / reels / clips presets** — 6 viral hooks (9:16), 6 reels (30–90s), 6 clips (5–10 min), jump-cut/mistake cleanup presets (editable before run).
- **Trailer Studio** — 3 trailer options (Hollywood / Netflix doc / Podcast, 30–120s) auto-assembled as ranked Resolve timelines (best-of recommendation + markers). Export/render is manual.
- **Podcast audio cleanup** — Local file cleanup via FFmpeg mastering (+ DeepFilterNet denoise when installed); preview 10s/full output, and optional import-to-Resolve on a duplicate timeline (best-effort track replace/mute).
- **Long-form aware planning** — Chunked transcript analysis with checkpoint/resume, progress, cancel, and selection range.
- **Review before apply** — Plan Only / Plan + Apply (Duplicate), needs-review editor, prompt history, model selector, plan preview, undo last duplicate.
- **Non-destructive by default** — Duplicates the active timeline before apply. If duplication fails, it stops instead of editing your original.
- **Local-first inference** — MLX model runs locally (model weights download/cache on first use unless local path is configured).

## Requirements

- Apple Silicon Mac (M1/M2/M3/M4)
- macOS 13 or newer recommended
- DaVinci Resolve Studio 18.5+ (Resolve 21+ recommended for subtitle metadata and Smart Reframe)
- Python 3.11+ (3.12 recommended; current `mlx-lm` no longer supports the macOS system Python 3.9)
- **16 GB RAM recommended** for the default 7B model. On an 8 GB Mac, use the 3B model.
- About 5 GB of free disk space for the 4-bit model (it downloads on first launch)

The free version of Resolve exposes scripting, but this project targets **Studio** because it relies on Studio's subtitle and AI workflows.

### Platform support

| Platform | Status |
| --- | --- |
| macOS Apple Silicon (M1–M4) | **Alpha, supported** |
| macOS Intel | Planned (llama.cpp provider) |
| Windows 10/11 | Planned (llama.cpp provider) |
| Linux | Planned (llama.cpp provider) |

The GUI and terminal share the same engine, so the CLI will come to the other platforms as the provider and path layers land. Do not expect Windows or Linux to work yet.

## Install

```bash
git clone https://github.com/atomnis2/OMCut.git
cd OMCut

# Recommended: Homebrew Python 3.12 (includes a matching tkinter).
brew install python@3.12 python-tk@3.12
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If you use [uv](https://docs.astral.sh/uv/), this is equivalent:

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements.txt
```

To install the `omcut` command (recommended for terminal use):

```bash
pip install -e .
```

Or, after installing Python 3.12, double-click **`Install_OMCut.command`** once. It creates `.venv` and installs the dependencies. Then double-click **`Launch_OMCut.command`**.

If `tkinter` is missing on a Homebrew Python:

```bash
brew install python-tk@3.12
```

Use the same Python for `pip install` and for launching the app. `Launch_OMCut.command` automatically prefers `.venv/bin/python` or `venv/bin/python` when present.

## Configure Resolve

1. Open **DaVinci Resolve Studio > Preferences > System > General**.
2. Set **External scripting using** to **Local**.
3. Restart Resolve.
4. Open a project and a timeline.
5. Run **Timeline > AI Tools > Create Subtitles from Audio** so the timeline has a subtitle track.

Verify the connection before launching the GUI:

```bash
omcut diagnose
# or: python omcut_resolve.py --diagnose
```

You should see the project name, timeline name, frame rate, and subtitle cue count.

## Use

Double-click **`Launch_OMCut.command`** in Finder, or run:

```bash
python omcut_resolve.py
```

The first launch loads the model. If `OMCUT_MODEL` points at a local MLX model
directory, nothing is downloaded; otherwise the weights come from Hugging Face
once and are cached. Once the status says **Ready**:

1. Click a quick action (**Find 3 Viral Hooks (9:16)**, **Cut Mistakes & Add B-Roll**, **Viral Reels Plan**), run/save a default prompt, or type your own instruction.
2. Review the log. OMCut switches to a duplicated timeline named `<your timeline>_AI_Edit_<timestamp>` (review-only actions can be applied to the current timeline when chosen).
3. Check the new timelines in the **OMCut Shorts** bin, markers, exported caption/brief files, and any review items.
4. Save the project when you are happy with the result.

Optional GUI controls: **Smart Reframe** (Resolve 21+), **Apply cut deletions on duplicate (conservative)**, **Proofread captions (same language)**, and caption language (`mixed_hi_en` / `hi` / `en`).

## GUI and terminal

OMCut is one engine with two front ends. Every terminal command uses the same code path as the GUI, so a plan you inspect in the terminal is the same plan the GUI applies.

```bash
# Launch the desktop GUI (same as double-clicking Launch_OMCut.command)
omcut gui

# Environment and connection checks
omcut doctor
omcut diagnose

# Produce a plan and print it. This never edits the timeline.
omcut plan --recipe shorts
omcut plan "Remove filler words and tighten pauses"

# Apply a plan. Without --apply this is a dry run.
omcut run --recipe shorts --apply
omcut run "Remove filler words and tighten pauses" --apply --yes

# Built-in recipes
omcut recipes list
omcut recipes show mistakes
omcut recipes run mistakes --apply --yes

# Longform / transcript workflows (local)
omcut transcribe /path/to/video.mp4 --json
omcut plan --transcript-file /path/to/transcript.json "Create viral reels plan"
omcut plan --media /path/to/video.mp4 "Create viral reels plan"
omcut audio-normalize /path/to/video.mp4
```

```bash
omcut podcast-cleanup /path/to/podcast.wav -o /path/to/podcast.clean.wav
# optional: --no-deepfilter
```

Safety rules for the terminal:

- `plan` and `run` without `--apply` only print the plan.
- `--apply` writes to a **duplicate timeline**; the original is left untouched.
- In a non-interactive shell, `--apply` also requires `--yes`.
- `--json` prints one machine-readable object for scripts and agents.
- Exit codes: `0` success, `1` error, `2` aborted or unsafe invocation.

If you installed with `pip install -e .`, the `omcut` command is available. Otherwise use `python omcut_resolve.py` in place of `omcut`:

```bash
python omcut_resolve.py plan --recipe shorts
```

## Launch from inside Resolve

Resolve cannot embed a third-party window through the public scripting API, so
there is no true docked panel. There are three practical levels:

1. **Scripts menu (available now).** Install a one-click launcher:

   ```bash
   omcut install-scripts
   ```

   Restart Resolve, then use **Workspace → Scripts → Utility → OMCut**. The
   launcher starts the desktop app with the same engine. Add `--system` to
   install for every user under `/Library`.

2. **Saved layout (manual, ~2 minutes).** Move the OMCut window next to the Edit
   page, then use **Workspace → Save Workspace** in Resolve. Resolve remembers
   the layout; OMCut is a normal floating window, not an embedded panel.

3. **Workflow Integration panel (not built).** A genuinely docked panel requires
   Resolve's Electron/JS Workflow Integration SDK. That is a larger project and
   is intentionally out of scope for the alpha.

The earlier "subtitle track" step is not required by this integration; it is a
separate transcript concern.

## Configuration

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OMCUT_MODEL` | `mlx-community/Qwen2.5-Coder-7B-Instruct-4bit` | Any compatible MLX model repo |
| `OMCUT_MAX_TOKENS` | `1536` | Maximum generated JSON tokens |
| `OMCUT_MAX_TRANSCRIPT_CHARS` | `24000` | Transcript characters sent to the model |
| `OMCUT_MAX_SHORTS` | `12` | Safety cap on generated short timelines |
| `OMCUT_MAX_CUTS` | `100` | Safety cap on red markers |
| `OMCUT_MAX_BROLL` | `100` | Safety cap on blue markers |

Example for an 8 GB Mac:

```bash
OMCUT_MODEL=mlx-community/Qwen2.5-Coder-3B-Instruct-4bit python omcut_resolve.py
```

You can also pass `--model` and `--max-transcript-chars` on the command line.

## Privacy and network activity

- Inference runs on your machine. Transcripts, footage, and project data are not uploaded.
- The first run downloads model weights from Hugging Face through `mlx-lm`. After the model is cached, set `HF_HUB_OFFLINE=1` to force fully offline use.
- There is no telemetry, analytics, account, or cloud API key.
- `omcut doctor` and `omcut diagnose` are read-only. `omcut plan` never writes to the timeline.

## Model and third-party licenses

- This repository is MIT licensed. See [LICENSE](LICENSE).
- Models are downloaded separately and keep their own licenses. Check each model card; for example, `Qwen2.5-Coder-7B-Instruct` is Apache-2.0.
- DaVinci Resolve and its scripting API are Blackmagic Design products. This project does not bundle or redistribute Resolve.

## Safety and limitations

- **No subtitles/transcript means weak results.** If no Resolve transcription/subtitles exist, OMCut falls back to clip names (or use `--transcript-file` / `--media`).
- **Long timelines are truncated for planning.** Default cap is 24,000 transcript characters; very long videos may need chunked/manual workflow.
- **"Viral" is a heuristic, not a guarantee.** Review every suggestion and scorecard.
- **No waveform-based silence detection.** Silence/mistake suggestions come from transcript gaps/wording unless you add external analysis.
- **9:16 output is a crop.** Smart Reframe is optional and depends on Resolve 21+.
- **Complex timelines not fully handled.** Speed changes, multicam, nested timelines, generators, Fusion titles, and multiple video tracks may not copy/apply correctly.
- **Cut execution is conservative.** Optional deletion removes only clips fully inside cut ranges on a duplicate timeline; partial overlaps are marked but not ripple-trimmed.
- **Captions are not fully "burned-in animated Text+" automatically.** OMCut exports SRT/VTT/ASS (dynamic chunks + keyword highlights) and imports SRT best-effort; full Fusion/Text+ animation/templates are version/API dependent.
- **Word-level sync is best-effort.** Uses Resolve/whisper word timestamps when available; otherwise proportional chunk timing.
- **Audio improvement is best-effort.** Resolve-side gain cleanup is limited; FFmpeg loudnorm is available as a CLI step. Full Fairlight denoise/EQ/ducking automation is not exposed reliably via scripting.
- **SFX/color automation is limited.** SFX placement uses existing Media Pool audio by keyword (no auto-ducking/fades UI). Color apply supports LUT path via scripting; PowerGrade/DRX gallery workflows are not fully automated.
- **No preview diff / undo command yet.** Safety relies on duplicate timeline + manual Resolve undo/project history.
- **MCP not used by OMCut runtime.** OMCut connects via Resolve Python scripting API (`DaVinciResolveScript`), not Resolve MCP/AI Assistants.

## Not implemented yet (and why)

- **Full ripple/split/trim cut executor** — Resolve scripting lacks a reliable cross-version “ripple cut range” API; partial-overlap edits are risky.
- **Styled Text+ / Fusion animated per-word captions (fully automatic)** — Fusion/template scripting is version-specific and needs live Resolve 21.x validation.
- **True Fairlight ducking/fades/denoise automation** — not reliably exposed via scripting; FFmpeg/external audio tools are easier.
- **PowerGrade/DRX gallery picker/apply + scope UI** — gallery APIs vary; LUT path is the stable scriptable path.
- **Preview diff + one-click undo/restore** — requires change modeling/snapshot UX beyond current safe-copy flow.
- **Per-item review editor (edit timestamps/text in UI)** — v1 supports select/apply only.
- **Chunked longform planning with progress/resume/cancel** — current planning is single-pass with transcript cap.
- **Signed/notarized self-contained DMG + auto-update** — requires Apple Developer ID/notarization credentials and release pipeline.
- **Full automated E2E tests against Resolve/FFmpeg/mlx-whisper** — requires local Resolve Studio + media fixtures + optional model/tool installs.

## Troubleshooting

**`DaVinciResolveScript` not found**

Confirm Resolve Studio is installed at `/Applications/DaVinci Resolve/DaVinci Resolve.app` and that external scripting is set to **Local**. Restart Resolve after changing the preference.

**Could not connect to Resolve**

Make sure Resolve is running, a project is open, and a timeline is selected. Run `python omcut_resolve.py --diagnose`.

**Model fails to load or the Mac runs out of memory**

Close other GPU-heavy apps. On 8 GB machines, use the 3B model. The first run also downloads several GB, so keep the terminal open until loading finishes.

**`No module named tkinter`**

```bash
brew install python-tk@3.12
```

Then recreate the virtual environment with the same Homebrew Python.

**No transcript cues found**

OMCut looks for Resolve's media-pool transcription first, then subtitle cues, then clip names.
If none are available, generate a transcription: run **Timeline > AI Tools > Create Subtitles from
Audio**, or start one via the Resolve API. Then retry. Add a local ASR provider if you want
transcription without Resolve.

**A short timeline was skipped**

Resolve rejects duplicate or invalid timeline names. OMCut adds a numeric suffix when needed, but clips that are not backed by media-pool items (generators, Fusion titles, some nested clips) are skipped and an empty short timeline is removed.

## How it works

```text
Active Resolve timeline
        |
        v
Transcription source -> timestamped transcript
        |   (Resolve media-pool transcription, then subtitle track, then clip names)
        v
Local MLX model -> validated JSON edit plan
        |
        v
Duplicate timeline (safe copy)
        |
        +--> 1080x1920 timelines in "OMCut Shorts"
        +--> Red markers for cuts / mistakes
        +--> Blue markers for B-roll
```

The model is asked for a strict JSON schema: `summary`, `shorts`, `cuts_to_remove`, and `broll_markers`. The response is parsed with `JSONDecoder.raw_decode`, so code fences and trailing commentary are tolerated, then every range is validated and clamped to the timeline.

The transcript source is resolved in order: Resolve media-pool transcription, subtitle track, clip names. The first two are instant; media-pool transcription needs Resolve to have transcribed the source (or a local ASR provider added later).

## Tests

The pure parsing and transcript logic is tested without Resolve or MLX:

```bash
python -m unittest discover -s tests -t . -v
```

## Design notes

The broader product direction — a cross-platform, NLE-native, local-first AI editing copilot — is documented in [docs/DESIGN.md](docs/DESIGN.md). It reviews StoryToolkitAI, Scarlet, OpenOMCut, OMCut, and Descript, then proposes an adapter-based architecture, an edit-transaction model, a bundled model runtime, and a phased roadmap.

## License

MIT. See [LICENSE](LICENSE).
