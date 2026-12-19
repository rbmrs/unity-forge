"""The beat sheet of a cinematic (forge-cinematics skill): Cinematics/<name>/BEATS.json in a game, checked here, turned
into STORYBOARD.md and into the normalised rows Unity's CineBuilder reads to build the Timeline.

  python3 tools/cine_beats.py check <BEATS.json>                 errors and warnings; exit 1 on an error
  python3 tools/cine_beats.py storyboard <BEATS.json> [out.md]    STORYBOARD.md (default: beside BEATS.json)
  python3 tools/cine_beats.py normalise <BEATS.json> <out.json>   the rows CineBuilder reads (preset defaults filled)

forge.py cine-build <name> runs all three, then CineBuilder. Python stdlib only.

Every row is pinned to frames: no seconds, no "slowly", no "after a while". A fix is a number edit and a rerun.
Format (the reference is skills/forge-cinematics/references/beats.md):
{
  "name": "intro",                 # optional; the folder's name when present must match it
  "fps": 30,                       # frames a second the frame numbers count in (the capture's --fps)
  "subject": "Player",             # optional: the object the shots frame and the actions drive (default: tag Player)
  "beats": [                       # in frame order: the first starts at 0, each starts on the frame after the last ends
    {"id": "b01_establish",        # letters, digits, _ and -; unique
     "frames": [0, 149],           # first and last frame, inclusive, capture-wide
     "shot": "establishing",       # establishing | follow | over_shoulder | action | reveal (the presets)
     "action": "idle",             # what the subject does: idle | walk | run | attack, or
                                   #   {"do": "run", "heading": 30}   heading: degrees from the subject's facing at
                                   #                                  frame 0, + to its right (the body turns, then moves)
                                   #   {"do": "attack", "at": [310]}  attack frames (default: the beat's first frame);
                                   #                                  the body holds its place while the attack plays
     "camera": {"angle": [0, 90],  # degrees round the subject from straight behind, + to its right; start -> end
                "dist": 8,         # metres from the aim point, along the ground; follow: "auto" = subject at 60%
                "height": 3.5,     # metres above the subject's feet; follow: "auto" = 10 degrees down
                "lens": 24},       # focal length, mm (full-frame: 24 wide, 35-50 normal, 85 tight)
                                   # each one number (held) or [start, end] (eased over the beat); omitted: the preset's
     "transition": "cut",          # into this beat: "cut", or {"blend": 12} (frames, from this beat's first frame)
     "whip": false,                # a whip pan: the jitter gate skips the beat
     "stills": [60],               # optional: frames (capture-wide, inside the beat) kept as store stills
     "subject_in_frame": true,     # optional: false = no subject to frame (the framing gate skips the beat)
     "height_pct": [50, 70],       # optional: the subject's height band, % of the frame (follow: 55-65 by default)
     "feet_visible": false,        # optional: the subject's feet are out of frame (a waist-up shot): the feet gate
                                   #   does not ask this beat for planted feet (default true: feet must log contacts)
     "occluded": true,             # optional: the beat means to hide the subject (behind a wall, in a crowd): the
                                   #   occlusion gate skips it (a reveal beat is skipped anyway)
     "note": "free text"}          # optional, shown in STORYBOARD.md
  ]
}
"""
import json
import math
import re
import sys
from pathlib import Path

SHOTS = ('establishing', 'follow', 'over_shoulder', 'action', 'reveal')
ACTIONS = ('idle', 'walk', 'run', 'attack')
CAMERA_KEYS = ('angle', 'dist', 'height', 'lens')
BEAT_KEYS = {'id', 'frames', 'shot', 'action', 'camera', 'transition', 'whip', 'stills', 'subject_in_frame',
             'height_pct', 'feet_visible', 'occluded', 'note'}
TOP_KEYS = {'name', 'fps', 'subject', 'beats', 'note'}
ACTION_KEYS = {'do', 'heading', 'at'}
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
LENS_MM = (8.0, 300.0)
SENSOR_MM = 24.0             # full-frame sensor height: lens mm -> vertical field of view
MIN_FRAMES = 12              # a shorter beat is a warning (0.4 s at 30 fps reads as a flash)
FOLLOW_PCT = 60.0            # follow "auto" distance: the subject at this % of the frame height

