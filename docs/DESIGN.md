# Design review: a local-first, NLE-native AI editing copilot

**Status:** exploratory design note  
**Product:** OMCut · **Project:** OriginalMotion  
**Scope:** StoryToolkitAI, Scarlet, OpenChatCut, ChatCut, Descript, and the current OMCut prototype  
**Goal:** define the best way to build a cross-platform, GUI-first, chat-based AI editor that drives DaVinci Resolve and other professional NLEs with local models — no Ollama or LM Studio required, but optional.

---

## TL;DR

1. **Build the copilot, not another NLE.** The defensible product is a control surface that edits the timeline the professional already trusts. Scarlet, OpenChatCut, and Descript all had to build (or are building) an editor; that is years of work and it competes with Resolve instead of complementing it.
2. **Resolve first, adapters second.** Resolve has the best cross-platform scripting API and a huge Studio install base. Ship Resolve deeply, then add Premiere and Final Cut behind one host-adapter interface.
3. **Python engine + modern desktop shell.** Keep Python for the Resolve API and ML runtimes; put a Tauri/React UI on top of a local engine service. Do not rebuild the UI in Tk.
4. **Bundle the runtime, abstract the provider.** MLX on Apple Silicon, llama.cpp/GGUF on Windows/Linux/Intel. Ollama, LM Studio, vLLM, and OpenAI-compatible endpoints are optional providers, not requirements.
5. **The LLM plans; deterministic code edits.** Never let the model do frame math. It chooses intent and targets; a compiler turns that into frame-accurate, validated operations.
6. **Every edit is a reviewable, reversible transaction.** Preview the diff, approve it, apply it to a duplicate or checkpoint, keep an undo token. This is Scarlet's best idea and the trust foundation for the whole product.
7. **MVP = Resolve + transcript + five deterministic skills + review queue + undo.** Not "AI edits your whole film." Five tasks that save an editor an hour a day.

---

## 1. What the four tools actually teach us

| Tool | License | What it is | Best idea to steal | Where it falls short |
| --- | --- | --- | --- | --- |
| **StoryToolkitAI** | GPL-3.0 | Python desktop app for transcription, translation, semantic search, scene indexing, story assembly, Resolve integration, EDL/XML export | Understanding is the foundation: transcript + embeddings + search + scene index. It proves local models are good enough for real work. | Functional UI, setup friction, mostly exports rather than live timeline surgery. GPL limits code reuse. |
| **Scarlet** | MIT | Tauri/Rust + TypeScript native editor for macOS/Windows/Linux; agent edits with review cards; filler/dead-air/retake passes; captions; punch-ins; incremental re-render | The **review queue**: "Needs review / Working / Done", accept/reject each proposed edit. Non-destructive, diff-based, re-render only what changed. | It is its own editor, not an NLE copilot; requires FFmpeg; agent needs an external model provider. |
| **OpenChatCut** | AGPL-3.0 | Open-source, local-first, agent-native editor with multi-track timeline, built-in agent, Agent Skills, MCP, editable export + MP4/audio/subtitles/FCPXML | **MCP + skills as the product surface.** Any agent (Codex, Claude Code) can drive the same tools. Local-first project store. | It is building a full editor/renderer (Remotion); huge scope. AGPL limits reuse in a permissive product. |
| **ChatCut** | Commercial | Polished conversational editor with a real multi-track timeline; every instruction becomes a normal, editable timeline edit; agent plugin via hosted MCP + craft skills | **"Every instruction becomes a normal edit."** Skills encode craft knowledge, not just prompts. The timeline stays the source of truth. | Cloud-first, closed, subscription, no NLE integration. |
| **Descript** *(bonus)* | Commercial | Text-based editing pioneer; edit the transcript, the media follows; word-level timestamps | The transcript is a **first-class editing surface**, not a side panel. Word-level alignment enables precise cuts. | Closed, its own editor, weak pro-NLE round-tripping. |

### Synthesis

- **StoryToolkitAI** wins on *understanding*.
- **Scarlet** wins on *agent UX and review*.
- **OpenChatCut** wins on *openness, MCP, and extensibility*.
- **ChatCut** wins on *polish and the "normal edit" promise*.
- **Descript** wins on *transcript-as-interface*.

