"""Quality gates for a game character and its clips, headless (forge-characters skill). No rendering.

  blender -b --factory-startup -P char_gates.py -- <file.fbx|.glb|.blend> [more files or a folder ...]
          --class hero|npc|crowd --platform pc|mobile [--json out.json]
          [--rig auto|mixamo|ual|unity|mpfb] [--character <file>] [--height <m>]
          [--clips <names>] [--loop <names>] [--oneshot <names>]
          [--fps 30] [--height-range 1.5,2.0] [--slide-cm 2] [--a-pose]

Prints a PASS / FAIL / SKIP table and exits with code 1 when a gate fails, 2 on bad input or a crash. JSON: {pass, gates: [{id, name, value,
threshold, pass, ...}], skipped: [{id, name, reason}], clips: [the char_measure rows], ...}. A gate over clips is
one row: `value` is the worst clip's, `clip` names it, `failed` lists every failing clip, `checked` counts them.

  --fps            the frame rate every clip of the set must have (default 30)
  --height-range   allowed character height in metres (default 1.5,2.0: an adult); also turns the height gate on
                   for a rig that is not a known humanoid
  --slide-cm       foot slide limit per contact (default 2; a far or top-down camera may use 4)
  --a-pose         the rest pose is an A-pose on purpose (the Unity import then enforces the T-pose)
The other options are char_measure.py's. The gates, their numbers and which are untuned proposals:
skills/forge-characters/references/gates.md. The centimetre rules are for an adult. A character outside 1.5 to
2.0 m has its lengths scaled to a 1.80 m body before they are compared (value x 1.80 / height); a note says so.
"""
import argparse
import math
import os
import sys
import time

import bpy  # noqa: F401  (this file only runs inside Blender)
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import char_measure as cm  # noqa: E402

# Budgets per platform and class. Proposals: the research ranges disagree, tune them in the eval.
TRIS = {'pc': {'hero': 60000, 'npc': 25000, 'crowd': 8000}, 'mobile': {'hero': 15000, 'npc': 5000, 'crowd': 1500}}
BONES = {'pc': {'hero': 150, 'npc': 150, 'crowd': 60}, 'mobile': {'hero': 50, 'npc': 30, 'crowd': 15}}
INFLUENCES = {'pc': {'hero': 4, 'npc': 4, 'crowd': 4}, 'mobile': {'hero': 4, 'npc': 4, 'crowd': 2}}
WEIGHT_LOST = 0.10           # share of a vertex's weight that may sit beyond the kept influences
HEIGHT_RANGE = (1.5, 2.0)    # metres, an adult
REST_GROUND_CM = 0.5         # rest pose: lowest vertex within this of the origin plane
ORIGIN_CM = 10.0             # rest pose: hips (or bounding box centre) this close to the origin, seen from above
FACING_DEG = 10.0
T_POSE_DEG = 5.0             # upper arms off the side axis, thighs off vertical
A_POSE_DEG = (20.0, 60.0)    # arms this far below horizontal count as an A-pose (with --a-pose)
VOLUME_KEPT = 0.85           # limb volume at the test bends against rest (the research proposed 0.90; 0.80 passes a
#                              knee that visibly collapses. A CC0 base body and a Mixamo character measure 0.84 to 0.90)
BENDS = (('elbow', 'lower_arm', 'hand', 120.0), ('knee', 'lower_leg', 'foot', 120.0),
         ('shoulder', 'upper_arm', 'lower_arm', 90.0), ('hip', 'upper_leg', 'lower_leg', 90.0))
SEAM_DEG = 2.0               # loop: largest joint rotation difference, first frame against last
SEAM_CM = 1.0                # loop: largest joint position difference
POP_X = 8.0                  # blender-animator benchmark: acceleration spike under 8 x the joint's median
SLIDE_CM = 2.0               # blender-animator benchmark: planted foot drift per contact (--slide-cm)
GROUND_CM = -0.5             # blender-animator benchmark: lowest vertex against the ground
FLOAT_CM = 1.0               # a planted foot's lowest vertex above the ground


