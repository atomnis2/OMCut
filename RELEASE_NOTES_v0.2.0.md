# OMCut v0.2.0-alpha (macOS Apple Silicon)

Local-first AI edit copilot for **DaVinci Resolve Studio** (macOS Apple Silicon alpha).  
OMCut plans edits from transcript and applies them on a **duplicate timeline** (original untouched).

## Download
- **DMG (self-contained):** `OMCut-0.2.0-macOS-AppleSilicon-selfcontained.dmg`

## Install (unsigned alpha)
1. Open the DMG and drag **OMCut.app** to **Applications**.
2. If macOS says the app is damaged/incomplete or blocked (unsigned app):
   - Right-click `OMCut.app` > **Open** > **Open**, or
   - System Settings > Privacy & Security > **Open Anyway**, or
   - `xattr -dr com.apple.quarantine /Applications/OMCut.app`

## What’s new in v0.2.0-alpha
- **Modern GUI redesign** (sidebar workspace) + branded dark UI with warm coral accent.
- **6 Viral Hooks / 6 Viral Reels (30–90s) / 6 Viral Clips (5–10 min)** presets (editable before run).
- **Trailer Studio**: creates 3 ranked trailer timelines (Hollywood/Netflix/Podcast style options) with best-of recommendation + markers. *(Export/render is manual in Resolve.)*
- **Podcast Audio Cleanup**: local DeepFilterNet (if available) + FFmpeg mastering chain, 10s preview/full output, before/after loudness report (LUFS/TP/LRA), and **Clean + Import to Resolve (Duplicate)** best-effort flow.
- **Long-form planning**: chunked transcript analysis with overlap/merge, checkpoint resume, progress, cancel, and selection range.
- **Safety/review workflow**: Plan Only / Plan + Apply (Duplicate), pre-apply confirmation, review editor, plan JSON preview/edit, apply-last-plan, undo (delete duplicate), run manifests.
- **Diagnostics & reliability**: preflight check, diagnostics export, runtime Resolve capability matrix (`omcut capabilities`), release check (`omcut release-check`), logs/perf traces.
- **CLI**: `transcribe`, `audio-normalize`, `podcast-cleanup`, `capabilities`, `release-check`.

## Requirements
- macOS Apple Silicon (M1/M2/M3/M4), macOS 13+ recommended
- DaVinci Resolve Studio (tested on 21.2.1.7 in this session)
- First model run may download local MLX model weights (unless local model path is configured)

## Known limits / caveats (explicit)
- **Unsigned/notarized** alpha build (Gatekeeper workaround needed).
- **Trailer Studio** auto-assembles ranked timelines/deliverables in Resolve; final export/render is manual.
- **Podcast import/track replace** is best-effort (Resolve API/version dependent). Manual placement may be needed in some projects.
- **DeepFilterNet/ffmpeg bundling** depends on build environment; this build includes ffmpeg when available at build time. DeepFilterNet is optional.
- **Resolve version matrix** runtime-tested on 21.x in this session; 18.6–20.x require separate validation.
- AI output quality depends on transcript/model and should be reviewed before final delivery.

## Safety
OMCut is designed to **never edit the original timeline directly**. It duplicates timelines before apply. Always review before export/delete.