Nobody combines all five **and** drives the professional's existing NLE with a bundled local model.

---

## 2. The gap

The market has four clusters:

1. **AI inside an NLE** (Resolve Magic Mask, Smart Reframe, Auto Subtitles; Premiere Sensei/Firefly). Powerful but narrow, menu-driven, not conversational, not agentic.
2. **New AI-first editors** (Scarlet, OpenChatCut, Descript, CapCut). Great UX, but they ask the editor to leave their NLE, relink media, and trust a new timeline.
3. **Understanding/search tools** (StoryToolkitAI). Great analysis, weak live editing.
4. **Chat assistants bolted onto an editor** (early chat-driven scripts, including the OMCut prototype). They produce suggestions or markers, not real, reviewable edits.

**The wedge:** a local, cross-platform copilot that performs *real, reversible timeline edits inside the NLE the editor already uses*, with a clear review step and a bundled model runtime.

That is "Cursor for video editing," not "a new video editor."

---

## 3. Product definition

### Name

**OMCut** is the product. **OriginalMotion** is the project and GitHub organization. The name is short, verb-adjacent, and not tied to one NLE. Avoid names that read as clones of existing products; they invite trademark problems and cap the positioning.

### One-liner

> **The local AI editing copilot that works inside your NLE.** Describe the cut; review the diff; keep editing.

### Who it is for

- **Primary:** solo professional editors and small post houses on Resolve Studio who want to cut routine work (silences, filler, selects, shorts, captions) without uploading footage.
- **Secondary:** Premiere/FCP editors who want the same workflow.
- **Tertiary:** developers and agent users who want an MCP server for their NLE.

### Principles

1. **The NLE is the source of truth.** Never fork the project. Read it, propose changes, write them back.
2. **Local by default.** No footage, transcript, or project data leaves the machine unless the user explicitly adds a cloud provider.
3. **Deterministic where possible.** Silence, filler words, scene boundaries, captions, and frame math are code, not model output.
4. **Propose, don't surprise.** Every destructive action is previewed, diffed, and reversible.
5. **Frame-accurate or refuse.** If the tool cannot map an edit precisely (speed ramps, multicam, nested clips), it says so instead of guessing.
6. **One model runtime, many providers.** The app ships with a working local engine; power users can point it at Ollama, LM Studio, vLLM, or an API.
7. **Skills, not prompts.** Craft workflows are versioned, testable packages with tool manifests and guardrails.
8. **Fast enough to stay in flow.** Deterministic passes return in seconds; LLM planning streams and is cancellable.

### Core loop

```
Select timeline / clips
        │
        ▼
Ask or pick a skill  ──►  Context compiler (transcript + timeline + selection)
        │
        ▼
Planner (local LLM)  ──►  Typed EditPlan
        │
        ▼
Validator + compiler  ──►  Frame-accurate operations + diff
        │
        ▼
Review queue (accept / reject / tweak)
        │
        ▼
Transaction executor  ──►  NLE timeline (duplicate or checkpoint)
        │
        ▼
Verify + undo token + audit log
```

### What it is not

- Not a replacement NLE, renderer, or media asset manager (in v1).
- Not a "one-click viral clip" promise. It is a fast, controllable assistant.
- Not a cloud service with a local checkbox. Local is the default path, not a mode.

---

## 4. Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  Desktop shell (Tauri 2 + React/TypeScript)                  │
│  chat · review queue · timeline diff · preview · settings     │
└───────────────────────────┬──────────────────────────────────┘
                            │ local WebSocket / JSON-RPC
