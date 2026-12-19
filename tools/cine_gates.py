"""Quality gates for a captured cinematic (forge-cinematics skill), read from the Unity per-frame JSON log.

  python3 tools/cine_gates.py <framelog.json> [--video out.mp4] [--output <format>=<path> ...] [--gif-start S]
                               [--json report.json]
  python3 tools/cine_gates.py --trailer <cut.mp4> [--hold S-E ...] [--json report.json]     an assembled trailer

Prints a PASS / FAIL / SKIP table. Exit code 1 when a gate fails, 2 on bad input. Python stdlib only.
JSON report: {pass, gates: [{id, name, value, threshold, unit, pass, ...details}], skipped: [{id, name, reason}]}.
--trailer: one gate "trailer" on an assembled file (no frame log): H.264 yuv420p, 1920x1080 or 3840x2160, 30 or 60
fps, 30-60 s; no black run >= 0.5 s outside the --hold spans and the 1 s fade at each end; no frozen run >= 0.5 s
outside the holds (title cards and the logo are declared holds); loudness -18 to -12 LUFS and true peak <= -1 dBTP,
measured only when the file has an audio stream.
Never loosen a limit to make a shot pass: fix the shot.

Gates (limits are constants below):
  jitter    camera rotation RMS of the 2nd difference (angular acceleration per frame), degrees  <= 0.15
            Frames next to a camera cut and frames inside a whip are left out. A shot marked "continuous": true is one
            take with the shot before (a Blender hero shot's beats): its boundary is no cut and is measured.
            Also reported, not gated: the blender-animator metric (rotation residual from a centred
            9-frame moving average of the view direction, same 0.15 limit there) and position residual in mm.
  framing   subject bounds inside the safe area on 100% of the frames of every shot with a subject,
            and subject height (y1 - y0) inside the shot type's band: follow 55-65% of frame height.
            A shot may set "height_pct": [lo, hi] for its own band; other shot types have no band by default.
            A shot's first "blend_in" frames (the picture still blends from the shot before) skip the band, not the
            safe area: the band belongs to the shot, and a blend from a wide shot passes through other sizes.
  feet      every contact (a run of consecutive frames with the foot's contact flag on): largest
            horizontal drift (Unity x/z) from the first contact frame, cm  < 2
            The release counts too: for 0.1 s after a contact ends, while the foot stays on the ground (under
            3 cm, or no higher than at its last contact frame) and has not planted again, its drift from the last
            contact frame (a foot lock let go slid 45 cm into the idle stance with no lift; a step lifts).
            Nothing to measure fails: frames of a shot that shows the feet (a subject, not "feet_visible": false) with
            no feet in the log, or no contact frame at all. Every shot "feet_visible": false: skipped (listed).
  clipping  frames with "near_clip": true (camera near plane inside a collider) or "limb_clip": true (a hand or
            forearm inside the torso or a thigh capsule: FrameLog.cs, cine_common.limb_test) = 0. A subject frame with
            no "limb_clip" key fails: the limb half measured nothing.
  occlusion "subject_visible" (0..1, the share of the subject no set geometry hides) >= 0.80 on every frame of every
            shot with a subject, except reveal shots and shots marked "occluded": true. A checked frame with no
            "subject_visible" fails. No frame left to check: skipped (listed).
  spec      only with --video: ffprobe fps, resolution and codec equal the log; duration = frames / fps
            within +-1 frame. SKIP without --video or an --output.
  spec_<f>  one per --output <format>=<path> (forge.py cine --format), each file against its format:
              store     as spec (--output store=... is the same gate as --video)
              steam     as spec, and the length inside 30-60 s (Steam's trailer range)
              vertical  as spec on the vertical pass's own log, which must be 1080x1920, "portrait": true and
                        "portrait_reframed": true (the shots were reframed for a tall frame, not landscape rigs)
              gif       codec gif, 1280 px wide (720p for 16:9), at most 8 s, length = min(8 s, rest of the shot list
                        after --gif-start) within +-1 GIF frame; file size reported
              stills    a folder: one <frame>_<shot>.png per still_frames() (each shot's middle frame plus the frames a
                        shot names in "stills"), every one a PNG at the log's resolution

Frame-log format (written by FrameLog.cs; Unity units: metres, Y up, left-handed; quaternion order x, y, z, w):
{
  "fps": 30,                                  # capture rate (Time.captureFramerate)
  "resolution": [1920, 1080],                 # width, height in pixels
  "codec": "h264",                            # optional, expected video codec (default h264)
  "safe_area": [0.05, 0.05, 0.95, 0.95],      # optional, normalised x0, y0, x1, y1 (default: 5% action safe)
  "portrait": false, "portrait_reframed": false,   # the vertical pass: a tall frame, and its shots reframed for it
  "limb_source": "humanoid", "occlusion_source": "render ...",   # how limb_clip and subject_visible were measured
  "shots": [                                  # in frame order, ranges inclusive, no gaps or overlaps needed
    {"name": "s01", "frames": [0, 89], "type": "follow",       # establishing|follow|over_shoulder|action|reveal
     "subject": true,                         # optional, false = no subject to frame (framing skips the shot)
     "whip": false,                           # optional, true = the whole shot is a whip (jitter skips it)
     "whips": [[40, 48]],                     # optional, whip frame ranges (inclusive) inside the shot
     "height_pct": [55, 65],                  # optional, overrides the shot type's height band
     "blend_in": 12,                          # optional, frames the shot blends in from the one before (0: a cut)
     "continuous": true,                      # optional, no camera cut into this shot (one take with the one before)
     "feet_visible": false,                   # optional, the subject's feet are out of frame (the feet gate skips it)
     "occluded": true,                        # optional, the shot means to hide the subject (occlusion skips it)
     "stills": [30]}                          # optional, frames (capture-wide) to keep as store stills
  ],
  "frames": [
    {"index": 0, "time": 0.0,
     "camera": {"position": [x, y, z], "rotation": [qx, qy, qz, qw], "fov": 40.0},   # fov: vertical, degrees
     "subject_bounds": [x0, y0, x1, y1],      # normalised screen rect, 0..1, origin bottom-left; null = not visible
     "feet": {"LeftFoot":  {"position": [x, y, z], "contact": true},
              "RightFoot": {"position": [x, y, z], "contact": false}},
     "near_clip": false,                      # optional
     "limb_clip": false,                      # a hand or forearm inside the body (missing: no limb test: clipping fails)
     "limb_clearance_cm": 12.3,               # optional, the nearest forearm point's distance outside a body capsule
     "limb_hit": "Left palm in torso",        # optional, when limb_clip
     "subject_visible": 0.97}                 # share of the subject nothing hides (missing: occlusion fails)
  ]
}
"""
import argparse
import json
import math
import os
import subprocess
import sys

