"""A small house: exterior shell, a furnished interior, glazed windows, a lamp and one door that opens
(forge-models, moving parts).

    python3 <forge>/tools/models.py build <game> Art/Scripts/house.py

Shell (static, lightmapped): plinth, walls with a door and three window openings, gable roof, chimney, frames.
Interior (static, dropped at LOD1): floor boards, table, bench, shelf, bed, rug. Glass: the panes, dropped at LOD1,
where a closed far shell with painted windows takes over. Door: hinged on the left edge of its opening, opening
inward (+Y). Front faces -Y. Every number is in SPEC.
"""
SPEC = {
    'kit': 'Yard',
    'size': (4.0, 3.6),                # outer walls, x by y
    'wall': {'thick': 0.2, 'height': 2.7, 'plinth': 0.15},
    'roof': {'rise': 1.35, 'over': 0.3, 'thick': 0.12},
    'door': {'x': 0.65, 'size': (1.0, 2.1), 'thick': 0.045, 'gap': 0.003, 'floor_gap': 0.022, 'open': 90, 'duration': 1.0},
    'windows': [('front', -1.05, (1.0, 0.95)), ('left', 0.2, (1.0, 0.95)), ('right', 0.2, (1.0, 0.95))],
    'sill_z': 1.0,                     # window bottom above the floor
    'bevel': 0.01,
    'paints': {'wall': ('#f2f2f2', 0.0, 0.35), 'stone': ('#7f8792', 0.0, 0.25), 'roof': ('#e74c3c', 0.0, 0.4),
               'trim': ('#3c4654', 0.0, 0.4), 'door': ('#2d9cdb', 0.0, 0.5), 'wood': ('#ad7b40', 0.0, 0.35),
               'floor': ('#ad7b40', 0.0, 0.3), 'cloth': ('#7ed6a5', 0.0, 0.2), 'metal': ('#b8bec8', 1.0, 0.65),
               'pane': ('#3c4654', 0.0, 0.8), 'yellow': ('#ffd66b', 0.0, 0.4)},
    'gradient': 0.06,
}

import math
from mathutils import Matrix
import model_kit as kit
import model_parts as parts

K = kit.begin(SPEC)
pal = K.palette(SPEC['paints'], gradient=SPEC['gradient'], edge=0.12)     # thin trim: mostly chamfer, so a softer edge light
SX, SY = SPEC['size']
W = SPEC['wall']
WT, WH, PL = W['thick'], W['height'], W['plinth']
R = SPEC['roof']
DR = SPEC['door']
TOP = PL + WH


def part(name, size, loc, paint, anchor='base'):
    return pal.paint(kit.box(name, size, loc, anchor), paint)


def side_prism(name, profile_yz, width, paint, x=0.0):
    o = kit.prism(name, profile_yz, width)
    o.data.transform(Matrix.Translation((x, 0, 0)) @ Matrix.Rotation(math.radians(90), 4, 'Z'))
    return pal.paint(o, paint)


def window_box(where, at, size, pad=0.0, depth=None):
    """A box through the wall at a window: (centre, size) for the opening (pad grows it)."""
    w, h = size
    d = (depth or WT) + 0.2
    z = PL + SPEC['sill_z'] - pad
    if where == 'front':
        return (at, -SY / 2 + WT / 2, z), (w + 2 * pad, d, h + 2 * pad)
    x = (-1 if where == 'left' else 1) * (SX / 2 - WT / 2)       # left = -X here, seen from the front door
    return (x, at, z), (d, w + 2 * pad, h + 2 * pad)


def holes(dx, dw, dh):
    """Everything cut out of the walls in one cutter: the room, the door and the windows."""
    out = [part('hollow', (SX - 2 * WT, SY - 2 * WT, WH - 0.03), (0, 0, PL - 0.02), 'wall'),   # a flat ceiling
           # through the bottom of the walls: a 1 cm strip left under the door makes the inner face a ring, and a
           # ring triangulates with a triangle across the opening
           part('door_hole', (dw, WT + 0.3, dh + 0.04), (dx, -SY / 2 + WT / 2, PL - 0.04), 'wall')]
    for where, at, size in SPEC['windows']:
        (cx, cy, cz), (bx, by, bz) = window_box(where, at, size)
        out.append(part('win_hole', (bx, by, bz), (cx, cy, cz), 'wall'))
    return kit.union(out, 'Holes')