┌───────────────────────────▼──────────────────────────────────┐
│  Engine (Python 3.12, `omcutd`)                            │
│                                                              │
│  ┌────────────┐  ┌────────────┐  ┌────────────────────────┐  │
│  │ Agent      │  │ Context    │  │ Edit compiler +        │  │
│  │ planner    │  │ compiler   │  │ validator              │  │
│  └─────┬──────┘  └─────┬──────┘  └───────────┬────────────┘  │
│        │               │                     │               │
│  ┌─────▼───────────────▼─────────────────────▼────────────┐  │
│  │ Tool layer: transcript, silence, scenes, captions,     │  │
│  │ markers, shorts, B-roll, reframe, audio, search        │  │
│  └─────────────────────────┬──────────────────────────────┘  │
│                            │                                 │
│  ┌─────────────────────────▼──────────────────────────────┐  │
│  │ Host adapters: Resolve · Premiere · FCP · Standalone   │  │
│  └─────────────────────────┬──────────────────────────────┘  │
│                            │                                 │
│  ┌─────────────────────────▼──────────────────────────────┐  │
│  │ Model runtime: MLX · llama.cpp · remote providers      │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                              │
│  SQLite: projects, transcripts, embeddings, edit history     │
└──────────────────────────────────────────────────────────────┘
```

### 4.1 Desktop shell

**Recommendation: Tauri 2 + React/TypeScript.**

- Small binaries, native webview, macOS/Windows/Linux.
- The UI is a web app, so it is fast to build and easy to make polished.
- The Rust layer only manages the Python sidecar lifecycle, IPC, file dialogs, and updates.
- The same web UI can later run in a browser for a headless/remote mode.

**Alternative for a 2-week prototype:** Python + `pywebview` or a local FastAPI server opened in the browser. Reuse the same React UI; swap the shell later. Do not invest in Tk.

### 4.2 Engine

A Python package (`omcutd`) that owns:

- Host connection and capability detection.
- Project snapshot and transcript cache.
- Context compilation and token budgeting.
- Model runtime and provider selection.
- Agent loop, tool execution, validation.
- Edit transaction log and undo.
- MCP server and local JSON-RPC/WebSocket API.

The engine must be usable **headless**: `omcutd --mcp` for agent clients, `omcutd --apply plan.json` for automation, `omcutd --diagnose` for support.

### 4.3 Host adapters

One interface, many NLEs. Capabilities are negotiated, never assumed.

```python
class HostAdapter(Protocol):
    name: str
    def connect(self) -> HostInfo: ...
    def capabilities(self) -> Capabilities: ...
    def snapshot(self, scope: Scope) -> ProjectSnapshot: ...
    def transcript(self, timeline_id: str) -> Transcript: ...
    def apply(self, tx: EditTransaction) -> ApplyResult: ...
    def undo(self, token: UndoToken) -> bool: ...
    def verify(self, tx: EditTransaction) -> VerifyResult: ...
```

`Capabilities` should be explicit:

```python
@dataclass(frozen=True)
class Capabilities:
    live_edit: bool
    ripple_delete: bool
    trim: bool
    move: bool
    transitions: bool
    compound_clips: bool
    fusion: bool
    markers: bool
    subtitles: bool
    speed_change: bool
    multicam: bool
    stable_item_ids: bool
    native_undo: bool
```

#### Adapter matrix

| Capability | Resolve | Premiere | Final Cut Pro |
| --- | --- | --- | --- |
| Live scripting | Yes (Python/Lua/JS) | Yes (UXP + CEP/ExtendScript) | No live API |
| Timeline item IDs | Yes (`GetUniqueId`, `GetItemsByUniqueIds`) | Partial (UXP objects, session-bound) | Via FCPXML identifiers |
| Ripple delete | Yes (`DeleteClips(..., True)`) | Yes (SequenceEditor transaction) | FCPXML edit + reimport |
| Trim / move | Yes (`SetStart/SetEnd`, `MoveItems`) | Yes (UXP track items) | FCPXML |
| Transitions | Yes (`AddTransition`) | Yes (UXP) | FCPXML |
| Compound/nest | Yes (`CreateCompoundClip`) | Yes | FCPXML |
| Markers | Yes | Yes | FCPXML |
| Subtitles | Yes (subtitle track) | Yes (captions) | FCPXML |
| Stable across reload | Yes (unique IDs) | Session-bound | File-based |
| Best role | **First-class target** | **Second target** | **Export/round-trip target** |

**Resolve notes (verified against the local 21.2.1 API):**

- `TimelineItem.GetUniqueId()` and `Timeline.GetItemsByUniqueIds()` give stable references — use them for edit targets, undo, and re-validation.
- `Timeline.DeleteClips(items, rippleDelete=True)`, `MoveItems`, `SetStart`, `SetEnd`, `AddTransition`, `CreateCompoundClip`, `RippleDeleteSilence` cover most of the MVP.
- `Timeline.GetStartFrame()` matters: timeline-relative seconds are not frame numbers when the timeline starts at `01:00:00:00`.
- `AppendClipInfo.endFrame` is inclusive; source ranges need care.
- Some operations (Smart Reframe, subtitle generation) are asynchronous or version-dependent; treat them as requests, not guarantees.

**Premiere notes:** UXP exposes transactional `SequenceEditor` actions for move/remove/trim and effect/transition work; CEP/ExtendScript covers older versions. Build a thin bridge process and keep the same `HostAdapter` contract. Expect session-bound IDs and version drift.

**Final Cut notes:** there is no live scripting API. The realistic integration is FCPXML export/import plus a Workflow Extension for UI. Treat FCP as an **export/round-trip** adapter, not a live-edit adapter, until Apple changes that.

### 4.4 The edit transaction model

This is the heart of the product. The model never mutates the timeline directly.

```python
EditPlan = list[EditOp]

