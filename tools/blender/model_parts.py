"""forge-models: assets with moving parts (doors, lids, vehicles, buildings) and trees, for a build script.

    import model_kit as kit, model_parts as parts
    K = kit.begin(SPEC); pal = K.palette({...})
    A = parts.Assembly(K, 'Chest', cls='medium_prop', kind='prop')     # root at ground centre, front faces -Y
    A.shell('Base', base_mesh, colliders=[((x0, y0, z0), (x1, y1, z1)), ...])
    A.hinge('Lid', lid_mesh, pivot=(0, 0.25, 0.5), axis='x', open=105, towards=(0, 1, 0))
    A.socket('Loot', (0, 0, 0.2))
    A.export(pal)                                                       # atlas bake, LODs, colliders, sweep, FBX, sidecar
    K.end()

The structure Unity gets (one FBX, its object hierarchy kept):
    SM_<Asset>                         root, at the asset's ground centre
      SM_<Asset>_<Part>                one empty per part, origin on the hinge line or the axle centre, rotation 0
        SM_<Asset>_<Part>_LOD<n>       its meshes, no transform of their own
        <Part>_col, <Part>_col1        its colliders (boxes or convex hulls of at most 255 triangles)
        SM_<Asset>_<Child>             a part that moves with it (a door's glass)
      SOCKET_<Name>                    empties: seat, light, centre of mass (COM), loot, exhaust, wheels
Roles: shell (static body or frame), interior (dropped at LOD1), hinge (opens about an axis), wheel (turns about its
axle), glass (own transparent material, dropped at LOD1), lights (own emissive material), part (anything else).
Every opaque part shares one baked atlas; glass and lights take one small material each: three at most.

Also here: the sweep that proves a part opens without touching its frame (gate M6), the measures behind gates M1 to M5,
the normaliser for downloaded multi-part models (adopt), and the tree helpers (leaf cards, wind colours).
Units are metres, Z up, the asset's front faces -Y. Blender 4.2+ (written against 5.3).
"""
import bpy, bmesh, fnmatch, math, os, random, sys, time
sys.dont_write_bytecode = True       # no __pycache__ in the kit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # run as a script (models.py adopt): model_kit beside it
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import model_kit as kit

PART_ATTR = 'forge_part'
ROLES = ('shell', 'interior', 'hinge', 'wheel', 'glass', 'lights', 'part')
MATERIAL_BUDGET = {'tree': 2}                 # distinct materials per asset; any other kind: atlas + glass + lights = 3
MATERIAL_BUDGET_DEFAULT = 3
SHARED_BUDGET = 2                             # shared kit materials (tiling plaster, shingles, a trim sheet) a part may use
SWEEP_MM = 0.005                              # m: the farthest point of a moving part travels at most this between tests
PIVOT_TOL = 0.001                             # m: pivot on the hinge edge or the axle
RUNOUT_TOL = 0.001                            # m: a wheel's radial run-out about its pivot
CONVEX_MAX = 255                              # Unity's limit for a convex mesh collider
LOD_PART_MIN = 150                            # a part under this many triangles keeps its LOD0 mesh at every level
AXES = {'x': (1.0, 0.0, 0.0), 'y': (0.0, 1.0, 0.0), 'z': (0.0, 0.0, 1.0),
        '-x': (-1.0, 0.0, 0.0), '-y': (0.0, -1.0, 0.0), '-z': (0.0, 0.0, -1.0)}
# A hierarchy goes out in Blender's own axes (Z up): no node carries a conversion. Measured on Unity 6.5: with Blender's
# -Z forward / Y up conversion the root node keeps a real -90 degree X rotation that bakeAxisConversion leaves alone,
# and bake_space_transform turns the children instead. A Z-up file imported with bakeAxisConversion has neither.
# Unity reads a Z-up file as (x, y, z) -> (x, z, y): the asset would face -Z. Every node and mesh is turned 180 degrees
# about Z before export (and back on read-back), so an assembly arrives like a one-piece asset: (x, y, z) -> (-x, z, -y),
# its front (-Y in Blender) the prefab's forward (+Z). ModelAssembly.cs checks the mapping on every part.
TURN = Matrix.Rotation(math.pi, 4, 'Z')


def turn(objs):
    """Turns a hierarchy whose nodes carry no rotation 180 degrees about Z, in place: every mesh and every position
    under the root (the root stays at the origin). Its own inverse."""
    for o in objs:
        if o.type == 'MESH':
            o.data.transform(TURN)
            o.data.update()
        if o.parent is not None:
            o.location = TURN.to_3x3() @ o.location
    bpy.context.view_layer.update()


FBX_HIERARCHY = dict(kit.FBX_EXPORT, object_types={'EMPTY', 'MESH'}, axis_forward='Y', axis_up='Z', bake_space_transform=False)


def axis_of(a):
    v = Vector(AXES[a] if isinstance(a, str) else a)
    return v.normalized()


def pascal_ok(name):
    return name.replace('_', '').isalnum() and name[0].isalpha()


# --- mesh arrays ------------------------------------------------------------------------------------------------------

def tris_world(objs, matrix=None):
    """(vertices N x 3 in world space, triangles M x 3) of mesh objects, optionally moved by a 4x4 matrix."""
    cos, tris, n = [], [], 0
    for o in objs:
        me = o.data
        me.calc_loop_triangles()
        co = np.empty(len(me.vertices) * 3, np.float64)
        me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        m = np.array(o.matrix_world)
        if matrix is not None:
            m = np.array(matrix) @ m
        co = co @ m[:3, :3].T + m[:3, 3]
        t = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get('vertices', t)
        cos.append(co)
        tris.append(t.reshape(-1, 3) + n)
        n += len(co)
    if not cos:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int32)
    return np.concatenate(cos), np.concatenate(tris)


def bvh(co, tris):
    return BVHTree.FromPolygons([tuple(v) for v in co], [tuple(t) for t in tris], all_triangles=True)


def rotate_about(co, pivot, axis, degrees):
    r = np.array(Matrix.Rotation(math.radians(degrees), 3, Vector(axis)))
    p = np.asarray(pivot, np.float64)
    return (co - p) @ r.T + p


def sweep(moving, others, pivot, axis, angle, towards=None, sign=None, step=None):
    """Gate M6: the moving triangles turned about the hinge from 0 to `angle` degrees and tested against the others
    with a BVH overlap at every step. The step is chosen so the part's farthest point travels at most SWEEP_MM (5 mm)
    between tests, so a thin post or a trim cannot hide between two steps; `step` (degrees) overrides it. sign: +1 or
    -1 (right-hand rule about axis); None picks the one that moves the part's centre toward `towards`. Returns
    {'sign', 'open_dir', 'hits': [(degrees, pairs)], 'steps', 'step'}."""
    co, tris = moving
    oc, ot = others
    centre = co.mean(axis=0) if len(co) else np.zeros(3)
    if sign is None:
        t = np.asarray(towards if towards is not None else (0, 1, 0), np.float64)
        plus = rotate_about(centre[None, :], pivot, axis, 5.0)[0] - centre
        sign = 1 if float(plus @ t) >= 0 else -1
    opened = rotate_about(centre[None, :], pivot, axis, sign * angle)[0] - centre
    n = np.linalg.norm(opened)
    if step is None:
        a = np.asarray(axis, np.float64) / np.linalg.norm(axis)
        rel = co - np.asarray(pivot, np.float64)
        reach = float(np.linalg.norm(rel - np.outer(rel @ a, a), axis=1).max()) if len(co) else 1.0
        step = max(0.05, math.degrees(SWEEP_MM / max(reach, 1e-3)))
    hits, steps = [], 0
    if len(ot) and len(tris):
        fixed = bvh(oc, ot)
        angles = list(np.arange(0.0, abs(angle), step)) + [abs(angle)]
        for deg in angles:
            pairs = bvh(rotate_about(co, pivot, axis, sign * deg), tris).overlap(fixed)
            steps += 1
            if pairs:
                hits.append((round(float(deg), 1), len(pairs)))
    return {'sign': sign, 'open_dir': [round(float(x), 4) for x in (opened / n if n > 1e-9 else opened)],
            'hits': hits, 'steps': steps, 'step': round(float(step), 3)}


# --- measures for the gates (on objects in their part's local frame) ----------------------------------------------------

def local_bounds(objs):
    """Bounds of mesh objects in their own (part) frame: their mesh data, no object transform."""
    co = np.concatenate([np.array([v.co[:] for v in o.data.vertices]) for o in objs if len(o.data.vertices)]) if objs else np.zeros((1, 3))
    return co.min(axis=0), co.max(axis=0), co


def hinge_offset(objs, axis, knuckle=0.0):
    """Gate M2 for a hinge: how far the part's origin is from where its hinge line should be. Across the axis the part
    is a rectangle: its long side ends at the hinge, and the hinge sits on a corner of that end, on one of the two
    faces (the leaf's thickness measured within 5 cm of that end, so handles further along do not count). knuckle:
    the hinge axis stands that far out from the face (a hinge that lets a door open past 90 degrees); 0 = on it.
    Returns |distance to the nearest corner - knuckle| in metres."""
    lo, hi, co = local_bounds(objs)
    k = int(np.argmax(np.abs(np.asarray(axis))))
    i, j = [x for x in range(3) if x != k]
    if hi[i] - lo[i] > hi[j] - lo[j]:
        i, j = j, i                                   # j: the long side, i: the thickness
    end = lo[j] if abs(lo[j]) <= abs(hi[j]) else hi[j]
    band = co[np.abs(co[:, j] - end) <= 0.05]
    t0, t1 = (band[:, i].min(), band[:, i].max()) if len(band) else (lo[i], hi[i])
    d = min(math.hypot(end, t0), math.hypot(end, t1))
    return float(abs(d - knuckle))


def wheel_runout(objs, axis, bins=16):
    """Gate M3: (pivot offset from the axle in m, radial run-out in m). The axle is the line through the part's
    origin along `axis`; run-out is the spread of the largest radius in `bins` sectors around it."""
    lo, hi, co = local_bounds(objs)
    a = np.asarray(axis, np.float64)
    a = a / np.linalg.norm(a)
    k = int(np.argmax(np.abs(a)))
    others = [i for i in range(3) if i != k]
    centre = (lo + hi) / 2
    off = float(np.hypot(centre[others[0]], centre[others[1]]))
    u, v = co[:, others[0]], co[:, others[1]]
    r = np.hypot(u, v)
    ang = np.arctan2(v, u)
    idx = np.clip(((ang + math.pi) / (2 * math.pi) * bins).astype(int), 0, bins - 1)
    peaks = [float(r[idx == b].max()) for b in range(bins) if (idx == b).any()]
    return off, (max(peaks) - min(peaks)) if peaks else 0.0, max(peaks) if peaks else 0.0