def walls(plaster):
    """Walls and gables as one solid (a box under a separate gable shares its end planes: an open union), the room,
    door and windows cut in one go; on the kit's tiling plaster."""
    hy = SY / 2 + R['over']
    dx, (dw, dh) = DR['x'], DR['size']
    w = side_prism('walls', [(-SY / 2, PL - 0.01), (SY / 2, PL - 0.01), (SY / 2, TOP), (0, TOP + R['rise'] * (SY / 2) / hy - 0.02),
                             (-SY / 2, TOP)], SX, 'wall')
    kit.cut(w, holes(dx, dw, dh))
    kit.bevel_wn(w, SPEC['bevel'], creases=True)
    kit.uv_box(w, plaster['metres'])
    return w


def roof(shingles):
    """A roof slab 14 cm thick with six stepped shingle courses on each slope, on the kit's tiling shingles."""
    hy = SY / 2 + R['over']
    width = SX + 2 * R['over'] * 0.6
    slab = side_prism('roof', [(-hy, TOP - 0.10), (-hy, TOP - 0.10 + R['thick']), (0, TOP + R['rise'] + R['thick']),
                               (hy, TOP - 0.10 + R['thick']), (hy, TOP - 0.10), (0, TOP + R['rise'])], width, 'roof')
    pieces = [slab]
    slope = math.atan2(R['rise'] + 0.10, hy)          # the slab's top face, ridge to eave
    length = math.hypot(hy, R['rise'] + 0.10)
    for s in (-1, 1):
        rows = parts.shingle_rows(pal, 'course', width - 0.02, length - 0.12, 6, thick=0.03, paint='roof')
        # built flat (y down the slope from the ridge); tilt it onto the slope and lay it on the slab
        m = Matrix.Translation((0, 0, TOP + R['rise'] + R['thick'] - 0.012)) @ Matrix.Rotation(-s * slope, 4, 'X')
        rows.data.transform(Matrix.Translation((0, 0.06, 0)))
        if s < 0:
            rows.data.transform(Matrix.Scale(-1, 4, (0, 1, 0)))
            rows.data.flip_normals()
        rows.data.transform(m)
        pieces.append(rows)
    for pc in pieces:                               # each piece chamfered on its own: the courses overlap the slab
        kit.bevel_wn(pc, 0.006, creases=True)
    o = kit.join(pieces, 'Roof')
    kit.uv_box(o, shingles['metres'])
    return o


