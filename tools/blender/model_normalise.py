"""forge-models: a downloaded asset brought to the kit's one shape (models.py get writes the job file and runs this).

    blender -b --factory-startup --disable-autoexec --python model_normalise.py -- --job <job.json>

kind "model":    glTF -> one object, real-world scale, pivot at the centre of its base, LOD0 inside the class budget,
                 LODs, a convex collider, maps repacked for URP Lit (BaseMap, Normal, Mask = R metallic, G occlusion,
                 A smoothness) at the scene's texel density, restyled by the game's Docs/ModelStyle.json, FBX + sidecars.
kind "material": a tiling texture set -> the same three PNGs and a material sidecar (UVs in metres on the mesh,
                 tiling = 1 / the set's real size).
The download is data only: nothing in it is run, and Blender starts without its own startup file or auto-run scripts.
"""
import json, math, os, re, sys, time
sys.dont_write_bytecode = True       # no __pycache__ in the kit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, bmesh
import numpy as np
from mathutils import Matrix
import model_kit as kit


def auto_class(dims):
    longest = max(dims)
    return 'small_prop' if longest < 0.6 else 'medium_prop' if longest < 1.6 else 'large_prop'


def gltf_materials(path):
    """{material name: {'color', 'normal', 'orm', 'occlusion', 'emissive': file paths or None, 'alpha': mode,
    'cutoff', 'double_sided', factors}} from the .gltf JSON itself (never from Blender's node tree). An _arm / _orm
    metallicRoughness file also gives the occlusion (its R) when the material names no occlusionTexture."""
    with open(path, encoding='utf-8') as f:
        g = json.load(f)
    base = os.path.dirname(path)

    def uri(ref):
        if not ref:
            return None
        tex = g['textures'][ref['index']]
        src = tex.get('source')
        if src is None:
            return None
        u = g['images'][src].get('uri')
        if not u or u.startswith('data:'):
            return None
        p = os.path.normpath(os.path.join(base, u.replace('%20', ' ')))
        return p if p.startswith(os.path.normpath(base) + os.sep) and os.path.isfile(p) else None
    out = {}
    packed = re.compile(r'(^|[_\-.])(arm|orm)([_\-.]|$)', re.I)
    for i, m in enumerate(g.get('materials', [])):
        pbr = m.get('pbrMetallicRoughness', {})
        orm = uri(pbr.get('metallicRoughnessTexture'))
        occ = uri(m.get('occlusionTexture'))
        if not occ and orm and packed.search(os.path.splitext(os.path.basename(orm))[0]):
            occ = orm
        out[m.get('name') or f'material_{i}'] = {
            'color': uri(pbr.get('baseColorTexture')), 'orm': orm,
            'normal': uri(m.get('normalTexture')), 'occlusion': occ,
            'emissive': uri(m.get('emissiveTexture')), 'alpha': m.get('alphaMode', 'OPAQUE'),
            'cutoff': m.get('alphaCutoff', 0.5),
            # two-sided only where a cutout needs it (leaves, grilles): an opaque closed prop renders its back faces for nothing
            'double_sided': bool(m.get('doubleSided', False)) and m.get('alphaMode', 'OPAQUE') in ('MASK', 'BLEND'),
            'color_factor': pbr.get('baseColorFactor', [1, 1, 1, 1]), 'metallic_factor': pbr.get('metallicFactor', 1.0),
            'roughness_factor': pbr.get('roughnessFactor', 1.0)}
    return out


def one_object(name):
    """Every mesh in the scene, transforms applied, joined; everything else removed."""
    meshes = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.polygons)]
    for o in meshes:
        if o.data.users > 1:
            o.data = o.data.copy()
    world = {o: o.matrix_world.copy() for o in meshes}
    for o in meshes:
        o.parent = None
        o.matrix_world = Matrix.Identity(4)
        o.data.transform(world[o])
        if world[o].determinant() < 0:
            o.data.flip_normals()
    for o in [o for o in bpy.data.objects if o not in meshes]:
        bpy.data.objects.remove(o, do_unlink=True)
    if not meshes:
        raise ValueError('no mesh in the file')
    return kit.join(meshes, name)


