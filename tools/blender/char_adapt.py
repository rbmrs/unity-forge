"""Adapt clips in Blender, headless (forge-characters skill): build the clips a pack lacks from the clips it has, and
make raw mocap fit for a game. One FBX per clip comes out, for Unity.

  blender -b --factory-startup -P char_adapt.py -- <source files or a folder> --recipe <recipes.json> --out <folder>
          [--character <file>] [--rig auto|mixamo|ual|unity|mpfb] [--prefix <name>] [--json <report>]

The recipes file is a JSON list. Each recipe is {"name": <the new clip>, "op": <op>, "clip": <a source clip>, ...}:
  copy      the source clip as it is (one take of a pack as its own file)
  loop      cut one exact gait cycle out of raw mocap: from a mid-stance of "foot" (L, the default) to its next one,
            resampled to a whole number of frames, the seam closed (what is left between the last and the first pose is
            spread over the cycle). "inplace": true then takes the root travel out (below)
  inplace   take the root travel out of a root-motion clip: the root (or the hips) keeps its sway and loses the
            straight line. The speed it had is kept in the report; Unity measures it again from the planted feet
  reverse   play an in-place loop backward: a backpedal from a forward walk
  strafe    turn the legs of an in-place loop "yaw" degrees (90 = to the character's left) under a body that keeps
            facing forward: the hips turn, the spine turns back, spread over its bones as a Unity Humanoid allows
            (spine 44 %, chest 39 %, upper chest 17 %). The other side is the mirror (Unity: mirror on the state)
  turn      turn in place "yaw" degrees (90 = left) in "seconds" (0.8), from a standing clip: the body turns with the
            upper body a little ahead, each foot lifts and plants again, the turning side first; a planted foot holds
            its place (two-bone IK on each leg, baked). In Unity the turn is root rotation (not baked into the pose)
  redirect  turn the motion of the body (hips, spine, neck, head) of a one-shot by "yaw" degrees, the arms and legs
            kept as they were: a hit from the front becomes one from the left (90) or the back (180), a fall
            backward a fall forward. The start pose does not change, only where the motion goes
A recipe's "clip" may be an earlier recipe's output (a back diagonal: strafe -45 of a reverse).
Any loop recipe may add "align": <a clip>: its left foot's mid-stance is moved to the same moment of the cycle as in
that clip (a whole frame), so the children of one blend tree start on the same foot.

Output: <out>/<prefix>@<name>.fbx (the armature, a skinned stub of one triangle per bone that keeps every bone's bind
pose, one take, the source's frame rate; --full-mesh exports the character's mesh), and --json: per clip
the op, source, frames, seconds, the measurement of the result by char_measure.py (class, speed, direction, contacts,
foot slide, pops) and the op's own numbers (yaw, planted drift of a turn). Gate the files with
  blender -b --factory-startup -P char_gates.py -- <files> --character <the source with its mesh> ...
(characters.py adapt does both). Bad input prints one line and exits 2; a crash prints its traceback and exits 2.
"""
import json
import math
import os
import sys
import time

import bpy
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import char_measure as cm  # noqa: E402

OPS = ('copy', 'loop', 'inplace', 'reverse', 'strafe', 'turn', 'redirect')
SPINE_SHARE = {'spine': 0.44, 'chest': 0.39, 'upper_chest': 0.17}   # Unity's default twist ranges: 40, 40, 20 degrees
STEP_HEIGHT = 0.07          # metres on a 1.80 m body: how high a foot lifts in a turn step
TURN_LEAD = 0.15            # the upper body leads the turn by this share of the yaw, at mid-turn
# A built clip is rejected (never used) when its feet miss their IK targets by more than this, or when the floor pass
# had to lift the hips more than this: the motion could not be kept, whatever the gates say. Centimetres, 1.80 m body.
REJECT_IK_MISS_CM = 3.0
REJECT_LIFT_CM = 10.0
SIMPLIFY = float(os.environ.get('FORGE_ADAPT_SIMPLIFY', '0'))   # FBX key reduction (0 = every frame keyed)
LOCK_RAMP = 3               # frames a foot lock blends in and out at each end of a contact


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def yaw_matrix(axis, deg):
    """3x3 rotation about an axis (Rodrigues); deg may be an array: then (n, 3, 3)."""
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    t = np.radians(np.atleast_1d(np.asarray(deg, float)))
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R = np.eye(3)[None] + np.sin(t)[:, None, None] * K[None] + (1 - np.cos(t))[:, None, None] * (K @ K)[None]
    return R if np.ndim(deg) else R[0]


def about(R3, centre):
    """4x4 rotation(s) about a point: one rotation or one per frame, one point or one per frame."""
    R3, c = np.asarray(R3, float), np.asarray(centre, float)
    if R3.ndim == 2 and c.ndim == 1:
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = R3, c - R3 @ c
        return M
    n = len(R3) if R3.ndim == 3 else len(c)
    R3 = np.broadcast_to(R3, (n, 3, 3))
    c = np.broadcast_to(c, (n, 3))
    M = np.tile(np.eye(4), (n, 1, 1))
    M[:, :3, :3] = R3
    M[:, :3, 3] = c - np.einsum('nij,nj->ni', R3, c)
    return M


