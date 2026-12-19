"""Blender side of test_g21_band.py: G21's far-foliage band rule on synthetic leaf rods.

    blender -b --factory-startup --python g21_band_blend.py -- <out.json>

Prints nothing useful; writes {case: {'status', 'value'}} for the far-level G21 row of each case.
"""
import json, os, sys, tempfile
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'blender'))
import bpy
import numpy as np
import model_gates as G

PX = 108                          # LOD3's switch size (0.1 of 1080)
SPAN = 1.0                        # metres the rods cover: one pixel is SPAN / PX
PIX = SPAN / PX


def rods(xy, h, w=2.2 * PIX, name='m', cut=True):
    """One mesh of square rods (leaves a few pixels wide at PX), every face on slot 0, with a UV layer. Two fixed
    corner posts keep the views' bounds the same for every case."""
    verts, faces = [], []
    pts = list(xy) + [(0.0, 0.0), (SPAN, SPAN)]
    hs = list(h) + [SPAN, SPAN]
    for (x, y), z in zip(pts, hs):
        b = len(verts)
        for dz in (0.0, z):
            verts += [(x, y, dz), (x + w, y, dz), (x + w, y + w, dz), (x, y + w, dz)]
        faces += [(b, b + 1, b + 2, b + 3), (b + 4, b + 7, b + 6, b + 5)]
        faces += [(b + k, b + (k + 1) % 4, b + 4 + (k + 1) % 4, b + 4 + k) for k in range(4)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.uv_layers.new(name='UVMap')
    mat = bpy.data.materials.get('Leaf' if cut else 'Solid') or bpy.data.materials.new('Leaf' if cut else 'Solid')
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def main():
    out = sys.argv[sys.argv.index('--') + 1]
    tmp = tempfile.mkdtemp()
    img = bpy.data.images.new('leaf', 4, 4, alpha=True)
    img.pixels.foreach_set(np.ones(64, np.float32))
    img.filepath_raw = os.path.join(tmp, 'leaf.png')
    img.file_format = 'PNG'
    img.save()
    mats = {'Leaf': ({'alpha_clip': True, 'base_map': 'leaf.png', 'cutoff': 0.5}, tmp),
            'Solid': ({'base_map': 'leaf.png'}, tmp)}

    rng = np.random.default_rng(7)
    n = 60
    xy = rng.uniform(0.08, 0.9, (n, 2))
    h = rng.uniform(0.3, 0.9, n)
    sign = rng.choice([-1.0, 1.0], (n, 2))
    sign[np.arange(n), rng.integers(0, 2, n)] = 0.0     # each rod moves along one axis: an edge shift, not a corner
    lod0 = rods(xy, h, name='lod0')
    cases = {
        # every rod moved under one pixel (what an honest collapse does to a thin leaf at this size): passes
        'edge_shift_0.8px': rods(xy + 0.8 * PIX * sign, h + 0.8 * PIX * sign[:, 0], name='edge'),
        # clearly wrong far levels: fail
        'half_leaves_deleted': rods(xy[::2], h[::2], name='half'),
        'shifted_3px': rods(xy + 3 * PIX, h, name='shift3'),
    }
    res = {}
    for k, lv in cases.items():
        R = G.Report(k)
        G.g21_rows(R, lod0, lv, 3, 3, 0.1, mats)
        res[k] = {'status': R.rows[0]['status'], 'value': R.rows[0]['value'],
                  'plain': R.rows[1]['value'] if len(R.rows) > 1 else None}
    # the rule is only for the farthest level, only at <= 0.1 of the screen, only for foliage
    R = G.Report('near')
    G.g21_rows(R, lod0, cases['edge_shift_0.8px'], 2, 3, 0.1, mats)
    res['edge_shift_not_last_level'] = {'status': R.rows[0]['status'], 'value': R.rows[0]['value']}
    R = G.Report('big')
    G.g21_rows(R, lod0, cases['edge_shift_0.8px'], 3, 3, 0.15, mats)
    res['edge_shift_at_0.15_screen'] = {'status': R.rows[0]['status'], 'value': R.rows[0]['value']}
    solid0 = rods(xy, h, name='solid0', cut=False)
    solid1 = rods(xy + 0.8 * PIX * sign, h + 0.8 * PIX * sign[:, 0], name='solid1', cut=False)
    R = G.Report('solid')
    G.g21_rows(R, solid0, solid1, 3, 3, 0.1, mats)
    res['edge_shift_not_foliage'] = {'status': R.rows[0]['status'], 'value': R.rows[0]['value']}
    with open(out, 'w') as f:
        json.dump(res, f, indent=1)


main()
