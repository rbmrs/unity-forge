"""Blender hero shot (forge-cinematics): a close-up or key-art shot of the game's own dressed character and clips,
for what the game camera cannot frame. Headless only (it resets the session):

  blender -b --factory-startup --python-exit-code 2 -P cine_shot.py -- <HERO.json> --root <game> --out <folder>
          [--preview] [--no-render] [--no-keyart] [--no-foot-lock]

  --root      the game folder: the sheet's paths (character, sources) are relative to it
  --preview   half resolution and a quarter of the samples (the QA rounds)
  --no-render build, save and log only (the gates run on the log; no PNGs)

Writes into --out: hero.blend (rebuildable: fixes are number edits in HERO.json and a rerun), frames/00000.png ...
(one per frame, silent: no audio anywhere), keyart.png, framelog.json (tools/cine_gates.py's format, the same file
Unity's FrameLog.cs writes, so jitter, framing, feet, clipping and spec gate both paths alike), motion.json (the
composer's check table) and blender_gates.json (ground contact and pops, which only Blender can measure).
The hero sheet format is in cine_common.py. forge.py cine <name> --blender runs this, then ffmpeg and the gates.
Bad input prints one line and exits 2; a failed Blender-only gate exits 1 after everything is written.
"""
import json
import math
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cine_camera  # noqa: E402
import cine_common as cc  # noqa: E402
import cine_motion  # noqa: E402
import char_measure as cm  # noqa: E402

GROUND_MIN_CM = -0.5         # lowest character vertex against the ground (metrics.py)
POP_MAX_X = 8.0              # largest joint acceleration spike, x its median (metrics.py; raw mocap ~4x)
NEAR_M = 0.10                # camera nearer than this to the character, or under the ground + this: near_clip
VIS_SAMPLES = 256            # occlusion: character vertices ray cast from the camera per frame
LOOK = {'ground': [0.20, 0.19, 0.17], 'sky': [0.50, 0.60, 0.75], 'sun_elevation': 30.0, 'sun_azimuth': 140.0,
        'sun_strength': 4.5, 'sky_strength': 0.45, 'samples': 64}


def log(*a):
    print('[cine]', *a, flush=True)


# ---------------------------------------------------------------- inputs
def load_sheet(path):
    try:
        with open(path) as f:
            sheet = json.load(f)
    except (OSError, ValueError) as e:
        raise cm.InputError(f'{path}: {e}') from e
    errors = cc.check_sheet(sheet)
    if errors:
        raise cm.InputError(f'{path}: ' + '; '.join(errors))
    return sheet


def character_inputs(sheet, root):
    """(model FBX, clip source files, slots) from the sheet's "character": a forge <Name>.character.json, or a model
    file with "sources" beside it in the sheet."""
    ch = sheet.get('character') or 'Assets/Characters/Player/Player.character.json'
    path = ch if os.path.isabs(ch) else os.path.join(root, ch)
    if not os.path.isfile(path):
        raise cm.InputError(f'no character {path}')
    if path.endswith('.character.json'):
        with open(path) as f:
            j = json.load(f)
        model = os.path.join(root, j['model'])
        srcs = list(dict.fromkeys([s['source'] for s in j.get('slots', []) if s.get('source')] + j.get('clipSources', [])))
        slots = j.get('slots', [])
    else:
        model, srcs, slots = path, sheet.get('sources', []), []
    srcs = [s if os.path.isabs(s) else os.path.join(root, s) for s in srcs]
    srcs = [s for s in srcs if os.path.realpath(s) != os.path.realpath(model)]
    missing = [p for p in [model] + srcs if not os.path.isfile(p)]
    if missing:
        raise cm.InputError('missing: ' + ', '.join(missing))
    return model, srcs, slots