# The five shot presets: what a beat gets for each camera number it leaves out, and how the rig behaves.
#   binding  target: the rig turns with the subject's smoothed heading (it stays behind a running body)
#            world:  the rig holds the world direction it had at the beat's first frame (an orbit, a crane)
#   damping  seconds the camera position lags its goal; aim: seconds the aim lags the subject
#   screen   where the composer holds the aim point, x, y (0 = centre, +-0.5 = the frame edge)
PRESETS = {
    'establishing': {'angle': [0.0, 60.0], 'dist': 8.0, 'height': 3.5, 'lens': 24.0, 'binding': 'world',
                     'damping': 0.2, 'aim': 0.2, 'screen': [0.0, 0.0]},
    'follow': {'angle': 30.0, 'dist': 'auto', 'height': 'auto', 'lens': 33.0, 'binding': 'target',
               'damping': 0.3, 'aim': 0.3, 'screen': [0.0, 0.0]},
    'over_shoulder': {'angle': 20.0, 'dist': 1.8, 'height': 1.7, 'lens': 40.0, 'binding': 'target',
                      'damping': 0.2, 'aim': 0.2, 'screen': [-0.15, 0.0]},
    'action': {'angle': 60.0, 'dist': 3.2, 'height': 0.6, 'lens': 28.0, 'binding': 'target',
               'damping': 0.1, 'aim': 0.1, 'screen': [0.0, 0.0]},
    'reveal': {'angle': 160.0, 'dist': [1.6, 6.0], 'height': [1.2, 4.0], 'lens': 35.0, 'binding': 'world',
               'damping': 0.2, 'aim': 0.2, 'screen': [0.0, 0.0]},
}


def fov_of(lens_mm):
    """Vertical field of view, degrees, of a full-frame lens."""
    return math.degrees(2.0 * math.atan(SENSOR_MM / 2.0 / lens_mm))


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _pair(v):
    """A camera number as (start, end): one number is held."""
    return (v[0], v[1]) if isinstance(v, list) else (v, v)


def action_of(beat):
    """(do, heading, attack frames) of a beat; the beat's first frame for an attack with no "at"."""
    a = beat.get('action', 'idle')
    if isinstance(a, str):
        a = {'do': a}
    do = a.get('do', 'idle')
    at = list(a.get('at', [beat['frames'][0]] if do == 'attack' else []))
    return do, float(a.get('heading', 0.0)), at