EditOp = (
    Cut(source_id, start, end)
    | RippleDelete(source_id, start, end)
    | Trim(item_id, edge, new_frame)
    | Move(item_id, new_start)
    | Insert(source_id, at_frame)
    | AddTransition(item_id, kind, duration_frames)
    | AddMarker(frame, color, name, note)
    | AddSubtitle(start, end, text)
    | SetSpeed(item_id, factor)
    | Reframe(item_id, mode)
    | NormalizeAudio(item_ids)
)
```

Each op carries:

- **Target**: a stable `item_id` (Resolve unique ID) or a source range.
- **Preconditions**: item exists, range is valid, track is unlocked, host supports the op.
- **Inverse**: enough information to undo if the host cannot.
- **Confidence / provenance**: which tool produced it (LLM, silence detector, user).

Pipeline:

1. **Compile** high-level intent into ops (deterministic where possible).
2. **Validate** schema, frame ranges, timebase, track state, capabilities.
3. **Diff** against the snapshot: show removed/added/moved items with thumbnails.
4. **Approve** in the review queue (per-op or bulk).
5. **Apply** to a duplicate timeline, a checkpoint, or the live timeline with a native undo group.
6. **Verify** by re-reading the timeline and comparing the expected state.
7. **Record** the transaction and undo token in SQLite.

**Example plan:**

```json
{
  "intent": "remove filler words in the selected range",
  "ops": [
    {"op": "ripple_delete", "item_id": "d1f3...", "start": 1420, "end": 1447,
     "reason": "filler: um", "source": "filler_detector"},
    {"op": "ripple_delete", "item_id": "d1f3...", "start": 2210, "end": 2231,
     "reason": "filler: you know", "source": "filler_detector"}
  ],
  "review": {"estimated_time_saved": 18, "risk": "low"}
}
```

**Why this wins:** the LLM can be wrong about *which* edit to make, but it cannot corrupt the timeline with bad frame math, and the user can reject any op without re-running the model.

### 4.5 Understanding layer

This is the StoryToolkitAI lesson, productized.

- **Transcription:** `mlx-whisper` on Apple Silicon; `faster-whisper`/`whisper.cpp` elsewhere. Word-level timestamps, language detection, optional translation.
- **Alignment:** map words to timeline frames, accounting for timeline start, clip offsets, speed changes, and gaps. Store both source-time and timeline-time.
- **Scene/shot detection:** PySceneDetect or ffmpeg scene scores; store shot boundaries and keyframes.
- **Diarization (optional):** pyannote or a lightweight speaker model; label speakers for interview workflows.
- **Embeddings:** a small sentence-transformer or MLX embedding model over transcript windows and shot descriptions; enables semantic search and B-roll matching.
- **Visual understanding (later):** a small VLM (e.g., Qwen2.5-VL 3B/7B) for frame description, framing checks, and "find a shot like this."
- **Cache:** SQLite + content hashes of media; re-transcribe only what changed.

### 4.6 Model runtime — the "no Ollama required" requirement

Two layers: a **runtime** that loads weights, and a **provider** that exposes a uniform chat/JSON interface.

```python
class LLMProvider(Protocol):
    id: str
    def available(self) -> bool: ...
    def models(self) -> list[ModelInfo]: ...
    def load(self, model: str, **opts) -> None: ...
    def chat(self, messages, schema=None, stream=True, **opts) -> Iterator[Chunk]: ...
    def embed(self, texts: list[str]) -> list[list[float]]: ...
