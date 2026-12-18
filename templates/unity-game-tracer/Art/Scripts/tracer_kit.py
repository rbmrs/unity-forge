"""Tracer environment kit (forge-game "Tracer build", forge-models "Build"): a ground slab, a breakable target with a
glowing rim, (a platformer) a platform, and the signature set of the game's setting (model_sets: a boundary wall or
fence, a landmark, set pieces, ground dressing and a backdrop: brass and gears for steampunk, timber and rope for the
frontier ...), every colour taken from the game's own palette (Docs/ModelStyle.json). Without a set: a generic low
wall, a column and a landmark shape.

    python3 <forge>/tools/models.py build <game> Art/Scripts/tracer_kit.py

The tracer command wrote this copy and its SPEC. Change SPEC (sizes, shapes, which palette colour plays which role)
and run it again; never fix the output by hand. Each shape is a few chamfered parts on one palette texture, so the
whole kit builds in seconds with no bake. A game outgrows it: replace these pieces with its own kit scripts.
"""
SPEC = {
    'kit': 'Tracer',
    'grid': 0.1,                # modular sizes are multiples of this
    'ground': {'size': (8.0, 8.0, 0.2), 'surface': None},   # ('Surfaces', 'Concrete048'): a downloaded tiling material
    'wall': {'size': (4.0, 0.5, 1.2), 'cap': 0.12, 'post': 0.3},
    'column': {'size': 0.7, 'height': 2.6},
    'target': {'shape': 'drum', 'radius': 0.42, 'height': 1.15},   # drum | totem | crate | orb | urn
    'landmark': {'shape': 'beacon', 'height': 5.0},                  # beacon | obelisk | arch | monolith | tower
    'platform': None,           # a platformer: {'size': (3.0, 3.0, 0.8)}, a block reached by a jump
    # the setting's signature set (model_sets.SETS: steampunk, frontier, scifi, medieval, war, urban, nature); landmark
    # False keeps SPEC['landmark'] (a shape) instead of the set's own
    'set': None,                # {'name': 'steampunk', 'landmark': True}
    'bevel': 0.025,
    # role -> a palette hex, or 'auto' (picked from Docs/ModelStyle.json by lightness and colourfulness)
    'roles': {'base': 'auto', 'dark': 'auto', 'light': 'auto', 'accent': 'auto', 'accent2': 'auto'},
}

import colorsys
import model_kit as kit
import model_sets as sets

K = kit.begin(SPEC)
B = SPEC['bevel']


def rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def hexof(c):
    return '#' + ''.join('%02x' % int(round(max(0.0, min(1.0, v)) * 255)) for v in c)


