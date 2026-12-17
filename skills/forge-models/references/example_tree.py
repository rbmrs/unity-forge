"""A stylised broadleaf tree for terrain painting (forge-models, trees).

    python3 <forge>/tools/models.py build <game> Art/Scripts/tree.py

Bark: a flared, bent trunk with seven primary branches and two side branches each, on a tiling bark texture.
Leaves: clusters of crossed cards on a cutout leaf atlas (alpha clip, two-sided, coverage-preserving mips), at every
branch tip and over the crown. Both materials use the Forge/TreeWind shader, driven by vertex colours baked here
(R sway by height and reach, G leaf flutter, B a phase per cluster). LOD1 and LOD2 keep the clusters and drop cards;
LOD3 is a cross billboard rendered from LOD0 (on a phone: an opaque crown instead). The origin is the trunk's base,
sunk 15 cm so it sits on slopes. Every number is in SPEC; leaf colours come from the style (parts.style_colour).
"""
SPEC = {
    'kit': 'Nature',
    'height': 5.4,
    'sink': 0.15,
    'trunk': {'r0': 0.22, 'r1': 0.08, 'top': 3.1, 'bend': 0.16, 'segments': 12, 'rings': 8},
    'branches': {'count': 7, 'z0': 1.7, 'z1': 3.0, 'reach': (1.1, 1.5), 'rise': 0.8, 'r': 0.07, 'side': 2},
    'crown': {'centre': (0.15, 0.0, 3.85), 'radius': (1.65, 1.55, 1.3), 'clusters': 44, 'card': 1.0},
    # per reduced level: crossed cards per cluster, a flat card too, lean, card scale, trunk segments, branch segments
    # LOD1 keeps every card and thins the bark; LOD2 is the cross billboard over a plain trunk and limbs; LOD3 the
    # billboard alone (on a phone: an opaque crown)
    'lods': [(3, True, 0.0, 1.0, 6, 3)],
    'bark': {'metres': 1.0, 'colours': ['#ad7b40']},          # the palette's wood: the pattern adds its own light and dark
    'leaf_px': 1024,                 # a phone imports it at half (max_px_mobile): the leaf atlas cap
    'seed': 11,
}

import math, random
import bpy
import numpy as np
from mathutils import Matrix, Vector
import model_kit as kit
import model_parts as parts

K = kit.begin(SPEC)
H, S = SPEC['height'], SPEC['sink']
TR, BR, CR = SPEC['trunk'], SPEC['branches'], SPEC['crown']
rng = random.Random(SPEC['seed'])
WIND = {'shader': 'Forge/TreeWind', 'wind': True}


def bend_x(z):
    return TR['bend'] * (max(0.0, z) / TR['top']) ** 2


def trunk(segments, rings):
    prof = [(TR['r0'] * 1.45, -S), (TR['r0'] * 1.2, 0.15), (TR['r0'] * 1.05, 0.45)]
    for i in range(1, rings + 1):
        t = i / rings
        prof.append((TR['r0'] + (TR['r1'] - TR['r0']) * t, 0.45 + (TR['top'] - 0.45) * t))
    prof.append((0.0, TR['top'] + 0.08))
    o = kit.lathe('trunk', prof, segments)
    parts.uv_cylinder(o, SPEC['bark']['metres'])
    for v in o.data.vertices:
        v.co.x += bend_x(v.co.z)
    o.data.update()
    return o


def limb(a, b, r0, r1, segments):
    a, b = Vector(a), Vector(b)
    o = kit.cylinder('limb', r0, (b - a).length, segments, (0, 0, 0), radius_top=r1)
    parts.uv_cylinder(o, SPEC['bark']['metres'])
    rot = Vector((0, 0, 1)).rotation_difference((b - a).normalized()).to_matrix().to_4x4()
    o.data.transform(Matrix.Translation(a) @ rot)
    return o


# the branch structure, fixed once: every level draws from it
LIMBS, TIPS = [], []
for i in range(BR['count']):
    z = BR['z0'] + (BR['z1'] - BR['z0']) * i / (BR['count'] - 1)
    ang = i * 2.39996 + 0.4
    reach = rng.uniform(*BR['reach'])
    root = Vector((bend_x(z), 0.0, z))
    tip = root + Vector((math.cos(ang) * reach, math.sin(ang) * reach, BR['rise'] * (0.8 + 0.4 * rng.random())))
    LIMBS.append((tuple(root), tuple(tip), BR['r'], BR['r'] * 0.35, 1))
    TIPS.append(tip)
    for k in range(BR['side']):              # side branches part-way along, swinging off either side
        f = 0.45 + 0.25 * k
        base = root.lerp(tip, f)
        side = ang + (0.9 if k % 2 else -0.9)
        end = base + Vector((math.cos(side) * reach * 0.45, math.sin(side) * reach * 0.45, 0.45))
        LIMBS.append((tuple(base), tuple(end), BR['r'] * 0.5, BR['r'] * 0.2, 2))
        TIPS.append(end)


