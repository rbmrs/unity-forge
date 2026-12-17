"""A small drivable buggy (forge-models, moving parts): open tub, roll cage, two doors hinged at their front edge,
a windscreen, headlights, two seats, a steering wheel and four wheels.

    python3 <forge>/tools/models.py build <game> Art/Scripts/buggy.py

Front faces -Y, left is +X. Wheels sit outboard of a narrow nose and tail, so the front ones can steer. The doors open
outward about a vertical axis on their front outer edge. Every number is in SPEC.
"""
SPEC = {
    'kit': 'Yard',
    'wheel': {'radius': 0.34, 'width': 0.26, 'track': 0.88, 'front': -1.05, 'rear': 1.0, 'segments': 20},
    'tub': {'half': 0.72, 'y0': -0.70, 'y1': 0.66, 'floor': (0.28, 0.42), 'top': 0.95, 'side': 0.06},
    'door': {'y0': -0.40, 'y1': 0.40, 'z0': 0.42, 'gap': 0.004, 'open': 70, 'duration': 0.6},
    'cage': {'r': 0.03, 'top': 1.52},
    'vehicle': {'mass': 700, 'motor_torque': 260, 'brake_torque': 1800, 'max_steer': 28, 'suspension': 0.2,
                'spring': 22000, 'damper': 2400, 'wheel_mass': 18, 'max_speed_kmh': 65},
    'bevel': 0.012,
    'paints': {'body': ('#f79e1b', 0.0, 0.55), 'white': ('#f2f2f2', 0.0, 0.5), 'dark': ('#3c4654', 0.0, 0.35),
               'tyre': ('#3c4654', 0.0, 0.2), 'metal': ('#b8bec8', 1.0, 0.6), 'seat': ('#e74c3c', 0.0, 0.3)},
    'gradient': 0.07,
}

import math
from mathutils import Matrix, Vector
import model_kit as kit
import model_parts as parts

K = kit.begin(SPEC)
pal = K.palette(SPEC['paints'], gradient=SPEC['gradient'])
WH, T, D, C = SPEC['wheel'], SPEC['tub'], SPEC['door'], SPEC['cage']
HX = T['half']


def part(name, size, loc, paint, anchor='base'):
    return pal.paint(kit.box(name, size, loc, anchor), paint)


def side_prism(name, profile_yz, width, paint):
    """A side profile [(y, z), ...] extruded across the car (x), centred on x = 0."""
    o = kit.prism(name, profile_yz, width)
    o.data.transform(Matrix.Rotation(math.radians(90), 4, 'Z'))
    return pal.paint(o, paint)


def tube(name, a, b, r, paint, segments=10):
    a, b = Vector(a), Vector(b)
    o = kit.cylinder(name, r, (b - a).length + r, segments, (0, 0, -r / 2))
    rot = Vector((0, 0, 1)).rotation_difference((b - a).normalized()).to_matrix().to_4x4()
    o.data.transform(Matrix.Translation(a) @ rot)
    return pal.paint(o, paint)


def body():
    fz0, fz1 = T['floor']
    # parts overlap rather than touch: two faces in one plane leave the boolean union open edges
    p = [part('floor', (2 * HX - 0.02, T['y1'] - T['y0'], fz1 - fz0), (0, (T['y0'] + T['y1']) / 2, fz0), 'dark'),
         side_prism('nose', [(T['y0'] + 0.05, 0.31), (-1.45, 0.31), (-1.58, 0.46), (-1.50, 0.64), (-0.95, 0.78), (T['y0'] + 0.05, 0.82)], 1.04, 'body'),
         side_prism('tail', [(T['y1'] - 0.05, 0.31), (1.40, 0.31), (1.50, 0.46), (1.46, 0.74), (T['y1'] - 0.05, 0.86)], 1.10, 'body'),
         part('bumper_f', (1.12, 0.10, 0.12), (0, -1.55, 0.295), 'dark'),
         part('bumper_r', (1.16, 0.10, 0.12), (0, 1.47, 0.295), 'dark'),
         part('dash', (2 * HX - 0.04, 0.08, 0.43), (0, T['y0'] + 0.05, fz1 - 0.03), 'dark'),
         part('back', (2 * HX - 0.04, 0.08, T['top'] - fz1 + 0.025), (0, T['y1'] - 0.05, fz1 - 0.03), 'body')]
    for s in (-1, 1):
        x = s * (HX - T['side'] / 2)
        p.append(part('front_q', (T['side'], D['y0'] - T['y0'] + 0.03, T['top'] - 0.30), (x, (T['y0'] - 0.03 + D['y0']) / 2, 0.30), 'body'))
        p.append(part('rear_q', (T['side'], T['y1'] - D['y1'] + 0.03, T['top'] - 0.30), (x, (T['y1'] + 0.03 + D['y1']) / 2, 0.30), 'body'))
    shell = kit.union(p, 'Body')
    kit.bevel_wn(shell, SPEC['bevel'], creases=False)
    cage = cage_tubes(10)
    for c in cage:
        kit.bevel_wn(c, 0.004, angle=40)
    return kit.join([shell] + cage, 'Body')


