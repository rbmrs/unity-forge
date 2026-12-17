"""A door in its frame (forge-models, moving parts).

    python3 <forge>/tools/models.py build <game> Art/Scripts/door.py

Frame: two jambs, a head and trims on both faces, for a 1.0 x 2.1 m opening in a wall 0.15 m thick (static,
lightmapped). Leaf: a panelled slab with a handle on each face, hinged on its left edge at floor height, on the face
it opens toward (+Y, into the room), so it swings away from the jamb. Every number is in SPEC.
"""
SPEC = {
    'kit': 'Yard',
    'opening': (1.0, 2.1),             # clear width and height
    'depth': 0.15,                     # wall thickness = frame depth
    'jamb': 0.07,                      # jamb and head width
    'trim': (0.07, 0.015),             # architrave width and how far it stands proud of the frame on each face
    # knuckle: the hinge axis stands this far out from the leaf's face, past the frame, so the leaf clears the jamb
    # beyond 90 degrees (on its face it would swing back into the jamb: gate M6)
    # an offset axis swings the latch edge out first by (knuckle + thickness)^2 / (2 x width): latch_gap leaves room
    'leaf': {'thick': 0.045, 'gap': 0.003, 'latch_gap': 0.007, 'floor_gap': 0.006, 'open': 115, 'duration': 0.9, 'knuckle': 0.055},
    'panel': {'inset': 0.11, 'proud': 0.008, 'split': 1.0},     # raised panels on both faces; split = height of the rail
    'handle': {'z': 1.0, 'x_from_edge': 0.08, 'reach': 0.055},
    'bevel': 0.006,
    'paints': {'frame': ('#f2f2f2', 0.0, 0.45), 'leaf': ('#2d9cdb', 0.0, 0.5), 'panel': ('#5ab0e6', 0.0, 0.55),
               'metal': ('#b8bec8', 1.0, 0.65), 'dark': ('#3c4654', 0.0, 0.3)},
    'gradient': 0.06,
}

import model_kit as kit
import model_parts as parts

K = kit.begin(SPEC)
pal = K.palette(SPEC['paints'], gradient=SPEC['gradient'])
OW, OH = SPEC['opening']
DP, J = SPEC['depth'], SPEC['jamb']
TW, TP = SPEC['trim']
L = SPEC['leaf']


def part(name, size, loc, paint, anchor='base'):
    return pal.paint(kit.box(name, size, loc, anchor), paint)


def frame(bevel=True):
    p = [part('jamb_l', (J, DP, OH + J), (-OW / 2 - J / 2, 0, 0), 'frame'),
         part('jamb_r', (J, DP, OH + J), (OW / 2 + J / 2, 0, 0), 'frame'),
         part('head', (OW + 2 * J, DP, J), (0, 0, OH), 'frame')]
    for side in (-1, 1):            # architraves on both faces, beyond the jambs (never in the leaf's sweep)
        y = side * (DP / 2 + TP / 2)
        p.append(part('trim_l', (TW, TP, OH + J + TW), (-OW / 2 - J - TW / 2 + 0.01, y, 0), 'frame'))
        p.append(part('trim_r', (TW, TP, OH + J + TW), (OW / 2 + J + TW / 2 - 0.01, y, 0), 'frame'))
        # the head trim stands 3 mm prouder and runs over the side trims: no two faces in one plane for the union
        p.append(part('trim_t', (OW + 2 * J + 2 * TW - 0.02, TP + 0.006, TW + 0.01), (0, side * (DP / 2 + (TP + 0.006) / 2), OH + J - 0.01), 'frame'))
    obj = kit.union(p, 'Frame' if bevel else 'FrameFar')
    if bevel:
        kit.bevel_wn(obj, SPEC['bevel'], creases=True)
    else:
        kit.bevel_wn(obj, 0, flat=True)
        pal.map_uvs(obj)
    return obj


def leaf():
    w, h, t = OW - L['gap'] - L['latch_gap'], OH - L['gap'] - L['floor_gap'], L['thick']
    x0, z0 = -OW / 2 + L['gap'], L['floor_gap']
    pn = SPEC['panel']
    p = [part('slab', (w, t, h), (x0 + w / 2, 0, z0), 'leaf')]
    pw = w - 2 * pn['inset']
    for side in (-1, 1):            # two raised panels per face, under and over the lock rail
        y = side * (t / 2 + pn['proud'] / 2 - 0.001)
        lo_h = pn['split'] - z0 - pn['inset'] - 0.05
        hi_z = pn['split'] + 0.08
        hi_h = z0 + h - pn['inset'] - hi_z
        p.append(part('panel_lo', (pw, pn['proud'] + 0.002, lo_h), (x0 + w / 2, y, z0 + pn['inset']), 'panel'))
        p.append(part('panel_hi', (pw, pn['proud'] + 0.002, hi_h), (x0 + w / 2, y, hi_z), 'panel'))
    hd = SPEC['handle']
    hx = x0 + w - hd['x_from_edge']
    for side in (-1, 1):            # a rose and a lever on each face
        y = side * (t / 2 + 0.008)
        p.append(part('rose', (0.05, 0.016, 0.16), (hx, y, hd['z'] - 0.08), 'metal'))
        p.append(part('lever', (0.13, 0.022, 0.022), (hx - 0.05, side * (t / 2 + hd['reach'] - 0.011), hd['z']), 'metal'))
        p.append(part('neck', (0.022, hd['reach'] - 0.01, 0.022), (hx, side * (t / 2 + (hd['reach'] - 0.01) / 2), hd['z']), 'metal'))
    obj = kit.union(p, 'Leaf')
    kit.bevel_wn(obj, SPEC['bevel'] * 0.6, creases=True)
    return obj, (x0, t / 2, z0), w, h


def far_levels(w, h):
    """LOD2: the frame unchamfered and the leaf as a slab; LOD3: one box for both. Palette UVs."""
    ow, d = OW + 2 * J + 2 * TW - 0.02, DP + 2 * TP
    u = frame(bevel=False)
    slab = part('slab', (w, L['thick'], h), (-OW / 2 + L['gap'] + w / 2, 0, L['floor_gap']), 'leaf')     # far: the leaf as a box
    pal.map_uvs(slab)
    block = part('block', (ow, d, OH + J + TW), (0, 0, 0), 'leaf')
    pal.map_uvs(block)
    return u, slab, block


A = parts.Assembly(K, 'Door', cls='large_prop', kind='door', lods=3)
with kit.step('door geometry'):
    fr = frame()
    lf, pivot, w, h = leaf()
    frame_far, leaf_far, block = far_levels(w, h)
cols = [((-OW / 2 - J, -DP / 2, 0), (-OW / 2, DP / 2, OH + J)), ((OW / 2, -DP / 2, 0), (OW / 2 + J, DP / 2, OH + J)),
        ((-OW / 2, -DP / 2, OH), (OW / 2, DP / 2, OH + J))]
A.shell('Frame', fr, colliders=cols, far=[None, frame_far, block])
# hinge on the left edge (-X), on the +Y face: it opens toward +Y and the leaf swings away from the jamb
A.hinge('Leaf', lf, pivot=pivot, axis='z', open=L['open'], towards=(0, 1, 0), duration=L['duration'], event_at=0.15,
        knuckle=L['knuckle'],
        colliders=[((pivot[0], -L['thick'] / 2, pivot[2]), (pivot[0] + w, L['thick'] / 2, pivot[2] + h))],
        far=[None, leaf_far], until=2)          # LOD3: the frame's one box stands for both
A.export(pal)
K.end()