JITTER_DEG = 0.15            # rotation RMS of 2nd difference, degrees
FOOT_DRIFT_CM = 2.0          # strict: drift must be below this
CLIP_FRAMES = 0
SAFE_AREA = (0.05, 0.05, 0.95, 0.95)
HEIGHT_BANDS = {'follow': (55.0, 65.0)}   # percent of frame height
RELEASE_S = 0.1             # feet: seconds after a contact ends that a foot on the ground is still watched
RELEASE_LOW_M = 0.03         # feet: under this height (m, from the subject's root) a foot is on the ground
MA_HALF = 4                  # blender-animator camera_jitter.py window: 9 frames
FORMATS = ('store', 'steam', 'vertical', 'gif', 'stills')   # forge.py cine --format
STEAM_S = (30.0, 60.0)       # steam: trailer length range, seconds
VERTICAL_RES = (1080, 1920)  # vertical: width, height
GIF_MAX_S = 8.0              # gif: longest clip, seconds
GIF_WIDTH = 1280             # gif: 720p wide
GIF_FPS = 15                 # gif: frame rate (keeps the file small)
VISIBLE_MIN = 0.80           # occlusion: least fraction of the subject's sample points not hidden by the set
TRAILER_S = (30.0, 60.0)     # trailer: an assembled cut's length range, seconds (Steam)
TRAILER_RES = ((1920, 1080), (3840, 2160))   # trailer: 1080p, or 4K
TRAILER_FPS = (30.0, 60.0)   # trailer: frame rates
BLACK_MAX_S = 0.5            # trailer: a black run this long fails (outside a declared hold and the 1 s fade at each end)
FREEZE_MAX_S = 0.5           # trailer: a frozen run this long fails (outside a declared hold: a title card, the logo)
FADE_S = 1.0                 # trailer: black allowed in the first and last second (fade in, fade out)
HOLD_MAX_S = 5.0             # trailer: one --hold span at most this long (a title card, the logo)
HOLD_MAX_SHARE = 0.25        # trailer: all --hold spans together at most this share of the length
SAMPLE_POINTS = 12           # trailer: decoded frames sampled across the file for pixel format and size
PTS_TOL = 0.1                # trailer: a frame-to-frame time step this many frames off 1/fps is a rate change
LOUDNESS_LUFS = (-18.0, -12.0)   # trailer with audio: integrated loudness range (web video: about -14)
TRUE_PEAK_DBTP = -1.0        # trailer with audio: true peak at most this


# ---------- quaternion helpers (x, y, z, w) ----------
def q_norm(q):
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return tuple(c / n for c in q)


def q_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def q_conj(q):
    return (-q[0], -q[1], -q[2], q[3])


def q_log(q):
    """Rotation vector (axis * angle, radians) of a unit quaternion, shortest path."""
    x, y, z, w = q
    if w < 0:
        x, y, z, w = -x, -y, -z, -w
    s = math.sqrt(x * x + y * y + z * z)
    if s < 1e-12:
        return (2 * x, 2 * y, 2 * z)
    ang = 2 * math.atan2(s, w)
    return (x / s * ang, y / s * ang, z / s * ang)


def q_rotate(q, v):
    p = q_mul(q_mul(q, (v[0], v[1], v[2], 0.0)), q_conj(q))
    return p[:3]


def v_len(v):
    return math.sqrt(sum(c * c for c in v))


def v_angle_deg(a, b):
    la, lb = v_len(a), v_len(b)
    if la == 0 or lb == 0:
        return 0.0
    c = max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (la * lb)))
    return math.degrees(math.acos(c))


def rms(a):
    return math.sqrt(sum(x * x for x in a) / len(a)) if a else 0.0


def p95(a):
    return sorted(a)[int(0.95 * (len(a) - 1))] if a else 0.0


# ---------- log ----------
def load(path):
    with open(path) as f:
        log = json.load(f)
    for k in ('fps', 'resolution', 'shots', 'frames'):
        if k not in log:
            raise ValueError(f'frame log has no "{k}"')
    log['frames'] = sorted(log['frames'], key=lambda fr: fr['index'])
    return log


def shot_of(log):
    """frame index -> shot dict."""
    m = {}
    for s in log['shots']:
        a, b = s['frames']
        for i in range(a, b + 1):
            m[i] = s
    return m


def take_of(log):
    """frame index -> take number: a shot marked "continuous": true (the camera did not cut into it: one take with the
    shot before, as a Blender hero shot's beats are) keeps the take of the shot before; any other shot starts a take."""
    m, take = {}, -1
    for s in log['shots']:
        if not (s.get('continuous') and take >= 0):
            take += 1
        a, b = s['frames']
        for i in range(a, b + 1):
            m[i] = take
    return m


def whip_frames(log):
    out = set()
    for s in log['shots']:
        a, b = s['frames']
        if s.get('whip'):
            out.update(range(a, b + 1))
        for wa, wb in s.get('whips', []):
            out.update(range(wa, wb + 1))
    return out