def cage_tubes(segments):
    """The roll cage and the windscreen frame: tubes, kept as separate shells."""
    r, top = C['r'], C['top']
    cage = []
    for s in (-1, 1):
        x = s * (HX - 0.07)
        cage += [tube('a', (x, T['y0'] + 0.08, 0.80), (s * 0.58, -0.32, top), r, 'dark', segments),
                 tube('b', (x, T['y1'] - 0.06, T['top']), (s * 0.60, 0.52, top), r, 'dark', segments),
                 tube('rail', (s * 0.58, -0.32, top), (s * 0.60, 0.52, top), r, 'dark', segments),
                 tube('brace', (s * 0.60, 0.52, top), (s * 0.48, 1.20, 0.82), r, 'dark', segments)]
    cage += [tube('cross_f', (-0.58, -0.32, top), (0.58, -0.32, top), r, 'dark', segments),
             tube('cross_r', (-0.60, 0.52, top), (0.60, 0.52, top), r, 'dark', segments)]
    return cage


def screen_box():
    """An opaque windscreen for the far levels, where the glass is gone."""
    a, b = Vector((0, T['y0'] + 0.10, 0.84)), Vector((0, -0.34, C['top'] - 0.04))
    g = kit.box('screen', (1.10, 0.03, (b - a).length), (0, 0, 0), 'base')
    rot = Vector((0, 0, 1)).rotation_difference((b - a).normalized()).to_matrix().to_4x4()
    g.data.transform(Matrix.Translation(a) @ rot)
    return pal.paint(g, 'white')


def door(side):
    g = D['gap']
    x = side * (HX - T['side'] / 2)
    w = D['y1'] - D['y0'] - 2 * g
    p = [part('panel', (T['side'], w, T['top'] - D['z0'] - g), (x, 0, D['z0'] + g), 'body'),
         part('stripe', (T['side'] + 0.006, w - 0.16, 0.07), (x, 0, 0.66), 'white'),     # 8 cm short of the hinge end
         part('grip', (0.03, 0.12, 0.03), (side * (HX + 0.012), D['y1'] - 0.12, 0.86), 'dark')]
    o = kit.union(p, 'Door')
    kit.bevel_wn(o, SPEC['bevel'] * 0.6)
    pivot = (side * HX, D['y0'] + g, D['z0'] + g)          # front edge, outer face, bottom: it swings outward
    box = [((x - T['side'] / 2, D['y0'] + g, D['z0'] + g), (x + T['side'] / 2, D['y1'] - g, T['top']))]
    return o, pivot, box


def wheel(name):
    r, w, n = WH['radius'], WH['width'], WH['segments']
    # the tread: three V grooves round the tyre (45-degree flanks: they catch light without a chamfer and stay
    # round for the run-out gate, unlike lugs)
    prof = [(r * 0.62, -w / 2), (r * 0.88, -w / 2), (r * 0.97, -w / 2 + 0.02), (r, -w / 2 + 0.05)]
    for zc in (-0.055, 0.0, 0.055):
        prof += [(r, zc - 0.012), (r - 0.012, zc), (r, zc + 0.012)]
    prof += [(r, w / 2 - 0.05), (r * 0.97, w / 2 - 0.02), (r * 0.88, w / 2), (r * 0.62, w / 2)]
    tyre = kit.lathe('tyre', prof, n)
    pal.paint(tyre, 'tyre')
    rim = kit.lathe('rim', [(0, -w / 2 + 0.03), (r * 0.64, -w / 2 + 0.03), (r * 0.64, w / 2 - 0.03), (0, w / 2 - 0.03)], n)
    pal.paint(rim, 'metal')
    hub = pal.paint(kit.cylinder('hub', r * 0.22, w - 0.03, 10, (0, 0, -(w - 0.03) / 2)), 'dark')
    o = kit.union([tyre, rim, hub], name)
    kit.bevel_wn(o, 0.006, angle=50)
    extra = []
    for i in range(5):                          # five wheel nuts round the hub, on the outer face
        a = 2 * math.pi * i / 5
        nut = kit.cylinder('nut', 0.014, 0.02, 6, (math.cos(a) * r * 0.32, math.sin(a) * r * 0.32, w / 2 - 0.03))
        extra.append(pal.paint(nut, 'dark'))
    o = kit.join([o] + extra, name)
    o.data.transform(Matrix.Rotation(math.radians(90), 4, 'Y'))       # the axle along X
    return o