class Report:
    def __init__(self):
        self.gates, self.skipped = [], []

    def add(self, gid, name, value, threshold, ok, **more):
        self.gates.append({'id': gid, 'name': name, 'value': value, 'threshold': threshold, 'pass': bool(ok), **more})

    def skip(self, gid, name, reason):
        self.skipped.append({'id': gid, 'name': name, 'reason': reason})

    def clips(self, gid, name, rows, key, threshold, ok, none='no clip to check', fmt='{:g}'):
        """One row for a gate over clips. rows: the clips it applies to; key(row) -> number or None (not measured);
        ok(number) -> bool. The worst clip is the one that fails by the most (largest key; smallest when ok wants
        large values is handled by the caller passing a negated key)."""
        vals = [(key(r), r['name']) for r in rows if key(r) is not None]
        if not vals:
            return self.skip(gid, name, none)
        bad = sorted([v for v in vals if not ok(v[0])], reverse=True)
        worst = bad[0] if bad else max(vals)
        self.add(gid, name, fmt.format(worst[0]) if isinstance(fmt, str) else fmt(worst[0]), threshold, not bad,
                 clip=worst[1], failed=[n for _, n in bad], checked=len(vals))


# ---------------------------------------------------------------- C4 and C7: from the skin arrays
def weight_beyond(char, keep):
    """(vertices with more than `keep` influences, largest share of one vertex's weight beyond its `keep` largest)."""
    over, lost = 0, 0.0
    for s in char.skins:
        if s['skinned']:
            over += int((s['count'] > keep).sum())
            lost = max(lost, float(s['W'][:, keep:].sum(1).max()) if s['W'].shape[1] > keep else 0.0)
    return over, lost


def cut_shift(char, samples, keep):
    """Largest distance (m) that a vertex moves when its weights are cut to the `keep` largest and normalised, as
    Unity does at import, over the sampled frames of every clip. None without a clip."""
    frames = [m for S in samples for m in S.get('skin', ())]
    if not frames:
        return None
    worst = 0.0
    for s in char.skins:
        if not s['skinned'] or s['W'].shape[1] <= keep:
            continue
        ix = np.nonzero(s['count'] > keep)[0]
        if not len(ix):
            continue
        G, W, vh = s['G'][ix], s['W'][ix], s['vh'][ix]
        cut = W[:, :keep] / np.maximum(W[:, :keep].sum(1, keepdims=True), 1e-12)
        for mats in frames:
            per = np.einsum('nkij,nj->nki', mats[G], vh)                    # each influence's position of the vertex
            d = np.einsum('nk,nki->ni', W, per) - np.einsum('nk,nki->ni', cut, per[:, :keep])
            worst = max(worst, float(np.linalg.norm(d, axis=1).max()))
    return worst


def rotation(axis, angle_deg, centre):
    """4x4 world rotation about an axis through a point."""
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R = np.eye(4)
    R[:3, :3] = np.eye(3) + s * K + (1 - c) * (K @ K)
    R[:3, 3] = np.asarray(centre) - R[:3, :3] @ np.asarray(centre)
    return R


def triangles(mesh):
    mesh.calc_loop_triangles()
    tri = np.empty(len(mesh.loop_triangles) * 3, np.int32)
    mesh.loop_triangles.foreach_get('vertices', tri)
    return tri.reshape(-1, 3)


def bend_volumes(char):
    """Volume a limb keeps when one joint bends (linear blend skinning, as Unity does), per joint and side:
    {'elbow.L': 0.95, ...}. The joint turns about its own head; the volume is that of every triangle the turning
    bones pull on, closed towards the joint, so the still end of the limb cancels out of the ratio."""
    out = {}
    fwd, up = char.forward, np.array([0.0, 0.0, 1.0])
    tris = [triangles(s['obj'].data) for s in char.skins]
    for joint, canon, child, angle in BENDS:
        for side in 'LR':
            j, c = char.bone(f'{canon}.{side}'), char.bone(f'{child}.{side}')
            if j is None or c is None or fwd is None:
                continue
            centre = char.head(j)
            d = char.head(c) - centre
            towards = -fwd if joint == 'knee' else fwd        # a knee folds the foot back, the rest swing forward
            axis = np.cross(d, towards)
            if np.linalg.norm(d) < 1e-6 or np.linalg.norm(axis) < 1e-6 * np.linalg.norm(d):
                continue
            sub = np.append(char.subtree(j), False)
            rest = np.repeat(char.MW0[None, :3, :], char.nb + 1, axis=0)
            bent = rest.copy()
            bent[sub] = (rotation(axis, angle, centre) @ char.MW0)[:3, :]
            v_rest = v_bent = 0.0
            for s, tri, p0, p1 in zip(char.skins, tris, char.skin_xyz(rest), char.skin_xyz(bent)):
                pulled = (s['W'] * sub[s['G']]).sum(1) > 0
                t = tri[pulled[tri].any(1)]
                if not len(t):
                    continue
                for p, which in ((p0, 'rest'), (p1, 'bent')):
                    q = p[t] - centre
                    vol = float(np.einsum('ni,ni->n', q[:, 0], np.cross(q[:, 1], q[:, 2])).sum()) / 6.0
                    if which == 'rest':
                        v_rest += vol
                    else:
                        v_bent += vol
            if abs(v_rest) > 1e-9:
                out[f'{joint}.{side}'] = round(v_bent / v_rest, 3)
    return out