def check(sheet, folder_name=None):
    """(errors, warnings) of a beat sheet (a dict). No errors: CineBuilder can build it."""
    errors, warnings = [], []
    if not isinstance(sheet, dict):
        return ['the beat sheet is not a JSON object'], []
    for k in sorted(set(sheet) - TOP_KEYS):
        errors.append(f'unknown top-level key "{k}" (known: {", ".join(sorted(TOP_KEYS))})')
    fps = sheet.get('fps')
    if not _int(fps) or not 1 <= fps <= 120:
        errors.append(f'fps {fps!r}: a whole number 1-120')
    name = sheet.get('name')
    if name is not None and (not isinstance(name, str) or not ID.match(name)):
        errors.append(f'name {name!r}: letters, digits, _ and - only')
    elif name is not None and folder_name is not None and name != folder_name:
        errors.append(f'name "{name}" differs from its folder "{folder_name}"')
    if 'subject' in sheet and (not isinstance(sheet['subject'], str) or not sheet['subject'].strip()):
        errors.append('subject: the name of an object in the scene')
    beats = sheet.get('beats')
    if not isinstance(beats, list) or not beats:
        errors.append('beats: a list of at least one beat')
        return errors, warnings
    seen = set()
    prev = None
    for i, b in enumerate(beats):
        where = f'beat {i + 1}'
        if not isinstance(b, dict):
            errors.append(f'{where}: not an object')
            prev = None
            continue
        bid = b.get('id')
        if not isinstance(bid, str) or not ID.match(bid):
            errors.append(f'{where}: id {bid!r}: letters, digits, _ and - only')
        else:
            where = f'beat {i + 1} ({bid})'
            if bid in seen:
                errors.append(f'{where}: the id is used twice')
            seen.add(bid)
        for k in sorted(set(b) - BEAT_KEYS):
            errors.append(f'{where}: unknown key "{k}" (known: {", ".join(sorted(BEAT_KEYS))}); timing is frames only')
        fr = b.get('frames')
        ok_frames = isinstance(fr, list) and len(fr) == 2 and all(_int(x) for x in fr) and 0 <= fr[0] <= fr[1]
        if not ok_frames:
            errors.append(f'{where}: frames {fr!r}: [first, last], whole numbers, first <= last')
        else:
            n = fr[1] - fr[0] + 1
            if prev is None and i == 0 and fr[0] != 0:
                errors.append(f'{where}: the first beat starts at frame {fr[0]}; it must start at 0')
            if prev is not None:
                if fr[0] <= prev[1]:
                    errors.append(f'{where}: frames {fr[0]}-{fr[1]} overlap the beat before it (it ends at {prev[1]})')
                elif fr[0] > prev[1] + 1:
                    errors.append(f'{where}: a gap: frames {prev[1] + 1}-{fr[0] - 1} belong to no beat')
            if n < MIN_FRAMES:
                warnings.append(f'{where}: {n} frames ({n / fps:.2f} s at {fps} fps) is short for a shot'
                                if _int(fps) and fps > 0 else f'{where}: {n} frames is short for a shot')
        shot = b.get('shot')
        if shot not in SHOTS:
            errors.append(f'{where}: shot {shot!r}: one of {", ".join(SHOTS)}')
        # the action
        a = b.get('action', 'idle')
        if isinstance(a, str):
            a = {'do': a}
        if not isinstance(a, dict):
            errors.append(f'{where}: action: a name ({", ".join(ACTIONS)}) or {{"do": ..., "heading": ..., "at": [...]}}')
        else:
            for k in sorted(set(a) - ACTION_KEYS):
                errors.append(f'{where}: action: unknown key "{k}" (known: {", ".join(sorted(ACTION_KEYS))})')
            if a.get('do', 'idle') not in ACTIONS:
                errors.append(f'{where}: action {a.get("do")!r}: one of {", ".join(ACTIONS)}')
            if 'heading' in a and not _num(a['heading']):
                errors.append(f'{where}: action heading {a["heading"]!r}: degrees')
            if 'heading' in a and a.get('do', 'idle') not in ('walk', 'run'):
                warnings.append(f'{where}: a heading on "{a.get("do", "idle")}" does nothing (walk and run use it)')
            if 'at' in a:
                if a.get('do') != 'attack':
                    errors.append(f'{where}: "at" belongs to an attack')
                elif not isinstance(a['at'], list) or not a['at'] or not all(_int(x) for x in a['at']):
                    errors.append(f'{where}: action at {a["at"]!r}: a list of frames')
                elif ok_frames:
                    for x in a['at']:
                        if not fr[0] <= x <= fr[1]:
                            errors.append(f'{where}: attack frame {x} is outside the beat ({fr[0]}-{fr[1]})')
                    if a['at'] != sorted(set(a['at'])):
                        errors.append(f'{where}: attack frames must rise, each once')
        # the camera
        cam = b.get('camera', {})
        if not isinstance(cam, dict):
            errors.append(f'{where}: camera: an object with {", ".join(CAMERA_KEYS)}')
            cam = {}
        for k in sorted(set(cam) - set(CAMERA_KEYS)):
            errors.append(f'{where}: camera: unknown key "{k}" (known: {", ".join(CAMERA_KEYS)})')
        for k in CAMERA_KEYS:
            if k not in cam:
                continue
            v = cam[k]
            if v == 'auto':
                if shot != 'follow' or k not in ('dist', 'height'):
                    errors.append(f'{where}: camera {k} "auto" is for a follow shot\'s dist and height only')
                continue
            pair = v if isinstance(v, list) else [v]
            if not (1 <= len(pair) <= 2) or not all(_num(x) for x in pair):
                errors.append(f'{where}: camera {k} {v!r}: a number or [start, end]')
                continue
            if k == 'dist' and min(pair) <= 0:
                errors.append(f'{where}: camera dist {v!r}: metres, above 0')
            if k == 'lens' and not all(LENS_MM[0] <= x <= LENS_MM[1] for x in pair):
                errors.append(f'{where}: camera lens {v!r}: {LENS_MM[0]:g}-{LENS_MM[1]:g} mm')
        # the transition into this beat
        t = b.get('transition', 'cut')
        if t != 'cut':
            n_blend = t.get('blend') if isinstance(t, dict) and set(t) == {'blend'} else None
            if not _int(n_blend) or n_blend < 1:
                errors.append(f'{where}: transition {t!r}: "cut" or {{"blend": frames}}')
            elif i == 0:
                errors.append(f'{where}: the first beat has nothing to blend from: use "cut"')
            elif ok_frames:
                if n_blend > fr[1] - fr[0] + 1:
                    errors.append(f'{where}: a {n_blend}-frame blend is longer than the beat')
                if prev is not None and n_blend > prev[1] - prev[0] + 1:
                    errors.append(f'{where}: a {n_blend}-frame blend is longer than the beat before it')
        if 'whip' in b and not isinstance(b['whip'], bool):
            errors.append(f'{where}: whip {b["whip"]!r}: true or false')
        if b.get('whip') and shot not in ('action', 'establishing'):
            warnings.append(f'{where}: a whip in a {shot} shot (the presets allow whips in action shots)')
        for k in ('subject_in_frame', 'feet_visible', 'occluded'):
            if k in b and not isinstance(b[k], bool):
                errors.append(f'{where}: {k} {b[k]!r}: true or false')
        if 'stills' in b:
            st = b['stills']
            if not isinstance(st, list) or not all(_int(x) for x in st):
                errors.append(f'{where}: stills {st!r}: a list of frames')
            elif ok_frames:
                for x in st:
                    if not fr[0] <= x <= fr[1]:
                        errors.append(f'{where}: still frame {x} is outside the beat ({fr[0]}-{fr[1]})')
        if 'height_pct' in b:
            h = b['height_pct']
            if not (isinstance(h, list) and len(h) == 2 and all(_num(x) for x in h) and 0 < h[0] < h[1] <= 100):
                errors.append(f'{where}: height_pct {h!r}: [low, high], 0-100, low < high')
        if 'note' in b and not isinstance(b['note'], str):
            errors.append(f'{where}: note: text')
        prev = fr if ok_frames else None
    return errors, warnings