# --- materials of their own -------------------------------------------------------------------------------------------

def flat_material(K, name, hex_colour, alpha=None, metallic=0.0, smoothness=0.5, emission=0.0, props=None):
    """A one-colour material (4 x 4 texture set) for glass or lights, written like any kit material; kind palette, so
    the UV gates leave it alone. alpha < 1 makes it transparent (URP Lit, surface Transparent)."""
    rgb = kit.hex_rgb(hex_colour)
    alb = np.tile(rgb[None, None, :], (4, 4, 1)).astype(np.float32)
    maps = {'albedo': alb, 'metallic': np.full((4, 4), metallic, np.float32),
            'smoothness': np.full((4, 4), smoothness, np.float32), 'ao': np.ones((4, 4), np.float32),
            'emission': alb.copy() if emission > 0 else None}
    p = {'mipmaps': False, 'filter': 'bilinear', 'max_px_pc': 4, 'max_px_mobile': 4,
         'emission_intensity': emission or 1.0}
    if alpha is not None and alpha < 1.0:
        maps['alpha'] = np.full((4, 4), alpha, np.float32)
        p.update({'alpha_clip': False, 'surface': 'transparent', 'double_sided': False})
    p.update(props or {})
    return kit.write_material(K.out, K.kit, name, maps, K.style, kind='palette', props=p)


def rewn(obj, flat=False):
    """Weighted normals again (as kit.bevel_wn leaves them) after a mesh was cut out of a joined one."""
    me = obj.data
    if flat:
        me.shade_flat()
        return obj
    me.shade_smooth()
    w = obj.modifiers.new('weighted', 'WEIGHTED_NORMAL')
    w.mode = 'FACE_AREA'
    w.weight = 100
    w.keep_sharp = True
    kit.apply_modifiers(obj)
    return obj


