import unittest

from omcut_resolve import (
    build_transcript,
    build_transcription,
    clamp_frame,
    export_captions,
    frame_from_seconds,
    normalize_edit_plan,
    parse_edit_plan,
    render_srt,
    render_vtt,
    sanitize_timeline_title,
    set_media_pool_transcription,
)


class PlanParserTests(unittest.TestCase):
    def test_parses_fenced_json_with_trailing_text(self):
        raw = """Here is the plan:
```json
{
  "summary": "Found one hook.",
  "shorts": [{"title": "Hook 1", "start_sec": 1.5, "end_sec": 20}],
  "cuts_to_remove": [],
  "broll_markers": []
}
```
Done."""

        plan, warnings = parse_edit_plan(raw)

        self.assertEqual(plan["summary"], "Found one hook.")
        self.assertEqual(plan["shorts"][0]["title"], "Hook 1")
        self.assertEqual(plan["shorts"][0]["start_sec"], 1.5)
        self.assertEqual(warnings, [])

    def test_rejects_output_without_json(self):
        with self.assertRaises(ValueError):
            parse_edit_plan("I could not find anything.")

    def test_rejects_malformed_json(self):
        with self.assertRaises(ValueError):
            parse_edit_plan('{"summary": "broken", "shorts": [}')

    def test_drops_invalid_ranges_and_non_numbers(self):
        warnings = []
        plan = normalize_edit_plan(
            {
                "summary": "Test",
                "shorts": [
                    {"title": "Good", "start_sec": 2, "end_sec": 8},
                    {"title": "Backwards", "start_sec": 9, "end_sec": 3},
                    {"title": "Text", "start_sec": "nope", "end_sec": 8},
                ],
                "cuts_to_remove": [
                    {"reason": "Silence", "start_sec": 1, "end_sec": 2},
                ],
                "broll_markers": [
                    {"note": "Coffee", "time_sec": 4.25},
                ],
            },
            warnings,
        )

        self.assertEqual(len(plan["shorts"]), 1)
        self.assertEqual(plan["shorts"][0]["title"], "Good")
        self.assertEqual(len(plan["cuts_to_remove"]), 1)
        self.assertEqual(plan["broll_markers"][0]["time_sec"], 4.25)
        self.assertTrue(warnings)

    def test_sanitizes_timeline_titles(self):
        self.assertEqual(sanitize_timeline_title("Hook: / 1?", "Fallback"), "Hook 1")
        self.assertEqual(sanitize_timeline_title("???", "Fallback"), "Fallback")

    def test_normalizes_needs_review_flags(self):
        plan = normalize_edit_plan(
            {
                "summary": "Test",
                "shorts": [{"title": "Hook", "start_sec": 2, "end_sec": 8, "needs_review": True}],
                "cuts_to_remove": [
                    {
                        "reason": "Silence",
                        "start_sec": 1,
                        "end_sec": 2,
                        "needs_review": True,
                    }
                ],
            },
        )

        self.assertTrue(plan["shorts"][0]["needs_review"])
        self.assertTrue(plan["cuts_to_remove"][0]["needs_review"])

    def test_defaults_needs_review_to_false(self):
        plan = normalize_edit_plan(
            {
                "summary": "Test",
                "shorts": [{"title": "Hook", "start_sec": 1, "end_sec": 2}],
                "cuts_to_remove": [{"reason": "Silence", "start_sec": 1, "end_sec": 2}],
            },
        )

        self.assertFalse(plan["shorts"][0]["needs_review"])
        self.assertFalse(plan["cuts_to_remove"][0]["needs_review"])


class FrameMathTests(unittest.TestCase):
    def test_frame_from_seconds_accounts_for_timeline_start(self):
        self.assertEqual(frame_from_seconds(2.0, 24.0, 86400), 86448)

    def test_clamp_frame(self):
        self.assertEqual(clamp_frame(5, 10, 20), 10)
        self.assertEqual(clamp_frame(25, 10, 20), 20)
        self.assertEqual(clamp_frame(15, 10, 20), 15)
        self.assertEqual(clamp_frame(15, 10, 5), 10)


class FakeItem:
    def __init__(self, text, start, end):
        self.text = text
        self.start = start
        self.end = end

    def GetName(self):
        return self.text

    def GetStart(self):
        return self.start

    def GetEnd(self):
        return self.end


class FakeTimeline:
    def __init__(self, subtitle_items=None, video_items=None):
        self.subtitle_items = subtitle_items or []
        self.video_items = video_items or []

    def GetSetting(self, key):
        return "24"

    def GetStartFrame(self):
        return 86400

    def GetTrackCount(self, track_type):
        if track_type == "subtitle":
            return 1 if self.subtitle_items else 0
        if track_type == "video":
            return 1
        return 0

    def GetItemListInTrack(self, track_type, index):
        if track_type == "subtitle":
            return self.subtitle_items
        if track_type == "video":
            return self.video_items
        return []


