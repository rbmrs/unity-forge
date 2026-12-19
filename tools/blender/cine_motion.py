"""Character motion for a Blender hero shot (forge-cinematics): the game's own clips composed into ONE baked action on
the game's own dressed character, with planted feet. Runs inside Blender (cine_shot.py imports it).

Vendored from blender-animator's scripts/compose_clips.py (benchmark Runs 5 and 6) and ported onto the kit's rig map
(tools/blender/rigmap.py through char_measure.Character), so it works on UAL, MPFB, Mixamo and Unity-named rigs alike.
Kept: per-channel clip evaluation with repeat-offset loops, crossfades centred on a foot's mid-stance, a per-clip
ground offset plus a smoothed floor pass, IK foot-lock (IK on the shin, chain 2, to an ankle empty, plus a world Copy
Rotation of the foot, 3-frame ramps) on contacts that still drift, and the check table (contacts and drift, pops,
lowest foot vertex). Changed: the game's clips are mostly in-place loops (Quaternius, MPFB, most CC0 packs), so the
root travel is not read from the hips: the armature object moves by minus the motion of the ball the clip's measured
contacts (char_measure) say is planted, blended across crossfades so a walk slows into an idle; the foot-lock pins
what is left. Left out: playback-rate
ramps and root-pin (the foot-lock does that job), velocity-blended root and pose smoothing.

  import cine_motion as cm
  report = cm.build(char, clips, segs, fps, frames, facing_deg)   # char, clips: char_measure.build()
"""
import math

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

import cine_common as cc
import char_measure as cm

GROUND_MM = 2.0            # lowest planted foot vertex sits this high (compose_clips "target_mm")
FLOOR_MM = 0.5             # floor pass: lift (smoothed) where a foot vertex is below this
LOCK = {'min_drift_cm': 0.3, 'ramp': 3, 'tol': 0.022}
ACTION = 'CINE_hero'
VEL_SIGMA = 1.5           # frames: root velocity blur across the planted-foot hand-over
EASE_SPAN = 2.0           # crossfade lengths: the root's re-timed travel through a crossfade (root_travel, #31)


# ---------------------------------------------------------------- Blender 5 action helpers (compose_clips.py)
def new_action(idb, name):
    """Fresh slotted action assigned to idb; returns its channelbag."""
    old = bpy.data.actions.get(name)
    if old:
        bpy.data.actions.remove(old)
    act = bpy.data.actions.new(name)
    slot = act.slots.new(id_type=idb.id_type, name=idb.name)
    cb = act.layers.new('Layer').strips.new(type='KEYFRAME').channelbags.new(slot)
    ad = idb.animation_data_create()
    ad.action = act
    ad.action_slot = slot
    return cb


def put(cb, path, idx, frames, vals, group=''):
    fc = cb.fcurves.new(path, index=idx, group_name=group)
    fc.keyframe_points.add(len(frames))
    fc.keyframe_points.foreach_set('co', [x for fv in zip(frames, vals) for x in fv])
    fc.keyframe_points.foreach_set('interpolation', [1] * len(frames))   # LINEAR
    fc.update()
    return fc