def interior():
    """Two bucket seats (a cushion and a back, bolsters each side), the console and lever, a dashboard with two
    gauges. Seen only from close by: dropped at LOD1."""
    p = []
    for x in (0.32, -0.32):
        base = part('seat_base', (0.46, 0.46, 0.06), (x, 0.20, 0.42), 'dark')
        cushion = part('cushion', (0.40, 0.42, 0.08), (x, 0.19, 0.48), 'seat')
        back = side_prism('back', [(0.40, 0.52), (0.48, 0.52), (0.56, 1.06), (0.47, 1.08)], 0.40, 'seat')
        back.data.transform(Matrix.Translation((x, 0, 0)))
        shell = side_prism('shell', [(0.47, 0.44), (0.53, 0.44), (0.60, 1.10), (0.53, 1.11)], 0.46, 'dark')
        shell.data.transform(Matrix.Translation((x, 0, 0)))
        bols = [part('bolster', (0.05, 0.40, 0.12), (x + s * 0.205, 0.20, 0.48), 'seat') for s in (-1, 1)]
        for o in [base, cushion, back, shell] + bols:
            kit.bevel_wn(o, 0.02 if o.name.startswith(('cushion', 'bolster')) else 0.01)
        p += [base, cushion, back, shell] + bols
    p += [part('console', (0.18, 0.50, 0.10), (0, -0.05, 0.42), 'dark'),
          part('lever', (0.04, 0.04, 0.26), (0, -0.20, 0.42), 'metal'),
          part('knob', (0.06, 0.06, 0.05), (0, -0.20, 0.68), 'dark'),
          part('dash_top', (1.30, 0.22, 0.06), (0, T['y0'] + 0.17, 0.80), 'dark')]
    for gx in (0.24, 0.40):                     # two round gauges facing the driver
        g = kit.cylinder('gauge', 0.055, 0.03, 12, (0, 0, 0), axis='y')
        g.data.transform(Matrix.Translation((gx, T['y0'] + 0.1, 0.72)))
        p.append(pal.paint(g, 'white'))
        rim = kit.cylinder('bezel', 0.065, 0.02, 12, (0, 0, 0), axis='y')
        rim.data.transform(Matrix.Translation((gx, T['y0'] + 0.095, 0.72)))
        p.append(pal.paint(rim, 'metal'))
    for o in p[-7:]:
        if not o.name.startswith(('gauge', 'bezel')):
            kit.bevel_wn(o, 0.008)
    return kit.join(p, 'Interior')


def steering():
    centre = Vector((0.32, -0.42, 0.86))
    ring = kit.lathe('ring', [(0.15, -0.016), (0.19, -0.016), (0.19, 0.016), (0.15, 0.016)], 16)
    hubp = kit.cylinder('hub', 0.04, 0.05, 8, (0, 0, -0.025))
    spoke = kit.box('spoke', (0.32, 0.03, 0.02), (0, 0, 0), 'center')
    col = kit.cylinder('column', 0.022, 0.34, 8, (0, 0, -0.36))
    o = kit.join([pal.paint(ring, 'dark'), pal.paint(hubp, 'metal'), pal.paint(spoke, 'metal'), pal.paint(col, 'dark')], 'Steering')
    tilt = Matrix.Rotation(math.radians(-60), 4, 'X')                  # the column leans toward the driver
    o.data.transform(Matrix.Translation(centre) @ tilt)
    kit.bevel_wn(o, 0.004)
    return o, tuple(centre)


def windscreen():
    a, b = Vector((0, T['y0'] + 0.10, 0.84)), Vector((0, -0.34, C['top'] - 0.04))
    h = (b - a).length
    g = kit.box('glass', (1.08, 0.008, h), (0, 0, 0), 'base')
    rot = Vector((0, 0, 1)).rotation_difference((b - a).normalized()).to_matrix().to_4x4()
    g.data.transform(Matrix.Translation(a) @ rot)
    return g


def lights():
    p = []
    for x in (0.34, -0.34):
        l = kit.cylinder('lamp', 0.075, 0.04, 10, (0, 0, 0), axis='y')
        l.data.transform(Matrix.Translation((x, -1.555, 0.56)))
        p.append(l)
    return kit.join(p, 'Lights')


def far_body():
    """LOD2: the tub, nose and tail as plain shapes, the cage as four-sided tubes, an opaque screen. Palette UVs."""
    p = [part('tub', (2 * HX, T['y1'] - T['y0'], T['top'] - 0.30), (0, (T['y0'] + T['y1']) / 2, 0.30), 'body'),
         side_prism('nose', [(T['y0'], 0.30), (-1.60, 0.30), (-1.58, 0.62), (T['y0'], 0.82)], 1.12, 'body'),
         side_prism('tail', [(T['y1'], 0.30), (1.52, 0.30), (1.50, 0.74), (T['y1'], 0.86)], 1.16, 'body')]
    o = kit.union(p, 'BodyFar')
    o = kit.join([o, screen_box()] + cage_tubes(4), 'BodyFar')
    kit.bevel_wn(o, 0, flat=True)
    pal.map_uvs(o)
    return o