```

Implementations:

| Provider | Platform | Notes |
| --- | --- | --- |
| **MLX** (`mlx-lm`) | macOS, Apple Silicon | Best perf/watt; default on M-series. Requires Python 3.11+. |
| **llama.cpp** (`llama-cpp-python` or bundled `llama-server`) | macOS, Windows, Linux | GGUF; Metal, CUDA, Vulkan, CPU. Default on Windows/Linux/Intel Mac. |
| **Ollama** | All | Optional auto-detect at `localhost:11434`. |
| **LM Studio** | All | Optional auto-detect at `localhost:1234` (OpenAI-compatible). |
| **OpenAI-compatible** | All | vLLM, llama-server, LocalAI, OpenRouter, etc. |
| **Cloud APIs** | All | Anthropic/OpenAI/Gemini; explicit opt-in, keys in OS keychain. |

**Model manager requirements:**

- Curated catalog with size, quantization, RAM guidance, license, and task fit.
- Download with checksum, resume, and disk-space check.
- One-click "fit to this machine" recommendation (RAM, free disk, GPU).
- Default: a small instruct model (~2–4 GB, 4-bit) that runs on 8 GB machines.
- Upgrade path: 7B/8B for 16 GB+, 14B/32B for 32 GB+.
- Separate embedding model and optional VLM; do not force one model to do everything.
- Clear "download size / RAM / speed" disclosure before download.

**Runtime packaging:**

- Ship a per-platform runtime pack, or download it on first run.
- macOS: MLX wheels are platform-specific; bundle for arm64.
- Windows/Linux: ship a `llama-server` binary per platform/arch, or build wheels.
- Keep the runtime behind the provider interface so a broken backend never blocks the app.
- **Fallback chain:** preferred local runtime → other detected local server → cloud (only if configured) → helpful error.

**Structured output:**

- Prefer grammar-constrained decoding (GBNF in llama.cpp, JSON schema in MLX where supported) or a strict JSON schema prompt + Pydantic validation.
- On validation failure: one repair attempt with the error message, then a deterministic fallback (e.g., "no edits proposed").
- Never parse with a greedy regex; use `JSONDecoder.raw_decode` and reject trailing junk (the prototype already does this).

**Context compiler:**

- Never send the whole project. Build a budgeted context:
  - timeline summary (duration, tracks, fps, markers),
  - selected range transcript with word timestamps,
  - nearby transcript windows,
  - clip/shot metadata,
  - retrieved examples from prior accepted edits,
  - available tools and their schemas.
- Hard token budget per model; truncate on line/word boundaries and tell the user.
- Cache compiled context per (timeline, selection, prompt) to cut latency.

### 4.7 Agent, skills, MCP

**Agent loop (constrained, not free-roaming):**

```
intent → route to skill or freeform plan
       → gather context (tools)
       → propose EditPlan
       → validate + diff
       → await approval
       → apply + verify
```

- The model chooses **tools and targets**, not frames.
- A **critic pass** checks the plan against the user's intent and the timeline state.
- Deterministic tools run first; the LLM only handles ambiguity, prioritization, and language.

**Skills** (versioned packages: `SKILL.md` + `tools.json` + tests):

- `remove-silences` — waveform/VAD-based, padding-aware.
- `remove-filler-words` — ASR word timestamps + language-specific lists.
- `tighten-pauses` — shorten gaps above a threshold.
- `rough-cut-from-selects` — assemble marked ranges in script order.
- `make-shorts` — find self-contained segments, reframe, caption.
- `add-captions` — style, burn-in or subtitle track.
- `b-roll-pass` — semantic search over footage, propose inserts.
- `match-cut` / `jump-cut` — rhythm-based cuts.
- `normalize-audio` — host-native loudness normalization.
- `scene-split` — split at shot boundaries.

Each skill declares: required capabilities, inputs, outputs, risk level, and tests.

**MCP:**

- **Server:** expose the same tools and `apply_plan`/`get_timeline`/`search_footage` over MCP so Codex, Claude Code, or any MCP client can drive the NLE. This is the OpenChatCut/ChatCut lesson and a strong differentiator.
- **Client:** consume external MCP tools (asset search, transcription, render farms) without hard-coding them.
- **Auth:** local-only by default; a per-session token; explicit consent for any remote MCP server.

### 4.8 Storage

SQLite per project (or a single app DB keyed by project hash):

```sql
projects(id, path, name, fps, created_at, updated_at)
timelines(id, project_id, host_id, name, start_frame, end_frame, snapshot_json)
items(id, timeline_id, host_item_id, track_type, track_index, start, end,
      source_start, source_end, media_id, name, metadata_json)