def drop_degenerate(obj):
    """Deletes zero-area faces and second copies of a face on the same corners (the FBX round trip drops both, and
    the triangle count would no longer match)."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    seen, bad = set(), []
    for f in bm.faces:
        key = frozenset(v.index for v in f.verts)
        if f.calc_area() < 1e-10 or key in seen:
            bad.append(f)
        seen.add(key)
    if bad:
        bmesh.ops.delete(bm, geom=bad, context='FACES_ONLY')
        bm.to_mesh(obj.data)
        obj.data.update()
    bm.free()
    return len(bad)


def tag_part(obj, index):
    me = obj.data
    a = me.attributes.get(PART_ATTR) or me.attributes.new(PART_ATTR, 'INT', 'FACE')
    a.data.foreach_set('value', np.full(len(me.polygons), index, np.int32))


def split_by_part(joined, names):
    """{index: name} -> {name: object}: the faces of each part cut back out of one joined (baked) mesh."""
    out = {}
    for i, name in names.items():
        new = kit.duplicate(joined, name)
        bm = bmesh.new()
        bm.from_mesh(new.data)
        layer = bm.faces.layers.int.get(PART_ATTR)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f[layer] != i], context='FACES')
        loose = [v for v in bm.verts if not v.link_faces]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bm.to_mesh(new.data)
        bm.free()
        new.data.update()
        out[name] = new
    bpy.data.objects.remove(joined, do_unlink=True)
    return out


# --- the assembly -----------------------------------------------------------------------------------------------------

class Part:
    def __init__(self, name, obj, role, pivot, parent=None, **kw):
        if role not in ROLES:
            raise ValueError(f'{name}: role {role} is not one of {", ".join(ROLES)}')
        if not pascal_ok(name):
            raise ValueError(f'{name}: a part name is letters, digits and _, starting with a letter (Door_FL)')
        self.name, self.obj, self.role, self.pivot, self.parent = name, obj, role, Vector(pivot), parent
        self.axis = axis_of(kw.get('axis', 'z'))
        self.open = float(kw.get('open', 0.0))
        self.closed = float(kw.get('closed', 0.0))
        self.towards = kw.get('towards')
        self.duration = float(kw.get('duration', 0.6))
        self.event_at = float(kw.get('event_at', 0.6))
        self.colliders = kw.get('colliders', 'box')
        self.until = kw.get('until')                 # last LOD level that shows it (None: all)
        self.far = kw.get('far')                     # objects for the reduced levels (one, or one per level)
        self.material = kw.get('material', 'atlas')  # atlas | a material sidecar
        self.steer = bool(kw.get('steer', False))
        self.drive = bool(kw.get('drive', False))
        self.flat = bool(kw.get('flat', False))
        self.cast_shadows = kw.get('cast_shadows', role not in ('glass',))
        self.lods = []                               # one object per level, filled at export
        self.cols = []


class Assembly:
    """One asset made of parts. kind: prop (chest, crate with a lid), door, building, vehicle. static: whether the
    shells are scenery (lightmapped, static flags) - doors and buildings are, vehicles are not."""

    def __init__(self, K, name, cls='large_prop', kind='prop', static=None, lods=None, vehicle=None, size_m=None):
        if kind not in ('prop', 'door', 'building', 'vehicle'):
            raise ValueError(f'kind {kind}: prop, door, building or vehicle')
        self.K, self.name, self.cls, self.kind = K, name, cls, kind
        self.static = (kind in ('door', 'building')) if static is None else bool(static)
        self.levels = kit.LOD_LEVELS[cls] if lods is None else int(lods)
        self.vehicle = dict(vehicle or {})
        self.size_m = size_m
        self.parts, self.sockets = [], []

    def _find(self, name):
        return next((p for p in self.parts if p.name == name), None)

    def _add(self, part):
        if self._find(part.name):
            raise ValueError(f'two parts named {part.name}')
        if part.parent and not self._find(part.parent):
            raise ValueError(f'{part.name}: parent {part.parent} is not a part yet (add the parent first)')
        self.parts.append(part)
        return part

    def shell(self, name, obj, colliders='box', until=None, far=None, parent=None, pivot=(0, 0, 0), material='atlas'):
        """A part that never moves: a body, a frame, a house shell. Its origin stays at the asset's root.
        material: 'atlas' (baked with the rest), or a tiling / trim sidecar (tiling_material, K.material_ref) for big
        surfaces the atlas would spread thin: walls, roofs, floors."""
        return self._add(Part(name, obj, 'shell', pivot, parent, colliders=colliders, until=until, far=far, material=material))

    def interior(self, name, obj, colliders='none', parent=None):
        """Seen only from close by: dropped from LOD1 on."""
        return self._add(Part(name, obj, 'interior', (0, 0, 0), parent, colliders=colliders, until=0))

    def part(self, name, obj, pivot=(0, 0, 0), colliders='none', until=None, parent=None, far=None, material='atlas'):
        return self._add(Part(name, obj, 'part', pivot, parent, colliders=colliders, until=until, far=far, material=material))

    def hinge(self, name, obj, pivot, axis='z', open=90.0, towards=(0, 1, 0), closed=0.0, duration=0.6, event_at=0.6,
              colliders='box', parent=None, until=None, far=None, knuckle=0.0):
        """A door, lid or hatch: origin on the hinge line (`pivot`, asset space: a corner of the part's hinge end,
        on the face it opens toward), turning about `axis` from `closed` to `open` degrees. towards: where the part's
        free side goes when it opens (asset space); the turning sign follows from it, measured here and again in
        Unity, never assumed. knuckle: metres the axis stands out from that face (a butt hinge's knuckle): a door
        hinged on its face hits its jamb past 90 degrees; with the axis out past the frame it can open further, as
        far as the sweep (M6) allows."""
        pivot = Vector(pivot)
        if knuckle:
            k = int(np.argmax(np.abs(np.asarray(axis_of(axis)))))
            lo, hi = kit.bounds(obj)
            a, b = [x for x in range(3) if x != k]
            thick = a if hi[a] - lo[a] < hi[b] - lo[b] else b
            t = Vector(towards)
            pivot[thick] += knuckle * (1 if t[thick] >= 0 else -1)
        p = self._add(Part(name, obj, 'hinge', pivot, parent, axis=axis, open=open, closed=closed, towards=towards,
                           duration=duration, event_at=event_at, colliders=colliders, until=until, far=far))
        p.knuckle = float(knuckle)
        return p

    def wheel(self, name, obj, centre, axis='x', steer=False, drive=True, parent=None, until=None):
        """A wheel: origin at the axle centre, the mesh round about `axis`. Adds SOCKET_<name> at the same point: Unity
        puts the WheelCollider there, on its own object."""
        p = self._add(Part(name, obj, 'wheel', centre, parent, axis=axis, steer=steer, drive=drive, colliders='none', until=until))
        self.socket(name, centre)
        return p

    def glass(self, name, obj, parent=None, until=1, pivot=None):
        """Windows: their own mesh, the asset's one transparent material. Dropped after level `until`."""
        piv = pivot if pivot is not None else (self._find(parent).pivot if parent else (0, 0, 0))
        return self._add(Part(name, obj, 'glass', piv, parent, colliders='none', until=until, material='glass'))

    def lights(self, name, obj, parent=None, until=None, pivot=None):
        """Lamps and lenses: their own mesh and emissive material, so a game swaps the material to switch them."""
        piv = pivot if pivot is not None else (self._find(parent).pivot if parent else (0, 0, 0))
        return self._add(Part(name, obj, 'lights', piv, parent, colliders='none', until=until, material='lights'))

    def socket(self, name, loc, parent=None):
        """An empty SOCKET_<name> (asset space): Seat_Driver, Headlight_L, COM, Exhaust, Loot."""
        if not pascal_ok(name):
            raise ValueError(f'socket {name}: letters, digits and _')
        self.sockets.append({'name': name, 'loc': Vector(loc), 'parent': parent})

    # --- export ---------------------------------------------------------------------------------------------------

    def export(self, pal, glass=None, lights=None, px_cap=None, screens=None, flat=False, ao=0.3, dirt=0.12):
        """Bake one atlas over every opaque part (AO, lighter chamfers, the palette's gradient, and `dirt` darkening
        over the lowest 35 cm), LODs per part, colliders, the sweep, FBX and sidecar. pal: the kit palette whose paints
        the parts carry. glass: (hex, opacity); lights: (hex, emission intensity); by default their colour comes from
        the style (style_colour). A part made with material=<a tiling or trim sidecar> keeps its own UVs and that
        material, shared with the rest of the kit."""
        glass = glass or (style_colour(self.K, 'glass'), 0.35)
        lights = lights or (style_colour(self.K, 'lights'), 3.0)
        K = self.K
        t0 = time.time()
        if not self.parts:
            raise ValueError('an assembly needs parts')
        if self.kind == 'vehicle' and not any(s['name'] == 'COM' for s in self.sockets):
            raise ValueError('a vehicle needs SOCKET_COM: A.socket("COM", (x, y, z)) between the axles, below the wheel centres')
        base = f'SM_{self.name}'
        mats = []
        atlas = [p for p in self.parts if p.material == 'atlas']
        with kit.step(f'{self.name}: atlas'):
            for i, p in enumerate(atlas):
                kit.apply_transforms(p.obj)
                tag_part(p.obj, i)
            # every other object out of the way: a hidden object still occludes a bake
            away = [o for o in bpy.context.scene.objects if o not in [p.obj for p in atlas]]
            for o in away:
                o.location.z += 1000.0
            joined = kit.join([p.obj for p in atlas], base + '_atlas')
            side = pal.bake(joined, self.name, size=K.unique_px(joined, cap=px_cap or kit.TEXTURE_PX[self.cls][0]),
                            ao_in_albedo=ao, dirt=dirt, ao_distance=0.35)
            mats.append(side)
            for o in away:
                o.location.z -= 1000.0
            cut = split_by_part(joined, {i: f'{p.name}_mesh' for i, p in enumerate(atlas)})
            for p in atlas:
                p.obj = rewn(cut[f'{p.name}_mesh'], flat or p.flat)
        own = {}
        for role, spec in (('glass', glass), ('lights', lights)):
            ps = [p for p in self.parts if p.role == role]
            if not ps:
                continue
            if role == 'glass':
                own[role] = flat_material(K, self.name + 'Glass', spec[0], alpha=spec[1], smoothness=0.92)
            else:
                own[role] = flat_material(K, self.name + 'Lights', spec[0], smoothness=0.7, emission=spec[1])
            mats.append(own[role])
            for p in ps:
                kit.apply_transforms(p.obj)
                kit.uv_box(p.obj)
                kit.single_material(p.obj, own[role]['name'][2:])
                p.obj.name = p.obj.data.name = f'{p.name}_mesh'
        for p in self.parts:                          # parts on a shared kit material (tiling, trim): their own UVs
            if isinstance(p.material, dict):
                kit.apply_transforms(p.obj)
                kit.single_material(p.obj, p.material['name'][2:])
                p.obj.name = p.obj.data.name = f'{p.name}_mesh'
                if p.material['name'] not in [m['name'] for m in mats]:
                    mats.append(p.material)
        far_mats = set()
        with kit.step(f'{self.name}: LODs'):
            for p in self.parts:
                kit.triangulate(p.obj)
                top = self.levels if p.until is None else min(self.levels, p.until)
                chain = [p.obj]
                if p.far is not None and top >= 1:
                    # one object per reduced level (the last repeats); None = that level by edge collapse
                    fars = list(p.far) if isinstance(p.far, (list, tuple)) else [p.far]
                    made = None
                    for i in range(top):
                        f = fars[min(i, len(fars) - 1)]
                        if f is None:
                            if made is None:
                                made = kit.make_lods(p.obj, top, flat=flat or p.flat) or [p.obj]
                            f = made[min(i, len(made) - 1)]
                        elif f.name not in [c.name for c in chain]:
                            kit.apply_transforms(f)
                            kit.triangulate(f)
                            far_mats.update(m.name for m in f.data.materials if m)
                        chain.append(f)
                elif top >= 1 and kit.tri_count(p.obj) >= LOD_PART_MIN:
                    made = kit.make_lods(p.obj, top, flat=flat or p.flat)
                    chain += [made[min(i, len(made) - 1)] if made else p.obj for i in range(top)]
                else:
                    chain += [p.obj] * top
                for o in {id(o): o for o in chain}.values():
                    drop_degenerate(o)
                p.lods = chain                     # p.lods[level] -> object (the same object may serve several levels)
        with kit.step(f'{self.name}: colliders'):
            for p in self.parts:
                p.cols = self._colliders(p, base)
        # the sweep, in asset space, before anything moves into part frames
        sweeps = {}
        with kit.step(f'{self.name}: sweep (M6)'):
            for p in [p for p in self.parts if p.role == 'hinge']:
                moving = self._subtree(p)
                rest = [q for q in self.parts if q not in moving]
                s = sweep(tris_world([q.obj for q in moving]), tris_world([q.obj for q in rest]), p.pivot, p.axis,
                          p.open - p.closed, towards=p.towards)
                sweeps[p.name] = s
                print(f"  {p.name}: opens {s['sign'] * (p.open - p.closed):+.0f} deg about {tuple(round(x, 3) for x in p.axis)}, "
                      f"{s['steps']} steps of {s['step']} deg, " + (f"TOUCHES at {s['hits'][:4]}" if s['hits'] else 'clear'))
        side_model = self._write(base, mats, far_mats, sweeps, screens)
        side_model['seconds'] = round(time.time() - t0, 2)
        K.assets.append(side_model)
        for o in list(bpy.context.scene.objects):        # gone before the next asset
            bpy.data.objects.remove(o, do_unlink=True)
        return side_model

    def _subtree(self, part):
        out, todo = [part], [part.name]
        while todo:
            n = todo.pop()
            for q in self.parts:
                if q.parent == n:
                    out.append(q)
                    todo.append(q.name)
        return out

    def _colliders(self, p, base):
        spec = p.colliders
        if spec in (None, 'none'):
            return []
        if spec == 'box':
            objs = [kit.collider_box(p.obj, f'{p.name}_col')]
            kind = 'box'
        elif spec == 'hull':
            objs = [kit.collider_hull(p.obj, max_tris=96, name=f'{p.name}_col')]
            kind = 'convex'
        else:                                   # a list: ((x0, y0, z0), (x1, y1, z1)) boxes and objects (convex hulls)
            objs, kinds = [], []
            for item in spec:
                if isinstance(item, (list, tuple)):
                    objs += kit.collider_boxes(p.name, [item])
                    kinds.append('box')
                else:
                    hull = kit.collider_hull(item, max_tris=parts_hull_tris(item), name=f'{p.name}_hull')
                    bpy.data.objects.remove(item, do_unlink=True)
                    objs.append(hull)
                    kinds.append('convex')
            kind = None
        out = []
        for i, c in enumerate(objs):
            if kind is None:
                c_kind = kinds[i]
            else:
                c_kind = kind
            kit.apply_transforms(c)
            c.data.materials.clear()
            kit.triangulate(c)
            c.name = c.data.name = f'{p.name}_col' + (str(i) if i else '')
            out.append((c, c_kind))
        return out

    def _write(self, base, mats, far_mats, sweeps, screens):
        K = self.K
        root = kit.link(bpy.data.objects.new(base, None))
        nodes = {}
        for p in self.parts:                      # parents come first (checked in _add)
            node = kit.link(bpy.data.objects.new(f'{base}_{p.name}', None))
            parent = nodes[p.parent] if p.parent else root
            ppivot = self._find(p.parent).pivot if p.parent else Vector()
            node.parent = parent
            node.location = p.pivot - ppivot
            nodes[p.name] = node
        objs = [root] + list(nodes.values())
        lod_rows = [[] for _ in range(self.levels + 1)]
        parts_out = []
        seen = {}
        for p in self.parts:
            node = nodes[p.name]
            move = Matrix.Translation(-p.pivot)
            rows = []
            for level, o in enumerate(p.lods):
                if o.name not in seen:
                    o.data.transform(move)
                    o.data.update()
                    o.matrix_world.identity()
                    o.name = o.data.name = f'{base}_{p.name}_LOD{level}'
                    o.parent = node
                    o.matrix_parent_inverse.identity()
                    seen[o.name] = o
                    objs.append(o)
                rows.append({'object': o.name, 'level': level, 'tris': kit.tri_count(o)})
                lod_rows[level].append(kit.tri_count(o))
            cols = []
            for c, kind in p.cols:
                c.data.transform(move)
                c.data.update()
                c.matrix_world.identity()
                c.parent = node
                c.matrix_parent_inverse.identity()
                objs.append(c)
                cols.append({'object': c.name, 'type': kind, 'tris': kit.tri_count(c)})
            row = {'name': p.name, 'node': node.name, 'role': p.role, 'parent': (f'{base}_{p.parent}' if p.parent else ''),
                   'pivot': [round(x, 5) for x in p.pivot], 'axis': [round(x, 5) for x in p.axis],
                   'lods': rows, 'until': self.levels if p.until is None else min(self.levels, p.until),
                   'colliders': cols, 'material': (mats[0]['name'] if p.material == 'atlas' else p.material['name'] if isinstance(p.material, dict) else
                                                   next(m['name'] for m in mats if m['name'].endswith('Glass' if p.role == 'glass' else 'Lights'))),
                   'static': self.static and p.role in ('shell', 'interior', 'glass', 'part', 'lights') and not self._moves(p),
                   'cast_shadows': bool(p.cast_shadows)}
            if p.role == 'hinge':
                s = sweeps[p.name]
                row.update({'open': p.open, 'closed': p.closed, 'sign': s['sign'], 'open_dir': s['open_dir'],
                            'knuckle': getattr(p, 'knuckle', 0.0), 'sweep_step': s['step'],
                            'towards': list(p.towards) if p.towards is not None else [], 'duration': p.duration,
                            'event_at': p.event_at, 'sweep_hits': s['hits'], 'sweep_steps': s['steps']})
            if p.role == 'wheel':
                _, _, radius = wheel_runout([p.lods[0]], p.axis)
                row.update({'radius': round(radius, 4), 'steer': p.steer, 'drive': p.drive})
            parts_out.append(row)
        sockets = []
        for s in self.sockets:
            e = kit.link(bpy.data.objects.new(f"SOCKET_{s['name']}", None))
            e.empty_display_type = 'PLAIN_AXES'
            e.empty_display_size = 0.1
            par = nodes[s['parent']] if s['parent'] else root
            e.parent = par
            e.location = s['loc'] - (self._find(s['parent']).pivot if s['parent'] else Vector())
            objs.append(e)
            sockets.append({'name': s['name'], 'node': e.name, 'parent': par.name, 'pos': [round(x, 5) for x in s['loc']]})
        bpy.context.view_layer.update()
        # overall size at LOD0, asset space
        lod0 = [p.lods[0] for p in self.parts]
        co, _ = tris_world(lod0)
        lo, hi = co.min(axis=0), co.max(axis=0)
        dims = [round(float(hi[i] - lo[i]), 4) for i in range(3)]
        totals = [sum(r) for r in lod_rows]
        scr = screens or kit.LOD_SCREEN[min(len(totals), 4)]
        if len(scr) < len(totals):
            scr = kit.LOD_SCREEN[min(len(totals), 4)]
        side = {
            'schema': kit.SCHEMA_MODEL, 'name': self.name, 'kit': K.kit, 'class': self.cls, 'mode': K.mode,
            'platform': K.platform, 'fbx': f'SM_{K.kit}_{self.name}.fbx', 'prefab': self.name + '.prefab',
            'pivot': 'base', 'static': self.static, 'uv': 'unique', 'lightmap_uv': 'generate' if self.static else 'none',
            'assembly': self.kind, 'root': base, 'hierarchy': True,
            'lods': [{'object': f'level{i}', 'tris': t, 'screen': scr[i]} for i, t in enumerate(totals)],
            'colliders': [], 'materials': [{'slot': m['name'][2:], 'material': m['name'], 'kind': m.get('kind', 'unique'),
                                            'size_px': m.get('size_px', 0)} for m in mats],
            'lod_materials': sorted(far_mats - {m['name'][2:] for m in mats}),
            'tris_lod0': totals[0], 'dims_m': dims, 'bbox_min': [round(float(x), 4) for x in lo],
            'bbox_max': [round(float(x), 4) for x in hi],
            'size_m': [round(float(x), 4) for x in self.size_m] if self.size_m else [], 'grid': 0.0,
            'origin': {'type': 'built', 'script': K.script.replace(os.sep, '/')},
            'style_hash': kit.style_hash(K.style), 'texel_density_target': kit.texel_density(K.style, K.platform),
            'texel_density': kit.measure(mats and atlas_first(self.parts) or lod0[0], mats[0].get('size_px') if mats else None).get('texel_density', 0.0),
            'uv_layers': 1, 'shading': 'flat' if flat_any(self.parts) else 'weighted',
            'parts': parts_out, 'sockets': sockets, 'vehicle': self.vehicle,
            # own materials (atlas, glass, lights) and shared kit ones (tiling, trim): Unity holds LOD0 to the sum
            'own_budget': MATERIAL_BUDGET_DEFAULT, 'shared_budget': SHARED_BUDGET,
            'material_budget': MATERIAL_BUDGET_DEFAULT + min(SHARED_BUDGET, sum(1 for m in mats if not m['name'].startswith(f'M_{K.kit}_{self.name}'))),
        }
        path = os.path.join(K.out, side['fbx'])
        bpy.ops.object.select_all(action='DESELECT')
        for o in objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = root
        turn(objs)
        bpy.ops.export_scene.fbx(filepath=path, **FBX_HIERARCHY)
        kit.write_json(os.path.join(K.out, side['fbx'][:-4] + '.model.json'), side)
        return side

    def _moves(self, p):
        q = p
        while q:
            if q.role in ('hinge', 'wheel'):
                return True
            q = self._find(q.parent) if q.parent else None
        return False


def parts_hull_tris(obj):
    """A convex collider keeps its source's shape up to Unity's limit: at most 255 triangles, never more than needed."""
    return min(CONVEX_MAX - 15, max(12, kit.tri_count(obj)))


def atlas_first(parts):
    p = next((p for p in parts if p.material == 'atlas'), None)
    return p.lods[0] if p else None


def flat_any(parts):
    return any(p.flat for p in parts)


# --- reading an assembly back (gates, sheets) ------------------------------------------------------------------------

def load_assembly(sidecar):
    """Imports an assembly FBX as Unity will read it: {'side', 'folder', 'objects': {name: obj}, 'root',
    'materials': {slot: (sidecar, folder) | None}}. Objects keep the file's hierarchy."""
    side = kit.read_json(sidecar)
    folder = os.path.dirname(os.path.abspath(sidecar))
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=os.path.join(folder, side['fbx']), use_custom_normals=True, use_anim=False,
                             axis_forward='Y', axis_up='Z', bake_space_transform=False)
    objs = {o.name: o for o in bpy.data.objects if o not in before}
    bpy.context.view_layer.update()
    turn(list(objs.values()))                    # back to the build script's asset space (front -Y)
    mats = {}
    for o in objs.values():
        for m in (o.data.materials if o.type == 'MESH' else []):
            if m and m.name not in mats:
                path = kit.find_material(folder, m.name)
                mats[m.name] = (kit.read_json(path), os.path.dirname(path)) if path else None
    return {'side': side, 'folder': folder, 'objects': objs, 'root': objs.get(side.get('root', '')), 'materials': mats}


