"""Shared, Blender-free parts of the Blender hero-shot path (forge-cinematics): the hero sheet, the rig-map bone
roles, the camera spring, Blender -> Unity axes and the frame-log rows that tools/cine_gates.py reads.

Vendored from the standalone blender-animator skill (references/camera.md, scripts/compose_clips.py,
scripts/metrics.py), ported off Mixamo-only names onto tools/blender/rigmap.py. Plain Python 3.9, standard library
only: Blender's Python (cine_shot.py, cine_motion.py) and the kit's tests both import it.

Hero sheet: Cinematics/<name>/HERO.json. Its beats use the BEATS.json row fields (id, frames, shot, action, camera
angle/dist/height/lens, transition, whip, stills, height_pct, note) so a beat reads the same in both paths; the keys
only a Blender render needs sit beside them:
{
  "name": "hero",
  "fps": 30,
  "resolution": [1920, 1080],
  "character": "Assets/Characters/Player/Player.character.json",   # a forge character (its "model" and slot clips),
                                                                    # or an FBX; the game root is the base
  "clips": {"walk": "Walk_Loop"},        # optional: action -> clip name, overrides the character's slots
  "facing": 0,                           # degrees: the character walks along +Y turned this much to its right
  "keyart": {"frame": 120, "resolution": [3840, 2160], "camera": {...}},  # optional key-art still
  "look": {"ground": [0.32, 0.30, 0.27], "sun_elevation": 28, "sun_azimuth": 140},   # optional
  "beats": [
    {"id": "b01_walk", "frames": [0, 74], "shot": "follow", "action": "walk",
     "camera": {"angle": [160, 165], "dist": [3.2, 2.6], "height": 1.5, "lens": [40, 45], "aim_height": 1.2}},
    {"id": "b02_stop", "frames": [75, 134], "shot": "follow", "action": "idle", "transition": {"blend": 16},
     "camera": {"angle": [165, 170], "dist": [2.6, 1.8], "height": 1.55, "lens": [45, 55], "aim_height": 1.35}}
  ]
}
camera.angle: degrees round the subject from straight behind, + to its right (180 = in front, facing him).
camera.dist: metres from the aim point along the ground; camera.height: metres above the ground (the feet);
camera.lens: full-frame focal length, mm (vertical field of view from a 24 mm sensor height, as BEATS.json);
camera.aim_height: metres above the ground the camera aims at (default: half the character's height).
Each is one number (held) or [start, end] (eased over the beat with a smoothstep).
action: idle | walk | run, or the name of any clip of the character's sources.
transition: "cut" or {"blend": N}: the clip crossfades over N frames centred on the beat's first frame (the
camera never cuts in a hero shot: one continuous take).
"""
import math

SHOTS = ('establishing', 'follow', 'over_shoulder', 'action', 'reveal')
CAMERA_KEYS = ('angle', 'dist', 'height', 'lens', 'aim_height')
SENSOR_MM = 24.0                 # vertical sensor size: lens mm -> vertical field of view (as cine_beats.py)
DEFAULT_CAMERA = {'angle': 160.0, 'dist': 3.0, 'height': 1.5, 'lens': 40.0}
DEFAULT_BLEND = 12               # frames, a beat with {"blend": true} or a change of clip without a transition
CONTACT_BAND = 0.015             # m above the ball's lowest height in the window: planted (metrics.py, FrameLog.cs)
CONTACT_WINDOW_S = 0.7           # s each side of a frame for the lowest height (FrameLog.cs)
CONTACT_MAX = 0.10               # m: a ball higher than this is never planted
AHEAD_M = 0.5                    # aim ahead of the smoothed hips along travel at full speed (camera.md)
SPRING_POS = (4.0, 0.85)         # omega rad/s, zeta: camera position (camera.md)
SPRING_AIM = (7.0, 1.0)          # aim point: faster, so the subject never leaves frame
ACTION_SLOTS = {'idle': ('idle',), 'walk': ('walk',), 'run': ('run', 'jog', 'sprint')}


