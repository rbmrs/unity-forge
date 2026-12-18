"""forge-models: signature set pieces per setting family, for the tracer kit (templates/unity-game-tracer
Art/Scripts/tracer_kit.py) and any kit script that wants a place to read as its setting at first look.

    import model_kit as kit, model_sets as sets
    K = kit.begin(SPEC)
    sets.build(K, 'steampunk')          # Wall, Landmark, Piece*, Patch*, Backdrop* into the kit folder
    K.end()

A set is a few pieces that carry the setting: a boundary (wall or fence), a landmark, two or three set pieces, ground
dressing (flat patches of a second surface) and a backdrop (a silhouette for the edge of the world). Every colour is a
palette colour of the game's Docs/ModelStyle.json, picked by the material it stands for (brass, timber, stone ...), so
the same set reads as brass and iron in one style and as its palette's nearest tones in another. Every piece is made of
chamfered parts on one small palette texture per set (no bake), with LODs built from fewer parts, so it passes the
gates (G1 to G24) in seconds. Sets: steampunk, frontier, scifi, medieval, war, urban, nature.
Units are metres, Z up, an asset's front faces -Y. Blender 4.2+.
"""
import bpy, bmesh, math, os, random, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from mathutils import Matrix, Vector
import model_kit as kit

# --- colours: a material role -> the palette colour that stands for it ------------------------------------------------

# role: (ideal sRGB, metallic, smoothness, emission). The ideal only picks the palette colour (nearest in Oklab, hue
# weighted) and pulls its lightness part of the way, so iron stays darker than brass whatever the palette.
ROLES = {
    'brass': ('#b5852f', 1.0, 0.55), 'copper': ('#a5562e', 1.0, 0.5), 'iron': ('#3b3836', 0.0, 0.35),
    'steel': ('#7d848a', 1.0, 0.45), 'rust': ('#7a3f22', 0.0, 0.25), 'brick': ('#7e3f2c', 0.0, 0.2),
    'wood': ('#6e4a2e', 0.0, 0.3), 'wood_light': ('#a8804f', 0.0, 0.3), 'wood_dark': ('#4a3220', 0.0, 0.25),
    'rope': ('#b39a6c', 0.0, 0.2), 'canvas': ('#d9ccad', 0.0, 0.25), 'hay': ('#c9a85a', 0.0, 0.2),
    'stone': ('#8c877c', 0.0, 0.25), 'stone_dark': ('#5c5850', 0.0, 0.2), 'earth': ('#7a6048', 0.0, 0.15),
    'cloth': ('#8a2a22', 0.0, 0.3), 'gold': ('#c9a24b', 1.0, 0.6),
    'panel': ('#c4c8cc', 0.0, 0.55), 'panel_dark': ('#2e3238', 0.0, 0.5), 'trim': ('#e0e2e4', 0.0, 0.6),
    'concrete': ('#9a978f', 0.0, 0.2), 'asphalt': ('#3e3e40', 0.0, 0.2), 'paint': ('#d2b23c', 0.0, 0.4),
    'olive': ('#5a5c3a', 0.0, 0.3), 'sandbag': ('#a8956a', 0.0, 0.15), 'grass': ('#5c7a44', 0.0, 0.2),
    'leaf': ('#3f6b3a', 0.0, 0.25), 'moss': ('#5e7040', 0.0, 0.2), 'sand': ('#c2aa7c', 0.0, 0.15),
    'slate': ('#4a4e58', 0.0, 0.3),
    'heraldry': ('#2f50a8', 0.0, 0.35),
    'soot': ('#2e2b28', 0.0, 0.15),
    'mud': ('#3e3326', 0.0, 0.35),
    'bark': ('#9a6a44', 0.0, 0.2),
    'soil': ('#8f6440', 0.0, 0.15),
    'lichen': ('#9aa07a', 0.0, 0.2),
}
GLOWS = {'warm': '#ffb85c', 'cool': '#5ce0ff', 'accent': None}


def _lab(h):
    return kit.oklab(np.array(kit.hex_rgb(h), np.float32))


def _hex(c):
    c = np.clip(np.asarray(c, np.float64), 0, 1)
    return '#' + ''.join('%02x' % int(round(x * 255)) for x in c)


def palette_of(K):
    return [h for h in (K.style.get('palette') or []) if isinstance(h, str) and len(h) == 7] or \
        ['#f2f2f2', '#3c4654', '#e8553d', '#f2d15c', '#7fb8e0', '#6b7a5a']


def _albedo_hex(lab):
    """An Oklab colour as a hex inside the albedo range the gates hold (with a margin)."""
    rgb = np.clip(kit.oklab_inv(np.asarray(lab, np.float32)), 0, 1)
    return _hex(kit.clamp_albedo(rgb[None, None, :], 42 / 255.0, 228 / 255.0)[0, 0])


def role_hex(K, ideal, pull=0.45):
    """The palette colour nearest the ideal (hue and chroma count twice), its lightness pulled `pull` of the way to the
    ideal's (at most 0.16), inside the albedo range the gates hold."""
    want = _lab(ideal)
    best = min(palette_of(K), key=lambda h: float(np.sum((_lab(h) - want) ** 2 * np.array([1.0, 2.0, 2.0]))))
    lab = _lab(best).astype(np.float64)
    lab[0] += max(-0.16, min(0.16, float(want[0] - lab[0]) * pull))
    return _albedo_hex(lab)


def glow_hex(K, kind):
    """An emissive colour from the palette: warm (lamps, fire), cool (screens), or the most colourful one (accent)."""
    pal = palette_of(K)

    def lch(h):
        L, a, b = _lab(h)
        return float(L), math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360
    if kind == 'accent':
        h = max(pal, key=lambda h: lch(h)[1])
    else:
        lo, hi = (30, 110) if kind == 'warm' else (180, 280)
        cands = [h for h in pal if lo <= lch(h)[2] <= hi and lch(h)[1] > 0.04]
        h = max(cands, key=lambda h: lch(h)[1] + lch(h)[0]) if cands else GLOWS[kind]
    lab = _lab(h).astype(np.float64)
    lab[0] = min(max(lab[0], 0.66), 0.8)             # lit, but keeping its hue: emission over 1 burns a pale one white
    c = math.hypot(lab[1], lab[2])
    if c > 1e-4 and c < 0.12:                        # and coloured enough to read as fire or a screen
        lab[1:] *= 0.12 / c
    return _hex(np.clip(kit.oklab_inv(lab.astype(np.float32)), 0, 1))


def set_palette(K, name, roles, glows=('warm',)):
    """A Palette for one set: each role its palette colour, distinct neighbours kept apart in lightness, plus
    glow_<kind> emissive paints."""
    paints, labs = {}, {}
    for r in roles:
        ideal, metal, smooth = ROLES[r]
        h = role_hex(K, ideal)
        lab = _lab(h)
        for other, ol in labs.items():                  # two roles on one colour: the second a shade apart
            if float(np.linalg.norm(lab - ol)) < 0.05:
                lab = lab.copy()
                lab[0] = lab[0] + (0.12 if _lab(ideal)[0] > ol[0] else -0.12)
                h = _albedo_hex(lab)
                lab = _lab(h)
        labs[r] = lab
        paints[r] = (h, metal, smooth)
    for g in glows:
        paints['glow_' + g] = (glow_hex(K, g), 0.0, 0.6, 1.4)
        paints['glow_' + g + '_dim'] = (glow_hex(K, g), 0.0, 0.6, 0.35)     # a backdrop's windows in daylight
    return K.palette(paints, name=name)


# --- parts --------------------------------------------------------------------------------------------------------------