def tidy(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-6)
    seen, twins = set(), []                                  # two faces on the same corners: the FBX keeps one (G19)
    for f in bm.faces:
        k = frozenset(f.verts)
        if k in seen:
            twins.append(f)
        seen.add(k)
    if twins:
        bmesh.ops.delete(bm, geom=twins, context='FACES_ONLY')
    edges = [e for e in bm.edges if not e.link_faces]       # loose edges and points never render (gate G6)
    if edges:
        bmesh.ops.delete(bm, geom=edges, context='EDGES')
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def reduce_to(obj, budget):
    """LOD0 inside the class budget by edge collapse; True when it had to."""
    n = kit.tri_count(obj)
    if n <= budget:
        return False
    for _ in range(3):
        m = obj.modifiers.new('budget', 'DECIMATE')
        m.ratio = max(0.02, budget / kit.tri_count(obj) * 0.97)
        m.use_collapse_triangulate = True
        kit.apply_modifiers(obj)
        if kit.tri_count(obj) <= budget:
            break
    obj.data.shade_smooth()
    obj.data.set_sharp_from_angle(angle=math.radians(50))
    return True


FIT_MAX = 0.05      # a realistic scan's albedo is fitted into 30-240 sRGB only when at most this share is outside


def band_boxes(obj, bands=3):
    """A compound collider for a model whose hull is too dense: one box per height band, each round the vertices in
    its band (a narrow top does not take the base's width)."""
    co = kit.mesh_arrays(obj.data)[0].reshape(-1, 3)
    lo, hi = co.min(0), co.max(0)
    edges = np.linspace(lo[2], hi[2], bands + 1)
    boxes = []
    for k in range(bands):
        sel = co[(co[:, 2] >= edges[k] - 1e-6) & (co[:, 2] <= edges[k + 1] + 1e-6)]
        if len(sel) < 3:
            continue
        a, b = sel.min(0), sel.max(0)
        a[2], b[2] = edges[k], edges[k + 1]
        if min(b - a) < 0.01:
            b = np.maximum(b, a + 0.01)
        boxes.append((tuple(a), tuple(b)))
    return kit.collider_boxes(obj.name, boxes) if boxes else [kit.collider_box(obj)]


def channel(path, size, index=0):
    return kit.resize(kit.load_image(path), size)[..., index] if path else None


def texture_px(target_td, ratio, limit):
    """The power-of-two side nearest the wanted density: px = density / sqrt(uv area / surface)."""
    ideal = target_td / math.sqrt(ratio) if ratio > 0 else limit
    return int(min(limit, max(128, kit.pow2(ideal))))


def slot_maps(s, px):
    """One glTF material's maps at px x px (sRGB colour, the rest linear data); a material with no colour texture
    (a flat baseColorFactor) gets flat maps from its factors."""
    factor = s.get('color_factor', [1, 1, 1, 1])
    if s.get('color'):
        col = kit.resize(kit.load_image(s['color']), px)
        albedo = np.clip(col[..., :3] * np.array(factor[:3], np.float32), 0, 1)
        alpha = col[..., 3] if s.get('alpha') in ('MASK', 'BLEND') else None
    else:                                          # glTF factors are linear: the base map is sRGB
        albedo = np.tile(kit.to_srgb(np.array(factor[:3], np.float32)), (px, px, 1)).astype(np.float32)
        alpha = None
    orm = kit.resize(kit.load_image(s['orm']), px) if s.get('orm') else None
    occ = kit.resize(kit.load_image(s['occlusion']), px)[..., 0] if s.get('occlusion') else None
    mf, rf = float(s.get('metallic_factor', 1.0)), float(s.get('roughness_factor', 1.0))
    flat = not s.get('color') and orm is None
    maps = {'albedo': albedo,
            'normal': kit.resize(kit.load_image(s['normal']), px)[..., :3] if s.get('normal') else None,
            'metallic': orm[..., 2] * mf if orm is not None else (np.full((px, px), mf, np.float32) if flat else None),
            'smoothness': 1.0 - orm[..., 1] * rf if orm is not None else (np.full((px, px), 1.0 - rf, np.float32) if flat else None),
            'ao': occ,
            'emission': kit.resize(kit.load_image(s['emissive']), px)[..., :3] if s.get('emissive') else None,
            'alpha': alpha}
    if maps['normal'] is not None:                 # resized normals are unit length again
        v = maps['normal'] * 2 - 1
        maps['normal'] = v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-6) * 0.5 + 0.5
    return maps