# ---------------------------------------------------------------- rig map
def rig_parts(bones):
    """Bone roles the hero path needs, from a rig map's {canonical: own name}: hips, root, head, hands and per side
    (L, R) the (ball, ankle, knee-chain) triple compose_clips.py hard-coded as mixamorig:LeftToeBase / LeftFoot /
    LeftLeg. The ball falls back to the ankle when the rig has no toes. Raises ValueError when a leg is missing."""
    get = bones.get
    if not get('hips'):
        raise ValueError('rig map has no hips')
    feet = {}
    for s in ('L', 'R'):
        ankle, shin = get(f'foot.{s}'), get(f'lower_leg.{s}')
        if not ankle or not shin:
            raise ValueError(f'rig map has no foot.{s} / lower_leg.{s}: cannot plant that foot')
        feet[s] = (get(f'toes.{s}') or ankle, ankle, shin)
    joints = {k: get(c) for k, c in (('Head', 'head'), ('LeftHand', 'hand.L'), ('RightHand', 'hand.R')) if get(c)}
    return {'hips': get('hips'), 'root': get('root'), 'feet': feet, 'joints': joints}


# ---------------------------------------------------------------- the hero sheet
def pair(v):
    return (float(v[0]), float(v[1])) if isinstance(v, (list, tuple)) else (float(v), float(v))


def smoothstep(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def fov_deg(lens_mm):
    return math.degrees(2.0 * math.atan(SENSOR_MM / 2.0 / lens_mm))


def check_sheet(sheet):
    """Errors of a hero sheet (a dict): beats in frame order from 0, no gaps, known shots, camera numbers."""
    errors = []
    beats = sheet.get('beats')
    fps = sheet.get('fps', 30)
    if not isinstance(fps, int) or not 1 <= fps <= 120:
        errors.append(f'fps {fps!r}: a whole number 1-120')
    res = sheet.get('resolution', [1920, 1080])
    if not (isinstance(res, list) and len(res) == 2 and all(isinstance(x, int) and x > 0 for x in res)):
        errors.append(f'resolution {res!r}: [width, height]')
    if not isinstance(beats, list) or not beats:
        return errors + ['no beats']
    nxt, seen = 0, set()
    for i, b in enumerate(beats):
        bid = b.get('id', f'#{i}')
        if bid in seen:
            errors.append(f'beat {bid}: id used twice')
        seen.add(bid)
        fr = b.get('frames')
        if not (isinstance(fr, list) and len(fr) == 2 and all(isinstance(x, int) for x in fr) and fr[0] <= fr[1]):
            errors.append(f'beat {bid}: frames {fr!r} is not [first, last]')
            continue
        if fr[0] != nxt:
            errors.append(f'beat {bid}: starts at {fr[0]}, the frame after the last beat is {nxt}')
        nxt = fr[1] + 1
        if b.get('shot', 'follow') not in SHOTS:
            errors.append(f'beat {bid}: shot {b.get("shot")!r} (known: {", ".join(SHOTS)})')
        for k, v in (b.get('camera') or {}).items():
            if k not in CAMERA_KEYS:
                errors.append(f'beat {bid}: camera.{k} unknown (known: {", ".join(CAMERA_KEYS)})')
                continue
            vals = v if isinstance(v, list) else [v]
            if len(vals) not in (1, 2) or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in vals):
                errors.append(f'beat {bid}: camera.{k} {v!r} is not a number or [start, end]')
            elif k == 'lens' and not all(8 <= x <= 300 for x in vals):
                errors.append(f'beat {bid}: lens {v!r} outside 8-300 mm')
            elif k == 'dist' and not all(x > 0 for x in vals):
                errors.append(f'beat {bid}: dist {v!r} must be > 0')
        t = b.get('transition', 'cut')
        if not (t == 'cut' or isinstance(t, dict) and set(t) <= {'blend'}):
            errors.append(f'beat {bid}: transition {t!r} is "cut" or {{"blend": frames}}')
    kf = (sheet.get('keyart') or {}).get('frame')
    if kf is not None and not (isinstance(kf, int) and 0 <= kf < nxt):
        errors.append(f'keyart.frame {kf!r} is outside the beats (0-{nxt - 1})')
    return errors


