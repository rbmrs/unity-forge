"""Shared, Blender-free parts of the Blender hero-shot path (forge-cinematics): the hero sheet, the rig-map bone
roles, the camera spring, Blender -> Unity axes and the frame-log rows that tools/cine_gates.py reads.

Vendored from the standalone blender-animator skill (references/camera.md, scripts/compose_clips.py,
scripts/metrics.py), ported off Mixamo-only names onto tools/blender/rigmap.py. Plain Python 3.9, standard library
only: Blender's Python (cine_shot.py, cine_motion.py) and the kit's tests both import it.

Hero sheet: Cinematics/<name>/HERO.json. Its beats use the BEATS.json row fields (id, frames, shot, action, camera
angle/dist/height/lens, transition, stills, height_pct, note; no whip: the spring camera cannot whip) so a beat reads the same in both paths; the keys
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
action: idle | walk | run, or the name of any clip of the character's sources (or {"do": <that>}).
transition: into this beat. Left out: one continuous take, and a change of clip crossfades over DEFAULT_BLEND (12)
frames centred on the beat's first frame. {"blend": N}: the same over N frames. "cut": a real cut: the pose switches
clip on the beat's first frame (no crossfade) and the camera cuts (its spring starts again at the new beat's goal).
The frame log marks each beat "continuous": true unless a cut starts it (the jitter gate then measures across the beat
boundary: it is no camera cut), and "clip_blend": N for a crossfade (reported; the framing band is not skipped for it:
the camera never blends between two rigs here). Optional per beat as in BEATS.json: stills, height_pct,
subject_in_frame, feet_visible (false: the feet are out of frame), occluded (true: the beat means to hide him), note.
Unknown keys are errors, as in BEATS.json (a typo must not be dropped without a word).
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
TOP_KEYS = {'name', 'fps', 'resolution', 'character', 'sources', 'clips', 'facing', 'keyart', 'look', 'beats', 'note'}
BEAT_KEYS = {'id', 'frames', 'shot', 'action', 'camera', 'transition', 'stills', 'height_pct',
             'subject_in_frame', 'feet_visible', 'occluded', 'note'}
KEYART_KEYS = {'frame', 'resolution', 'camera'}
LOOK_KEYS = {'ground', 'sky', 'sun_elevation', 'sun_azimuth', 'sun_strength', 'sky_strength', 'samples'}
# limb test (FrameLog.cs uses the same numbers): body capsules as a share of the character's height, and the points on
# each forearm tested against them (0: the elbow, 1: the wrist, 1.3: the palm). A core, smaller than a real body: a
# hand on a hip or a forearm across the chest stays clear, so a hit is a limb through the body.
LIMB_TORSO_R = 0.05
LIMB_THIGH_R = 0.03
LIMB_POINTS = (0.5, 0.75, 1.0, 1.3)
LIMB_BONES = ('hips', 'neck', 'upper_leg.L', 'lower_leg.L', 'upper_leg.R', 'lower_leg.R', 'lower_arm.L', 'hand.L',
              'lower_arm.R', 'hand.R')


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
    limbs = {c: get(c) or (get('upper_chest') or get('chest') if c == 'neck' else None) for c in LIMB_BONES}
    return {'hips': get('hips'), 'root': get('root'), 'feet': feet, 'joints': joints,
            'limbs': limbs if all(limbs.values()) else None}


# ---------------------------------------------------------------- limb through body
def _seg_dist(p, a, b):
    ab = [b[i] - a[i] for i in range(3)]
    ap = [p[i] - a[i] for i in range(3)]
    den = sum(x * x for x in ab) or 1e-18
    t = min(1.0, max(0.0, sum(ap[i] * ab[i] for i in range(3)) / den))
    return math.sqrt(sum((p[i] - (a[i] + t * ab[i])) ** 2 for i in range(3)))


def limb_test(pos, height):
    """A hand or forearm through the body, from joint positions pos {LIMB_BONES canonical: (x, y, z)} (metres, any
    axes) of a character height metres tall. Returns {clip, clearance_cm, hit}: clearance is the smallest distance of a
    forearm point outside the torso (hips to neck) and thigh (upper to lower leg) capsules, negative inside; hit names
    the point when it is inside (else None)."""
    caps = (('torso', pos['hips'], pos['neck'], LIMB_TORSO_R * height),
            ('left thigh', pos['upper_leg.L'], pos['lower_leg.L'], LIMB_THIGH_R * height),
            ('right thigh', pos['upper_leg.R'], pos['lower_leg.R'], LIMB_THIGH_R * height))
    best, hit, clip = float('inf'), None, False
    for side, s in (('Left', 'L'), ('Right', 'R')):
        e, w = pos[f'lower_arm.{s}'], pos[f'hand.{s}']
        for u in LIMB_POINTS:
            p = [e[i] + (w[i] - e[i]) * u for i in range(3)]
            for name, a, b, rad in caps:
                c = _seg_dist(p, a, b) - rad
                if c < best:
                    best = c
                    hit = f"{side} {'palm' if u > 1 else 'wrist' if u == 1 else 'forearm'} in {name}"
                clip = clip or c < 0
    return {'clip': clip, 'clearance_cm': round(best * 100, 2), 'hit': hit if clip else None}


# ---------------------------------------------------------------- the hero sheet
def pair(v):
    return (float(v[0]), float(v[1])) if isinstance(v, (list, tuple)) else (float(v), float(v))


def smoothstep(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def _ease(u, t):
    """A monotone 0..1 ease with flat ends; t in (-1, 1) moves its mass: t = 0 is smoothstep, t > 0 eases in later
    (smoothstep(u^p)), t < 0 earlier (its mirror)."""
    if t >= 0:
        return smoothstep(u ** (1.0 / (1.0 - t)))
    return 1.0 - smoothstep((1.0 - u) ** (1.0 / (1.0 + t)))


def ease_travel(path, a, b, t_max=0.95):
    """path: per-frame root XY(Z) positions (tuples). Returns a copy with frames a..b re-timed so the velocity goes
    from the one entering frame a to the one leaving frame b without overshoot: each step is v_a (1 - g) + v_b g for
    a monotone ease g, picked so the steps still add up to path[b] - path[a] (the ends do not move). A crossfade whose
    anchor offset fades in with the clip weight adds that offset as a bump of speed in mid-blend (#31: a walk sped up
    by 25% before it stopped); this keeps the same start, end and total travel and lets the speed fall (or rise)
    monotonically. What the velocities cannot carry along v_a - v_b (a sideways part of the offset, or more travel
    than the ease family reaches) is spread over the window as a smootherstep (no jump of acceleration at its ends)."""
    n = b - a
    N = len(path)
    if n < 2 or a < 1 or b + 1 >= N:
        return [tuple(p) for p in path]
    d = len(path[0])
    sub = lambda p, q: [p[i] - q[i] for i in range(d)]
    dot = lambda p, q: sum(p[i] * q[i] for i in range(d))
    va, vb, D = sub(path[a], path[a - 1]), sub(path[b + 1], path[b]), sub(path[b], path[a])
    e = sub(va, vb)
    ee = dot(e, e)
    out = [tuple(p) for p in path]
    if ee < 1e-12:
        return out
    us = [(i - 0.5) / n for i in range(1, n + 1)]
    want = (dot(D, e) - n * dot(vb, e)) / (n * ee)          # wanted mean of (1 - g) over the steps

    def mean_rest(t):
        return sum(1.0 - _ease(u, t) for u in us) / n
    lo, hi = -t_max, t_max
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if mean_rest(mid) < want:
            lo = mid
        else:
            hi = mid
    t = 0.5 * (lo + hi)
    steps = [[va[i] * (1 - _ease(u, t)) + vb[i] * _ease(u, t) for i in range(d)] for u in us]
    r = sub(D, [sum(s[i] for s in steps) for i in range(d)])
    bell = [(u * (1 - u)) ** 2 for u in us]          # smootherstep's velocity: no step of acceleration at the ends
    W = sum(bell)
    p = list(path[a])
    for k, (s, w) in enumerate(zip(steps, bell)):
        p = [p[i] + s[i] + r[i] * w / W for i in range(d)]
        out[a + 1 + k] = tuple(p)
    return out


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
    for k in sorted(set(sheet) - TOP_KEYS):
        errors.append(f'unknown top-level key "{k}" (known: {", ".join(sorted(TOP_KEYS))})')
    for key, known in (('keyart', KEYART_KEYS), ('look', LOOK_KEYS)):
        if key in sheet and not isinstance(sheet[key], dict):
            errors.append(f'{key}: an object')
        for k in sorted(set(sheet.get(key) or {}) - known if isinstance(sheet.get(key), dict) else ()):
            errors.append(f'{key}: unknown key "{k}" (known: {", ".join(sorted(known))})')
    for k in sorted(set((sheet.get('keyart') or {}).get('camera') or {}) - set(CAMERA_KEYS)
                    if isinstance(sheet.get('keyart'), dict) else ()):
        errors.append(f'keyart.camera: unknown key "{k}" (known: {", ".join(CAMERA_KEYS)})')
    if not isinstance(beats, list) or not beats:
        return errors + ['no beats']
    nxt, seen = 0, set()
    for i, b in enumerate(beats):
        if not isinstance(b, dict):
            errors.append(f'beat #{i}: an object')
            continue
        bid = b.get('id', f'#{i}')
        for k in sorted(set(b) - BEAT_KEYS):
            errors.append(f'beat {bid}: unknown key "{k}" (known: {", ".join(sorted(BEAT_KEYS))})')
        act = b.get('action', 'idle')
        if isinstance(act, dict):
            if set(act) - {'do'} or not isinstance(act.get('do'), str):
                errors.append(f'beat {bid}: action {act!r}: a clip or action name, or {{"do": name}} (the hero path '
                              f'has no heading or attack frames)')
        elif not isinstance(act, str):
            errors.append(f'beat {bid}: action {act!r}: a clip or action name')
        if 'whip' in b:
            errors.append(f'beat {bid}: whip: the hero camera is one spring-smoothed take and cannot whip (a whip would '
                          f'only hide frames from the jitter gate); use a BEATS.json cutscene for a whip')
        for k in ('subject_in_frame', 'feet_visible', 'occluded'):
            if k in b and not isinstance(b[k], bool):
                errors.append(f'beat {bid}: {k} {b[k]!r}: true or false')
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
        t = b.get('transition')
        if not (t is None or t == 'cut' or isinstance(t, dict) and set(t) == {'blend'}
                and isinstance(t['blend'], int) and not isinstance(t['blend'], bool) and t['blend'] > 0):
            errors.append(f'beat {bid}: transition {t!r} is "cut" or {{"blend": frames > 0}} (left out: a crossfade '
                          f'of {DEFAULT_BLEND} frames in one take)')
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
    blend: crossfade frames into this segment: 0 for the first and for a "cut" (the pose switches on the frame),
    {"blend": N} N, a change of clip with no transition DEFAULT_BLEND."""
    out = []
    for b in sheet['beats']:
        act = b.get('action', 'idle')
        act = act.get('do', 'idle') if isinstance(act, dict) else act
        t = b.get('transition')
        if out and out[-1]['action'] == act:
            out[-1]['frames'][1] = b['frames'][1]
            continue
        blend = 0
        if out and t != 'cut':
            blend = int(t['blend']) if isinstance(t, dict) else DEFAULT_BLEND
        out.append({'action': act, 'frames': list(b['frames']), 'blend': blend})
    return out