# ---------------------------------------------------------------- clip evaluation (compose_clips.Clip)
class Clip:
    """Per-channel evaluation of one clip's slot. Loops repeat with an offset on every channel, so a loop seam stays
    continuous even when the last pose differs a little from the first."""

    def __init__(self, rec, row):
        self.name, self.loop = rec['name'], bool(row.get('loop'))
        self.a = rec['frame_start']
        self.L = rec['frames'] * rec['step']
        self.end = self.a + self.L
        self.row = row
        self.ch = {}
        for fc in cm.channelbag(rec['action'], rec['slot']).fcurves:
            if not fc.data_path.startswith('pose.bones["'):
                continue
            bone = fc.data_path.split('"')[1]
            prop = fc.data_path.rsplit('.', 1)[1]
            if prop not in ('location', 'rotation_quaternion'):
                continue
            d = (fc.evaluate(self.end) - fc.evaluate(self.a)) if self.loop else 0.0
            self.ch.setdefault(bone, {}).setdefault(prop, {})[fc.array_index] = (fc, d)

    def pose(self, t):
        """{bone: (location, quaternion)} at clip time t (frames from the clip's first frame)."""
        if self.loop:
            n = math.floor(t / self.L)
            u = self.a + t - n * self.L
        else:
            n, u = 0, self.a + min(max(t, 0.0), self.L)
        out = {}
        for bone, props in self.ch.items():
            loc, q = Vector((0, 0, 0)), Quaternion((1, 0, 0, 0))
            if 'location' in props:
                p = props['location']
                loc = Vector([p[i][0].evaluate(u) + n * p[i][1] if i in p else 0.0 for i in range(3)])
            if 'rotation_quaternion' in props:
                p = props['rotation_quaternion']
                q = Quaternion([p[i][0].evaluate(u) + n * p[i][1] if i in p else (1.0 if i == 0 else 0.0)
                                for i in range(4)]).normalized()
            out[bone] = (loc, q)
        return out


def blend(pa, pb, w):
    if w <= 0:
        return pa
    if w >= 1:
        return pb
    out = {}
    for b in set(pa) | set(pb):
        la, qa = pa.get(b, pb.get(b))
        lb, qb = pb.get(b, (la, qa))
        if qa.dot(qb) < 0:
            qb = -qb
        out[b] = (la.lerp(lb, w), Quaternion([qa[i] * (1 - w) + qb[i] * w for i in range(4)]).normalized())
    return out


def apply_pose(arm, pose):
    for b, (l, q) in pose.items():
        pb = arm.pose.bones.get(b)
        if pb:
            pb.location = l
            pb.rotation_quaternion = q
    bpy.context.view_layer.update()


def reset_pose(arm):
    for pb in arm.pose.bones:
        pb.rotation_mode = 'QUATERNION'
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.scale = (1, 1, 1)


# ---------------------------------------------------------------- foot vertices (compose_clips.FootVerts, rig map)
class FootVerts:
    """Vertices of the character meshes whose strongest weight is a foot or toe bone of the rig map."""

    def __init__(self, char):
        bones = char.rig.bones
        side_of_bone = {bones[c]: c[-1] for c in bones if c.split('.')[0] in ('foot', 'toes')}
        self.items = []
        for o in char.meshes:
            side_of = {g.index: side_of_bone[g.name] for g in o.vertex_groups if g.name in side_of_bone}
            if not side_of:
                continue
            idx = {'L': [], 'R': []}
            for v in o.data.vertices:
                if v.groups:
                    g = max(v.groups, key=lambda g: g.weight)
                    if g.group in side_of:
                        idx[side_of[g.group]].append(v.index)
            idx = {s: np.array(ix, int) for s, ix in idx.items() if ix}
            if idx:
                self.items.append((o, idx, len(o.data.vertices)))

    def min_z(self):
        dg = bpy.context.evaluated_depsgraph_get()
        out = {'L': math.inf, 'R': math.inf}
        for o, idx, n in self.items:
            oe = o.evaluated_get(dg)
            me = oe.to_mesh()
            if len(me.vertices) != n:
                oe.to_mesh_clear()
                continue
            co = np.empty(n * 3, np.float32)
            me.vertices.foreach_get('co', co)
            oe.to_mesh_clear()
            m = np.array(oe.matrix_world)
            z = co.reshape(-1, 3) @ m[2, :3] + m[2, 3]
            for s, ix in idx.items():
                out[s] = min(out[s], float(z[ix].min()))
        return out


def wpos(arm, bone):
    return arm.matrix_world @ arm.pose.bones[bone].head


