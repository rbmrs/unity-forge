"""Example build script (forge-models): a small stylised modular kit and two hard-surface props.

    python3 <forge>/tools/models.py build <game> Art/Scripts/depot_kit.py

Copy it to <game>/Art/Scripts/, change SPEC, run it again: every number comes from SPEC, nothing is fixed by hand
afterwards. Wall, floor and door frame share one palette material (no bake); crate and barrel get unique UVs and
baked maps. Every asset is one closed shell (kit.union), chamfered, with weighted normals. Pivots: walls and props at the centre of their base, floors at the centre of their walked surface.
"""
SPEC = {
    'kit': 'Depot',
    'grid': 1.0,                 # module lengths are multiples of this
    'wall': {'size': (2.0, 0.2, 3.0), 'plinth': 0.3, 'cap': 0.1, 'stripe_z': 2.55, 'stripe_h': 0.1, 'gap': 0.04},
    'floor': {'size': (2.0, 2.0, 0.2), 'tile': 0.03, 'gap': 0.04},
    'door': {'size': (2.0, 0.3, 3.0), 'opening': (1.0, 2.1), 'trim': 0.09},
    'crate': {'size': 0.9, 'beam': 0.09, 'px': 2048},           # px = the largest texture side allowed
    'barrel': {'radius': 0.3, 'height': 0.9, 'segments': 20, 'px': 2048},
    'bevel': 0.016,              # chamfer width on every hard edge
    # name: hex | (hex, metallic, smoothness[, emission]). Take the hexes from Docs/ArtStyle.md's palette.
    'paints': {
        'white': ('#f2f2f2', 0.0, 0.55), 'grey': ('#b9c2cc', 0.0, 0.45), 'dark': ('#3c4654', 0.0, 0.35),
        'orange': ('#f79e1b', 0.0, 0.6), 'blue': ('#2d9cdb', 0.0, 0.6), 'metal': ('#d6dbe1', 1.0, 0.72),
        'glow': ('#7ed6f0', 0.0, 0.6, 3.0),
    },
    'gradient': 0.10,            # each colour runs this much darker at the foot and lighter at the top
}

import model_kit as kit

K = kit.begin(SPEC)
pal = K.palette(SPEC['paints'], gradient=SPEC['gradient'])
B = SPEC['bevel']


def part(name, size, loc, paint, anchor='base'):
    return pal.paint(kit.box(name, size, loc, anchor), paint)


def wall():
    w = SPEC['wall']
    sx, sy, sz = w['size']
    core = sy - 0.04                                   # panels stand 2 cm proud on each side
    parts = [part('core', (sx, core, sz - w['plinth'] - w['cap']), (0, 0, w['plinth']), 'grey'),
             part('plinth', (sx, sy, w['plinth']), (0, 0, 0), 'dark'),
             part('cap', (sx, sy, w['cap']), (0, 0, sz - w['cap']), 'dark'),
             part('stripe', (sx, sy - 0.01, w['stripe_h']), (0, 0, w['stripe_z']), 'orange')]
    pw = sx / 2 - w['gap']
    z0, z1 = w['plinth'] + w['gap'], w['stripe_z'] - w['gap']
    for side in (-1, 1):
        for col in (-1, 1):
            parts.append(part('panel', (pw, 0.03, z1 - z0), (col * sx / 4, side * (sy / 2 - 0.015), z0), 'white'))
    obj = kit.union(parts, 'Wall')
    kit.bevel_wn(obj, B)
    pal.map_uvs(obj)
    K.export('Wall_2x3', obj, cls='modular', material=pal.side, lods=1, collider='box', uv='palette', size_m=w['size'])


def floor():
    f = SPEC['floor']
    sx, sy, sz = f['size']
    parts = [part('slab', (sx, sy, sz - f['tile']), (0, 0, -sz), 'dark')]
    t = sx / 2 - f['gap']
    for ix in (-1, 1):
        for iy in (-1, 1):
            paint = 'white' if ix * iy > 0 else 'grey'
            parts.append(part('tile', (t, t, f['tile'] + 0.01), (ix * sx / 4, iy * sy / 4, -f['tile'] - 0.01), paint))
    obj = kit.union(parts, 'Floor')
    kit.bevel_wn(obj, B * 0.6)
    pal.map_uvs(obj, height=(-1.0, 1.0))               # a floor is one height: no gradient across it
    K.export('Floor_2x2', obj, cls='modular', material=pal.side, lods=0, collider='box', pivot='top', uv='palette',
             size_m=f['size'])


def door_frame():
    d = SPEC['door']
    sx, sy, sz = d['size']
    ow, oh = d['opening']
    core = 0.16
    pier = (sx - ow) / 2
    tr = d['trim']
    parts = []
    for side in (-1, 1):
        x = side * (ow / 2 + pier / 2)
        parts.append(part('pier', (pier, 0.2, sz - 0.1), (x, 0, 0), 'white'))
        parts.append(part('plinth', (pier - tr, 0.22, 0.3), (side * (ow / 2 + tr + (pier - tr) / 2), 0, 0), 'dark'))
        parts.append(part('jamb', (tr, sy - 0.02, oh + tr), (side * (ow / 2 + tr / 2), 0, 0), 'dark'))
    parts.append(part('lintel', (ow, core, sz - oh - 0.1), (0, 0, oh), 'grey'))
    parts.append(part('head', (ow, sy - 0.02, tr), (0, 0, oh), 'dark'))
    parts.append(part('sign', (ow - 0.1, 0.2, 0.45), (0, 0, oh + tr + 0.08), 'orange'))
    parts.append(part('light', (ow - 0.3, sy, 0.035), (0, 0, oh + tr - 0.062), 'glow'))
    parts.append(part('cap', (sx, 0.2, 0.1), (0, 0, sz - 0.1), 'dark'))
    obj = kit.union(parts, 'DoorFrame')
    kit.bevel_wn(obj, B)
    pal.map_uvs(obj)
    x0 = ow / 2
    cols = kit.collider_boxes('DoorFrame', [((-sx / 2, -sy / 2, 0), (-x0, sy / 2, sz)), ((x0, -sy / 2, 0), (sx / 2, sy / 2, sz)),
                                             ((-x0, -sy / 2, oh), (x0, sy / 2, sz))])
    K.export('DoorFrame_2x3', obj, cls='modular', material=pal.side, lods=1, collider=cols, uv='palette', size_m=d['size'])


