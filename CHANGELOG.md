# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.2.0-alpha] - 2026-05-07

### Added
- Modern sidebar GUI redesign (Workspace/Reels/Trailers/Audio Cleanup/Settings) with branded dark theme and warm coral accent.
- 6-hook / 6-reel (30–90s) / 6-clip (5–10 min) presets, trailer planning preset (3 options), jump-cuts/mistakes presets; prompts editable before run.
- Plan Only / Plan + Apply (Duplicate) actions, cancel, progress bar, timeline panel, model selector/load.
- Long-form planning: chunked transcript analysis with overlap/merge, checkpoint resume (`~/.omcut/checkpoints`), selection range, JSON-repair retry.
- Review editor for needs-review items (edit start/end/text, apply selected) + prompt history.
- Podcast audio cleanup: `omcut podcast-cleanup` CLI and GUI file picker (DeepFilterNet when installed + FFmpeg mastering chain), 10s preview/full output.
- Local helpers: `transcribe` (mlx-whisper), `audio-normalize` (FFmpeg), transcript-file/media planning inputs.
- Caption pipeline improvements (SRT/VTT/ASS export, dynamic chunks, proofreading for Hindi Devanagari/English Roman/mixed).
- Packaging/docs updates: v0.2.0 metadata, self-contained DMG build script (PyInstaller + optional ffmpeg bundling).

### Completed in this alpha (with limits)
- Trailer Studio: 3 ranked trailer timelines auto-assembled as Resolve deliverables (ranked by score, best-of recommendation, markers). Export/render is still manual in Resolve.
- Podcast cleanup: local cleanup (DeepFilterNet when installed + FFmpeg mastering) with preview/full output, plus **Clean + Import to Resolve (Duplicate)** flow (imports cleaned WAV, duplicates timeline, mutes original audio tracks best-effort, places cleaned audio). Track placement can vary by Resolve API/version.
- Preview/undo: Plan Preview window (summary + JSON) and **Undo Last Run** (deletes last OMCut duplicate timeline after confirmation; original untouched).

### Remaining release caveats
- Bundled DeepFilterNet/ffmpeg inside DMG depends on build environment (script supports bundling when present).
- Signed/notarized DMG + auto-update (no Apple Developer ID/notarization creds; Gatekeeper workaround required).
- Full ripple/split/trim executor, Fusion animated captions, Fairlight ducking automation, PowerGrade/DRX gallery apply.

## [0.1.0] - 2026-12-09

### Added

- macOS Apple Silicon alpha for DaVinci Resolve Studio.
- Local MLX inference with Qwen2.5-Coder 4-bit.
- Subtitle-track transcript reader with clip-name fallback.
- Structured JSON edit plans with validation and frame clamping.
- Safe timeline duplication before any edit.
- 9:16 short-timeline builder with optional Smart Reframe.
- Red cut/mistake markers and blue B-roll markers.
- Desktop GUI and a shared terminal interface:
  - `omcut gui`
  - `omcut doctor`
  - `omcut diagnose`
  - `omcut plan`
  - `omcut run`
  - `omcut recipes`
- `--json`, `--apply`, and `--yes` for scripted use.
- Unit tests for plan parsing, frame math, transcripts, and the CLI.
- GitHub Actions matrix for Ubuntu and macOS on Python 3.11 and 3.12.