transcripts(id, timeline_id, language, model, created_at)
words(id, transcript_id, start, end, text, speaker, confidence)
scenes(id, timeline_id, start, end, keyframe_path, description)
embeddings(id, kind, ref_id, vector, model)
edits(id, timeline_id, plan_json, status, created_at, applied_at, undo_token)
edit_ops(id, edit_id, op_json, status, reason, source)
preferences(key, value)
```

- Content-hash media to avoid stale transcripts.
- Store embeddings as blobs; use `sqlite-vec` or a small in-memory index.
- Keep edit history indefinitely; let the user prune.

---

## 5. UX

### Main window

```
┌─────────────────────────────────────────────────────────────────┐
│  Project / timeline selector        Model: Local · Qwen2.5-7B ▾  │
├───────────────┬─────────────────────────────┬───────────────────┤
│ Chat          │  Preview / player           │  Context          │
│ + skills      │  (host viewer or proxy)     │  transcript       │
│               │                             │  selection        │
│ ┌───────────┐ │  ┌───────────────────────┐  │  capabilities     │
│ │ Review    │ │  │                       │  │                   │
│ │ queue     │ │  │   frame / diff        │  │  footage search   │
│ │ 3 edits   │ │  │                       │  │                   │
│ └───────────┘ │  └───────────────────────┘  │                   │
│               │  Timeline diff strip        │                   │
├───────────────┴─────────────────────────────┴───────────────────┤
│  [Ask…]  [Remove silences] [Filler] [Shorts] [Captions]  ⌘⏎     │
└─────────────────────────────────────────────────────────────────┘
```

### Review queue

Scarlet's best idea, adapted to an NLE:

- Each proposed edit is a card: **what**, **where**, **why**, **before/after**.
- Accept, reject, or tweak (nudge frames, change padding).
- Bulk actions: accept all low-risk, review medium/high.
- Inline timeline diff: ghosted cuts, moved clips, new markers.
- "Apply" writes to a duplicate timeline by default; "Apply to current" requires a checkpoint.

### Onboarding

1. Detect installed NLEs and versions.
2. Check scripting/automation is enabled; deep-link to the preference pane.
3. Pick a model based on RAM/disk; show download size and expected speed.
4. Run a 60-second sample: transcribe a clip, remove silences, show the diff.
5. Explain the safety model in one screen: duplicate, undo, local.

### Model switcher

A single status chip: `Local · Qwen2.5-7B · MLX` → dropdown:

- Bundled local models (recommended, with RAM fit).
- Detected Ollama models.
- Detected LM Studio models.
- OpenAI-compatible endpoint (URL + key).
- Cloud providers (explicit opt-in).

Changing the provider must not change the workflow or the tool schemas.

---

## 6. Reliability and safety

- **Duplicate or checkpoint before destructive edits.** Default: duplicate timeline; advanced: native undo group + our own inverse log.
- **Capability checks before planning.** Do not propose ripple delete on a host/track that cannot do it.
- **Frame math in code.** Normalize fps, timeline start, inclusive/exclusive ends, speed ramps, and stills.
- **Stable IDs.** Prefer host unique IDs; fall back to content fingerprints; re-validate before apply.
- **Idempotency.** Applying the same plan twice must not double-cut; mark applied ops.
- **Verification.** Re-read the timeline after apply; compare expected vs actual; surface mismatches.
- **Limits.** Max ops, max duration, max shorts, max tokens; refuse rather than truncate silently.
- **Audit log.** Every op, source, reason, timestamp, and result.
- **Privacy.** No telemetry by default; local-only network binding; opt-in crash reports; secrets in Keychain/Credential Manager.
- **Graceful degradation.** If the model fails, deterministic skills still work.
- **Tests.** Golden timelines, synthetic projects, parser/validator tests, and an evaluation set of real edit requests.

**Quality metrics to track:**

- Edit acceptance rate (accepted / proposed).
- Undo rate after apply.
- No-op rate (model proposes nothing useful).
- Frame-accuracy errors per 100 ops.
- Time-to-first-plan and time-to-apply.
- Crash-free sessions.

---

## 7. Cross-platform and multi-NLE strategy

### Sequencing

1. **macOS + Resolve Studio (Apple Silicon).** Best API, best ML runtime, clearest user base. Prove the loop.
2. **Windows + Resolve.** Largest Resolve install base; llama.cpp/CUDA; same adapter.
3. **Linux + Resolve.** Smaller but loyal; AppImage/deb; llama.cpp.
4. **Premiere Pro.** UXP bridge; same engine, new adapter.
5. **Final Cut Pro.** FCPXML round-trip + Workflow Extension; accept the limitations.

Do **not** start with four NLEs. The adapter abstraction is cheap; the per-host edge cases are not.

### Packaging

- macOS: signed/notarized `.dmg` or `.app`; bundle Python runtime or use a sidecar; MLX arm64.
- Windows: signed `.msi`/`.exe`; bundle Python + llama.cpp; CUDA/Vulkan detection.
- Linux: AppImage + `.deb`; bundle Python + llama.cpp; document GPU drivers.
- FFmpeg: bundle an LGPL build or require a system install; be explicit about licensing.
- Auto-update: signed manifests; staged rollout; rollback.

### Platform matrix

| | macOS ARM | macOS Intel | Windows | Linux |
| --- | --- | --- | --- | --- |
| MLX | ✅ default | ❌ | ❌ | ❌ |
| llama.cpp | ✅ fallback | ✅ default | ✅ default | ✅ default |
| Resolve API | ✅ | ✅ | ✅ | ✅ |
| Premiere UXP | ✅ | ✅ | ✅ | ❌ (no Premiere) |
| FCP | ✅ | ✅ | ❌ | ❌ |

---

## 8. Roadmap

### Phase 0 — "Prove the loop" (4–6 weeks)

**Scope:** macOS Apple Silicon, Resolve Studio only.

- Engine service + Tauri/React shell (or pywebview prototype).
- Resolve adapter with snapshot, stable IDs, apply, verify, undo.
- Transcript from subtitle track + optional mlx-whisper.
- Bundled MLX small model + provider interface.
- Five skills: remove silences (subtitle-gap heuristic first), remove filler words, tighten pauses, make shorts, add markers.
- Review queue + diff + duplicate-timeline safety.
- `--diagnose`, structured logs, tests.

**Exit criteria:** an editor can run "remove silences and filler words" on a 20-minute timeline, review 30 proposed cuts, apply them, and undo — without the app crashing or touching the original timeline.

### Phase 1 — "Make it trustworthy" (6–10 weeks)

- Waveform/VAD silence detection (not just subtitle gaps).
- Word-level ASR + alignment; transcript editor.
- Model manager with fit-to-RAM recommendations and downloads.
- llama.cpp provider; Windows build.
- Premiere adapter (UXP) behind the same interface.
- MCP server; skills packaging + tests.
- Evaluation harness with golden timelines.

**Exit criteria:** 80%+ acceptance on the five skills; <1% frame errors; Windows users can do the same loop.

### Phase 2 — "Make it smart" (8–12 weeks)

- Semantic footage search + B-roll proposals.
- Shot/scene detection and selects workflow.
- Captions styling and burn-in.
- Optional VLM for framing and visual matching.
- Smart Reframe integration where available.
- More skills: match cuts, jump cuts, multicam rough cut, audio normalize.

### Phase 3 — "Make it a platform" (ongoing)

- FCP adapter (FCPXML round-trip).
- Skill marketplace / registry with signing.
- Team project memory and shared preferences.
- Standalone project mode or renderer (only if users demand it).
- Cloud/remote execution for heavy jobs, with explicit consent.

---

## 9. Reuse and licensing

| Source | License | Can reuse code? | Notes |
| --- | --- | --- | --- |
| **Scarlet** | MIT | Yes, with attribution | Safe to borrow patterns and small utilities; keep the license notice. |
| **StoryToolkitAI** | GPL-3.0 | Only if your project is GPL-3.0 | Concepts and architecture are fine; do not copy code into a permissive product. |
| **OpenChatCut** | AGPL-3.0 | Only if your project is AGPL-3.0 | Same caution; AGPL also affects network use. |
| **DaVinci Resolve API** | Blackmagic terms | Use the API, ship your own code | Review the scripting license; do not redistribute Resolve binaries. |
| **MLX / mlx-lm** | MIT | Yes | Apple-only. |
| **llama.cpp** | MIT | Yes | Cross-platform; check CUDA/Vulkan build licensing. |
| **Whisper / faster-whisper** | MIT | Yes | Check model weight licenses per model. |
| **FFmpeg** | LGPL/GPL | Depends on build | Use an LGPL build if you link dynamically; document it. |
| **Qwen2.5** | Apache-2.0 (7B/Coder) | Yes | Verify each model card; some sizes use the Qwen license. |

**Recommendation:** license the new project **Apache-2.0** or **MIT**. Keep GPL/AGPL projects as reference only. If you want to reuse OpenChatCut's UI, you would have to adopt AGPL — a serious business decision.

---

## 10. Hard problems and open questions

1. **Host API gaps.** Resolve is strong but not complete: speed ramps, multicam, nested timelines, generators, and Fusion titles are inconsistent. The adapter must degrade gracefully and tell the user.
2. **Stable identity.** Resolve unique IDs help; Premiere is session-bound; FCP is file-based. Build a re-validation step and never trust a stale ID.
3. **Frame accuracy.** Timeline start, inclusive ends, mixed frame rates, speed changes, and stills are the usual sources of off-by-one bugs. Centralize the math and test it.
4. **Model quality.** 7B local models are good at intent and language, not at precise editing. Keep the action space small and deterministic.
5. **Latency and RAM.** A 7B 4-bit model needs ~5 GB; 14B needs ~10 GB. Provide small defaults and clear guidance; stream and cancel.
6. **Transcript cost.** Whisper on a 2-hour timeline is minutes, not seconds. Cache aggressively; offer subtitle-track import as a fast path.
7. **Cross-platform packaging.** Python sidecars, MLX wheels, CUDA/Vulkan, code signing, and notarization are all real work. Budget for it.
8. **Trust.** Editors will not let an AI cut their timeline on day one. The review queue, duplicate, and undo are not features; they are the product.
9. **Business model.** Open-core (free local app + paid team/cloud/automation) is the most compatible with the local-first promise. Avoid per-token metering for local use.
10. **Naming and positioning.** "ChatCut alternative" is a crowded, derivative frame. Lead with "local AI copilot for Resolve" and let the category follow.

---

## 11. Recommended next 30 days

1. **Refactor the prototype into an engine + UI split.**
   - Extract `HostAdapter`, `EditPlan`, `EditOp`, `Validator`, `Executor` from `omcut_resolve.py`.
   - Keep the existing CLI as a headless mode.
2. **Implement the Resolve transaction executor.**
   - Duplicate timeline, apply ripple deletes/trims/markers, verify, undo.
   - Use `GetUniqueId`/`GetItemsByUniqueIds` for targets.
3. **Build the review queue UI.**
   - Even a minimal list with accept/reject and a timeline diff is enough to test trust.
4. **Ship two deterministic skills.**
   - Remove silences (subtitle gaps + padding) and remove filler words (ASR words).
   - These work without an LLM and prove value immediately.
5. **Add the model manager.**
   - One recommended MLX model, one llama.cpp fallback, detected Ollama/LM Studio.
6. **Instrument and test.**
   - Golden timelines, acceptance/undo metrics, frame-accuracy tests.
7. **Write the 60-second demo.**
   - "Transcribe → remove 42 silences → review → apply → undo." That is the pitch.

---

## Appendix: competitive cheat sheet

| Need | Best current answer | What to build |
| --- | --- | --- |
| Understand footage | StoryToolkitAI | Transcript + scenes + embeddings, cached locally |
| Review AI edits | Scarlet | Review queue + diff + accept/reject |
| Agent extensibility | OpenChatCut / ChatCut | MCP server + versioned skills |
| Polished chat UX | ChatCut | Chat + timeline + normal edits |
| Transcript editing | Descript | Word-level transcript surface |
| NLE-native execution | *Nobody* | **This product** |
| Bundled local runtime | *Nobody in this category* | **This product** |