def frame_count(sheet):
    return sheet['beats'][-1]['frames'][1] + 1


def beat_at(sheet, f):
    for b in sheet['beats']:
        if b['frames'][0] <= f <= b['frames'][1]:
            return b
    return sheet['beats'][-1]


def camera_at(sheet, f, default_aim):
    """{angle, dist, height, lens, aim_height} at frame f: each beat eases its [start, end] with a smoothstep; a
    number the beat leaves out keeps the last beat's end value (the first beat: DEFAULT_CAMERA)."""
    held = dict(DEFAULT_CAMERA, aim_height=default_aim)
    for b in sheet['beats']:
        a, z = b['frames']
        cam = b.get('camera') or {}
        if f < a:
            break
        u = smoothstep((f - a) / (z - a)) if z > a else 1.0
        out = {}
        for k in CAMERA_KEYS:
            s, e = pair(cam[k]) if k in cam else (held[k], held[k])
            out[k] = s + (e - s) * (u if f <= z else 1.0)
            held[k] = e
        if f <= z:
            return out
    return dict(held)


def segments(sheet):
    """Clip segments for cine_motion: [{action, frames, blend}] with neighbouring beats of the same action merged.
    blend: crossfade frames into this segment (0 for the first and for a cut between two different actions)."""
    out = []
    for b in sheet['beats']:
        act = b.get('action', 'idle')
        act = act.get('do', 'idle') if isinstance(act, dict) else act
        t = b.get('transition', 'cut')
        if out and out[-1]['action'] == act:
            out[-1]['frames'][1] = b['frames'][1]
            continue
        blend = 0
        if out:
            blend = int(t['blend']) if isinstance(t, dict) and t.get('blend') not in (None, True) else DEFAULT_BLEND
        out.append({'action': act, 'frames': list(b['frames']), 'blend': blend})
    return out


def clip_for(action, slots, overrides=None):
    """Clip name for an action: the sheet's "clips" override, then the forge character's slot (idle, walk, run ...),
    else the action is taken as a clip name. slots: [{id, clip}] from <Name>.character.json."""
    if overrides and action in overrides:
        return overrides[action]
    by_id = {s.get('id'): s.get('clip') for s in slots or []}
    for sid in ACTION_SLOTS.get(action, (action,)):
        if by_id.get(sid):
            return by_id[sid]
    return action


# ---------------------------------------------------------------- camera (references/camera.md)
def cycle_average(xs, n):
    """Centred moving average of exactly n frames (one gait cycle), edges padded: removes the hips' stride sway."""
    n = max(1, int(n))
    lo, hi = n // 2, n - 1 - n // 2
    pad = [xs[0]] * lo + list(xs) + [xs[-1]] * hi
    dim = len(xs[0])
    out, acc = [], [sum(p[c] for p in pad[:n]) for c in range(dim)]
    for i in range(len(xs)):
        out.append(tuple(a / n for a in acc))
        if i + n < len(pad):
            acc = [acc[c] - pad[i][c] + pad[i + n][c] for c in range(dim)]
    return out


def gradient(xs, dt):
    n, dim = len(xs), len(xs[0])
    if n == 1:
        return [tuple(0.0 for _ in range(dim))]
    out = []
    for i in range(n):
        a, b = (i - 1, i + 1) if 0 < i < n - 1 else ((0, 1) if i == 0 else (n - 2, n - 1))
        out.append(tuple((xs[b][c] - xs[a][c]) / ((b - a) * dt) for c in range(dim)))
    return out