def mat_to_quat(R):
    """(n, 3, 3) rotation matrices -> (n, 4) quaternions w, x, y, z."""
    R = np.asarray(R, float)
    q = np.empty((len(R), 4))
    tr = R[:, 0, 0] + R[:, 1, 1] + R[:, 2, 2]
    for i in range(len(R)):
        m = R[i]
        if tr[i] > 0:
            s = math.sqrt(tr[i] + 1.0) * 2
            q[i] = (0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s)
        elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
            s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
            q[i] = ((m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s)
        elif m[1, 1] > m[2, 2]:
            s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
            q[i] = ((m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s)
        else:
            s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
            q[i] = ((m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s)
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    for i in range(1, len(q)):           # one hemisphere: the keys interpolate the short way
        if q[i] @ q[i - 1] < 0:
            q[i] = -q[i]
    return q


def quat_to_mat(q):
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    return np.stack([
        np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
        np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
        np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], -2)


def quat_mul(a, b):
    w1, x1, y1, z1 = np.moveaxis(a, -1, 0)
    w2, x2, y2, z2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], -1)


def quat_pow(q, t):
    """q to the power t (t per row): the share t of the rotation q, the short way."""
    q = np.where(q[..., :1] < 0, -q, q)
    ang = 2 * np.arccos(np.clip(q[..., 0], -1, 1))
    s = np.sin(ang / 2)
    axis = np.where(s[..., None] > 1e-9, q[..., 1:] / np.maximum(s, 1e-9)[..., None], np.array([1.0, 0, 0]))
    h = ang * t / 2
    return np.concatenate([np.cos(h)[..., None], axis * np.sin(h)[..., None]], -1)


def rot_only(M):
    """The rotation of 4x4 matrices with their scale taken out: (..., 3, 3)."""
    R = M[..., :3, :3]
    return R / np.linalg.norm(R, axis=-2, keepdims=True)


# ---------------------------------------------------------------- the skeleton in numpy
class Skeleton:
    """Forward and inverse kinematics of the armature in its own space, so that clips are edited as arrays:
    basis (the pose channels of each bone, relative to its rest) <-> armature-space matrices."""

    def __init__(self, char):
        self.char, self.arm = char, char.arm
        self.names, self.parent, self.nb = char.names, char.parent, char.nb
        self.rest = char.rest
        self.rel = np.array([self.rest[b] if self.parent[b] < 0 else np.linalg.inv(self.rest[self.parent[b]]) @ self.rest[b]
                             for b in range(self.nb)])
        MW = char.MW0
        self.MW = MW
        self.up = np.linalg.inv(MW[:3, :3]) @ np.array([0.0, 0.0, 1.0])     # world up in armature space
        self.unit = float(np.linalg.norm(MW[:3, 2]))                         # world metres per armature unit, along up
        self.up /= np.linalg.norm(self.up)

    def bone(self, canon):
        return self.char.bone(canon)

    def fk(self, Bm, override=None):
        """Armature-space matrices from basis matrices (T, nb, 4, 4). override: {bone: fn(base, basis) -> matrix},
        base being the parent's matrix times the rest offset: the bone's matrix at basis identity."""
        A = np.empty_like(Bm)
        for b in range(self.nb):
            p = self.parent[b]
            base = np.broadcast_to(self.rel[b], Bm[:, b].shape) if p < 0 else A[:, p] @ self.rel[b]
            A[:, b] = override[b](base, Bm[:, b]) if override and b in override else base @ Bm[:, b]
        return A

    def ik(self, A):
        """Basis matrices that give these armature-space matrices."""
        Bm = np.empty_like(A)
        for b in range(self.nb):
            p = self.parent[b]
            base = np.broadcast_to(self.rel[b], A[:, b].shape) if p < 0 else A[:, p] @ self.rel[b]
            Bm[:, b] = np.linalg.inv(base) @ A[:, b]
        return Bm

    def read(self, clip, times):
        """Armature-space pose matrices of a clip at clip frames `times` (floats, 0 = its first frame)."""
        sc, arm = bpy.context.scene, self.arm
        buf = np.empty(self.nb * 16, np.float32)
        A = np.empty((len(times), self.nb, 4, 4))
        cm.set_clip(self.char, clip)
        for i, t in enumerate(times):
            f = clip['frame_start'] + float(t) * clip['step']
            whole = math.floor(f + 1e-6)
            sc.frame_set(whole, subframe=min(max(f - whole, 0.0), 0.999999))
            arm.pose.bones.foreach_get('matrix', buf)
            A[i] = buf.reshape(self.nb, 4, 4).transpose(0, 2, 1)
        return A

    def world(self, A, b):
        """World positions (T, 3) of a bone's head."""
        return np.einsum('ij,tj->ti', self.MW, A[:, b, :, 3])[:, :3]

    def ball(self, A, side):
        b, p, _how = self.char.ball[side]
        return np.einsum('ij,tjk,k->ti', self.MW, A[:, b], p)[:, :3]

    def spine_chain(self):
        return [(c, self.bone(c)) for c in ('spine', 'chest', 'upper_chest') if self.bone(c) is not None]


def write_action(sk, Bm, name):
    """A new action that keys every bone's location and rotation (and scale, when it is not 1) on frames 0 .. T-1."""
    from bpy_extras import anim_utils  # noqa: F401  (the channelbag API lives on the action)
    arm = sk.arm
    for pb in arm.pose.bones:
        pb.rotation_mode = 'QUATERNION'
    old = bpy.data.actions.get(name)
    if old:
        bpy.data.actions.remove(old)
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    slot = act.slots.new(id_type='OBJECT', name=arm.name)
    cb = act.layers.new('Layer').strips.new(type='KEYFRAME').channelbags.new(slot)
    T = len(Bm)
    frames = np.arange(T, dtype=float)

    def put(path, idx, vals, group):
        fc = cb.fcurves.new(path, index=idx, group_name=group)
        fc.keyframe_points.add(T)
        fc.keyframe_points.foreach_set('co', np.c_[frames, vals].ravel())
        fc.keyframe_points.foreach_set('interpolation', [1] * T)     # linear
        fc.update()

    for b, bone in enumerate(sk.names):
        M = Bm[:, b]
        scale = np.linalg.norm(M[:, :3, :3], axis=-2)
        q = mat_to_quat(M[:, :3, :3] / scale[:, None, :])
        path = f'pose.bones["{bone}"]'
        for i in range(3):
            put(f'{path}.location', i, M[:, i, 3], bone)
        for i in range(4):
            put(f'{path}.rotation_quaternion', i, q[:, i], bone)
        if np.abs(scale - 1).max() > 1e-4:
            for i in range(3):
                put(f'{path}.scale', i, scale[:, i], bone)
    clip = {'name': name, 'source': '(built)', 'action': act, 'slot': slot, 'fps': None, 'step': 1.0,
            'frame_start': 0.0, 'frames': T - 1}
    return clip


# ---------------------------------------------------------------- gait phase
def contact_mask(z, tol):
    return z < z.min() + tol


def mid_stances(sk, A, side, u):
    """Sub-frame times where the hips pass over the planted ball of one foot along the travel direction u (world XY):
    the ball goes from in front of the hips to behind them."""
    ball = sk.ball(A, side)
    hips = sk.world(A, sk.bone('hips'))
    d = (ball[:, :2] - hips[:, :2]) @ u
    planted = contact_mask(ball[:, 2], cm.CONTACT_TOL * sk.char.scale * 1.5)
    out = []
    for t in range(len(d) - 1):
        if d[t] > 0 >= d[t + 1] and (planted[t] or planted[t + 1]):
            out.append(t + d[t] / (d[t] - d[t + 1]))
    return out


def travel_dir(sk, A, in_place):
    """Direction the body travels, world XY: the root travel, or (in place) against the ground the planted balls ride."""
    if not in_place:
        hips = sk.world(A, sk.bone('hips'))
        v = hips[-1, :2] - hips[0, :2]
    else:
        steps = []
        for side in sk.char.ball:
            ball = sk.ball(A, side)
            low = contact_mask(ball[:, 2], cm.CONTACT_TOL * sk.char.scale)
            for t in range(len(ball) - 1):
                if low[t] and low[t + 1]:
                    steps.append(ball[t + 1, :2] - ball[t, :2])
        v = -np.mean(steps, axis=0) if steps else np.zeros(2)
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else None


def loop_phase(sk, A, side='L'):
    """The left foot's mid-stance as a share of an in-place loop (frames 0 .. N, N = 0), or None."""
    u = travel_dir(sk, A, True)
    if u is None:
        return None
    N = len(A) - 1
    m = mid_stances(sk, np.concatenate([A[:N], A[:N]]), side, u)
    return (m[0] % N) / N if m else None


def align(sk, Bm, ref_phase, side='L'):
    """Shift an in-place loop (frames 0 .. N, frame N = frame 0) so that its left mid-stance falls at ref_phase.
    Returns (basis, frames shifted)."""
    A = sk.fk(Bm)
    p = loop_phase(sk, A, side)
    if p is None or ref_phase is None:
        return Bm, 0
    N = len(Bm) - 1
    s = int(round((p - ref_phase) * N)) % N
    if not s:
        return Bm, 0
    body = np.roll(Bm[:N], -s, axis=0)
    return np.concatenate([body, body[:1]]), s


# ---------------------------------------------------------------- the ops
def op_copy(sk, src, r, info):
    return sk.ik(sk.read(src, np.arange(src['frames'] + 1)))


def op_reverse(sk, src, r, info):
    Bm = sk.ik(sk.read(src, np.arange(src['frames'] + 1)))
    return Bm[::-1].copy()


def op_strafe(sk, src, r, info):
    yaw = float(r.get('yaw', 90))
    A = sk.read(src, np.arange(src['frames'] + 1))
    Bm = sk.ik(A)
    hips = sk.bone('hips')
    chain = sk.spine_chain()
    total = sum(SPINE_SHARE[c] for c, _ in chain) or 1.0
    turn = yaw_matrix(sk.up, yaw)
    # the hips (and the legs under them) turn about their own vertical; each spine bone then gets the armature-space
    # rotation it had in the source, still turned by the share of the yaw that the chain has not yet taken back
    # about one vertical axis through the hips' mean place: turning about the moving hips would add their sway to the
    # planted feet (a slide); turning everything about one axis keeps the source's contacts exactly
    centre = A[:-1, hips, :3, 3].mean(0)
    over = {hips: lambda base, basis: about(turn, centre) @ (base @ basis)}
    done = 0.0
    for c, b in chain:
        done += SPINE_SHARE[c] / total
        keep = yaw_matrix(sk.up, yaw * (1 - done))

        def fn(base, basis, b=b, keep=keep):
            M = base @ basis
            out = M.copy()
            out[:, :3, :3] = keep @ rot_only(A[:, b]) * np.linalg.norm(M[:, :3, :3], axis=-2, keepdims=True)
            return out
        over[b] = fn
    info['yaw'] = yaw
    info['twist_deg'] = {c: round(yaw * SPINE_SHARE[c] / total, 1) for c, _ in chain}
    return sk.ik(sk.fk(Bm, over))


def op_redirect(sk, src, r, info):
    yaw = float(r.get('yaw', 90))
    A = sk.read(src, np.arange(src['frames'] + 1))
    Bm = sk.ik(A)
    Y = yaw_matrix(sk.up, yaw)
    hips = sk.bone('hips')
    body = [hips] + [b for _, b in sk.spine_chain()] + [sk.bone(c) for c in ('neck', 'head') if sk.bone(c) is not None]

    def turned(b, M):
        """Armature-space matrices of bone b whose motion since frame 0 is turned by the yaw."""
        R0 = rot_only(A[0, b])
        E = rot_only(A[:, b]) @ R0.T                  # the motion since the first frame, in armature space
        out = M.copy()
        out[:, :3, :3] = (Y @ E @ Y.T) @ R0 * np.linalg.norm(M[:, :3, :3], axis=-2, keepdims=True)
        return out

    def fn(b):
        def f(base, basis):
            out = turned(b, base @ basis)
            if b == hips:
                p0 = A[0, b, :3, 3]
                out[:, :3, 3] = p0 + (A[:, b, :3, 3] - p0) @ Y.T
            return out
        return f
    Bm = sk.ik(sk.fk(Bm, {b: fn(b) for b in body}))
    info['yaw'] = yaw
    if not r.get('feet', True) or not all(sk.bone(f'foot.{s}') is not None for s in 'LR'):
        return Bm
    # the feet take the turned paths too (a planted foot stays where it is, a step goes the new way): leg IK, baked
    targets = {}
    for side in 'LR':
        foot = sk.bone(f'foot.{side}')
        F = turned(foot, A[:, foot])
        p0 = A[0, foot, :3, 3]
        F[:, :3, 3] = p0 + (A[:, foot, :3, 3] - p0) @ Y.T
        targets[side] = F
    clip = write_action(sk, Bm, '_redirect_fk')
    A_ik = solve_legs(sk, clip, targets, len(Bm) - 1)
    bpy.data.actions.remove(clip['action'])
    miss = max(float(np.linalg.norm(A_ik[:, sk.bone(f'foot.{s}'), :3, 3] - targets[s][:, :3, 3], axis=1).max())
               for s in 'LR')
    info['feet_ik_miss_cm'] = round(miss * sk.unit * 100, 2)
    Bm = sk.ik(A_ik)
    if r.get('floor', True):
        Bm = floor_pass(sk, Bm, info)
    return Bm


def rejected(info, scale):
    """Why a built clip must not be used, from the op's own numbers (on a 1.80 m body)."""
    out = []
    if info.get('feet_ik_miss_cm', 0.0) / scale > REJECT_IK_MISS_CM:
        out.append(f'the feet miss their targets by {info["feet_ik_miss_cm"]:.1f} cm (limit {REJECT_IK_MISS_CM:g})')
    if info.get('floor_lift_cm', 0.0) / scale > REJECT_LIFT_CM:
        out.append(f'the hips had to be lifted {info["floor_lift_cm"]:.1f} cm off the floor (limit {REJECT_LIFT_CM:g})')
    return out


def floor_pass(sk, Bm, info, iters=4):
    """Lift the hips, smoothed, wherever a skinned vertex goes under the ground (a body that falls another way than
    its source reaches lower: a fall forward puts the hands and the face where a fall backward had the back)."""
    if not sk.char.skins:
        return Bm
    hips = sk.bone('hips')
    total = np.zeros(len(Bm))
    for _ in range(iters):
        clip = write_action(sk, Bm, '_floor')
        clip['fps'] = 30.0
        S = cm.sample(sk.char, clip)
        bpy.data.actions.remove(clip['action'])
        deficit = np.maximum(0.0, sk.char.ground - S['low'])            # world metres under the ground
        if deficit.max() < 0.001:
            break
        c = np.array([deficit[max(0, i - 2):i + 3].max() for i in range(len(deficit))])
        c = np.convolve(np.pad(c, 2, mode='edge'), np.array([1, 2, 3, 2, 1]) / 9.0, mode='valid')
        c = np.maximum(c, deficit) + 0.002
        c[deficit.max() < 0.001] = 0
        total += c
        A = sk.fk(Bm)
        M = A[:, hips].copy()
        M[:, :3, 3] += np.outer(c / sk.unit, sk.up)
        Bm = rebuild_carrier(sk, Bm, hips, M)
    info['floor_lift_cm'] = round(float(total.max()) * 100, 2)
    return Bm


def ground_pass(sk, Bm, src, info):
    """Built loops stand where their source stands: the hips moved up or down, the same on every frame, so that the
    output's sole (its lowest skinned vertex, median over the loop: a foot is down on nearly every frame of a gait)
    sits at the source's. A reversed walk with its foot lock came out 1.1 cm high on a UBC body in Unity (gate C23)."""
    if not sk.char.skins:
        return Bm

    def sole(B):
        clip = write_action(sk, B, '_ground')
        clip['fps'] = 30.0
        S = cm.sample(sk.char, clip)
        bpy.data.actions.remove(clip['action'])
        return float(np.median(S['low']))
    d = sole(Bm) - sole(sk.ik(sk.read(src, np.arange(src['frames'] + 1))))   # metres the output stands higher
    info['ground_cm'] = round(-d * 100, 2)
    if abs(d) < 0.001:
        return Bm
    hips = sk.bone('hips')
    A = sk.fk(Bm)
    M = A[:, hips].copy()
    M[:, :3, 3] -= np.outer(np.full(len(Bm), d / sk.unit), sk.up)
    return rebuild_carrier(sk, Bm, hips, M)


def op_loop(sk, src, r, info):
    """One gait cycle of raw mocap, from a mid-stance of a foot to the next. A take that is one cycle already (its
    last pose is its first, moved on: a Mixamo loop) is read twice in a row, so the cut can cross its seam."""
    side = r.get('foot', 'L')
    P = src['frames']
    A = sk.read(src, np.arange(P + 1))
    hips = sk.bone('hips')
    h = sk.world(A, hips)
    in_place = np.linalg.norm(h[-1, :2] - h[0, :2]) < cm.IN_PLACE_TOL * sk.char.scale
    u = travel_dir(sk, A, in_place)
    if u is None:
        raise cm.InputError(f'{src["name"]}: the body does not travel and no foot is planted: not a gait to loop')
    carrier = carrier_bone(sk, A)
    moves = sk.char.subtree(carrier)
    lap = A[P, carrier, :3, 3] - A[0, carrier, :3, 3]
    Bq = sk.ik(A)
    seam = max(float(np.degrees(2 * np.arccos(min(1.0, abs(float(mat_to_quat(rot_only(Bq[[0, P], b]))[0] @
                                                                     mat_to_quat(rot_only(Bq[[0, P], b]))[1]))))))
               for b in range(sk.nb) if b != carrier)
    cyclic = seam < 10.0

    def read(times):
        """Pose matrices at clip frames `times`; past the last frame of a cyclic take, its start moved on."""
        times = np.asarray(times, float)
        if not cyclic:
            return sk.read(src, np.clip(times, 0, src['frames']))
        laps = np.floor(times / src['frames'])
        C = sk.read(src, times - laps * src['frames'])
        for b in np.nonzero(moves)[0]:
            C[:, b, :3, 3] += laps[:, None] * lap[None, :]
        return C

    span = 2 * P if cyclic else P
    A = read(np.arange(span + 1))
    mids = mid_stances(sk, A, side, u)
    if len(mids) < 2:
        raise cm.InputError(f'{src["name"]}: fewer than two mid-stances of the {side} foot: too short to cut a loop')
    Bm_all = sk.ik(A)
    q_all = np.stack([mat_to_quat(rot_only(Bm_all[:, b])) for b in range(sk.nb)], 1)     # (T, nb, 4)
    P = span

    def pose_at(t):
        i = min(int(math.floor(t)), P - 1)
        w = t - i
        q = q_all[i] * (1 - w) + q_all[i + 1] * w * np.sign((q_all[i] * q_all[i + 1]).sum(-1, keepdims=True))
        return q / np.linalg.norm(q, axis=-1, keepdims=True)

    best = None
    for a, b in zip(mids, mids[1:]):
        dq = np.abs((pose_at(a) * pose_at(b)).sum(-1))
        err = float(np.degrees(2 * np.arccos(np.clip(dq, -1, 1))).max())
        centre = abs((a + b) / 2 - P / 2) / P
        score = err + 5.0 * centre                    # the closest pose pair, from the middle of the take
        if best is None or score < best[0]:
            best = (score, a, b, err)
    _score, a, b, err = best
    N = max(2, int(round(b - a)))
    times = a + np.arange(N + 1) * (b - a) / N
    C = read(times)
    Bm = sk.ik(C)
    k = np.arange(N + 1) / N
    # close the seam: what is left between the last and the first pose is spread over the cycle
    for bone in range(sk.nb):
        q = mat_to_quat(rot_only(Bm[:, bone]))
        e = quat_mul(q[-1], q[0] * np.array([1, -1, -1, -1]))            # q_N = e q_0
        inv = e * np.array([1, -1, -1, -1])
        fix = quat_pow(np.broadcast_to(inv, (N + 1, 4)), k)
        q2 = quat_mul(fix, q)
        scale = np.linalg.norm(Bm[:, bone, :3, :3], axis=-2, keepdims=True)
        Bm[:, bone, :3, :3] = quat_to_mat(q2) * scale
        if bone != carrier:
            Bm[:, bone, :3, 3] -= np.outer(k, Bm[-1, bone, :3, 3] - Bm[0, bone, :3, 3])
    A2 = sk.fk(Bm)
    p = A2[:, carrier, :3, 3]
    drift = p[-1] - p[0]
    up = sk.up
    rise = (drift @ up) * up
    A2[:, carrier, :3, 3] -= np.outer(k, rise)                           # the height closes, the travel stays
    travel = drift - rise
    info.update({'cycle_frames': [round(a, 2), round(b, 2)], 'cycle_pose_error_deg': round(err, 2), 'foot': side,
                 'take_is_one_cycle': cyclic,
                 'speed_mps': round(float(np.linalg.norm(travel)) * sk.unit / (N / src['fps']), 3)})
    Bm = rebuild_carrier(sk, Bm, carrier, A2[:, carrier])
    if r.get('inplace'):
        Bm = take_travel_out(sk, Bm, carrier, info, src['fps'])
    return Bm


def carrier_bone(sk, A):
    """The bone that carries the root travel: the root bone when it moves, else the hips."""
    root, hips = sk.bone('root'), sk.bone('hips')
    if root is not None and np.linalg.norm(A[-1, root, :3, 3] - A[0, root, :3, 3]) > cm.ROOT_MOVES:
        return root
    return hips


def rebuild_carrier(sk, Bm, carrier, M):
    """Basis that puts the carrier at armature-space matrices M and leaves every other bone's basis as it is."""
    return sk.ik(sk.fk(Bm, {carrier: lambda base, basis: M}))


def take_travel_out(sk, Bm, carrier, info, fps):
    A = sk.fk(Bm)
    p = A[:, carrier, :3, 3]
    T = len(Bm) - 1
    travel = p[-1] - p[0]
    travel -= (travel @ sk.up) * sk.up
    M = A[:, carrier].copy()
    M[:, :3, 3] -= np.outer(np.arange(T + 1) / T, travel)
    info['removed_speed_mps'] = round(float(np.linalg.norm(travel)) * sk.unit / (T / fps), 3)
    return rebuild_carrier(sk, Bm, carrier, M)


def op_inplace(sk, src, r, info):
    A = sk.read(src, np.arange(src['frames'] + 1))
    return take_travel_out(sk, sk.ik(A), carrier_bone(sk, A), info, src['fps'])


def op_turn(sk, src, r, info):
    """Turn in place with planted feet: the body turns about the hips, each foot steps once (two-bone IK)."""
    yaw = float(r.get('yaw', 90))
    seconds = float(r.get('seconds', 0.8))
    fps = src['fps']
    N = max(6, int(round(seconds * fps)))
    P = max(1, src['frames'])
    A = sk.read(src, np.arange(N + 1) % P if src.get('loop') else np.minimum(np.arange(N + 1), P))
    v = travel_dir(sk, A, True)
    if v is not None and loop_speed(sk, A, src['fps']) > cm.STILL_SPEED:
        info.setdefault('warnings', []).append(f'{src["name"]} moves ({loop_speed(sk, A, src["fps"]):.2f} m/s): a turn wants a '
                                               'standing clip (an idle); its feet will step in place')
    Bm = sk.ik(A)
    hips = sk.bone('hips')
    s = np.arange(N + 1) / N
    phi = yaw * smoothstep((s - 0.08) / 0.84)
    lead = yaw * TURN_LEAD * np.sin(np.pi * s)
    centre = A[0, hips, :3, 3]
    R_body = yaw_matrix(sk.up, phi)
    over = {hips: lambda base, basis: about(R_body, centre) @ (base @ basis)}
    chain = sk.spine_chain()
    total = sum(SPINE_SHARE[c] for c, _ in chain) or 1.0
    for c, b in chain:
        share = SPINE_SHARE[c] / total
        R_lead = yaw_matrix(sk.up, lead * share)

        def fn(base, basis, R_lead=R_lead):
            M = base @ basis
            out = M.copy()
            out[:, :3, :3] = R_lead @ M[:, :3, :3]
            return out
        over[b] = fn
    Bm = sk.ik(sk.fk(Bm, over))
    # foot targets (armature space): the stance of the first frame, then the same stance turned by the yaw
    first = 'L' if yaw > 0 else 'R'
    windows = {first: (0.10, 0.55), 'R' if first == 'L' else 'L': (0.45, 0.92)}
    lift = STEP_HEIGHT * sk.char.scale / sk.unit
    targets = {}
    for side in ('L', 'R'):
        foot = sk.bone(f'foot.{side}')
        if foot is None:
            raise cm.InputError('turn needs both feet in the rig map')
        F0 = A[0, foot]
        a, b = windows[side]
        u = smoothstep((s - a) / (b - a))
        F = about(yaw_matrix(sk.up, yaw * u), centre) @ F0
        F[:, :3, 3] += np.outer(np.sin(np.pi * np.clip((s - a) / (b - a), 0, 1)) * lift, sk.up)
        targets[side] = F
    clip = write_action(sk, Bm, '_turn_fk')
    A_ik = solve_legs(sk, clip, targets, N)
    info.update({'yaw': yaw, 'seconds': round(N / fps, 3), 'steps': {k: list(v) for k, v in windows.items()}})
    # how far a planted ball moves (it should not): outside each foot's step window
    drift = 0.0
    for side, (a, b) in windows.items():
        ball = sk.ball(A_ik, side)
        for part in (s < a, s > b):
            if part.sum() > 1:
                pts = ball[part, :2]
                drift = max(drift, float(np.linalg.norm(pts - pts[0], axis=1).max()))
    info['planted_drift_cm'] = round(drift * 100, 2)
    bpy.data.actions.remove(clip['action'])
    return sk.ik(A_ik)


def solve_legs(sk, clip, targets, N):
    """Plays the clip with each leg's IK on the foot targets (armature-space foot matrices per frame): IK on the
    lower leg (chain 2, to the tail, which is the ankle) and the foot's world rotation copied. Returns the solved
    armature-space matrices."""
    arm, sc = sk.arm, bpy.context.scene
    made, cons = [], []
    for side, F in targets.items():
        foot, lower = sk.bone(f'foot.{side}'), sk.bone(f'lower_leg.{side}')
        empty = bpy.data.objects.new(f'_ik_{side}', None)
        sc.collection.objects.link(empty)
        empty.rotation_mode = 'QUATERNION'
        made.append(empty)
        W = np.einsum('ij,tjk->tik', sk.MW, F)
        q = mat_to_quat(rot_only(W))
        act = bpy.data.actions.new(f'_ik_{side}')
        slot = act.slots.new(id_type='OBJECT', name=empty.name)
        cb = act.layers.new('Layer').strips.new(type='KEYFRAME').channelbags.new(slot)
        frames = np.arange(N + 1, dtype=float)
        for path, vals in (('location', W[:, :3, 3]), ('rotation_quaternion', q)):
            for i in range(vals.shape[1]):
                fc = cb.fcurves.new(path, index=i)
                fc.keyframe_points.add(N + 1)
                fc.keyframe_points.foreach_set('co', np.c_[frames, vals[:, i]].ravel())
                fc.keyframe_points.foreach_set('interpolation', [1] * (N + 1))
        ad = empty.animation_data_create()
        ad.action, ad.action_slot = act, slot
        pb_lower, pb_foot = arm.pose.bones[sk.names[lower]], arm.pose.bones[sk.names[foot]]
        ik = pb_lower.constraints.new('IK')
        ik.target, ik.chain_count, ik.use_tail, ik.use_stretch = empty, 2, True, False
        rot = pb_foot.constraints.new('COPY_ROTATION')
        rot.target, rot.target_space, rot.owner_space = empty, 'WORLD', 'WORLD'
        cons += [(pb_lower, ik), (pb_foot, rot)]
    A = np.empty((N + 1, sk.nb, 4, 4))
    buf = np.empty(sk.nb * 16, np.float32)
    ad = arm.animation_data_create()
    ad.action, ad.action_slot = clip['action'], clip['slot']
    for i in range(N + 1):
        sc.frame_set(i)
        arm.pose.bones.foreach_get('matrix', buf)
        A[i] = buf.reshape(sk.nb, 4, 4).transpose(0, 2, 1)
    for pb, c in cons:
        pb.constraints.remove(c)
    for e in made:
        act = e.animation_data.action
        bpy.data.objects.remove(e, do_unlink=True)
        bpy.data.actions.remove(act)
    return A


def loop_speed(sk, A, fps):
    """Ground speed of an in-place gait (m/s): the median step of a planted ball."""
    steps = []
    for side in sk.char.ball:
        ball = sk.ball(A, side)
        low = contact_mask(ball[:, 2], cm.CONTACT_TOL * sk.char.scale)
        steps += [np.linalg.norm(ball[t + 1, :2] - ball[t, :2]) for t in range(len(ball) - 1) if low[t] and low[t + 1]]
    return float(np.median(steps)) * fps if steps else 0.0


def foot_lock(sk, Bm, fps, info):
    """An in-place loop's planted balls held on the ground's line: in each contact the ball rides back at the
    loop's own ground velocity (a straight line fitted to it), blended in and out over LOCK_RAMP frames, by two-bone
    IK on the leg. The loop stays closed: the contacts wrap around its seam."""
    N = len(Bm) - 1
    A = sk.fk(Bm)
    balls = {side: sk.ball(A, side) for side in sk.char.ball}
    if len(balls) < 2:
        return Bm
    steps = []
    runs = {}
    for side, ball in balls.items():
        mask = contact_mask(ball[:N, 2], cm.CONTACT_TOL * sk.char.scale)
        runs[side] = cm.runs_of(mask, True)
        for a, b in runs[side]:
            k = np.arange(a, b + 1)
            steps += list(np.diff(ball[k % N, :2], axis=0)[(np.diff(k) == 1)])
    if len(steps) < 2:
        return Bm
    v = np.median(np.array(steps), axis=0)            # ground step per frame, world XY
    Rinv = np.linalg.inv(sk.MW[:3, :3])
    targets, drift = {}, 0.0
    for side, ball in balls.items():
        foot = sk.bone(f'foot.{side}')
        corr = np.zeros((N, 2))
        weight = np.zeros(N)
        for a, b in runs[side]:
            k = np.arange(a, b + 1)
            pts = ball[k % N, :2]
            line = pts - np.outer(k - a, v)
            anchor = np.median(line, axis=0)
            c = anchor + np.outer(k - a, v) - pts
            drift = max(drift, float(np.linalg.norm(c, axis=1).max()))
            corr[k % N], weight[k % N] = c, 1.0
            for j in range(1, LOCK_RAMP + 1):       # blend in and out
                w = 1.0 - j / (LOCK_RAMP + 1)
                for kk, edge in ((a - j, 0), (b + j, -1)):
                    if weight[kk % N] < w:
                        corr[kk % N], weight[kk % N] = c[edge] * w, w
        F = A[:, foot].copy()
        shift = np.c_[corr, np.zeros(N)] @ Rinv.T
        F[:N, :3, 3] += shift
        F[N, :3, 3] = F[0, :3, 3]
        targets[side] = F
    clip = write_action(sk, Bm, '_lock_fk')
    A_ik = solve_legs(sk, clip, targets, N)
    bpy.data.actions.remove(clip['action'])
    A_ik[N] = A_ik[0]
    info['foot_lock_cm'] = round(drift * 100, 2)
    return sk.ik(A_ik)


OP_FN = {'copy': op_copy, 'loop': op_loop, 'inplace': op_inplace, 'reverse': op_reverse, 'strafe': op_strafe,
         'turn': op_turn, 'redirect': op_redirect}
LOOP_OPS = {'loop', 'reverse', 'strafe'}


# ---------------------------------------------------------------- export
def stub_mesh(sk):
    """A skinned mesh of one small triangle per bone the character's skin weights, each weighted to its bone: the FBX
    then holds the same bind pose as the character's file (what keeps the rest pose exact on import) at a few
    kilobytes instead of its mesh."""
    arm = sk.arm
    size = 0.01 * sk.char.scale / sk.unit
    # only the bones the character's own skin weights: a bone it leaves free (a root, a leaf) stays free, or Unity
    # reads the avatar differently (it then warned that the hips' translation would be discarded)
    weighted = set()
    for k in sk.char.skins:
        weighted |= {int(g) for g in np.unique(k['G'][k['W'] > 0]) if g < sk.nb}
    bones = [i for i in range(sk.nb) if i in weighted] or list(range(sk.nb))
    verts, faces = [], []
    for j, i in enumerate(bones):
        h = sk.rest[i][:3, 3]
        verts += [tuple(h), tuple(h + [size, 0, 0]), tuple(h + [0, size, 0])]
        faces.append((3 * j, 3 * j + 1, 3 * j + 2))
    me = bpy.data.meshes.new('_bind_stub')
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new('_bind_stub', me)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = arm
    ob.matrix_parent_inverse.identity()
    ob.matrix_basis.identity()
    for j, i in enumerate(bones):
        g = ob.vertex_groups.new(name=sk.names[i])
        g.add([3 * j, 3 * j + 1, 3 * j + 2], 1.0, 'REPLACE')
    mod = ob.modifiers.new('Armature', 'ARMATURE')
    mod.object = arm
    return ob


def export(sk, clip, path, full_mesh=False):
    """One take, with a skinned mesh: a skin's bind pose keeps the skeleton's rest pose exact. Without one an importer
    rebuilds the rest pose from the bones' own transforms, and Blender and Unity then read another skeleton (an
    armature-only export of the UAL rig came back with every bone turned). The mesh is a stub of one triangle per
    bone unless full_mesh."""
    sc, arm = bpy.context.scene, sk.arm
    sc.frame_start, sc.frame_end = 0, clip['frames']
    ad = arm.animation_data_create()
    ad.action, ad.action_slot = clip['action'], clip['slot']
    stub = None if full_mesh else stub_mesh(sk)
    meshes = sk.char.meshes if full_mesh else [stub]
    # face -Y in Blender (+Z in Unity, the gates' rule C1e): a clip imported with its original orientation (a strafe,
    # a turn) then faces the way the body faces in the game. Only the objects turn; the clip keys bones only.
    turn = np.eye(4)
    fwd = sk.char.forward
    if fwd is not None:
        a = math.atan2(-1.0, 0.0) - math.atan2(fwd[1], fwd[0])
        turn[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
    roots = [o for o in [arm] + meshes if not any(p in ([arm] + meshes) for p in parents(o))]
    placed = [(o, o.matrix_world.copy()) for o in roots]
    from mathutils import Matrix
    for o, m in placed:
        o.matrix_world = Matrix(turn.tolist()) @ m
    hidden = [(o, o.hide_viewport) for o in meshes]
    for o in meshes:
        o.hide_viewport = False
    for o in bpy.context.view_layer.objects:
        o.select_set(o == arm or o in meshes)
    bpy.context.view_layer.objects.active = arm
    sc.frame_set(0)
    try:
        with cm.silence():
            bpy.ops.export_scene.fbx(
                filepath=path, use_selection=True, object_types={'ARMATURE', 'MESH'}, apply_unit_scale=True,
                apply_scale_options='FBX_SCALE_UNITS', axis_forward='-Z', axis_up='Y', bake_space_transform=False,
                use_mesh_modifiers=False, mesh_smooth_type='FACE', add_leaf_bones=False, use_armature_deform_only=False,
                armature_nodetype='NULL', primary_bone_axis='Y', secondary_bone_axis='X', bake_anim=True,
                bake_anim_use_all_bones=True, bake_anim_use_nla_strips=False, bake_anim_use_all_actions=False,
                bake_anim_force_startend_keying=True, bake_anim_step=1.0, bake_anim_simplify_factor=SIMPLIFY,
                path_mode='STRIP')
    finally:
        for o, h in hidden:
            o.hide_viewport = h
        for o, m in placed:
            o.matrix_world = m
        if stub is not None:
            me = stub.data
            bpy.data.objects.remove(stub, do_unlink=True)
            bpy.data.meshes.remove(me)


def parents(o):
    out = []
    while o.parent is not None:
        o = o.parent
        out.append(o)
    return out


def safe(name):
    return ''.join(ch if ch.isalnum() or ch in '_-' else '_' for ch in name)


# ---------------------------------------------------------------- main
def load_recipes(path):
    try:
        with open(path, encoding='utf-8') as fh:
            recipes = json.load(fh)
    except (OSError, ValueError) as e:
        raise cm.InputError(f'--recipe {path}: {cm.one_line(e)}') from e
    if not isinstance(recipes, list) or not recipes:
        raise cm.InputError('--recipe: a JSON list of {"name", "op", "clip", ...}')
    names = set()
    for r in recipes:
        if not isinstance(r, dict) or not all(k in r for k in ('name', 'op', 'clip')):
            raise cm.InputError(f'--recipe: each recipe needs "name", "op" and "clip": {r}')
        if r['op'] not in OPS:
            raise cm.InputError(f'--recipe {r["name"]}: unknown op "{r["op"]}" (ops: {", ".join(OPS)})')
        if r['name'] in names:
            raise cm.InputError(f'--recipe: "{r["name"]}" is made twice')
        names.add(r['name'])
        for key in ('yaw', 'seconds'):
            if key in r:
                try:
                    r[key] = float(r[key])
                except (TypeError, ValueError):
                    raise cm.InputError(f'--recipe {r["name"]}: "{key}" must be a number, not {r[key]!r}') from None
        if 'seconds' in r and not 0.2 <= r['seconds'] <= 5.0:
            raise cm.InputError(f'--recipe {r["name"]}: "seconds" must be 0.2 to 5, not {r["seconds"]}')
    return recipes


def _main(argv):
    t0 = time.time()
    ap = cm.parser('Adapt clips: build missing clips from a pack, cut loops from mocap, export one FBX per clip.')
    ap.add_argument('--recipe', required=True, help='a JSON list of recipes')
    ap.add_argument('--out', required=True, help='the folder for the FBX files')
    ap.add_argument('--prefix', default='', help='file names are <prefix>@<clip>.fbx (default: the first file\'s name)')
    ap.add_argument('--full-mesh', action='store_true', help='export the character\'s mesh instead of the one-triangle-per-bone stub')
    a = ap.parse_args(argv)
    recipes = load_recipes(a.recipe)
    char, clips, notes = cm.setup(a)
    by_name = {c['name'].lower(): c for c in clips}
    made = set()
    missing = []
    for r in recipes:      # a recipe may start from an earlier recipe's clip
        if r['clip'].lower() not in by_name and r['clip'].lower() not in made:
            missing.append(r['clip'])
        made.add(r['name'].lower())
    if missing:
        raise cm.InputError(f'no clip named {", ".join(sorted(set(missing)))} (clips: {", ".join(c["name"] for c in clips)})')
    if not char.rig.bones or char.bone('hips') is None:
        raise cm.InputError(f'{char.rig.note}: adapting needs a mapped humanoid skeleton (hips, spine, legs)')
    sk = Skeleton(char)
    os.makedirs(a.out, exist_ok=True)
    prefix = safe(a.prefix or os.path.splitext(os.path.basename(cm.input_files(a)[0]))[0].split('@')[0])
    t1 = time.time()
    rows = []
    phases = {}
    with cm.playing(char):
        for r in recipes:
            t = time.time()
            src = dict(by_name[r['clip'].lower()])
            src['loop'] = r['op'] in LOOP_OPS or r.get('source_loop', False)
            info = {'name': r['name'], 'op': r['op'], 'clip': src['name'], 'source': src['source']}
            Bm = OP_FN[r['op']](sk, src, r, info)
            if r['op'] in LOOP_OPS and r.get('footlock', True) and char.has_feet:
                Bm = foot_lock(sk, Bm, src['fps'], info)
            if r['op'] == 'reverse':
                Bm = ground_pass(sk, Bm, src, info)
            if r.get('align'):
                ref = by_name.get(r['align'].lower())
                if ref is None:
                    raise cm.InputError(f'{r["name"]}: no clip "{r["align"]}" to align with')
                if ref['name'] not in phases:
                    phases[ref['name']] = loop_phase(sk, sk.read(ref, np.arange(ref['frames'] + 1)))
                Bm, shift = align(sk, Bm, phases[ref['name']])
                info['aligned_to'] = {'clip': ref['name'], 'left_mid_stance': round(phases[ref['name']] or -1, 3),
                                      'shifted_frames': shift}
            clip = write_action(sk, Bm, r['name'])
            clip['fps'] = src['fps']
            clip['source'] = os.path.basename(src['source'])
            by_name[r['name'].lower()] = dict(clip, loop=src['loop'])
            S = cm.sample(char, clip)
            refs = cm.motion_refs(char, [S])
            forced = 'loop' if r['op'] in LOOP_OPS or (r['op'] in ('copy', 'inplace') and src.get('loop')) else 'one-shot'
            m = cm.analyse(char, clip, S, refs, forced)
            m['name'] = r['name']
            path = os.path.join(a.out, f'{prefix}@{safe(r["name"])}.fbx')
            export(sk, clip, path, a.full_mesh)
            info['reject'] = rejected(info, char.scale)
            for w in info.get('warnings', []):
                print(f'warning: {r["name"]}: {w}')
            info.update({'file': path, 'frames': clip['frames'], 'fps': src['fps'],
                         'seconds': round(clip['frames'] / src['fps'], 3), 'kind': forced,
                         'measure': {k: m[k] for k in ('class', 'root_speed_mps', 'travel', 'travel_dir', 'contacts',
                                                         'foot_slide_cm', 'loop_error_cm', 'loop_error_deg',
                                                         'pop_ratio', 'pop_body', 'lowest_cm', 'grounded_lowest_cm',
                                                         'contact_gap_cm', 'notes')},
                         'build_seconds': round(time.time() - t, 2)})
            if forced == 'loop' and char.has_feet:
                info['left_mid_stance'] = round(loop_phase(sk, sk.fk(Bm)) or -1, 3)
            rows.append(info)
            sp = m['root_speed_mps']
            print(f'{r["name"]}: {r["op"]} of {src["name"]}, {clip["frames"]} frames, {m["class"]}, '
                  f'{sp:.2f} m/s {m["travel"] or "-"}, slide {m["foot_slide_cm"]} cm, pops {m["pop_ratio"]}'
                  + (f', planted drift {info["planted_drift_cm"]} cm' if 'planted_drift_cm' in info else '')
                  + (f', aligned {info["aligned_to"]["shifted_frames"]} frames' if 'aligned_to' in info else '')
                  + f' -> {os.path.basename(path)} ({info["build_seconds"]:.2f} s)')
    res = {'files': cm.input_files(a), 'rig': char.rig.name, 'height_m': round(char.original_height, 4),
           'clips': rows, 'notes': notes, 'seconds': round(time.time() - t0, 2), 'import_seconds': round(t1 - t0, 2),
           'blender': bpy.app.version_string}
    for n in notes:
        print('note: ' + n)
    print(f'{len(rows)} clips in {res["seconds"]:.2f} s (import {res["import_seconds"]:.2f} s), Blender {res["blender"]}')
    if a.json:
        cm.write_json(a.json, res)
        print(f'wrote {a.json}')


if __name__ == '__main__':
    cm.run_main(_main)