def relink_images(root):
    """Textures the FBX names but that are not beside it (a dressed body's skin stays in the pack it came from): look
    them up by file name under the game's Assets. Returns the names still missing (they render magenta)."""
    index = {}
    for d, _sub, files in os.walk(os.path.join(root, 'Assets')):
        for f in files:
            if f.lower().endswith(('.png', '.jpg', '.jpeg', '.tga', '.tif', '.tiff', '.exr')):
                index.setdefault(f.lower(), os.path.join(d, f))
    missing = []
    for img in bpy.data.images:
        if img.source != 'FILE' or img.packed_file or (img.filepath and os.path.isfile(bpy.path.abspath(img.filepath))):
            continue
        hit = index.get(os.path.basename(bpy.path.abspath(img.filepath) or img.name).lower())
        if hit:
            img.filepath = hit
            img.reload()
        else:
            missing.append(img.name)
    return missing


# ---------------------------------------------------------------- the set and the look
def material(name, rgb, rough=0.8, noise=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Base Color'].default_value = (*rgb, 1.0)
    bsdf.inputs['Roughness'].default_value = rough
    if noise:
        # a little large-scale value noise: the ground reads as a surface with parallax, not a flat colour card
        tex = nt.nodes.new('ShaderNodeTexNoise')
        tex.inputs['Scale'].default_value = 3.0
        tex.inputs['Detail'].default_value = 8.0
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].color = (*[c * (1 - noise) for c in rgb], 1)
        ramp.color_ramp.elements[1].color = (*[min(1.0, c * (1 + noise)) for c in rgb], 1)
        nt.links.new(tex.outputs['Fac'], ramp.inputs['Fac'])
        nt.links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
    return m


def build_set(sc, look, centre):
    me = bpy.data.meshes.new('Ground')
    R = 60.0
    cx, cy = centre
    me.from_pydata([(cx - R, cy - R, 0), (cx + R, cy - R, 0), (cx + R, cy + R, 0), (cx - R, cy + R, 0)], [], [(0, 1, 2, 3)])
    ground = bpy.data.objects.new('Ground', me)
    sc.collection.objects.link(ground)
    me.materials.append(material('Ground', look['ground'], 0.85, 0.25))
    sun = bpy.data.objects.new('Sun', bpy.data.lights.new('Sun', 'SUN'))
    sc.collection.objects.link(sun)
    sun.data.energy = look['sun_strength']
    sun.data.angle = math.radians(3.0)
    el, az = math.radians(look['sun_elevation']), math.radians(look['sun_azimuth'])
    sun.rotation_euler = (math.pi / 2 - el, 0.0, az)
    world = bpy.data.worlds.new('World')
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
    bg.inputs['Color'].default_value = (*look['sky'], 1.0)
    bg.inputs['Strength'].default_value = look['sky_strength']
    sc.world = world
    return ground