def spring(target, dt, w, z, sub=20):
    """Damped spring with target-velocity feed-forward (no steady lag), semi-implicit Euler, sub steps a frame."""
    vel = gradient(target, dt)
    dim = len(target[0])
    x, v = list(target[0]), list(vel[0])
    out = [tuple(x)]
    h = dt / sub
    for n in range(1, len(target)):
        for s in range(sub):
            a = (s + 0.5) / sub
            for c in range(dim):
                tg = target[n - 1][c] * (1 - a) + target[n][c] * a
                tv = vel[n - 1][c] * (1 - a) + vel[n][c] * a
                v[c] += (w * w * (tg - x[c]) + 2 * z * w * (tv - v[c])) * h
                x[c] += v[c] * h
        out.append(tuple(x))
    return out


def camera_goal(subject, heading_deg, cam):
    """World camera position and aim point (Blender axes, Z up) for one frame. subject: smoothed hips (x, y, z);
    heading_deg: the subject's facing, 0 = +Y, + turns to its right (clockwise seen from above); cam: camera_at()."""
    # straight behind the subject is -facing; the angle turns round him towards his right (counter-clockwise)
    back = (-math.sin(math.radians(heading_deg)), -math.cos(math.radians(heading_deg)))
    ca, sa = math.cos(math.radians(cam['angle'])), math.sin(math.radians(cam['angle']))
    d = (back[0] * ca - back[1] * sa, back[0] * sa + back[1] * ca)
    aim = (subject[0], subject[1], cam['aim_height'])
    pos = (aim[0] + d[0] * cam['dist'], aim[1] + d[1] * cam['dist'], cam['height'])
    return pos, aim


# ---------------------------------------------------------------- Blender -> Unity (the frame log's axes)
def to_unity(v):
    """Blender (right-handed, Z up) point -> Unity (left-handed, Y up): x stays, Blender y (forward) is Unity z."""
    return (v[0], v[2], v[1])


def quat_from_matrix(m):
    """(x, y, z, w) of a 3x3 rotation matrix given as rows."""
    t = m[0][0] + m[1][1] + m[2][2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        q = ((m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s, 0.25 * s)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        q = (0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s, (m[2][1] - m[1][2]) / s)
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        q = ((m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s, (m[0][2] - m[2][0]) / s)
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        q = ((m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s, (m[1][0] - m[0][1]) / s)
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q)


def unity_camera_rotation(right, up, back):
    """Unity camera rotation (x, y, z, w) from a Blender camera's world axes (its local +X, +Y and +Z: the camera
    looks down -Z). Unity cameras look down +Z with +Y up, so the columns are right, up and forward in Unity axes."""
    r, u, f = to_unity(right), to_unity(up), to_unity(tuple(-c for c in back))
    rows = [[r[i], u[i], f[i]] for i in range(3)]
    return quat_from_matrix(rows)


# ---------------------------------------------------------------- frame log (tools/cine_gates.py format)
def contact_flags(heights, fps):
    """Per frame, planted or not, for one foot's ball heights (m above the ground): within CONTACT_BAND of its
    lowest height in +-CONTACT_WINDOW_S and under CONTACT_MAX (the rule FrameLog.cs uses)."""
    half = max(1, round(CONTACT_WINDOW_S * fps))
    n = len(heights)
    out = []
    for i, h in enumerate(heights):
        low = min(heights[max(0, i - half):min(n, i + half + 1)])
        out.append(h < low + CONTACT_BAND and h < CONTACT_MAX)
    return out


def log_shots(sheet):
    """The frame log's "shots": one per beat (its id, frames, shot type and the gates' own keys)."""
    out = []
    for b in sheet['beats']:
        s = {'name': b.get('id', f'b{len(out):02d}'), 'frames': list(b['frames']), 'type': b.get('shot', 'follow')}
        for k_in, k_out in (('whip', 'whip'), ('height_pct', 'height_pct'), ('stills', 'stills'),
                            ('subject_in_frame', 'subject')):
            if k_in in b:
                s[k_out] = b[k_in]
        out.append(s)
    return out