class Parts:
    """Painted primitives for one piece at one level of detail. core parts are unioned into one shell; detail parts
    (rivets, bolts, small trim) are joined on top. A level is (detail, bevel, seg, drop): detail parts or not, chamfers
    or not, the share of each round part's segments, and which parts go: a part given lod=k is made while drop <= k
    (lod=0: LOD0 only; lod=1: dropped by the coarser levels; the default 3: always), so a builder marks small inner
    parts and keeps whatever makes the silhouette."""

    def __init__(self, pal, detail=True, bevel=True, seg=1.0, drop=0):
        self.pal, self.with_detail, self.bevel, self.segf, self.drop = pal, detail, bevel, seg, drop
        self.lod = 0 if detail else 1                     # what a builder may test: 0 is the full LOD0
        self.core, self.detail = [], []

    def seg(self, n):
        return n if self.segf >= 1 else max(6, int(round(n * self.segf)))

    def _add(self, obj, paint, detail, min_lod):
        if self.drop > min_lod or (detail and not self.with_detail):
            bpy.data.objects.remove(obj, do_unlink=True)
            return None
        self.pal.paint(obj, paint)
        (self.detail if detail else self.core).append(obj)
        return obj

    def box(self, paint, size, loc=(0, 0, 0), anchor='base', rot=None, detail=False, lod=3):
        o = kit.box('p', size, (0, 0, 0) if rot else loc, anchor)
        if rot:
            turn(o, rot, loc)
        return self._add(o, paint, detail, lod)

    def cyl(self, paint, radius, height, loc=(0, 0, 0), seg=12, top=None, axis='z', rot=None, detail=False, lod=3):
        o = kit.cylinder('p', radius, height, self.seg(seg), (0, 0, 0) if rot else loc, top, axis)
        if rot:
            turn(o, rot, loc)
        return self._add(o, paint, detail, lod)

    def lathe(self, paint, profile, loc=(0, 0, 0), seg=16, rot=None, detail=False, lod=3):
        o = kit.lathe('p', profile, self.seg(seg) if seg > 6 else seg, (0, 0, 0) if rot else loc)
        if rot:
            turn(o, rot, loc)
        return self._add(o, paint, detail, lod)

    def prism(self, paint, profile, depth, loc=(0, 0, 0), rot=None, detail=False, lod=3):
        o = kit.prism('p', profile, depth, (0, 0, 0) if rot else loc)
        if rot:
            turn(o, rot, loc)
        return self._add(o, paint, detail, lod)

    def beam(self, paint, a, b, w, h=None, detail=False, lod=3, seg=0):
        """A square beam (or a round one, seg > 2) from point a to point b, w wide (and h deep)."""
        a, b = Vector(a), Vector(b)
        d = b - a
        L = d.length
        if seg > 2:
            o = kit.cylinder('p', w / 2, L, self.seg(seg), (0, 0, 0))
            o.data.transform(Matrix.Translation((0, 0, -L / 2)))
        else:
            o = kit.box('p', (w, h or w, L), (0, 0, 0), 'center')
        q = Vector((0, 0, 1)).rotation_difference(d.normalized())
        o.data.transform(q.to_matrix().to_4x4())
        o.data.transform(Matrix.Translation((a + b) / 2))
        o.data.update()
        return self._add(o, paint, detail, lod)

    def rivets(self, paint, a, b, n, r=0.022, normal='-y', lod=0):
        """n studs from a to b, facing along normal: low domes, so they add little and shade soft (LOD0 only)."""
        if not self.with_detail:
            return
        a, b = Vector(a), Vector(b)
        k = 'xyz'.index(normal[-1])
        sgn = -1 if normal.startswith('-') else 1
        rot = {0: (0, sgn * 90, 0), 1: (-sgn * 90, 0, 0), 2: (0, 0, 0) if sgn > 0 else (180, 0, 0)}[k]
        for i in range(n):
            p = a + (b - a) * (i / max(n - 1, 1))
            self.lathe(paint, [(0, -r * 0.5), (r, -r * 0.5), (r * 0.8, r * 0.45), (0, r * 0.7)], p, seg=6, rot=rot,
                       detail=True)

    def gear(self, paint, radius, thick, teeth, loc, axis='y', lod=3):
        """A spur gear: a disc with box teeth round it, lying on the plane square to axis. Teeth at every level: they
        are its silhouette."""
        rot = {'x': (0, 90, 0), 'y': (90, 0, 0), 'z': None}[axis]
        parts = [kit.cylinder('p', radius * 0.86, thick, self.seg(max(12, teeth)), (0, 0, -thick / 2))]
        if self.drop >= 2:                      # the coarsest levels: half the teeth, wider (the outline at a distance)
            teeth = max(4, teeth // 2)
        tw = 2 * math.pi * radius * 0.86 / teeth * 0.5
        for i in range(teeth):
            t = kit.box('p', (tw, radius * 0.24, thick * 0.9), (0, radius * 0.92, -thick * 0.45))
            t.data.transform(Matrix.Rotation(2 * math.pi * (i + 0.5) / teeth, 4, 'Z'))
            parts.append(t)
        parts.append(kit.cylinder('p', radius * 0.28, thick * 1.5, self.seg(12), (0, 0, -thick * 0.75)))    # the hub
        o = kit.union(parts, 'gear') if self.bevel else kit.join(parts, 'gear')
        if rot:
            turn(o, rot, loc)
        else:
            o.data.transform(Matrix.Translation(loc))
        return self._add(o, paint, False, lod)


def outline(rng, cx, cy, rx, ry, n=7, jitter=0.22):
    """An irregular, nearly convex outline round (cx, cy): n points on an ellipse, each radius jittered."""
    a0 = rng.uniform(0, 2 * math.pi)
    pts = []
    for i in range(n):
        a = a0 + 2 * math.pi * (i + rng.uniform(-0.18, 0.18)) / n
        k = 1.0 - rng.uniform(0.0, jitter)
        pts.append((cx + rx * k * math.cos(a), cy + ry * k * math.sin(a)))
    return pts


def flat(P, paint, pts, thick, z0=0.0, lod=3):
    """A flat slab on the ground: the outline pts [(x, y), ...] (counter-clockwise from above) from z0 up by thick."""
    bm = bmesh.new()
    low = [bm.verts.new((x, y, z0)) for x, y in pts]
    high = [bm.verts.new((x, y, z0 + thick)) for x, y in pts]
    bm.faces.new(list(reversed(low)))
    bm.faces.new(high)
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((low[i], low[j], high[j], high[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return P._add(kit.new_object('p', bm), paint, False, lod)


def braced_legs(P, paint, base, top_at, top, braces, leg=0.2, brace=0.12, brace_paint=None):
    """Four splayed timber legs from (+-base, +-base, 0) to (+-top_at, +-top_at, top), square braces at the heights
    given (a water tower, a guard tower)."""
    for sx in (-1, 1):
        for sy in (-1, 1):
            P.beam(paint, (sx * base, sy * base, 0), (sx * top_at, sy * top_at, top), leg)
    for z in braces:
        f = base + (top_at - base) * z / top
        for a, b in (((-1, -1), (1, -1)), ((1, -1), (1, 1)), ((1, 1), (-1, 1)), ((-1, 1), (-1, -1))):
            P.beam(brace_paint or paint, (a[0] * f, a[1] * f, z), (b[0] * f, b[1] * f, z), brace)


def turn(obj, rot_deg, loc=(0, 0, 0)):
    """Rotate a part's mesh by Euler degrees (XYZ) about its own origin, then move it to loc."""
    m = Matrix.Translation(loc) @ (Matrix.Rotation(math.radians(rot_deg[2]), 4, 'Z') @
                                   Matrix.Rotation(math.radians(rot_deg[1]), 4, 'Y') @
                                   Matrix.Rotation(math.radians(rot_deg[0]), 4, 'X'))
    obj.data.transform(m)
    obj.data.update()
    return obj


def razor_share(obj):
    """Gate G8's measure: convex edges over 60 degrees between faces over 4 cm2 that the chamfer missed."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    hard = razor = 0
    for e in bm.edges:
        if len(e.link_faces) == 2 and e.is_convex:
            ang = e.calc_face_angle(0.0)
            if ang > math.radians(30):
                hard += 1
                razor += ang > math.radians(60) and all(f.calc_area() > 4e-4 for f in e.link_faces)
    bm.free()
    return razor / max(hard, 1)


def _shell(P, name, bevel, segments=1):
    # LOD0 and chamfered levels: one closed shell (boolean union); the coarse levels are joined (no intersection
    # seams, fewest triangles; the gates read LOD0's topology only)
    core = (kit.union(P.core, name) if P.bevel else kit.join(P.core, name)) if len(P.core) > 1 else P.core[0]
    core.name = core.data.name = name
    if P.bevel:
        # a part thinner than about three chamfers can make the whole bevel fail: then a narrower one
        for width in (bevel, bevel * 0.5, bevel * 0.25):
            trial = kit.duplicate(core, name + '_b')
            kit.bevel_wn(trial, width, segments=segments if P.with_detail else 1, angle=35)
            if razor_share(trial) <= 0.04 or width == bevel * 0.25:
                break
            bpy.data.objects.remove(trial, do_unlink=True)
        if width != bevel:
            print(f'  {name}: chamfer {width:.4f} m (a part too thin for {bevel} m)')
        bpy.data.objects.remove(core, do_unlink=True)
        core = trial
        core.name = core.data.name = name
    else:
        kit.bevel_wn(core, 0.0, angle=35)
    if P.detail:
        d = kit.join(P.detail, name + '_d')
        kit.bevel_wn(d, min(bevel, 0.006), angle=50)
        core = kit.join([core, d], name)
    return core


# the coarser levels a piece may take: (detail, bevel, segments, drop) built again from the parts, or ('collapse', r)
# = LOD0 by edge collapse to r of its triangles (chamfers go first, so the outline stays)
LEVELS = [(False, True, 1.0, 0), (False, True, 0.67, 1), (False, True, 0.5, 2)] + \
    [(False, False, f, d) for d in (0, 1, 2) for f in (1.0, 0.67, 0.5, 0.34)] + \
    [('collapse', r) for r in (0.54, 0.45, 0.35, 0.29, 0.25, 0.2, 0.15, 0.1)]
IOU_MIN = 0.93                 # gate G21 holds 0.92 at the switch size: a margin


def _collapse(obj, ratio, name):
    o = kit.duplicate(obj, name)
    m = o.modifiers.new('decimate', 'DECIMATE')
    m.decimate_type = 'COLLAPSE'
    m.ratio = ratio
    m.use_collapse_triangulate = True
    kit.apply_modifiers(o)
    kit.weighted_normals(o, 35.0)
    return o


def snap_to(objs, grid):
    """Scale objs (LOD0 first, then its levels) in X and Y about LOD0's base centre so LOD0's footprint is a multiple
    of grid (gate G3 on the grid): a few per cent at most, every level the same."""
    lo, hi = kit.bounds(objs[0])
    c = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 0))
    sx, sy = [max(grid, round((hi[i] - lo[i]) / grid) * grid) / max(hi[i] - lo[i], 1e-6) for i in (0, 1)]
    m = Matrix.Translation(c) @ Matrix.Diagonal((sx, sy, 1.0, 1.0)) @ Matrix.Translation(-c)
    for o in objs:
        o.data.transform(m)
        o.data.update()


def piece(K, pal, name, build, cls='large_prop', collider='box', bevel=0.02, pivot='base', segments=1, lods=None,
          snap=None, extra=None):
    """One asset from build(P) at every level of detail its class needs (lods=0: none). The levels are chosen from
    LEVELS as the chain (each under 55 % of the triangles of the one before, gate G5) whose worst silhouette against
    LOD0, at the size the LOD Group switches to each level (what gate G21 measures), is best. snap: a grid the
    footprint is scaled onto (irregular ground patches); extra: sidecar keys."""
    import itertools
    with kit.step(name):
        P = Parts(pal)
        build(P)
        lod0 = _shell(P, name, bevel, segments)
        lo, hi = kit.bounds(lod0)
        n0 = kit.tri_count(lod0)
        need = (kit.LOD_LEVELS[cls] if n0 >= kit.LOD_MIN_TRIS else 0) if lods is None else lods
        pool = []                                         # (object, tris)
        if need:
            seen = set()
            for cfg in LEVELS:
                if cfg[0] == 'collapse':
                    o = _collapse(lod0, cfg[1], f'{name}_c{len(pool)}')
                else:
                    P = Parts(pal, *cfg)
                    build(P)
                    o = _shell(P, f'{name}_c{len(pool)}', bevel)
                n = kit.tri_count(o)
                if n in seen or n > n0 * 0.55:
                    bpy.data.objects.remove(o, do_unlink=True)
                    continue
                seen.add(n)
                pool.append((o, n, cfg))
            # the coarsest built levels a little collapsed too: a floor under the plain parts
            for o, n, cfg in sorted(pool, key=lambda p: p[1])[:2]:
                if cfg[0] == 'collapse':
                    continue
                for r in (0.75, 0.55):
                    c = _collapse(o, r, f'{name}_c{len(pool)}')
                    k = kit.tri_count(c)
                    if k in seen or k >= n:
                        bpy.data.objects.remove(c, do_unlink=True)
                        continue
                    seen.add(k)
                    pool.append((c, k, ('collapse of', cfg, r)))
        screens = kit.LOD_SCREEN.get(need + 1, [])
        pxs = [int(min(512, max(48, screens[i] * 1080))) for i in range(need)]
        iou = {}

        def fit(j, i):
            if (j, i) not in iou:
                iou[(j, i)] = kit.silhouette_iou(lod0, pool[j][0], pxs[i])
            return iou[(j, i)]
        best = None
        order = sorted(range(len(pool)), key=lambda j: -pool[j][1])
        for combo in (itertools.combinations(order, need) if need else ()):
            tris = [n0] + [pool[j][1] for j in combo]
            if any(tris[k + 1] > tris[k] * 0.55 for k in range(need)):
                continue
            score = [fit(j, i) for i, j in enumerate(combo)]
            key = (min(score), sum(score))
            if best is None or key > best[0]:
                best = (key, combo, score)
        chain = []
        if need and best is None:                 # no chain of built levels: collapse LOD0 level by level
            prev = lod0
            for i in range(need):
                o = _collapse(prev, 0.5, f'{name}_lod{i + 1}')
                chain.append(o)
                prev = o
            print(f'  {name}: no built chain fits the 55 % steps (LOD0 {n0}, levels {sorted(p[1] for p in pool)}): '
                  'LODs by edge collapse')
        elif need:
            for i, j in enumerate(best[1]):
                o = pool[j][0]
                o.name = o.data.name = f'{name}_lod{i + 1}'
                chain.append(o)
                if best[2][i] < IOU_MIN:
                    print(f'  {name} LOD{i + 1}: silhouette IoU {best[2][i]:.3f} at {pxs[i]} px: under {IOU_MIN} (gate G21)')
        if need and best is not None:
            print(f'  {name} LODs: ' + '; '.join(f'{pool[j][2]} {pool[j][1]} tris IoU {v:.3f}' for j, v in zip(best[1], best[2])))
        for o, n, _ in pool:
            if o not in chain:
                bpy.data.objects.remove(o, do_unlink=True)
        if snap:
            snap_to([lod0] + chain, snap)
            lo, hi = kit.bounds(lod0)
        for o in [lod0] + chain:
            pal.map_uvs(o, height=(lo.z, hi.z))
        extra = dict(extra or {})
        if collider == 'hull':
            col = 'hull'
        elif isinstance(collider, list):
            col = kit.collider_boxes(name, collider)
        else:
            col = collider
            if collider == 'none':
                extra['no_collider'] = True
        size = tuple(round(hi[i] - lo[i], 4) for i in range(3))
        return K.export(name, lod0, cls=cls, material=pal.side, lods=0, lod_objects=chain, collider=col, uv='palette',
                        size_m=size, pivot=pivot, extra=extra or None)


def backdrop(K, pal, name, build, bevel=0.03, segments=1):
    """A silhouette for the ring past the walls: modular, no LODs (it is only ever far), no collider."""
    return piece(K, pal, name, build, cls='modular', collider='none', bevel=bevel, segments=segments, lods=0,
                 extra={'backdrop': True})


def patch(K, pal, name, build, bevel=0.008):
    """Ground dressing: a flat modular piece, no collider, its footprint on the kit's 0.1 m grid."""
    return piece(K, pal, name, build, cls='modular', collider='none', bevel=bevel, snap=0.1)


# --- sets ----------------------------------------------------------------------------------------------------------------

SETS = {}
# open ground (and a keep's flagstone court): one surface, no floor-tile seams; the rest a floor of panels whose seam
# is this wide (thin dark lines in a factory, wider in a station)
OUTDOOR = {'frontier', 'war', 'nature', 'medieval'}
SEAM = {'steampunk': 0.04, 'scifi': 0.06, 'urban': 0.05}
# the breakable target in a set's own materials: (body role, band role, glow kind). The bands are the set's metal
# (brass in a factory, iron on a farm), never a palette accent: no toy-coloured drums
TARGET = {'steampunk': ('copper', 'brass', 'warm'), 'frontier': ('wood', 'iron', 'warm'), 'scifi': ('panel', 'steel', 'cool'),
          'medieval': ('wood', 'iron', 'warm'), 'war': ('olive', 'steel', 'warm'), 'urban': ('rust', 'steel', 'warm'),
          'nature': ('bark', 'stone_dark', 'warm')}


def register(name, roles, glows, ground):
    """A set: its paint roles, glow kinds, and the ground's (slab, tile) roles."""
    def deco(fn):
        SETS[name] = {'roles': roles, 'glows': glows, 'ground': ground, 'build': fn}
        return fn
    return deco


def ground_paints(K, name):
    """(slab hex, tile hex) of a set's ground, for the template's Ground."""
    s = SETS[name]
    return role_hex(K, ROLES[s['ground'][0]][0]), role_hex(K, ROLES[s['ground'][1]][0])


def target_paints(K, name):
    """{'tbody', 'tband', 'tglow'}: the palette paints (hex, metallic, smoothness[, emission]) of a set's target."""
    body, band, glow = TARGET[name]
    paints = {}
    for key, r in (('tbody', body), ('tband', band)):
        ideal, metal, smooth = ROLES[r]
        paints[key] = (role_hex(K, ideal), metal, smooth)
    paints['tglow'] = (glow_hex(K, glow), 0.0, 0.6, 1.6)
    return paints


def build(K, name, landmark=True):
    """Every piece of set `name` into the kit. Returns the sidecars written."""
    if name not in SETS:
        raise ValueError(f'no set {name}: {", ".join(sorted(SETS))}')
    s = SETS[name]
    pal = set_palette(K, 'Set' + name.capitalize(), s['roles'], s['glows'])
    print(f'set {name}: ' + ', '.join(f"{k} {v['hex']}" for k, v in pal.paints.items()))
    return s['build'](K, pal, landmark)


# steampunk: brass pipes, gears, rivets, boilers ------------------------------------------------------------------------

@register('steampunk', ['brass', 'copper', 'iron', 'wood_dark', 'brick', 'steel'], ('warm',), ('soot', 'brick'))
def steampunk(K, pal, landmark=True):
    out = []

    def wall(P):
        # an iron plinth wall with a brass pipe run along its top, riveted seams, a valve wheel at the middle
        L, D, H = 4.0, 0.5, 1.5
        P.box('brick', (L - 0.3, D * 0.8, 0.9), (0, 0, 0))
        P.box('iron', (L - 0.3, D * 0.9, 0.14), (0, 0, 0.88))
        for x in (-L / 2 + 0.15, L / 2 - 0.15):
            P.box('iron', (0.3, D, H - 0.1), (x, 0, 0))
            P.box('brass', (0.36, D + 0.06, 0.1), (x, 0, H - 0.1))
        for z, r in ((1.18, 0.11), (1.42, 0.07)):
            P.cyl('brass' if r > 0.1 else 'copper', r, L - 0.3, (0, -0.02, z), seg=12, axis='x')
            for x in (-1.0, 1.0):
                P.cyl('iron', r * 1.35, 0.08, (x, -0.02, z), seg=12, axis='x', lod=1)
        P.cyl('iron', 0.04, 0.24, (0, 0, 1.02), seg=8, lod=1)
        P.cyl('brass', 0.2, 0.05, (0, -0.16, 1.18), seg=16, axis='y', lod=1)          # valve wheel on the pipe
        for x in (-1.2, -0.4, 0.4, 1.2):
            P.rivets('brass', (x, -D * 0.4, 0.15), (x, -D * 0.4, 0.75), 3, normal='-y')
    out.append(piece(K, pal, 'Wall', wall, cls='large_prop', bevel=0.02))

    if landmark:
        def tower(P):
            # a boiler tower: riveted copper drum on an iron base, banded brass, a tall stack, a big gear on its side and
            # a glowing furnace door
            P.box('iron', (3.2, 3.2, 0.5), (0, 0, 0))
            P.lathe('copper', [(1.25, 0.45), (1.3, 0.6), (1.3, 3.6), (1.05, 4.2), (0.5, 4.5), (0, 4.55)], seg=20)
            for z in (0.9, 2.0, 3.1):
                P.lathe('brass', [(1.27, z - 0.08), (1.38, z - 0.06), (1.38, z + 0.06), (1.27, z + 0.08)], seg=20, lod=1)
            P.lathe('iron', [(0.42, 4.3), (0.38, 7.3), (0.55, 7.35), (0.55, 7.6), (0.3, 7.65), (0, 7.66)], seg=12)
            P.box('iron', (1.0, 0.3, 1.1), (0, -1.25, 0.5))
            P.box('glow_warm', (0.7, 0.1, 0.7), (0, -1.38, 0.65))
            P.gear('brass', 1.0, 0.18, 14, (1.45, 0, 2.4), axis='x')
            P.cyl('iron', 0.12, 0.5, (1.3, 0, 2.4), seg=8, axis='x', lod=1)
            P.beam('brass', (-1.2, -0.6, 3.4), (-1.2, -0.6, 0.5), 0.16, seg=10)        # a downpipe
            P.beam('brass', (-1.2, -0.6, 3.4), (-0.9, -0.45, 3.8), 0.16, seg=10, lod=1)
            for a in range(0, 360, 45):
                x, y = 1.31 * math.cos(math.radians(a)), 1.31 * math.sin(math.radians(a))
                P.rivets('brass', (x, y, 1.15), (x, y, 1.85), 3, r=0.03, normal='-y' if y < -0.5 else 'y' if y > 0.5
                         else ('x' if x > 0 else '-x'))
        out.append(piece(K, pal, 'Landmark', tower, cls='hero_prop', bevel=0.03, collider='hull'))

    def boiler(P):
        # a horizontal boiler on saddles: riveted bands, a stack, a firebox glow, a gauge
        P.box('iron', (0.3, 1.2, 0.5), (-0.8, 0, 0))
        P.box('iron', (0.3, 1.2, 0.5), (0.8, 0, 0))
        P.cyl('copper', 0.62, 2.4, (0, 0, 1.05), seg=18, axis='x')
        for x in (-1.25, 1.25):
            P.cyl('brass', 0.5, 0.12, (x, 0, 1.05), seg=18, axis='x')
        for x in (-0.6, 0.0, 0.6):
            P.cyl('brass', 0.66, 0.08, (x, 0, 1.05), seg=18, axis='x')
        P.cyl('iron', 0.16, 0.9, (0.7, 0, 1.55), seg=10)
        P.cyl('iron', 0.22, 0.08, (0.7, 0, 2.42), seg=10)
        P.cyl('brass', 0.14, 0.06, (-0.5, -0.62, 1.4), seg=12, axis='y', lod=1)          # a gauge
        P.box('glow_warm', (0.4, 0.04, 0.24), (0.0, -0.58, 0.45), lod=1)
        P.box('iron', (0.6, 0.12, 0.4), (0.0, -0.52, 0.4))
    out.append(piece(K, pal, 'PieceBoiler', boiler, cls='large_prop', bevel=0.02, collider='box'))

    def gears(P):
        # two meshed upright gears on an iron frame
        P.box('iron', (1.9, 0.7, 0.25), (0, 0, 0))
        for x in (-0.85, 0.85):
            P.box('iron', (0.18, 0.18, 1.6), (x, 0.18, 0.2))
        P.box('iron', (1.9, 0.2, 0.18), (0, 0.18, 1.7))
        P.gear('brass', 0.62, 0.12, 14, (-0.38, -0.07, 1.0), axis='y')
        P.gear('copper', 0.42, 0.09, 10, (0.6, 0.05, 1.18), axis='y')
        P.cyl('iron', 0.07, 0.3, (-0.38, 0.12, 1.0), seg=8, axis='y', lod=1)       # inside the frame's outline
        P.cyl('iron', 0.07, 0.3, (0.6, 0.12, 1.18), seg=8, axis='y', lod=1)
    out.append(piece(K, pal, 'PieceGears', gears, cls='large_prop', bevel=0.015, collider='box', segments=2))

    def valves(P):
        # a riser of pipes with valve wheels and a pressure gauge on a crate of iron
        P.box('wood_dark', (0.9, 0.7, 0.5), (0, 0, 0))
        for x, r, h in ((-0.25, 0.09, 1.5), (0.05, 0.07, 1.25), (0.3, 0.1, 1.4)):
            P.cyl('copper' if r < 0.09 else 'brass', r, h, (x, 0.05, 0.5), seg=10)
            P.cyl('iron', r * 1.4, 0.06, (x, 0.05, 0.5 + h * 0.6), seg=10, lod=1)
            P.cyl('brass', 0.12, 0.03, (x, -r - 0.05, 0.5 + h * 0.75), seg=12, axis='y', lod=1)
        P.beam('brass', (-0.25, 0.05, 1.95), (0.3, 0.05, 1.85), 0.12, seg=10)
        P.cyl('brass', 0.15, 0.06, (0.05, -0.08, 1.2), seg=14, axis='y', lod=1)
        P.cyl('glow_warm', 0.11, 0.02, (0.05, -0.12, 1.2), seg=14, axis='y', lod=1)
    out.append(piece(K, pal, 'PieceValves', valves, cls='large_prop', bevel=0.012, collider='box'))

    def plate(P):
        # a floor plate with two raised treads and corner bolts, a second surface on the ground
        P.box('iron', (2.0, 2.0, 0.04), (0, 0, 0))
        for y in (-0.5, 0.5):
            P.box('steel', (1.6, 0.14, 0.07), (0, y, 0))
        for x in (-0.85, 0.85):
            for y in (-0.85, 0.85):
                P.box('brass', (0.08, 0.08, 0.06), (x, y, 0))
    out.append(patch(K, pal, 'PatchPlate', plate))

    def skyline(P):
        # a factory skyline: saw-tooth roofs and chimney stacks, lit windows
        P.box('brick', (8.0, 1.2, 3.0), (0, 0, 0))
        for i in range(4):
            x = -3.0 + i * 2.0
            P.prism('iron', [(x - 1.0, 3.0), (x + 1.0, 3.0), (x + 1.0, 4.4)], 1.2)
        for x, h in ((-3.2, 7.6), (-0.6, 6.4), (2.6, 7.2)):
            P.cyl('brick', 0.32, h, (x, 0.1, 0), seg=10, top=0.26)
            P.cyl('iron', 0.34, 0.25, (x, 0.1, h - 0.25), seg=10, lod=1)
        for i in range(7):
            P.box('glow_warm_dim', (0.5, 0.06, 0.7), (-3.3 + i * 1.1, -0.6, 1.2), lod=1)
    out.append(backdrop(K, pal, 'BackdropFactory', skyline))
    return out


# frontier: timber fences, wagons, water tower, rope ---------------------------------------------------------------------

@register('frontier', ['wood', 'wood_light', 'wood_dark', 'rope', 'iron', 'canvas', 'hay', 'stone', 'earth', 'mud', 'soil',
                      'sand'], ('warm',), ('earth', 'sand'))
def frontier(K, pal, landmark=True):
    out = []

    def fence(P):
        # split-rail ranch fence: three posts, three rails, rope lashings at the middle post
        L = 4.0
        for x in (-L / 2 + 0.1, 0.0, L / 2 - 0.1):
            P.box('wood_dark', (0.2, 0.2, 1.35), (x, 0, 0))
            P.box('wood_dark', (0.3, 0.3, 0.08), (x, 0, 1.31))
        for z, paint in ((0.35, 'wood'), (0.75, 'wood_light'), (1.12, 'wood')):      # split rails: six-sided logs
            P.beam(paint, (-L / 2 + 0.02, -0.15, z), (L / 2 - 0.02, -0.15, z), 0.14, seg=6)
        for z in (0.35, 0.75, 1.12):
            P.box('rope', (0.26, 0.26, 0.06), (0.0, 0.0, z - 0.03), lod=1)     # inside the cap's outline from above
    out.append(piece(K, pal, 'Wall', fence, cls='large_prop', bevel=0.015, segments=2))

    if landmark:
        def tower(P):
            # a railroad water tower: a hooped wooden tank on four braced timber legs, a conical roof, a spout
            leg, top = 1.3, 4.0
            braced_legs(P, 'wood_dark', leg + 0.2, leg * 0.8, top, (1.3, 2.7), leg=0.22, brace_paint='wood')
            P.box('wood_dark', (2.6, 2.6, 0.2), (0, 0, top))
            P.cyl('wood', 1.45, 2.4, (0, 0, top + 0.2), seg=28)
            for z in (0.4, 1.2, 2.0):
                P.cyl('iron', 1.53, 0.12, (0, 0, top + 0.2 + z), seg=28, lod=1)     # 1 px proud at a distance
            P.cyl('wood_light', 1.62, 0.9, (0, 0, top + 2.6), seg=28, top=0.12)
            P.beam('iron', (1.2, -0.7, top + 0.6), (1.9, -1.1, top + 0.1), 0.14, seg=8)     # the spout
            P.beam('rope', (1.9, -1.1, top + 0.1), (1.9, -1.1, 1.2), 0.07, seg=6)
        out.append(piece(K, pal, 'Landmark', tower, cls='hero_prop', bevel=0.02, collider='hull'))

    def wagon(P):
        # a covered wagon: plank bed, four wheels with spokes, canvas over hoops, a tongue
        P.box('wood', (2.6, 1.2, 0.45), (0, 0, 0.6))
        P.box('wood_dark', (2.7, 1.26, 0.08), (0, 0, 1.02), lod=1)
        # the canvas: a half cylinder over the bed
        P.cyl('canvas', 0.66, 2.3, (0, 0, 1.05), seg=32, axis='x')
        P.box('wood', (2.6, 1.2, 0.4), (0, 0, 0.66))                     # fills the lower half of the canvas drum
        for x in (-1.0, 1.0):
            for y in (-0.68, 0.68):
                r = 0.5 if x > 0 else 0.42
                P.cyl('wood_dark', r, 0.08, (x, y, r), seg=16, axis='y')
                P.cyl('iron', r + 0.02, 0.05, (x, y, r), seg=16, axis='y', lod=1)
                for k in range(4):
                    a = math.radians(k * 45)
                    P.beam('wood_light', (x - r * 0.9 * math.cos(a), y, r - r * 0.9 * math.sin(a)),
                           (x + r * 0.9 * math.cos(a), y, r + r * 0.9 * math.sin(a)), 0.04, lod=0, detail=True)
            P.beam('iron', (x, -0.7, 0.46 if x > 0 else 0.42), (x, 0.7, 0.46 if x > 0 else 0.42), 0.07, seg=8)
        P.beam('wood_dark', (-1.3, 0, 0.55), (-2.4, 0, 0.3), 0.1)
    out.append(piece(K, pal, 'PieceWagon', wagon, cls='large_prop', bevel=0.015, collider='box'))

    def hay(P):
        # stacked hay bales with a barrel and a pitchfork-free handle
        for x, y, z in ((-0.55, 0, 0), (0.55, 0, 0), (0, 0.05, 0.5)):
            P.box('hay', (1.0, 0.55, 0.5), (x, y, z))
            P.box('rope', (0.07, 0.61, 0.54), (x - 0.25, y, z - 0.02))
            P.box('rope', (0.07, 0.61, 0.54), (x + 0.25, y, z - 0.02))
        P.lathe('wood', [(0, 0), (0.3, 0), (0.34, 0.4), (0.3, 0.85), (0, 0.85)], (1.45, -0.1, 0), seg=14)
        for z in (0.15, 0.7):
            P.lathe('iron', [(0.31, z - 0.03), (0.33, z - 0.03), (0.33, z + 0.03), (0.31, z + 0.03)], (1.45, -0.1, 0), seg=14, lod=1)
    out.append(piece(K, pal, 'PieceHay', hay, cls='large_prop', bevel=0.02, collider='box'))

    def trough(P):
        # a hitching rail and a water trough
        P.box('wood', (1.8, 0.6, 0.5), (0, -0.35, 0))
        P.box('wood_dark', (1.6, 0.42, 0.06), (0, -0.35, 0.45), lod=1)
        for x in (-0.95, 0.95):
            P.box('wood_dark', (0.14, 0.14, 1.05), (x, 0.35, 0))
        P.beam('wood_light', (-1.05, 0.35, 0.95), (1.05, 0.35, 0.95), 0.1, seg=8)
        P.beam('rope', (0.4, 0.3, 0.95), (0.45, 0.25, 0.55), 0.035, seg=6, lod=1)
    out.append(piece(K, pal, 'PieceTrough', trough, cls='large_prop', bevel=0.015, collider='box'))

    def ruts(P):
        # a wagon track: packed earth with two worn ruts along it, each rut a gently bending strip that stays inside
        rng = random.Random(31)
        flat(P, 'earth', outline(rng, 0, 0, 1.4, 1.0, n=11, jitter=0.25), 0.02)
        for y in (-0.36, 0.36):
            xs = (-0.95, -0.5, 0.0, 0.5, 0.95)
            mid = [y + 0.06 * math.sin(1.7 * x + y * 4) for x in xs]
            w = [0.03, 0.07, 0.08, 0.07, 0.03]
            pts = [(x, m - k) for x, m, k in zip(xs, mid, w)] + [(x, m + k) for x, m, k in reversed(list(zip(xs, mid, w)))]
            flat(P, 'soil', pts, 0.01, z0=0.016)
    out.append(patch(K, pal, 'PatchRuts', ruts))

    def dirt(P):
        # loose dirt: a sandy patch with a darker core and a few stones
        rng = random.Random(37)
        flat(P, 'sand', outline(rng, 0, 0, 1.0, 0.8, n=8), 0.02)
        flat(P, 'soil', outline(rng, 0.1, -0.05, 0.55, 0.42, n=7), 0.012, z0=0.016)
        for k in range(3):
            a, r = rng.uniform(0, 6.28), rng.uniform(0.3, 0.7)
            P.cyl('stone', rng.uniform(0.06, 0.1), 0.05, (r * math.cos(a), r * 0.8 * math.sin(a), 0.015), seg=6)
    out.append(patch(K, pal, 'PatchDirt', dirt))

    def mesa_row(heights):
        def build(P):
            # flat-topped buttes of different heights, a scree apron at their feet: the edge of canyon country
            for x, w, h in heights:
                P.prism('earth', [(x - w / 2 - 0.5, 0), (x + w / 2 + 0.5, 0), (x + w / 2, h * 0.8), (x + w / 2 - 0.2, h),
                                  (x - w / 2 + 0.2, h), (x - w / 2, h * 0.8)], 1.4)
                P.prism('sand', [(x - w / 2 - 0.45, 0), (x + w / 2 + 0.45, 0), (x + w / 2 + 0.2, h * 0.22),
                                 (x - w / 2 - 0.2, h * 0.22)], 1.6, lod=1)
        return build
    out.append(backdrop(K, pal, 'BackdropMesas', mesa_row(((-2.1, 2.6, 5.2), (0.5, 2.2, 3.4), (2.6, 1.6, 6.4))), bevel=0.04))
    out.append(backdrop(K, pal, 'BackdropButtes', mesa_row(((-2.45, 1.8, 3.0), (-0.3, 2.6, 6.8), (2.35, 2.0, 4.2))), bevel=0.04))
    return out


# sci-fi: armoured panels, conduits, consoles, a comms spire --------------------------------------------------------------

@register('scifi', ['panel', 'panel_dark', 'trim', 'steel'], ('cool', 'accent'), ('panel_dark', 'panel'))
def scifi(K, pal, landmark=True):
    out = []

    def wall(P):
        # an armoured barrier: a dark plinth, sloped light panels, end pylons with caps, a glowing strip along it
        L = 4.0
        P.box('panel_dark', (L - 0.4, 0.6, 0.3), (0, 0, 0))
        P.prism('panel', [(-L / 2 + 0.2, 0.28), (L / 2 - 0.2, 0.28), (L / 2 - 0.2, 1.1), (-L / 2 + 0.2, 1.1)], 0.36,
                (0, 0.04, 0))
        P.prism('panel', [(-L / 2 + 0.2, 0.28), (L / 2 - 0.2, 0.28), (L / 2 - 0.2, 0.5), (-L / 2 + 0.2, 0.5)], 0.48,
                (0, 0.0, 0))
        P.box('glow_cool', (L - 0.5, 0.05, 0.08), (0, -0.25, 0.62))
        for x in (-L / 2 + 0.2, L / 2 - 0.2):
            P.box('panel_dark', (0.4, 0.66, 1.4), (x, 0, 0))
            P.box('trim', (0.48, 0.74, 0.1), (x, 0, 1.4))
            P.box('glow_accent', (0.06, 0.05, 0.6), (x, -0.34, 0.6), lod=1)
        for x in (-1.0, 0.0, 1.0):
            P.box('panel_dark', (0.08, 0.38, 0.8), (x, 0.04, 0.29), lod=1)          # seams between the panels
    out.append(piece(K, pal, 'Wall', wall, cls='large_prop', bevel=0.02, segments=2))

    if landmark:
        def spire(P):
            # a comms spire: hex base, tapering mast with ring segments, a tilted dish, glowing rings and a beacon
            P.lathe('panel_dark', [(0, 0), (2.0, 0), (2.0, 0.4), (1.6, 0.6), (0, 0.6)], seg=6)
            P.lathe('panel', [(0, 0.58), (1.2, 0.58), (1.2, 1.4), (0.8, 1.7), (0, 1.7)], seg=6)
            P.lathe('steel', [(0.55, 1.65), (0.3, 6.8), (0, 6.85)], seg=28)
            for z, r in ((2.6, 0.6), (3.8, 0.5), (5.0, 0.42)):
                P.lathe('glow_cool', [(r - 0.12, z - 0.06), (r, z - 0.06), (r, z + 0.06), (r - 0.12, z + 0.06)], seg=28)
            P.lathe('glow_accent', [(0, 6.75), (0.18, 6.8), (0.18, 7.1), (0, 7.2)], seg=12)
            P.lathe('trim', [(0, 0), (1.1, 0), (1.0, 0.25), (0, 0.38)], (0, 0, 0), seg=28, rot=(-35, 0, 0))
            dish = P.core[-1]
            dish.data.transform(Matrix.Translation((0, -0.9, 4.2)))
            P.beam('steel', (0, -0.2, 4.0), (0, -0.85, 4.25), 0.14, seg=8)
            for a in range(0, 360, 120):
                x, y = math.cos(math.radians(a)), math.sin(math.radians(a))
                P.beam('panel_dark', (x * 1.5, y * 1.5, 0.5), (x * 0.4, y * 0.4, 3.2), 0.16)
        out.append(piece(K, pal, 'Landmark', spire, cls='hero_prop', bevel=0.025, collider='hull'))

    def console(P):
        # a control console: a plinth, a sloped desk with a glowing screen, a raised back with a second screen
        P.box('panel_dark', (1.6, 0.8, 0.7), (0, 0, 0))
        P.prism('panel', [(-0.85, 0.7), (0.85, 0.7), (0.85, 1.05), (-0.85, 1.05)], 0.9, (0, 0, 0))
        P.box('panel', (1.7, 0.3, 1.0), (0, 0.35, 1.0))
        P.box('glow_cool', (1.2, 0.05, 0.5), (0, 0.18, 1.3))
        P.box('glow_accent', (1.2, 0.5, 0.04), (0, -0.12, 1.03), lod=1)
        P.box('trim', (1.78, 0.38, 0.08), (0, 0.35, 2.0))
        for x in (-0.5, 0.0, 0.5):
            P.box('trim', (0.2, 0.05, 0.3), (x, -0.42, 0.2), lod=1)
    out.append(piece(K, pal, 'PieceConsole', console, cls='large_prop', bevel=0.015, segments=2))

    def conduit(P):
        # a conduit run: two pipes on legs, junction boxes with glowing lights
        for x in (-1.2, 0.0, 1.2):
            P.box('panel_dark', (0.2, 0.6, 1.1), (x, 0, 0))
        P.cyl('steel', 0.14, 3.0, (0, -0.15, 0.95), seg=28, axis='x')
        P.cyl('panel', 0.1, 3.0, (0, 0.16, 0.72), seg=28, axis='x')
        for x in (-0.6, 0.6):
            P.box('panel', (0.5, 0.56, 0.6), (x, 0.0, 0.55))
            P.box('glow_cool', (0.3, 0.05, 0.08), (x, -0.29, 0.9), lod=1)
        P.box('panel_dark', (3.2, 0.7, 0.12), (0, 0, 0))
    out.append(piece(K, pal, 'PieceConduit', conduit, cls='large_prop', bevel=0.015))

    def pod(P):
        # a cargo pod: a rounded capsule on skids, a glowing band, panel lines
        P.box('panel_dark', (2.2, 0.24, 0.36), (0, -0.5, 0))
        P.box('panel_dark', (2.2, 0.24, 0.36), (0, 0.5, 0))
        prof = [(0, -1.2)] + [(0.75 * math.sin(math.radians(a)), -1.2 + 0.45 * (1 - math.cos(math.radians(a))))
                              for a in (20, 40, 60, 80, 90)] + [(0.75, 0.75)] + \
               [(0.75 * math.sin(math.radians(a)), 0.75 + 0.45 * (1 - math.cos(math.radians(a)))) for a in (90, 70, 50, 30)][1:] + [(0, 1.2)]
        P.lathe('panel', prof, (0, 0, 0.95), seg=28, rot=(0, 90, 0))
        P.cyl('glow_accent', 0.82, 0.16, (0.0, 0, 0.95), seg=28, axis='x')
        for x in (-0.6, 0.6):
            P.cyl('panel_dark', 0.81, 0.1, (x, 0, 0.95), seg=28, axis='x', lod=1)
    out.append(piece(K, pal, 'PiecePod', pod, cls='large_prop', bevel=0.015, collider='hull'))

    def floor(P):
        # a floor panel: a dark plate with light edge strips and a glowing line
        P.box('panel_dark', (1.8, 1.8, 0.04), (0, 0, 0))
        for y in (-0.82, 0.82):
            P.box('panel', (1.8, 0.16, 0.06), (0, y, 0))
        P.box('glow_cool', (1.4, 0.08, 0.06), (0, 0, 0))
        for x in (-0.8, 0.8):
            for y in (-0.4, 0.4):
                P.box('trim', (0.12, 0.12, 0.07), (x, y, 0))
    out.append(patch(K, pal, 'PatchFloor', floor))

    def towers(P):
        # a megastructure: stepped towers with window bands and a spire
        for x, w, h in ((-2.8, 1.8, 5.6), (-0.6, 2.2, 7.0), (1.7, 1.6, 4.6), (3.3, 1.2, 6.0)):
            P.box('panel_dark', (w, 1.2, h), (x, 0, 0))
            P.box('panel', (w + 0.1, 1.3, 0.25), (x, 0, h * 0.62))
            for z in (h * 0.25, h * 0.45, h * 0.8):
                P.box('glow_cool_dim', (w * 0.7, 0.06, 0.18), (x, -0.62, z), lod=1)
        P.cyl('steel', 0.1, 0.6, (-0.6, 0, 7.0), seg=8)
    out.append(backdrop(K, pal, 'BackdropTowers', towers))
    return out


# medieval (fantasy medieval): coursed stone walls with merlons, a watchtower, braziers, banners, a well


@register('medieval', ['stone', 'stone_dark', 'wood', 'wood_dark', 'iron', 'cloth', 'gold', 'slate', 'heraldry', 'grass',
                      'earth', 'soil'], ('warm',), ('soot', 'stone_dark'))
def medieval(K, pal, landmark=True):
    out = []

    def courses(P, x0, x1, z0, rows, rh, y, depth, seed, paints=('stone', 'stone_dark')):
        # rows of staggered blocks standing 5 cm proud of a face at y (sign of y: which face)
        rng = random.Random(seed)
        for r in range(rows):
            x = x0 + (0.0 if r % 2 == 0 else -0.25)
            while x < x1 - 0.12:
                w = rng.uniform(0.45, 0.7)
                a, b = max(x, x0), min(x + w, x1)
                if b - a > 0.18:
                    P.box(paints[rng.random() < 0.3], (b - a - 0.04, depth, rh - 0.04),
                          ((a + b) / 2, y, z0 + r * rh + 0.02), lod=1)
                x += w

    def wall(P):
        # a coursed stone curtain wall: a core, staggered blocks on both faces, a coping course and three merlons
        L, D, H = 4.0, 0.7, 1.1
        # the coarse levels drop the blocks: their core takes the blocks' outline instead
        P.box('stone_dark', (L, D + (0.14 if P.drop >= 2 else 0.0), H), (0, 0, 0))
        courses(P, -L / 2 + 0.05, L / 2 - 0.05, 0.0, 3, H / 3, -D / 2 - 0.02, 0.1, 3)
        courses(P, -L / 2 + 0.05, L / 2 - 0.05, 0.0, 3, H / 3, D / 2 + 0.02, 0.1, 5)
        P.box('stone', (L, D + 0.2, 0.14), (0, 0, H))
        for x in (-1.4, 0.0, 1.4):
            P.box('stone', (0.7, D + 0.06, 0.4), (x, 0, H + 0.14))
            P.box('stone_dark', (0.8, D + 0.14, 0.08), (x, 0, H + 0.54))
    out.append(piece(K, pal, 'Wall', wall, cls='large_prop', bevel=0.015))

    if landmark:
        def tower(P):
            # a square stone watchtower: a battered plinth, a corbelled parapet with merlons, a dark door, slit
            # windows, a slate cap roof on one corner turret and a banner on a pole
            S, H = 2.6, 4.8
            P.box('stone_dark', (S + 0.5, S + 0.5, 0.6), (0, 0, 0))
            P.box('stone', (S, S, H), (0, 0, 0.55))
            for z in (1.6, 2.9, 4.2):
                P.box('stone_dark', (S + 0.1, S + 0.1, 0.12), (0, 0, z), lod=1)
            P.box('stone_dark', (S + 0.5, S + 0.5, 0.3), (0, 0, H + 0.5))
            for i in range(4):
                for k in (-1, 0, 1):
                    loc = [(k * 0.95, -(S + 0.5) / 2 + 0.15), (k * 0.95, (S + 0.5) / 2 - 0.15),
                           (-(S + 0.5) / 2 + 0.15, k * 0.95), ((S + 0.5) / 2 - 0.15, k * 0.95)][i]
                    sz = (0.55, 0.3, 0.55) if i < 2 else (0.3, 0.55, 0.55)
                    P.box('stone', sz, (loc[0], loc[1], H + 0.79))
            P.prism('iron', [(-0.5, 0), (0.5, 0), (0.5, 1.3), (0.3, 1.6), (0.0, 1.7), (-0.3, 1.6), (-0.5, 1.3)], 0.12,
                    (0, -S / 2 - 0.02, 0.55))
            P.prism('stone_dark', [(-0.68, 0), (0.68, 0), (0.68, 1.4), (0.4, 1.8), (0.0, 1.92), (-0.4, 1.8),
                                   (-0.68, 1.4)], 0.08, (0, -S / 2 + 0.02, 0.55), lod=1)
            for x, z in ((-0.6, 3.3), (0.6, 3.3), (0.0, 4.5)):
                P.box('iron', (0.16, 0.1, 0.6), (x, -S / 2 - 0.03, z), lod=1)
            P.cyl('wood_dark', 0.06, 1.9, (0.9, 0.9, H + 0.8), seg=8)
            P.prism('heraldry', [(0.0, 0.0), (1.0, 0.0), (0.85, 0.3), (1.0, 0.6), (0.0, 0.6)], 0.06,
                    (0.95, 0.9, H + 2.0))
            P.cyl('gold', 0.1, 0.1, (0.9, 0.9, H + 2.7), seg=8)
        out.append(piece(K, pal, 'Landmark', tower, cls='hero_prop', bevel=0.025, collider='box', segments=2))

    def brazier(P):
        # an iron brazier: three splayed legs, a ring, a bowl of glowing coals on a stone base
        P.cyl('stone_dark', 0.55, 0.16, (0, 0, 0), seg=8)
        for k in range(3):
            a = math.radians(90 + k * 120)
            P.beam('iron', (0.45 * math.cos(a), 0.45 * math.sin(a), 0.1), (0.2 * math.cos(a), 0.2 * math.sin(a), 0.95), 0.08)
        P.lathe('iron', [(0.0, 0.85), (0.18, 0.85), (0.42, 0.95), (0.52, 1.15), (0.56, 1.22), (0.0, 1.22)], seg=28)
        P.lathe('glow_warm', [(0.0, 1.15), (0.46, 1.15), (0.36, 1.3), (0.15, 1.38), (0.0, 1.4)], seg=28)
        for k in range(6):
            a = math.radians(k * 60 + 15)
            P.box('iron', (0.1, 0.1, 0.18), (0.55 * math.cos(a), 0.55 * math.sin(a), 1.16), lod=1)
    out.append(piece(K, pal, 'PieceBrazier', brazier, cls='large_prop', bevel=0.015, collider='hull', segments=2))

    def banner(P):
        # a banner pole: a stone plinth, a wooden pole, a crossbar with a long cloth banner and a gold finial
        P.box('stone', (0.7, 0.7, 0.35), (0, 0, 0))
        P.box('stone_dark', (0.82, 0.82, 0.1), (0, 0, 0.3))
        P.cyl('wood_dark', 0.08, 3.1, (0, 0.15, 0.38), seg=10)
        P.beam('wood', (-0.6, 0.0, 3.0), (0.6, 0.0, 3.0), 0.08, seg=8)
        P.prism('heraldry', [(-0.5, 0), (0.0, -0.35), (0.5, 0), (0.5, 1.75), (-0.5, 1.75)], 0.06, (0, -0.03, 1.2))
        P.box('cloth', (0.42, 0.16, 0.42), (0, -0.03, 2.1), anchor='center', rot=(0, 45, 0), lod=1)          # a device on it
        P.prism('gold', [(-0.5, 0), (0.5, 0), (0.5, 0.12), (-0.5, 0.12)], 0.1, (0, -0.03, 2.82), lod=1)
        P.lathe('gold', [(0.0, 3.45), (0.09, 3.45), (0.12, 3.6), (0.0, 3.8)], seg=10)
    out.append(piece(K, pal, 'PieceBanner', banner, cls='large_prop', bevel=0.012, collider='box', segments=2))

    def well(P):
        # a stone well: a coursed drum, dark water, two posts, a slate roof and a windlass with a bucket
        P.cyl('stone', 0.85, 0.85, (0, 0, 0), seg=28)
        P.cyl('stone_dark', 0.92, 0.12, (0, 0, 0.8), seg=28)
        P.cyl('slate', 0.62, 0.06, (0, 0, 0.9), seg=28, lod=1)
        for x in (-0.8, 0.8):
            P.box('wood_dark', (0.14, 0.14, 1.6), (x, 0, 0.9))
        P.beam('wood', (-0.95, 0, 1.75), (0.95, 0, 1.75), 0.1, seg=8)
        P.prism('slate', [(-1.15, 0), (1.15, 0), (0.0, 0.75)], 1.4, (0, 0, 2.48))
        P.prism('wood_dark', [(-1.0, 0), (1.0, 0), (0.0, 0.65)], 1.2, (0, 0, 2.43))
        P.lathe('wood', [(0, 1.0), (0.14, 1.0), (0.17, 1.28), (0, 1.28)], (0.25, 0, 0), seg=12, lod=1)
    out.append(piece(K, pal, 'PieceWell', well, cls='large_prop', bevel=0.015, collider='box'))

    def flags(P):
        # a loose cluster of worn flagstones, each its own irregular outline, of two stones, no bed under them
        rng = random.Random(11)
        for k, (x, y) in enumerate(((-0.55, -0.5), (0.25, -0.62), (-0.7, 0.25), (0.05, 0.05), (0.72, 0.1), (-0.2, 0.7),
                                     (0.6, 0.72))):
            r = rng.uniform(0.26, 0.34)
            flat(P, 'stone' if k % 3 else 'slate', outline(rng, x, y, r, r * rng.uniform(0.7, 1.0), n=rng.choice((5, 6, 7)),
                                                         jitter=0.3),
                 0.04 + 0.01 * (k % 2))
    out.append(patch(K, pal, 'PatchFlags', flags, bevel=0.01))

    def grass(P):
        # a tuft of grass grown between the stones: two overlapping low mats of green
        rng = random.Random(13)
        flat(P, 'grass', outline(rng, 0, 0, 0.9, 0.7, n=9), 0.025)
        flat(P, 'grass', outline(rng, 0.35, 0.2, 0.45, 0.35, n=7), 0.02, z0=0.02, lod=1)
    out.append(patch(K, pal, 'PatchGrass', grass))

    def dirt(P):
        # trodden earth where the flagstones are gone
        rng = random.Random(17)
        flat(P, 'earth', outline(rng, 0, 0, 1.0, 0.75, n=8), 0.02)
        flat(P, 'soil', outline(rng, -0.2, 0.1, 0.5, 0.35, n=7), 0.012, z0=0.016)
    out.append(patch(K, pal, 'PatchDirt', dirt))

    def castle(P):
        # a castle skyline: a curtain wall with merlons between two towers and a tall keep with a slate roof
        P.box('stone_dark', (8.0, 1.0, 3.2), (0, 0, 0))
        for i in range(9):
            P.box('stone_dark', (0.45, 1.0, 0.45), (-3.6 + i * 0.9, 0, 3.15))
        for x, w, h in ((-3.0, 1.6, 5.0), (3.0, 1.6, 4.6)):
            P.box('stone', (w, 1.3, h), (x, 0, 0))
            P.box('stone_dark', (w + 0.3, 1.45, 0.25), (x, 0, h))
            for dx in (-0.55, 0.0, 0.55):
                P.box('stone', (0.35, 1.4, 0.4), (x + dx, 0, h + 0.24))
        P.box('stone', (2.2, 1.4, 5.6), (0, 0, 0))
        P.prism('slate', [(-1.3, 0), (1.3, 0), (0.0, 2.0)], 1.5, (0, 0, 5.58))
        for x, z in ((-3.0, 3.5), (3.0, 3.2), (-0.5, 4.2), (0.5, 4.2)):
            P.box('glow_warm_dim', (0.22, 0.08, 0.5), (x, -0.68 if abs(x) < 1 else -0.69, z), lod=1)
    out.append(backdrop(K, pal, 'BackdropCastle', castle, segments=2))
    return out



# post-apocalyptic war: sandbags, barbed wire, tank traps, wrecks, a guard tower ----------------------------------------

@register('war', ['sandbag', 'olive', 'steel', 'rust', 'wood_dark', 'concrete', 'earth', 'soot', 'mud'], ('warm',),
          ('earth', 'mud'))
def war(K, pal, landmark=True):
    out = []

    def bag(P, x, y, z, length=0.62, rot=0, paint='sandbag', k=0):
        # one sandbag: a box whose wide chamfers round it off; k nudges it so no two bags share a face plane
        x, y, z = x + 0.004 * (k % 3), y + 0.011 * (k % 2), z + 0.007 * (k % 3)
        P.box(paint, (length * 0.7, 0.26, 0.05), (x, y, z + 0.2), rot=(0, 0, rot) if rot else None, lod=1)   # the crown
        return P.box(paint, (length, 0.36, 0.22), (x, y, z), rot=(0, 0, rot) if rot else None)

    def wall(P):
        # a sandbag wall: four staggered courses, two stakes and a strand of wire on top
        L = 4.0
        for row in range(4):
            n = 7 if row % 2 == 0 else 6
            for i in range(n):
                x = -L / 2 + 0.31 + i * 0.565 + (0.28 if row % 2 else 0)
                bag(P, x, -0.06 * row + 0.1, row * 0.2, paint='sandbag' if (i + row) % 3 else 'olive', k=i + row)
        for x in (-1.6, 1.4):
            P.box('wood_dark', (0.1, 0.1, 1.5), (x, 0.36, 0))
        P.beam('steel', (-1.6, 0.36, 1.35), (1.4, 0.36, 1.38), 0.07, seg=6)
    out.append(piece(K, pal, 'Wall', wall, cls='large_prop', bevel=0.045, segments=2))

    if landmark:
        def tower(P):
            # a guard tower: four timber legs with cross braces, a platform with a sandbagged parapet, a tin roof on
            # posts and a searchlight
            top = 4.2
            braced_legs(P, 'wood_dark', 1.4, 1.1, top, (1.4, 2.8))
            P.box('wood_dark', (2.8, 2.8, 0.18), (0, 0, top))
            for side in range(4):
                for i in range(4):
                    t = -0.98 + i * 0.66
                    x, y = (t, -1.2) if side == 0 else (1.2, t) if side == 1 else (-t, 1.2) if side == 2 else (-1.2, -t)
                    dz = 0.013 * side
                    bag(P, x, y, top + 0.17 + dz, length=0.66, rot=0 if side % 2 == 0 else 90, k=i + side)
                    bag(P, x, y, top + 0.37 + dz, length=0.66, rot=0 if side % 2 == 0 else 90, paint='olive', k=i + side + 1)
            for sx in (-1, 1):
                for sy in (-1, 1):
                    P.box('wood_dark', (0.12, 0.12, 1.6), (sx * 1.25, sy * 1.25, top + 0.15))
            P.prism('rust', [(-1.6, 0), (1.6, 0), (1.6, 0.12), (-1.6, 0.42)], 3.2, (0, 0, top + 1.75))
            P.cyl('steel', 0.22, 0.4, (0.6, -0.9, top + 0.95), seg=28, axis='y')
            P.cyl('glow_warm', 0.18, 0.06, (0.6, -1.12, top + 0.95), seg=28, axis='y')
        out.append(piece(K, pal, 'Landmark', tower, cls='hero_prop', bevel=0.03, collider='hull', segments=2))

    def hedgehog(P):
        # two Czech hedgehogs: three crossed steel beams each, on a concrete slab
        for cx, turn_z in ((-0.62, 0), (0.62, 35)):
            # one hedgehog = three crossed beams joined into one part (their crossing is no boolean: no creases to
            # smooth across), and the two hedgehogs stand apart
            beams = []
            for a in ((1, 1, 1), (1, -1, -1), (-1, 1, -1)):
                d = Matrix.Rotation(math.radians(turn_z), 3, 'Z') @ (Vector(a).normalized() * 0.78)
                c = Vector((cx, 0, 0.54))
                o = kit.box('p', (0.12, 0.12, 1.56), (0, 0, 0), 'center')
                o.data.transform(Vector((0, 0, 1)).rotation_difference(d.normalized()).to_matrix().to_4x4())
                o.data.transform(Matrix.Translation(c))
                beams.append(o)
            P._add(kit.join(beams, 'hedgehog'), 'rust', False, 3)
    out.append(piece(K, pal, 'PieceHedgehog', hedgehog, cls='large_prop', bevel=0.012, segments=2))

    def wire(P):
        # a knife-rest barricade: a log rail on crossed stakes, wire strung between the stake tips
        P.beam('wood_dark', (-1.65, 0, 0.55), (1.65, 0, 0.55), 0.18, seg=12)
        for x in (-1.5, -0.75, 0.0, 0.75, 1.5):
            P.beam('wood_dark', (x, -0.6, 0.0), (x, 0.6, 1.1), 0.09)
            P.beam('wood_dark', (x, 0.6, 0.0), (x, -0.6, 1.1), 0.09)
        for y in (-0.6, 0.6):
            P.beam('steel', (-1.55, y, 1.08), (1.55, y, 1.08), 0.045, seg=6)
            P.beam('steel', (-1.55, y * 0.55, 0.62), (1.55, y * 0.55, 0.62), 0.045, seg=6, lod=1)
    out.append(piece(K, pal, 'PieceWire', wire, cls='large_prop', bevel=0.012, segments=2))

    def wreck(P):
        # a burnt car wreck: a sagging body, a crushed cabin, wheel hubs without tyres, rust and soot
        P.box('rust', (3.6, 1.6, 0.55), (0, 0, 0.3), rot=(0, 4, 0))                    # sagging to the back
        P.prism('soot', [(-0.85, 0.78), (0.8, 0.78), (0.45, 1.12), (-0.68, 1.25)], 1.4, (0, 0, 0))   # the roof crushed down
        P.box('soot', (0.9, 1.5, 0.08), (0, 0, 0), rot=(0, -28, 0)).data.transform(Matrix.Translation((1.25, 0, 1.0)))
        for x, y in ((-1.15, -0.82), (-1.15, 0.82), (1.15, -0.82)):                    # one wheel gone
            P.cyl('steel', 0.3, 0.14, (x, y, 0.3), seg=28, axis='y')
        P.box('soot', (3.7, 1.7, 0.14), (0, 0, 0.58), rot=(0, 4, 0), lod=1)
        P.box('concrete', (0.4, 0.5, 0.35), (-1.9, 0.5, 0), lod=1)                     # rubble beside it
    out.append(piece(K, pal, 'PieceWreck', wreck, cls='large_prop', bevel=0.02, segments=2, collider='box'))

    def mud(P):
        # a shell crater: a raised earth rim round a dark mud floor, a few stones
        P.box('mud', (2.0, 2.0, 0.02), (0, 0, 0))                    # a square of churned ground: the 0.1 m grid (G3)
        P.lathe('earth', [(0, 0.01), (0.95, 0.01), (0.78, 0.07), (0.62, 0.05), (0, 0.03)], seg=20)
        P.lathe('mud', [(0, 0.02), (0.58, 0.02), (0, 0.055)], seg=20)
        for a in (20, 160, 250):
            x, y = 0.75 * math.cos(math.radians(a)), 0.75 * math.sin(math.radians(a))
            P.box('concrete', (0.18, 0.14, 0.07), (x, y, 0), rot=(0, 0, a))
    out.append(patch(K, pal, 'PatchCrater', mud))

    def ruins(P):
        # bombed-out blocks: walls with jagged broken tops and empty window holes
        for x, w, h in ((-2.7, 2.2, 5.4), (-0.2, 2.4, 7.2), (2.6, 2.0, 4.6)):
            P.box('concrete', (w, 0.8, h * 0.7), (x, 0, 0))
            prof = [(x - w / 2, h * 0.7 - 0.01), (x + w / 2, h * 0.7 - 0.01), (x + w / 2, h * 0.82),
                    (x + w * 0.2, h * 0.95), (x + w * 0.05, h * 0.78), (x - w * 0.25, h), (x - w / 2, h * 0.86)]
            P.prism('concrete', prof, 0.8, (0, 0, 0))
            for z in (h * 0.25, h * 0.5):
                for k in (-1, 1):
                    P.box('earth', (w * 0.22, 0.06, h * 0.12), (x + k * w * 0.22, -0.42, z), lod=1)
        P.box('rust', (7.8, 1.2, 0.5), (0, 0, 0))
    out.append(backdrop(K, pal, 'BackdropRuins', ruins))
    return out


# modern urban: jersey barriers, a billboard, dumpsters, street lamps, asphalt ---------------------------------------------

@register('urban', ['concrete', 'asphalt', 'brick', 'steel', 'paint', 'panel_dark'], ('warm', 'accent'),
          ('asphalt', 'concrete'))
def urban(K, pal, landmark=True):
    out = []

    def wall(P):
        # a concrete jersey barrier with painted hazard bands and a reflector post at each end (bends over 60 degrees
        # stay sharp, so the big faces shade flat)
        L = 4.0
        prof = [(-0.34, 0), (0.34, 0), (0.34, 0.1), (0.1, 0.18), (0.09, 1.15), (-0.09, 1.15), (-0.1, 0.18), (-0.34, 0.1)]
        P.prism('concrete', prof, L - 0.04, rot=(0, 0, 90))
        for x in (-1.0, 1.0):
            P.prism('paint', [(-0.13, 0.6), (0.13, 0.6), (0.125, 0.8), (-0.125, 0.8)], 0.9, (x, 0, 0), rot=(0, 0, 90))
        for x in (-1.88, 1.88):
            P.box('steel', (0.12, 0.12, 1.4), (x, -0.22, 0))
            P.box('glow_warm', (0.14, 0.04, 0.14), (x, -0.29, 1.18), lod=1)
    out.append(piece(K, pal, 'Wall', wall, cls='large_prop', bevel=0.015, segments=2))

    if landmark:
        def billboard(P):
            # a billboard on two steel columns with a catwalk, a glowing panel and lamps on arms
            for x in (-1.6, 1.6):
                P.box('steel', (0.3, 0.3, 4.2), (x, 0.3, 0))
                P.box('concrete', (0.7, 0.7, 0.4), (x, 0.3, 0))
            P.box('panel_dark', (6.0, 0.4, 2.8), (0, 0.2, 4.2))
            P.box('glow_accent', (5.6, 0.06, 2.4), (0, -0.01, 4.4))
            P.box('steel', (6.2, 0.9, 0.12), (0, -0.25, 4.05))
            P.box('steel', (6.2, 0.08, 0.5), (0, -0.66, 4.15), lod=1)
            for x in (-2.0, 0.0, 2.0):
                P.beam('steel', (x, -0.2, 7.0), (x, -0.9, 7.3), 0.08)
                P.box('glow_warm', (0.4, 0.2, 0.1), (x, -0.95, 7.2))
            P.box('panel_dark', (6.2, 0.5, 0.16), (0, 0.2, 7.0))
        out.append(piece(K, pal, 'Landmark', billboard, cls='hero_prop', bevel=0.02, collider='box', segments=2))

    def dumpster(P):
        # a dumpster: a sloped bin with a lid, side pockets, casters
        P.prism('paint', [(-0.85, 0.15), (0.85, 0.15), (0.85, 1.2), (-0.85, 1.05)], 1.9, rot=(0, 0, 90))
        P.prism('panel_dark', [(-0.9, 1.2), (0.9, 1.2), (0.9, 1.28), (-0.9, 1.13)], 2.0, rot=(0, 0, 90))
        for x in (-0.75, 0.75):
            for y in (-0.6, 0.6):
                P.cyl('asphalt', 0.12, 0.1, (x, y, 0.12), seg=12, axis='y')
        for x in (-1.0, 1.0):
            P.box('steel', (0.1, 1.2, 0.16), (x, 0, 0.75))
        for x in (-0.5, 0.0, 0.5):
            P.box('paint', (0.08, 1.78, 0.9), (x, 0, 0.2), lod=1)                    # ribs
    out.append(piece(K, pal, 'PieceDumpster', dumpster, cls='large_prop', bevel=0.015, segments=2))

    def lamp(P):
        # a street lamp: a base, a tapered pole, an arm with a glowing head, a small sign
        P.cyl('concrete', 0.3, 0.35, (0, 0, 0), seg=28)
        P.cyl('steel', 0.1, 4.6, (0, 0, 0.3), seg=28, top=0.06)
        P.beam('steel', (0, 0, 4.7), (0, -1.1, 4.95), 0.08, seg=8)
        P.box('panel_dark', (0.3, 0.6, 0.14), (0, -1.15, 4.8))
        P.box('glow_warm', (0.22, 0.48, 0.05), (0, -1.15, 4.77))
        P.box('paint', (0.5, 0.06, 0.7), (0.0, -0.12, 2.3))
    out.append(piece(K, pal, 'PieceLamp', lamp, cls='large_prop', bevel=0.012, segments=2))

    def bench(P):
        # a bench between two bollards: slats on steel legs
        for x in (-0.8, 0.8):
            P.box('steel', (0.12, 0.6, 0.45), (x, 0, 0))
            P.box('steel', (0.12, 0.1, 0.5), (x, 0.25, 0.45))
        for y in (-0.2, 0.0, 0.2):
            P.box('brick', (1.9, 0.16, 0.06), (0, y, 0.45))
        for z in (0.65, 0.82):
            P.box('brick', (1.9, 0.06, 0.13), (0, 0.32, z))
        for x in (-1.45, 1.45):
            P.cyl('concrete', 0.14, 0.85, (x, 0, 0), seg=28)
            P.cyl('paint', 0.16, 0.12, (x, 0, 0.6), seg=28)
    out.append(piece(K, pal, 'PieceBench', bench, cls='large_prop', bevel=0.012))

    def asphalt(P):
        # an asphalt patch with dashed lane paint and a manhole
        P.box('asphalt', (2.0, 2.0, 0.03), (0, 0, 0))
        for y in (-0.7, 0.0, 0.7):
            P.box('paint', (0.12, 0.45, 0.05), (-0.5, y, 0))
        P.cyl('panel_dark', 0.35, 0.06, (0.45, 0.2, 0), seg=20)
    out.append(patch(K, pal, 'PatchAsphalt', asphalt))

    def blocks(P):
        # city blocks: towers of different heights with lit window rows and rooftop boxes
        for x, w, h in ((-2.9, 1.9, 5.0), (-0.8, 2.0, 7.2), (1.4, 2.0, 5.8), (3.1, 1.3, 6.6)):
            P.box('brick' if w > 1.95 else 'concrete', (w, 1.2, h), (x, 0, 0))
            P.box('concrete', (w + 0.12, 1.32, 0.2), (x, 0, h - 0.2))
            P.box('panel_dark', (w * 0.4, 0.8, 0.4), (x + w * 0.15, 0, h))
            for z in (h * 0.3, h * 0.55, h * 0.78):
                P.box('glow_warm_dim', (w * 0.75, 0.06, 0.25), (x, -0.62, z), lod=1)
    out.append(backdrop(K, pal, 'BackdropBlocks', blocks))
    return out


# nature and ruins: a broken dry-stone wall, a ruined arch, rocks, a fallen log, shrubs, pebbles, wooded hills
# bark and soil: warm browns chroma enough to find a palette's brown before its greens and greys


def blob(P, paint, centre, radii, seed, subdiv=3, lod=3):
    """A smooth lumpy crown (a bush): an icosphere (320 faces, so no face is big enough to show its smoothing) pushed
    out by a few lumps, scaled to radii and turned by the seed."""
    rng = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=1.0)
    bumps = [Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-0.4, 1))).normalized() for _ in range(6)]
    for v in bm.verts:
        d = v.co.normalized()
        v.co = d * (1.0 + 0.16 * max(d.dot(b) for b in bumps))
    o = kit.new_object('p', bm)
    turn(o, (0, 0, rng.uniform(0, 360)))
    o.data.transform(Matrix.Diagonal((radii[0], radii[1], radii[2], 1.0)))
    o.data.transform(Matrix.Translation(centre))
    o.data.update()
    return P._add(o, paint, False, lod)