def camera_cuts(sheet):
    """First frames of the beats a "cut" starts: the camera cuts there (a new take)."""
    return [b['frames'][0] for k, b in enumerate(sheet['beats']) if k and b.get('transition') == 'cut']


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
def contact_window(i, n, half):
    """The frames [lo, hi) of the window round frame i for the lowest height: +-half, slid inwards at the take's
    edges so it always spans 2 half + 1 frames (the whole take when shorter). Clipped at the edge, a take that
    starts in a toe-off sees no stance before it and measures the band from the toe-off itself (#32)."""
    w = min(n, 2 * half + 1)
    lo = min(max(0, i - half), n - w)
    return lo, lo + w


def contact_flags(heights, fps, band=CONTACT_BAND):
    """Per frame, planted or not, for one foot's ball heights (m above the ground): within band (CONTACT_BAND) of its
    lowest height in a 2 x CONTACT_WINDOW_S window round the frame (contact_window) and under CONTACT_MAX (the rule
    FrameLog.cs uses). A window, not the whole take: clips plant the feet at different heights."""
    half = max(1, round(CONTACT_WINDOW_S * fps))
    n = len(heights)
    out = []
    for i, h in enumerate(heights):
        lo, hi = contact_window(i, n, half)
        out.append(h < min(heights[lo:hi]) + band and h < CONTACT_MAX)
    return out


