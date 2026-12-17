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


def channel(path, size, index=0):
    return kit.resize(kit.load_image(path), size)[..., index] if path else None


def texture_px(target_td, ratio, limit):
    """The power-of-two side nearest the wanted density: px = density / sqrt(uv area / surface)."""
    ideal = target_td / math.sqrt(ratio) if ratio > 0 else limit
    return int(min(limit, max(128, kit.pow2(ideal))))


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
    kit.set_pivot(obj, 'base')
    lo, hi = kit.bounds(obj)

    # one texture set per material slot that has faces
    co, uv, mi, _ = kit.mesh_arrays(obj.data)
    if uv is None:
        raise ValueError('the model has no UVs')
    area, ua = kit.tri_area(co), kit.uv_area(uv)
    slots = [m.name if m else '' for m in obj.data.materials]
    used = [i for i in range(len(slots)) if (mi == i).any()]
    cap = min(int(job.get('res_px') or 1024), kit.TEXTURE_PX[cls][0])
    td = kit.texel_density(style, 'pc')
    sides = []
    for n, i in enumerate(used):
        s = src.get(slots[i]) or src.get(slots[i].rsplit('.', 1)[0]) or {}
        if not s.get('color'):
            raise ValueError(f'material "{slots[i]}" has no base colour texture file')
        sel = (mi == i) & (area > 1e-10) & (ua > 1e-12)
        ratio = float(ua[sel].sum() / area[sel].sum()) if sel.any() else 0.0
        px = texture_px(td, ratio, cap)
        mname = job['name'] if len(used) == 1 else f"{job['name']}_{n}"
        with kit.step(f'maps {mname} {px}px'):
            col = kit.resize(kit.load_image(s['color']), px)
            orm = kit.resize(kit.load_image(s['orm']), px) if s.get('orm') else None
            occ = kit.resize(kit.load_image(s['occlusion']), px)[..., 0] if s.get('occlusion') else None
            maps = {'albedo': np.clip(col[..., :3] * np.array(s.get('color_factor', [1, 1, 1, 1])[:3], np.float32), 0, 1),
                    'normal': kit.resize(kit.load_image(s['normal']), px)[..., :3] if s.get('normal') else None,
                    'metallic': orm[..., 2] * s.get('metallic_factor', 1.0) if orm is not None else None,
                    'smoothness': 1.0 - orm[..., 1] * s.get('roughness_factor', 1.0) if orm is not None else None,
                    'ao': occ if occ is not None else None,
                    'emission': kit.resize(kit.load_image(s['emissive']), px)[..., :3] if s.get('emissive') else None,
                    'alpha': col[..., 3] if s.get('alpha') in ('MASK', 'BLEND') else None}
            if maps['normal'] is not None:                       # resized normals are unit length again
                v = maps['normal'] * 2 - 1
                maps['normal'] = v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-6) * 0.5 + 0.5
            light = kit.up_down_light(maps['albedo'], co, uv, mi == i)      # G16 on the scan as it came, before restyle
            suv = uv[mi == i] % 1.0 if float(uv.max()) > 1.001 or float(uv.min()) < -0.001 else uv[mi == i]
            zn = ((co[mi == i][..., 2:3] - lo.z) / max(hi.z - lo.z, 1e-6)).astype(np.float32)
            count, h, _ = kit.raster_uv(suv, px, attr=zn)
            height = None
            if not kit.neutral(style) and style['restyle']['gradient']:
                height = kit.dilate(h, count > 0, rounds=max(8, px // 64))[..., 0]
                height[(count == 0) & (height == 0)] = 0.5
            maps = kit.restyle_set(maps, style, height, wrap=False)
            props = {'cutoff': s.get('cutoff', 0.5), 'double_sided': s.get('double_sided', False)}
            if light is not None:
                props['source_light'] = round(light, 3)
            side = kit.write_material(job['out'], job['kit'], mname, maps, style, kind='unique', props=props, cover=count > 0)
        sides.append((i, side))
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
        ctype = job.get('collider') or 'convex'
        cols = [kit.collider_hull(obj)] if ctype == 'convex' else [kit.collider_box(obj)] if ctype == 'box' else []
    with kit.step('export'):
        side = kit.export_asset(job['out'], job['kit'], job['name'], obj, lods, cols, ctype, cls, mode, platform,
                                [s for _, s in sides], style, 'base', job.get('origin'), static=job.get('static', True),
                                uv_kind='unique', size_m=want or None, extra={'shading': 'source', 'source': source})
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
