# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added (local)
- Responsive GUI layout (resizable window, dynamic wrap, 2/3-column action grid).
- Default prompt support (`OMCUT_DEFAULT_PROMPT` / saved settings) + GUI save/run default actions.
- Caption pipeline v1.5: SRT/VTT export, dynamic short-chunk captions, ASS export with keyword highlights, proofreading (Hindi Devanagari / English Roman / mixed script rules).
- SFX/LUT planning hooks: Media Pool SFX placement by keyword (best-effort) and LUT-path apply.
- Viral Reels / Jump Cuts presets, production brief + scorecard JSON export.
- Review queue v1 (select/apply needs-review items) and conservative cut deletion option.
- FFmpeg/mlx-whisper helpers + CLI: `transcribe`, `audio-normalize`, `plan/run --transcript-file --media`.

### Still not implemented
- Full ripple/split/trim executor, preview diff/undo.
- Fully automatic Text+/Fusion animated captions and Fairlight ducking automation.
- PowerGrade/DRX gallery apply + scope UI.
- Chunked longform planning/progress-resume.
- Signed/notarized self-contained DMG + auto-update.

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
