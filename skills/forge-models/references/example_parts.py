"""A wooden chest with a hinged lid (forge-models, moving parts).

    python3 <forge>/tools/models.py build <game> Art/Scripts/chest.py

Base: a hollow box with metal bands (loot goes inside: walls and floor have their own colliders). Lid: an arched
top on a hinge along the back edge (X axis), opening 105 degrees backwards. Every number is in SPEC.
"""
SPEC = {
    'kit': 'Yard',
    'size': (0.9, 0.55, 0.42),         # base width (x), depth (y), height (z)
    'wall': 0.035,                     # base wall and floor thickness
    'lid': {'rise': 0.15, 'rim': 0.04, 'gap': 0.002, 'open': 105, 'duration': 0.7},
    'band': {'width': 0.05, 'proud': 0.008, 'x': 0.3},
    'bevel': 0.008,
    'paints': {'wood': ('#ad7b40', 0.0, 0.35), 'wood_dark': ('#7a5530', 0.0, 0.3), 'metal': ('#b8bec8', 1.0, 0.6),
               'gold': ('#ffd66b', 1.0, 0.7), 'dark': ('#3c4654', 0.0, 0.3)},
    'gradient': 0.08,
}

import math
import bpy
import model_kit as kit
import model_parts as parts

K = kit.begin(SPEC)
pal = K.palette(SPEC['paints'], gradient=SPEC['gradient'])
W, D, H = SPEC['size']
T = SPEC['wall']
L = SPEC['lid']
B = SPEC['band']


def part(name, size, loc, paint, anchor='base'):
    return pal.paint(kit.box(name, size, loc, anchor), paint)


def arch(name, width, depth, rise, rim, z0, segments=20, y0=None, y1=None):
    """The lid's cross-section (an arc over a straight rim) in YZ, extruded along X."""
    ya, yb = (-depth / 2 if y0 is None else y0), (depth / 2 if y1 is None else y1)
    half = (yb - ya) / 2
    mid = (ya + yb) / 2
    prof = [(ya, z0), (yb, z0), (yb, z0 + rim)]
    for i in range(1, segments):
        a = math.pi * i / segments
        prof.append((mid + half * math.cos(a), z0 + rim + rise * math.sin(a)))
    prof.append((ya, z0 + rim))
    o = kit.prism(name, prof, width)                            # prism: profile in XZ, depth along Y
    o.rotation_euler = (0, 0, math.radians(90))                 # x -> y: the arc now runs front to back
    kit.apply_transforms(o)
    return o


def base():
    shell = part('shell', (W, D, H), (0, 0, 0), 'wood')
    # plank seams: shallow grooves round the outside, then the hollow (all in one cutter)
    cuts = [part('hollow', (W - 2 * T, D - 2 * T, H), (0, 0, T), 'wood')]      # inside: the same wood, darkened by the AO
    for z in (0.21,):
        cuts.append(part('seam', (W + 0.02, D + 0.02, 0.008), (0, 0, z), 'wood_dark'))
    hole = kit.union(cuts, 'Cuts')
    kit.cut(shell, hole)
    parts_ = [shell]
    for x in (-B['x'], B['x']):          # bands round front, bottom and sides, 3 cm short of the top at the back
        parts_.append(part('band', (B['width'], D + 2 * B['proud'], H - 0.03), (x, 0, 0), 'metal'))
    parts_.append(part('foot', (W + 2 * B['proud'], D + 2 * B['proud'], 0.04), (0, 0, 0), 'dark'))
    parts_.append(part('lock', (0.1, 0.012, 0.09), (0, -D / 2 - 0.006, H - 0.1), 'gold'))
    parts_.append(part('keyhole', (0.016, 0.004, 0.03), (0, -D / 2 - 0.013, H - 0.075), 'dark'))
    obj = kit.union(parts_, 'Base')
    kit.bevel_wn(obj, SPEC['bevel'], creases=True)      # the hollow's inner corners too: they shade as fillets
    rivets = [parts.rivet_row(pal, 'rivets', (x, -D / 2 - B['proud'], 0.07), (x, -D / 2 - B['proud'], H - 0.07), 3, normal='-y')
              for x in (-B['x'], B['x'])]
    return kit.join([obj] + rivets, 'Base')


def lid():
    z0 = H + L['gap']
    body = pal.paint(arch('lid', W, D, L['rise'], L['rim'], z0), 'wood')
    parts_ = [body]
    for x in (-B['x'], B['x']):          # bands proud on the front and the top, flush with the back (the hinge side)
        parts_.append(pal.paint(arch('lband', B['width'], D + B['proud'], L['rise'] + B['proud'], L['rim'], z0,
                                     y0=-D / 2 - B['proud'], y1=D / 2), 'metal'))
        parts_[-1].location.x = x
        kit.apply_transforms(parts_[-1])
    parts_.append(part('hasp', (0.06, 0.012, 0.07), (0, -D / 2 - 0.006, z0 - 0.0), 'gold'))
    obj = kit.union(parts_, 'Lid')
    kit.bevel_wn(obj, SPEC['bevel'])
    rivets = [parts.rivet_row(pal, 'rivets', (x, -D / 2 - B['proud'], z0 + 0.012), (x, -D / 2 - B['proud'], z0 + L['rim'] - 0.008), 2, normal='-y')
              for x in (-B['x'], B['x'])]
    return kit.join([obj] + rivets, 'Lid')


A = parts.Assembly(K, 'Chest', cls='medium_prop', kind='prop', static=False, lods=2)
with kit.step('chest geometry'):
    b = base()
    l = lid()
# walls and floor of the base as separate boxes: loot can lie inside
cols = [((-W / 2, -D / 2, 0), (W / 2, D / 2, T)),
        ((-W / 2, -D / 2, 0), (-W / 2 + T, D / 2, H)), ((W / 2 - T, -D / 2, 0), (W / 2, D / 2, H)),
        ((-W / 2, -D / 2, 0), (W / 2, -D / 2 + T, H)), ((-W / 2, D / 2 - T, 0), (W / 2, D / 2, H))]
A.shell('Base', b, colliders=cols)
A.hinge('Lid', l, pivot=(0, D / 2, H + L['gap']), axis='x', open=L['open'], towards=(0, 1, 0), duration=L['duration'],
        event_at=0.6, colliders=[((-W / 2, -D / 2, H + L['gap']), (W / 2, D / 2, H + L['gap'] + L['rim'] + L['rise']))])
A.socket('Loot', (0, 0, T + 0.02))
A.export(pal, ao=0.18)                  # the hollow is a third of the surface: a light hand with the AO
K.end()