def gate(gid, name, value, threshold, unit, ok, **extra):
    return dict(id=gid, name=name, value=value, threshold=threshold, unit=unit, pass_=ok, **extra)


# ---------- gates ----------
def gate_jitter(log):
    frames = log['frames']
    shots = take_of(log)
    whips = whip_frames(log)
    idx = [fr['index'] for fr in frames]
    Q = [q_norm(fr['camera']['rotation']) for fr in frames]
    P = [tuple(fr['camera']['position']) for fr in frames]
    # Unity camera looks down +Z.
    D = [q_rotate(q, (0.0, 0.0, 1.0)) for q in Q]

    def clean(lo, hi):
        """Frames idx[lo..hi] are consecutive, in one take (no camera cut between them), none in a whip."""
        s0 = shots.get(idx[lo])
        for k in range(lo, hi + 1):
            if idx[k] in whips or shots.get(idx[k]) != s0 or s0 is None:
                return False
            if k > lo and idx[k] != idx[k - 1] + 1:
                return False
        return True

    # 2nd difference: world-frame angular velocity w_i = log(q_{i+1} q_i^-1); acc = |w_i - w_{i-1}|.
    acc, cut_skips = [], 0
    for i in range(1, len(Q) - 1):
        if not clean(i - 1, i + 1):
            cut_skips += 1
            continue
        w0 = q_log(q_mul(Q[i], q_conj(Q[i - 1])))
        w1 = q_log(q_mul(Q[i + 1], q_conj(Q[i])))
        acc.append(math.degrees(v_len(tuple(b - a for a, b in zip(w0, w1)))))

    # blender-animator metric (reported only): residual from a centred 9-frame moving average.
    rot_res, pos_res = [], []
    for i in range(MA_HALF, len(Q) - MA_HALF):
        if not clean(i - MA_HALF, i + MA_HALF):
            continue
        ds = tuple(sum(D[k][c] for k in range(i - MA_HALF, i + MA_HALF + 1)) for c in range(3))
        ps = tuple(sum(P[k][c] for k in range(i - MA_HALF, i + MA_HALF + 1)) / (2 * MA_HALF + 1) for c in range(3))
        rot_res.append(v_angle_deg(D[i], ds))
        pos_res.append(v_len(tuple(a - b for a, b in zip(P[i], ps))) * 1000)

    value = round(rms(acc), 4)
    return gate('jitter', 'Camera jitter (rot RMS of 2nd difference)', value, JITTER_DEG, 'deg',
                bool(acc) and value <= JITTER_DEG,
                p95_deg=round(p95(acc), 4), samples=len(acc), excluded_whip_frames=len(whips),
                excluded_samples=cut_skips,
                ma9_rot_rms_deg=round(rms(rot_res), 4), ma9_pos_rms_mm=round(rms(pos_res), 2),
                note=None if acc else 'no frame triple outside cuts and whips')


def gate_framing(log):
    shots = shot_of(log)
    x0s, y0s, x1s, y1s = log.get('safe_area', SAFE_AREA)
    checked, outside, height_bad, blending = 0, [], [], []
    for fr in log['frames']:
        s = shots.get(fr['index'])
        if s is None or s.get('subject') is False:
            continue
        checked += 1
        b = fr.get('subject_bounds')
        if not b:
            outside.append(fr['index'])
            continue
        x0, y0, x1, y1 = b
        if x0 < x0s or y0 < y0s or x1 > x1s or y1 > y1s:
            outside.append(fr['index'])
        band = s.get('height_pct') or HEIGHT_BANDS.get(s.get('type'))
        if band and fr['index'] < s['frames'][0] + int(s.get('blend_in', 0) or 0):
            blending.append(fr['index'])   # still blending in from the shot before: its band starts after
            band = None
        if band:
            h = (y1 - y0) * 100
            if not (band[0] <= h <= band[1]):
                height_bad.append({'frame': fr['index'], 'shot': s.get('name'), 'height_pct': round(h, 2),
                                   'band': list(band)})
    bad = sorted(set(outside) | {h['frame'] for h in height_bad})
    pct = round(100.0 * (checked - len(bad)) / checked, 2) if checked else 100.0
    return gate('framing', 'Framing (safe area + height band)', pct, 100.0, '% frames ok',
                len(bad) == 0, checked=checked, outside_safe=outside[:20], outside_safe_count=len(outside),
                height_out_of_band=height_bad[:20], height_out_of_band_count=len(height_bad),
                band_skipped_blend_frames=len(blending))


def _foot_height(f):
    h = f.get('height')
    return f['position'][1] if h is None else h


def _release_drift(frames, k, name, fps):
    """Largest horizontal drift (m) from the last contact frame frames[k], over the frames after it while the foot
    stays on the ground and has not planted again, up to RELEASE_S: a foot that slides off its spot as a contact
    ends (a lock let go) is caught; one that lifts to step is not."""
    last = frames[k]['feet'][name]
    p0, h0 = last['position'], _foot_height(last)
    drift = 0.0
    for n, fr in enumerate(frames[k + 1:k + 1 + max(1, round(RELEASE_S * fps))], 1):
        f = (fr.get('feet') or {}).get(name)
        if not f or f.get('contact') or fr['index'] != frames[k]['index'] + n:
            break
        h = _foot_height(f)
        if not (h < RELEASE_LOW_M or h <= h0 + 0.005):
            break
        drift = max(drift, math.hypot(f['position'][0] - p0[0], f['position'][2] - p0[2]))
    return drift


