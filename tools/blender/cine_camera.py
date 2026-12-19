"""A jitter-free tracking camera for a Blender hero shot (forge-cinematics). Runs inside Blender.

Vendored from blender-animator's references/camera.md (benchmark 2026-12-15): the subject path is smoothed over one
full gait cycle before the camera reads it (a short smoothing left a 1 Hz, ~1 degree yaw wobble a viewer saw), the
aim leads the smoothed hips by 0.5 m along travel (eased to 0 as the subject stops), the position follows a damped
spring (omega 4, zeta 0.85) and the aim a faster one (omega 7, zeta 1), both with target-velocity feed-forward so there
is no steady lag. One key per frame, linear. Handheld noise: none. A beat with "transition": "cut" starts a new take:
the springs start again on its goal (cine_common.camera_cuts), so the camera cuts there. The camera numbers per frame come from the hero
sheet's beats (cine_common.camera_at: angle, dist, height, lens, aim height, eased per beat).

  import cine_camera as ccam
  cam = ccam.build(sheet, hips, fps, facing_deg, cycle_frames, default_aim)    # hips: world (x, y, z) per frame
"""
import math

import bpy
from mathutils import Vector

import cine_common as cc
import cine_motion as motion


def subject_path(hips, fps, cycle_frames):
    """Smoothed hips (one gait cycle) and the 0..1 travel speed factor per frame."""
    sm = cc.cycle_average([tuple(h) for h in hips], cycle_frames)
    vel = cc.gradient(sm, 1.0 / fps)
    speed = [math.hypot(v[0], v[1]) for v in vel]
    top = max(max(speed), 1e-6)
    return sm, [s / top if top > 0.05 else 0.0 for s in speed]


def goals(sheet, hips, fps, facing_deg, cycle_frames, default_aim):
    """Per frame: (camera goal position, aim goal, lens mm), before the springs."""
    sm, k = subject_path(hips, fps, cycle_frames)
    fx, fy = math.sin(math.radians(facing_deg)), math.cos(math.radians(facing_deg))
    P, A, lens = [], [], []
    for f, (p, kf) in enumerate(zip(sm, k)):
        cam = cc.camera_at(sheet, f, default_aim)
        lead = (p[0] + fx * cc.AHEAD_M * kf, p[1] + fy * cc.AHEAD_M * kf, p[2])
        pos, _aim = cc.camera_goal(p, facing_deg, cam)
        P.append(pos)
        A.append((lead[0], lead[1], cam['aim_height']))
        lens.append(cam['lens'])
    return P, A, lens


def bake(cam, P, A, lens):
    """One key per frame (linear): location, rotation (Euler made compatible frame to frame), lens."""
    ad = cam.animation_data_create()
    ad.action = None
    cam.rotation_mode = 'XYZ'
    prev = None
    rows = []
    for f, (p, a) in enumerate(zip(P, A)):
        eul = (Vector(a) - Vector(p)).to_track_quat('-Z', 'Y').to_euler('XYZ')
        if prev is not None:
            eul.make_compatible(prev)
        prev = eul
        rows.append((f, p, eul, lens[f]))
    cb = motion.new_action(cam, 'CINE_camera')
    fr = [r[0] for r in rows]
    for i in range(3):
        motion.put(cb, 'location', i, fr, [r[1][i] for r in rows])
        motion.put(cb, 'rotation_euler', i, fr, [r[2][i] for r in rows])
    cb_lens = motion.new_action(cam.data, 'CINE_lens')
    motion.put(cb_lens, 'lens', 0, fr, [r[3] for r in rows])


def build(sheet, hips, fps, facing_deg, cycle_frames, default_aim, name='CineCamera'):
    """Make (or reuse) the shot camera, bake it, make it the scene camera. Returns the camera object."""
    sc = bpy.context.scene
    cam = bpy.data.objects.get(name)
    if cam is None:
        cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
        sc.collection.objects.link(cam)
    cam.data.sensor_fit = 'VERTICAL'          # the lens means a vertical field of view, as in BEATS.json
    cam.data.sensor_height = cc.SENSOR_MM
    cam.data.clip_start = 0.05
    cam.data.clip_end = 500.0
    P, A, lens = goals(sheet, hips, fps, facing_deg, cycle_frames, default_aim)
    dt = 1.0 / fps
    # one spring run per take: a "cut" beat starts a new take, its camera on the new goal at once (a real cut)
    Ps, As = [], []
    edges = [0] + cc.camera_cuts(sheet) + [len(P)]
    for a, z in zip(edges, edges[1:]):
        if z > a:
            Ps += cc.spring(P[a:z], dt, *cc.SPRING_POS)
            As += cc.spring(A[a:z], dt, *cc.SPRING_AIM)
    bake(cam, Ps, As, lens)
    sc.camera = cam
    return cam
