"""One contact sheet to review a game character and its clips by eye, headless (forge-characters skill).

  blender -b --factory-startup -P char_sheet.py -- <file.fbx|.glb|.blend> [more files or a folder ...] --out <png>
          [--clips a,b,c] [--frames 6] [--tile 240]
          [--rig auto|mixamo|ual|unity|mpfb] [--character <file>] [--height <m>] [--loop <names>] [--oneshot <names>]

The sheet, top to bottom:
  turnaround   rest pose from the front, the side, the back and three-quarter (orthographic)
  per clip     a filmstrip from the side (the character faces right), then the same frames from a low camera on the
               feet. Each foot tile says which feet the numbers call planted.
The floor is a checker of 25 cm squares that moves as the ground would: still under a root motion clip (the camera
travels with the root at its mean speed), and running backward at the measured ground speed under an in-place loop.
A red (left) or blue (right) disc lies where each planted ball of the foot should stay: a foot that leaves its
disc is sliding. `--clips` picks the clips (comma list, * and ? allowed); without it the sheet takes up to four:
an idle, a walk, a run and the clip with the worst foot slide. Rendered with Workbench: no lights, no materials
to set up, a fraction of a second per tile. `blender -b` only (the command line resets the session).
"""
import math
import os
import shutil
import sys
import tempfile
import time

import bpy
import numpy as np
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import char_measure as cm  # noqa: E402

CHECK = 0.25            # metres per floor square, on a 1.80 m character
VIEWS = ('front', 'side', 'back', 'three-quarter')
WANTED = (('idle',), ('walk', 'walking'), ('run', 'running', 'jog', 'jogging', 'sprint'))
FLOOR = ((1.0, 1.0, 1.0, 1.0), (0.22, 0.24, 0.28, 1.0))      # the studio light dims a floor seen at a low angle
DISC = {'L': (1.0, 0.10, 0.05, 1.0), 'R': (0.05, 0.35, 1.0, 1.0)}
BACKGROUND = (0.80, 0.82, 0.85)


# ---------------------------------------------------------------- scene
def material(name, rgba):
    m = bpy.data.materials.new(name)
    m.diffuse_color = rgba          # Workbench draws the viewport colour
    return m