# ---------------------------------------------------------------- the gates
def length_scale(char):
    """1 for an adult-sized character; else the factor that makes its lengths those of a 1.80 m body."""
    return 1.0 if HEIGHT_RANGE[0] <= char.height <= HEIGHT_RANGE[1] else cm.REF_H / char.height


def character_gates(rep, char, a, source_ext, samples=()):
    f, rig = char.facts, char.rig
    k = length_scale(char)
    known = bool(rig.bones)
    lo, hi = a.height_range or HEIGHT_RANGE

    # C1 scale, height, ground, origin, facing
    blend = source_ext == '.blend'
    worst, ok = None, True
    for t in f['transforms']:
        sc, rot = t['scale'], max(abs(x) for x in t['rotation_deg'])
        uniform = min(sc) > 0 and max(sc) / min(sc) <= 1.001
        good = uniform and (not blend or (abs(max(sc) - 1) <= 1e-3 and abs(min(sc) - 1) <= 1e-3 and rot <= 0.1))
        if worst is None or (not good and ok):
            worst = f'scale {max(sc):g}, rotation {rot:g} deg ({t["object"]})'
        ok = ok and good
    rep.add('C1a', 'object transforms', worst, 'scale 1, rotation 0' if blend else 'uniform scale (imported file)', ok)
    h = char.original_height
    if known or a.height_range:
        value = f'{h:.2f} m' + (f' (import scale {(lo + hi) / 2 / h:.3f} gives {(lo + hi) / 2:.2f} m)' if not lo <= h <= hi else '')
        rep.add('C1b', 'height', value, f'{lo:g} to {hi:g} m', lo <= h <= hi)
    else:
        rep.skip('C1b', 'height', 'unknown rig: give --height-range to gate its size')
    if f['rest_lowest_cm'] is None:
        rep.skip('C1c', 'rest pose on the ground', 'no skinned mesh')
    else:
        v = f['rest_lowest_cm'] * k
        rep.add('C1c', 'rest pose on the ground', f'{v:.2f} cm', f'lowest vertex within {REST_GROUND_CM:g} cm of the origin plane',
                abs(v) <= REST_GROUND_CM)
    v = f['origin_offset_cm'] * k
    rep.add('C1d', 'origin under the body', f'{v:.1f} cm', f'{"hips" if char.bone("hips") is not None else "box centre"} '
            f'within {ORIGIN_CM:g} cm of the origin (top view)', v <= ORIGIN_CM)
    if f['facing'] is None:
        rep.skip('C1e', 'facing', 'unknown rig: no left and right to tell the front from')
    elif source_ext == '.fbx':
        rep.skip('C1e', 'facing', f'faces {f["facing"]} in Blender; an FBX front axis depends on the exporter: check in Unity')
    else:
        rep.add('C1e', 'facing', f'{f["facing"]} ({f["facing_off_deg"]:g} deg off)', f'-Y within {FACING_DEG:g} deg (Unity +Z)',
                f['facing'] == '-Y' and f['facing_off_deg'] <= FACING_DEG)

    # C2 triangles, C3 bones, C4 weights
    if not char.skins:
        for gid, name in (('C2', 'triangles'), ('C4a', 'influences per vertex'), ('C4b', 'unweighted vertices')):
            rep.skip(gid, name, 'no skinned mesh')
    else:
        rep.add('C2', 'triangles', f['tris'], f'<= {TRIS[a.platform][a.cls]} ({a.cls}, {a.platform})',
                f['tris'] <= TRIS[a.platform][a.cls])
    bones = f['skin_bones'] if f['skin_bones'] is not None else f['deform_bones']
    rep.add('C3', 'bones', f'{bones} {"skinned" if f["skin_bones"] is not None else "deform"} of {f["bones"]}',
            f'<= {BONES[a.platform][a.cls]} ({a.cls}, {a.platform})', bones <= BONES[a.platform][a.cls],
            leaf_bones=f['leaf_bones'])
    if char.skins:
        keep = INFLUENCES[a.platform][a.cls]
        over, lost = weight_beyond(char, keep)
        shift = cut_shift(char, samples, keep)
        moved = '' if shift is None else f'; cut moves a vertex {shift * 100 * k:.2f} cm'
        rep.add('C4a', 'influences per vertex', f'{f["max_influences"]} max; {lost * 100:.1f} % lost at {keep}{moved}',
                f'{keep} largest hold >= {100 - WEIGHT_LOST * 100:g} % of each vertex', lost <= WEIGHT_LOST,
                vertices_over=over, cut_shift_cm=None if shift is None else round(shift * 100 * k, 3))
        rep.add('C4b', 'unweighted vertices', f['unweighted_verts'], '0', f['unweighted_verts'] == 0)

    # C5 humanoid bones, C6 rest pose, C7 deformation
    if not known and not rig.forced:
        for gid, name in (('C5', 'humanoid bones'), ('C6', 'rest pose'), ('C7', 'deformation at bends')):
            rep.skip(gid, name, 'unknown rig')
        return
    missing = ('missing ' + ', '.join(rig.missing)) if rig.missing else f'{len(cm.rigmap.REQUIRED)} of {len(cm.rigmap.REQUIRED)} required'
    rep.add('C5', 'humanoid bones', f'{rig.name}: {missing}' + ('; broken chains ' + ', '.join(rig.broken) if rig.broken else ''),
            '15 Unity Humanoid bones, chains unbroken', rig.humanoid)
    if f['arm_off_t_deg'] is None or f['leg_off_vertical_deg'] is None:
        rep.skip('C6', 'rest pose', 'arm or leg bones not mapped')
    else:
        down = f['arm_down_deg']
        a_pose = all(A_POSE_DEG[0] <= d <= A_POSE_DEG[1] for d in down) and abs(down[0] - down[-1]) <= T_POSE_DEG
        legs = f['leg_off_vertical_deg'] <= T_POSE_DEG
        if a.a_pose:
            rep.add('C6', 'rest pose', f'arms {max(down):.1f} deg down, legs {f["leg_off_vertical_deg"]:.1f} deg off',
                    f'A-pose: arms {A_POSE_DEG[0]:g} to {A_POSE_DEG[1]:g} deg down, legs within {T_POSE_DEG:g} deg', a_pose and legs)
        else:
            rep.add('C6', 'rest pose', f'arms {f["arm_off_t_deg"]:.1f} deg, legs {f["leg_off_vertical_deg"]:.1f} deg off'
                    + (' (A-pose: pass --a-pose if meant)' if a_pose else ''),
                    f'T-pose within {T_POSE_DEG:g} deg', f['arm_off_t_deg'] <= T_POSE_DEG and legs)
    vols = bend_volumes(char) if char.skins else {}
    if not vols:
        rep.skip('C7', 'deformation at bends', 'no skinned mesh' if not char.skins else 'limb bones not mapped')
    else:
        worst = min(vols, key=vols.get)
        rep.add('C7', 'deformation at bends', f'{vols[worst]:.3f} of rest volume at {worst}',
                f'>= {VOLUME_KEPT:g} (elbow 120, knee 120, shoulder 90, hip 90 deg)', vols[worst] >= VOLUME_KEPT,
                volumes=vols, failed=sorted(j for j, v in vols.items() if v < VOLUME_KEPT))