class TranscriptionWriteTests(unittest.TestCase):
    def test_build_transcription_maps_segments_and_words(self):
        segments = [
            {
                "start": "00:00:10:00",
                "end": "00:00:12:00",
                "text": "Hello world",
                "words": [
                    {"start": "00:00:10:00", "end": "00:00:10:24", "text": "Hello"},
                    {"start": "00:00:10:24", "end": "00:00:11:12", "text": "world"},
                ],
            },
        ]

        transcription = build_transcription(segments, language="en")

        self.assertEqual(len(transcription["segments"]), 1)
        self.assertEqual(transcription["segments"][0]["text"], "Hello world")
        self.assertEqual(len(transcription["segments"][0]["words"]), 2)
        self.assertEqual(transcription["segments"][0]["words"][1]["text"], "world")
        self.assertEqual(transcription["language"], "en")

    def test_build_transcription_sorts_and_drops_empty_segments(self):
        segments = [
            {
                "start": "00:00:20:00",
                "end": "00:00:22:00",
                "text": "Second",
                "words": [{"start": "00:00:20:00", "end": "00:00:21:00", "text": "Second"}],
            },
            {
                "start": "00:00:10:00",
                "end": "00:00:12:00",
                "text": "   ",
                "words": [],
            },
        ]

        transcription = build_transcription(segments)

        self.assertEqual(len(transcription["segments"]), 1)
        self.assertEqual(transcription["segments"][0]["text"], "Second")

    def test_set_media_pool_transcription_uses_api(self):
        class FakeMediaPoolItem:
            def __init__(self):
                self.received = None

            def SetTranscription(self, transcription):
                self.received = transcription
                return True

        item = FakeMediaPoolItem()
        ok = set_media_pool_transcription(
            item,
            {
                "segments": [
                    {
                        "text": "Hi",
                        "words": [{"text": "Hi", "start": "00:00:00:00", "end": "00:00:01:00"}],
                    }
                ]
            },
        )

        self.assertTrue(ok)
        self.assertEqual(item.received["segments"][0]["text"], "Hi")

    def test_set_media_pool_transcription_rejects_missing_item(self):
        self.assertFalse(set_media_pool_transcription(None, {"segments": []}))


class TranscriptTests(unittest.TestCase):
    def test_uses_subtitle_text_and_relative_seconds(self):
        timeline = FakeTimeline(subtitle_items=[FakeItem("Hello world", 86424, 86520)])

        transcript, source, meta = build_transcript(timeline)

        self.assertEqual(source, "subtitles")
        self.assertIn("[1.00s - 5.00s] Hello world", transcript)
        self.assertEqual(meta["line_count"], 1)
        self.assertFalse(meta["truncated"])

    def test_falls_back_to_clip_names(self):
        timeline = FakeTimeline(video_items=[FakeItem("Interview_A.mov", 86400, 86424)])

        transcript, source, _meta = build_transcript(timeline)

        self.assertEqual(source, "clip_names")
        self.assertIn("Clip: Interview_A.mov", transcript)

    def test_truncates_on_a_line_boundary(self):
        timeline = FakeTimeline(
            subtitle_items=[
                FakeItem("A" * 40, 86400, 86424),
                FakeItem("B" * 40, 86424, 86448),
            ]
        )

        transcript, _source, meta = build_transcript(timeline, max_chars=55)

        self.assertTrue(meta["truncated"])
        self.assertNotIn("B" * 40, transcript)
        self.assertLessEqual(len(transcript), 55)


if __name__ == "__main__":
    unittest.main()


class CaptionAndEffectsPlanTests(unittest.TestCase):
    def test_normalize_plan_includes_captions_sfx_color(self):
        warnings = []
        plan = normalize_edit_plan(
            {
                "summary": "ok",
                "captions": [
                    {"text": "Hello", "start_sec": 0.0, "end_sec": 1.5},
                    {"text": "bad"},
                ],
                "sfx_placements": [
                    {"query": "whoosh", "time_sec": 2.0, "duration_sec": 0.5, "note": "hit"},
                    {"query": "", "time_sec": 1.0},
                ],
                "color_grade": {"lut_path": "/tmp/x.cube", "node_index": 2},
            },
            warnings,
        )
        self.assertEqual(len(plan["captions"]), 1)
        self.assertEqual(plan["captions"][0]["text"], "Hello")
        self.assertEqual(len(plan["sfx_placements"]), 1)
        self.assertEqual(plan["sfx_placements"][0]["query"], "whoosh")
        self.assertEqual(plan["color_grade"]["lut_path"], "/tmp/x.cube")
        self.assertEqual(plan["color_grade"]["node_index"], 2)
        self.assertTrue(any("Skipped caption" in w for w in warnings))
        self.assertTrue(any("Skipped SFX placement" in w for w in warnings))

    def test_render_srt_and_vtt(self):
        caps = [{"text": "Hi", "start_sec": 1.234, "end_sec": 2.0}]
        srt = render_srt(caps)
        vtt = render_vtt(caps)
        self.assertIn("00:00:01,234 --> 00:00:02,000", srt)
        self.assertIn("Hi", srt)
        self.assertTrue(vtt.startswith("WEBVTT"))
        self.assertIn("00:00:01.234 --> 00:00:02.000", vtt)

    def test_export_captions_writes_files(self):
        import tempfile
        from pathlib import Path

        caps = [{"text": "Hello", "start_sec": 0.0, "end_sec": 1.0}]
        with tempfile.TemporaryDirectory() as td:
            out = export_captions(caps, Path(td))
            self.assertTrue(Path(out["srt"]).exists())
            self.assertTrue(Path(out["vtt"]).exists())
            self.assertIn("Hello", Path(out["srt"]).read_text(encoding="utf-8"))


class ParsePlanBackCompatTests(unittest.TestCase):
    def test_parse_plan_without_new_fields(self):
        plan, _ = parse_edit_plan(
            '{"summary":"s","shorts":[],"cuts_to_remove":[],"broll_markers":[]}'
        )
        self.assertEqual(plan["captions"], [])
        self.assertEqual(plan["sfx_placements"], [])
        self.assertEqual(plan["color_grade"], {})