def rock(P, paint, centre, size, seed, cuts=6, lod=3):
    """A faceted boulder: a box with corners cut off by planes (every face flat, every edge sharp enough to take a
    chamfer), size (x, y, z) m standing on centre, turned by the seed."""
    rng = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    corners = [Vector((sx, sy, sz)) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    rng.shuffle(corners)
    for c in sorted(corners[:cuts], key=lambda c: -c.z):
        n = Vector((c.x * rng.uniform(0.7, 1.3), c.y * rng.uniform(0.7, 1.3), c.z * rng.uniform(0.8, 1.4))).normalized()
        co = c * 0.5 * rng.uniform(0.45, 0.62)
        geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
        res = bmesh.ops.bisect_plane(bm, geom=geom, plane_co=co, plane_no=n, clear_outer=True)
        edges = [e for e in res['geom_cut'] if isinstance(e, bmesh.types.BMEdge)]
        if edges:
            bmesh.ops.holes_fill(bm, edges=edges, sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    o = kit.new_object('p', bm)
    o.data.transform(Matrix.Diagonal((size[0], size[1], size[2], 1.0)))
    turn(o, (0, 0, rng.uniform(0, 360)))
    lo, hi = kit.bounds(o)
    o.data.transform(Matrix.Translation((centre[0], centre[1], centre[2] - lo.z)))
    o.data.update()
    return P._add(o, paint, False, lod)


@register('nature', ['stone', 'stone_dark', 'moss', 'grass', 'leaf', 'bark', 'wood_light', 'earth', 'lichen', 'soil'], ('warm',),
          ('earth', 'grass'))
def nature(K, pal, landmark=True):
    out = []

    def face_blocks(P, x0, x1, h, y, seed):
        rng = random.Random(seed)
        rows = max(1, int(h / 0.32))
        for r in range(rows):
            x = x0 - (0.2 if r % 2 else 0.0)
            while x < x1 - 0.1:
                w = rng.uniform(0.35, 0.6)
                a, b = max(x, x0), min(x + w, x1)
                if b - a > 0.16:
                    P.box('stone' if rng.random() < 0.7 else 'lichen', (b - a - 0.04, 0.1, h / rows - 0.04),
                          ((a + b) / 2, y, r * h / rows + 0.02), lod=1)
                x += w

    def wall(P):
        # a dry-stone ruin: columns broken to different heights, blocks on both faces, moss on the tops, a fallen stone
        heights = (1.45, 1.1, 0.55, 1.25, 0.85)
        for i, h in enumerate(heights):
            x0, x1 = -2.0 + i * 0.8, -1.2 + i * 0.8
            P.box('stone_dark', (0.8 + (0.02 if i % 2 else 0.0), 0.6 + (0.14 if P.drop >= 2 else 0.0), h),
                  ((x0 + x1) / 2, 0, 0))
            face_blocks(P, x0 + 0.02, x1 - 0.02, h, -0.32, i * 7 + 1)
            face_blocks(P, x0 + 0.02, x1 - 0.02, h, 0.32, i * 7 + 4)
            if i in (0, 3):
                P.box('moss', (0.74, 0.7, 0.08), ((x0 + x1) / 2, 0, h - 0.03))
        rock(P, 'stone', (0.55, -0.72, 0.0), (0.7, 0.5, 0.42), 9, cuts=4)
    out.append(piece(K, pal, 'Wall', wall, cls='large_prop', bevel=0.015))

    if landmark:
        def arch(P):
            # a ruined arch: two piers of coursed stone (one broken short), voussoirs round the opening that stop
            # before the keystone, moss on the broken tops
            for x, h in ((-2.1, 4.4), (2.1, 3.3)):
                P.box('stone_dark', (1.0, 1.0, h), (x, 0, 0))
                P.box('stone', (1.3, 1.3, 0.5), (x, 0, 0))
                for z in (1.4, 2.6, 3.8):
                    if z < h - 0.2:
                        P.box('stone', (1.1, 1.1, 0.14), (x, 0, z), lod=1)
            P.box('moss', (1.1, 1.06, 0.1), (2.1, 0, 3.27))
            for k in range(7):
                a = math.radians(180 - k * 16.5)
                P.box('stone' if k % 2 else 'lichen', (0.8, 0.9, 0.52), (-2.0 * math.cos(a) * -1, 0, 4.4 + 2.0 * math.sin(a)),
                      anchor='center', rot=(0, -math.degrees(a), 0))
        out.append(piece(K, pal, 'Landmark', arch, cls='hero_prop', bevel=0.025, collider='hull', segments=2))

    def rocks(P):
        # a cluster of faceted boulders, apart (a seam between two would smooth across a crease), one mossy
        rock(P, 'stone', (0.0, 0.0, 0.0), (1.6, 1.3, 1.15), 1)
        rock(P, 'stone_dark', (1.45, 0.3, 0.0), (0.9, 0.85, 0.7), 2)
        rock(P, 'moss', (-1.3, -0.35, 0.0), (0.8, 0.7, 0.55), 3)
    out.append(piece(K, pal, 'PieceRocks', rocks, cls='large_prop', bevel=0.02, collider='hull', segments=2))

    def log(P):
        # a fallen log: bark on a round trunk, a pale cut end, two broken branch stubs, moss along its top
        P.cyl('bark', 0.32, 3.0, (0, 0, 0.32), seg=80, axis='x')
        P.cyl('wood_light', 0.26, 0.06, (1.52, 0, 0.32), seg=40, axis='x')
        P.beam('bark', (0.4, 0.0, 0.5), (0.7, -0.35, 1.0), 0.12, seg=8)
        P.beam('bark', (-0.7, 0.1, 0.5), (-0.95, 0.5, 0.85), 0.1, seg=8)
        P.box('moss', (1.4, 0.3, 0.08), (-0.4, 0, 0.6), lod=1)
    out.append(piece(K, pal, 'PieceLog', log, cls='large_prop', bevel=0.015, collider='box'))

    def shrubs(P):
        # two leafy bushes and a cut stump with flared roots
        blob(P, 'leaf', (-0.55, 0.0, 0.55), (0.75, 0.7, 0.6), 5)
        blob(P, 'grass', (0.55, 0.35, 0.4), (0.5, 0.48, 0.42), 6)
        P.lathe('bark', [(0.0, 0.0), (0.42, 0.0), (0.3, 0.12), (0.26, 0.3), (0.26, 0.55), (0.0, 0.55)], (0.6, -0.55, 0), seg=28)
        P.cyl('wood_light', 0.22, 0.05, (0.6, -0.55, 0.53), seg=28)
    out.append(piece(K, pal, 'PieceShrubs', shrubs, cls='large_prop', bevel=0.015, collider='hull'))

    def pebbles(P):
        # a patch of bare earth with flat pebbles
        P.box('soil', (1.8, 1.8, 0.03), (0, 0, 0))
        rng = random.Random(21)
        for k in range(4):
            a, r = rng.uniform(0, 6.28), rng.uniform(0.15, 0.6)
            P.cyl('stone' if k % 2 else 'stone_dark', rng.uniform(0.1, 0.17), 0.05, (r * math.cos(a), r * math.sin(a), 0.02), seg=6)
    out.append(patch(K, pal, 'PatchPebbles', pebbles, bevel=0.01))

    def hills(P):
        # rolling hills with a stand of conifers on the ridge
        pts = [(-4.0, 0.0), (4.0, 0.0), (4.0, 1.6), (3.2, 2.4), (2.2, 2.9), (1.2, 2.6), (0.2, 3.3), (-0.9, 4.1),
               (-2.0, 3.6), (-3.0, 2.6), (-4.0, 2.0)]
        P.prism('grass', pts, 1.2)
        for x, z, h in ((-2.6, 2.9, 3.2), (-1.6, 3.6, 3.6), (-0.6, 3.8, 3.4), (0.5, 3.0, 3.0), (2.6, 2.6, 2.8)):
            P.cyl('bark', 0.12, 0.8, (x, 0, z - 0.2), seg=6)
            P.cyl('leaf', 0.6, h * 0.6, (x, 0, z + 0.4), seg=8, top=0.12)
            P.cyl('leaf', 0.45, h * 0.5, (x, 0, z + 0.3 + h * 0.5), seg=8, top=0.0)
    out.append(backdrop(K, pal, 'BackdropHills', hills, segments=2))
    return out