def sample(arm, parts, frames, fv=None):
    """Per frame (frame_set, so constraints count): hips, balls, ankles, foot world rotation, lowest foot vertex."""
    sc = bpy.context.scene
    S = {'f': list(frames), 'hips': [], 'ball': {'L': [], 'R': []}, 'ankle': {'L': [], 'R': []},
         'footrot': {'L': [], 'R': []}, 'low': {'L': [], 'R': []}, 'joints': {j: [] for j in parts['joints']}}
    for f in frames:
        sc.frame_set(f)
        S['hips'].append(wpos(arm, parts['hips']))
        for j, b in parts['joints'].items():
            S['joints'][j].append(wpos(arm, b))
        for s, (ball, foot, _leg) in parts['feet'].items():
            S['ball'][s].append(wpos(arm, ball))
            S['ankle'][s].append(wpos(arm, foot))
            S['footrot'][s].append((arm.matrix_world @ arm.pose.bones[foot].matrix).to_quaternion())
        if fv is not None:
            mz = fv.min_z()
            for s in 'LR':
                S['low'][s].append(mz[s])
    return S


# ---------------------------------------------------------------- compose
def mid_stance(row, foot):
    """Clip frame (from 0) of the middle of the clip's first contact of this foot, or None."""
    runs = (row.get('contacts') or {}).get(foot) or []
    return (runs[0][0] + runs[0][1]) / 2.0 if runs else None