def level_objects(A, level):
    """The mesh objects of LOD `level` (by the sidecar), each once."""
    out, seen = [], set()
    for p in A['side']['parts']:
        if level > p['until']:
            continue
        row = next((r for r in p['lods'] if r['level'] == level), None)
        o = A['objects'].get(row['object']) if row else None
        if o is not None and o.name not in seen:
            seen.add(o.name)
            out.append(o)
    return out


def baked_copy(objs, name, matrix=None):
    """One new object: the meshes as they stand in the world (optionally moved), materials kept per face."""
    copies = []
    for o in objs:
        c = kit.duplicate(o, o.name + '_copy')
        c.parent = None
        c.matrix_world = (matrix or Matrix()) @ o.matrix_world
        kit.apply_transforms(c)
        copies.append(c)
    if not copies:
        return None
    return kit.join(copies, name)


def open_matrix(part, root, fraction=1.0):
    """World matrix that turns a hinge part (sidecar row) to `fraction` of its open angle, in the file's space."""
    m = root.matrix_world if root is not None else Matrix()
    pivot = m @ Vector(part['pivot'])
    axis = (m.to_3x3() @ Vector(part['axis'])).normalized()
    ang = math.radians(part['sign'] * (part['open'] - part['closed']) * fraction)
    return Matrix.Translation(pivot) @ Matrix.Rotation(ang, 4, axis) @ Matrix.Translation(-pivot)


def subtree_rows(side, name):
    rows = {p['node']: p for p in side['parts']}
    out, todo = [], [name]
    while todo:
        n = todo.pop()
        for p in side['parts']:
            if p['node'] == n or p['parent'] == n:
                if p not in out:
                    out.append(p)
                    if p['node'] != n:
                        todo.append(p['node'])
    return [p for p in out if p['node'] in rows]


# --- downloaded multi-part models: re-pivot named parts --------------------------------------------------------------

HINGE_WORDS = ('door', 'lid', 'hatch', 'hood', 'bonnet', 'trunk', 'boot', 'gate', 'shutter', 'flap', 'cover')
WHEEL_WORDS = ('wheel', 'tyre', 'tire')


def import_model(path):
    """Mesh objects of a model file (fbx, glb, gltf, obj, blend) in the current scene, transforms applied to world
    space, rotation and scale baked (data only: nothing in the file runs)."""
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext == '.fbx':
        bpy.ops.import_scene.fbx(filepath=path, use_custom_normals=True, use_anim=False, bake_space_transform=True)
    elif ext in ('.glb', '.gltf'):
        bpy.ops.import_scene.gltf(filepath=path, merge_vertices=True)
    elif ext == '.obj':
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == '.blend':
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            dst.objects = list(src.objects)
        for o in dst.objects:
            if o is not None:
                kit.link(o)
    else:
        raise ValueError(f'{path}: not a model file (fbx, glb, gltf, obj, blend)')
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == 'MESH']
    for o in meshes:
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
        kit.apply_transforms(o)
    for o in new:
        if o.type != 'MESH':
            bpy.data.objects.remove(o, do_unlink=True)
    return meshes