def render_settings(sc, res, fps, preview, samples):
    for eng in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
        try:
            sc.render.engine = eng
            break
        except TypeError:
            continue
    try:
        sc.eevee.taa_render_samples = max(8, samples // (4 if preview else 1))
    except AttributeError:
        pass
    try:
        sc.view_settings.view_transform = 'AgX'
    except TypeError:
        pass
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 50 if preview else 100
    sc.render.fps, sc.render.fps_base = fps, 1.0
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGB'
    sc.render.use_file_extension = True
    # silent: the render is PNG frames only, and nothing in the scene makes sound


# ---------------------------------------------------------------- frame log
def mesh_points(char, dg):
    pts = []
    for o in char.meshes:
        oe = o.evaluated_get(dg)
        me = oe.to_mesh()
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get('co', co)
        oe.to_mesh_clear()
        m = np.array(oe.matrix_world)
        pts.append(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
    return np.concatenate(pts) if pts else np.zeros((0, 3))


def project(sc, cam, pts):
    """Normalised view coordinates (x, y from the bottom-left, depth) of world points: world_to_camera_view in numpy,
    for a camera with a vertical sensor fit and no shift."""
    inv = np.array(cam.matrix_world.inverted())
    loc = pts @ inv[:3, :3].T + inv[:3, 3]
    depth = -loc[:, 2]
    th = cam.data.sensor_height / 2.0 / cam.data.lens
    r = sc.render
    tw = th * (r.resolution_x * r.pixel_aspect_x) / (r.resolution_y * r.pixel_aspect_y)
    with np.errstate(divide='ignore', invalid='ignore'):
        x = 0.5 + loc[:, 0] / np.maximum(depth, 1e-9) / (2 * tw)
        y = 0.5 + loc[:, 1] / np.maximum(depth, 1e-9) / (2 * th)
    return x, y, depth


def set_bvh(char, dg):
    """One BVH tree of every mesh in the scene that is not the character (the set is static in a hero shot), for the
    visibility rays; None when there is no such mesh."""
    from mathutils.bvhtree import BVHTree
    own = {o.name for o in char.meshes}
    verts, polys = [], []
    for o in bpy.context.scene.objects:
        if o.type != 'MESH' or o.name in own or o.hide_render:
            continue
        oe = o.evaluated_get(dg)
        me = oe.to_mesh()
        m = oe.matrix_world
        base = len(verts)
        verts += [tuple(m @ v.co) for v in me.vertices]
        polys += [tuple(base + i for i in p.vertices) for p in me.polygons]
        oe.to_mesh_clear()
    return BVHTree.FromPolygons(verts, polys) if polys else None


def visibility(bvh, cpos, pts, x, y, d):
    """Share of up to VIS_SAMPLES character points in the view that no set mesh hides from the camera (0 when none is
    in the view)."""
    from mathutils import Vector
    inview = np.nonzero((d > 0) & (x >= 0) & (x <= 1) & (y >= 0) & (y <= 1))[0]
    if not len(inview):
        return 0.0, 0
    pick = inview[::max(1, len(inview) // VIS_SAMPLES)]
    if bvh is None:
        return 1.0, len(pick)
    o = Vector(cpos)
    seen = 0
    for i in pick:
        v = Vector(pts[i]) - o
        dist = v.length
        hit = bvh.ray_cast(o, v.normalized(), max(0.0, dist - 0.02)) if dist > 1e-4 else (None,)
        seen += hit[0] is None
    return seen / len(pick), len(pick)


def frame_log(sc, char, cam, parts, sheet, frames, fps, res):
    rows, lows = [], []
    heights = {'L': [], 'R': []}
    arm = char.arm
    bvh = set_bvh(char, bpy.context.evaluated_depsgraph_get())
    limbs = parts.get('limbs')
    for f in range(frames):
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        m = cam.matrix_world
        R = m.to_3x3()
        right, up, back = tuple(R.col[0]), tuple(R.col[1]), tuple(R.col[2])
        pts = mesh_points(char, dg)
        lows.append(float(pts[:, 2].min()) if len(pts) else 0.0)
        x, y, d = project(sc, cam, pts)
        vis = d > 0
        bounds = None
        if vis.any():
            bounds = [round(float(v), 5) for v in (x[vis].min(), y[vis].min(), x[vis].max(), y[vis].max())]
        cpos = np.array(m.translation)
        near = bool(len(pts) and np.sqrt(((pts - cpos) ** 2).sum(1)).min() < NEAR_M) or m.translation.z < NEAR_M
        vis, nvis = visibility(bvh, tuple(m.translation), pts, x, y, d)
        limb = None
        if limbs:
            limb = cc.limb_test({c: tuple(arm.matrix_world @ arm.pose.bones[b].head) for c, b in limbs.items()},
                                char.height)
        feet = {}
        for s, key in (('L', 'LeftFoot'), ('R', 'RightFoot')):
            p = arm.matrix_world @ arm.pose.bones[parts['feet'][s][0]].head
            heights[s].append(p.z)
            feet[key] = {'position': [round(c, 5) for c in cc.to_unity(tuple(p))], 'height': round(p.z, 5)}
        rows.append({'index': f, 'time': round(f / fps, 5),
                     'camera': {'position': [round(c, 5) for c in cc.to_unity(tuple(m.translation))],
                                'rotation': [round(c, 7) for c in cc.unity_camera_rotation(right, up, back)],
                                'fov': round(cc.fov_deg(cam.data.lens), 4)},
                     'subject_bounds': bounds, 'feet': feet, 'near_clip': near,
                     'subject_visible': round(vis, 4), 'visibility_pixels': nvis})
        if limb:
            rows[-1].update(limb_clip=limb['clip'], limb_clearance_cm=limb['clearance_cm'])
            if limb['hit']:
                rows[-1]['limb_hit'] = limb['hit']
    for s, key in (('L', 'LeftFoot'), ('R', 'RightFoot')):
        for row, on in zip(rows, cc.contact_flags(heights[s], fps)):
            row['feet'][key]['contact'] = on
    log_ = {'fps': fps, 'resolution': list(res), 'codec': 'h264', 'source': 'blender',
            'limb_source': 'rig map' if limbs else 'none', 'occlusion_source': 'blender bvh (set meshes)',
            'shots': cc.log_shots(sheet), 'frames': rows}
    return log_, lows


def blender_gates(lows, motion):
    g = round(min(lows) * 100, 2)
    pop = motion['pops_top3'][0] if motion.get('pops_top3') else {'x_median': 0.0}
    gates = [{'id': 'ground', 'name': 'Ground (lowest vertex vs floor)', 'value': g, 'threshold': GROUND_MIN_CM,
              'unit': 'cm', 'pass': g >= GROUND_MIN_CM, 'frame': int(np.argmin(lows))},
             {'id': 'pops', 'name': 'Pops (largest joint spike)', 'value': pop['x_median'], 'threshold': POP_MAX_X,
              'unit': 'x median', 'pass': pop['x_median'] < POP_MAX_X, 'at': pop}]
    return {'pass': all(x['pass'] for x in gates), 'gates': gates}


# ---------------------------------------------------------------- main
def keyart_camera(sc, sheet, cam, S, facing, default_aim):
    """The key-art camera: the shot camera at keyart.frame, or a still camera from keyart.camera (no spring)."""
    ka = sheet.get('keyart') or {}
    f = ka.get('frame', (sheet['beats'][-1]['frames'][0] + sheet['beats'][-1]['frames'][1]) // 2)
    if not ka.get('camera'):
        return cam, f
    c = dict(cc.camera_at(sheet, f, default_aim))
    c.update({k: float(v) for k, v in ka['camera'].items() if k in cc.CAMERA_KEYS})
    k = bpy.data.objects.new('KeyArtCamera', bpy.data.cameras.new('KeyArtCamera'))
    sc.collection.objects.link(k)
    k.data.sensor_fit, k.data.sensor_height, k.data.lens, k.data.clip_start = 'VERTICAL', cc.SENSOR_MM, c['lens'], 0.05
    hips = S['hips'][f]
    pos, aim = cc.camera_goal((hips.x, hips.y, hips.z), facing, c)
    from mathutils import Vector
    k.location = pos
    k.rotation_mode = 'XYZ'
    k.rotation_euler = (Vector(aim) - Vector(pos)).to_track_quat('-Z', 'Y').to_euler('XYZ')
    return k, f


def _main(argv):
    ap = cm.Parser(prog='cine_shot.py', description='blender hero shot')
    ap.add_argument('sheet')
    ap.add_argument('--root', default='.')
    ap.add_argument('--out', required=True)
    ap.add_argument('--preview', action='store_true')
    ap.add_argument('--no-render', action='store_true')
    ap.add_argument('--no-keyart', action='store_true')
    ap.add_argument('--no-foot-lock', action='store_true')
    a = ap.parse_args(argv)
    sheet = load_sheet(a.sheet)
    fps, res = sheet.get('fps', 30), tuple(sheet.get('resolution', [1920, 1080]))
    frames = cc.frame_count(sheet)
    facing = float(sheet.get('facing', 0.0))
    look = dict(LOOK, **(sheet.get('look') or {}))
    model, srcs, slots = character_inputs(sheet, os.path.abspath(a.root))
    os.makedirs(a.out, exist_ok=True)

    with cm.silence():
        bpy.ops.wm.read_factory_settings(use_empty=True)
    records = [cm.import_file(p) for p in [model] + srcs]
    char, clips = cm.build(records, character=model)
    lost = relink_images(os.path.abspath(a.root))
    if lost:
        log('WARNING textures not found under Assets (they render magenta): ' + ', '.join(lost))
    if not char.rig.humanoid:
        raise cm.InputError(f'{os.path.basename(model)}: {char.rig.note}: the hero path needs a humanoid rig map')
    by_name = {c['name']: c for c in clips}
    segs = cc.segments(sheet)
    for s in segs:
        s['clip'] = cc.clip_for(s['action'], slots, sheet.get('clips'))
        if s['clip'] not in by_name:
            raise cm.InputError(f"action {s['action']!r}: no clip {s['clip']!r} in {', '.join(map(os.path.basename, srcs))}")
    used = [by_name[n] for n in dict.fromkeys(s['clip'] for s in segs)]
    meas = cm.measure(char, used)
    rows = {r['name']: r for r in meas['clips']}
    log(f"character {os.path.basename(model)}: {char.rig.note}, {char.height:.2f} m")
    for n in rows:
        r = rows[n]
        log(f"clip {n}: {r['class']}, {r['frames']} frames, {r['root_speed_mps']} m/s, contacts {r['contacts']}")

    sc = bpy.context.scene
    sc.render.fps, sc.render.fps_base = fps, 1.0
    motion, S = cine_motion.build(char, {n: (by_name[n], rows[n]) for n in rows}, segs, fps, frames, facing, log,
                                  foot_lock_on=not a.no_foot_lock)
    parts = cc.rig_parts(char.rig.bones)
    hips = [tuple(h) for h in S['hips']]
    moving = [rows[s['clip']]['frames'] for s in segs if rows[s['clip']].get('loop') and rows[s['clip']]['root_speed_mps']]
    cycle = max(moving) if moving else fps
    default_aim = round(char.height * 0.5, 3)
    cam = cine_camera.build(sheet, hips, fps, facing, cycle, default_aim)
    mid = np.mean(np.array(hips)[:, :2], axis=0)
    build_set(sc, look, (float(mid[0]), float(mid[1])))
    render_settings(sc, res, fps, a.preview, look['samples'])
    sc.frame_start, sc.frame_end = 0, frames - 1
    log(f'camera: gait-cycle smoothing over {cycle} frames, spring pos {cc.SPRING_POS}, aim {cc.SPRING_AIM}')

    flog, lows = frame_log(sc, char, cam, parts, sheet, frames, fps,
                           (res[0] * sc.render.resolution_percentage // 100, res[1] * sc.render.resolution_percentage // 100))
    with open(os.path.join(a.out, 'framelog.json'), 'w') as f:
        json.dump(flog, f, indent=1)
    with open(os.path.join(a.out, 'motion.json'), 'w') as f:
        json.dump(motion, f, indent=1)
    bg = blender_gates(lows, motion)
    with open(os.path.join(a.out, 'blender_gates.json'), 'w') as f:
        json.dump(bg, f, indent=1)
    for g in bg['gates']:
        log(f"{'PASS' if g['pass'] else 'FAIL'}  {g['name']:<45} {g['value']} {g['unit']}")
    blend = os.path.join(os.path.abspath(a.out), 'hero.blend')
    with cm.silence():
        bpy.ops.wm.save_as_mainfile(filepath=blend)
    log(f'saved {blend}')

    if not a.no_render:
        fdir = os.path.join(os.path.abspath(a.out), 'frames')
        os.makedirs(fdir, exist_ok=True)
        for p in os.listdir(fdir):
            if p.endswith('.png'):
                os.remove(os.path.join(fdir, p))
        sc.render.filepath = os.path.join(fdir, '#####')
        log(f'rendering {frames} frames to {fdir}')
        with cm.silence():
            bpy.ops.render.render(animation=True)
    if not a.no_keyart:
        ka = sheet.get('keyart') or {}
        kcam, kf = keyart_camera(sc, sheet, cam, S, facing, default_aim)
        sc.camera = kcam
        sc.frame_set(kf)
        kr = ka.get('resolution', list(res))
        sc.render.resolution_x, sc.render.resolution_y = kr
        sc.render.filepath = os.path.join(os.path.abspath(a.out), 'keyart.png')
        sc.render.use_file_extension = False
        with cm.silence():
            bpy.ops.render.render(write_still=True)
        log(f'key art: frame {kf}, {kr[0]}x{kr[1]}: {sc.render.filepath}')
        sc.camera = cam
    if not bg['pass']:
        sys.exit(1)


if __name__ == '__main__':
    cm.run_main(_main)
