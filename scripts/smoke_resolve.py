#!/usr/bin/env python3
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import omcut_resolve as app

def main():
    if app.dvr is None:
        print('NO_DVR')
        return 2
    resolve = app.dvr.scriptapp('Resolve')
    pm = resolve.GetProjectManager() if resolve else None
    project = pm.GetCurrentProject() if pm else None
    timeline = project.GetCurrentTimeline() if project else None
    caps = app.detect_resolve_capabilities(resolve, project, timeline)
    print(json.dumps(caps, indent=2))
    if not (project and timeline):
        print('NO_PROJECT_OR_TIMELINE')
        return 1
    transcript, source, meta = app.build_transcript_from_resolve(timeline, 2000)
    print('transcript_source=', source, 'chars=', len(transcript or ''))
    # safe duplicate marker smoke
    name = timeline.GetName()
    dup = timeline.DuplicateTimeline(name[:60] + '_SMOKE')
    if not dup:
        print('DUPLICATE_FAILED')
        return 1
    project.SetCurrentTimeline(dup)
    frame = app.frame_from_seconds(10.0, app.timeline_fps(dup), int(dup.GetStartFrame() or 0))
    ok = app.add_marker(dup, frame, 'Blue', 'SMOKE', 'smoke', 1)
    project.SetCurrentTimeline(timeline)
    print('marker_ok=', ok)
    print('SMOKE_OK')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