def plan(segs, clips, fps, rear=None):
    """Clip time per segment: t(f) = phase + (f - start) * rate. A looping segment followed by a blend is phased so
    the blend centre falls on a mid-stance (compose_clips' blend rule) of the foot that is the rear one in the next
    clip's first pose (rear: {clip name: 'L' | 'R'}): that foot stays planted, and the other one swings through and
    lands in front, as a walker steps into a stance. The next segment's clip starts at its own first frame."""
    out = []
    for k, s in enumerate(segs):
        c = clips[s['clip']]
        rate = c.row.get('fps', fps) / fps
        start = s['frames'][0] - (s['blend'] // 2 if k else 0)
        phase = 0.0
        if k + 1 < len(segs) and c.loop and segs[k + 1]['blend']:
            centre = segs[k + 1]['frames'][0]
            foot = (rear or {}).get(segs[k + 1]['clip'])
            mids = [m for m in ([mid_stance(c.row, foot)] if foot else
                                [mid_stance(c.row, 'L'), mid_stance(c.row, 'R')]) if m is not None]
            if mids:
                t_here = (centre - start) * rate
                phase = min(((m - t_here) % c.L for m in mids))
        out.append({'clip': c, 'start': start, 'rate': rate, 'phase': phase, 'blend': s['blend'],
                    'frames': s['frames'], 'action': s['action']})
    return out


def rear_feet(arm, parts, C, base, fwd):
    """{clip name: the foot further back (along the character's world forward) in its first pose}."""
    arm.matrix_world = base
    out = {}
    for name, c in C.items():
        apply_pose(arm, c.pose(0.0))
        y = {s: wpos(arm, parts['feet'][s][0]).dot(fwd) for s in 'LR'}
        out[name] = min(y, key=y.get)
    reset_pose(arm)
    return out


def pose_at(P, f):
    k = 0
    while k + 1 < len(P) and f >= P[k + 1]['frames'][0] + P[k + 1]['blend'] / 2.0:
        k += 1

    def seg_pose(p):
        return p['clip'].pose(p['phase'] + (f - p['start']) * p['rate'])

    pose = seg_pose(P[k])
    if k + 1 < len(P) and P[k + 1]['blend']:
        a = P[k + 1]['frames'][0] - P[k + 1]['blend'] / 2.0
        if f > a:
            pose = blend(pose, seg_pose(P[k + 1]), cc.smoothstep((f - a) / P[k + 1]['blend']))
    return pose


def weights(P, f):
    """Per segment, how much of the pose at frame f is that segment's clip (the crossfades of pose_at)."""
    w = [0.0] * len(P)
    k = 0
    while k + 1 < len(P) and f >= P[k + 1]['frames'][0] + P[k + 1]['blend'] / 2.0:
        k += 1
    w[k] = 1.0
    if k + 1 < len(P) and P[k + 1]['blend']:
        a = P[k + 1]['frames'][0] - P[k + 1]['blend'] / 2.0
        if f > a:
            u = cc.smoothstep((f - a) / P[k + 1]['blend'])
            w[k], w[k + 1] = 1 - u, u
    return w


def in_contact(row, foot, t, L):
    """True when clip time t (frames from the clip's first frame) is inside one of the clip's measured contacts of
    this foot (char_measure: contacts can run past the last frame of a loop and wrap)."""
    for a, b in (row.get('contacts') or {}).get(foot) or []:
        for u in (t % L, t % L + L) if L else (t,):
            if a <= u <= b:
                return True
    return False


def root_travel(arm, parts, P, frames, fps, base, fwd, right):
    """World XY travel of the armature per frame. An in-place loop walks on its planted feet: each frame the body
    moves by minus the motion of the ball that the clip's measured contacts say is planted (that clip alone, before
    any blend), so that ball stays put; with both or neither foot planted it moves at the clip's measured ground
    speed. Crossfades blend the velocities, so a walk slows into an idle. Root-motion clips carry their own travel in
    the hips and add nothing here; an idle (speed 0) adds nothing either. The foot-lock pins what is left.
    (Tried first: the lower ball as the planted one, which let the toe-off foot drag the body back each step; and a
    constant ground speed, which left 3-5 cm of slide for the IK to pull. And the anchor offset faded in with the
    clip weight alone, which sped the walk up by 25% before it stopped: ease_travel re-times each crossfade.)"""
    arm.matrix_world = base
    vel = []          # per segment: world velocity per frame (m / frame), from frame i-1 to i
    for p in P:
        row, c = p['clip'].row, p['clip']
        speed = row.get('root_speed_mps') or 0.0
        if not (row.get('in_place') and speed and row.get('travel_dir')):
            vel.append(None)
            continue
        tr = row['travel_dir']
        d = (right * tr[0] + fwd * tr[1]) if row.get('travel_axes') == 'character' else Vector((tr[0], tr[1], 0))
        d.z = 0
        const = d.normalized() * speed / fps
        balls, ts = [], []
        for f in frames:
            t = p['phase'] + (f - p['start']) * p['rate']
            apply_pose(arm, c.pose(t))
            balls.append({s: wpos(arm, parts['feet'][s][0]) for s in 'LR'})
            ts.append(t)
        v = [Vector((0, 0, 0))]
        for i in range(1, len(frames)):
            tm = 0.5 * (ts[i] + ts[i - 1])
            on = [s for s in 'LR' if in_contact(row, s, tm, c.L if c.loop else 0)]
            if len(on) == 1:
                dv = balls[i][on[0]] - balls[i - 1][on[0]]
                dv.z = 0
                v.append(-dv)
            else:
                v.append(const.copy())
        vel.append(soften(v, VEL_SIGMA))
    travel = [Vector((0, 0, 0))]
    for i in range(1, len(frames)):
        wa, wb = weights(P, frames[i - 1]), weights(P, frames[i])
        step = Vector((0, 0, 0))
        for k, v in enumerate(vel):
            if v is not None:
                step += v[i] * (0.5 * (wa[k] + wb[k]))
        travel.append(travel[-1] + step)
    # each crossfade: the incoming clip's root is offset so the foot planted at the blend centre does not move
    # (compose_clips' blend rule); the offset fades in with the clip's weight and stays after it
    offs = [Vector((0, 0, 0))]
    for k in range(1, len(P)):
        A, B = P[k - 1], P[k]
        c = B['frames'][0]
        if not B['blend']:
            offs.append(offs[-1].copy())
            continue
        ta = A['phase'] + (c - A['start']) * A['rate']
        on = [s for s in 'LR' if in_contact(A['clip'].row, s, ta, A['clip'].L if A['clip'].loop else 0)]
        arm.matrix_world = Matrix.Translation(travel[c] + offs[-1]) @ base
        apply_pose(arm, A['clip'].pose(ta))
        pa = {s: wpos(arm, parts['feet'][s][0]) for s in 'LR'}
        foot = on[0] if len(on) == 1 else min('LR', key=lambda s: pa[s].z)
        arm.matrix_world = Matrix.Translation(travel[c]) @ base
        apply_pose(arm, B['clip'].pose(B['phase'] + (c - B['start']) * B['rate']))
        pb = wpos(arm, parts['feet'][foot][0])
        o = pa[foot] - pb
        o.z = 0
        offs.append(o)
        B['anchor_foot'] = foot
    arm.matrix_world = base
    out = []
    for i, f in enumerate(frames):
        w = weights(P, f)
        out.append(travel[i] + sum((offs[k] * w[k] for k in range(len(P))), Vector((0, 0, 0))))
    # the offset fades in with the weight, so on its own it is a bump of speed in mid-blend (a walk sped up by 25%
    # just before it stopped, and the hips popped: #31); re-time each crossfade so the speed goes monotonically from
    # the outgoing clip's to the incoming one's, with the same start, end and total travel
    index = {f: i for i, f in enumerate(frames)}
    for k in range(1, len(P)):
        B = P[k]
        if not B['blend']:
            continue
        a = B['frames'][0] - B['blend'] / 2.0
        # the root eases over EASE_SPAN blends from the crossfade's start: the anchor offset can be a 15-20 cm
        # sideways weight shift onto the planted foot, too sharp for the hips in 12 frames; the body finishes it
        # over the planted feet (the foot-lock holds them), never into the next crossfade or past the take
        end = a + EASE_SPAN * B['blend']
        if k + 1 < len(P) and P[k + 1]['blend']:
            end = min(end, P[k + 1]['frames'][0] - P[k + 1]['blend'] / 2.0)
        end = min(end, B['frames'][1], frames[-1] - 1)
        ia, ib = index.get(int(math.floor(a))), index.get(int(math.ceil(max(end, a + B['blend']))))
        if ia is not None and ib is not None:
            out = [Vector(p) for p in cc.ease_travel([tuple(v) for v in out], ia, ib)]
    return out


def soften(v, sigma):
    """Gaussian blur of a per-frame velocity list: the hand-over from one planted foot to the next is not a step."""
    if sigma <= 0:
        return v
    K = int(math.ceil(3 * sigma))
    ker = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-K, K + 1)]
    out = []
    for i in range(len(v)):
        acc, W = Vector((0, 0, 0)), 0.0
        for k, w in zip(range(-K, K + 1), ker):
            j = i + k
            if 1 <= j < len(v):
                acc += v[j] * w
                W += w
        out.append(acc / W if W else v[i].copy())
    return out