def repivot(objs, rules=None):
    """Finds the moving parts of a downloaded model by name and moves each one's origin onto its hinge or axle,
    without moving the mesh. rules: {glob pattern: {'kind': 'hinge'|'wheel', 'axis': 'z'|'x'|..., 'edge': '-x'|'+x'|
    '-y'|'+y'|'-z'|'+z'|'auto', 'open': deg, 'towards': (x, y, z)}}; without rules the names decide (door, lid, hood,
    wheel...). Returns (found {name: {'obj', 'kind', 'pivot', 'axis', ...}}, report rows). A row says what was done,
    or why it could not be: no such object, a part fused with the body (one mesh), a wheel that is not round."""
    rows, found = [], {}
    names = {o.name: o for o in objs}
    rules = rules or {}
    todo = []
    for pattern, rule in rules.items():
        hit = [n for n in names if fnmatch.fnmatch(n.lower(), pattern.lower())]
        if not hit:
            rows.append({'part': pattern, 'status': 'CANNOT', 'note': f'no object named like "{pattern}" in {sorted(names)}'})
        todo += [(n, rule) for n in hit]
    if not rules:
        for n in names:
            low = n.lower()
            if any(w in low for w in WHEEL_WORDS) and not any(x in low for x in ('steering', 'spare')):
                todo.append((n, {'kind': 'wheel'}))
            elif any(w in low for w in HINGE_WORDS):
                todo.append((n, {'kind': 'hinge'}))
        if not todo:
            rows.append({'part': '*', 'status': 'CANNOT', 'note': 'no object is named like a door, lid, hood or wheel: '
                         'the model is one mesh or its parts have other names. Split it in Blender (by loose parts) or '
                         'pass rules'})
    rest = [o for o in objs]
    for n, rule in todo:
        o = names[n]
        if len(o.data.polygons) == 0:
            rows.append({'part': n, 'status': 'CANNOT', 'note': 'no faces'})
            continue
        lo, hi = kit.bounds(o)
        lo, hi = np.array(lo[:]), np.array(hi[:])
        size = hi - lo
        others = [x for x in rest if x is not o]
        if rule['kind'] == 'wheel':
            k = int(np.argmin(size)) if 'axis' not in rule else int(np.argmax(np.abs(axis_of(rule['axis']))))
            centre = (lo + hi) / 2
            axis = [0.0, 0.0, 0.0]
            axis[k] = 1.0
            o.data.transform(Matrix.Translation(-Vector(centre)))
            o.matrix_world = Matrix.Translation(Vector(centre))
            off, run, radius = wheel_runout([o], axis)
            ok = run <= RUNOUT_TOL
            rows.append({'part': n, 'status': 'DONE' if ok else 'CANNOT',
                         'note': f'axle {"xyz"[k]} at {fmt3(centre)}, radius {radius:.3f} m, run-out {run * 1000:.2f} mm'
                         + ('' if ok else ': not round about its bounds centre (a tyre with a flat, or hub parts '
                                          'joined to it): separate the wheel or model it again')})
            found[n] = {'obj': o, 'kind': 'wheel', 'pivot': list(centre), 'axis': axis, 'radius': radius, 'ok': ok}
            continue
        axis = axis_of(rule.get('axis') or ('x' if any(w in n.lower() for w in ('lid', 'hood', 'bonnet', 'trunk', 'boot', 'hatch', 'cover')) else 'z'))
        k = int(np.argmax(np.abs(np.array(axis[:]))))
        edge = rule.get('edge', 'auto')
        if edge == 'auto':
            edge, why = nearest_edge(o, others, k)
            if edge is None:
                rows.append({'part': n, 'status': 'CANNOT', 'note': why})
                continue
        else:
            why = 'as given'
        sign, j = (-1 if edge[0] == '-' else 1), 'xyz'.index(edge[-1])
        if j == k:
            rows.append({'part': n, 'status': 'CANNOT', 'note': f'edge {edge} runs along the axis {"xyz"[k]}'})
            continue
        # the hinge line: on the chosen face, on the side of the third axis the part is thinnest toward the frame
        pivot = (lo + hi) / 2
        pivot[j] = lo[j] if sign < 0 else hi[j]
        pivot[k] = lo[k]
        third = [i for i in range(3) if i not in (j, k)][0]
        # on the face it opens toward (so it swings away from its frame); without `towards` or `face`: the - face
        tw = rule.get('towards')
        face = rule.get('face') or ('+' if tw and tw[third] > 0 else '-')
        # the leaf's own thickness at its hinge end (within 5 cm of it): handles further along do not count
        co = np.array([v.co[:] for v in o.data.vertices]) @ np.array(o.matrix_world.to_3x3()).T + np.array(o.matrix_world.to_translation()[:])
        band = co[np.abs(co[:, j] - pivot[j]) <= 0.05]
        pivot[third] = (band[:, third].min() if face == '-' else band[:, third].max()) if len(band) else (lo[third] if face == '-' else hi[third])
        o.data.transform(Matrix.Translation(-Vector(pivot)))
        o.matrix_world = Matrix.Translation(Vector(pivot))
        off = hinge_offset([o], axis)
        rows.append({'part': n, 'status': 'DONE', 'note': f'hinge axis {"xyz"[k]} on edge {edge} ({why}), {face}{"xyz"[third]} face, '
                     f'at {fmt3(pivot)}, {off * 1000:.2f} mm from the edge' + ('' if tw or rule.get('face') else
                     ': which face it opens toward is a guess, pass towards')})
        found[n] = {'obj': o, 'kind': 'hinge', 'pivot': list(pivot), 'axis': list(axis), 'edge': edge,
                    'open': rule.get('open', 90.0), 'towards': rule.get('towards'), 'ok': True}
    return found, rows


def nearest_edge(o, others, k):
    """The end of a part (across axis k, along its longer side) that sits closest to the rest of the model: where its
    hinge is. None and a reason when nothing is near (a loose part), or when both ends are as near (a door in its frame
    touches both jambs: then say which end)."""
    if not others:
        return None, 'nothing else in the model to hinge on'
    lo, hi = kit.bounds(o)
    size = [hi[i] - lo[i] for i in range(3)]
    j = max((i for i in range(3) if i != k), key=lambda i: size[i])        # a leaf hinges on one of its narrow ends
    co, _ = tris_world(others)
    span = [i for i in range(3) if i != j]
    near = []
    for sign, face in ((-1, lo[j]), (1, hi[j])):
        d = np.abs(co[:, j] - face)
        inside = np.all([(co[:, i] >= lo[i] - 0.02) & (co[:, i] <= hi[i] + 0.02) for i in span], axis=0)
        gap = float(d[inside].min()) if inside.any() else float('inf')
        near.append((gap, ('-' if sign < 0 else '+') + 'xyz'[j]))
    near.sort()
    if near[0][0] > 0.05:
        return None, f'no other mesh within 5 cm of either end along {"xyz"[j]}: say the edge (-x, +x, ...)'
    if near[1][0] <= near[0][0] + 0.01:
        return None, (f'both ends along {"xyz"[j]} sit {near[0][0] * 1000:.0f} and {near[1][0] * 1000:.0f} mm from the frame: '
                      f'say which one is hinged (edge {near[0][1]} or {near[1][1]})')
    return near[0][1], f'{near[0][0] * 1000:.0f} mm from the frame, the other end {near[1][0] * 1000:.0f} mm'


def fmt3(v):
    return '(' + ', '.join(f'{float(x):.3f}' for x in v) + ')'


# --- trees ------------------------------------------------------------------------------------------------------------

def wind_colours(obj, height, stiff=None, flutter=0.0, phase=None, centre=(0.0, 0.0)):
    """Vertex colours the wind shader reads: R = sway (0 at the trunk base, growing with height squared and with
    distance from the trunk), G = leaf flutter, B = phase (0..1, one value per branch or card). stiff: height in m
    under which nothing sways (default 15% of the tree)."""
    me = obj.data
    attr = me.color_attributes.get('Col') or me.color_attributes.new('Col', 'FLOAT_COLOR', 'POINT')
    me.color_attributes.active_color = attr
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    z0 = height * 0.15 if stiff is None else stiff
    h = np.clip((co[:, 2] - z0) / max(height - z0, 1e-3), 0, 1) ** 2
    reach = np.hypot(co[:, 0] - centre[0], co[:, 1] - centre[1]) / max(height * 0.5, 1e-3)
    r = np.clip(h * (0.6 + 0.4 * np.clip(reach, 0, 1)), 0, 1)
    g = np.full(len(co), flutter, np.float32) if np.isscalar(flutter) else np.asarray(flutter, np.float32)
    b = np.full(len(co), 0.0 if phase is None else phase, np.float32) if phase is None or np.isscalar(phase) else np.asarray(phase, np.float32)
    rgba = np.stack([r, g, b, np.ones(len(co), np.float32)], axis=1).astype(np.float32)
    attr.data.foreach_set('color', rgba.ravel())
    return obj


def leaf_atlas(K, name, colours, size=512, cells=2, seed=3, leaves=46, cutoff=0.5):
    """A cutout leaf-cluster texture: cells x cells sprites of overlapping leaves drawn from the palette colours,
    alpha for the clip. Returns the material sidecar (kind trim, alpha clip, two-sided, the wind shader)."""
    rng = random.Random(seed)
    img = np.zeros((size, size, 3), np.float32)
    alpha = np.zeros((size, size), np.float32)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) + 0.5
    cell = size / cells
    cols = [kit.hex_rgb(c) for c in colours]
    for cy in range(cells):
        for cx in range(cells):
            ox, oy = cx * cell, cy * cell
            for i in range(leaves):
                # leaves fill a rounded cluster, bigger toward the middle, lighter on top (the cell's upper half)
                ang = rng.uniform(0, 2 * math.pi)
                rad = cell * 0.36 * math.sqrt(rng.random())
                px, py = ox + cell / 2 + math.cos(ang) * rad, oy + cell / 2 + math.sin(ang) * rad
                ln = cell * rng.uniform(0.11, 0.17)
                wd = ln * rng.uniform(0.42, 0.55)
                rot = rng.uniform(0, math.pi)
                dx, dy = xx - px, yy - py
                u = (dx * math.cos(rot) + dy * math.sin(rot)) / ln
                v = (-dx * math.sin(rot) + dy * math.cos(rot)) / wd
                inside = (u * u + v * v) <= 1.0
                inside &= (xx >= ox) & (xx < ox + cell) & (yy >= oy) & (yy < oy + cell)
                c = cols[rng.randrange(len(cols))] * rng.uniform(0.86, 1.1)          # every leaf its own value
                inner = math.hypot(px - ox - cell / 2, py - oy - cell / 2) / (cell * 0.36)     # darker inside the cluster
                shade = (0.74 + 0.26 * min(1.0, inner)) * (0.86 + 0.22 * (py - oy) / cell) + 0.08 * (1 - np.clip(u * u + v * v, 0, 1))[inside]
                vein = np.abs(v[inside]) < 0.08
                col = c[None, :] * shade[:, None]
                col[vein] *= 1.12
                img[inside] = col
                alpha[inside] = 1.0
    img = kit.clamp_albedo(np.clip(img, 0, 1))
    # colour bleeds into the clear texels so mips do not darken the leaf edges
    img = kit.dilate(img, alpha > 0.5, rounds=24)
    maps = {'albedo': img, 'alpha': alpha, 'metallic': np.zeros((size, size), np.float32),
            'smoothness': np.full((size, size), 0.28, np.float32), 'ao': np.ones((size, size), np.float32)}
    return kit.write_material(K.out, K.kit, name, maps, K.style, kind='trim',
                              props={'alpha_clip': True, 'cutoff': cutoff, 'double_sided': True, 'shader': 'Forge/TreeWind',
                                     'preserve_coverage': True, 'wind': True})