def clip_gates(rep, char, clips, a):
    k = length_scale(char)
    loops = [c for c in clips if c['loop']]
    moving = [c for c in clips if c['kind'] != 'pose']
    gated = loops + [c for c in clips if c['kind'] == 'one-shot' and not c['in_place']]     # still ground holds there
    feet = char.has_feet
    cmf = lambda x: f'{x:.2f} cm'                                               # noqa: E731
    scaled = lambda key: (lambda c: None if c[key] is None else c[key] * k)     # noqa: E731

    moved = [c for c in clips if c.get('object_offset')]
    if clips:
        o = moved[0]['object_offset'] if moved else None
        rep.add('C1f', 'clips keep the rest transform',
                f'{moved[0]["name"]}: scale x{o["scale"]:g}, turned {o["turn_deg"]:g} deg, moved {o["move_cm"]:g} cm'
                if moved else 'every clip starts at rest',
                'a clip that keys the armature object starts at its rest transform', not moved,
                failed=[c['name'] for c in moved], checked=len(clips))
    else:
        rep.skip('C1f', 'clips keep the rest transform', 'no clip')
    rep.clips('C8a', 'loop seam, rotation', loops, lambda c: c['loop_error_deg'], f'<= {SEAM_DEG:g} deg, first against last frame',
              lambda v: v <= SEAM_DEG, 'no looping clip', '{:.2f} deg')
    rep.clips('C8b', 'loop seam, position', loops, scaled('loop_error_cm'), f'<= {SEAM_CM:g} cm', lambda v: v <= SEAM_CM,
              'no looping clip', cmf)
    rep.clips('C8c', 'loop seam, pop at the wrap', loops, lambda c: c['pop_wrap'], f'< {POP_X:g} x the joint\'s median',
              lambda v: v < POP_X, 'no looping clip', '{:.1f} x')
    if not feet:
        why = 'unknown rig' if not char.rig.bones else 'feet or hips not mapped'
        rep.skip('C9', 'foot slide (loops, root-motion one-shots)', why)
        rep.skip('C10b', 'planted foot height (loops)', why)
        rep.skip('C12c', 'whole gait cycles', why)
    else:
        slide = a.slide_cm
        rep.clips('C9', 'foot slide (loops, root-motion one-shots)', gated, scaled('foot_slide_cm'),
                  f'< {slide:g} cm per contact', lambda v: v < slide, 'no looping or root-motion clip with a planted foot', cmf)
        if char.skins:
            rep.clips('C10b', 'planted foot height (loops)', loops, scaled('contact_gap_cm'), f'<= {FLOAT_CM:g} cm above the ground',
                      lambda v: v <= FLOAT_CM, 'no looping clip with a planted foot', cmf)
        else:
            rep.skip('C10b', 'planted foot height (loops)', 'no skinned mesh')
        gaits = [c for c in loops if c['root_speed_mps'] > 0]
        uneven = lambda c: abs(len(c['contacts']['L']) - len(c['contacts']['R'])) + (0 if c['contacts']['L'] and c['contacts']['R'] else 1)  # noqa: E731
        rep.clips('C12c', 'whole gait cycles', gaits, uneven, 'moving loops: left contacts = right contacts >= 1',
                  lambda v: v == 0, 'no moving loop', lambda v: 'even' if v == 0 else 'uneven')
    if not char.skins or not feet:
        rep.skip('C10a', 'ground', 'no skinned mesh' if not char.skins else 'no mapped feet to tell a grounded frame from a jump')
    else:       # only the frames with a planted foot: an in-place jump hangs its feet under the origin plane
        rep.clips('C10a', 'ground', moving, lambda c: None if c['grounded_lowest_cm'] is None else -c['grounded_lowest_cm'] * k,
                  f'lowest vertex >= {GROUND_CM:g} cm while a foot is planted', lambda v: v <= -GROUND_CM,
                  'no clip with a planted foot', lambda v: f'{-v:.2f} cm')
    rep.clips('C11', 'pops inside a clip (loops)', loops, lambda c: c['pop_inside'], f'< {POP_X:g} x the joint\'s median',
              lambda v: v < POP_X, 'no looping clip', '{:.1f} x')
    rep.clips('C12a', 'frame rate', clips, lambda c: abs(c['fps'] - a.fps), f'every clip at {a.fps:g} fps', lambda v: v < 0.01,
              'no clip', lambda v: f'{a.fps:g} fps' if v < 0.01 else f'off by {v:g} fps')


