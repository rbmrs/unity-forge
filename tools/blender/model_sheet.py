"""forge-models: contact sheet of one asset, for the visual QA loop (gate G20).

    blender -b --factory-startup --python model_sheet.py -- --out <dir> <asset.model.json> [...]

One PNG per asset, <dir>/<Kit>_<Name>_sheet.png, eight tiles, each stamped with what it shows:
  final material from four cameras (front 3/4, back 3/4, eye level from 1.6 m, top 3/4) |
  clay (shading and bevels) | wireframe (LOD0) | UV checker (or the unlit base map for palette assets) |
  every LOD side by side with the colliders drawn in green.
The asset is read back from its FBX and PNGs, as Unity will get it. EEVEE; Cycles when EEVEE cannot start (no GPU).
"""
import math, os, sys, time
sys.dont_write_bytecode = True       # no __pycache__ in the kit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy
import numpy as np
from mathutils import Vector
import model_kit as kit
import model_parts as parts

TILE = 512


def flat_material(name, rgb, emission=False, roughness=0.6):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    if emission:
        n = nt.nodes.new('ShaderNodeEmission')
        n.inputs['Color'].default_value = (*rgb, 1)
        nt.links.new(n.outputs['Emission'], out.inputs['Surface'])
    else:
        n = nt.nodes.new('ShaderNodeBsdfPrincipled')
        n.inputs['Base Color'].default_value = (*rgb, 1)
        n.inputs['Roughness'].default_value = roughness
        nt.links.new(n.outputs['BSDF'], out.inputs['Surface'])
    return mat


def checker_material():
    img = bpy.data.images.new('forge_checker', 1024, 1024)
    img.generated_type = 'COLOR_GRID'
    mat = bpy.data.materials.new('forge_checker')
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    b = nt.nodes.new('ShaderNodeBsdfPrincipled')
    t = nt.nodes.new('ShaderNodeTexImage')
    t.image = img
    nt.links.new(t.outputs['Color'], b.inputs['Base Color'])
    nt.links.new(b.outputs['BSDF'], out.inputs['Surface'])
    return mat


def setup_scene():
    s = kit.reset()
    try:
        s.render.engine = 'BLENDER_EEVEE'
    except TypeError:
        s.render.engine = 'CYCLES'
    if s.render.engine == 'CYCLES':
        s.cycles.samples = 24
    else:
        s.eevee.taa_render_samples = 24
    s.render.resolution_x = s.render.resolution_y = TILE
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = 'PNG'
    s.render.film_transparent = False
    s.view_settings.view_transform = 'Standard'
    s.view_settings.look = 'None'
    s.render.use_stamp = True
    for a in dir(s.render):
        if a.startswith('use_stamp_'):
            setattr(s.render, a, False)
    s.render.use_stamp_note = True
    s.render.stamp_font_size = 15
    s.render.stamp_background = (0, 0, 0, 0.65)
    s.render.stamp_foreground = (1, 1, 1, 1)
    world = bpy.data.worlds.new('forge_world')
    if world.node_tree is None:
        world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
    bg.inputs['Color'].default_value = (0.55, 0.6, 0.68, 1)
    bg.inputs['Strength'].default_value = 0.9
    s.world = world
    sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN'))
    sun.data.energy = 3.2
    sun.data.angle = math.radians(4)
    sun.rotation_euler = (math.radians(52), 0, math.radians(-38))
    kit.link(sun)
    cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam'))
    cam.data.lens = 60
    kit.link(cam)
    s.camera = cam
    return s, cam