def trim():
    """Everything that is not wall or roof: plinth, chimney, fascia and ridge, door and window frames with mullions,
    deep sills (a thin sill casts a jagged shadow), the lamp's back plate. On the asset's atlas."""
    hy = SY / 2 + R['over']
    width = SX + 2 * R['over'] * 0.6
    slope = math.atan2(R['rise'], hy)
    length = math.hypot(hy, R['rise'])
    p = [part('plinth', (SX + 0.08, SY + 0.08, PL), (0, 0, 0), 'stone'),
         part('chimney', (0.42, 0.42, 1.6), (1.15, 0.65, TOP + 0.4), 'stone'),
         part('chimney_cap', (0.52, 0.52, 0.08), (1.15, 0.65, TOP + 2.0), 'trim'),
         part('ridge', (width + 0.04, 0.16, 0.08), (0, 0, TOP + R['rise'] + R['thick'] - 0.03), 'trim')]
    for s in (-1, 1):                                # fascia boards under each eave, barge boards up each gable edge
        p.append(part('fascia', (width + 0.02, 0.04, 0.16), (0, s * (hy + 0.015), TOP - 0.16), 'trim'))
        for x in (-width / 2 - 0.015, width / 2 + 0.015):
            b = kit.box('barge', (0.04, length + 0.02, 0.14), (0, 0, 0), 'center')
            b.data.transform(Matrix.Translation((x, s * hy / 2, TOP - 0.10 + R['rise'] / 2 + 0.05)) @ Matrix.Rotation(-s * slope, 4, 'X'))
            p.append(pal.paint(b, 'trim'))
    dx, (dw, dh) = DR['x'], DR['size']
    p += [part('trim_l', (0.09, 0.05, dh + 0.09), (dx - dw / 2 - 0.05, -SY / 2 - 0.02, PL), 'trim'),     # 5 mm back from
          part('trim_r', (0.09, 0.05, dh + 0.09), (dx + dw / 2 + 0.05, -SY / 2 - 0.02, PL), 'trim'),     # the opening
          part('trim_t', (dw + 0.2, 0.06, 0.09), (dx, -SY / 2 - 0.025, PL + dh), 'trim'),
          part('step', (dw + 0.3, 0.32, 0.06), (dx, -SY / 2 - 0.16, 0.0), 'stone'),
          part('lamp_back', (0.16, 0.05, 0.16), (dx, -SY / 2 - 0.02, PL + dh + 0.2), 'trim')]
    mullions = []
    for where, at, size in SPEC['windows']:       # a frame 2 cm proud, a deep sill, a cross of mullions
        (cx, cy, cz), (bx, by, bz) = window_box(where, at, size, pad=0.07)
        (hx, hy_, hz), (wx, wy, wz) = window_box(where, at, size)
        front = where == 'front'
        sgn = -1 if where in ('front', 'left') else 1
        if front:
            p.append(part('wframe', (bx, 0.05, bz), (cx, -SY / 2, cz), 'trim'))
            p.append(part('sill', (bx + 0.12, 0.16, 0.08), (cx, -SY / 2 - 0.06, cz - 0.07), 'stone'))
            mullions.append(part('mull_v', (0.045, 0.05, wz), (hx, -SY / 2 + WT / 2, hz), 'trim'))
            mullions.append(part('mull_h', (wx, 0.05, 0.045), (hx, -SY / 2 + WT / 2, hz + wz * 0.55), 'trim'))
        else:
            x = sgn * SX / 2
            p.append(part('wframe', (0.05, by, bz), (x, cy, cz), 'trim'))
            p.append(part('sill', (0.16, by + 0.12, 0.08), (x + sgn * 0.06, cy, cz - 0.07), 'stone'))
            mullions.append(part('mull_v', (0.05, 0.045, wz), (sgn * (SX / 2 - WT / 2), hy_, hz), 'trim'))
            mullions.append(part('mull_h', (0.05, wy, 0.045), (sgn * (SX / 2 - WT / 2), hy_, hz + wz * 0.55), 'trim'))
    o = kit.union(p, 'Trim')
    # the openings through the frames (the room cutter would eat the plinth's top: windows and door only)
    cutters = [part('door_hole', (dw, WT + 0.3, dh), (dx, -SY / 2 + WT / 2, PL), 'trim')]
    for where, at, size in SPEC['windows']:
        (cx, cy, cz), (bx, by, bz) = window_box(where, at, size)
        cutters.append(part('win_hole', (bx, by, bz), (cx, cy, cz), 'trim'))
    kit.cut(o, kit.union(cutters, 'TrimHoles'))
    o = kit.union([o] + mullions, 'Trim')               # then the mullions, inside the openings
    kit.bevel_wn(o, SPEC['bevel'] * 0.8, creases=True)
    return o


def interior():
    x0, x1, y0, y1 = -SX / 2 + WT, SX / 2 - WT, -SY / 2 + WT, SY / 2 - WT
    f = PL + 0.015                                     # the boards' top: 1.5 cm over the door's sill
    p = [part('boards', (x1 - x0 - 0.01, y1 - y0 - 0.01, 0.035), (0, 0, PL - 0.02), 'floor'),
         part('rug', (1.6, 1.0, 0.012), (-0.8, 0.45, f), 'cloth')]
    # table and bench on the left, the bed along the back wall on the right: none in the door's sweep
    p += [part('table_top', (1.1, 0.7, 0.05), (-0.95, 0.35, f + 0.72), 'wood')]
    for lx in (-1.4, -0.5):
        for ly in (0.08, 0.62):
            p.append(part('leg', (0.06, 0.06, 0.72), (lx, ly, f), 'wood'))
    p += [part('bench', (1.0, 0.32, 0.06), (-0.95, -0.25, f + 0.42), 'wood'),
          part('bench_l', (0.06, 0.28, 0.42), (-1.38, -0.25, f), 'wood'),
          part('bench_r', (0.06, 0.28, 0.42), (-0.52, -0.25, f), 'wood'),
          part('bed', (0.95, 1.9, 0.38), (x1 - 0.5, y1 - 0.98, f), 'wood'),
          part('mattress', (0.85, 1.75, 0.14), (x1 - 0.5, y1 - 0.98, f + 0.38), 'wall'),
          part('blanket', (0.87, 1.0, 0.06), (x1 - 0.5, y1 - 1.38, f + 0.5), 'cloth'),
          part('pillow', (0.6, 0.3, 0.1), (x1 - 0.5, y1 - 0.25, f + 0.52), 'wall'),
          part('shelf', (1.1, 0.3, 0.04), (-0.95, y1 - 0.16, f + 1.6), 'wood'),
          part('shelf_lo', (1.1, 0.3, 0.04), (-0.95, y1 - 0.16, f + 1.2), 'wood')]
    for i, c in enumerate(('roof', 'door', 'yellow')):
        p.append(part('jar', (0.12, 0.12, 0.18), (-1.3 + i * 0.3, y1 - 0.16, f + 1.64), c))
    o = kit.join(p, 'Interior')
    kit.bevel_wn(o, 0.008)
    return o


