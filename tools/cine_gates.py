"""Quality gates for a captured cinematic (forge-cinematics skill), read from the Unity per-frame JSON log.

  python3 tools/cine_gates.py <framelog.json> [--video out.mp4] [--json report.json]

Prints a PASS / FAIL / SKIP table. Exit code 1 when a gate fails, 2 on bad input. Python stdlib only.
JSON report: {pass, gates: [{id, name, value, threshold, unit, pass, ...details}], skipped: [{id, name, reason}]}.
Never loosen a limit to make a shot pass: fix the shot.

Gates (limits are constants below):
  jitter    camera rotation RMS of the 2nd difference (angular acceleration per frame), degrees  <= 0.15
            Frames next to a cut (shot boundary) and frames inside a whip are left out.
            Also reported, not gated: the blender-animator metric (rotation residual from a centred
            9-frame moving average of the view direction, same 0.15 limit there) and position residual in mm.
  framing   subject bounds inside the safe area on 100% of the frames of every shot with a subject,
            and subject height (y1 - y0) inside the shot type's band: follow 55-65% of frame height.
            A shot may set "height_pct": [lo, hi] for its own band; other shot types have no band by default.
  feet      every contact (a run of consecutive frames with the foot's contact flag on): largest
            horizontal drift (Unity x/z) from the first contact frame, cm  < 2
            The release counts too: for 0.1 s after a contact ends, while the foot stays on the ground (under
            3 cm, or no higher than at its last contact frame) and has not planted again, its drift from the last
            contact frame (a foot lock let go slid 45 cm into the idle stance with no lift; a step lifts).
  clipping  frames with "near_clip": true (camera near plane inside a collider), also "limb_clip": true
            (limb through body, from the strip check) = 0
  spec      only with --video: ffprobe fps, resolution and codec equal the log; duration = frames / fps
            within +-1 frame. SKIP without --video.

Frame-log format (written by FrameLog.cs; Unity units: metres, Y up, left-handed; quaternion order x, y, z, w):
{
  "fps": 30,                                  # capture rate (Time.captureFramerate)
  "resolution": [1920, 1080],                 # width, height in pixels
  "codec": "h264",                            # optional, expected video codec (default h264)
  "safe_area": [0.05, 0.05, 0.95, 0.95],      # optional, normalised x0, y0, x1, y1 (default: 5% action safe)
  "shots": [                                  # in frame order, ranges inclusive, no gaps or overlaps needed
    {"name": "s01", "frames": [0, 89], "type": "follow",       # establishing|follow|over_shoulder|action|reveal
     "subject": true,                         # optional, false = no subject to frame (framing skips the shot)
     "whip": false,                           # optional, true = the whole shot is a whip (jitter skips it)
     "whips": [[40, 48]],                     # optional, whip frame ranges (inclusive) inside the shot
     "height_pct": [55, 65]}                  # optional, overrides the shot type's height band
  ],
  "frames": [
    {"index": 0, "time": 0.0,
     "camera": {"position": [x, y, z], "rotation": [qx, qy, qz, qw], "fov": 40.0},   # fov: vertical, degrees
     "subject_bounds": [x0, y0, x1, y1],      # normalised screen rect, 0..1, origin bottom-left; null = not visible
     "feet": {"LeftFoot":  {"position": [x, y, z], "contact": true},
              "RightFoot": {"position": [x, y, z], "contact": false}},
     "near_clip": false,                      # optional
     "limb_clip": false}                      # optional
  ]
}
"""
import argparse
import json
import math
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
    shots = shot_of(log)
    whips = whip_frames(log)
    idx = [fr['index'] for fr in frames]
    Q = [q_norm(fr['camera']['rotation']) for fr in frames]
    P = [tuple(fr['camera']['position']) for fr in frames]
    # Unity camera looks down +Z.
    D = [q_rotate(q, (0.0, 0.0, 1.0)) for q in Q]

    def clean(lo, hi):
        """Frames idx[lo..hi] are consecutive, in one shot, none in a whip."""
        s0 = shots.get(idx[lo])
        for k in range(lo, hi + 1):
            if idx[k] in whips or shots.get(idx[k]) is not s0 or s0 is None:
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
    checked, outside, height_bad = 0, [], []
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
        if band:
            h = (y1 - y0) * 100
            if not (band[0] <= h <= band[1]):
                height_bad.append({'frame': fr['index'], 'shot': s.get('name'), 'height_pct': round(h, 2),
                                   'band': list(band)})
    bad = sorted(set(outside) | {h['frame'] for h in height_bad})
    pct = round(100.0 * (checked - len(bad)) / checked, 2) if checked else 100.0
    return gate('framing', 'Framing (safe area + height band)', pct, 100.0, '% frames ok',
                len(bad) == 0, checked=checked, outside_safe=outside[:20], outside_safe_count=len(outside),
                height_out_of_band=height_bad[:20], height_out_of_band_count=len(height_bad))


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
    value = worst[0]['drift_cm'] if worst else 0.0
    return gate('feet', 'Feet planted (max drift per contact)', value, FOOT_DRIFT_CM, 'cm',
                value < FOOT_DRIFT_CM, contacts=len(contacts),
                contacts_over=sum(1 for c in contacts if c['drift_cm'] >= FOOT_DRIFT_CM), worst=worst[:5],
                note=None if contacts else 'no contact frames in the log')


def gate_clipping(log):
    near = [fr['index'] for fr in log['frames'] if fr.get('near_clip')]
    limb = [fr['index'] for fr in log['frames'] if fr.get('limb_clip')]
    n = len(set(near) | set(limb))
    return gate('clipping', 'Clipping (near plane / limb)', n, CLIP_FRAMES, 'frames', n <= CLIP_FRAMES,
                near_clip_frames=near[:20], limb_clip_frames=limb[:20])


def ffprobe(video):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'stream=codec_name,width,height,r_frame_rate,nb_frames,duration:format=duration',
                          '-of', 'json', video], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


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


def run(log, video=None):
    gates = [gate_jitter(log), gate_framing(log), gate_feet(log), gate_clipping(log)]
    skipped = []
    if video:
        gates.append(gate_spec(log, video))
    else:
        skipped.append({'id': 'spec', 'name': 'Video spec', 'reason': 'no --video given'})
    for g in gates:
        g['pass'] = g.pop('pass_')
    return {'pass': all(g['pass'] for g in gates), 'gates': gates, 'skipped': skipped,
            'frames': len(log['frames']), 'shots': len(log['shots'])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('framelog')
    ap.add_argument('--video')
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    try:
        log = load(a.framelog)
        report = run(log, a.video)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as e:
        print(f'cine_gates: bad input: {e}', file=sys.stderr)
        return 2
    for g in report['gates']:
        mark = 'PASS' if g['pass'] else 'FAIL'
        cmp_ = '<' if g['id'] == 'feet' else '<=' if g['id'] in ('jitter', 'clipping', 'spec') else '>='
        print(f"{mark}  {g['name']:<45} {g['value']} {g['unit']}  ({cmp_} {g['threshold']})")
    for s in report['skipped']:
        print(f"SKIP  {s['name']:<45} {s['reason']}")
    if a.json:
        with open(a.json, 'w') as f:
            json.dump(report, f, indent=2)
    return 0 if report['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