def crate():
    c = SPEC['crate']
    s, b = c['size'], c['beam']
    inner = s - 2 * b
    parts = [part('core', (s - 0.06, s - 0.06, s - 0.06), (0, 0, 0.03), 'grey')]
    for ix in (-1, 1):
        for iy in (-1, 1):
            parts.append(part('post', (b, b, s), (ix * (s - b) / 2, iy * (s - b) / 2, 0), 'dark'))
            for z in (0.012, s - 0.142):                # metal caps over the eight corners
                parts.append(part('cap', (0.13, 0.13, 0.13), (ix * (s - 0.114) / 2, iy * (s - 0.114) / 2, z - 0.012 * (1 if z < 0.1 else -1)), 'metal'))
        for z in (0, s - b):
            parts.append(part('beam_y', (b, inner, b), (ix * (s - b) / 2, 0, z), 'dark'))
            parts.append(part('beam_x', (inner, b, b), (0, ix * (s - b) / 2, z), 'dark'))
    p = inner - 0.1
    for side in (-1, 1):                                # raised panels: orange front and back, white left and right
        parts.append(part('panel_y', (p, 0.03, p), (0, side * (s / 2 - 0.04), b + 0.05), 'orange'))
        parts.append(part('panel_x', (0.03, p, p), (side * (s / 2 - 0.04), 0, b + 0.05), 'white'))
        parts.append(part('grip', (0.012, 0.3, 0.1), (side * (s / 2 - 0.022), 0, s * 0.56), 'dark'))
        parts.append(part('bar', (0.03, 0.22, 0.026), (side * (s / 2 - 0.016), 0, s * 0.56 + 0.037), 'metal'))
    parts.append(part('lid', (p, p, 0.03), (0, 0, s - 0.045), 'white'))
    parts.append(part('lid_mark', (p * 0.5, 0.11, 0.012), (0, 0, s - 0.018), 'blue'))
    obj = kit.union(parts, 'Crate')                    # one closed shell: no hidden faces eating texels
    for side in (-1, 1):                               # three vent slots cut into each orange panel
        for i in range(3):
            kit.cut(obj, pal.paint(kit.box('slot', (p * 0.62, 0.05, 0.028), (0, side * (s / 2 - 0.02), b + 0.14 + i * 0.07), anchor='base'), 'dark'))
    kit.bevel_wn(obj, B)
    side = pal.bake(obj, 'Crate', size=K.unique_px(obj, cap=c['px']))
    # the collapse stalls on a framed box: the far level is built from three parts and takes the kit palette
    far = kit.union([part('core', (s, s, s), (0, 0, 0), 'dark'),
                     part('py', (p, s + 0.004, p), (0, 0, b + 0.05), 'orange'),
                     part('px', (s + 0.004, p, p), (0, 0, b + 0.05), 'white')], 'CrateFar')
    kit.bevel_wn(far, 0)
    pal.map_uvs(far)
    K.export('Crate', obj, cls='medium_prop', material=side, lods=1, lod_objects=[far], collider='box', static=False,
             size_m=(s + 0.016, s + 0.016, s))          # the corner caps stand 8 mm proud


def barrel():
    b = SPEC['barrel']
    r, h, n = b['radius'], b['height'], b['segments']
    body = kit.lathe('body', [(0, 0.012), (r * 0.80, 0.012), (r * 0.88, 0), (r * 0.94, 0.04), (r, h * 0.3), (r, h * 0.7),
                              (r * 0.94, h - 0.04), (r * 0.9, h), (r * 0.82, h), (r * 0.80, h - 0.035), (0, h - 0.035)], n)
    pal.paint(body, 'blue')
    parts = [body]
    for z in (h * 0.3, h * 0.7):
        parts.append(pal.paint(kit.lathe('hoop', [(r - 0.004, z - 0.03), (r + 0.014, z - 0.022), (r + 0.014, z + 0.022), (r - 0.004, z + 0.03)], n), 'dark'))
    parts.append(pal.paint(kit.lathe('band', [(r - 0.004, h * 0.42), (r + 0.005, h * 0.425), (r + 0.005, h * 0.575), (r - 0.004, h * 0.58)], n), 'white'))
    parts.append(pal.paint(kit.lathe('lid', [(0, h - 0.04), (r * 0.74, h - 0.04), (r * 0.74, h - 0.025), (0, h - 0.025)], n), 'metal'))
    parts.append(pal.paint(kit.cylinder('bung', 0.035, 0.03, 12, (r * 0.45, 0, h - 0.03)), 'dark'))
    obj = kit.union(parts, 'Barrel')
    kit.bevel_wn(obj, B * 0.5, angle=40)
    side = pal.bake(obj, 'Barrel', size=K.unique_px(obj, cap=b['px']))
    K.export('Barrel', obj, cls='medium_prop', material=side, lods=2, collider='hull', static=False,
             size_m=(2 * r + 0.028, 2 * r + 0.028, h))


for build in (wall, floor, door_frame, crate, barrel):
    with kit.step(build.__name__):
        build()
K.end()