def make_floor(size):
    """A checker made of faces (two materials), so that no texture is needed. 48 x 48 squares, origin in the middle."""
    n = 48
    verts = [((i - n / 2) * size, (j - n / 2) * size, 0.0) for j in range(n + 1) for i in range(n + 1)]
    faces = [(j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i)
             for j in range(n) for i in range(n)]
    me = bpy.data.meshes.new('SheetFloor')
    me.from_pydata(verts, [], faces)
    for k, rgba in enumerate(FLOOR):
        me.materials.append(material(f'SheetFloor{k}', rgba))
    me.polygons.foreach_set('material_index', [(i + j) % 2 for j in range(n) for i in range(n)])
    ob = bpy.data.objects.new('SheetFloor', me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def make_disc(side, radius):
    me = bpy.data.meshes.new('SheetDisc' + side)
    ring = [(radius * math.cos(2 * math.pi * i / 20), radius * math.sin(2 * math.pi * i / 20), 0.0) for i in range(20)]
    me.from_pydata(ring, [], [tuple(range(20))])
    me.materials.append(material('SheetDisc' + side, DISC[side]))
    ob = bpy.data.objects.new('SheetDisc' + side, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def setup_render(sc):
    r = sc.render
    try:
        r.engine = 'BLENDER_WORKBENCH'
    except TypeError:               # a build without it: whatever engine is set still renders
        pass
    sh = sc.display.shading
    sh.light, sh.color_type = 'STUDIO', 'MATERIAL'
    sh.show_shadows, sh.show_cavity, sh.show_object_outline = True, True, True
    sh.shadow_intensity = 0.35
    sc.display.render_aa = '8'
    world = bpy.data.worlds.new('SheetWorld')
    world.color = BACKGROUND
    sc.world = world
    sc.view_settings.view_transform = 'Standard'
    r.film_transparent = False
    if hasattr(r.image_settings, 'media_type'):     # Blender 5: choose still images before the file format
        r.image_settings.media_type = 'IMAGE'
    r.image_settings.file_format = 'PNG'
    r.image_settings.color_mode = 'RGB'
    r.image_settings.compression = 15
    r.resolution_percentage = 100
    r.use_stamp = True
    for name in ('date', 'time', 'render_time', 'frame', 'frame_range', 'memory', 'hostname', 'camera', 'lens',
                 'scene', 'marker', 'filename', 'sequencer_strip'):
        if hasattr(r, 'use_stamp_' + name):
            setattr(r, 'use_stamp_' + name, False)
    r.use_stamp_note, r.use_stamp_labels = True, False
    r.stamp_font_size = 11
    r.stamp_background, r.stamp_foreground = (0.0, 0.0, 0.0, 0.6), (1.0, 1.0, 1.0, 1.0)


def make_camera(sc):
    cam = bpy.data.objects.new('SheetCamera', bpy.data.cameras.new('SheetCamera'))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.clip_start, cam.data.clip_end = 0.01, 1000.0
    return cam


def aim(cam, position, target):
    cam.location = Vector(position)
    cam.rotation_euler = (Vector(target) - Vector(position)).to_track_quat('-Z', 'Y').to_euler()


def shoot(sc, path, size, note):
    r = sc.render
    r.resolution_x, r.resolution_y = size
    r.filepath, r.stamp_note_text = path, note
    with cm.silence():
        bpy.ops.render.render(write_still=True)
    return path


# ---------------------------------------------------------------- the sheet
def pick_clips(rows, limit=4):
    """An idle, a walk, a run, then the clip with the worst foot slide; filled up with the first clips."""
    out = []
    words_of = lambda r: cm.name_words(r['name'])      # noqa: E731
    for words in WANTED:        # the plainest name wins: Walk_Loop before Walk_Formal_Loop
        found = sorted((r for r in rows if r['loop'] and set(words_of(r)) & set(words) and r not in out),
                       key=lambda r: len(words_of(r)))
        out += found[:1]
    slides = sorted((r for r in rows if r['foot_slide_cm'] and r not in out), key=lambda r: -r['foot_slide_cm'])
    out += slides[:1]
    out += [r for r in rows if r not in out and r['kind'] != 'pose']
    return out[:limit]


def paste(sheet, path, x, top):
    img = bpy.data.images.load(path)
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    H = sheet.shape[0]
    sheet[H - top - h:H - top, x:x + w] = px.reshape(h, w, 4)


def make_sheet(char, clips, rows, samples, refs, out, frames=6, tile=240):
    """Render the tiles and join them. rows / samples: char_measure results for `clips`, in the same order."""
    sc = bpy.context.scene
    s = char.scale
    setup_render(sc)
    cam = make_camera(sc)
    floor = make_floor(CHECK * s)
    discs = {side: make_disc(side, 0.09 * s) for side in 'LR'}
    mine = {char.arm, cam, floor, *char.meshes, *discs.values()}
    for o in sc.objects:            # lights, cameras, importer helpers and other characters stay out of the picture
        if o not in mine:
            o.hide_render = True
    tmp = tempfile.mkdtemp(prefix='char_sheet_')
    known = char.forward is not None            # an unknown rig is taken to face -Y, as Blender and glTF models do
    right = char.right if known else np.array([-1.0, 0.0, 0.0])
    fwd = char.forward if known else np.array([0.0, -1.0, 0.0])
    if char.skins:
        pts = np.concatenate([k['vh'] @ char.MW0.T for k in char.skins])[:, :3]
    else:
        pts = char.rest_world[:, :3, 3]
    lo, hi = pts.min(0), pts.max(0)
    centre = (lo + hi) / 2
    width = max(float(np.ptp(pts @ right)), float(np.ptp(pts @ fwd)))
    W = frames * tile
    turn = (W // 4, int(W // 4 * 1.15))
    side_size, feet_size = (tile, tile), (tile, int(tile * 0.6))
    sheet = np.ones((turn[1] + len(clips) * (side_size[1] + feet_size[1]), W, 4), np.float32)
    ground = char.ground
    try:
        # turnaround: rest pose, orthographic
        arm = char.arm
        was = arm.data.pose_position
        arm.data.pose_position = 'REST'
        floor.location = (centre[0], centre[1], ground - 0.002 * s)
        for d in discs.values():
            d.hide_render = True
        cam.data.type, cam.data.sensor_fit = 'ORTHO', 'VERTICAL'
        cam.data.ortho_scale = max(char.height * 1.12, width * 1.06 * turn[1] / turn[0])
        dist = 10 * max(char.height, width)
        for i, view in enumerate(VIEWS):
            d = {'front': fwd, 'side': right, 'back': -fwd, 'three-quarter': (fwd + right) / math.sqrt(2)}[view]
            lift = np.array([0.0, 0.0, 0.25 * dist if view == 'three-quarter' else 0.0])
            aim(cam, centre + d * dist + lift, centre)
            paste(sheet, shoot(sc, os.path.join(tmp, f'turn{i}.png'), turn, view if known else view + ' (front taken as -Y)'),
                  i * turn[0], 0)
        arm.data.pose_position = was

        # clips: side strip and feet strip
        cam.data.type, cam.data.sensor_fit, cam.data.sensor_width = 'PERSP', 'HORIZONTAL', 36.0
        hips = refs[1]
        for c, (clip, row, S) in enumerate(zip(clips, rows, samples)):
            P, fps = clip['frames'], clip['fps']
            n = P if row['loop'] else P + 1
            picks = sorted({int(round(k * P / frames)) % n for k in range(frames)} if row['loop'] else
                           {int(round(x)) for x in np.linspace(0, P, frames)})
            start = S['pos'][0, hips] if hips is not None else centre
            net = (S['pos'][P, hips] - start) if (hips is not None and not row['in_place']) else np.zeros(3)
            v = np.zeros(2)                                  # ground velocity under an in-place loop
            if row['loop'] and row['in_place'] and row['travel_dir'] and row['root_speed_mps'] > 0:
                d = row['travel_dir']
                v = -(d[0] * right[:2] + d[1] * fwd[:2]) * row['root_speed_mps']
            cycle = (S['pos'][P, hips] - S['pos'][0, hips]) if (hips is not None and row['loop']) else np.zeros(3)
            top = turn[1] + c * (side_size[1] + feet_size[1])
            # the side camera takes in the whole clip: how far the bones reach from the tracked centre, and how high
            track = start[:2] + np.outer(np.arange(P + 1) / max(P, 1), net[:2])
            reach = float(np.abs((S['pos'][:, :, :2] - track[:, None]) @ fwd[:2]).max())
            top_z = float(S['pos'][:, :, 2].max()) - ground
            span = max(char.height * 1.25, width * 0.8 * 1.25, 2.3 * reach, 1.2 * top_z + 0.15 * char.height)
            cm.set_clip(char, clip)
            for i, k in enumerate(picks):
                whole, sub = cm.clip_frame(clip, k)
                sc.frame_set(whole, subframe=sub)
                at = np.array([start[0], start[1], ground]) + np.array([net[0], net[1], 0.0]) * (k / max(P, 1))
                shift = v * (k / fps)
                step = 2 * CHECK * s
                snap = np.round((at[:2] - shift) / step) * step + shift       # the checker is endless: keep it under the body
                floor.location = (snap[0], snap[1], ground - 0.002 * s)
                planted, marks = '', []
                for side, disc in discs.items():
                    run = next(((a, b) for a, b in row['contacts'][side] if a <= k <= b or a <= k + n <= b), None)
                    disc.hide_render = run is None
                    if run:     # the disc lies where the ground model keeps the ball since the contact began
                        planted += side
                        kk = k if run[0] <= k else k + n       # k + n: the contact began in the cycle before
                        began = S['ball'][side][run[0]][:2] - (cycle[:2] if kk != k else 0.0)
                        q = began + v * ((kk - run[0]) / fps)
                        disc.location = (q[0], q[1], ground + 0.001 * s)
                        marks.append(q)
                # side: the whole body, 70 mm (a long lens keeps a stocky body from swelling towards the camera)
                cam.data.lens = 70.0
                dist = span / 2 * 70.0 / 18.0
                aim(cam, at + right * dist + np.array([0, 0, 0.48 * span]), at + np.array([0, 0, 0.42 * span]))
                label = f'{row["name"]} {k}/{P}' if i else f'{row["name"]} {k}/{P} {row["class"]}'
                paste(sheet, shoot(sc, os.path.join(tmp, f'c{c}_s{i}.png'), side_size, label), i * tile, top)
                # feet: low and close, 35 mm, on the planted foot's disc (between the feet when none is planted)
                cam.data.lens = 35.0
                if marks:
                    feet = np.append(np.mean(marks, axis=0), ground)
                elif S['ball']:                               # in the air: follow the feet up
                    feet = np.mean([S['ball'][x][k] for x in S['ball']], axis=0)
                else:
                    feet = at
                aim(cam, feet + right * 1.7 * s + np.array([0, 0, 0.34 * s]), feet + np.array([0, 0, 0.14 * s]))
                paste(sheet, shoot(sc, os.path.join(tmp, f'c{c}_f{i}.png'), feet_size, f'{k} planted {planted or "-"}'),
                      i * tile, top + side_size[1])
        img = bpy.data.images.new('CharSheet', sheet.shape[1], sheet.shape[0], alpha=False)
        img.pixels.foreach_set(sheet.ravel())
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        img.filepath_raw, img.file_format = out, 'PNG'
        img.save()
        bpy.data.images.remove(img)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return sheet.shape[1], sheet.shape[0]


def _main(argv):
    t0 = time.time()
    ap = cm.parser('One contact sheet: turnaround, and per clip a side strip and a feet strip.')
    ap.add_argument('--out', required=True, help='the PNG to write')
    ap.add_argument('--frames', type=int, default=6, help='frames per clip (default 6)')
    ap.add_argument('--tile', type=int, default=240, help='tile width in pixels (default 240)')
    a = ap.parse_args(argv)
    asked = cm.patterns(a.clips)
    a.clips = ''                                    # measure every clip, then choose
    char, clips, notes = cm.setup(a)
    res, samples = cm.measure(char, clips, cm.patterns(a.loop), cm.patterns(a.oneshot), cm.input_files(a), notes, raw=True)
    refs = cm.motion_refs(char, samples)
    rows = res['clips']
    if asked:
        chosen = [r for p in asked for r in rows if cm.matches(r['name'], [p])]
        chosen = [r for i, r in enumerate(chosen) if r not in chosen[:i]]
        if not chosen:
            raise cm.InputError(f'no clip matches --clips {",".join(asked)}; the file has: ' + ', '.join(r['name'] for r in rows))
    else:
        chosen = pick_clips(rows)
    idx = [rows.index(r) for r in chosen]
    size = make_sheet(char, [clips[i] for i in idx], chosen, [samples[i] for i in idx], refs, a.out, max(a.frames, 2), a.tile)
    for n in res['notes']:
        print('note: ' + n)
    print(f'{a.out}: {size[0]} x {size[1]} px. Row 1: turnaround ({", ".join(VIEWS)}). Then per clip a side row and a feet row:')
    for r in chosen:
        print(f'  {r["name"]}: {r["class"]}, {r["frames"]} frames, {r["root_speed_mps"]:.2f} m/s, foot slide '
              f'{r["foot_slide_cm"] if r["foot_slide_cm"] is not None else "-"} cm'
              + (f' (worst: {r["slide_at"]["foot"]} frames {r["slide_at"]["frames"][0]}-{r["slide_at"]["frames"][1]})' if r['slide_at'] else '')
              + f', lowest {r["lowest_cm"] if r["lowest_cm"] is not None else "-"} cm')
    print(f'{len(chosen)} clips, up to {4 + 2 * len(chosen) * max(a.frames, 2)} tiles in {time.time() - t0:.2f} s, '
          f'Blender {bpy.app.version_string}')
    if a.json:
        cm.write_json(a.json, {**res, 'sheet': a.out, 'sheet_clips': [r['name'] for r in chosen]})


if __name__ == '__main__':
    cm.run_main(_main)