def luma(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def clamp(c, lo=40 / 255.0, hi=232 / 255.0):
    """Paints inside the albedo range the gates hold (30..240 sRGB), with a margin for the palette's gradient."""
    h, l, s = colorsys.rgb_to_hls(*c)
    return colorsys.hls_to_rgb(h, min(max(l, lo + 0.02), hi - 0.04), s)


def roles(palette, given):
    cols = [rgb(h) for h in palette] or [rgb('#b9c2cc'), rgb('#3c4654'), rgb('#f2f2f2'), rgb('#e8553d'), rgb('#f2d15c')]
    chroma = lambda c: max(c) - min(c)
    by_luma = sorted(cols, key=luma)
    by_chroma = sorted(cols, key=chroma, reverse=True)
    accent = by_chroma[0]
    hue = colorsys.rgb_to_hsv(*accent)[0]
    rest = [c for c in by_chroma[1:] if min(abs(colorsys.rgb_to_hsv(*c)[0] - hue), 1 - abs(colorsys.rgb_to_hsv(*c)[0] - hue)) > 0.08]
    accent2 = (rest or by_chroma[1:] or [accent])[0]
    neutral = sorted(cols, key=lambda c: chroma(c) * 2 + abs(luma(c) - 0.55))
    auto = {'dark': by_luma[0], 'light': by_luma[-1], 'accent': accent, 'accent2': accent2,
            'base': next((c for c in neutral if c not in (by_luma[0], by_luma[-1])), neutral[0])}
    out = {}
    for k, v in auto.items():
        g = given.get(k, 'auto')
        out[k] = hexof(clamp(rgb(g) if g != 'auto' else v))
    return out


R = roles(K.style.get('palette') or [], SPEC['roles'])
SET = SPEC['set']
# a set's ground: its slab and tile tones (steampunk iron and brick, frontier earth and sand ...)
G = sets.ground_paints(K, SET['name']) if SET else (R['dark'], R['base'])
print('tracer kit roles: ' + ', '.join(f'{k} {v}' for k, v in R.items()) + (f"; set {SET['name']}" if SET else ''))
paints = {
    'base': (R['base'], 0.0, 0.35), 'dark': (R['dark'], 0.0, 0.3), 'light': (R['light'], 0.0, 0.45),
    'accent': (R['accent'], 0.0, 0.5), 'accent2': (R['accent2'], 0.0, 0.5),
    'glow': (R['accent2'], 0.0, 0.6, 2.5), 'gslab': (G[0], 0.0, 0.25), 'gtile': (G[1], 0.0, 0.3),
}
# the target's body, bands and glow: the set's own materials (copper and brass, wood and iron ...); without a set the
# palette's accent, dark and second accent
paints.update(sets.target_paints(K, SET['name']) if SET else
              {'tbody': paints['accent'], 'tband': paints['dark'], 'tglow': paints['glow']})
pal = K.palette(paints)


def part(name, size, loc, paint, anchor='base'):
    return pal.paint(kit.box(name, size, loc, anchor), paint)


def lods_for(obj, cls):
    """No LOD under 300 triangles; over it, as many as the class asks (gate G5)."""
    return 0 if kit.tri_count(obj) < 300 else {'medium_prop': 2, 'large_prop': 3}.get(cls, 1)


def finish(obj, width=B):
    kit.bevel_wn(obj, width)
    pal.map_uvs(obj)
    return obj


def ground():
    g = SPEC['ground']
    sx, sy, sz = g['size']
    if g['surface']:
        slab = kit.box('Ground', g['size'], (0, 0, -sz))
        # open ground: a chamfer so small its edge never reads as a seam between tiles
        kit.bevel_wn(slab, 0.004 if SET and SET['name'] in sets.OUTDOOR else 0.02)
        kit.uv_box(slab, metres=1.0)                 # UVs in metres: the material's tiling sets the real size
        surface = K.material_ref(*g['surface'])
        kit.single_material(slab, surface['name'][2:])
        K.export('Ground', slab, cls='modular', material=surface, lods=0, collider='box', pivot='top', uv='tiling',
                 size_m=g['size'])
        return
    # no downloaded surface: 2 x 2 palette panels in the tile tone, a dark seam between them (the set's seam width);
    # open ground is one slab in the tile tone with no seam at all (a floor grid reads as indoors)
    if SET and SET['name'] in sets.OUTDOOR:
        obj = part('Ground', (sx, sy, sz), (0, 0, -sz), 'gtile')
        finish(obj, 0.004)
    else:
        n = 2
        t = sx / n - (sets.SEAM.get(SET['name'], 0.08) if SET else 0.08)
        parts = [part('slab', (sx, sy, sz - 0.03), (0, 0, -sz), 'gslab')]
        for ix in range(n):
            for iy in range(n):
                x, y = (ix + 0.5) * sx / n - sx / 2, (iy + 0.5) * sy / n - sy / 2
                parts.append(part('tile', (t, t, 0.04), (x, y, -0.04), 'gtile'))
        obj = kit.union(parts, 'Ground')
        finish(obj, B * 0.5 if not SET else 0.006)
    K.export('Ground', obj, cls='modular', material=pal.side, lods=lods_for(obj, 'modular'), collider='box', pivot='top', uv='palette',
             size_m=g['size'])


def wall():
    w = SPEC['wall']
    sx, sy, sz = w['size']
    post, cap = w['post'], w['cap']
    run = sx - post                                       # between the two half posts
    parts = [part('core', (run, sy * 0.7, sz - cap - 0.05), (0, 0, 0), 'base'),
             part('cap', (run, sy * 0.85, cap), (0, 0, sz - cap - 0.05), 'dark'),
             part('stripe', (run, sy * 0.7 + 0.02, 0.08), (0, 0, sz * 0.4), 'accent')]
    for side in (-1, 1):                                  # half a post at each end: a run of walls reads as segments
        parts.append(part('post', (post / 2, sy, sz), (side * (sx - post / 2) / 2, 0, 0), 'dark'))
    obj = finish(kit.union(parts, 'Wall'))
    K.export('Wall', obj, cls='modular', material=pal.side, lods=1, collider='box', uv='palette', size_m=(sx, sy, sz))


def column():
    c = SPEC['column']
    s, h = c['size'], c['height']
    o = 0.01                                              # stacked parts overlap a little: no two faces in one plane
    parts = [part('plinth', (s, s, 0.3), (0, 0, 0), 'dark'),
             part('shaft', (s * 0.72, s * 0.72, h - 0.5 + 2 * o), (0, 0, 0.3 - o), 'base'),
             part('band', (s * 0.72 + 0.1, s * 0.72 + 0.1, 0.12), (0, 0, h * 0.62), 'accent'),   # stands 5 cm proud: more than the chamfer
             part('cap', (s, s, 0.2), (0, 0, h - 0.2), 'dark')]
    obj = finish(kit.union(parts, 'Column'))
    K.export('Column', obj, cls='modular', material=pal.side, lods=1, collider='box', uv='palette', size_m=(s, s, h))


def target():
    """The breakable target: a body and bands in the set's materials (tbody, tband) and a glowing rim (tglow, emissive)
    so it reads apart from the decor."""
    t = SPEC['target']
    r, h = t['radius'], t['height']
    shape = t['shape']
    collider = 'hull'
    if shape == 'totem':
        # a stack of rounded drums of different widths on a dark foot, a glowing band, a light cap
        prof = [(0, 0), (r, 0), (r, 0.12), (r * 0.8, 0.16), (r * 0.92, 0.3), (r * 0.92, h * 0.45), (r * 0.7, h * 0.5),
                (r * 0.82, h * 0.62), (r * 0.82, h * 0.82), (r * 0.55, h * 0.88), (r * 0.6, h * 0.96), (r * 0.3, h), (0, h)]
        parts = [pal.paint(kit.lathe('body', prof, 16), 'tbody'),
                 pal.paint(kit.lathe('foot', [(0, -0.001), (r + 0.02, -0.001), (r + 0.02, 0.13), (0, 0.13)], 16), 'tband'),
                 pal.paint(kit.lathe('rim', [(r * 0.7, h * 0.49), (r * 0.97, h * 0.5), (r * 0.97, h * 0.56), (r * 0.7, h * 0.57)], 16), 'tglow'),
                 pal.paint(kit.lathe('cap', [(0, h * 0.95), (r * 0.62, h * 0.95), (r * 0.4, h + 0.06), (0, h + 0.06)], 16), 'tband')]
    elif shape == 'crate':
        # a crate: an accent box, dark corner posts, a light lid, a glowing band round its middle
        w = r * 2
        parts = [part('core', (w - 0.06, w - 0.06, h - 0.06), (0, 0, 0.03), 'tbody'),
                 part('lid', (w - 0.16, w - 0.16, 0.05), (0, 0, h - 0.04), 'tbody'),
                 part('rim', (w + 0.08, w + 0.08, 0.08), (0, 0, h * 0.48), 'tglow')]   # 4 cm proud of the posts
        for ix in (-1, 1):
            for iy in (-1, 1):
                parts.append(part('post', (0.12, 0.12, h + 0.03), (ix * (w / 2 - 0.06), iy * (w / 2 - 0.06), 0), 'tband'))
        collider = 'box'
    elif shape == 'orb':
        # an orb on a pedestal: a dark stand, an accent sphere, a glowing ring at its equator
        import math
        R = r * 0.95
        c = h - R
        sphere = [(0, c - R)] + [(R * math.sin(math.pi * i / 10), c - R * math.cos(math.pi * i / 10)) for i in range(1, 10)] + [(0, c + R)]
        parts = [pal.paint(kit.lathe('stand', [(0, 0), (r * 0.8, 0), (r * 0.8, 0.1), (r * 0.35, 0.22), (r * 0.3, c - R * 0.7),
                                               (0, c - R * 0.7)], 16), 'tband'),
                 pal.paint(kit.lathe('orb', sphere, 16), 'tbody'),
                 pal.paint(kit.lathe('rim', [(R * 0.9, c - 0.035), (R + 0.04, c - 0.03), (R + 0.04, c + 0.03), (R * 0.9, c + 0.035)], 16), 'tglow')]
    elif shape == 'urn':
        # an urn: a dark foot, an accent belly, a light lip, a glowing ring at the shoulder
        prof = [(0, 0.1), (r * 0.5, 0.1), (r * 0.85, h * 0.3), (r, h * 0.5), (r * 0.9, h * 0.68), (r * 0.55, h * 0.82),
                (r * 0.5, h * 0.92), (0, h * 0.92)]
        parts = [pal.paint(kit.lathe('foot', [(0, 0), (r * 0.6, 0), (r * 0.6, 0.12), (0, 0.12)], 16), 'tband'),
                 pal.paint(kit.lathe('body', prof, 16), 'tbody'),
                 pal.paint(kit.lathe('rim', [(r * 0.8, h * 0.66), (r * 0.98, h * 0.67), (r * 0.98, h * 0.72), (r * 0.7, h * 0.73)], 16), 'tglow'),
                 pal.paint(kit.lathe('lip', [(0, h * 0.9), (r * 0.62, h * 0.9), (r * 0.62, h), (0, h)], 16), 'tband')]
    else:
        # a drum: dark hoops on an accent body, a glowing band between them, a light lid
        parts = [pal.paint(kit.lathe('body', [(0, 0), (r * 0.9, 0), (r, 0.08), (r, h - 0.08), (r * 0.9, h), (0, h)], 16), 'tbody')]
        for z in (h * 0.22, h * 0.72):
            parts.append(pal.paint(kit.lathe('hoop', [(r - 0.01, z - 0.05), (r + 0.03, z - 0.04), (r + 0.03, z + 0.04),
                                                      (r - 0.01, z + 0.05)], 16), 'tband'))
        z = h * 0.47
        parts.append(pal.paint(kit.lathe('rim', [(r * 0.8, z - 0.04), (r + 0.035, z - 0.03), (r + 0.035, z + 0.03),
                                                 (r * 0.8, z + 0.04)], 16), 'tglow'))
        parts.append(pal.paint(kit.lathe('lid', [(0, h - 0.02), (r * 0.7, h - 0.02), (r * 0.7, h + 0.03), (0, h + 0.03)], 16), 'tband'))
    obj = kit.union(parts, 'Target')
    kit.bevel_wn(obj, B * 0.5, angle=40)
    pal.map_uvs(obj)
    lo, hi = kit.bounds(obj)
    K.export('Target', obj, cls='medium_prop', material=pal.side, lods=lods_for(obj, 'medium_prop'), collider=collider,
             static=False, uv='palette', size_m=tuple(round(hi[i] - lo[i], 4) for i in range(3)))


def landmark():
    m = SPEC['landmark']
    h = m['height']
    shape = m['shape']
    collider = 'hull'
    if shape == 'obelisk':
        parts = [part('step1', (2.4, 2.4, 0.3), (0, 0, 0), 'dark'),
                 part('step2', (1.8, 1.8, 0.3), (0, 0, 0.3), 'base'),
                 pal.paint(kit.cylinder('shaft', 0.75, h - 1.1, 4, (0, 0, 0.6), radius_top=0.42), 'light'),
                 pal.paint(kit.cylinder('tip', 0.42, 0.5, 4, (0, 0, h - 0.5), radius_top=0.02), 'accent')]
        obj = kit.union(parts, 'Landmark')
        kit.bevel_wn(obj, B)
    elif shape == 'arch':
        # a gate: two piers on dark plinths, a lintel, a glowing strip under it (walk through it)
        span, pier, depth = 2.6, 0.9, 0.9
        x = span / 2 + pier / 2
        parts = []
        for side in (-1, 1):
            parts += [part('plinth', (pier + 0.2, depth + 0.2, 0.4), (side * x, 0, 0), 'accent'),
                      part('pier', (pier, depth, h - 1.0), (side * x, 0, 0.39), 'base')]
        parts += [part('lintel', (span + 2 * pier + 0.4, depth + 0.2, 0.7), (0, 0, h - 0.7), 'dark'),
                  part('strip', (span - 0.4, 0.3, 0.1), (0, 0, h - 0.76), 'glow')]
        obj = kit.union(parts, 'Landmark')
        kit.bevel_wn(obj, B)
        lo, hi = kit.bounds(obj)
        o = span / 2
        collider = kit.collider_boxes('Landmark', [((lo[0], lo[1], 0), (-o, hi[1], hi[2])), ((o, lo[1], 0), (hi[0], hi[1], hi[2])),
                                                   ((-o, lo[1], h - 0.8), (o, hi[1], hi[2]))])
        
    elif shape == 'monolith':
        # a dark slab on a stepped base, a glowing seam down its face, an accent cap
        parts = [part('base', (2.6, 1.8, 0.3), (0, 0, 0), 'base'),
                 part('step', (2.0, 1.2, 0.3), (0, 0, 0.29), 'dark'),
                 part('slab', (1.4, 0.6, h - 0.8), (0, 0, 0.58), 'dark'),
                 part('seam', (0.12, 0.68, h - 1.6), (0, 0, 0.95), 'glow'),
                 part('cap', (1.5, 0.7, 0.25), (0, 0, h - 0.24), 'accent')]
        obj = kit.union(parts, 'Landmark')
        kit.bevel_wn(obj, B)
        collider = 'box'
    elif shape == 'tower':
        # stacked square tiers, a glowing lamp house, a dark roof
        parts = [pal.paint(kit.cylinder('tier1', 1.5, 1.2, 4, (0, 0, 0), radius_top=1.3), 'dark'),
                 pal.paint(kit.cylinder('tier2', 1.1, h * 0.45, 4, (0, 0, 1.18), radius_top=0.85), 'base'),
                 pal.paint(kit.cylinder('ledge', 1.05, 0.2, 4, (0, 0, 1.16 + h * 0.45)), 'accent'),
                 pal.paint(kit.cylinder('lamp', 0.75, 0.6, 4, (0, 0, 1.34 + h * 0.45)), 'glow'),
                 pal.paint(kit.cylinder('roof', 1.0, h - 1.9 - h * 0.45, 4, (0, 0, 1.9 + h * 0.45), radius_top=0.35), 'dark')]
        obj = kit.union(parts, 'Landmark')
        kit.bevel_wn(obj, B)
    else:
        # a beacon: a stepped plinth, a tapered column, a glowing ring under a cap. Lathes with rings every half metre
        # or so, so no single smooth face is large (gate G7)
        n = 24
        top = h - 1.1
        col = [(0.55 - 0.15 * (z - 0.6) / (top - 0.6), z) for z in [0.6 + (top - 0.6) * i / 6 for i in range(7)]]
        parts = [pal.paint(kit.lathe('plinth', [(0, 0), (1.5, 0), (1.5, 0.18), (1.5, 0.36), (0, 0.36)], n), 'dark'),
                 pal.paint(kit.lathe('step', [(0, 0.34), (1.15, 0.34), (1.15, 0.65), (0, 0.65)], n), 'base'),
                 pal.paint(kit.lathe('column', [(0, 0.6)] + col + [(0, top)], n), 'light'),
                 pal.paint(kit.lathe('ring', [(0, top - 0.02), (0.62, top - 0.02), (0.62, top + 0.22), (0, top + 0.22)], n), 'glow'),
                 pal.paint(kit.lathe('cap', [(0, top + 0.2), (0.74, top + 0.2), (0.74, top + 0.3), (0.5, top + 0.47), (0, top + 0.47)], n), 'accent'),
                 pal.paint(kit.lathe('tip', [(0, top + 0.45), (0.32, top + 0.45), (0.2, top + 0.75), (0.05, h), (0, h)], n), 'dark')]
        obj = kit.union(parts, 'Landmark')
        kit.bevel_wn(obj, B, angle=40)
    pal.map_uvs(obj)
    lo, hi = kit.bounds(obj)
    K.export('Landmark', obj, cls='large_prop', material=pal.side, lods=lods_for(obj, 'large_prop'), collider=collider,
             uv='palette', size_m=tuple(round(hi[i] - lo[i], 4) for i in range(3)))


def platform():
    """A platformer's raised block: too high to step on (a jump), a light top, an accent band, a dark foot."""
    p = SPEC['platform']
    sx, sy, sz = p['size']
    core, top = ('gslab', 'gtile') if SET else ('base', 'light')        # a set's platform in its ground tones
    parts = [part('foot', (sx, sy, 0.15), (0, 0, 0), 'dark'),
             part('core', (sx - 0.1, sy - 0.1, sz - 0.2), (0, 0, 0.14), core),
             part('band', (sx, sy, 0.1), (0, 0, sz * 0.45), 'accent'),
             part('top', (sx, sy, 0.08), (0, 0, sz - 0.08), top)]
    obj = finish(kit.union(parts, 'Platform'))
    K.export('Platform', obj, cls='modular', material=pal.side, lods=lods_for(obj, 'modular'), collider='box', uv='palette',
             size_m=(sx, sy, sz))


if SET:
    # the set brings the wall, the landmark (unless SET['landmark'] is False), set pieces, patches and a backdrop
    steps = (ground, target) + (() if SET['landmark'] else (landmark,)) + ((platform,) if SPEC['platform'] else ())
else:
    steps = (ground, wall, column, target, landmark) + ((platform,) if SPEC['platform'] else ())
for build in steps:
    with kit.step(build.__name__):
        build()
if SET:
    with kit.step('set ' + SET['name']):
        sets.build(K, SET['name'], landmark=SET['landmark'])
K.end()