def gate_order(g):
    """C1a < C2 < C10a: by number, then by id."""
    return int(''.join(ch for ch in g['id'] if ch.isdigit())), g['id']


def run(char, clips, a, files, notes):
    """Measure, then judge. Returns the JSON-ready result."""
    res, samples = cm.measure(char, clips, cm.patterns(a.loop), cm.patterns(a.oneshot), files, notes, raw=True)
    rep = Report()
    character_gates(rep, char, a, os.path.splitext(files[0])[1].lower(), samples)
    clip_gates(rep, char, res['clips'], a)
    if length_scale(char) != 1.0:
        res['notes'].append(f'{char.height:.2f} m tall: lengths are judged as on a 1.80 m body (x {length_scale(char):.2f})')
    res['length_scale'] = round(length_scale(char), 4)
    oneshots = sum(1 for c in res['clips'] if c['kind'] == 'one-shot')
    if oneshots:
        res['notes'].append(f'{oneshots} one-shots: no loop gate, pops not gated; foot slide gated on root-motion ones '
                            'only (an in-place stance change reads as a slide, a hit as a pop): look at the sheet')
    return {'pass': all(g['pass'] for g in rep.gates), 'gates': sorted(rep.gates, key=gate_order),
            'skipped': sorted(rep.skipped, key=gate_order), 'class': a.cls, 'platform': a.platform, **res}