def crown_clusters():
    c, r = Vector(CR['centre']), CR['radius']
    out = [(t.x, t.y, t.z + 0.12, 1.0) for t in TIPS]
    m = CR['clusters'] - len(out)
    golden = math.pi * (3 - math.sqrt(5))
    for i in range(m):
        y = 1 - 2 * (i + 0.5) / m
        rad = math.sqrt(1 - y * y) * (0.7 + 0.2 * rng.random())
        th = golden * i
        p = Vector((math.cos(th) * rad * r[0], math.sin(th) * rad * r[1], y * r[2] * 0.85))
        out.append((c.x + p.x, c.y + p.y, c.z + p.z, 0.9 + 0.2 * rng.random()))
    return out


CROWN = crown_clusters()


def bark_mesh(segments, limb_segments, name, bark_side):
    pieces = [trunk(segments, TR['rings'] if segments >= 10 else 3)]
    for a, b, r0, r1, order in LIMBS:
        if limb_segments >= 4 or order == 1:
            pieces.append(limb(a, b, r0, r1, max(3, limb_segments if order == 1 else limb_segments - 1)))
    o = kit.join(pieces, name + '_bark')
    o.data.shade_smooth()
    kit.single_material(o, bark_side['name'][2:])
    parts.wind_colours(o, H, flutter=0.0, phase=0.0)
    return o


def leaves_mesh(cards, flat, scale, name, leaves_side, lean=0.0):
    cl = [(x, y, z, s * scale) for x, y, z, s in CROWN]
    o, phase = parts.leaf_cards(name + '_leaves', cl, cells=2, seed=SPEC['seed'], cards=cards, size=CR['card'], flat=flat, lean=lean)
    kit.single_material(o, leaves_side['name'][2:])
    parts.wind_colours(o, H, flutter=1.0, phase=phase)
    return o


with kit.step('tree'):
    bark_side = parts.tiling_material(K, 'Bark', 'bark', SPEC['bark']['colours'], metres=SPEC['bark']['metres'],
                                      props=dict(WIND))
    leaves = parts.leaf_atlas(K, 'Leaves', parts.style_colour(K, 'leaves'), size=SPEC['leaf_px'], cells=2,
                              seed=SPEC['seed'])
    lod0 = kit.join([bark_mesh(TR['segments'], 6, 'Tree', bark_side), leaves_mesh(3, True, 1.0, 'Tree', leaves)], 'Tree')
    reduced = [kit.join([bark_mesh(seg, lseg, f'TreeLod{i + 1}', bark_side), leaves_mesh(c, f, sc, f'TreeLod{i + 1}', leaves, ln)], f'TreeLod{i + 1}')
               for i, (c, f, ln, sc, seg, lseg) in enumerate(SPEC['lods'])]
    # LOD2: the cross billboard over a plain trunk and limbs; LOD3: the billboard alone, or on a phone an opaque crown
    # (alpha-tested cards cost overdraw there, and far trees are the many)
    mats = {lod0.data.materials[0].name: (bark_side, K.out), lod0.data.materials[1].name: (leaves, K.out)}
    far, _ = parts.impostor(K, 'TreeFar', lod0, mats, px=512, props=dict(WIND))
    parts.wind_colours(far, H, flutter=0.0, phase=0.0)
    far2 = kit.join([bark_mesh(5, 3, 'TreeLod2', bark_side), kit.duplicate(far, 'TreeLod2_cards')], 'TreeLod2')
    if K.platform == 'mobile':
        canopy = K.palette({'crown': (parts.style_colour(K, 'leaves')[1], 0.0, 0.2), 'trunk': (SPEC['bark']['colours'][0], 0.0, 0.2)},
                           name='Canopy', props=dict(WIND))
        # the crown's envelope: a hull round every cluster's leaves (a card reaches about 0.35 of its size)
        import bmesh
        bm = bmesh.new()
        for x, y, z, sc in CROWN:
            r = 0.35 * CR['card'] * sc
            for d in ((r, 0, 0), (-r, 0, 0), (0, r, 0), (0, -r, 0), (0, 0, r), (0, 0, -r * 0.6)):
                bm.verts.new((x + d[0], y + d[1], z + d[2]))
        pts = kit.new_object('crown_pts', bm)
        blob = canopy.paint(kit.collider_hull(pts, max_tris=36, name='crown'), 'crown')
        bpy.data.objects.remove(pts, do_unlink=True)
        stem = canopy.paint(trunk(4, 1), 'trunk')
        bpy.data.objects.remove(far, do_unlink=True)          # LOD2 keeps its copy of the billboard
        far = kit.join([stem, blob], 'TreeFar')
        kit.bevel_wn(far, 0, flat=True)
        canopy.map_uvs(far)
        parts.wind_colours(far, H, flutter=0.0, phase=0.0)
    col = trunk(8, 1)                       # the capsule is fitted to the trunk alone
    K.export('Tree', lod0, cls='tree', materials=[bark_side, leaves], lods=0, lod_objects=reduced + [far2, far],
             collider=('capsule', col), pivot='keep', static=False, uv='trim', shading='canopy',
             extra={'open': True, 'tree': True})
K.end()