def load(path):
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        raise SystemExit(f'cannot read {path}: {e}')


def normalise(sheet, name=None):
    """The rows CineBuilder reads: every preset default filled, numbers as start/end pairs, "auto" as -1, the blend
    in frames (0 = a cut). Call on a sheet check() passed."""
    rows = []
    for b in sheet['beats']:
        p = PRESETS[b['shot']]
        cam = dict(b.get('camera', {}))
        out = {'id': b['id'], 'first': b['frames'][0], 'last': b['frames'][1], 'shot': b['shot']}
        do, heading, at = action_of(b)
        out.update({'action': do, 'heading': heading, 'attackFrames': at})
        for k in CAMERA_KEYS:
            v = cam.get(k, p[k])
            s, e = (-1.0, -1.0) if v == 'auto' else _pair(v)
            out[k + '0'], out[k + '1'] = float(s), float(e)
        t = b.get('transition', 'cut')
        out['blendIn'] = 0 if t == 'cut' else int(t['blend'])
        out['whip'] = bool(b.get('whip', False))
        out['stills'] = list(b.get('stills', []))
        out['subjectInFrame'] = bool(b.get('subject_in_frame', True))
        out['feetVisible'] = bool(b.get('feet_visible', True))
        out['occluded'] = bool(b.get('occluded', False))
        lo, hi = b.get('height_pct', [0.0, 0.0])
        out['heightLo'], out['heightHi'] = float(lo), float(hi)
        out['worldBinding'] = p['binding'] == 'world'
        out['damping'], out['aimDamping'] = p['damping'], p['aim']
        out['screenX'], out['screenY'] = p['screen']
        rows.append(out)
    return {'name': name or sheet.get('name', ''), 'fps': sheet['fps'], 'subject': sheet.get('subject', ''),
            'frames': sheet['beats'][-1]['frames'][1] + 1, 'followPct': FOLLOW_PCT, 'sensorMm': SENSOR_MM,
            'beats': rows}


