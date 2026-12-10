#!/usr/bin/env python3
"""OMCut - a fully local AI edit assistant for DaVinci Resolve Studio.

The app reads the active timeline's transcription (subtitle track or Resolve's
media-pool transcription), asks a local MLX model for a structured edit plan,
duplicates the timeline, and applies markers / 9:16 short timelines. Nothing is
sent to a cloud service.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import sys
import shutil
import subprocess
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

__version__ = "0.1.0"

# Resolve's scripting bridge needs these environment variables before import.
RESOLVE_SCRIPT_API = (
    "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"
)
RESOLVE_SCRIPT_LIB = (
    "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"
)

os.environ.setdefault("RESOLVE_SCRIPT_API", RESOLVE_SCRIPT_API)
os.environ.setdefault("RESOLVE_SCRIPT_LIB", RESOLVE_SCRIPT_LIB)

_MODULES_DIR = os.path.join(RESOLVE_SCRIPT_API, "Modules")
if _MODULES_DIR not in sys.path:
    sys.path.append(_MODULES_DIR)

try:
    import DaVinciResolveScript as dvr
except Exception as exc:  # pragma: no cover - depends on the local Resolve install
    dvr = None
    DVR_IMPORT_ERROR: Optional[str] = str(exc)
else:
    DVR_IMPORT_ERROR = None

try:
    import tkinter as tk
    from tkinter import messagebox, scrolledtext
except Exception as exc:  # pragma: no cover
    tk = None
    messagebox = None
    scrolledtext = None
    TK_IMPORT_ERROR: Optional[str] = str(exc)
else:
    TK_IMPORT_ERROR = None


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _load_dotenv() -> None:
    """Load optional local settings without overriding the real environment."""
    env_path = Path(__file__).with_name(".env.local")
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip("'\"")


def _cached_model_path(repo_id: str) -> Optional[str]:
    """Return a complete Hugging Face snapshot for repo_id, if one is cached."""
    folder = (
        Path.home() / ".cache" / "huggingface" / "hub" / ("models--" + repo_id.replace("/", "--"))
    )
    snapshots = folder / "snapshots"
    if not snapshots.is_dir():
        return None
    for snap in sorted(snapshots.iterdir(), reverse=True):
        if not (snap / "config.json").exists():
            continue
        if (snap / "model.safetensors").exists() or (
            snap / "model.safetensors.index.json"
        ).exists():
            return str(snap)
    return None


def resolve_model(model_id: str) -> str:
    """Prefer a local model directory, then a cached snapshot, then the repo id."""
    candidate = Path(model_id).expanduser()
    if candidate.is_dir() and (candidate / "config.json").exists():
        return str(candidate)
    cached = _cached_model_path(model_id)
    if cached:
        return cached
    return model_id


PLAN_CACHE_DIR = Path.home() / ".cache" / "omcut" / "plans"


def _plan_cache_key(user_prompt: str, transcript: str) -> str:
    digest = hashlib.sha256()
    digest.update(user_prompt.strip().encode("utf-8"))
    digest.update(b"\n")
    digest.update(transcript.encode("utf-8"))
    return digest.hexdigest()


def _load_cached_plan(
    user_prompt: str, transcript: str
) -> Optional[Tuple[Dict[str, Any], List[str]]]:
    key = _plan_cache_key(user_prompt, transcript)
    cache_file = PLAN_CACHE_DIR / f"{key}.json"
    if not cache_file.is_file():
        return None
    try:
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
        plan = payload.get("plan") or {}
        warnings = list(payload.get("warnings") or [])
        if plan:
            return plan, warnings
    except Exception:
        return None
    return None


def _save_cached_plan(
    user_prompt: str, transcript: str, plan: Dict[str, Any], warnings: List[str]
) -> None:
    key = _plan_cache_key(user_prompt, transcript)
    cache_file = PLAN_CACHE_DIR / f"{key}.json"
    try:
        PLAN_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps({"plan": plan, "warnings": warnings}), encoding="utf-8")
    except Exception:
        pass


_load_dotenv()

DEFAULT_MODEL = os.environ.get("OMCUT_MODEL", "mlx-community/Qwen2.5-Coder-7B-Instruct-4bit")
SETTINGS_PATH = Path.home() / ".omcut" / "settings.json"


def _load_settings() -> Dict[str, Any]:
    try:
        if SETTINGS_PATH.is_file():
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def _save_settings(data: Dict[str, Any]) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


_SETTINGS = _load_settings()
_default_prompt_setting = _SETTINGS.get("default_prompt")
DEFAULT_PROMPT = (
    os.environ.get("OMCUT_DEFAULT_PROMPT", "").strip()
    or (_default_prompt_setting.strip() if isinstance(_default_prompt_setting, str) else "")
)
DEFAULT_MAX_TOKENS = _env_int("OMCUT_MAX_TOKENS", 1536)
DEFAULT_MAX_TRANSCRIPT_CHARS = _env_int("OMCUT_MAX_TRANSCRIPT_CHARS", 24000)
MAX_SHORTS = _env_int("OMCUT_MAX_SHORTS", 12)
MAX_CUTS = _env_int("OMCUT_MAX_CUTS", 100)
MAX_BROLL = _env_int("OMCUT_MAX_BROLL", 100)
MAX_CAPTIONS = _env_int("OMCUT_MAX_CAPTIONS", 200)
MAX_SFX = _env_int("OMCUT_MAX_SFX", 100)

SYSTEM_PROMPT = """You are an expert short-form video editor inside DaVinci Resolve Studio.
You receive a timestamped transcript of a video timeline and a user request.
All timestamps are seconds measured from the start of the timeline.

Respond ONLY with a valid JSON object matching this exact schema:
{
  "summary": "Brief 1-sentence explanation of what you found",
  "shorts": [
    {
      "title": "Hook_1_Title",
      "start_sec": 12.5,
      "end_sec": 42.0,
      "needs_review": false,
      "topic": "",
      "core_subject": "",
      "why_viral": "",
      "target_audience": "",
      "trigger": "curiosity",
      "hooks": ["Hook A", "Hook B", "Hook C"],
      "recommended_hook": "",
      "on_screen_text": "",
      "caption": "",
      "hashtags": ["#podcast"],
      "cover_headline": "",
      "cta": "",
      "viral_score": 8.5,
      "viral_reasoning": ""
    }
  ],
  "cuts_to_remove": [
    {"reason": "mistake or silence", "start_sec": 5.0, "end_sec": 7.2, "needs_review": false}
  ],
  "broll_markers": [
    {"note": "B-roll suggestion", "time_sec": 15.0}
  ],
  "captions": [
    {"text": "Caption text", "start_sec": 0.0, "end_sec": 2.5}
  ],
  "sfx_placements": [
    {"query": "whoosh", "time_sec": 12.5, "note": "transition accent", "duration_sec": 1.0}
  ],
  "color_grade": {
    "lut_path": "",
    "preset_name": "",
    "note": ""
  }
}

Rules:
- Only populate fields relevant to the user's request (leave unused arrays empty [];
  set color_grade to {} when unused).
- Use exact numbers from the transcript timestamps. Never invent timestamps.
- For Shorts/Reels, pick high-retention 15 to 58 second segments with a strong opening hook.
- start_sec must be less than end_sec, and both must be inside the transcript range.
- Set needs_review to true only for items that need a human creative judgment call (for
  example a risky hook choice or a tone-sensitive cut). Leave it false for routine
  mechanical decisions (silence, filler, repeated takes).
- For dynamic captions, write short readable on-screen captions (not full transcript dumps).
- For SFX, query should match an existing Media Pool audio asset name/keyword.
- For color grading, only reference an existing LUT/preset name or path; never invent files.
- Output raw JSON only. No markdown backticks, no extra commentary."""


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested without Resolve or MLX)
# ---------------------------------------------------------------------------


def as_float(value: Any) -> Optional[float]:
    """Return a finite float, or None for invalid / boolean input."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def as_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def sanitize_timeline_title(title: Any, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _-]+", "", as_text(title))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return (cleaned[:40] or fallback).strip()


def frame_from_seconds(seconds: float, fps: float, start_frame: int) -> int:
    return int(start_frame) + int(round(float(seconds) * float(fps)))


def clamp_frame(frame: int, first_frame: int, last_frame: int) -> int:
    if last_frame < first_frame:
        return int(first_frame)
    return max(int(first_frame), min(int(last_frame), int(frame)))