def gate_feet(log):
    contacts = []
    frames = log['frames']
    fps = log.get('fps') or 30
    names = sorted({n for fr in frames for n in (fr.get('feet') or {})})
    for name in names:
        seg = []

        def close(seg):
            if not seg:
                return
            p0 = seg[0][2]
            drift = max(math.hypot(p[0] - p0[0], p[2] - p0[2]) for _, _, p in seg)
            release = _release_drift(frames, seg[-1][1], name, fps)
            contacts.append({'foot': name, 'frames': [seg[0][0], seg[-1][0]],
                             'drift_cm': round(max(drift, release) * 100, 3),
                             'inside_cm': round(drift * 100, 3), 'release_cm': round(release * 100, 3)})

        prev = None
        for k, fr in enumerate(frames):
            f = (fr.get('feet') or {}).get(name)
            on = bool(f and f.get('contact'))
            if on and seg and prev is not None and fr['index'] != prev + 1:
                close(seg)
                seg = []
            if on:
                seg.append((fr['index'], k, f['position']))
            elif seg:
                close(seg)
                seg = []
            prev = fr['index']
        close(seg)
    worst = sorted(contacts, key=lambda c: -c['drift_cm'])
    value = worst[0]['drift_cm'] if worst else None
    # nothing to measure is not a pass: frames that show the subject's feet must log feet with contacts
    shots = shot_of(log)
    shown = [fr for fr in frames if feet_shown(shots.get(fr['index']))]
    problems = []
    footless = [fr['index'] for fr in shown if not fr.get('feet')]
    if footless:
        problems.append(f'{len(footless)} of {len(shown)} frames show the subject\'s feet but log no feet (first: frame '
                        f'{footless[0]}; feet_source {log.get("feet_source", "?")}): mark the shots "feet_visible": false '
                        f'if the feet are out of frame, else log the feet')
    elif not any(f.get('contact') for fr in shown for f in (fr.get('feet') or {}).values()):
        problems.append(f'{len(shown)} frames show the subject\'s feet but no foot ever plants (no contact frames): '
                        f'nothing to measure; mark the shots "feet_visible": false if the feet are out of frame')
    ok = not problems and value is not None and value < FOOT_DRIFT_CM
    return gate('feet', 'Feet planted (max drift per contact)', value, FOOT_DRIFT_CM, 'cm', ok,
                contacts=len(contacts), frames_feet_shown=len(shown), frames_without_feet=len(footless),
                contacts_over=sum(1 for c in contacts if c['drift_cm'] >= FOOT_DRIFT_CM), worst=worst[:5],
                problems=problems)


def feet_shown(shot):
    """The shot shows the subject's feet: it has a subject and is not marked "feet_visible": false."""
    return shot is not None and shot.get('subject') is not False and shot.get('feet_visible') is not False


def subject_shots_frames(log):
    shots = shot_of(log)
    return [fr for fr in log['frames'] if (shots.get(fr['index']) or {}).get('subject', True) is not False
            and fr['index'] in shots]


def gate_clipping(log):
    near = [fr['index'] for fr in log['frames'] if fr.get('near_clip')]
    limb = [fr['index'] for fr in log['frames'] if fr.get('limb_clip') is True]
    n = len(set(near) | set(limb))
    # the limb half needs a limb test on every frame that shows the subject: a log without one measured nothing
    shown = subject_shots_frames(log)
    untested = [fr['index'] for fr in shown if not isinstance(fr.get('limb_clip'), bool)]   # null, missing: untested
    problems = []
    if untested:
        problems.append(f'{len(untested)} of {len(shown)} subject frames have no limb test (limb_source '
                        f'{log.get("limb_source", "none")}): the limb half measured nothing')
    for i in limb[:5]:
        fr = next(x for x in log['frames'] if x['index'] == i)
        problems.append(f'frame {i}: {fr.get("limb_hit") or "a limb"} inside the body '
                        f'({fr.get("limb_clearance_cm")} cm)')
    clear = [fr['limb_clearance_cm'] for fr in shown if fr.get('limb_clearance_cm') is not None]
    return gate('clipping', 'Clipping (near plane / limb)', n, CLIP_FRAMES, 'frames',
                n <= CLIP_FRAMES and not untested, near_clip_frames=near[:20], limb_clip_frames=limb[:20],
                limb_clip_count=len(limb), limb_untested_frames=len(untested), limb_source=log.get('limb_source'),
                limb_min_clearance_cm=round(min(clear), 2) if clear else None, problems=problems)


def visible_of(fr):
    """A frame's subject_visible when it is a finite number in 0..1, else None (untested: the frame fails)."""
    v = fr.get('subject_visible')
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0.0 <= v <= 1.0:
        return None
    return float(v)


def gate_occlusion(log):
    """The share of the subject's sample points no set geometry hides ("subject_visible", 0..1, per frame), at least
    VISIBLE_MIN on every frame of every shot with a subject, except shots of type reveal (they start hidden) and shots
    marked "occluded": true. A subject frame with no visibility test fails: nothing measured is not a pass."""
    shots = shot_of(log)
    checked, low, untested, exempt = 0, [], [], 0
    for fr in log['frames']:
        s = shots.get(fr['index'])
        if s is None or s.get('subject') is False:
            continue
        if s.get('type') == 'reveal' or s.get('occluded'):
            exempt += 1
            continue
        checked += 1
        v = visible_of(fr)
        if v is None:
            untested.append(fr['index'])   # missing, null, NaN, not a number or outside 0..1: not a measure
        elif v < VISIBLE_MIN:
            low.append({'frame': fr['index'], 'shot': s.get('name'), 'visible': round(v, 3)})
    vals = [visible_of(fr) for fr in log['frames'] if visible_of(fr) is not None
            and fr['index'] in shots and shots[fr['index']].get('subject') is not False
            and not (shots[fr['index']].get('type') == 'reveal' or shots[fr['index']].get('occluded'))]
    problems = []
    if untested:
        problems.append(f'{len(untested)} of {checked} subject frames have no valid visibility measure (occlusion_source '
                        f'{log.get("occlusion_source", "none")})')
    if low:
        w = min(low, key=lambda x: x['visible'])
        problems.append(f'{len(low)} frames show under {VISIBLE_MIN:.0%} of the subject (worst: frame {w["frame"]} '
                        f'in {w["shot"]}, {w["visible"]:.0%}): move the camera or mark the shot "occluded": true')
    pct = round(100.0 * (checked - len(low) - len(untested)) / checked, 2) if checked else None
    return gate('occlusion', f'Occlusion (subject >= {VISIBLE_MIN:.0%} visible)', pct, 100.0, '% frames ok',
                checked > 0 and not low and not untested, checked=checked, exempt_frames=exempt,
                low_frames=low[:20], low_count=len(low), untested_frames=len(untested),
                min_visible=round(min(vals), 3) if vals else None, occlusion_source=log.get('occlusion_source'),
                problems=problems, note=None if checked else 'no subject frame outside reveal / occluded shots')