def leaf_cards(name, clusters, cells=2, seed=5, cards=3, size=1.2, flat=True, lean=0.0):
    """Leaf cards: at each cluster centre `cards` quads crossed about a vertical axis (a star), each with a random
    sprite of the leaf atlas, tilted a little, plus one lying flat (flat=True). clusters: [(x, y, z, scale), ...]. Keep
    the same clusters in every LOD and drop cards per cluster: the crown keeps its outline (gate G21). Normals point
    away from the canopy centre (soft shading, no card edges). Returns (object, per-vertex phase, one per cluster)."""
    rng = random.Random(seed)
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new('UVMap')
    phases = []
    for ci, (x, y, z, s) in enumerate(clusters):
        ph = rng.random()
        for k in range(cards):
            # turned by the golden angle from one cluster to the next: one card per cluster still faces every way
            yaw = math.pi * k / cards + ci * 2.39996 + rng.uniform(-0.2, 0.2)
            tilt = rng.uniform(-0.35, 0.35) + lean      # lean: one card standing in for several, half facing up
            half = size * s / 2
            u = Vector((math.cos(yaw), math.sin(yaw), 0.0))
            up = Matrix.Rotation(tilt, 3, u) @ Vector((0.0, 0.0, 1.0))       # about the card's own width: it leans
            c = Vector((x, y, z))
            pts = [c - u * half - up * half, c + u * half - up * half, c + u * half + up * half, c - u * half + up * half]
            vs = [bm.verts.new(p) for p in pts]
            phases += [ph] * 4
            f = bm.faces.new(vs)
            cell = rng.randrange(cells * cells)
            u0, v0 = (cell % cells) / cells, (cell // cells) / cells
            for loop, (a, b) in zip(f.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
                loop[uv].uv = (u0 + a / cells, v0 + b / cells)
        if flat:                                # one card lying almost flat: the cluster seen from above or below
            half = size * s / 2
            yaw = rng.uniform(0, math.pi)
            u = Vector((math.cos(yaw), math.sin(yaw), 0.0)) * half
            w = Vector((-math.sin(yaw), math.cos(yaw), rng.uniform(-0.15, 0.15))) * half
            c = Vector((x, y, z))
            vs = [bm.verts.new(p) for p in (c - u - w, c + u - w, c + u + w, c - u + w)]
            phases += [ph] * 4
            f = bm.faces.new(vs)
            cell = rng.randrange(cells * cells)
            u0, v0 = (cell % cells) / cells, (cell // cells) / cells
            for loop, (a, b) in zip(f.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
                loop[uv].uv = (u0 + a / cells, v0 + b / cells)
    obj = kit.new_object(name, bm)
    me = obj.data
    co = np.array([v.co[:] for v in me.vertices])
    centre = co.mean(axis=0)
    centre[2] -= (co[:, 2].max() - co[:, 2].min()) * 0.15
    n = co - centre
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
    me.shade_smooth()
    me.normals_split_custom_set_from_vertices([tuple(v) for v in n])
    return obj, np.array(phases, np.float32)


def chain_matrix(side, row, root, fraction=1.0):
    """World matrix that opens every hinge from the root down to this part (a door's glass opens with its door)."""
    rows = {p['node']: p for p in side['parts']}
    m = Matrix()
    q = row
    seq = []
    while q:
        if q['role'] == 'hinge':
            seq.append(q)
        q = rows.get(q['parent'])
    for h in reversed(seq):                     # the outermost hinge last: inner pivots move with it
        m = open_matrix(h, root, fraction) @ m
    return m


def sheet_view(sidecar):
    """What the contact sheet needs from an assembly: one joined world-space object per LOD level, each collider as
    a world-space object, and LOD0 with every hinge open (hidden until the sheet shows it)."""
    A = load_assembly(sidecar)
    side, objs, root = A['side'], A['objects'], A['root']
    levels = [baked_copy(level_objects(A, i), f"{side['name']}_level{i}") for i in range(len(side['lods']))]
    cols, kinds = [], []
    for p in side['parts']:
        for c in p['colliders']:
            o = objs.get(c['object'])
            if o is not None:
                cols.append(baked_copy([o], c['object'] + '_w'))
                kinds.append(c['type'])
    opened = []
    for p in side['parts']:
        if p['until'] < 0:
            continue
        m = chain_matrix(side, p, root)
        for r in p['lods']:
            if r['level'] == 0 and r['object'] in objs:
                c = kit.duplicate(objs[r['object']], r['object'] + '_open')
                c.parent = None
                c.matrix_world = m @ objs[r['object']].matrix_world
                kit.apply_transforms(c)
                opened.append(c)
    op = kit.join(opened, side['name'] + '_open') if opened else None
    if op is not None:
        op.hide_render = True
    for o in list(objs.values()):
        bpy.data.objects.remove(o, do_unlink=True)
    label = '/'.join(sorted(set(kinds))) if cols else 'none'
    return {'side': side, 'lods': [l for l in levels if l], 'colliders': cols, 'materials': A['materials'],
            'open': op, 'collider_label': label, 'objects': {}}


# --- command line: the normaliser's report (models.py adopt) -----------------------------------------------------------

def parse_rules(texts):
    """'Door*=hinge:z:-x:+y' (pattern = kind[:axis[:edge[:towards axis]]]) and 'Wheel*=wheel[:x]' -> rules."""
    rules = {}
    for t in texts:
        pattern, _, spec = t.partition('=')
        f = spec.split(':')
        rule = {'kind': f[0] or 'hinge'}
        if len(f) > 1 and f[1]:
            rule['axis'] = f[1]
        if len(f) > 2 and f[2]:
            rule['edge'] = f[2]
        if len(f) > 3 and f[3]:
            rule['towards'] = list(AXES[f[3].lstrip('+')]) if f[3][0] != '-' else list(AXES[f[3]])
        rules[pattern] = rule
    return rules


FRONT_WORDS = ('hood', 'bonnet', 'windscreen', 'windshield', 'headlight', 'head_light', 'grille', 'grill', 'bumper_f',
               'front', 'nose')


def face_front(objs, front='auto'):
    """Turns a model about Z so its front faces -Y (the kit's convention: Unity's +Z). front: '-y' (as it is), '+y',
    '+x', '-x', or 'auto': the direction from the model's centre to the parts named like a front (hood, windscreen,
    headlight, grille, front). Returns a report line; with 'auto' and no such part the model is left as it came."""
    co, _ = tris_world(objs)
    centre = (co.min(axis=0) + co.max(axis=0)) / 2 if len(co) else np.zeros(3)      # turn about the bounds' centre
    if front == 'auto':
        named = [o for o in objs if any(w in o.name.lower() for w in FRONT_WORDS)]
        if not named:
            return 'front: no part named like a front (hood, windscreen, headlight, grille): left as imported; pass --front'
        d = tris_world(named)[0].mean(axis=0) - centre
        d[2] = 0
        k = int(np.argmax(np.abs(d[:2])))
        front = ('+' if d[k] > 0 else '-') + 'xy'[k]
        why = f'from {", ".join(o.name for o in named[:3])}'
    else:
        why = 'as given'
    turn_deg = {'-y': 0, '+y': 180, '+x': -90, '-x': 90}[front]
    if turn_deg:
        m = Matrix.Translation(Vector((centre[0], centre[1], 0))) @ Matrix.Rotation(math.radians(turn_deg), 4, 'Z') @ Matrix.Translation(Vector((-centre[0], -centre[1], 0)))
        for o in objs:
            o.data.transform(m)
            o.data.update()
    return f'front: {front} ({why}), turned {turn_deg} degrees to face -Y'


def main():
    a = kit.script_args()
    path = a['_'][0] if a['_'] else ''
    kit.reset()
    try:
        objs = import_model(path)
    except Exception as e:                       # a broken or foreign file: one line, not a traceback
        print(f'adopt: {os.path.basename(path)}: cannot read it as a model ({str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__})')
        sys.exit(2)
    if not objs:
        print(f'adopt: {os.path.basename(path)}: no mesh in it')
        sys.exit(2)
    print(face_front(objs, a.get('front') or 'auto'))
    rules = parse_rules([r for r in str(a.get('rules') or '').split(';') if r])
    found, rows = repivot(objs, rules)
    print(f'\n{path}: {len(objs)} mesh objects: {", ".join(sorted(o.name for o in objs))}')
    for r in rows:
        print(f"  {r['status']:<7} {r['part']:<24} {r['note']}")
    bad = sum(1 for r in rows if r['status'] != 'DONE')
    if a.get('json'):
        kit.write_json(a['json'], {'rows': rows, 'parts': {n: {k: v for k, v in f.items() if k != 'obj'} for n, f in found.items()}})
    if a.get('save'):
        bpy.ops.wm.save_as_mainfile(filepath=a['save'])
    print(f'{len(rows) - bad} of {len(rows)} parts re-pivoted' + (f'; {bad} cannot be (see above)' if bad else ''))
    sys.exit(1 if bad or not rows else 0)


if __name__ == '__main__':
    main()


# --- colours from the style profile -----------------------------------------------------------------------------------

def style_colour(K, role):
    """A colour for glass, lights or leaves from the game's style: Docs/ModelStyle.json `parts.<role>` when set, else
    the palette colour of the right hue (glass: the bluest, lifted toward white; lights: the warmest light one;
    leaves: the greens, a little desaturated), else a neutral default."""
    over = (K.style.get('parts') or {}).get(role)
    if over:
        return over
    pal = [kit.hex_rgb(h) for h in K.style.get('palette') or []]

    def lch(c):
        L, a, b = kit.oklab(c)
        return L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360

    def hexof(c):
        c = np.clip(c, 0, 1)
        return '#' + ''.join(f'{int(round(x * 255)):02x}' for x in c)
    if role == 'glass':
        cands = [c for c in pal if 200 <= lch(c)[2] <= 280 and lch(c)[1] > 0.03]
        return hexof(cands[0] * 0.45 + 0.55) if cands else '#bfdcea'
    if role == 'lights':
        cands = sorted([c for c in pal if 60 <= lch(c)[2] <= 110 and lch(c)[0] > 0.75], key=lambda c: -lch(c)[0])
        return hexof(cands[0] * 0.5 + 0.5) if cands else '#ffe7a8'
    if role == 'leaves':
        cands = [c for c in pal if 110 <= lch(c)[2] <= 175 and lch(c)[1] > 0.03]
        out = []
        for c in cands or [kit.hex_rgb('#6f9a58')]:
            grey = np.full(3, float(kit.luma(c)))
            base = c * 0.88 + grey * 0.12                            # a little less saturated than the swatch
            out += [hexof(base * f) for f in (0.9, 1.0, 1.07)]         # values: shade, mid, lit
        return out
    raise ValueError(f'no style colour for {role}')


# --- tiling materials (a built kit's own surfaces: plaster, shingles, planks, bark) ----------------------------------

def _noise(size, scale, rng, aniso=(1.0, 1.0)):
    """Tileable value noise in 0..1: random texels box-blurred with wrap-around (scale = blur radius in texels)."""
    a = rng.random((size, size)).astype(np.float32)
    a = kit.box_blur(a[..., None], max(1, scale * aniso[0]), wrap=True)[..., 0] if aniso[0] == aniso[1] else a
    if aniso[0] != aniso[1]:
        for axis, r in ((0, scale * aniso[0]), (1, scale * aniso[1])):
            a = _blur_axis(a, max(1, int(r)), axis)
    a -= a.min()
    return a / max(float(a.max()), 1e-6)


def _blur_axis(a, r, axis):
    c = np.cumsum(np.pad(a, [(r + 1, r) if i == axis else (0, 0) for i in range(2)], mode='wrap'), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def _normal_from_height(h, strength):
    gy, gx = np.gradient(h * strength)
    n = np.stack([-gx, -gy, np.ones_like(h)], axis=-1)       # OpenGL (+Y): rows run up the texture in Blender
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n * 0.5 + 0.5


def tiling_material(K, name, pattern, colours, metres=2.0, px=None, seed=1, props=None):
    """A tiling material drawn by numpy for a built kit, `metres` per tile at the scene's texel density (px chosen to
    land on it). pattern: plaster | shingles | planks | bark. colours: hexes (from the palette) the pattern varies
    between. Writes T_<Kit>_<name>_BaseMap / _Normal / _Mask and the sidecar (kind tiling). UV the mesh with
    kit.uv_box(obj, metres) (or a cylinder map for bark) so one UV unit is one tile."""
    rng = np.random.default_rng(seed)
    side = px or int(min(2048, max(128, kit.pow2(K.td * metres))))
    cols = [kit.hex_rgb(c) for c in colours]
    yy, xx = np.mgrid[0:side, 0:side].astype(np.float32) / side
    height = np.zeros((side, side), np.float32)
    idx = np.zeros((side, side), np.float32)                  # 0..1: which colour, blended
    smooth = 0.35
    if pattern == 'plaster':
        low = _noise(side, side // 10, rng)
        fine = _noise(side, 2, rng)
        idx = low
        height = fine * 0.6 + low * 0.4
        value = 0.975 + 0.035 * low + 0.025 * (fine - 0.5)       # a soft render, not stains
        smooth, strength = 0.25, 2.0
    elif pattern == 'shingles':
        rows = 8
        r = (yy * rows)
        row = np.floor(r)
        f = r - row                                             # 0 at a row's bottom edge, 1 at its top
        widths = rng.uniform(0.09, 0.16, (rows, 16))
        starts = np.cumsum(widths, axis=1) - widths
        rowi = row.astype(int) % rows
        shift = (rowi % 2) * 0.06
        x = (xx + shift) % 1.0
        tile = np.zeros_like(x)
        for i in range(rows):
            m = rowi == i
            edges = starts[i] / starts[i, -1] if starts[i, -1] > 0 else starts[i]
            tile[m] = np.searchsorted(np.append(edges, 1.0), x[m], side='right')
        tid = (tile * 7 + rowi * 13) % 17 / 16.0
        gap = np.zeros_like(x)
        for i in range(rows):
            m = rowi == i
            edges = np.append(starts[i] / starts[i, -1], 1.0)
            d = np.min(np.abs(x[m][:, None] - edges[None, :]), axis=1)
            gap[m] = np.clip(1 - d * side / 3.0, 0, 1)
        height = (1 - f) * 0.8 + 0.2 - gap * 0.5             # thick at the bottom edge, thin under the next row
        idx = tid
        shade = np.clip(f * 4, 0, 1)                            # the row above casts a soft shadow on the top
        value = (0.80 + 0.22 * shade) * (0.92 + 0.16 * tid) * (1 - 0.35 * gap)
        value *= 0.96 + 0.06 * _noise(side, 3, rng)
        smooth, strength = 0.3, 6.0
    elif pattern == 'planks':
        n = 6
        p = xx * n
        pid = np.floor(p)
        f = p - pid
        grain = _noise(side, 6, rng, aniso=(6.0, 0.4))
        seam = np.clip(1 - np.minimum(f, 1 - f) * side / n / 2.5, 0, 1)
        idx = (pid * 5 % n) / max(n - 1, 1)
        height = 0.7 + 0.3 * grain - 0.6 * seam
        value = (0.9 + 0.12 * grain) * (1 - 0.4 * seam) * (0.94 + 0.1 * ((pid * 7) % 5) / 4)
        smooth, strength = 0.3, 4.0
    elif pattern == 'bark':
        ridges = _noise(side, 4, rng, aniso=(14.0, 1.0))      # long vertical ridges
        cracks = _noise(side, 2, rng, aniso=(6.0, 0.6))
        height = ridges * 0.8 + cracks * 0.2
        idx = ridges
        value = 0.84 + 0.24 * height
        smooth, strength = 0.15, 8.0
    else:
        raise ValueError(f'pattern {pattern}: plaster, shingles, planks or bark')
    if len(cols) == 1:
        base = np.tile(cols[0], (side, side, 1))
    else:
        k = np.clip(idx, 0, 1) * (len(cols) - 1)
        i0 = np.floor(k).astype(int)
        i1 = np.minimum(i0 + 1, len(cols) - 1)
        w = (k - i0)[..., None]
        arr = np.array(cols)
        base = arr[i0] * (1 - w) + arr[i1] * w
    lab = kit.oklab(base.astype(np.float32))
    lab[..., 0] *= value
    alb = kit.clamp_albedo(np.clip(kit.oklab_inv(lab.astype(np.float32)), 0, 1))
    ao = np.clip(0.55 + 0.45 * height / max(float(height.max()), 1e-6), 0, 1)
    maps = {'albedo': alb, 'normal': _normal_from_height(height, strength), 'metallic': np.zeros((side, side), np.float32),
            'smoothness': np.clip(smooth + 0.1 * (height - 0.5), 0, 1).astype(np.float32), 'ao': ao.astype(np.float32)}
    p = {'size_m': metres, 'aniso': 8}
    p.update(props or {})
    out = kit.write_material(K.out, K.kit, name, maps, K.style, kind='tiling', props=p)
    out['metres'] = metres
    return out


def uv_cylinder(obj, metres, radius=None):
    """Tiling UVs for a trunk or a limb built round its local Z axis (call before moving it into place): u round the
    axis, v up it, both in tiles of `metres`, so the bark keeps one density as the trunk tapers (each vertex's own
    distance from the axis; `radius` fixes one). End caps get a planar map. Seams stay where the angle wraps."""
    me = obj.data
    layer = kit.uv_layer(obj)
    for poly in me.polygons:
        if abs(poly.normal.z) > 0.7:
            for li in poly.loop_indices:
                v = me.vertices[me.loops[li].vertex_index].co
                layer.uv[li].vector = (v.x / metres, v.y / metres)
            continue
        us = [math.atan2(me.vertices[me.loops[li].vertex_index].co.y, me.vertices[me.loops[li].vertex_index].co.x)
              for li in poly.loop_indices]
        ref = us[0]
        for li, u in zip(poly.loop_indices, us):
            if u - ref > math.pi:
                u -= 2 * math.pi
            elif ref - u > math.pi:
                u += 2 * math.pi
            v = me.vertices[me.loops[li].vertex_index].co
            r = radius if radius else max(math.hypot(v.x, v.y), 0.01)     # per vertex: a tapering trunk keeps its density
            layer.uv[li].vector = (u * r / metres, v.z / metres)
    return obj


# --- detail helpers (hard-surface and architectural detail a store asset has) -----------------------------------------

def panel_inset(pal, name, face_size, centre, normal_axis, depth=0.01, border=0.04, paint='dark'):
    """A recessed panel line: a thin frame of four strips, `depth` deep, to cut into a face (kit.cut) or to union
    standing proud. face_size (w, h) on the plane square to normal_axis ('x' | 'y' | 'z'), centred on `centre`."""
    w, h = face_size
    t = 0.008
    k = 'xyz'.index(normal_axis[-1])
    a, b = [i for i in range(3) if i != k]
    strips = []
    for dw, dh, ow, oh in ((w, t, 0, h / 2 - t / 2), (w, t, 0, -h / 2 + t / 2), (t, h, w / 2 - t / 2, 0), (t, h, -w / 2 + t / 2, 0)):
        size = [0, 0, 0]
        size[a], size[b], size[k] = dw - 2 * border * (dw > t), dh - 2 * border * (dh > t), depth * 2
        loc = list(centre)
        loc[a] += ow - (border if ow > 0 else -border if ow < 0 else 0)
        loc[b] += oh - (border if oh > 0 else -border if oh < 0 else 0)
        strips.append(pal.paint(kit.box(name, tuple(size), tuple(loc), 'center'), paint))
    return kit.join(strips, name)


def trim_strip(pal, name, start, end, width=0.04, proud=0.012, paint='dark', normal='y'):
    """A strip of trim between two points on a face, `proud` out along `normal` (sign from the axis string, '-y')."""
    a, b = Vector(start), Vector(end)
    d = b - a
    k = 'xyz'.index(normal[-1])
    size = [abs(d.x) or width, abs(d.y) or width, abs(d.z) or width]
    size[k] = proud * 2
    return pal.paint(kit.box(name, tuple(size), tuple((a + b) / 2), 'center'), paint)


def rivet_row(pal, name, start, end, count, radius=0.008, normal='y', paint='metal', segments=6):
    """`count` rivet heads (8-sided studs) evenly between two points, facing along `normal` ('-y', 'x', ...)."""
    a, b = Vector(start), Vector(end)
    sgn = -1 if normal.startswith('-') else 1
    k = 'xyz'.index(normal[-1])
    out = []
    for i in range(count):
        p = a + (b - a) * (i / max(count - 1, 1))
        c = kit.cylinder(name, radius, radius * 1.2, segments, (0, 0, 0), axis='xyz'[k] if k != 2 else 'z')
        c.data.transform(Matrix.Translation(p + Vector([sgn * radius * 0.4 if j == k else 0 for j in range(3)])))
        out.append(pal.paint(c, paint))
    return kit.join(out, name)


def shingle_rows(pal, name, width, slope_len, rows, thick=0.02, paint='roof', overhang=0.0, jitter=0.0, seed=2):
    """Stepped shingle rows for a roof plane, built flat (x across, y down the slope, z up) and then placed by the
    caller: each row a slab `thick` deep overlapping the one below, its lower edge a little thicker."""
    rng = random.Random(seed)
    out = []
    step = slope_len / rows
    for i in range(rows):
        y0 = i * step
        z = (rows - i) * thick * 0.5
        s = kit.box(name, (width + 2 * overhang, step * 1.35, thick), (0, y0 + step * 0.6, z + rng.uniform(-jitter, jitter)), 'center')
        out.append(pal.paint(s, paint))
    return kit.join(out, name)


def hinge_knuckles(pal, name, axis_point, axis='z', length=0.1, radius=0.012, count=2, span=1.8, paint='metal'):
    """Butt-hinge knuckles on a hinge line: `count` short cylinders spread over `span` metres along the axis."""
    p = Vector(axis_point)
    out = []
    for i in range(count):
        c = kit.cylinder(name, radius, length, 10, (0, 0, 0))
        off = (i / max(count - 1, 1) - 0.5) * (span - length) if count > 1 else 0.0
        c.data.transform(Matrix.Translation(p + Vector((0, 0, off + span / 2 - length / 2 if axis == 'z' else 0))))
        out.append(pal.paint(c, paint))
    return kit.join(out, name)


def handle(pal, name, at, normal='-y', length=0.13, reach=0.05, paint='metal'):
    """A lever handle: a rose plate, a neck out along `normal` and a bar along the face."""
    k = 'xyz'.index(normal[-1])
    sgn = -1 if normal.startswith('-') else 1
    p = Vector(at)
    n = Vector([sgn if i == k else 0 for i in range(3)])
    side = Vector((1, 0, 0)) if k != 0 else Vector((0, 1, 0))
    rose = kit.box(name, tuple(0.05 if i != k else 0.012 for i in range(3)), tuple(p + n * 0.006), 'center')
    neck = kit.box(name, tuple(reach if i == k else 0.022 for i in range(3)), tuple(p + n * reach / 2), 'center')
    bar = kit.box(name, tuple(length if side[i] else (0.024 if i != k else 0.024) for i in range(3)),
                  tuple(p + n * reach - side * (length / 2 - 0.012)), 'center')
    return kit.join([pal.paint(o, paint) for o in (rose, neck, bar)], name)


# --- trees: the far levels ----------------------------------------------------------------------------------------------

def impostor(K, name, src, materials, px=512, props=None):
    """A cross-billboard far LOD: the finished tree rendered (albedo and cutout, orthographic) from the front, the side
    and above into one atlas, and three quads (two crossed upright, one flat through the crown) that show it.
    Returns (object, material sidecar). The quads' normals lean out from the crown for soft shading."""
    scene = bpy.context.scene
    hidden = [o for o in scene.objects if o is not src and not o.hide_render]
    for o in hidden:
        o.hide_render = True
    co = np.array([v.co[:] for v in src.data.vertices])
    lo, hi = co.min(axis=0), co.max(axis=0)
    centre = (lo + hi) / 2
    # albedo materials: emission of the base map, transparent where the cutout says
    saved = []
    for slot in src.material_slots:
        mat = slot.material
        side, folder = materials[mat.name]
        saved.append((slot, mat))
        m = bpy.data.materials.new(mat.name + '_imp')
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        img = nt.nodes.new('ShaderNodeTexImage')
        img.image = bpy.data.images.load(os.path.join(folder, side['base_map']), check_existing=True)
        img.image.alpha_mode = 'CHANNEL_PACKED'
        img.interpolation = 'Closest' if side.get('kind') == 'palette' else 'Linear'
        emit = nt.nodes.new('ShaderNodeEmission')
        nt.links.new(img.outputs['Color'], emit.inputs['Color'])
        if side.get('alpha_clip'):
            gt = nt.nodes.new('ShaderNodeMath')
            gt.operation = 'GREATER_THAN'
            gt.inputs[1].default_value = side.get('cutoff', 0.5)
            nt.links.new(img.outputs['Alpha'], gt.inputs[0])
            tr = nt.nodes.new('ShaderNodeBsdfTransparent')
            mix = nt.nodes.new('ShaderNodeMixShader')
            nt.links.new(gt.outputs['Value'], mix.inputs['Fac'])
            nt.links.new(tr.outputs['BSDF'], mix.inputs[1])
            nt.links.new(emit.outputs['Emission'], mix.inputs[2])
            nt.links.new(mix.outputs['Shader'], out.inputs['Surface'])
        else:
            nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])
        slot.material = m
    s = scene
    s.render.engine = 'CYCLES'
    s.cycles.device = 'CPU'
    s.cycles.samples = 16
    s.cycles.use_denoising = False
    s.render.film_transparent = True
    s.view_settings.view_transform = 'Standard'
    s.render.image_settings.file_format = 'PNG'
    s.render.image_settings.color_mode = 'RGBA'
    cam = bpy.data.objects.new('imp_cam', bpy.data.cameras.new('imp_cam'))
    kit.link(cam)
    cam.data.type = 'ORTHO'
    s.camera = cam
    tmp = os.path.join(K.out, f'.{name}_view.png')
    views = []
    w, d, h = hi - lo
    # front (looking +Y), side (looking -X), top (looking down): each framed on the tree's bounds
    for label, (rx, ry, rz), (ex, ey), pos in (('front', (90, 0, 0), (w, h), (centre[0], lo[1] - 10, centre[2])),
                                              ('side', (90, 0, 90), (d, h), (hi[0] + 10, centre[1], centre[2])),
                                              ('top', (0, 0, 0), (w, d), (centre[0], centre[1], hi[2] + 10))):
        cw, ch = (px // 2, px) if label != 'top' else (px, px)
        s.render.resolution_x, s.render.resolution_y = cw, ch
        cam.rotation_euler = tuple(math.radians(a) for a in (rx, ry, rz))
        cam.location = pos
        # an orthographic camera's scale spans the image's longer side
        cam.data.ortho_scale = (max(ex * ch / cw, ey) if ch > cw else max(ex, ey)) * 1.02
        cam.data.clip_end = 100
        s.render.filepath = tmp
        bpy.context.view_layer.update()
        bpy.ops.render.render(write_still=True)
        views.append((label, kit.load_image(tmp), cam.data.ortho_scale, cw, ch))
    os.remove(tmp)
    bpy.data.objects.remove(cam, do_unlink=True)
    for slot, mat in saved:
        slot.material = mat
    for o in hidden:
        o.hide_render = False
    # the atlas: [front px/2 x px][side px/2 x px][top px x px] -> px*2 x px
    atlas = np.zeros((px, px * 2, 4), np.float32)
    x0 = 0
    for label, img, scale, cw, ch in views:
        atlas[:ch, x0:x0 + cw] = img[:ch, :cw]
        x0 += cw
    alpha = (atlas[..., 3] > 0.5).astype(np.float32)
    rgb = kit.dilate(atlas[..., :3], alpha > 0.5, rounds=16)
    maps = {'albedo': kit.clamp_albedo(np.clip(rgb, 0, 1)), 'alpha': alpha,
            'metallic': np.zeros(alpha.shape, np.float32), 'smoothness': np.full(alpha.shape, 0.25, np.float32),
            'ao': np.ones(alpha.shape, np.float32)}
    p = {'alpha_clip': True, 'cutoff': 0.5, 'double_sided': True, 'preserve_coverage': True}
    p.update(props or {})
    side_m = kit.write_material(K.out, K.kit, name, maps, K.style, kind='trim', props=p)
    # the quads, each showing what its camera saw (the camera framed `scale` metres on the cell's taller side)
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new('UVMap')
    W = px * 2.0
    x0 = 0
    for label, img, scale, cw, ch in views:
        half_w = scale * (cw / max(cw, ch)) / 2
        half_h = scale * (ch / max(cw, ch)) / 2
        u0, u1 = x0 / W, (x0 + cw) / W
        v0, v1 = 0.0, ch / px
        c = centre
        if label == 'front':
            pts = [(c[0] - half_w, c[1], c[2] - half_h), (c[0] + half_w, c[1], c[2] - half_h), (c[0] + half_w, c[1], c[2] + half_h), (c[0] - half_w, c[1], c[2] + half_h)]
        elif label == 'side':
            pts = [(c[0], c[1] - half_w, c[2] - half_h), (c[0], c[1] + half_w, c[2] - half_h), (c[0], c[1] + half_w, c[2] + half_h), (c[0], c[1] - half_w, c[2] + half_h)]
        else:
            z = lo[2] + (hi[2] - lo[2]) * 0.68
            pts = [(c[0] - half_w, c[1] - half_h, z), (c[0] + half_w, c[1] - half_h, z), (c[0] + half_w, c[1] + half_h, z), (c[0] - half_w, c[1] + half_h, z)]
        vs = [bm.verts.new(p) for p in pts]
        f = bm.faces.new(vs)
        for loop, (u, v) in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
            loop[uvl].uv = (u, v)
        x0 += cw
    obj = kit.new_object(name, bm)
    me = obj.data
    vco = np.array([v.co[:] for v in me.vertices])
    n = vco - np.array([centre[0], centre[1], lo[2] + (hi[2] - lo[2]) * 0.45])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
    me.shade_smooth()
    me.normals_split_custom_set_from_vertices([tuple(v) for v in n])
    kit.single_material(obj, side_m['name'][2:])
    return obj, side_m


def crown_blob(name, centre, radii, lumps=7, seed=4):
    """An opaque crown for a phone's last LOD (alpha-tested cards cost overdraw there): a low icosphere pushed out
    into a few lumps. Paint it with a palette leaf colour."""
    rng = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0)
    bumps = [Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-0.3, 1))).normalized() for _ in range(lumps)]
    for v in bm.verts:
        d = v.co.normalized()
        k = 1.0 + 0.18 * max(d.dot(b) for b in bumps)
        v.co = Vector((centre[0] + d.x * radii[0] * k, centre[1] + d.y * radii[1] * k, centre[2] + d.z * radii[2] * k))
    return kit.new_object(name, bm)