def bake_pose(arm, frames, poses, name=ACTION):
    cb = new_action(arm, name)
    bones = sorted({b for p in poses for b in p if b in arm.pose.bones})
    for bone in bones:
        for prop, n in (('location', 3), ('rotation_quaternion', 4)):
            for i in range(n):
                vals = []
                for p in poses:
                    l, q = p.get(bone, (Vector((0, 0, 0)), Quaternion((1, 0, 0, 0))))
                    vals.append((l if prop == 'location' else q)[i])
                put(cb, f'pose.bones["{bone}"].{prop}', i, frames, vals, bone)
    return cb


def bake_root(cb, frames, locs):
    for i in range(3):
        put(cb, 'location', i, frames, [p[i] for p in locs], 'Object Transforms')


def smooth_lift(deficit):
    """compose_clips floor pass: a 5-frame max, then a [1 2 3 2 1] blur, never under the deficit itself."""
    d = np.asarray(deficit)
    c = np.array([d[max(0, i - 2):i + 3].max() for i in range(len(d))])
    c = np.convolve(np.pad(c, 2, mode='edge'), np.array([1, 2, 3, 2, 1]) / 9.0, mode='valid')
    return np.maximum(c, d)


# ---------------------------------------------------------------- foot lock (compose_clips.foot_lock, rig map)
def contact_runs(S, s, tol, lo=None, groups=None):
    """Runs (>= 2 frames) of frames where this foot's ball is within tol of its low (cine_common.group_lows: per clip
    segment when groups is given, else over the whole take) and under CONTACT_MAX (a segment that never plants has
    a low in the air)."""
    zs = [p.z for p in S['ball'][s]]
    zref = cc.group_lows(zs, groups, lo)
    runs, cur = [], []
    for i in list(range(len(S['f']))) + [None]:
        if i is not None and zs[i] < zref[i] + tol and zs[i] < cc.CONTACT_MAX:
            cur.append(i)
            continue
        if len(cur) >= 2:
            runs.append(cur)
        cur = []
    return runs