def ffprobe(video):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'stream=codec_name,width,height,r_frame_rate,nb_frames,duration:format=duration',
                          '-of', 'json', video], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


# ---------- output formats (forge.py cine --format) ----------
def log_seconds(log):
    return len(log['frames']) / float(log['fps'])


def still_frames(log):
    """[(frame, shot name)] in frame order: each shot's middle frame plus the frames it names in "stills"."""
    out = {}
    for s in log['shots']:
        a, b = s['frames']
        for i in [(a + b) // 2] + [int(k) for k in s.get('stills', [])]:
            if a <= i <= b:
                out.setdefault(i, s.get('name') or 'shot')
    return sorted(out.items())


def still_name(frame, shot):
    return f'{frame:05d}_{shot}.png'


def gif_window(log, start=0.0):
    """(start s, length s) of the GIF clip: at most GIF_MAX_S from start, inside the shot list."""
    total = log_seconds(log)
    start = max(0.0, min(float(start), total))
    return start, min(GIF_MAX_S, total - start)


def gif_size(width, height):
    """GIF frame size: GIF_WIDTH wide, the height kept to the aspect and even."""
    return GIF_WIDTH, max(2, int(round(GIF_WIDTH * height / width / 2.0)) * 2)


def png_size(path):
    """(width, height) from a PNG's IHDR; None when the file is not a PNG."""
    with open(path, 'rb') as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR':
        return None
    return int.from_bytes(head[16:20], 'big'), int.from_bytes(head[20:24], 'big')


def _probe(video):
    info = ffprobe(video)
    st = info['streams'][0]
    num, den = st['r_frame_rate'].split('/')
    fps = float(num) / float(den)
    dur = float(st.get('duration') or info.get('format', {}).get('duration') or 0)
    return st, fps, dur


def gate_output(log, fmt, path, gif_start=0.0):
    """Gate one produced file against its format (FORMATS)."""
    gid = 'spec' if fmt == 'store' else f'spec_{fmt}'
    if fmt not in FORMATS:
        raise ValueError(f'unknown format {fmt!r} (known: {", ".join(FORMATS)})')
    if fmt == 'stills':
        return gate_stills(log, path)
    if not os.path.isfile(path):
        return gate(gid, f'Output {fmt}', None, None, '', False, path=path, problems=[f'no file {path}'])
    if fmt == 'gif':
        return gate_gif(log, path, gif_start)
    g = gate_spec(log, path)
    g['id'], g['name'], g['format'], g['path'] = gid, f'Output {fmt} (fps, res, codec, duration)', fmt, path
    g['size_bytes'] = os.path.getsize(path)
    problems = g['problems']
    if fmt == 'steam':
        lo, hi = STEAM_S
        sec = log_seconds(log)
        g['steam_range_s'] = list(STEAM_S)
        if not lo <= sec <= hi:
            problems.append(f'steam needs {lo:g}-{hi:g} s; the shot list is {sec:.2f} s '
                            f'({len(log["frames"])} frames at {log["fps"]} fps): '
                            f'{"lengthen" if sec < lo else "shorten"} it')
    if fmt == 'vertical':
        if tuple(log['resolution']) != VERTICAL_RES:
            problems.append(f'vertical needs a {VERTICAL_RES[0]}x{VERTICAL_RES[1]} pass; the log is '
                            f'{log["resolution"][0]}x{log["resolution"][1]}')
        if log.get('portrait') is not True:
            problems.append('vertical needs the portrait camera pass (the log has no "portrait": true): not a crop')
        if log.get('portrait_reframed') is not True:
            problems.append('vertical needs shots reframed for portrait (the log has no "portrait_reframed": true): '
                            'a landscape framing rendered tall is not a vertical pass')
    g['pass_'] = not problems
    return g


def gate_gif(log, path, gif_start=0.0):
    st, fps, dur = _probe(path)
    start, length = gif_window(log, gif_start)
    w, h = gif_size(*log['resolution'])
    problems = []
    if st['codec_name'] != 'gif':
        problems.append(f"codec {st['codec_name']} != gif")
    if (st['width'], st['height']) != (w, h):
        problems.append(f"resolution {st['width']}x{st['height']} != {w}x{h}")
    tol = 1.0 / GIF_FPS + 1e-3
    if dur > GIF_MAX_S + tol:
        problems.append(f'duration {dur:.3f}s > {GIF_MAX_S:g}s')
    if abs(dur - length) > tol:
        problems.append(f'duration {dur:.3f}s != {length:.3f}s (+-1 GIF frame)')
    size = os.path.getsize(path)
    return gate('spec_gif', 'Output gif (codec, 720p wide, <= 8 s)', round(abs(dur - length) * GIF_FPS, 3), 1.0,
                'frames off', not problems, format='gif', path=path, resolution=[st['width'], st['height']],
                codec=st['codec_name'], duration_s=round(dur, 3), expected_duration_s=round(length, 3),
                start_s=round(start, 3), size_bytes=size, size_mb=round(size / 1e6, 2), problems=problems)


def gate_stills(log, folder):
    want = [still_name(i, s) for i, s in still_frames(log)]
    res = tuple(log['resolution'])
    problems, found = [], []
    for n in want:
        p = os.path.join(folder, n)
        if not os.path.isfile(p):
            problems.append(f'missing {n}')
            continue
        size = png_size(p)
        if size is None:
            problems.append(f'{n} is not a PNG')
        elif size != res:
            problems.append(f'{n} is {size[0]}x{size[1]} != {res[0]}x{res[1]}')
        found.append(n)
    return gate('spec_stills', 'Output stills (PNG per key frame)', len(found), len(want), 'stills',
                not problems and bool(want), format='stills', path=folder, stills=want, problems=problems)


def gate_spec(log, video):
    info = ffprobe(video)
    st = info['streams'][0]
    num, den = st['r_frame_rate'].split('/')
    fps = float(num) / float(den)
    dur = float(st.get('duration') or info.get('format', {}).get('duration') or 0)
    want_fps = float(log['fps'])
    want_w, want_h = log['resolution']
    want_codec = log.get('codec', 'h264')
    n = len(log['frames'])
    want_dur = n / want_fps
    problems = []
    if abs(fps - want_fps) > 1e-3:
        problems.append(f'fps {fps:.3f} != {want_fps}')
    if (st['width'], st['height']) != (want_w, want_h):
        problems.append(f"resolution {st['width']}x{st['height']} != {want_w}x{want_h}")
    if st['codec_name'] != want_codec:
        problems.append(f"codec {st['codec_name']} != {want_codec}")
    frame_err = abs(dur - want_dur) * want_fps
    if frame_err > 1.0 + 1e-6:
        problems.append(f'duration {dur:.3f}s != {want_dur:.3f}s ({frame_err:.2f} frames off)')
    return gate('spec', 'Video spec (fps, res, codec, duration)', round(frame_err, 3), 1.0,
                'frames off', not problems, fps=round(fps, 3), resolution=[st['width'], st['height']],
                codec=st['codec_name'], duration_s=round(dur, 3), expected_duration_s=round(want_dur, 3),
                problems=problems)


# ---------- an assembled trailer (CUT.md edit, ffmpeg concat): no frame log, the file alone ----------
def parse_holds(values):
    """--hold S-E (seconds, several): spans where a still picture is meant (a title card, the logo, a black card)."""
    out = []
    for v in values or []:
        a, sep, b = str(v).partition('-')
        try:
            a, b = float(a), float(b)
        except ValueError:
            raise ValueError(f'--hold {v!r}: want start-end in seconds, e.g. 0-2.5')
        if not sep or b <= a:
            raise ValueError(f'--hold {v!r}: want start-end in seconds with end > start')
        out.append((a, b))
    return out


def parse_detect(stderr, kind):
    """[(start, end)] seconds from ffmpeg's blackdetect ("black") or freezedetect ("freeze") log lines."""
    import re
    out = []
    if kind == 'black':
        for m in re.finditer(r'black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)', stderr):
            out.append((float(m.group(1)), float(m.group(2))))
        return out
    start = None
    for m in re.finditer(r'lavfi\.freezedetect\.freeze_(start|end):\s*([\d.]+)', stderr):
        if m.group(1) == 'start':
            start = float(m.group(2))
        elif start is not None:
            out.append((start, float(m.group(2))))
            start = None
    if start is not None:
        out.append((start, None))   # frozen up to the end of the file
    return out


def parse_loudness(stderr):
    """(integrated LUFS, true peak dBTP) from ffmpeg's ebur128 summary; None for what it does not print."""
    import re
    tail = stderr[stderr.rfind('Summary:'):] if 'Summary:' in stderr else stderr
    i = re.search(r'I:\s*(-?[\d.]+|-inf)\s*LUFS', tail)
    pk = re.search(r'Peak:\s*(-?[\d.]+|-inf)\s*dBFS', tail)
    f = (lambda m: None if m is None else float('-inf') if m.group(1) == '-inf' else float(m.group(1)))
    return f(i), f(pk)


def _outside(span, holds, total, fade=0.0):
    """The part of span (start, end) outside every hold and outside the first and last `fade` seconds, seconds."""
    a, b = span
    b = total if b is None else b
    cuts = [(0.0, fade), (total - fade, total)] if fade else []
    left = [(a, b)]
    for h0, h1 in list(holds) + cuts:
        nxt = []
        for x0, x1 in left:
            if h1 <= x0 or h0 >= x1:
                nxt.append((x0, x1))
                continue
            if h0 > x0:
                nxt.append((x0, h0))
            if h1 < x1:
                nxt.append((h1, x1))
        left = nxt
    return max((x1 - x0 for x0, x1 in left), default=0.0)


def parse_rate(text):
    """fps from ffprobe's "num/den"; None for 0/0, a zero denominator or junk."""
    try:
        num, den = str(text).split('/')
        num, den = float(num), float(den)
    except (ValueError, TypeError):
        return None
    return num / den if den and num > 0 else None


def held_seconds(holds, total):
    """Seconds covered by the holds inside 0..total, overlaps counted once."""
    spans = sorted((max(0.0, a), min(total, b)) for a, b in holds if min(total, b) > max(0.0, a))
    out, end = 0.0, None
    for a, b in spans:
        if end is None or a > end:
            out += b - a
            end = b
        elif b > end:
            out += b - end
            end = b
    return out


def hold_problems(holds, total):
    out = []
    for a, b in holds:
        if b - a > HOLD_MAX_S:
            out.append(f'--hold {a:g}-{b:g} is {b - a:.2f} s: a hold is at most {HOLD_MAX_S:g} s (one title card or '
                       f'the logo)')
    held = held_seconds(holds, total)
    if total > 0 and held > HOLD_MAX_SHARE * total:
        out.append(f'--hold spans cover {held:.2f} s of {total:.2f} s: at most {HOLD_MAX_SHARE:.0%} of the length '
                   f'may be held')
    return out


def pts_problems(times, fps):
    """Frame-time steps (sorted presentation times, s) that are not 1/fps within PTS_TOL frames: a piece at another
    frame rate inside a concat, a dropped or doubled stretch."""
    if not fps or len(times) < 2:
        return []
    ts = sorted(times)
    step = 1.0 / fps
    bad = [(a, b - a) for a, b in zip(ts, ts[1:]) if abs((b - a) - step) > PTS_TOL * step]
    if not bad:
        return []
    return [f'{len(bad)} frame steps are not 1/{fps:g} s (first at {bad[0][0]:.3f} s: {bad[0][1] * 1000:.1f} ms): '
            f'a piece at another frame rate, or dropped frames']


def probe_frames(path, duration):
    """(every video packet's pts in s, [(pix_fmt, width, height, t)] of frames decoded at SAMPLE_POINTS spread
    across the file): the stream header alone misses a mixed piece in a concat."""
    pk = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                         '-of', 'csv=p=0', path], capture_output=True, text=True).stdout
    times = []
    for x in pk.split():
        try:
            times.append(float(x.strip(',')))
        except ValueError:
            pass
    pts = [i * duration / SAMPLE_POINTS for i in range(SAMPLE_POINTS)] if duration > 0 else [0.0]
    intervals = ','.join(f'{t:.3f}%+#1' for t in pts)
    fr = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-read_intervals', intervals,
                         '-show_entries', 'frame=pix_fmt,width,height,pts_time', '-of', 'json', path],
                        capture_output=True, text=True).stdout
    try:
        frames = json.loads(fr or '{}').get('frames', [])
    except ValueError:
        frames = []
    return times, [(f.get('pix_fmt'), f.get('width'), f.get('height'), f.get('pts_time')) for f in frames]