def far_body3():
    """LOD3: tub, nose and tail as plain blocks (each its own width, as seen from above), the screen and the cage's
    pillars, posts and rails as three-sided tubes."""
    p = [part('tub', (2 * HX, T['y1'] - T['y0'], T['top'] - 0.30), (0, (T['y0'] + T['y1']) / 2, 0.30), 'body'),
         side_prism('nose', [(T['y0'], 0.30), (-1.60, 0.30), (-1.58, 0.62), (T['y0'], 0.82)], 1.06, 'body'),
         side_prism('tail', [(T['y1'], 0.30), (1.52, 0.30), (1.50, 0.74), (T['y1'], 0.86)], 1.10, 'body'),
         screen_box()]
    p += [t for t in cage_tubes(3) if t.name.split('.')[0] in ('a', 'b', 'rail')]
    o = kit.join(p, 'BodyFar3')
    kit.bevel_wn(o, 0, flat=True)
    pal.map_uvs(o)
    return o


def far_wheel(name, segments, centre):
    o = kit.cylinder(name, WH['radius'], WH['width'], segments, (0, 0, -WH['width'] / 2))
    pal.paint(o, 'tyre')
    kit.bevel_wn(o, 0, flat=True)
    o.data.transform(Matrix.Translation(centre) @ Matrix.Rotation(math.radians(90), 4, 'Y'))
    pal.map_uvs(o)
    return o


V = SPEC['vehicle']
A = parts.Assembly(K, 'Buggy', cls='hero_prop', kind='vehicle', lods=3, vehicle=V)     # the focal object of a driving game
with kit.step('buggy geometry'):
    b = body()
    bf = far_body()
    bf3 = far_body3()
    fz0 = T['floor'][0]
    cols = [((-HX, T['y0'], fz0), (HX, T['y1'], D['z0'])),                     # tub floor up to the door sills
            ((-0.52, -1.58, 0.30), (0.52, T['y0'], 0.78)),                     # nose
            ((-0.55, T['y1'], 0.30), (0.55, 1.50, 0.80)),                      # tail
            ((HX - T['side'], T['y0'], D['z0']), (HX, D['y0'], T['top'])),     # front quarters
            ((-HX, T['y0'], D['z0']), (-HX + T['side'], D['y0'], T['top'])),
            ((HX - T['side'], D['y1'], D['z0']), (HX, T['y1'], T['top'])),     # rear quarters
            ((-HX, D['y1'], D['z0']), (-HX + T['side'], T['y1'], T['top'])),
            ((-0.62, -0.35, C['top'] - 0.04), (0.62, 0.55, C['top'] + 0.03))]   # the cage roof
    A.shell('Body', b, colliders=cols, far=[None, bf, bf3])
    for name, s in (('Door_FL', 1), ('Door_FR', -1)):
        o, pivot, box = door(s)
        A.hinge(name, o, pivot=pivot, axis='z', open=D['open'], towards=(s, 0, 0), duration=D['duration'],
                event_at=0.2, colliders=box, until=1)
    for name, x, y, steer in (('Wheel_FL', 1, WH['front'], True), ('Wheel_FR', -1, WH['front'], True),
                              ('Wheel_RL', 1, WH['rear'], False), ('Wheel_RR', -1, WH['rear'], False)):
        w = wheel(name)
        centre = (x * WH['track'], y, WH['radius'])
        w.data.transform(Matrix.Translation(centre))
        A.wheel(name, w, centre=centre, axis='x', steer=steer, drive=True)
        # every reduced level a true cylinder: a collapsed tyre goes out of round (gate M3 checks every level)
        A.parts[-1].far = [far_wheel(name + 'Far1', 14, centre), far_wheel(name + 'Far2', 10, centre), far_wheel(name + 'Far3', 8, centre)]
    A.interior('Interior', interior())
    st, centre = steering()
    A.part('SteeringWheel', st, pivot=centre, until=0)
    A.glass('Windscreen', windscreen(), until=1)        # LOD2 on: the far body has an opaque screen
    A.lights('Headlights', lights(), until=2)
A.socket('COM', (0, -0.05, 0.30))                 # between the axles, below the wheel centres, above the ground
A.socket('Seat_Driver', (0.32, 0.22, 0.54))
A.socket('Headlight_L', (0.34, -1.58, 0.56))
A.socket('Headlight_R', (-0.34, -1.58, 0.56))
A.socket('Exhaust', (0.30, 1.50, 0.40))
A.export(pal, lights=(parts.style_colour(K, 'lights'), 4.0))       # glass colour from the style too
K.end()