def drift_cm(S, s, run):
    p0 = S['ball'][s][run[0]]
    return 100 * max(math.hypot(S['ball'][s][k].x - p0.x, S['ball'][s][k].y - p0.y) for k in run)


def clear_foot_lock(arm, parts):
    for s, (_ball, foot, leg) in parts['feet'].items():
        for b in (leg, foot):
            pb = arm.pose.bones[b]
            for c in list(pb.constraints):
                if c.name.startswith('LOCK_'):
                    pb.constraints.remove(c)
        for nm in (f'LOCK_{s}_ankle', f'LOCK_{s}_rot'):
            o = bpy.data.objects.get(nm)
            if o:
                bpy.data.objects.remove(o, do_unlink=True)


def foot_lock(arm, parts, S, log, groups=None):
    """IK (shin, chain 2, use_tail) to an ankle empty + world Copy Rotation of the FK foot. Locked contacts
    (contact_runs, a low per clip segment: groups) hold the median ball XY, with linear ramps in and out. The ankle
    target lifts wherever a foot vertex would go under 1 mm."""
    n, R = len(S['f']), LOCK['ramp']
    for s, (ball, foot, leg) in parts['feet'].items():
        corr = [Vector((0, 0, 0)) for _ in range(n)]
        weight = [0.0] * n
        runs = contact_runs(S, s, LOCK['tol'], 0.05, groups)
        locked = 0
        for run in runs:
            if drift_cm(S, s, run) < LOCK['min_drift_cm']:
                continue
            xs = sorted(S['ball'][s][k].x for k in run)
            ys = sorted(S['ball'][s][k].y for k in run)
            Lk = Vector((xs[len(xs) // 2], ys[len(ys) // 2], 0))
            for k in run:
                c = Lk - S['ball'][s][k]
                corr[k], weight[k] = Vector((c.x, c.y, 0)), 1.0
            for j in range(1, R + 1):
                a = 1 - j / (R + 1)
                for k, edge in ((run[0] - j, run[0]), (run[-1] + j, run[-1])):
                    if 0 <= k < n and weight[k] < a:
                        c = Lk - S['ball'][s][edge]
                        corr[k], weight[k] = Vector((c.x, c.y, 0)) * a, a
            locked += 1
        lift = [0.0] * n
        if S['low'][s]:
            for j, z in enumerate(S['low'][s]):
                d = max(0.0, 0.001 - z)
                if d > 0:
                    for k in range(max(0, j - R), min(n, j + R + 1)):
                        lift[k] = max(lift[k], d * (1 - abs(k - j) / (R + 1)))
        log(f'foot lock {s}: {locked} of {len(runs)} contacts locked; max lift {max(lift) * 100:.2f} cm')
        e_t = bpy.data.objects.new(f'LOCK_{s}_ankle', None)
        e_r = bpy.data.objects.new(f'LOCK_{s}_rot', None)
        for e in (e_t, e_r):
            bpy.context.scene.collection.objects.link(e)
            e.empty_display_size = 0.05
            e.hide_render = True
            e.rotation_mode = 'QUATERNION'
        cb = new_action(e_t, f'LOCK_{s}_ankle_act')
        tgt = [S['ankle'][s][k] + corr[k] + Vector((0, 0, lift[k])) for k in range(n)]
        for i in range(3):
            put(cb, 'location', i, S['f'], [p[i] for p in tgt])
        cb = new_action(e_r, f'LOCK_{s}_rot_act')
        qs = []
        for q in S['footrot'][s]:
            q = q.copy()
            if qs and q.dot(qs[-1]) < 0:
                q = -q
            qs.append(q)
        for i in range(4):
            put(cb, 'rotation_quaternion', i, S['f'], [q[i] for q in qs])
        ik = arm.pose.bones[leg].constraints.new('IK')
        ik.name = 'LOCK_IK'
        ik.target, ik.chain_count, ik.use_tail, ik.use_stretch = e_t, 2, True, False
        cr = arm.pose.bones[foot].constraints.new('COPY_ROTATION')
        cr.name = 'LOCK_ROT'
        cr.target, cr.target_space, cr.owner_space = e_r, 'WORLD', 'WORLD'


# ---------------------------------------------------------------- checks (compose_clips.checks)
def checks(S, fps, log):
    rep = {'contacts': []}
    for s in 'LR':
        heights = [p.z for p in S['ball'][s]]
        flags = cc.contact_flags(heights, fps)
        run = []
        for i, on in enumerate(flags + [False]):
            if on:
                run.append(i)
                continue
            if len(run) >= 2:
                rep['contacts'].append({'foot': s, 'frames': [S['f'][run[0]], S['f'][run[-1]]],
                                        'drift_cm': round(drift_cm(S, s, run), 2)})
            run = []
    rep['contacts'].sort(key=lambda d: d['frames'][0])
    rep['max_drift_cm'] = max((c['drift_cm'] for c in rep['contacts']), default=None)
    if S['low']['L']:
        lows = [(min(a, b), f) for a, b, f in zip(S['low']['L'], S['low']['R'], S['f'])]
        rep['low_foot_mm'], rep['low_foot_frame'] = round(1000 * min(lows)[0], 2), min(lows)[1]
    # pops, as char_measure's pop_ratio: largest frame-to-frame acceleration as a multiple of the joint's median,
    # floored at 0.10 cm/frame2 (hips, head) or 0.25 (hands, feet); a foot's median is that of its swing frames
    pops = []
    planted = {}
    for s_ in 'LR':
        planted['ball.' + s_] = cc.contact_flags([p.z for p in S['ball'][s_]], fps)
    for nm, arr in [('hips', S['hips']), ('ball.L', S['ball']['L']), ('ball.R', S['ball']['R'])] + list(S['joints'].items()):
        acc = [((arr[i + 1] - arr[i]) - (arr[i] - arr[i - 1])).length for i in range(1, len(arr) - 1)]
        pool = acc
        if nm in planted:
            pool = [a for a, on in zip(acc, planted[nm][1:-1]) if not on] or acc
        floor = cm.POP_FLOOR_BODY if nm in ('hips', 'Head') else cm.POP_FLOOR_LIMB
        med = max(float(np.median(pool)), floor)
        i = max(range(len(acc)), key=lambda k: acc[k])
        pops.append({'joint': nm, 'frame': S['f'][i + 1], 'x_median': round(acc[i] / med, 1),
                     'acc_cm': round(acc[i] * 100, 2)})
    rep['pops_top3'] = sorted(pops, key=lambda d: -d['x_median'])[:3]
    hs = [math.hypot(S['hips'][i + 1].x - S['hips'][i - 1].x, S['hips'][i + 1].y - S['hips'][i - 1].y) * fps / 2
          for i in range(1, len(S['f']) - 1)]
    rep['hips_speed_mps'] = [round(v, 3) for v in hs]
    log('CHECK contacts: ' + ' '.join(f"{c['foot']}{c['frames'][0]}-{c['frames'][1]}:{c['drift_cm']}" for c in rep['contacts']))
    log(f"CHECK max drift {rep['max_drift_cm']} cm; lowest foot vertex {rep.get('low_foot_mm')} mm")
    log('CHECK pops ' + ', '.join(f"{p['joint']} {p['x_median']}x F{p['frame']}" for p in rep['pops_top3']))
    return rep


# ---------------------------------------------------------------- main entry
def build(char, clips, segs, fps, frames, facing_deg=0.0, log=print, foot_lock_on=True):
    """Compose, bake and plant. segs: cine_common.segments() rows with "clip" (a clip name of `clips`) added.
    clips: {name: (char_measure clip record, char_measure.measure row)}. Returns the report dict."""
    arm = char.arm
    parts = cc.rig_parts(char.rig.bones)
    if arm.animation_data:
        arm.animation_data.action = None
    clear_foot_lock(arm, parts)
    reset_pose(arm)
    C = {name: Clip(rec, row) for name, (rec, row) in clips.items()}
    # the armature's own rest transform, turned so the character's forward (char_measure: from its hips and
    # shoulders) points along the sheet's facing (0 = +Y, + to the right: clockwise from above)
    rest = Matrix(char.basis0) if hasattr(char, 'basis0') else arm.matrix_basis.copy()
    f0 = Vector((float(char.forward[0]), float(char.forward[1]), 0)).normalized()
    own = math.degrees(math.atan2(f0.x, f0.y))
    turn = Matrix.Rotation(-math.radians(facing_deg - own), 4, 'Z')
    base = turn @ rest
    fwd = turn.to_3x3() @ f0
    right = Vector((fwd.y, -fwd.x, 0))
    rear = rear_feet(arm, parts, C, base, fwd)
    P = plan(segs, C, fps, rear)
    for p in P:
        log(f"segment {p['action']} ({p['clip'].name}): frames {p['frames']}, blend in {p['blend']}, "
            f"clip phase {p['phase']:.2f}, {'loop' if p['clip'].loop else 'one-shot'}")
    fr = list(range(frames))
    poses = [pose_at(P, f) for f in fr]
    travel = root_travel(arm, parts, P, fr, fps, base, fwd, right)
    # ground: each segment's lowest foot vertex sits at GROUND_MM; crossfades ease between the two offsets
    arm.matrix_world = base
    fv = FootVerts(char)
    lows = []
    for pose in poses:
        apply_pose(arm, pose)
        mz = fv.min_z() if fv.items else {'L': 0.0, 'R': 0.0}
        lows.append(min(mz.values()))
    seg_z = []
    for k, p in enumerate(P):
        a = p['frames'][0]
        b = p['frames'][1]
        seg_z.append(GROUND_MM / 1000 - min(lows[a:b + 1]))
    z = []
    for f in fr:
        k = 0
        while k + 1 < len(P) and f >= P[k + 1]['frames'][0] + P[k + 1]['blend'] / 2.0:
            k += 1
        v = seg_z[k]
        if k + 1 < len(P) and P[k + 1]['blend']:
            a = P[k + 1]['frames'][0] - P[k + 1]['blend'] / 2.0
            if f > a:
                v += (seg_z[k + 1] - v) * cc.smoothstep((f - a) / P[k + 1]['blend'])
        z.append(v)
    lift = smooth_lift([max(0.0, FLOOR_MM / 1000 - (lo + zz)) for lo, zz in zip(lows, z)])
    t0 = base.translation
    locs = [Vector((t0.x + d.x, t0.y + d.y, t0.z + zz + float(l))) for d, zz, l in zip(travel, z, lift)]
    arm.matrix_world = base
    arm.rotation_mode = 'QUATERNION'
    arm.rotation_quaternion = base.to_quaternion()
    cb = bake_pose(arm, fr, poses)
    bake_root(cb, fr, locs)
    log(f'root travel {travel[-1].length:.2f} m; ground offsets ' + ', '.join(f'{v * 100:.2f} cm' for v in seg_z) +
        f'; floor lift max {1000 * float(max(lift)):.1f} mm')
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 0, frames - 1
    S = sample(arm, parts, fr, fv)
    rep = {'segments': [{'action': p['action'], 'clip': p['clip'].name, 'frames': p['frames'], 'blend': p['blend'],
                         'phase': round(p['phase'], 2)} for p in P],
           'travel_m': round(travel[-1].length, 3)}
    if foot_lock_on:
        lead = [max(range(len(P)), key=lambda k: w[k]) for w in (weights(P, f) for f in fr)]
        foot_lock(arm, parts, S, log, lead)
        S = sample(arm, parts, fr, fv)
    rep.update(checks(S, fps, log))
    return rep, S