def gate_trailer(path, holds=(), length=TRAILER_S):
    """An assembled trailer: ffprobe spec (H.264, yuv420p, 1080p or 4K, 30 or 60 fps), length inside 30-60 s, no
    black run of BLACK_MAX_S (outside the 1 s fade at each end and the declared holds), no frozen run of FREEZE_MAX_S
    outside the holds, and loudness (integrated LUFS, true peak) only when the file has an audio stream."""
    problems = []
    if not os.path.isfile(path):
        return gate('trailer', 'Trailer (spec, length, black, frozen, loudness)', None, None, '', False, path=path,
                    problems=[f'no file {path}'])
    info = json.loads(subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries',
         'stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt:format=duration', '-of', 'json', path],
        capture_output=True, text=True, check=True).stdout)
    vids = [x for x in info.get('streams', []) if x.get('codec_type') == 'video']
    auds = [x for x in info.get('streams', []) if x.get('codec_type') == 'audio']
    dur = float(info.get('format', {}).get('duration') or 0)
    if not vids:
        return gate('trailer', 'Trailer (spec, length, black, frozen, loudness)', None, None, '', False, path=path,
                    problems=['no video stream'])
    v = vids[0]
    fps = parse_rate(v.get('r_frame_rate'))
    problems += hold_problems(holds, dur)
    if fps is None:
        problems.append(f"frame rate {v.get('r_frame_rate')!r} unreadable: want "
                        + ' or '.join(f'{f:g}' for f in TRAILER_FPS))
    if v.get('codec_name') != 'h264':
        problems.append(f"codec {v.get('codec_name')} != h264")
    if v.get('pix_fmt') != 'yuv420p':
        problems.append(f"pixel format {v.get('pix_fmt')} != yuv420p (players and stores expect it)")
    if (v.get('width'), v.get('height')) not in TRAILER_RES:
        problems.append(f"resolution {v.get('width')}x{v.get('height')}: want "
                        + ' or '.join(f'{w}x{h}' for w, h in TRAILER_RES))
    if fps is not None and not any(abs(fps - f) < 0.01 for f in TRAILER_FPS):
        problems.append(f'fps {fps:.3f}: want ' + ' or '.join(f'{f:g}' for f in TRAILER_FPS))
    times, sampled = probe_frames(path, dur)
    problems += pts_problems(times, fps)
    mixed = sorted({(p, w, h) for p, w, h, _ in sampled} - {('yuv420p', v.get('width'), v.get('height'))},
                   key=str)
    if not sampled:
        problems.append('no frame decoded from the file')
    for p, w, h in mixed:
        at = [t for pp, ww, hh, t in sampled if (pp, ww, hh) == (p, w, h)]
        problems.append(f'decoded frames at {", ".join(str(t) for t in at[:3])} s are {p} {w}x{h}, not yuv420p '
                        f'{v.get("width")}x{v.get("height")}: a piece in the concat was encoded differently')
    lo, hi = length
    if not lo <= dur <= hi:
        problems.append(f'length {dur:.2f} s: want {lo:g}-{hi:g} s')
    det = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-an', '-vf',
                          'blackdetect=d=0.1:pic_th=0.98:pix_th=0.10,freezedetect=n=0.001:d=0.25',
                          '-f', 'null', '-'], capture_output=True, text=True).stderr
    black = parse_detect(det, 'black')
    freeze = parse_detect(det, 'freeze')
    bad_black = [(a, b) for a, b in black if _outside((a, b), holds, dur, FADE_S) >= BLACK_MAX_S]
    bad_freeze = [(a, b) for a, b in freeze if _outside((a, b), holds, dur) >= FREEZE_MAX_S]
    for a, b in bad_black:
        problems.append(f'black {a:.2f}-{b:.2f} s ({b - a:.2f} s >= {BLACK_MAX_S:g} s outside the holds and end fades)')
    for a, b in bad_freeze:
        b = dur if b is None else b
        problems.append(f'frozen {a:.2f}-{b:.2f} s ({b - a:.2f} s >= {FREEZE_MAX_S:g} s outside the holds): a stalled '
                        f'capture or a held frame; declare a title card with --hold')
    lufs = peak = None
    if auds:
        lout = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-vn', '-af', 'ebur128=peak=true',
                               '-f', 'null', '-'], capture_output=True, text=True).stderr
        lufs, peak = parse_loudness(lout)
        if lufs is None or not LOUDNESS_LUFS[0] <= lufs <= LOUDNESS_LUFS[1]:
            problems.append(f'loudness {lufs} LUFS: want {LOUDNESS_LUFS[0]:g} to {LOUDNESS_LUFS[1]:g} '
                            f'(ffmpeg loudnorm=I=-14:TP=-1.5)')
        if peak is None or peak > TRUE_PEAK_DBTP:
            problems.append(f'true peak {peak} dBTP > {TRUE_PEAK_DBTP:g}')
    return gate('trailer', 'Trailer (spec, length, black, frozen, loudness)', round(dur, 3), list(length), 's',
                not problems, path=path, codec=v.get('codec_name'), pix_fmt=v.get('pix_fmt'),
                resolution=[v.get('width'), v.get('height')], fps=round(fps, 3) if fps else None, duration_s=round(dur, 3),
                holds=[list(h) for h in holds], held_s=round(held_seconds(holds, dur), 3),
                frames_probed=len(times), frames_decoded=len(sampled), black=[list(x) for x in black], frozen=[list(x) for x in freeze],
                audio=bool(auds), loudness_lufs=lufs, true_peak_dbtp=peak,
                loudness='measured' if auds else 'no audio stream: not measured', problems=problems)