def aim(cam, centre, radius, azimuth, elevation, eye=None):
    """Camera on a sphere around the asset; eye = a fixed height in metres (how a player standing near it sees it)."""
    fov = 2 * math.atan(cam.data.sensor_width / 2 / cam.data.lens)
    dist = radius / math.sin(fov / 2) * 1.08
    az, el = math.radians(azimuth), math.radians(elevation)
    pos = centre + Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el))) * dist
    if eye is not None:
        flat = max(dist * 0.9, 1.2)
        pos = Vector((centre.x + math.sin(az) * flat, centre.y - math.cos(az) * flat, eye))
        d = (pos - centre).length
        cam.data.lens = min(60, cam.data.sensor_width / 2 / math.tan(math.asin(min(0.95, radius * 1.08 / d))))
    else:
        cam.data.lens = 60
    cam.location = pos
    cam.rotation_euler = (centre - pos).to_track_quat('-Z', 'Y').to_euler()
    cam.data.clip_start = max(0.01, dist / 200)
    cam.data.clip_end = dist * 20


def render(scene, path, note):
    scene.render.stamp_note_text = note
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return kit.load_image(path)[..., :3]


def sheet(sidecar, out_dir):
    t0 = time.time()
    scene, cam = setup_scene()
    a = parts.sheet_view(sidecar) if kit.read_json(sidecar).get('assembly') else kit.load_asset(sidecar)
    side, lods, cols = a['side'], [o for o in a['lods'] if o], [o for o in a['colliders'] if o]
    name = f"{side['kit']}_{side['name']}"
    lod0 = lods[0]
    final = {}
    for slot, found in a['materials'].items():
        mat = bpy.data.materials[slot]
        if found:
            kit.preview_material(mat, found[0], found[1])
        else:
            mat.diffuse_color = (1, 0, 1, 1)                 # magenta: no sidecar for this slot
            flat_m = flat_material('missing', (1, 0, 1), emission=True)
            mat.node_tree and mat.node_tree.nodes.clear()
        final[slot] = found
    lo, hi = kit.bounds(lod0)
    centre = (lo + hi) / 2
    radius = max((hi - lo).length / 2, 0.05)
    ground = kit.box('ground', (radius * 40, radius * 40, 0.01), (centre.x, centre.y, lo.z - 0.01))
    ground.data.materials.append(flat_material('ground', (0.42, 0.42, 0.42), roughness=0.9))
    for o in lods[1:] + cols:
        o.hide_render = True
    tmp = os.path.join(out_dir, f'.{name}_tile.png')
    tris = '/'.join(str(l['tris']) for l in side['lods'])
    dims = 'x'.join(f'{d:.2f}' for d in side['dims_m'])
    tiles = []
    aim(cam, centre, radius, -35, 22)
    tiles.append(render(scene, tmp, f"{name}  {side['class']} {side['mode']}  {dims} m  final, front 3/4"))
    aim(cam, centre, radius, 145, 22)
    tiles.append(render(scene, tmp, 'final, back 3/4'))
    aim(cam, centre, radius, -62, 0, eye=lo.z + 1.6)
    tiles.append(render(scene, tmp, 'final, eye level 1.6 m'))
    if a.get('open') is not None:                     # an assembly: every hinge at its open angle instead of the top view
        op = a['open']
        olo, ohi = kit.bounds(op)
        lod0.hide_render, op.hide_render = True, False
        aim(cam, (olo + ohi) / 2, max((ohi - olo).length / 2, 0.05), -35, 30)
        tiles.append(render(scene, tmp, 'final, every hinge open'))
        lod0.hide_render, op.hide_render = False, True
    else:
        aim(cam, centre, radius, 30, 58)
        tiles.append(render(scene, tmp, 'final, top 3/4'))

    originals = [list(o.data.materials) for o in lods]
    indices = []                                     # paint() below puts every face on slot 0: keep each face's slot
    for o in lods:
        idx = np.empty(len(o.data.polygons), np.int32)
        o.data.polygons.foreach_get('material_index', idx)
        indices.append(idx)

    def paint(obj, mat):
        obj.data.materials.clear()
        obj.data.materials.append(mat)
        for p in obj.data.polygons:
            p.material_index = 0
    clay = flat_material('clay', (0.62, 0.62, 0.62), roughness=0.55)
    paint(lod0, clay)
    aim(cam, centre, radius, -35, 22)
    tiles.append(render(scene, tmp, 'clay: shading, bevels, normals'))

    def wire(obj, colour, thickness):
        w = kit.duplicate(obj, obj.name + '_wire')
        m = w.modifiers.new('wire', 'WIREFRAME')
        m.thickness = thickness
        m.use_replace = True
        m.use_even_offset = False
        m.use_boundary = True
        paint(w, flat_material('wire', colour, emission=True))
        w.hide_render = False
        return w
    w0 = wire(lod0, (0.02, 0.02, 0.02), radius * 0.006)
    tiles.append(render(scene, tmp, f"wire LOD0  {side['lods'][0]['tris']} tris"))
    bpy.data.objects.remove(w0, do_unlink=True)

    slot0 = side['materials'][0] if side.get('materials') else {}
    if slot0.get('kind') == 'palette' or not lod0.data.uv_layers:
        lod0.data.materials.clear()
        for m in originals[0]:
            lod0.data.materials.append(m)
        lod0.data.polygons.foreach_set('material_index', indices[0])
        for slot, found in a['materials'].items():
            if found:
                kit.preview_material(bpy.data.materials[slot], found[0], found[1], look='albedo')
        tiles.append(render(scene, tmp, 'base map, unlit (palette UVs)'))
        for slot, found in a['materials'].items():
            if found:
                kit.preview_material(bpy.data.materials[slot], found[0], found[1])
    else:
        paint(lod0, checker_material())
        td = side.get('texel_density', 0)
        tiles.append(render(scene, tmp, f"UV checker  {slot0.get('size_px', 0)} px  {td:.0f} px/m"))

    # every LOD in a row, final material, colliders in green on the last
    for o, mats, idx in zip(lods, originals, indices):
        o.data.materials.clear()
        for m in mats:
            o.data.materials.append(m)
        o.data.polygons.foreach_set('material_index', idx)
        o.hide_render = False
    # a grid of cells: one per LOD, then the last LOD again under its colliders
    cell = max(hi.x - lo.x, hi.y - lo.y) * 1.35 + 0.05
    cells = len(lods) + (1 if cols else 0)
    per_row = 2 if cells <= 4 else 3

    def place(i):
        return Vector((i % per_row * cell, -(i // per_row) * cell, 0))
    for i, o in enumerate(lods):
        o.location = place(i)
    if cols:
        for c in cols:
            wire(c, (0.0, 0.9, 0.1), radius * 0.01).location = place(len(lods))
        kit.duplicate(lods[-1], 'ghost').location = place(len(lods))
    rows = (cells + per_row - 1) // per_row
    c_row = Vector((centre.x + (per_row - 1) * cell / 2, centre.y - (rows - 1) * cell / 2, centre.z))
    r_row = math.sqrt((per_row * cell / 2) ** 2 + (rows * cell / 2) ** 2 + ((hi.z - lo.z) / 2) ** 2) * 0.9
    aim(cam, c_row, r_row, -20, 30)
    tiles.append(render(scene, tmp, f"LOD0..{len(lods) - 1}: {tris} tris | colliders: {len(cols)} {a.get('collider_label') or (side['colliders'][0]['type'] if side['colliders'] else 'none')}"))

    h = np.concatenate([np.concatenate(tiles[4:8], axis=1), np.concatenate(tiles[0:4], axis=1)], axis=0)   # rows bottom-up
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f'{name}_sheet.png')
    kit.write_png(path, h)
    if os.path.exists(tmp):
        os.remove(tmp)
    print(f'[sheet] {path}  {time.time() - t0:.1f} s', flush=True)
    return path


def main():
    a = kit.script_args()
    out = a.get('out') or os.getcwd()
    for sidecar in a['_']:
        sheet(sidecar, out)


if __name__ == '__main__':
    main()