DEFAULTS = {'albedo': (0.5, 0.5, 0.5), 'normal': (0.5, 0.5, 1.0), 'metallic': 0.0, 'smoothness': 0.5, 'ao': 1.0,
            'emission': (0.0, 0.0, 0.0), 'alpha': 1.0}


def atlas(obj, mats, td, cap):
    """More material slots than the class allows: every slot's maps packed into one atlas and each face's UVs moved
    into its slot's cell. mats: [(slot name, glTF material, uv area / surface)] in slot order. Textured slots get
    equal grid cells; flat-colour slots share one cell in stripes. A face whose UVs sit in another whole tile is
    shifted by that tile; a face that crosses a tile border cannot be moved (a repeating texture): refused. A BLEND
    (glass) slot becomes opaque, keeping its colour; a MASK slot keeps its alpha. Returns (maps, props, note)."""
    me = obj.data
    textured = [k for k, m in enumerate(mats) if m[1].get('color')]
    flat = [k for k, m in enumerate(mats) if not m[1].get('color')]
    cells = len(textured) + (1 if flat else 0)
    g = int(math.ceil(math.sqrt(cells)))
    want = max([texture_px(td, mats[k][2], 4096) for k in textured] or [128])
    side = int(min(cap, max(256, 1 << int(math.ceil(math.log2(want * g))))))
    C = side // g
    pad = max(2, C // 64)
    inner = C - 2 * pad
    # each slot's rectangle in texels (x0, y0, w, h): rows are v (row 0 at v = 0)
    rects, fills = {}, {}                          # UV rectangle, and the texels it fills (with its gutter)
    for n, k in enumerate(textured):
        x0, y0 = (n % g) * C, (n // g) * C
        rects[k], fills[k] = (x0 + pad, y0 + pad, inner, inner), (x0, y0, C, C)
    if flat:
        n = len(textured)
        x0, y0 = (n % g) * C, (n // g) * C
        h = C // len(flat)
        for j, k in enumerate(flat):
            sp = max(1, min(pad, h // 4))
            rects[k], fills[k] = (x0 + pad, y0 + j * h + sp, inner, max(1, h - 2 * sp)), (x0, y0 + j * h, C, h)
    # the UVs, per polygon
    layer = me.uv_layers.active or me.uv_layers[0]
    n_loops, n_polys = len(me.loops), len(me.polygons)
    uvs = np.empty(n_loops * 2, np.float32)
    layer.uv.foreach_get('vector', uvs)
    uvs = uvs.reshape(-1, 2).astype(np.float64)
    start = np.empty(n_polys, np.int32)
    total = np.empty(n_polys, np.int32)
    mat = np.empty(n_polys, np.int32)
    me.polygons.foreach_get('loop_start', start)
    me.polygons.foreach_get('loop_total', total)
    me.polygons.foreach_get('material_index', mat)
    order = np.argsort(start)
    owner = np.repeat(np.arange(n_polys)[order], total[order])
    pmin = np.stack([np.minimum.reduceat(uvs[start[order][0]:, a], start[order] - start[order][0]) for a in (0, 1)], 1)
    pmax = np.stack([np.maximum.reduceat(uvs[start[order][0]:, a], start[order] - start[order][0]) for a in (0, 1)], 1)
    tile = np.empty((n_polys, 2))
    tile[order] = np.floor(pmin + 1e-4)
    cross = np.zeros(n_polys, bool)
    cross[order] = ((pmax - np.floor(pmin + 1e-4)) > 1.0 + 1e-3).any(1)
    slot_of = {}                                   # material index -> k
    names = [m.name if m else '' for m in me.materials]
    for k, (name, s, _) in enumerate(mats):
        slot_of[names.index(name)] = k
    for mi_, k in slot_of.items():
        if k in textured and cross[mat == mi_].any():
            raise ValueError(f'material "{mats[k][0]}": {int(cross[mat == mi_].sum())} faces repeat its texture across '
                             f'a UV tile border, so it cannot share an atlas with the other {len(mats) - 1} materials')
    local = np.clip(uvs - tile[owner], 0.0, 1.0)
    new = uvs.copy()
    for mi_, k in slot_of.items():
        x0, y0, w, h = rects[k]
        sel = mat[owner] == mi_
        new[sel, 0] = (x0 + local[sel, 0] * w) / side
        new[sel, 1] = (y0 + local[sel, 1] * h) / side
    layer.uv.foreach_set('vector', new.astype(np.float32).ravel())
    for p in me.polygons:
        p.material_index = 0
    # the maps, cell by cell (each cell edge-padded into its gutter)
    per = {k: slot_maps(mats[k][1], inner if k in textured else 4) for k in range(len(mats))}
    glass = [mats[k][0] for k in range(len(mats)) if mats[k][1].get('alpha') == 'BLEND']
    for k in range(len(mats)):
        if mats[k][1].get('alpha') != 'BLEND':
            continue
        # opaque glass reads as glass only dark and glossy: its own hue, a third of its lightness (inside G15's 30 sRGB)
        alb = per[k]['albedo']
        tint = np.clip(alb.reshape(-1, 3).mean(0) * 0.35, 0.13, 0.3).astype(np.float32)
        shape = alb.shape[:2]
        per[k]['albedo'] = np.broadcast_to(tint, shape + (3,)).copy()
        per[k]['smoothness'] = np.full(shape, 0.92, np.float32)
        per[k]['metallic'] = np.zeros(shape, np.float32)
    keys = [key for key in DEFAULTS if key == 'albedo' or any(per[k].get(key) is not None for k in per)]
    if not any(mats[k][1].get('alpha') == 'MASK' and per[k].get('alpha') is not None for k in per):
        keys = [key for key in keys if key != 'alpha']
    out = {}
    for key in keys:
        d = np.array(DEFAULTS[key], np.float32)
        img = np.zeros((side, side) + d.shape, np.float32) + d
        for k in range(len(mats)):
            a = per[k].get(key)
            if key == 'alpha' and mats[k][1].get('alpha') != 'MASK':
                a = None                                   # glass and opaque: alpha 1
            if a is None:
                continue
            fx, fy, fw, fh = fills[k]
            if k in flat:
                img[fy:fy + fh, fx:fx + fw] = a.reshape(-1, *d.shape)[0]
            else:
                a = a.reshape(a.shape[0], a.shape[1], *d.shape)
                img[fy:fy + fh, fx:fx + fw] = np.pad(a, ((pad, pad), (pad, pad)) + ((0, 0),) * d.ndim, mode='edge')
        out[key] = img
    for key in DEFAULTS:
        out.setdefault(key, None)
    mask = next((mats[k][1] for k in range(len(mats)) if mats[k][1].get('alpha') == 'MASK'), None)
    props = {'cutoff': mask.get('cutoff', 0.5) if mask else 0.5, 'double_sided': bool(mask and mask.get('double_sided'))}
    note = f'{len(mats)} materials merged into one {side} px atlas ({g}x{g} cells)' + \
           (f"; glass made opaque, dark and glossy ({', '.join(glass)})" if glass else '')
    return out, props, note


def model(job):
    style = kit.load_style(job.get('game'))
    mode = job.get('mode') or style['mode']
    platform = job.get('platform') or style['platform']
    notes = []
    kit.reset()
    with kit.step('import'):
        bpy.ops.import_scene.gltf(filepath=job['gltf'], merge_vertices=True)
        src = gltf_materials(job['gltf'])
        obj = one_object(job['name'])
        tidy(obj)
    lo, hi = kit.bounds(obj)
    dims = [hi[i] - lo[i] for i in range(3)]
    tris_in = kit.tri_count(obj)
    want = [d / 1000.0 for d in job.get('dims_mm') or []]
    if len(want) == 3 and min(dims) > 0:
        factor = float(np.median([w / d for w, d in zip(sorted(want), sorted(dims))]))
        if abs(factor - 1.0) > 0.02:                    # the source's own dimensions are the truth
            obj.data.transform(Matrix.Scale(factor, 4))
            notes.append(f'scaled x{factor:.4f} to the source dimensions')
            lo, hi = kit.bounds(obj)
            dims = [hi[i] - lo[i] for i in range(3)]
    cls = job.get('class') or auto_class(dims)
    budget = kit.tri_budget(cls, mode, platform)
    source = {'tris': tris_in, 'reduction': 1.0}
    with kit.step('LOD0 to budget'):
        if tris_in > budget:
            whole = kit.duplicate(obj, 'forge_source')
            reduce_to(obj, budget)
            notes.append(f'LOD0 reduced {tris_in} -> {kit.tri_count(obj)} tris ({cls} budget {budget})')
            # what the cut cost: outline on three axes and surface distance, LOD0 against the source as it came
            source.update({'reduction': round(tris_in / max(kit.tri_count(obj), 1), 2),
                           'iou': round(kit.silhouette_iou(whole, obj, 512), 4)})
            source.update({'distance_' + k: v for k, v in kit.surface_distance(whole, obj).items()})
            bpy.data.objects.remove(whole, do_unlink=True)
            if source['reduction'] > 10:
                notes.append(f"LOD0 is {source['reduction']:.0f}x fewer triangles than the source: pick a lighter asset (gate G24)")
    tidy(obj)                                       # what the collapse left loose
    kit.set_pivot(obj, 'base')
    lo, hi = kit.bounds(obj)

    # one texture set per material slot that has faces; more slots than the class allows share one atlas
    co, uv, mi, _ = kit.mesh_arrays(obj.data)
    if uv is None:
        raise ValueError('the model has no UVs')
    area, ua = kit.tri_area(co), kit.uv_area(uv)
    slots = [m.name if m else '' for m in obj.data.materials]
    used = [i for i in range(len(slots)) if (mi == i).any()]
    cap = min(int(job.get('res_px') or 1024), kit.TEXTURE_PX[cls][0])
    td = kit.texel_density(style, 'pc')

    def src_of(i):
        return src.get(slots[i]) or src.get(slots[i].rsplit('.', 1)[0]) or {}

    def ratio_of(sel):
        sel = sel & (area > 1e-10) & (ua > 1e-12)
        return float(ua[sel].sum() / area[sel].sum()) if sel.any() else 0.0
    flat_slots = [slots[i] for i in used if not src_of(i).get('color')]
    if flat_slots:
        notes.append(f"flat base colour from the material's factor for {', '.join(flat_slots)} (no colour texture)")
    groups = []                                   # (material name, faces' material index or None for all, maps, props)
    if len(used) > kit.MATERIAL_SLOTS[cls]:
        with kit.step(f'atlas of {len(used)} materials'):
            maps, props, note = atlas(obj, [(slots[i], src_of(i), ratio_of(mi == i)) for i in used], td, kit.TEXTURE_PX[cls][0])
        notes.append(note)
        co, uv, mi, _ = kit.mesh_arrays(obj.data)     # the UVs moved into the cells; one slot now
        groups.append((job['name'], None, maps, props))
    else:
        for n, i in enumerate(used):
            s = src_of(i)
            px = texture_px(td, ratio_of(mi == i), cap) if s.get('color') else 128
            groups.append((job['name'] if len(used) == 1 else f"{job['name']}_{n}", i, None, (s, px)))
    sides = []
    for mname, i, maps, props in groups:
        if maps is None:
            s, px = props
            with kit.step(f'read {mname} {px}px'):
                maps = slot_maps(s, px)
            props = {'cutoff': s.get('cutoff', 0.5), 'double_sided': s.get('double_sided', False)}
        sel = np.ones(len(mi), bool) if i is None else mi == i
        px = maps['albedo'].shape[0]
        with kit.step(f'maps {mname} {px}px'):
            light = kit.up_down_light(maps['albedo'], co, uv, sel)      # G16 on the scan as it came, before restyle
            suv = uv[sel] % 1.0 if float(uv.max()) > 1.001 or float(uv.min()) < -0.001 else uv[sel]
            zn = ((co[sel][..., 2:3] - lo.z) / max(hi.z - lo.z, 1e-6)).astype(np.float32)
            count, h, _ = kit.raster_uv(suv, px, attr=zn)
            height = None
            if not kit.neutral(style) and style['restyle']['gradient']:
                height = kit.dilate(h, count > 0, rounds=max(8, px // 64))[..., 0]
                height[(count == 0) & (height == 0)] = 0.5
            maps = kit.restyle_set(maps, style, height, wrap=False)
            if maps.get('alpha') is not None:
                # texels a cutout's alpha hides still bleed into the visible edge through mips and filtering: they take
                # the colour of their visible neighbours
                shown = maps['alpha'] >= props.get('cutoff', 0.5)
                if shown.any() and not shown.all():
                    maps['albedo'] = kit.dilate(maps['albedo'], shown, rounds=max(8, px // 64))
            if mode == 'realistic':
                # no real material is darker than 30 or brighter than 240 sRGB (gate G15). A scan only a little outside
                # (crevice blacks, a few blown highlights: at most FIT_MAX of the used texels) is brought inside by a
                # smooth curve, metal left as it is; a scan further outside is left as it came, so G15 fails it (its
                # capture or its material is wrong, and a curve would hide that)
                metal = maps['metallic'] > 0.5 if maps.get('metallic') is not None else np.zeros((px, px), bool)
                seen = (count > 0) & ~metal
                if maps.get('alpha') is not None:
                    seen &= maps['alpha'] >= props.get('cutoff', 0.5)
                if seen.any():
                    y = kit.luma(maps['albedo'])
                    share = float(((y < 30 / 255.0) | (y > 240 / 255.0))[seen].mean())
                    props['albedo_outside'] = round(share, 4)
                    if 0 < share <= FIT_MAX:
                        maps['albedo'], _ = kit.fit_albedo_range(maps['albedo'], ~metal)
                        props['albedo_fitted'] = True
                        if share >= 0.005:
                            notes.append(f'{mname}: albedo fitted into 30-240 sRGB ({share * 100:.1f}% of the used texels were outside)')
                    elif share > FIT_MAX:
                        notes.append(f'{mname}: {share * 100:.1f}% of the used texels outside 30-240 sRGB: over '
                                     f'{FIT_MAX * 100:.0f}%, not fitted (gate G15)')
            if light is not None:
                props['source_light'] = round(light, 3)
            side = kit.write_material(job['out'], job['kit'], mname, maps, style, kind='unique', props=props, cover=count > 0)
        sides.append((0 if i is None else i, side))
    if not kit.neutral(style):
        notes.append(f"restyled by Docs/ModelStyle.json ({kit.style_hash(style)})")
    # slots renamed to the sidecars' names, unused ones dropped
    keep = {i: bpy.data.materials.new(side['name'][2:]) for i, side in sides}
    remap = {i: n for n, i in enumerate(sorted(keep))}
    for p in obj.data.polygons:
        p.material_index = remap.get(p.material_index, 0)
    obj.data.materials.clear()
    for i in sorted(keep):
        obj.data.materials.append(keep[i])

    with kit.step('LODs and collider'):
        levels = job.get('lods')
        if levels is None:
            levels = kit.LOD_LEVELS[cls] if kit.tri_count(obj) >= kit.LOD_MIN_TRIS else 0
        lods = kit.make_lods(obj, levels, smooth_angle=50.0) if levels else []
        for lod in lods:                            # a collapse can leave a sliver the FBX round trip drops (G19)
            tidy(lod)
        ctype = job.get('collider') or 'convex'
        cols = [kit.collider_hull(obj)] if ctype == 'convex' else [kit.collider_box(obj)] if ctype == 'box' else []
        fallback = None
        if ctype == 'convex' and kit.tri_count(cols[0]) > 255:
            # a hull the collapse cannot bring under Unity's convex limit: boxes instead, one per height band (gate G18
            # shows the fallback as a WARN row)
            bpy.data.objects.remove(cols[0], do_unlink=True)
            cols, ctype = band_boxes(obj), 'box'
            fallback = f'{len(cols)} boxes by height band: the convex hull stayed over 255 triangles'
            notes.append('collider: ' + fallback)
    with kit.step('export'):
        side = kit.export_asset(job['out'], job['kit'], job['name'], obj, lods, cols, ctype, cls, mode, platform,
                                [s for _, s in sides], style, 'base', job.get('origin'), static=job.get('static', True),
                                uv_kind='unique', size_m=want or None,
                                extra={'shading': 'source', 'source': source,
                                       **({'collider_fallback': fallback} if fallback else {})})
    return {'sidecar': os.path.join(job['out'], side['fbx'][:-4] + '.model.json'), 'class': cls, 'tris_in': tris_in,
            'tris': [l['tris'] for l in side['lods']], 'dims_m': side['dims_m'], 'texel_density': side['texel_density'],
            'source': source, 'style_stats': [s.get('style_stats') for _, s in sides],
            'materials': [s['name'] for _, s in sides], 'notes': notes,
            'files': [side['fbx'], side['fbx'][:-4] + '.model.json'] + files_of([s for _, s in sides])}


def files_of(sides):
    out = []
    for s in sides:
        out += [s['name'] + '.material.json'] + [s[k] for k in ('base_map', 'normal_map', 'mask_map', 'emission_map') if s.get(k)]
    return out


def material(job):
    style = kit.load_style(job.get('game'))
    kit.reset()
    m = job['maps']
    size_m = float(job.get('size_m') or 2.0)
    td = kit.texel_density(style, 'pc')
    px = int(min(int(job.get('res_px') or 1024), max(256, kit.pow2(td * size_m))))
    with kit.step(f"maps {job['name']} {px}px"):
        col = kit.resize(kit.load_image(m['color']), px)
        arm = kit.resize(kit.load_image(m['arm']), px) if m.get('arm') else None
        rough = arm[..., 1] if arm is not None else channel(m.get('roughness'), px)
        maps = {'albedo': col[..., :3],
                'normal': kit.resize(kit.load_image(m['normal']), px)[..., :3] if m.get('normal') else None,
                'metallic': arm[..., 2] if arm is not None else channel(m.get('metallic'), px),
                'smoothness': 1.0 - rough if rough is not None else None,
                'ao': arm[..., 0] if arm is not None else channel(m.get('ao'), px),
                'emission': kit.resize(kit.load_image(m['emission']), px)[..., :3] if m.get('emission') else None,
                'alpha': channel(m.get('opacity'), px)}
        if maps['normal'] is not None:
            v = maps['normal'] * 2 - 1
            maps['normal'] = v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-6) * 0.5 + 0.5
        maps = kit.restyle_set(maps, style, None, wrap=True)
        side = kit.write_material(job['out'], job['kit'], job['name'], maps, style, kind='tiling',
                                  props={'tiling': [round(1.0 / size_m, 6)] * 2, 'size_m': size_m, 'aniso': 8,
                                         'origin': job.get('origin') or {}})
    notes = [f'{px} px over {size_m:g} m = {px / size_m:.0f} px/m']
    if not kit.neutral(style):
        notes.append(f'restyled by Docs/ModelStyle.json ({kit.style_hash(style)})')
    return {'sidecar': os.path.join(job['out'], side['name'] + '.material.json'), 'materials': [side['name']],
            'notes': notes, 'files': files_of([side]), 'style_stats': [side.get('style_stats')]}


def main():
    a = kit.script_args()
    job = kit.read_json(a['job'])
    os.makedirs(job['out'], exist_ok=True)
    t = time.time()
    result = model(job) if job['kind'] == 'model' else material(job)
    result['seconds'] = round(time.time() - t, 2)
    result['steps'] = kit.step.times
    kit.write_json(job['result'], result)


if __name__ == '__main__':
    main()