def print_gates(res):
    rows = [(('PASS' if g['pass'] else 'FAIL'), g['id'], g['name'], str(g['value']), str(g['threshold']),
             (g.get('clip', '') + (f' +{len(g["failed"]) - 1}' if len(g.get('failed', [])) > 1 else '')) if 'clip' in g else '')
            for g in res['gates']]
    rows += [('SKIP', s['id'], s['name'], '-', s['reason'], '') for s in res['skipped']]
    rows.sort(key=lambda r: gate_order({'id': r[1]}))
    w = [max(len(r[i]) for r in rows) for i in range(4)]
    for r in rows:
        print('  '.join(r[i].ljust(w[i]) for i in range(4)) + '  ' + r[4] + (f'  [{r[5]}]' if r[5] else ''))
    for g in res['gates']:
        if not g['pass'] and len(g.get('failed', [])) > 1:
            print(f'{g["id"]} fails on: ' + ', '.join(g['failed']))


def height_range(text):
    """`low,high` in metres for --height-range."""
    try:
        lo, hi = (float(x) for x in text.split(','))
    except ValueError:
        raise argparse.ArgumentTypeError(f'{text!r} is not low,high in metres (for example 1.5,2.0)') from None
    if not 0 < lo < hi:
        raise argparse.ArgumentTypeError(f'{text!r}: need 0 < low < high')
    return lo, hi


def _main(argv):
    t0 = time.time()
    ap = cm.parser('Quality gates for a game character and its clips.')
    ap.add_argument('--class', dest='cls', required=True, choices=['hero', 'npc', 'crowd'])
    ap.add_argument('--platform', required=True, choices=['pc', 'mobile'])
    ap.add_argument('--fps', type=float, default=30.0, help='the frame rate every clip must have (default 30)')
    ap.add_argument('--height-range', type=height_range, help='allowed height in metres, low,high (default 1.5,2.0)')
    ap.add_argument('--slide-cm', type=float, default=SLIDE_CM,
                    help=f'foot slide limit per contact (default {SLIDE_CM:g}; a far or top-down camera may use 4)')
    ap.add_argument('--a-pose', action='store_true', help='the rest pose is an A-pose on purpose')
    a = ap.parse_args(argv)
    char, clips, notes = cm.setup(a)
    res = run(char, clips, a, cm.input_files(a), notes)
    res['seconds'] = round(time.time() - t0, 2)
    print(f'{os.path.basename(res["file"])}: {a.cls} on {a.platform}, rig {res["rig"]}, {res["height_m"]:.2f} m, {res["tris"]} tris, '
          f'{res["bones"]} bones, {len(res["clips"])} clips ({sum(c["loop"] for c in res["clips"])} loops)')
    for n in res['notes']:
        print('note: ' + n)
    print_gates(res)
    failed = [g['id'] for g in res['gates'] if not g['pass']]
    print(('PASS' if res['pass'] else 'FAIL: ' + ', '.join(failed)) + f' ({len(res["gates"])} gates, {len(failed)} failed, '
          f'{len(res["skipped"])} skipped) in {res["seconds"]:.2f} s, Blender {res["blender"]}')
    if a.json:
        cm.write_json(a.json, res)
        print(f'wrote {a.json}')
    sys.stdout.flush()
    if not res['pass']:
        sys.exit(1)


if __name__ == '__main__':
    cm.run_main(_main)