def normalize_edit_plan(
    data: Dict[str, Any], warnings: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Validate and normalise an untrusted edit plan from the model."""
    warnings = [] if warnings is None else warnings

    plan: Dict[str, Any] = {
        "summary": as_text(data.get("summary")) or "Edit plan generated.",
        "shorts": [],
        "cuts_to_remove": [],
        "broll_markers": [],
        "captions": [],
        "sfx_placements": [],
        "color_grade": {},
    }

    raw_shorts = data.get("shorts")
    if raw_shorts is not None and not isinstance(raw_shorts, list):
        warnings.append("'shorts' was not a list and was ignored.")
        raw_shorts = []
    for index, item in enumerate(raw_shorts or [], 1):
        if len(plan["shorts"]) >= MAX_SHORTS:
            warnings.append(f"Kept only the first {MAX_SHORTS} shorts.")
            break
        if not isinstance(item, dict):
            warnings.append(f"Skipped a non-object short at position {index}.")
            continue
        start = as_float(item.get("start_sec"))
        end = as_float(item.get("end_sec"))
        if start is None or end is None:
            warnings.append(f"Skipped short {index}: start_sec/end_sec were not numbers.")
            continue
        start = max(0.0, start)
        if end <= start:
            warnings.append(f"Skipped short {index}: end_sec must be greater than start_sec.")
            continue
        short = {
            "title": sanitize_timeline_title(item.get("title"), f"Short_{index}"),
            "start_sec": round(start, 3),
            "end_sec": round(end, 3),
            "needs_review": bool(item.get("needs_review")),
        }
        # Optional rich metadata (social/production brief) - preserved when present.
        for key in (
            "topic", "core_subject", "why_viral", "target_audience", "trigger",
            "recommended_hook", "on_screen_text", "caption", "cta",
            "cover_headline", "cover_subheading", "viral_score", "viral_reasoning",
            "transcript", "editing_notes",
        ):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                short[key] = val.strip()
            elif isinstance(val, (int, float)) and key == "viral_score":
                short[key] = max(0, min(10, float(val)))
        for key in ("hooks", "hashtags", "subtitles"):
            val = item.get(key)
            if isinstance(val, list):
                short[key] = [as_text(v) for v in val if as_text(v)][:20]
        plan["shorts"].append(short)

    raw_cuts = data.get("cuts_to_remove")
    if raw_cuts is not None and not isinstance(raw_cuts, list):
        warnings.append("'cuts_to_remove' was not a list and was ignored.")
        raw_cuts = []
    for index, item in enumerate(raw_cuts or [], 1):
        if len(plan["cuts_to_remove"]) >= MAX_CUTS:
            warnings.append(f"Kept only the first {MAX_CUTS} cut suggestions.")
            break
        if not isinstance(item, dict):
            warnings.append(f"Skipped a non-object cut at position {index}.")
            continue
        start = as_float(item.get("start_sec"))
        end = as_float(item.get("end_sec"))
        if start is None or end is None:
            warnings.append(f"Skipped cut {index}: start_sec/end_sec were not numbers.")
            continue
        start = max(0.0, start)
        if end <= start:
            warnings.append(f"Skipped cut {index}: end_sec must be greater than start_sec.")
            continue
        plan["cuts_to_remove"].append(
            {
                "reason": as_text(item.get("reason")) or "Mistake or silence",
                "start_sec": round(start, 3),
                "end_sec": round(end, 3),
                "needs_review": bool(item.get("needs_review")),
            }
        )

    raw_broll = data.get("broll_markers")
    if raw_broll is not None and not isinstance(raw_broll, list):
        warnings.append("'broll_markers' was not a list and was ignored.")
        raw_broll = []
    for index, item in enumerate(raw_broll or [], 1):
        if len(plan["broll_markers"]) >= MAX_BROLL:
            warnings.append(f"Kept only the first {MAX_BROLL} B-roll suggestions.")
            break
        if not isinstance(item, dict):
            warnings.append(f"Skipped a non-object B-roll marker at position {index}.")
            continue
        at = as_float(item.get("time_sec"))
        if at is None:
            warnings.append(f"Skipped B-roll marker {index}: time_sec was not a number.")
            continue
        plan["broll_markers"].append(
            {
                "note": as_text(item.get("note")) or "Insert B-roll",
                "time_sec": round(max(0.0, at), 3),
            }
        )

    raw_caps = data.get("captions")
    if raw_caps is not None and not isinstance(raw_caps, list):
        warnings.append("'captions' was not a list and was ignored.")
        raw_caps = []
    for index, item in enumerate(raw_caps or [], 1):
        if len(plan["captions"]) >= MAX_CAPTIONS:
            warnings.append(f"Kept only the first {MAX_CAPTIONS} captions.")
            break
        if not isinstance(item, dict):
            warnings.append(f"Skipped a non-object caption at position {index}.")
            continue
        start = as_float(item.get("start_sec"))
        end = as_float(item.get("end_sec"))
        text = as_text(item.get("text"))
        if start is None or end is None or not text:
            warnings.append(f"Skipped caption {index}: needs text/start_sec/end_sec.")
            continue
        start = max(0.0, start)
        if end <= start:
            warnings.append(f"Skipped caption {index}: end_sec must be greater than start_sec.")
            continue
        plan["captions"].append(
            {"text": text[:140], "start_sec": round(start, 3), "end_sec": round(end, 3)}
        )

    raw_sfx = data.get("sfx_placements")
    if raw_sfx is not None and not isinstance(raw_sfx, list):
        warnings.append("'sfx_placements' was not a list and was ignored.")
        raw_sfx = []
    for index, item in enumerate(raw_sfx or [], 1):
        if len(plan["sfx_placements"]) >= MAX_SFX:
            warnings.append(f"Kept only the first {MAX_SFX} SFX placements.")
            break
        if not isinstance(item, dict):
            warnings.append(f"Skipped a non-object SFX placement at position {index}.")
            continue
        at = as_float(item.get("time_sec"))
        query = as_text(item.get("query"))
        if at is None or not query:
            warnings.append(f"Skipped SFX placement {index}: needs query/time_sec.")
            continue
        duration = as_float(item.get("duration_sec"))
        gain = as_float(item.get("gain_db"))
        fade = as_float(item.get("fade_sec"))
        plan["sfx_placements"].append(
            {
                "query": query[:80],
                "time_sec": round(max(0.0, at), 3),
                "note": as_text(item.get("note"))[:120],
                "duration_sec": round(max(0.1, duration), 3) if duration and duration > 0 else None,
                "gain_db": round(gain, 2) if gain is not None else None,
                "fade_sec": round(max(0.0, fade), 3) if fade is not None else None,
            }
        )

    cg = data.get("color_grade")
    if cg is not None and not isinstance(cg, dict):
        warnings.append("'color_grade' was not an object and was ignored.")
        cg = {}
    if isinstance(cg, dict) and cg:
        lut_path = as_text(cg.get("lut_path"))
        preset_name = as_text(cg.get("preset_name"))
        note = as_text(cg.get("note"))
        node_index = as_float(cg.get("node_index"))
        if lut_path or preset_name or note:
            plan["color_grade"] = {
                "lut_path": lut_path,
                "preset_name": preset_name,
                "note": note[:160],
                "node_index": int(node_index) if node_index and node_index > 0 else 1,
            }

    return plan


def parse_edit_plan(raw_output: str) -> Tuple[Dict[str, Any], List[str]]:
    """Extract the first JSON object from model output and normalise it."""
    text = (raw_output or "").strip()
    if not text:
        raise ValueError("The model returned an empty response.")

    # Models sometimes wrap JSON in a fence even when told not to.
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)

    start = text.find("{")
    if start < 0:
        raise ValueError("The model response did not contain a JSON object.")

    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in model response: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("The model response was not a JSON object.")

    warnings: List[str] = []
    return normalize_edit_plan(data, warnings), warnings


def timeline_fps(timeline: Any) -> float:
    try:
        fps = as_float(timeline.GetSetting("timelineFrameRate"))
    except Exception:
        fps = None
    return fps if fps and fps > 0 else 24.0


def item_text(item: Any) -> str:
    """Resolve subtitle items expose their text through GetName()."""
    try:
        text = as_text(item.GetName())
    except Exception:
        text = ""
    if text:
        return text

    # Fallback for Resolve builds where GetName() is empty for subtitle items.
    for key in ("Text", "Subtitle", "Caption"):
        try:
            value = item.GetProperty(key)
        except Exception:
            continue
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _timecode_seconds(value: Any, fps: float = 24.0) -> float:
    """Convert an HH:MM:SS:FF timecode string to seconds."""
    text = as_text(value)
    if not text:
        return 0.0
    parts = text.split(":")
    if len(parts) != 4:
        return 0.0
    try:
        hours, minutes, seconds, frames = (float(part) for part in parts)
    except ValueError:
        return 0.0
    return hours * 3600.0 + minutes * 60.0 + seconds + frames / fps


def build_transcription(
    segments: List[Dict[str, Any]], language: Optional[str] = None
) -> Dict[str, Any]:
    """Build a Resolve Transcription dict from segments and words (corrections)."""
    built: List[Dict[str, Any]] = []
    for segment in sorted(
        (s for s in segments if isinstance(s, dict)),
        key=lambda s: _timecode_seconds(s.get("start")),
    ):
        text = as_text(segment.get("text"))
        words: List[Dict[str, Any]] = []
        for word in segment.get("words") or []:
            if not isinstance(word, dict):
                continue
            word_text = as_text(word.get("text"))
            if not word_text:
                continue
            words.append({"start": word.get("start"), "end": word.get("end"), "text": word_text})
        start = str(segment.get("start") or "")
        end = str(segment.get("end") or "")
        if not words and text:
            words.append({"start": start or None, "end": end or None, "text": text})
        if not text and not words:
            continue
        entry: Dict[str, Any] = {"text": text}
        if start:
            entry["start"] = start
        if end:
            entry["end"] = end
        entry["words"] = words
        speaker = segment.get("speaker")
        if speaker is not None:
            entry["speaker"] = speaker
        built.append(entry)
    transcription: Dict[str, Any] = {"segments": built}
    if language:
        transcription["language"] = language
    return transcription


def set_media_pool_transcription(media_pool_item: Any, transcription: Dict[str, Any]) -> bool:
    """Write a corrected transcription back into Resolve via the scripting API."""
    if media_pool_item is None:
        return False
    try:
        return bool(media_pool_item.SetTranscription(transcription))
    except Exception:
        return False


def build_transcript_from_resolve(
    timeline: Any,
    max_chars: int = DEFAULT_MAX_TRANSCRIPT_CHARS,
    corrections: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Optional[str], str, Dict[str, Any]]:
    """Build a timestamped transcript from Resolve's media-pool transcription.

    Uses MediaPoolItem.GetTranscription() so OMCut does not depend on a subtitle
    track being created by the (slow) AI subtitle workflow.

    When ``corrections`` are supplied, they are written back into Resolve through
    MediaPoolItem.SetTranscription() and used as the transcript source, so caption
    text and word timings can be rectified before planning.
    """
    try:
        start_frame = int(timeline.GetStartFrame() or 0)
    except Exception:
        start_frame = 0
    fps_value = float(timeline_fps(timeline) or 24.0)

    def tc_to_sec(tc: Any) -> float:
        return _timecode_seconds(tc, fps_value)

    lines: List[str] = []
    word_cues: List[Dict[str, Any]] = []
    source = "resolve_transcription"

    try:
        track_count = int(timeline.GetTrackCount("video") or 0)
    except Exception:
        track_count = 0

    for track_index in range(1, track_count + 1):
        try:
            items = timeline.GetItemListInTrack("video", track_index) or []
        except Exception:
            continue
        for item in items:
            try:
                media_pool_item = item.GetMediaPoolItem()
                if media_pool_item is None:
                    continue
                transcription = media_pool_item.GetTranscription()
                segments = transcription.get("segments") if transcription else None
                src_start = float(item.GetSourceStartTime() or 0.0)
                src_end = float(item.GetSourceEndTime() or 0.0)
                if src_end <= src_start:
                    continue
                if corrections:
                    corr_segments: List[Dict[str, Any]] = []
                    for corr in corrections:
                        if not isinstance(corr, dict):
                            continue
                        if not as_text(corr.get("text")):
                            continue
                        corr_start = tc_to_sec(corr.get("start"))
                        corr_end = tc_to_sec(corr.get("end"))
                        if corr_end <= src_start or corr_start >= src_end:
                            continue
                        corr_segments.append(corr)
                    if corr_segments:
                        corr_transcription = build_transcription(
                            corr_segments,
                            language=(transcription or {}).get("language")
                            if transcription
                            else None,
                        )
                        if set_media_pool_transcription(media_pool_item, corr_transcription):
                            transcription = corr_transcription
                            segments = corr_transcription.get("segments")
                            source = "corrections"
                if not segments:
                    continue
                speed = float((item.GetSpeed() or {}).get("Percentage") or 100.0) / 100.0
                if speed <= 0:
                    speed = 1.0
                item_start = (float(item.GetStart()) - float(start_frame)) / fps_value
                for segment in segments:
                    segment_text = as_text(
                        segment.get("text") if isinstance(segment, dict) else None
                    )
                    seg_start = tc_to_sec(
                        segment.get("start") if isinstance(segment, dict) else None
                    )
                    seg_end = tc_to_sec(segment.get("end") if isinstance(segment, dict) else None)
                    if not segment_text or seg_end <= seg_start:
                        continue
                    visible_start = max(seg_start, src_start)
                    visible_end = min(seg_end, src_end)
                    if visible_end <= visible_start:
                        continue
                    timeline_start = item_start + (visible_start - src_start) * speed
                    timeline_end = item_start + (visible_end - src_start) * speed
                    if timeline_end <= timeline_start:
                        continue
                    start_label = f"{max(0.0, timeline_start):.2f}s - {max(0.0, timeline_end):.2f}s"
                    lines.append(f"[{start_label}] {segment_text.strip()}")
                    # Collect word-level cues when available (Resolve 21 transcription).
                    for w in (segment.get("words") or []) if isinstance(segment, dict) else []:
                        if not isinstance(w, dict):
                            continue
                        wt = as_text(w.get("text") or w.get("word"))
                        ws = tc_to_sec(w.get("start"))
                        we = tc_to_sec(w.get("end"))
                        if not wt or we <= ws:
                            continue
                        wvs = max(ws, src_start)
                        wve = min(we, src_end)
                        if wve <= wvs:
                            continue
                        wts = item_start + (wvs - src_start) * speed
                        wte = item_start + (wve - src_start) * speed
                        if wte > wts:
                            word_cues.append({"text": wt, "start_sec": round(max(0.0, wts), 3), "end_sec": round(max(0.0, wte), 3)})
            except Exception:
                continue

    transcript: Optional[str] = None
    source_used = source
    if lines:
        transcript = "\n".join(lines)
        source_used = source
    else:
        transcript, source_used, _meta = build_transcript(timeline, max_chars)

    meta: Dict[str, Any] = {
        "fps": fps_value,
        "start_frame": start_frame,
        "line_count": 0,
        "truncated": False,
        "source": source_used,
        "chars": 0,
        "word_cues": word_cues[:5000],
    }
    if transcript:
        meta["chars"] = len(transcript)
        meta["line_count"] = len(transcript.splitlines())
        if len(transcript) > max_chars:
            cut_at = transcript.rfind("\n", 0, max_chars)
            transcript = transcript[: cut_at if cut_at > 0 else max_chars]
            meta["truncated"] = True
            meta["chars"] = len(transcript)

    return transcript, source_used, meta


def build_transcript(
    timeline: Any, max_chars: int = DEFAULT_MAX_TRANSCRIPT_CHARS
) -> Tuple[Optional[str], str, Dict[str, Any]]:
    """Build a timestamped transcript from subtitles, falling back to clip names."""
    fps = timeline_fps(timeline)
    try:
        start_frame = int(timeline.GetStartFrame() or 0)
    except Exception:
        start_frame = 0

    lines: List[str] = []
    source = "subtitles"

    try:
        subtitle_tracks = int(timeline.GetTrackCount("subtitle") or 0)
    except Exception:
        subtitle_tracks = 0

    for track in range(1, subtitle_tracks + 1):
        try:
            items = timeline.GetItemListInTrack("subtitle", track) or []
        except Exception:
            continue
        for item in items:
            text = item_text(item)
            if not text:
                continue
            try:
                start_sec = round((float(item.GetStart()) - start_frame) / fps, 2)
                end_sec = round((float(item.GetEnd()) - start_frame) / fps, 2)
            except Exception:
                continue
            if end_sec <= start_sec:
                continue
            lines.append(f"[{max(0.0, start_sec):.2f}s - {max(0.0, end_sec):.2f}s] {text}")

    if not lines:
        source = "clip_names"
        try:
            items = timeline.GetItemListInTrack("video", 1) or []
        except Exception:
            items = []
        for item in items:
            try:
                name = as_text(item.GetName())
                if not name:
                    continue
                start_sec = round((float(item.GetStart()) - start_frame) / fps, 2)
                end_sec = round((float(item.GetEnd()) - start_frame) / fps, 2)
            except Exception:
                continue
            if end_sec <= start_sec:
                continue
            lines.append(f"[{max(0.0, start_sec):.2f}s - {max(0.0, end_sec):.2f}s] Clip: {name}")

    meta: Dict[str, Any] = {
        "fps": fps,
        "start_frame": start_frame,
        "line_count": len(lines),
        "truncated": False,
        "source": source,
        "chars": 0,
    }

    if not lines:
        return None, source, meta

    transcript = "\n".join(lines)
    meta["chars"] = len(transcript)

    if len(transcript) > max_chars:
        cut_at = transcript.rfind("\n", 0, max_chars)
        transcript = transcript[: cut_at if cut_at > 0 else max_chars]
        meta["truncated"] = True
        meta["chars"] = len(transcript)

    return transcript, source, meta


def unique_timeline_name(project: Any, base: str) -> str:
    """Resolve rejects duplicate timeline names, so find a free one."""
    existing = set()
    try:
        count = int(project.GetTimelineCount() or 0)
    except Exception:
        count = 0
    for index in range(1, count + 1):
        try:
            timeline = project.GetTimelineByIndex(index)
            if timeline:
                existing.add(timeline.GetName())
        except Exception:
            continue
    if base not in existing:
        return base
    for suffix in range(2, 1000):
        candidate = f"{base}_{suffix}"
        if candidate not in existing:
            return candidate
    return f"{base}_{int(time.time())}"


def configure_vertical_timeline(timeline: Any) -> bool:
    """Make a 1080x1920 timeline that crops 16:9 sources instead of letterboxing."""
    settings = {
        "useCustomSettings": "1",
        "timelineResolutionWidth": "1080",
        "timelineResolutionHeight": "1920",
        "timelineInputResMismatchBehavior": "scaleToCrop",
    }
    try:
        if hasattr(timeline, "SetSettings") and timeline.SetSettings(settings):
            return True
    except Exception:
        pass

    # Fallback for older Resolve builds / APIs without Timeline.SetSettings().
    ok = True
    for key, value in settings.items():
        try:
            if not timeline.SetSetting(key, value):
                ok = False
        except Exception:
            ok = False
    return ok


def _srt_timestamp(seconds: float) -> str:
    ms = max(0, int(round(float(seconds) * 1000)))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def _vtt_timestamp(seconds: float) -> str:
    return _srt_timestamp(seconds).replace(",", ".")


def render_srt(captions: List[Dict[str, Any]]) -> str:
    lines: List[str] = []
    for i, cap in enumerate(captions, 1):
        start = _srt_timestamp(float(cap.get("start_sec", 0.0)))
        end = _srt_timestamp(float(cap.get("end_sec", 0.0)))
        text = as_text(cap.get("text")).strip()
        if not text:
            continue
        lines.extend([str(i), f"{start} --> {end}", text, ""])
    return "\n".join(lines).strip() + ("\n" if lines else "")


def render_vtt(captions: List[Dict[str, Any]]) -> str:
    body = []
    for cap in captions:
        start = _vtt_timestamp(float(cap.get("start_sec", 0.0)))
        end = _vtt_timestamp(float(cap.get("end_sec", 0.0)))
        text = as_text(cap.get("text")).strip()
        if not text:
            continue
        body.extend([f"{start} --> {end}", text, ""])
    return "WEBVTT\n\n" + "\n".join(body).strip() + ("\n" if body else "")

def chunk_caption_text(text: str, max_words: int = 3) -> List[str]:
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return []
    chunks: List[str] = []
    cur: List[str] = []
    for w in words:
        cur.append(w)
        if len(cur) >= max_words or re.search(r"[.!?,;:]$", w):
            chunks.append(" ".join(cur).strip())
            cur = []
    if cur:
        chunks.append(" ".join(cur).strip())
    return chunks


def _auto_captions_from_meta(meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    cues = meta.get("word_cues") or []
    if isinstance(cues, list) and cues:
        caps = []
        buf = []
        for w in cues:
            wt = as_text((w or {}).get("text"))
            ws = as_float((w or {}).get("start_sec"))
            we = as_float((w or {}).get("end_sec"))
            if not wt or ws is None or we is None or we <= ws:
                continue
            buf.append({"text": wt, "start_sec": ws, "end_sec": we})
            if len(buf) >= 6:
                caps.append({"text": " ".join(x["text"] for x in buf), "start_sec": round(buf[0]["start_sec"],3), "end_sec": round(buf[-1]["end_sec"],3), "words": list(buf)})
                buf = []
        if buf:
            caps.append({"text": " ".join(x["text"] for x in buf), "start_sec": round(buf[0]["start_sec"],3), "end_sec": round(buf[-1]["end_sec"],3), "words": list(buf)})
        return caps[:MAX_CAPTIONS]
    # fallback: parse transcript lines [12.34s - 15.67s] text
    transcript = as_text(meta.get("transcript"))
    caps = []
    for line in transcript.splitlines():
        m = re.match(r"^\[(\d+(?:\.\d+)?)s\s*-\s*(\d+(?:\.\d+)?)s\]\s*(.+)$", line.strip())
        if not m:
            continue
        caps.append({"text": m.group(3).strip(), "start_sec": float(m.group(1)), "end_sec": float(m.group(2))})
        if len(caps) >= MAX_CAPTIONS:
            break
    return caps


def make_dynamic_captions(
    captions: List[Dict[str, Any]], max_words: int = 3
) -> List[Dict[str, Any]]:
    """Split captions into short, fast-changing chunks for dynamic reel captions."""
    out: List[Dict[str, Any]] = []
    for cap in captions:
        text = as_text(cap.get("text")).strip()
        start = float(cap.get("start_sec", 0.0) or 0.0)
        end = float(cap.get("end_sec", 0.0) or 0.0)
        if not text or end <= start:
            continue
        words = cap.get("words")
        if isinstance(words, list) and words:
            buf = []
            for w in words:
                wt = as_text((w or {}).get("text") or (w or {}).get("word"))
                ws = as_float((w or {}).get("start_sec"))
                we = as_float((w or {}).get("end_sec"))
                if not wt or ws is None or we is None or we <= ws:
                    continue
                buf.append({"text": wt, "start_sec": ws, "end_sec": we})
                if len(buf) >= max_words:
                    out.append({"text": " ".join(x["text"] for x in buf).strip(), "start_sec": round(buf[0]["start_sec"], 3), "end_sec": round(buf[-1]["end_sec"], 3)})
                    buf = []
            if buf:
                out.append({"text": " ".join(x["text"] for x in buf).strip(), "start_sec": round(buf[0]["start_sec"], 3), "end_sec": round(buf[-1]["end_sec"], 3)})
            if len(out) > 0:
                continue
        chunks = chunk_caption_text(text, max_words=max_words)
        if not chunks:
            continue
        total = max(1, len(chunks))
        span = end - start
        for i, chunk in enumerate(chunks):
            cstart = start + (span * i / total)
            cend = start + (span * (i + 1) / total)
            if cend - cstart < 0.25:
                cend = min(end, cstart + 0.25)
            out.append({"text": chunk, "start_sec": round(cstart, 3), "end_sec": round(cend, 3)})
    return out



def proofread_caption_texts(
    texts: List[str],
    model: Any = None,
    tokenizer: Any = None,
    language_mode: str = "mixed_hi_en",
) -> List[str]:
    """Best-effort proofreading: fix spelling/punctuation, keep same language/meaning."""
    if not texts or model is None or tokenizer is None:
        return texts
    try:
        from mlx_lm import generate
    except Exception:
        return texts
    if language_mode == "hi":
        lang_rule = (
            "Target language: Hindi. Write Hindi in Devanagari script only. "
            "Do not use Roman script for Hindi words except proper nouns/acronyms."
        )
    elif language_mode == "en":
        lang_rule = (
            "Target language: English. Write English in Roman script only."
        )
    else:
        lang_rule = (
            "Target languages: Hindi and English (mixed allowed). "
            "Write Hindi in Devanagari script. Write English in Roman script. "
            "When both are used, keep script consistency: Hindi words in Devanagari, "
            "English words/acronyms in Roman. Do not mix scripts within the same word."
        )
    prompt = (
        "Proofread these caption lines. Fix spelling, punctuation, and casing only. "
        "Keep the same meaning. Do not translate. Do not add or remove facts. "
        + lang_rule + " "
        "Return ONLY a JSON array of strings in the same order.\n\n"
        + json.dumps(texts, ensure_ascii=False)
    )
    try:
        out = generate(
            model,
            tokenizer,
            prompt=prompt,
            max_tokens=min(1024, 64 * max(1, len(texts))),
            verbose=False,
        )
        fixed, _ = json.JSONDecoder().raw_decode(out[out.find("[") :]) if "[" in out else (None, None)
        if isinstance(fixed, list) and len(fixed) == len(texts):
            cleaned = []
            for t in fixed:
                cleaned.append(as_text(t) if isinstance(t, str) else "")
            if all(cleaned):
                return cleaned
    except Exception:
        return texts
    return texts


def _ass_timestamp(seconds: float) -> str:
    ms = max(0, int(round(float(seconds) * 1000)))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, cs = divmod(rem, 1000)
    return f"{h}:{m:02d}:{s:02d}.{cs // 10:02d}"


def _ass_escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def _highlight_caption_text(text: str) -> str:
    words = [w for w in re.split(r"(\s+)", (text or "").strip()) if w]
    out = []
    for w in words:
        if w.isspace():
            out.append(w); continue
        clean = re.sub(r"^[^\w#@]+|[^\w%]+$", "", w, flags=re.UNICODE)
        is_kw = bool(re.search(r"\d", clean)) or len(clean) >= 7 or clean.isupper() and len(clean) > 2
        token = _ass_escape(w)
        if is_kw and clean:
            out.append(r"{\c&H00A3FF&\b1}" + token + r"{\r}")
        else:
            out.append(token)
    return "".join(out).strip()


def render_ass(captions: List[Dict[str, Any]]) -> str:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Reel,Arial Black,76,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,0,2,80,80,220,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.rstrip()]
    for cap in captions:
        text = as_text(cap.get("text")).replace("\n", " ").strip()
        if not text:
            continue
        start = _ass_timestamp(float(cap.get("start_sec", 0.0)))
        end = _ass_timestamp(float(cap.get("end_sec", 0.0)))
        lines.append(f"Dialogue: 0,{start},{end},Reel,,0,0,0,,{_highlight_caption_text(text)}")
    return "\n".join(lines) + "\n"


def export_captions(
    captions: List[Dict[str, Any]], out_dir: Optional[Path] = None
) -> Dict[str, str]:
    out = Path(out_dir) if out_dir else (Path.home() / ".omcut" / "captions")
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    srt_path = out / f"captions_{stamp}.srt"
    vtt_path = out / f"captions_{stamp}.vtt"
    dynamic = make_dynamic_captions(captions)
    dyn_srt = out / f"captions_dynamic_{stamp}.srt"
    dyn_vtt = out / f"captions_dynamic_{stamp}.vtt"
    dyn_ass = out / f"captions_dynamic_{stamp}.ass"
    srt_path.write_text(render_srt(captions), encoding="utf-8")
    vtt_path.write_text(render_vtt(captions), encoding="utf-8")
    dyn_srt.write_text(render_srt(dynamic), encoding="utf-8")
    dyn_vtt.write_text(render_vtt(dynamic), encoding="utf-8")
    dyn_ass.write_text(render_ass(dynamic), encoding="utf-8")
    return {
        "srt": str(srt_path),
        "vtt": str(vtt_path),
        "dynamic_srt": str(dyn_srt),
        "dynamic_vtt": str(dyn_vtt),
        "dynamic_ass": str(dyn_ass),
    }


def build_reel_scorecard(plan: Dict[str, Any]) -> Dict[str, Any]:
    reels = []
    for i, s in enumerate(plan.get("shorts", []) or [], 1):
        start = float(s.get("start_sec", 0) or 0)
        end = float(s.get("end_sec", 0) or 0)
        duration = max(0.0, end - start)
        has_hook = bool(as_text(s.get("recommended_hook")) or as_text(s.get("on_screen_text")))
        has_caption = bool(as_text(s.get("caption")))
        has_cta = bool(as_text(s.get("cta")))
        has_hashtags = bool(s.get("hashtags"))
        has_cover = bool(as_text(s.get("cover_headline")))
        viral_score = s.get("viral_score")
        checks = {
            "duration_15_60s": 15 <= duration <= 60,
            "has_hook": has_hook,
            "has_caption": has_caption,
            "has_cta": has_cta,
            "has_hashtags": has_hashtags,
            "has_cover": has_cover,
        }
        passed = sum(1 for v in checks.values() if v)
        reels.append({
            "reel": i,
            "title": s.get("title"),
            "duration_sec": round(duration, 2),
            "viral_score": viral_score,
            "checks": checks,
            "scorecard": f"{passed}/{len(checks)}",
            "needs_review": bool(s.get("needs_review")),
        })
    return {"summary": plan.get("summary"), "reels": reels}


def export_production_brief(plan: Dict[str, Any], out_dir: Optional[Path] = None) -> str:
    out = Path(out_dir) if out_dir else (Path.home() / ".omcut" / "briefs")
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    brief = dict(plan)
    brief["scorecard"] = build_reel_scorecard(plan)
    path = out / f"reels_brief_{stamp}.json"
    path.write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    score_path = out / f"reels_scorecard_{stamp}.json"
    score_path.write_text(json.dumps(brief["scorecard"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return str(path)


def _iter_media_pool_items(folder: Any) -> List[Any]:
    items: List[Any] = []
    if folder is None:
        return items
    try:
        clips = folder.GetClipList() or []
    except Exception:
        clips = []
    items.extend(clips)
    try:
        subfolders = folder.GetSubFolderList() or []
    except Exception:
        subfolders = []
    for sub in subfolders:
        items.extend(_iter_media_pool_items(sub))
    return items


def _is_audio_item(media_pool_item: Any) -> bool:
    try:
        props = media_pool_item.GetClipProperty() or {}
    except Exception:
        props = {}
    for key in ("Type", "Clip Type", "type"):
        val = as_text(props.get(key)).lower()
        if "audio" in val:
            return True
    try:
        audio_ch = as_text(props.get("Audio Ch"))
        video = as_text(props.get("Video Codec"))
        if audio_ch and audio_ch not in ("0", "") and not video:
            return True
    except Exception:
        pass
    return False


def find_media_pool_audio_item(project: Any, query: str) -> Optional[Any]:
    q = as_text(query).lower()
    if not q:
        return None
    try:
        root = project.GetMediaPool().GetRootFolder()
    except Exception:
        return None
    best = None
    for item in _iter_media_pool_items(root):
        try:
            name = as_text(item.GetName()).lower()
        except Exception:
            name = ""
        if not name or not _is_audio_item(item):
            continue
        if q == name or q in name or name in q:
            return item
        if best is None and any(tok and tok in name for tok in q.replace("_", " ").split()):
            best = item
    return best


def which_tool(name: str) -> Optional[str]:
    return shutil.which(name)


def run_cmd(cmd: List[str], timeout: int = 300) -> Tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as exc:
        return 1, "", str(exc)


def ffmpeg_loudnorm(input_path: str, output_path: str) -> Tuple[bool, str]:
    ffmpeg = which_tool("ffmpeg")
    if not ffmpeg:
        return False, "ffmpeg not found"
    cmd = [ffmpeg, "-y", "-i", input_path, "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:v", "copy", output_path]
    code, _, err = run_cmd(cmd, timeout=1800)
    if code == 0 and os.path.exists(output_path):
        return True, output_path
    return False, (err or "ffmpeg loudnorm failed")[-400:]


def extract_audio(input_path: str, output_wav: str) -> Tuple[bool, str]:
    ffmpeg = which_tool("ffmpeg")
    if not ffmpeg:
        return False, "ffmpeg not found"
    cmd = [ffmpeg, "-y", "-i", input_path, "-vn", "-ac", "1", "-ar", "16000", output_wav]
    code, _, err = run_cmd(cmd, timeout=1800)
    if code == 0 and os.path.exists(output_wav):
        return True, output_wav
    return False, (err or "ffmpeg extract audio failed")[-400:]


def transcribe_with_mlx_whisper(media_path: str, model: str = "mlx-community/whisper-large-v3-turbo") -> Tuple[Optional[Dict[str, Any]], str]:
    # Best-effort local transcription via mlx_whisper (if installed).
    try:
        import mlx_whisper  # type: ignore
    except Exception as exc:
        return None, f"mlx_whisper not installed: {exc}"
    try:
        result = mlx_whisper.transcribe(media_path, path_or_hf_repo=model, word_timestamps=True)
        return result if isinstance(result, dict) else None, "ok"
    except Exception as exc:
        return None, str(exc)


def transcript_from_whisper_result(result: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    lines = []
    captions = []
    word_cues = []
    for seg in result.get("segments", []) or []:
        if not isinstance(seg, dict):
            continue
        text = as_text(seg.get("text"))
        start = float(seg.get("start") or 0.0)
        end = float(seg.get("end") or 0.0)
        if not text or end <= start:
            continue
        lines.append(f"[{start:.2f}s - {end:.2f}s] {text}")
        cap = {"text": text, "start_sec": round(start,3), "end_sec": round(end,3)}
        words = []
        for w in seg.get("words", []) or []:
            if not isinstance(w, dict):
                continue
            wt = as_text(w.get("word") or w.get("text"))
            ws = as_float(w.get("start")); we = as_float(w.get("end"))
            if wt and ws is not None and we is not None and we > ws:
                words.append({"text": wt, "start_sec": round(ws,3), "end_sec": round(we,3)})
                word_cues.append(words[-1])
        if words:
            cap["words"] = words
        captions.append(cap)
    return "\n".join(lines), captions, word_cues


def improve_audio_quality(timeline: Any) -> List[str]:
    """Best-effort audio cleanup using available Resolve scripting properties."""
    actions = []
    try:
        track_count = int(timeline.GetTrackCount("audio") or 0)
    except Exception:
        track_count = 0
    touched = 0
    for t in range(1, track_count + 1):
        try:
            items = timeline.GetItemListInTrack("audio", t) or []
        except Exception:
            items = []
        for item in items:
            try:
                gain = item.GetProperty("Gain") if hasattr(item, "GetProperty") else None
                g = float(gain) if gain is not None else 0.0
                if (g < -20 or g > 12) and hasattr(item, "SetProperty"):
                    item.SetProperty("Gain", "0")
                    touched += 1
            except Exception:
                continue
    if track_count:
        actions.append(f"Audio quality pass: checked {track_count} audio track(s), adjusted {touched} clip(s).")
    else:
        actions.append("Audio quality pass: no audio tracks found.")
    return actions


def apply_lut_to_video_items(timeline: Any, lut_path: str, node_index: int = 1) -> Tuple[int, str]:
    """Apply a LUT to all video items on track 1. Returns (count, message)."""
    if not lut_path:
        return 0, "No LUT path provided."
    if not os.path.exists(lut_path):
        return 0, f"LUT path not found: {lut_path}"
    try:
        items = timeline.GetItemListInTrack("video", 1) or []
    except Exception:
        items = []
    applied = 0
    for item in items:
        try:
            ok = item.SetLUT(int(node_index), lut_path)
            if ok:
                applied += 1
        except Exception:
            continue
    if applied:
        return applied, f"Applied LUT to {applied} clip(s): {lut_path}"
    return 0, f"LUT could not be applied (checked {len(items)} clip(s)): {lut_path}"


def add_marker(timeline: Any, frame: int, color: str, name: str, note: str, duration: int) -> bool:
    try:
        return bool(timeline.AddMarker(int(frame), color, name, note, max(1, int(duration))))
    except TypeError:
        pass
    except Exception:
        return False
    try:
        return bool(timeline.AddMarker(int(frame), color, name, note))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Desktop app
# ---------------------------------------------------------------------------


class OMCutApp:
    def __init__(
        self,
        root: Any,
        model_id: str = DEFAULT_MODEL,
        max_transcript_chars: int = DEFAULT_MAX_TRANSCRIPT_CHARS,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        if tk is None:
            raise RuntimeError(f"tkinter is unavailable: {TK_IMPORT_ERROR}")

        self.root = root
        self.model_id = model_id
        self.max_transcript_chars = max(1000, int(max_transcript_chars))
        self.max_tokens = max(128, int(max_tokens))

        self.model = None
        self.tokenizer = None
        self.model_error: Optional[str] = None
        self.resolve = None
        self.project = None
        self._busy = False
        self.last_plan: Optional[Dict[str, Any]] = None
        self.last_smart_reframe: bool = False
        self.last_apply_cuts: bool = False
        self.last_meta: Dict[str, Any] = {}

        self.root.title("OMCut (Apple MLX + Resolve Studio)")
        self.root.geometry("980x860")
        self.root.minsize(720, 640)
        self.root.attributes("-topmost", True)
        # 3-color palette only (brand/UX): deep navy + off-white + sky blue.
        # Blue is consistently the most trusted/preferred brand color; navy+white is a
        # premium, high-readability SaaS/product combo with strong user familiarity.
        self._bg = "#0F172A"  # RGB(15,23,42)  deep navy
        self._fg = "#F8FAFC"  # RGB(248,250,252) off-white
        self._accent = "#38BDF8"  # RGB(56,189,248) sky blue
        self.root.configure(bg=self._bg)
        try:
            self.root.columnconfigure(0, weight=1)
            self.root.rowconfigure(0, weight=1)
        except Exception:
            pass
        accent = tk.Frame(self.root, bg=self._accent, height=4, bd=0)
        accent.pack(fill=tk.X, side=tk.TOP, anchor="nw")

        self._build_ui()
        self._start_model_load()

    # -- UI ---------------------------------------------------------------

    def _build_ui(self) -> None:
        bg = self._bg
        fg = self._fg
        accent = self._accent

        header = tk.Label(
            self.root,
            text="OMCut",
            font=("Helvetica", 18, "bold"),
            bg=bg,
            fg=fg,
        )
        header.pack(pady=(14, 0))

        sub = tk.Label(
            self.root,
            text="Local AI editor for DaVinci Resolve",
            font=("Helvetica", 10),
            bg=bg,
            fg=fg,
        )
        sub.pack(pady=(2, 6))

        self.status_var = tk.StringVar(value="Starting local model...")
        status_row = tk.Frame(self.root, bg=bg)
        status_row.pack(fill=tk.X, padx=14, pady=(0, 8))
        status_dot = tk.Label(status_row, text="●", font=("Helvetica", 11), bg=bg, fg=accent)
        status_dot.pack(side=tk.LEFT)
        self._status_label = tk.Label(
            status_row,
            textvariable=self.status_var,
            font=("Helvetica", 10),
            bg=bg,
            fg=accent,
            wraplength=760,
            justify=tk.LEFT,
            anchor="w",
        )
        self._status_label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))

        actions_label = tk.Label(
            self.root,
            text="QUICK ACTIONS",
            font=("Helvetica", 9, "bold"),
            bg=bg,
            fg=accent,
        )
        actions_label.pack(anchor="w", padx=16, pady=(2, 4))

        self._button_frame = tk.Frame(self.root, bg=bg)
        self._button_frame.pack(fill=tk.X, padx=12, pady=(0, 4))
        for c in range(3):
            self._button_frame.grid_columnconfigure(c, weight=1, uniform="actions")

        self.action_buttons: List[Any] = []
        self._action_specs = [
            ("Find 3 Viral Hooks (9:16)", lambda: self.send_preset(
                "Find the 3 strongest viral hooks (20-45s each) and build 9:16 "
                "vertical sub-timelines.")),
            ("Cut Mistakes & Add B-Roll", lambda: self.send_preset(
                "Identify repeated takes, verbal mistakes, and long gaps to remove, "
                "and add B-roll markers every 5 seconds.")),
            ("Viral Reels Plan", lambda: self.send_preset(PRESETS["viral_reels"])),
            ("Run Saved Default", self.run_default_prompt),
            ("Save Prompt as Default", self.save_default_prompt),
            ("Apply Needs-Review Items", self.apply_pending_review),
            ("Review Items", self.open_review_panel),
        ]
        for label, cmd in self._action_specs:
            self._add_action_button(self._button_frame, label, cmd)
        self._layout_action_buttons()
        self.root.bind("<Configure>", self._on_window_resize)

        self.smart_reframe_var = tk.BooleanVar(value=False)
        self.smart_reframe_check = tk.Checkbutton(
            self.root,
            text="Smart Reframe shorts (slower; Resolve 21+)",
            variable=self.smart_reframe_var,
            bg=bg,
            fg=fg,
            activebackground=bg,
            activeforeground=accent,
            selectcolor=bg,
            font=("Helvetica", 10),
            highlightthickness=0,
        )
        self.smart_reframe_check.pack(anchor="w", padx=14, pady=(2, 0))
        self.apply_cuts_var = tk.BooleanVar(value=False)
        self.apply_cuts_check = tk.Checkbutton(
            self.root,
            text="Apply cut deletions on duplicate (conservative)",
            variable=self.apply_cuts_var,
            bg=bg,
            fg=fg,
            activebackground=bg,
            activeforeground=accent,
            selectcolor=bg,
            font=("Helvetica", 10),
            highlightthickness=0,
        )
        self.apply_cuts_check.pack(anchor="w", padx=14, pady=(0, 0))
        self.proofread_captions_var = tk.BooleanVar(value=True)
        self.proofread_captions_check = tk.Checkbutton(
            self.root,
            text="Proofread captions (same language)",
            variable=self.proofread_captions_var,
            bg=bg,
            fg=fg,
            activebackground=bg,
            activeforeground=accent,
            selectcolor=bg,
            font=("Helvetica", 10),
            highlightthickness=0,
        )
        self.proofread_captions_check.pack(anchor="w", padx=14, pady=(0, 2))
        lang_row = tk.Frame(self.root, bg=bg)
        lang_row.pack(anchor="w", padx=14, pady=(0, 6))
        tk.Label(lang_row, text="Caption language:", bg=bg, fg=fg, font=("Helvetica", 9)).pack(side=tk.LEFT)
        self.caption_lang_var = tk.StringVar(value=as_text(_SETTINGS.get("caption_language")) or "mixed_hi_en")
        lang_menu = tk.OptionMenu(lang_row, self.caption_lang_var, "mixed_hi_en", "hi", "en")
        lang_menu.config(bg=bg, fg=fg, highlightthickness=0, relief=tk.FLAT)
        lang_menu.pack(side=tk.LEFT, padx=(6, 0))

        log_label = tk.Label(
            self.root,
            text="SESSION",
            font=("Helvetica", 9, "bold"),
            bg=bg,
            fg=accent,
        )
        log_label.pack(anchor="w", padx=16, pady=(0, 4))

        self.chat_log = scrolledtext.ScrolledText(
            self.root,
            wrap=tk.WORD,
            bg=bg,
            fg=fg,
            font=("Menlo", 10),
            relief=tk.FLAT,
            padx=10,
            pady=10,
            height=18,
            insertbackground=accent,
            selectbackground=accent,
            selectforeground=bg,
            highlightthickness=1,
            highlightbackground=accent,
            highlightcolor=accent,
        )
        self.chat_log.pack(expand=True, fill=tk.BOTH, padx=12, pady=(0, 8))
        # 3-color palette only (bg/fg/accent): differentiate by sender+style
        # System = fg, You = accent, OMCut(AI) = accent label feel via underline on sender
        self.chat_log.tag_config("System", foreground=fg)
        self.chat_log.tag_config("You", foreground=accent)
        self.chat_log.tag_config("AI", foreground=accent)
        self.chat_log.tag_config("AI_body", foreground=fg)
        self.chat_log.tag_config("Warn", foreground=accent)
        self.chat_log.insert(
            tk.END,
            "1. Open a timeline in DaVinci Resolve Studio.\n"
            "2. Run Timeline > AI Tools > Create Subtitles from Audio.\n"
            "3. Click a preset above or type an edit instruction below.\n\n"
            "The original timeline is never edited directly. OMCut duplicates it first.\n\n",
        )
        self.chat_log.config(state=tk.DISABLED)

        input_frame = tk.Frame(self.root, bg=bg)
        input_frame.pack(fill=tk.X, padx=12, pady=(0, 12))

        self.prompt_entry = tk.Entry(
            input_frame,
            bg=bg,
            fg=fg,
            insertbackground=accent,
            font=("Helvetica", 11),
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=accent,
            highlightcolor=accent,
        )
        self.prompt_entry.pack(side=tk.LEFT, expand=True, fill=tk.X, ipady=7, padx=(0, 8))
        self.prompt_entry.bind("<Return>", lambda _event: self.on_send())
        if DEFAULT_PROMPT:
            self.prompt_entry.insert(0, DEFAULT_PROMPT)

        self.send_btn = tk.Button(
            input_frame,
            text="Run Edit",
            command=self.on_send,
            bg=accent,
            fg=bg,
            activebackground=fg,
            activeforeground=bg,
            font=("Helvetica", 10, "bold"),
            relief=tk.FLAT,
            padx=16,
            pady=7,
        )
        self.send_btn.pack(side=tk.RIGHT)

    def _add_action_button(self, parent: Any, text: str, command: Any) -> Any:
        bg = self._bg
        fg = self._fg
        accent = self._accent
        # Use accent background + dark text for reliable contrast (mac Tk buttons can ignore bg).
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=accent,
            fg=bg,
            activebackground=fg,
            activeforeground=bg,
            font=("Helvetica", 10, "bold"),
            relief=tk.FLAT,
            padx=10,
            pady=8,
            wraplength=260,
            justify=tk.CENTER,
            highlightthickness=0,
            highlightbackground=accent,
        )
        self.action_buttons.append(button)
        return button

    def _layout_action_buttons(self) -> None:
        # Responsive grid: 3 cols on wide windows, 2 on narrow.
        width = 980
        try:
            width = int(self.root.winfo_width() or 980)
        except Exception:
            pass
        cols = 2 if width < 860 else 3
        for c in range(3):
            self._button_frame.grid_columnconfigure(c, weight=(1 if c < cols else 0), uniform="actions")
        # rebuild grid placement
        for i, btn in enumerate(self.action_buttons):
            row, col = divmod(i, cols)
            btn.grid_configure(row=row, column=col, sticky="nsew", padx=4, pady=4)
        self._action_cols = cols

    def _on_window_resize(self, event: Any = None) -> None:
        # Only react to root window resize events.
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        try:
            width = int(self.root.winfo_width() or 980)
        except Exception:
            return
        # Update status wraplength dynamically.
        if hasattr(self, "_status_label"):
            try:
                self._status_label.configure(wraplength=max(300, width - 80))
            except Exception:
                pass
        # Reflow action buttons when crossing breakpoint.
        desired = 2 if width < 860 else 3
        if getattr(self, "_action_cols", 3) != desired:
            self._layout_action_buttons()

    def log(self, sender: str, text: str) -> None:
        if threading.current_thread() is not threading.main_thread():
            try:
                self.root.after(0, self.log, sender, text)
            except Exception:
                pass
            return
        try:
            self.chat_log.config(state=tk.NORMAL)
            tag = (
                "AI"
                if sender == "OMCut AI"
                else ("Warn" if sender.startswith("Plan warning") else sender)
            )
            if tag == "AI":
                self.chat_log.insert(tk.END, f"{sender}:\n", "AI")
                self.chat_log.insert(tk.END, f"{text}\n\n", "AI_body")
            else:
                self.chat_log.insert(tk.END, f"{sender}:\n{text}\n\n", tag)
            self.chat_log.see(tk.END)
            self.chat_log.config(state=tk.DISABLED)
        except Exception:
            pass

    def set_status(self, text: str) -> None:
        if threading.current_thread() is not threading.main_thread():
            try:
                self.root.after(0, self.set_status, text)
            except Exception:
                pass
            return
        try:
            self.status_var.set(text)
        except Exception:
            pass

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for button in self.action_buttons:
            button.config(state=state)
        self.send_btn.config(state=state)
        self.smart_reframe_check.config(state=state)
        self.apply_cuts_check.config(state=state)
        self.proofread_captions_check.config(state=state)

    # -- Model ------------------------------------------------------------

    def _start_model_load(self) -> None:
        self.set_status("Loading local model (first run downloads several GB)...")
        threading.Thread(target=self.load_mlx_model, daemon=True).start()

    def load_mlx_model(self) -> None:
        try:
            from mlx_lm import load

            resolved = resolve_model(self.model_id)
            label = Path(resolved).name if Path(resolved).is_dir() else resolved
            self.set_status(f"Loading {label} onto the Apple GPU...")
            if resolved != self.model_id:
                self.log("System", f"Model path: {resolved}")
            model, tokenizer = load(resolved)
            self.model = model
            self.tokenizer = tokenizer
            self.set_status("Ready - running 100% locally on the Apple GPU")
        except Exception as exc:
            self.model_error = str(exc)
            self.set_status("Model failed to load - see the log")
            self.log(
                "System",
                "MLX model failed to load:\n"
                f"{exc}\n\n"
                "For 8 GB machines, try the 3B model:\n"
                "OMCUT_MODEL=mlx-community/Qwen2.5-Coder-3B-Instruct-4bit "
                "python3 omcut_resolve.py",
            )

    # -- Resolve connection ----------------------------------------------

    def connect_resolve(self) -> Tuple[Any, Any, Optional[str]]:
        if dvr is None:
            return (
                None,
                None,
                "DaVinciResolveScript could not be imported "
                f"({DVR_IMPORT_ERROR}). Confirm Resolve Studio is installed.",
            )

        try:
            resolve = dvr.scriptapp("Resolve")
        except Exception as exc:
            return None, None, f"Could not call Resolve's scripting API: {exc}"

        if not resolve:
            return (
                None,
                None,
                "Could not connect to Resolve. Set Preferences > System > General > "
                "External scripting using = Local, then restart Resolve.",
            )

        try:
            project = resolve.GetProjectManager().GetCurrentProject()
        except Exception as exc:
            return None, None, f"Could not read the current project: {exc}"

        if not project:
            return None, None, "No active project is open in DaVinci Resolve Studio."

        try:
            timeline = project.GetCurrentTimeline()
        except Exception as exc:
            return None, None, f"Could not read the current timeline: {exc}"

        if not timeline:
            return None, None, "No active timeline is open in DaVinci Resolve Studio."

        self.resolve = resolve
        self.project = project
        return timeline, project, None

    def get_timeline_transcript(
        self,
        corrections: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[Optional[str], Optional[str], Dict[str, Any]]:
        timeline, _project, error = self.connect_resolve()
        if error:
            return None, error, {}

        try:
            transcript, source, meta = build_transcript_from_resolve(
                timeline, self.max_transcript_chars, corrections
            )
            if not transcript:
                transcript, source, meta = build_transcript(timeline, self.max_transcript_chars)
        except Exception as exc:
            return None, f"Could not read the timeline transcript: {exc}", {}

        if not transcript:
            return (
                None,
                "No transcript was found. Add clips and generate a transcription, or run "
                "Timeline > AI Tools > Create Subtitles from Audio, or add a local ASR provider.",
                meta,
            )

        meta["timeline"] = timeline.GetName()
        meta["project"] = self.project.GetName() if self.project else ""
        meta["source"] = source
        return transcript, None, meta

    # -- Chat flow --------------------------------------------------------

    def send_preset(self, text: str) -> None:
        self.prompt_entry.delete(0, tk.END)
        self.prompt_entry.insert(0, text)
        self.on_send()

    def run_default_prompt(self) -> None:
        prompt = as_text(_SETTINGS.get("default_prompt")) or DEFAULT_PROMPT
        if not prompt:
            self.log("System", "No saved default prompt. Type a prompt and click 'Save Prompt as Default'.")
            return
        self.send_preset(prompt)

    def save_default_prompt(self) -> None:
        prompt = self.prompt_entry.get().strip()
        if not prompt:
            self.log("System", "Type a prompt first, then click 'Save Prompt as Default'.")
            return
        _SETTINGS["default_prompt"] = prompt
        try:
            _save_settings(_SETTINGS)
            self.log("System", f"Saved default prompt to {SETTINGS_PATH}")
        except Exception as exc:
            self.log("System", f"Could not save default prompt: {exc}")

    def apply_pending_review(self) -> None:
        if self._busy:
            return
        if not self.last_plan:
            self.log("System", "No plan yet. Run an edit first.")
            return
        self.set_busy(True)
        self.set_status("Applying needs-review items on current timeline...")
        threading.Thread(target=self._run_pending_review, daemon=True).start()

    def _run_pending_review(self) -> None:
        try:
            actions = self.apply_resolve_edits(
                self.last_plan or {},
                smart_reframe=self.last_smart_reframe,
                duplicate_timeline=False,
                include_needs_review=True,
                only_needs_review=True,
                apply_cuts=self.last_apply_cuts,
            )
            self.log("OMCut AI", "\n".join(actions))
        except Exception as exc:
            traceback.print_exc()
            self.log("System", f"Something went wrong: {exc}")
        finally:
            self._finish_ui()

    def open_review_panel(self) -> None:
        if not self.last_plan:
            self.log("System", "No plan yet. Run an edit first.")
            return
        items = []
        for i, s in enumerate(self.last_plan.get("shorts", []) or [], 1):
            if s.get("needs_review"):
                items.append(("short", i-1, f"Short {i}: {s.get('title','')} ({s.get('start_sec')}-{s.get('end_sec')}s)"))
        for i, c in enumerate(self.last_plan.get("cuts_to_remove", []) or [], 1):
            if c.get("needs_review"):
                items.append(("cut", i-1, f"Cut {i}: {c.get('reason','')} ({c.get('start_sec')}-{c.get('end_sec')}s)"))
        if not items:
            self.log("System", "No needs-review items in the last plan.")
            return
        win = tk.Toplevel(self.root)
        win.title("OMCut Review")
        win.configure(bg=self._bg)
        tk.Label(win, text="Needs-review items", bg=self._bg, fg=self._fg, font=("Helvetica", 12, "bold")).pack(anchor="w", padx=12, pady=(10,6))
        vars_list = []
        wrap = 620
        try:
            wrap = max(360, int(self.root.winfo_width() or 700) - 120)
        except Exception:
            pass
        for _, _, label in items:
            v = tk.BooleanVar(value=True)
            cb = tk.Checkbutton(win, text=label, variable=v, bg=self._bg, fg=self._fg, selectcolor=self._bg, activebackground=self._bg, activeforeground=self._accent, anchor="w", justify="left", wraplength=wrap)
            cb.pack(fill="x", padx=12, pady=2)
            vars_list.append(v)
        def apply_selected():
            plan = json.loads(json.dumps(self.last_plan))
            # keep only selected review items as needs_review=true; others set false to skip
            si = 0
            for kind, idx, _ in items:
                selected = bool(vars_list[si].get())
                si += 1
                if kind == "short":
                    plan["shorts"][idx]["needs_review"] = selected
                else:
                    plan["cuts_to_remove"][idx]["needs_review"] = selected
            # non-selected needs_review items become false (skipped); selected stay true
            for kind in ("shorts", "cuts_to_remove"):
                for idx, obj in enumerate(plan.get(kind, []) or []):
                    if obj.get("needs_review") and not any(k==('short' if kind=='shorts' else 'cut') and i==idx and bool(v.get()) for (k,i,_),v in zip(items, vars_list)):
                        obj["needs_review"] = False
            win.destroy()
            self.last_plan = plan
            self.apply_pending_review()
        tk.Button(win, text="Apply Selected", command=apply_selected, bg=self._accent, fg=self._bg, relief=tk.FLAT, padx=10, pady=6).pack(pady=12)

    def on_send(self) -> None:
        if self._busy:
            return

        user_prompt = self.prompt_entry.get().strip()
        if not user_prompt:
            return
        if self.model is None or self.tokenizer is None:
            detail = self.model_error or "The local model is still loading."
            messagebox.showinfo("Model not ready", detail)
            return

        smart_reframe = bool(self.smart_reframe_var.get())
        apply_cuts = bool(self.apply_cuts_var.get())
        proofread_captions = bool(self.proofread_captions_var.get())
        caption_language = as_text(self.caption_lang_var.get()) or "mixed_hi_en"
        self.prompt_entry.delete(0, tk.END)
        self.log("You", user_prompt)
        self.set_busy(True)
        self.set_status("Analyzing the transcript on the Apple GPU...")
        threading.Thread(
            target=self.run_inference,
            args=(user_prompt, smart_reframe, apply_cuts, proofread_captions, caption_language),
            daemon=True,
        ).start()

    def _finish_ui(self) -> None:
        def done() -> None:
            if self.model is None:
                self.set_status("Model not loaded - see the log")
            else:
                self.set_status("Ready - running 100% locally on the Apple GPU")
            self.set_busy(False)

        try:
            self.root.after(0, done)
        except Exception:
            pass

    def generate_plan(self, user_prompt: str, transcript_override: Optional[str] = None, meta_override: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], List[str], Dict[str, Any]]:
        """Ask the local model for a validated edit plan. Does not touch Resolve."""
        if transcript_override:
            transcript = transcript_override
            meta = dict(meta_override or {})
            meta.setdefault("source", "transcript_file")
            meta.setdefault("chars", len(transcript))
            meta.setdefault("line_count", len(transcript.splitlines()))
            error = None
        else:
            transcript, error, meta = self.get_timeline_transcript()
        if error:
            raise RuntimeError(error)

        if meta.get("source") == "clip_names":
            self.log(
                "System",
                "No transcription text was found. Falling back to clip names, which is "
                "not a real transcript. Generate a transcription first for useful results.",
            )
        if meta.get("truncated"):
            self.log(
                "System",
                f"Transcript was truncated to {meta.get('chars', 0):,} characters "
                "to fit the local model. Later parts of a long timeline may be ignored.",
            )

        meta["transcript"] = transcript
        cached = _load_cached_plan(user_prompt, transcript)
        if cached is not None:
            plan, warnings = cached
            for warning in warnings:
                self.log("Plan warning", warning)
            self.log("System", "Reused cached edit plan: same criteria and transcript as before.")
            return plan, warnings, meta

        self.log(
            "System",
            f"Read {meta.get('line_count', 0)} transcript cue(s) from "
            f"'{meta.get('timeline', 'timeline')}'.",
        )

        from mlx_lm import generate

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"TRANSCRIPT:\n{transcript}\n\nREQUEST: {user_prompt}",
            },
        ]
        formatted = self.tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        raw_output = generate(
            self.model,
            self.tokenizer,
            prompt=formatted,
            max_tokens=self.max_tokens,
            verbose=False,
        )

        try:
            plan, warnings = parse_edit_plan(raw_output)
        except ValueError as exc:
            self.log("AI raw output", (raw_output or "")[:6000])
            raise RuntimeError(f"Could not parse the edit plan: {exc}") from exc

        _save_cached_plan(user_prompt, transcript, plan, warnings)

        for warning in warnings:
            self.log("Plan warning", warning)

        return plan, warnings, meta

    def run_inference(self, user_prompt: str, smart_reframe: bool, apply_cuts: bool = False, proofread_captions: bool = False, caption_language: str = "mixed_hi_en") -> None:
        try:
            plan, _warnings, _meta = self.generate_plan(user_prompt)
            self.last_meta = _meta or {}
            if not plan.get("captions"):
                auto_caps = _auto_captions_from_meta(_meta or {})
                if auto_caps:
                    plan["captions"] = auto_caps
                    self.log("System", f"Auto-built {len(auto_caps)} dynamic captions from transcript.")
            if proofread_captions and plan.get("captions"):
                texts = [as_text(c.get("text")) for c in plan.get("captions", [])]
                fixed = proofread_caption_texts(texts, self.model, self.tokenizer, caption_language)
                for c, t in zip(plan.get("captions", []), fixed):
                    if t:
                        c["text"] = t
                _SETTINGS["caption_language"] = caption_language
                try:
                    _save_settings(_SETTINGS)
                except Exception:
                    pass
                self.log("System", f"Proofread captions ({caption_language}; Hindi=Devanagari, English=Roman).")
            self.last_plan = plan
            self.last_smart_reframe = smart_reframe
            self.last_apply_cuts = apply_cuts
            actions = self.apply_resolve_edits(plan, smart_reframe=smart_reframe, apply_cuts=apply_cuts)
            self.log("OMCut AI", "\n".join(actions))
        except Exception as exc:
            traceback.print_exc()
            self.log("System", f"Something went wrong: {exc}")
        finally:
            self._finish_ui()

    # -- Resolve edits ----------------------------------------------------

    def apply_resolve_edits(
        self,
        plan: Dict[str, Any],
        smart_reframe: bool = False,
        *,
        duplicate_timeline: bool = True,
        include_needs_review: bool = False,
        only_needs_review: bool = False,
        apply_cuts: bool = False,
    ) -> List[str]:
        timeline, project, error = self.connect_resolve()
        if error:
            raise RuntimeError(error)

        fps = timeline_fps(timeline)
        try:
            start_frame = int(timeline.GetStartFrame() or 0)
        except Exception:
            start_frame = 0
        try:
            end_frame = int(timeline.GetEndFrame() or 0)
        except Exception:
            end_frame = start_frame + 1
        timeline_end = max(start_frame + 1, end_frame)
        last_frame = max(start_frame, timeline_end - 1)

        if duplicate_timeline:
            safe_name = unique_timeline_name(
                project,
                f"{timeline.GetName()}_AI_Edit_{time.strftime('%Y%m%d_%H%M%S')}",
            )
            safe_timeline = timeline.DuplicateTimeline(safe_name)
            if not safe_timeline:
                raise RuntimeError(
                    "Resolve could not duplicate the timeline. The original was left untouched."
                )
            if not project.SetCurrentTimeline(safe_timeline):
                raise RuntimeError(
                    "Resolve could not switch to the duplicated timeline. "
                    "The original was left untouched."
                )
            actions: List[str] = [
                plan.get("summary", "Edit plan generated."),
                f"Safe copy created: '{safe_name}' (original left untouched).",
            ]
        else:
            safe_timeline = timeline
            safe_name = timeline.GetName()
            actions = [
                plan.get("summary", "Edit plan generated."),
                f"Applying to current timeline: '{safe_name}' (no new duplicate).",
            ]
        # Export production brief for social/reels workflows when plan has content.
        if plan.get("shorts") or plan.get("captions") or plan.get("sfx_placements") or plan.get("color_grade"):
            try:
                brief_path = export_production_brief(plan)
                actions.append(f"Exported production brief: {brief_path}")
            except Exception as exc:
                actions.append(f"Production brief export failed: {exc}")

        media_pool = project.GetMediaPool()
        previous_folder = None
        short_bin = None
        try:
            previous_folder = media_pool.GetCurrentFolder()
            root_folder = media_pool.GetRootFolder()
            for folder in root_folder.GetSubFolderList() or []:
                if folder.GetName() == "OMCut Shorts":
                    short_bin = folder
                    break
            if short_bin is None:
                short_bin = media_pool.AddSubFolder(root_folder, "OMCut Shorts")
            if short_bin:
                media_pool.SetCurrentFolder(short_bin)
        except Exception:
            short_bin = None

        # 9:16 short timelines.
        pending_review: List[str] = []
        try:
            for index, short in enumerate(plan.get("shorts", []), 1):
                is_review = bool(short.get("needs_review"))
                if only_needs_review and not is_review:
                    continue
                if is_review and not include_needs_review and not only_needs_review:
                    pending_review.append(
                        f"Short {index} '{short.get('title')}' "
                        f"({short.get('start_sec')}s - {short.get('end_sec')}s) needs review."
                    )
                    continue
                start_frame_short = clamp_frame(
                    frame_from_seconds(short["start_sec"], fps, start_frame),
                    start_frame,
                    timeline_end,
                )
                end_frame_short = clamp_frame(
                    frame_from_seconds(short["end_sec"], fps, start_frame),
                    start_frame,
                    timeline_end,
                )
                if end_frame_short <= start_frame_short:
                    actions.append(f"Skipped short {index}: its range is outside the timeline.")
                    continue

                short_name = unique_timeline_name(project, f"9x16_{short['title']}_{index}")
                short_timeline = media_pool.CreateEmptyTimeline(short_name)
                if not short_timeline:
                    actions.append(
                        f"Could not create '{short_name}'. A timeline with that name may exist."
                    )
                    continue

                if not project.SetCurrentTimeline(short_timeline):
                    actions.append(f"Could not switch to '{short_name}'; skipping it.")
                    try:
                        media_pool.DeleteTimelines([short_timeline])
                    except Exception:
                        pass
                    continue

                if not configure_vertical_timeline(short_timeline):
                    actions.append(
                        f"Warning: could not confirm 1080x1920 settings for '{short_name}'."
                    )

                appended_items: List[Any] = []
                try:
                    source_items = timeline.GetItemListInTrack("video", 1) or []
                except Exception:
                    source_items = []

                for item in source_items:
                    try:
                        item_start = int(round(float(item.GetStart())))
                        item_end = int(round(float(item.GetEnd())))
                        if item_end <= start_frame_short or item_start >= end_frame_short:
                            continue

                        media_item = item.GetMediaPoolItem()
                        if not media_item:
                            continue

                        source_start = int(round(float(item.GetSourceStartFrame())))
                        source_end = int(round(float(item.GetSourceEndFrame())))
                        item_duration = max(1, item_end - item_start)
                        if source_end <= source_start:
                            # Stills and some non-timebased clips report no source
                            # range; use their timeline duration instead.
                            source_start = 0
                            source_end = item_duration
                        overlap_start = max(start_frame_short, item_start)
                        overlap_end = min(end_frame_short, item_end)
                        source_in = source_start + (overlap_start - item_start)
                        source_out_exclusive = min(
                            source_end, source_start + (overlap_end - item_start)
                        )
                        if source_out_exclusive <= source_in:
                            continue

                        clip_info = {
                            "mediaPoolItem": media_item,
                            "startFrame": source_in,
                            # AppendClipInfo.endFrame is inclusive.
                            "endFrame": max(source_in, source_out_exclusive - 1),
                            "trackIndex": 1,
                        }
                        appended = media_pool.AppendToTimeline([clip_info])
                        if appended:
                            appended_items.extend(appended)
                    except Exception as exc:
                        actions.append(f"  - Skipped one clip in '{short_name}': {exc}")

                if not appended_items:
                    actions.append(
                        f"Created '{short_name}' but found no media-backed clips in "
                        f"{short['start_sec']:.2f}s - {short['end_sec']:.2f}s; removed it."
                    )
                    try:
                        media_pool.DeleteTimelines([short_timeline])
                    except Exception:
                        pass
                    continue

                if smart_reframe:
                    requested = 0
                    for item in appended_items:
                        try:
                            if hasattr(item, "SmartReframe") and item.SmartReframe():
                                requested += 1
                        except Exception:
                            pass
                    if requested:
                        actions.append(
                            f"  - Requested Smart Reframe for {requested} clip(s); "
                            "Resolve may continue processing in the background."
                        )
                    else:
                        actions.append(
                            "  - Smart Reframe was unavailable for these clips; "
                            "the timeline is center-cropped instead."
                        )

                actions.append(
                    f"Created 9:16 timeline '{short_name}' with "
                    f"{len(appended_items)} clip(s) ({short['start_sec']:.2f}s - "
                    f"{short['end_sec']:.2f}s)."
                )
        finally:
            try:
                if previous_folder:
                    media_pool.SetCurrentFolder(previous_folder)
            except Exception:
                pass
            try:
                project.SetCurrentTimeline(safe_timeline)
            except Exception:
                pass

        # Markers / conservative cut deletions live on the safe timeline.
        cut_markers = 0
        deleted_clips = 0
        for cut in plan.get("cuts_to_remove", []):
            is_review = bool(cut.get("needs_review"))
            if only_needs_review and not is_review:
                continue
            if is_review and not include_needs_review and not only_needs_review:
                pending_review.append(
                    f"Cut at {cut.get('start_sec')}s - {cut.get('end_sec')}s "
                    f"(reason: {cut.get('reason', 'Mistake or silence')}) needs review."
                )
                continue
            c_start = clamp_frame(
                frame_from_seconds(cut["start_sec"], fps, start_frame),
                start_frame,
                last_frame,
            )
            c_end = clamp_frame(
                frame_from_seconds(cut["end_sec"], fps, start_frame),
                start_frame,
                last_frame,
            )
            duration = max(1, c_end - c_start)
            if add_marker(
                safe_timeline,
                c_start,
                "Red",
                "CUT / MISTAKE",
                cut.get("reason", "Remove"),
                duration,
            ):
                cut_markers += 1
            if apply_cuts and c_end > c_start:
                try:
                    items = safe_timeline.GetItemListInTrack("video", 1) or []
                except Exception:
                    items = []
                to_delete = []
                for item in items:
                    try:
                        istart = int(round(float(item.GetStart())))
                        iend = int(round(float(item.GetEnd())))
                    except Exception:
                        continue
                    # Conservative: delete only clips fully inside cut range.
                    if istart >= c_start and iend <= c_end:
                        to_delete.append(item)
                if to_delete:
                    try:
                        ok = safe_timeline.DeleteClips(to_delete, False)
                        if ok:
                            deleted_clips += len(to_delete)
                        else:
                            actions.append(
                                f"Cut {c_start}-{c_end}: DeleteClips returned false (left marker)."
                            )
                    except Exception as exc:
                        actions.append(f"Cut {c_start}-{c_end}: delete failed ({exc}).")
                else:
                    actions.append(
                        f"Cut {cut.get('start_sec')}s-{cut.get('end_sec')}s: no fully-contained clip to delete (marker only)."
                    )
        if plan.get("cuts_to_remove"):
            actions.append(f"Added {cut_markers}/{len(plan['cuts_to_remove'])} red cut marker(s).")
            if apply_cuts:
                actions.append(f"Deleted {deleted_clips} fully-contained clip(s) from cut ranges (conservative).")

        broll_markers = 0
        for marker in plan.get("broll_markers", []):
            frame = clamp_frame(
                frame_from_seconds(marker["time_sec"], fps, start_frame),
                start_frame,
                last_frame,
            )
            if add_marker(
                safe_timeline,
                frame,
                "Blue",
                "B-ROLL",
                marker.get("note", "Insert B-roll"),
                1,
            ):
                broll_markers += 1
        if plan.get("broll_markers"):
            actions.append(
                f"Added {broll_markers}/{len(plan['broll_markers'])} blue B-roll marker(s)."
            )

        # Dynamic captions: export SRT/VTT and place markers (safe, portable).
        captions = plan.get("captions", []) or []
        if captions:
            try:
                exported = export_captions(captions)
                actions.append(f"Exported captions: {exported['srt']}")
                actions.append(f"Exported captions (VTT): {exported['vtt']}")
                actions.append(f"Exported dynamic reel captions: {exported['dynamic_srt']}")
                if exported.get('dynamic_ass'):
                    actions.append(f"Exported dynamic reel captions (ASS/Text+ style): {exported['dynamic_ass']}")
                # Try importing dynamic SRT into Media Pool so user can drop onto subtitle track.
                try:
                    imported = media_pool.ImportMedia([exported.get("dynamic_srt") or exported["srt"]])
                    if imported:
                        actions.append(
                            "Imported dynamic caption SRT into Media Pool (drop onto a subtitle track)."
                        )
                except Exception:
                    pass
            except Exception as exc:
                actions.append(f"Caption export failed: {exc}")
            cap_markers = 0
            for cap in captions:
                frame = clamp_frame(
                    frame_from_seconds(float(cap["start_sec"]), fps, start_frame),
                    start_frame,
                    last_frame,
                )
                dur = max(1, int(round((float(cap["end_sec"]) - float(cap["start_sec"])) * fps)))
                if add_marker(safe_timeline, frame, "Cyan", "CAPTION", cap.get("text", ""), dur):
                    cap_markers += 1
            actions.append(f"Added {cap_markers}/{len(captions)} cyan caption marker(s).")

        # SFX placements: use existing Media Pool audio items.
        sfx_placements = plan.get("sfx_placements", []) or []
        if sfx_placements:
            placed = 0
            for sfx in sfx_placements:
                query = as_text(sfx.get("query"))
                item = find_media_pool_audio_item(project, query)
                if item is None:
                    actions.append(f"SFX not found in Media Pool: '{query}'")
                    continue
                frame = clamp_frame(
                    frame_from_seconds(float(sfx.get("time_sec", 0.0)), fps, start_frame),
                    start_frame,
                    last_frame,
                )
                clip_info = {
                    "mediaPoolItem": item,
                    "trackIndex": 2,
                    "recordFrame": frame,
                }
                dur = as_float(sfx.get("duration_sec"))
                if dur and dur > 0:
                    # best-effort: limit duration from source start 0
                    clip_info["startFrame"] = 0
                    clip_info["endFrame"] = max(0, int(round(dur * fps)) - 1)
                ok = False
                try:
                    # Ensure target audio track exists.
                    try:
                        if timeline.GetTrackCount("audio") < 2:
                            timeline.AddTrack("audio")
                    except Exception:
                        pass
                    appended = media_pool.AppendToTimeline([clip_info])
                    ok = bool(appended)
                except Exception:
                    ok = False
                if ok:
                    placed += 1
                    actions.append(
                        f"Placed SFX '{query}' at {float(sfx.get('time_sec', 0.0)):.2f}s."
                    )
                else:
                    # Fallback: marker so user can place manually.
                    add_marker(
                        safe_timeline,
                        frame,
                        "Green",
                        "SFX",
                        f"{query} {sfx.get('note', '')}".strip(),
                        1,
                    )
                    actions.append(
                        f"Could not auto-place SFX '{query}'; added green marker at {frame}."
                    )
            actions.append(f"Placed {placed}/{len(sfx_placements)} SFX item(s) from Media Pool.")

        # Auto audio quality pass (best-effort).
        try:
            actions.extend(improve_audio_quality(safe_timeline))
        except Exception as exc:
            actions.append(f"Audio quality pass skipped: {exc}")

        # Color grading: apply existing LUT/preset.
        color_grade = plan.get("color_grade") or {}
        if isinstance(color_grade, dict) and (
            color_grade.get("lut_path") or color_grade.get("preset_name")
        ):
            lut_path = as_text(color_grade.get("lut_path"))
            preset_name = as_text(color_grade.get("preset_name"))
            note = as_text(color_grade.get("note"))
            if lut_path:
                count, msg = apply_lut_to_video_items(
                    safe_timeline, lut_path, int(color_grade.get("node_index") or 1)
                )
                actions.append(msg if count or msg else "No LUT applied.")
            elif preset_name:
                # Resolve doesn't expose a stable "apply power grade by name" scripting call;
                # we surface a clear instruction instead of pretending.
                actions.append(
                    f"Color preset requested: '{preset_name}'. "
                    "Apply this existing PowerGrade/LUT in Resolve's Color page"
                    + (f" ({note})." if note else ".")
                )

        if not any(
            plan.get(key)
            for key in ("shorts", "cuts_to_remove", "broll_markers", "captions", "sfx_placements")
        ) and not plan.get("color_grade"):
            actions.append(
                "The model did not return any shorts, cuts, B-roll markers, captions, SFX, "
                "or color grade."
            )

        for entry in pending_review:
            actions.append(f"Needs review: {entry}")

        actions.append(f"Current timeline is now the safe copy '{safe_name}'.")
        return actions


class HeadlessOMCut(OMCutApp):
    """Reuse the app's engine without constructing a Tk UI.

    The CLI and the GUI call the same methods. The only differences are where
    status text goes and the fact that no window exists.
    """

    def __init__(
        self,
        model_id: str = DEFAULT_MODEL,
        max_transcript_chars: int = DEFAULT_MAX_TRANSCRIPT_CHARS,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        self.root = None
        self.model_id = model_id
        self.max_transcript_chars = max(1000, int(max_transcript_chars))
        self.max_tokens = max(128, int(max_tokens))
        self.model = None
        self.tokenizer = None
        self.model_error: Optional[str] = None
        self.resolve = None
        self.project = None
        self._busy = False
        self.last_plan: Optional[Dict[str, Any]] = None
        self.last_smart_reframe: bool = False
        self.last_apply_cuts: bool = False
        self.last_meta: Dict[str, Any] = {}

    def _build_ui(self) -> None:  # pragma: no cover - headless only
        pass

    def _start_model_load(self) -> None:  # pragma: no cover - headless only
        pass

    def log(self, sender: str, text: str) -> None:
        print(f"{sender}: {text}", file=sys.stderr, flush=True)

    def set_status(self, text: str) -> None:
        print(text, file=sys.stderr, flush=True)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy

    def _finish_ui(self) -> None:  # pragma: no cover - headless only
        pass

    def load_model(self) -> None:
        self.set_status(f"Loading {self.model_id}...")
        self.load_mlx_model()
        if self.model is None or self.tokenizer is None:
            raise RuntimeError(self.model_error or "The local model did not load.")


# ---------------------------------------------------------------------------
# Diagnostics / entry point
# ---------------------------------------------------------------------------


def diagnose() -> int:
    print("OMCut diagnostics")
    print("-" * 40)

    if dvr is None:
        print(f"DaVinciResolveScript import: FAILED ({DVR_IMPORT_ERROR})")
        print("Install DaVinci Resolve Studio and check the scripting paths.")
        return 1
    print("DaVinciResolveScript import: OK")

    try:
        resolve = dvr.scriptapp("Resolve")
    except Exception as exc:
        print(f"Resolve connection: FAILED ({exc})")
        return 1

    if not resolve:
        print("Resolve connection: FAILED (app not running or external scripting is off)")
        print("Set Preferences > System > General > External scripting using = Local.")
        return 1

    try:
        print(f"Resolve: {resolve.GetProductName()} {resolve.GetVersionString()}")
    except Exception:
        print("Resolve: connected")

    try:
        project = resolve.GetProjectManager().GetCurrentProject()
    except Exception as exc:
        print(f"Project: FAILED ({exc})")
        return 1
    if not project:
        print("Project: none open")
        return 1
    print(f"Project: {project.GetName()}")

    timeline = project.GetCurrentTimeline()
    if not timeline:
        print("Timeline: none open")
        return 1

    fps = timeline_fps(timeline)
    try:
        start_frame = int(timeline.GetStartFrame() or 0)
        end_frame = int(timeline.GetEndFrame() or 0)
    except Exception:
        start_frame = 0
        end_frame = 0

    print(f"Timeline: {timeline.GetName()}")
    print(f"Frame rate: {fps:g} fps")
    print(f"Frames: {start_frame} - {end_frame}")

    try:
        subtitle_tracks = int(timeline.GetTrackCount("subtitle") or 0)
    except Exception:
        subtitle_tracks = 0
    print(f"Subtitle tracks: {subtitle_tracks}")

    cue_count = 0
    for track in range(1, subtitle_tracks + 1):
        try:
            cue_count += len(timeline.GetItemListInTrack("subtitle", track) or [])
        except Exception:
            pass
    print(f"Subtitle cues: {cue_count}")

    try:
        video_tracks = int(timeline.GetTrackCount("video") or 0)
        video_items = len(timeline.GetItemListInTrack("video", 1) or [])
    except Exception:
        video_tracks = 0
        video_items = 0
    print(f"Video tracks: {video_tracks} (V1 items: {video_items})")

    if cue_count == 0 and video_items > 0:
        print("\nSubtitles are missing. Run Timeline > AI Tools > Create Subtitles from Audio.")
    elif cue_count == 0:
        print("\nThe timeline is empty. Add clips first.")
    else:
        print("\nResolve looks ready.")
    return 0


PRESETS: Dict[str, str] = {
    "shorts": (
        "Find the 3 strongest viral hooks (20-45s each) and build 9:16 vertical sub-timelines."
    ),
    "mistakes": (
        "Identify repeated takes, verbal mistakes, and long gaps to remove, and add "
        "B-roll markers every 5 seconds."
    ),
    "viral_reels": (
        "Analyse the full podcast and select 6-12 highest-potential Instagram Reels. "
        "For each: strong hook in first 3 seconds, complete story, exact timestamps, "
        "dynamic captions, on-screen hook text, caption/CTA/hashtags, cover headline, "
        "and viral score/reasoning. Also mark B-roll and SFX moments."
    ),
    "jump_cuts": (
        "Find dead air, long pauses, filler words, and repeated takes to remove. "
        "Return cut ranges for jump cuts that tighten pacing while preserving meaning."
    ),
}


def doctor() -> int:
    """Check the local environment without touching the timeline."""
    print(f"OMCut {__version__} doctor")
    print("-" * 40)
    ok = True

    print(f"Platform: {platform.platform()} ({platform.machine()})")
    if sys.platform != "darwin" or platform.machine() != "arm64":
        print("  WARN: MLX inference currently requires macOS on Apple Silicon.")
    print(f"Python: {sys.version.split()[0]}")
    if sys.version_info < (3, 11):
        print("  FAIL: OMCut requires Python 3.11 or newer.")
        ok = False
    else:
        print("  OK")

    if tk is None:
        print(f"tkinter: FAIL ({TK_IMPORT_ERROR})")
        print("  On Homebrew Python: brew install python-tk@3.12")
        ok = False
    else:
        print("tkinter: OK")

    try:
        import mlx_lm
    except Exception as exc:
        print(f"mlx_lm: FAIL ({exc})")
        print("  Install dependencies with: python -m pip install -r requirements.txt")
        ok = False
    else:
        print(f"mlx_lm: OK ({getattr(mlx_lm, '__version__', 'installed')})")

    resolved = resolve_model(DEFAULT_MODEL)
    if Path(resolved).is_dir():
        print(f"Model: {resolved}")
        print("  local path (no download)")
    else:
        print(f"Model: {DEFAULT_MODEL}")
        print("  not cached; the first run downloads it from Hugging Face")

    if dvr is None:
        print(f"DaVinciResolveScript: FAIL ({DVR_IMPORT_ERROR})")
        print("  Install DaVinci Resolve Studio, then check the scripting paths.")
        ok = False
    else:
        print("DaVinciResolveScript: OK")

    return 0 if ok else 1


RESOLVE_SCRIPTS_LAUNCHER = '''"""Launch OMCut from Resolve's Workspace > Scripts menu."""
import subprocess

REPO = {repo!r}
COMMAND = {command!r}

subprocess.Popen(
    COMMAND,
    cwd=REPO,
    start_new_session=True,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
print("OMCut launched from " + REPO)
'''


def install_scripts(system: bool = False) -> int:
    """Install a one-click launcher into Resolve's Workspace > Scripts menu."""
    if sys.platform != "darwin":
        print("The Resolve Scripts-menu launcher is macOS-only for now.")
        return 1

    root = (
        Path("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts")
        if system
        else Path.home()
        / "Library"
        / "Application Support"
        / "Blackmagic Design"
        / "DaVinci Resolve"
        / "Fusion"
        / "Scripts"
    )
    target = root / "Utility" / "OMCut.py"
    repo = Path(__file__).resolve().parent
    python = Path(sys.executable)
    omcut_bin = python.parent / "omcut"
    command = (
        [str(omcut_bin), "gui"]
        if omcut_bin.exists()
        else [str(python), "-m", "omcut_resolve", "gui"]
    )

    if not (repo / "omcut_resolve.py").is_file():
        print(f"Cannot find omcut_resolve.py in {repo}.")
        return 1

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            RESOLVE_SCRIPTS_LAUNCHER.format(repo=str(repo), command=command),
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"Could not write {target}: {exc}")
        if not system:
            print("Try again with: omcut install-scripts --system")
        return 1

    print(f"Installed {target}")
    print("Restart DaVinci Resolve, then open Workspace > Scripts > Utility > OMCut.")
    return 0


def _run_gui(model_id: str, max_transcript_chars: int, max_tokens: int) -> int:
    if tk is None:
        print(
            f"tkinter is unavailable ({TK_IMPORT_ERROR}).\n"
            "On Homebrew Python, run: brew install python-tk",
            file=sys.stderr,
        )
        return 1

    root = tk.Tk()
    OMCutApp(
        root,
        model_id=model_id,
        max_transcript_chars=max_transcript_chars,
        max_tokens=max_tokens,
    )
    root.mainloop()
    return 0


def _common_parser(prog: str, description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"MLX model repo to load (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--max-transcript-chars",
        type=int,
        default=DEFAULT_MAX_TRANSCRIPT_CHARS,
        help="Maximum transcript characters sent to the model.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help="Maximum generated JSON tokens.",
    )
    parser.add_argument("--transcript-file", default="", help="Use a local transcript/caption file (.txt/.srt/.vtt/.json) instead of Resolve.")
    parser.add_argument("--media", default="", help="Longform media file (for FFmpeg/mlx-whisper workflows).")
    return parser


def _prompt_from_args(args: argparse.Namespace) -> str:
    if getattr(args, "prompt", None):
        return args.prompt
    recipe = getattr(args, "recipe", None)
    if recipe:
        return PRESETS[recipe]
    if DEFAULT_PROMPT:
        return DEFAULT_PROMPT
    raise SystemExit("Provide a prompt, use --recipe shorts|mistakes, or set OMCUT_DEFAULT_PROMPT.")


def _load_transcript_file(path: str):
    p = Path(os.path.abspath(os.path.expanduser(path)))
    data = p.read_text(encoding="utf-8", errors="ignore")
    meta = {"source": "transcript_file", "transcript_file": str(p)}
    captions = []
    if p.suffix.lower() == ".json":
        obj = json.loads(data)
        if isinstance(obj, dict):
            transcript = as_text(obj.get("transcript"))
            captions = obj.get("captions") if isinstance(obj.get("captions"), list) else []
            if not transcript and captions:
                transcript = "\n".join(f"[{c.get('start_sec',0)}s - {c.get('end_sec',0)}s] {c.get('text','')}" for c in captions if isinstance(c, dict))
            meta["word_cues"] = obj.get("word_cues") if isinstance(obj.get("word_cues"), list) else []
            return transcript, meta, captions
        return data, meta, captions
    if p.suffix.lower() in {".srt", ".vtt"}:
        lines = []
        for line in data.splitlines():
            line=line.strip()
            if not line or line.isdigit() or "-->" in line or line.upper()=="WEBVTT":
                continue
            lines.append(line)
        return "\n".join(lines), meta, captions
    return data, meta, captions


def _headless_run(
    prompt: str,
    *,
    apply: bool,
    smart_reframe: bool,
    as_json: bool,
    model_id: str,
    max_transcript_chars: int,
    max_tokens: int,
    transcript_file: str = "",
    media: str = "",
) -> int:
    """Shared terminal implementation. The GUI calls the same engine methods."""
    app = HeadlessOMCut(
        model_id=model_id,
        max_transcript_chars=max_transcript_chars,
        max_tokens=max_tokens,
    )
    try:
        app.load_model()
        transcript_override = None
        meta_override = {}
        if media and not transcript_file:
            result, msg = transcribe_with_mlx_whisper(media)
            if result:
                t, caps, cues = transcript_from_whisper_result(result)
                transcript_override = t
                meta_override = {"source": "mlx_whisper", "media": media, "word_cues": cues, "transcript": t}
            else:
                print(f"warn: media transcription unavailable ({msg}); falling back to Resolve transcript.", file=sys.stderr)
        if transcript_file:
            t, meta_override, caps = _load_transcript_file(transcript_file)
            transcript_override = t
            if caps:
                meta_override["captions"] = caps
            meta_override["transcript"] = t
        plan, warnings, meta = app.generate_plan(prompt, transcript_override=transcript_override, meta_override=meta_override)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    result: Dict[str, Any] = {"plan": plan, "warnings": warnings, "meta": meta}

    if apply:
        try:
            result["actions"] = app.apply_resolve_edits(plan, smart_reframe=smart_reframe)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    print(json.dumps(plan, indent=2, ensure_ascii=False))
    if warnings:
        print("\nWarnings:")
        for warning in warnings:
            print(f"- {warning}")
    if apply:
        print("\nApplied:")
        for action in result.get("actions", []):
            print(f"- {action}")
    else:
        print("\nDry run. Re-run with --apply to write to Resolve.", file=sys.stderr)
    return 0


def _confirm_apply(question: str) -> bool:
    if not sys.stdin.isatty():
        print(
            "Refusing to --apply without --yes in a non-interactive shell.",
            file=sys.stderr,
        )
        return False
    answer = input(f"{question} [y/N] ").strip().lower()
    return answer in {"y", "yes"}


def _cli_plan(argv: List[str]) -> int:
    parser = _common_parser("omcut plan", "Produce an edit plan without touching the timeline.")
    parser.add_argument("prompt", nargs="?", help="Natural-language edit instruction.")
    parser.add_argument("--recipe", choices=sorted(PRESETS), help="Use a built-in recipe.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)
    return _headless_run(
        _prompt_from_args(args),
        apply=False,
        smart_reframe=False,
        as_json=args.json,
        max_transcript_chars=args.max_transcript_chars,
        max_tokens=args.max_tokens,
        transcript_file=getattr(args, 'transcript_file', ''),
        media=getattr(args, 'media', ''),
    )


def _cli_run(argv: List[str]) -> int:
    parser = _common_parser(
        "omcut run",
        "Produce a plan and optionally apply it to a duplicate timeline.",
    )
    parser.add_argument("prompt", nargs="?", help="Natural-language edit instruction.")
    parser.add_argument("--recipe", choices=sorted(PRESETS), help="Use a built-in recipe.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the plan to Resolve. Without this, the command is a dry run.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt (required when not attached to a TTY).",
    )
    parser.add_argument(
        "--smart-reframe",
        action="store_true",
        help="Ask Resolve 21+ to reframe short clips.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)

    if (
        args.apply
        and not args.yes
        and not _confirm_apply("Apply this plan to a duplicate timeline?")
    ):
        return 2

    return _headless_run(
        _prompt_from_args(args),
        apply=args.apply,
        smart_reframe=args.smart_reframe,
        as_json=args.json,
        model_id=args.model,
        max_transcript_chars=args.max_transcript_chars,
        max_tokens=args.max_tokens,
        transcript_file=getattr(args, 'transcript_file', ''),
        media=getattr(args, 'media', ''),
    )


def _cli_recipes(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="omcut recipes", description="List, show, or run built-in recipes."
    )
    parser.add_argument("action", nargs="?", choices=["list", "show", "run"], default="list")
    parser.add_argument("name", nargs="?", choices=sorted(PRESETS))
    parser.add_argument("--apply", action="store_true", help="Apply the recipe.")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation.")
    parser.add_argument("--smart-reframe", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-transcript-chars", type=int, default=DEFAULT_MAX_TRANSCRIPT_CHARS)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    args = parser.parse_args(argv)

    if args.action == "list":
        for name, prompt in sorted(PRESETS.items()):
            print(f"{name}: {prompt}")
        return 0

    if not args.name:
        parser.error("recipes show/run needs a recipe name")

    if args.action == "show":
        print(PRESETS[args.name])
        return 0

    if (
        args.apply
        and not args.yes
        and not _confirm_apply("Apply this recipe to a duplicate timeline?")
    ):
        return 2

    return _headless_run(
        PRESETS[args.name],
        apply=args.apply,
        smart_reframe=args.smart_reframe,
        as_json=args.json,
        model_id=args.model,
        max_transcript_chars=args.max_transcript_chars,
        max_tokens=args.max_tokens,
    )


def _cli_transcribe(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="omcut transcribe", description="Transcribe a longform media file locally (mlx-whisper).")
    parser.add_argument("media", help="Path to video/audio file")
    parser.add_argument("--model", default="mlx-community/whisper-large-v3-turbo", help="Whisper model (HF repo or local path)")
    parser.add_argument("--out", default="", help="Output JSON path (default: ~/.omcut/transcripts/<name>.json)")
    parser.add_argument("--json", action="store_true", help="Print JSON to stdout")
    args = parser.parse_args(argv)

    media = os.path.abspath(os.path.expanduser(args.media))
    if not os.path.exists(media):
        print(f"error: media not found: {media}", file=sys.stderr)
        return 1
    result, msg = transcribe_with_mlx_whisper(media, args.model)
    if not result:
        print(f"error: transcription failed: {msg}", file=sys.stderr)
        print("Install: pip install mlx-whisper (Apple Silicon). Also ensure ffmpeg is installed for audio extraction.", file=sys.stderr)
        return 1
    transcript, captions, word_cues = transcript_from_whisper_result(result)
    payload = {
        "media": media,
        "model": args.model,
        "transcript": transcript,
        "captions": captions,
        "word_cues": word_cues,
        "language": result.get("language"),
    }
    out = Path(args.out).expanduser() if args.out else (Path.home() / ".omcut" / "transcripts" / (Path(media).stem + ".json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Transcript saved: {out}")
        print(f"Lines: {len(transcript.splitlines())}  Captions: {len(captions)}  Word cues: {len(word_cues)}")
    return 0


def _cli_audio_normalize(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="omcut audio-normalize", description="Normalize media loudness with FFmpeg (EBU R128).")
    parser.add_argument("input", help="Input media file")
    parser.add_argument("-o", "--output", default="", help="Output file (default: <input>.loudnorm.<ext>)")
    args = parser.parse_args(argv)
    inp = os.path.abspath(os.path.expanduser(args.input))
    if not os.path.exists(inp):
        print(f"error: input not found: {inp}", file=sys.stderr)
        return 1
    out = os.path.abspath(os.path.expanduser(args.output)) if args.output else str(Path(inp).with_suffix(".loudnorm" + Path(inp).suffix))
    ok, msg = ffmpeg_loudnorm(inp, out)
    if not ok:
        print(f"error: {msg}", file=sys.stderr)
        return 1
    print(f"Normalized audio: {msg}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)

    known_commands = {"gui", "diagnose", "doctor", "plan", "run", "recipes", "install-scripts", "transcribe", "audio-normalize"}
    if args_list and args_list[0] in known_commands:
        command = args_list.pop(0)
        if command == "gui":
            parser = _common_parser("omcut gui", "Launch the desktop GUI.")
            args = parser.parse_args(args_list)
            return _run_gui(args.model, args.max_transcript_chars, args.max_tokens)
        if command == "diagnose":
            return diagnose()
        if command == "doctor":
            return doctor()
        if command == "plan":
            return _cli_plan(args_list)
        if command == "run":
            return _cli_run(args_list)
        if command == "recipes":
            return _cli_recipes(args_list)
        if command == "transcribe":
            return _cli_transcribe(args_list)
        if command == "audio-normalize":
            return _cli_audio_normalize(args_list)
        if command == "install-scripts":
            parser = argparse.ArgumentParser(
                prog="omcut install-scripts",
                description="Add OMCut to DaVinci Resolve's Workspace > Scripts menu.",
            )
            parser.add_argument(
                "--system",
                action="store_true",
                help="Install for all users under /Library instead of your home folder.",
            )
            args = parser.parse_args(args_list)
            return install_scripts(system=args.system)

    parser = argparse.ArgumentParser(
        description=(
            "Local AI edit assistant for DaVinci Resolve Studio. "
            "Run without arguments for the GUI, or use a command such as "
            "'omcut plan' or 'omcut run'."
        ),
        epilog=(
            "commands:\n"
            "  gui        Launch the desktop GUI (default)\n"
            "  doctor     Check Python, tkinter, MLX, and Resolve\n"
            "  diagnose   Print the active Resolve timeline\n"
            "  plan       Produce an edit plan without writing\n"
            "  run        Produce a plan and optionally apply it\n"
            "  recipes    List, show, or run built-in recipes\n"
            "  install-scripts  Add OMCut to Resolve's Workspace > Scripts menu\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"OMCut {__version__}")
    parser.add_argument(
        "--diagnose",
        action="store_true",
        help="Check the Resolve scripting connection and print timeline details, then exit.",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"MLX model repo to load (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--max-transcript-chars",
        type=int,
        default=DEFAULT_MAX_TRANSCRIPT_CHARS,
        help="Maximum transcript characters sent to the model.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help="Maximum generated JSON tokens.",
    )
    args = parser.parse_args(args_list)

    if args.diagnose:
        return diagnose()

    return _run_gui(args.model, args.max_transcript_chars, args.max_tokens)


if __name__ == "__main__":
    sys.exit(main())