def run(log, video=None, outputs=None, gif_start=0.0):
    """outputs: [(format, path)] from forge.py cine --format, each gated against its format."""
    gates = [gate_jitter(log), gate_framing(log), gate_clipping(log)]
    skipped = []
    occ = gate_occlusion(log)
    if occ['checked']:
        gates.append(occ)
    else:
        skipped.append({'id': 'occlusion', 'name': 'Occlusion', 'reason': occ['note']})
    shots = shot_of(log)
    if any(feet_shown(shots.get(fr['index'])) for fr in log['frames']):
        gates.insert(2, gate_feet(log))
    else:
        skipped.append({'id': 'feet', 'name': 'Feet planted',
                        'reason': 'every shot is marked "feet_visible": false or has no subject'})
    if video:
        gates.append(gate_spec(log, video))
    for fmt, path in outputs or []:
        gates.append(gate_output(log, fmt, path, gif_start))
    if not any(g['id'].startswith('spec') for g in gates):
        skipped.append({'id': 'spec', 'name': 'Video spec', 'reason': 'no --video or --output given'})
    for g in gates:
        g['pass'] = g.pop('pass_')
    return {'pass': all(g['pass'] for g in gates), 'gates': gates, 'skipped': skipped,
            'frames': len(log['frames']), 'shots': len(log['shots'])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('framelog', nargs='?', help='the capture\'s framelog.json (not with --trailer)')
    ap.add_argument('--trailer', metavar='CUT.mp4', help='gate an assembled trailer file instead of a capture')
    ap.add_argument('--hold', action='append', default=[], metavar='S-E',
                    help='--trailer: seconds where a still picture is meant (title card, logo); several allowed')
    ap.add_argument('--video')
    ap.add_argument('--output', action='append', default=[], metavar='FORMAT=PATH',
                    help=f'a produced file (stills: a folder) to gate against its format ({", ".join(FORMATS)})')
    ap.add_argument('--gif-start', type=float, default=0.0, help='where the gif clip starts in the shot list, s')
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    if a.trailer:
        try:
            g = gate_trailer(a.trailer, parse_holds(a.hold))
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
            print(f'cine_gates: bad input: {e}', file=sys.stderr)
            return 2
        g['pass'] = g.pop('pass_')
        print(f"{'PASS' if g['pass'] else 'FAIL'}  {g['name']:<45} {g['value']} s  (in {g['threshold']}); "
              f"held {g.get('held_s')} s; audio: {g.get('loudness')}")
        for pr in g['problems']:
            print(f'      {pr}')
        if a.json:
            with open(a.json, 'w') as f:
                json.dump({'pass': g['pass'], 'gates': [g], 'skipped': []}, f, indent=2)
        return 0 if g['pass'] else 1
    if not a.framelog:
        print('cine_gates: bad input: a framelog.json, or --trailer <file>', file=sys.stderr)
        return 2
    try:
        outputs = []
        for o in a.output:
            fmt, sep, path = o.partition('=')
            if not sep or fmt not in FORMATS:
                raise ValueError(f'--output {o!r}: want <format>=<path>, format one of {", ".join(FORMATS)}')
            outputs.append((fmt, path))
        log = load(a.framelog)
        report = run(log, a.video, outputs, a.gif_start)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as e:
        print(f'cine_gates: bad input: {e}', file=sys.stderr)
        return 2
    for g in report['gates']:
        mark = 'PASS' if g['pass'] else 'FAIL'
        cmp_ = ('<' if g['id'] == 'feet' else '==' if g['id'] == 'spec_stills'
                else '>=' if g['id'] == 'occlusion'
                else '<=' if g['id'] in ('jitter', 'clipping') or g['id'].startswith('spec') else '>=')
        size = f"  {g['size_bytes'] / 1e6:.2f} MB" if g.get('size_bytes') is not None else ''
        print(f"{mark}  {g['name']:<45} {g['value']} {g['unit']}  ({cmp_} {g['threshold']}){size}")
        for pr in g.get('problems') or []:
            print(f'      {pr}')
    for s in report['skipped']:
        print(f"SKIP  {s['name']:<45} {s['reason']}")
    if a.json:
        with open(a.json, 'w') as f:
            json.dump(report, f, indent=2)
    return 0 if report['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