def leaf():
    dx, (dw, dh) = DR['x'], DR['size']
    g, t = DR['gap'], DR['thick']
    w, h = dw - 2 * g, dh - g - DR['floor_gap']
    x0, z0, yc = dx - dw / 2 + g, PL + DR['floor_gap'], -SY / 2 + WT / 2
    p = [part('slab', (w, t, h), (x0 + w / 2, yc, z0), 'door')]
    for k in range(4):                                  # planks: shallow grooves on the outside
        p.append(part('batten', (w - 0.14, 0.01, 0.1), (x0 + w / 2, yc - t / 2 - 0.004, z0 + 0.25 + k * 0.5), 'door'))
    for s in (-1, 1):
        p.append(part('knob', (0.05, 0.05, 0.05), (x0 + w - 0.09, yc + s * (t / 2 + 0.025), PL + 1.0), 'metal'))
    o = kit.union(p, 'Leaf')
    kit.bevel_wn(o, 0.005, creases=True)
    pivot = (x0, yc + t / 2, z0)              # left edge, on the inside face: it swings into the room
    box = [((x0, yc - t / 2, z0), (x0 + w, yc + t / 2, z0 + h))]
    return o, pivot, box


def panes():
    p = []
    for where, at, size in SPEC['windows']:
        (cx, cy, cz), (bx, by, bz) = window_box(where, at, size)
        if where == 'front':
            p.append(kit.box('pane', (bx, 0.01, bz), (cx, cy, cz), 'base'))
        else:
            p.append(kit.box('pane', (0.01, by, bz), (cx, cy, cz), 'base'))
    return kit.join(p, 'Panes')


def lamp():
    return kit.box('lamp', (0.1, 0.06, 0.12), (DR['x'], -SY / 2 - 0.07, PL + DR['size'][1] + 0.22), 'base')


def far_shell(level):
    """The reduced levels, each a closed block per mass with the door and windows painted on (palette UVs):
    1 adds the plinth, sills, trims and lamp; 2 the door, windows and chimney; 3 walls, roof and a three-sided chimney."""
    hy = SY / 2 + R['over']
    p = [part('walls', (SX, SY, TOP), (0, 0, 0), 'wall'),
         side_prism('roof', [(-hy, TOP - 0.10), (0, TOP + R['rise'] + R['thick']), (hy, TOP - 0.10)], SX + 2 * R['over'] * 0.6, 'roof')]
    dx, (dw, dh) = DR['x'], DR['size']
    if level == 3:
        p.append(pal.paint(kit.cylinder('chimney', 0.26, 1.68, 3, (1.15, 0.65, TOP + 0.4)), 'stone'))
    else:
        p.append(part('chimney', (0.42, 0.42, 1.68), (1.15, 0.65, TOP + 0.4), 'stone'))
        for where, at, size in SPEC['windows']:
            (cx, cy, cz), (bx, by, bz) = window_box(where, at, size, depth=0.03)
            off = {'front': (0, -WT / 2, 0), 'left': (-WT / 2, 0, 0), 'right': (WT / 2, 0, 0)}[where]
            p.append(part('win', (bx if where == 'front' else 0.03, 0.03 if where == 'front' else by, bz),
                          (cx + off[0], cy + off[1], cz), 'pane'))
            if level == 1:
                sw = (bx + 0.1, 0.12, 0.05) if where == 'front' else (0.12, by + 0.1, 0.05)
                soff = {'front': (0, -WT / 2 - 0.05, 0), 'left': (-WT / 2 - 0.05, 0, 0), 'right': (WT / 2 + 0.05, 0, 0)}[where]
                p.append(part('sill', sw, (cx + soff[0], cy + soff[1], cz - 0.04), 'stone'))
    if level == 1:
        p += [part('plinth', (SX + 0.08, SY + 0.08, PL), (0, 0, 0), 'stone'),
              part('cap', (0.52, 0.52, 0.08), (1.15, 0.65, TOP + 2.0), 'trim'),
              part('trim', (dw + 0.18, 0.04, 0.08), (dx, -SY / 2 - 0.02, PL + dh), 'trim')]
    o = kit.join(p, f'ShellFar{level}')
    kit.bevel_wn(o, 0, flat=True)
    pal.map_uvs(o)
    return o