def group_lows(heights, groups=None, q=None):
    """Per frame, the low its foot-lock contact is measured from: the q quantile (None: the lowest) of the heights
    of the frames in the same group (groups: per frame, the clip segment that leads the pose; None: the whole take).
    Clips plant the feet at different heights (an idle 0.9 cm under its walk), so a take-wide low cut the walk's
    contacts short and let the lock skip the first contact of a take (#32)."""
    groups = list(groups) if groups else [0] * len(heights)
    ref = {}
    for g in set(groups):
        h = sorted(z for z, gg in zip(heights, groups) if gg == g)
        ref[g] = h[0] if q is None else h[int(q * len(h))]
    return [ref[g] for g in groups]


def log_shots(sheet):
    """The frame log's "shots": one per beat (its id, frames, shot type and the gates' own keys). A beat no "cut" starts
    is "continuous" (one take with the beat before: no camera cut for the jitter gate); a crossfade into the beat's
    clip is "clip_blend" frames (no "blend_in": that key means a camera blend between two rigs, which skips the
    framing band, and a hero shot's camera never blends)."""
    out = []
    starts = {s['frames'][0]: s['blend'] for s in segments(sheet)}
    for k, b in enumerate(sheet['beats']):
        s = {'name': b.get('id', f'b{len(out):02d}'), 'frames': list(b['frames']), 'type': b.get('shot', 'follow')}
        if k and b.get('transition') != 'cut':
            s['continuous'] = True
        if starts.get(b['frames'][0]):
            s['clip_blend'] = starts[b['frames'][0]]
        for k_in, k_out in (('height_pct', 'height_pct'), ('stills', 'stills'),
                            ('subject_in_frame', 'subject'), ('feet_visible', 'feet_visible'),
                            ('occluded', 'occluded')):
            if k_in in b:
                s[k_out] = b[k_in]
        out.append(s)
    return out