def _span(s, e, unit='', fmt='{:g}', auto=False):
    if auto and s < 0:
        return 'auto'
    return (fmt.format(s) + unit) if s == e else f'{fmt.format(s)}{unit} → {fmt.format(e)}{unit}'


def storyboard(sheet, name=None):
    """STORYBOARD.md: one table row per beat, frames and seconds side by side."""
    n = normalise(sheet, name)
    fps = n['fps']
    total = n['frames']
    lines = [f'# Storyboard: {n["name"] or "cinematic"}', '',
             f'Generated from BEATS.json by tools/cine_beats.py: edit BEATS.json, not this file. '
             f'{total} frames at {fps} fps = {total / fps:.2f} s.', '',
             '| # | frames | seconds | shot | subject does | angle | dist m | height m | lens mm | in | whip | stills | note |',
             '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for i, (b, src) in enumerate(zip(n['beats'], sheet['beats'])):
        does = b['action']
        if does in ('walk', 'run'):
            does += f' heading {b["heading"]:g}°'
        elif does == 'attack':
            does += ' at ' + ', '.join(str(x) for x in b['attackFrames'])
        sec = f'{b["first"] / fps:.2f}-{(b["last"] + 1) / fps:.2f}'
        into = 'cut' if b['blendIn'] == 0 else f'blend {b["blendIn"]}'
        lines.append('| ' + ' | '.join([
            str(i + 1), f'{b["first"]}-{b["last"]}', sec, b['shot'], does,
            _span(b['angle0'], b['angle1'], '°'), _span(b['dist0'], b['dist1'], auto=True), _span(b['height0'], b['height1'], auto=True),
            _span(b['lens0'], b['lens1']), into, 'yes' if b['whip'] else '', ', '.join(str(x) for x in b['stills']),
            (src.get('note') or '').replace('|', '/')]) + ' |')
    lines += ['', 'Angle: degrees round the subject from straight behind, + to its right. Height: above its feet. '
              'Lens: full-frame focal length. "in": the transition into the beat.', '']
    return '\n'.join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in ('check', 'storyboard', 'normalise'):
        print(__doc__.split('\n\n')[1])
        return 2
    path = Path(argv[1])
    sheet = load(path)
    # in a game the sheet is Cinematics/<name>/BEATS.json: the folder names it
    folder = path.parent.name if path.resolve().parent.parent.name == 'Cinematics' else None
    errors, warnings = check(sheet, folder)
    for w in warnings:
        print(f'WARNING {w}')
    for e in errors:
        print(f'ERROR {e}')
    if errors:
        print(f'{path}: {len(errors)} error(s)')
        return 1
    if argv[0] == 'check':
        n = normalise(sheet)
        print(f'{path}: ok, {len(n["beats"])} beats, {n["frames"]} frames ({n["frames"] / n["fps"]:.2f} s)')
        return 0
    if argv[0] == 'storyboard':
        out = Path(argv[2]) if len(argv) > 2 else path.parent / 'STORYBOARD.md'
        out.write_text(storyboard(sheet, folder), encoding='utf-8')
        print(f'storyboard: {out}')
        return 0
    if len(argv) < 3:
        print('normalise needs an output path')
        return 2
    out = Path(argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(normalise(sheet, folder), indent=1) + '\n', encoding='utf-8')
    print(f'normalised: {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