A = parts.Assembly(K, 'House', cls='large_prop', kind='building', lods=3)
with kit.step('house geometry'):
    plaster = parts.tiling_material(K, 'Plaster', 'plaster', [SPEC['paints']['wall'][0]], metres=2.0, seed=3)
    shingles = parts.tiling_material(K, 'Shingles', 'shingles', [SPEC['paints']['roof'][0]], metres=2.0, seed=5)
    far = [far_shell(1), far_shell(2), far_shell(3)]
    hy = SY / 2 + R['over']
    roof_hull = side_prism('roof_col', [(-hy, TOP - 0.10), (0, TOP + R['rise'] + R['thick']), (hy, TOP - 0.10)], SX + 2 * R['over'] * 0.6, 'roof')
    dx, (dw, dh) = DR['x'], DR['size']
    y0, y1 = -SY / 2, SY / 2
    cols = [((-SX / 2, y0, PL), (dx - dw / 2, y0 + WT, TOP)),                                            # front, left of the door
            ((dx + dw / 2, y0, PL), (SX / 2, y0 + WT, TOP)),                                             # front, right of it
            ((dx - dw / 2, y0, PL + dh), (dx + dw / 2, y0 + WT, TOP)),                                   # over the door
            ((-SX / 2, y1 - WT, PL), (SX / 2, y1, TOP)),                                                 # back
            ((-SX / 2, y0 + WT, PL), (-SX / 2 + WT, y1 - WT, TOP)),                                      # sides
            ((SX / 2 - WT, y0 + WT, PL), (SX / 2, y1 - WT, TOP)),
            ((-SX / 2 - 0.04, -SY / 2 - 0.04, 0), (SX / 2 + 0.04, SY / 2 + 0.04, PL)),                  # plinth and floor
            side_prism('gable_col', [(-SY / 2, TOP - 0.01), (SY / 2, TOP - 0.01), (0, TOP + R['rise'] * (SY / 2) / hy - 0.02)], SX, 'wall')]
    # the walls carry the far levels (a closed block with the roof and windows painted on); roof and trim drop at LOD1
    A.shell('Walls', walls(plaster), colliders=cols, far=far, material=plaster)
    A.shell('Roof', roof(shingles), colliders=[roof_hull], until=0, material=shingles)
    A.part('Trim', trim(), until=0)
    A.interior('Interior', interior())
    lf, pivot, box = leaf()
    slab = part('slab', (box[0][1][0] - box[0][0][0], box[0][1][1] - box[0][0][1], box[0][1][2] - box[0][0][2]),
                ((box[0][0][0] + box[0][1][0]) / 2, (box[0][0][1] + box[0][1][1]) / 2, box[0][0][2]), 'door')
    pal.map_uvs(slab)
    # the door stays its own renderer at every level: open at a distance, it stays open
    A.hinge('Door', lf, pivot=pivot, axis='z', open=DR['open'], towards=(0, 1, 0), duration=DR['duration'],
            event_at=0.1, colliders=box, far=[None, slab])
    A.glass('Windows', panes(), until=0)
    A.lights('Lamp', lamp(), until=2)
A.socket('Entrance', (DR['x'], -SY / 2 - 0.8, 0.0))
A.socket('Inside', (-0.4, 0.2, PL))
A.export(pal)
K.end()
