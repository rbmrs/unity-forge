"""A lighter copy of a skinned character for a phone game, headless (forge-characters skill): the same skeleton less its
finger bones (their weights go to the hand), the meshes decimated to a triangle budget, at most 4 bone weights a vertex.
The clips still play on it: a Unity Humanoid needs no finger bones.

  blender -b --factory-startup -P char_lite.py -- <character.fbx> --out <lite.fbx> --tris 12000 [--keep-fingers]
          [--json report.json]

Output: one FBX (the armature and the decimated meshes, materials by name, textures by file name: put it beside the
original's textures), and a report: triangles and weighted bones before and after, the bones merged. Bad input prints
one line and exits 2; a crash prints its traceback and exits 2. tools/characters.py `add` runs it for a mobile game.
"""
import argparse
import os
import sys
import time

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import char_measure as cm  # noqa: E402


def triangles(meshes):
    return sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in meshes)


def weighted_bones(arm, meshes):
    names = {b.name for b in arm.data.bones}
    used = set()
    for o in meshes:
        groups = {g.index: g.name for g in o.vertex_groups if g.name in names}
        for v in o.data.vertices:
            for g in v.groups:
                if g.weight > 0 and g.group in groups:
                    used.add(groups[g.group])
    return used


def hands(arm):
    """The bones whose name says hand or wrist and that carry a chain of children (the fingers)."""
    return [b for b in arm.data.bones if any(w in b.name.lower() for w in ('hand', 'wrist')) and b.children
            and not any(w in b.name.lower() for w in ('thumb', 'index', 'middle', 'ring', 'pinky', 'finger'))]


def _main(argv):
    ap = argparse.ArgumentParser(prog='blender -b -P char_lite.py --')
    ap.add_argument('file')
    ap.add_argument('--out', required=True)
    ap.add_argument('--tris', type=int, required=True)
    ap.add_argument('--keep-fingers', action='store_true')
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    t0 = time.time()
    if not os.path.isfile(a.file):
        raise cm.InputError(f'{a.file}: no such file')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rec = cm.import_file(os.path.abspath(a.file))
    arms = [o for o in rec['objects'] if o.type == 'ARMATURE']
    if not arms:
        raise cm.InputError(f'{a.file}: no armature')
    arm = arms[0]
    meshes = [o for o in rec['objects'] if o.type == 'MESH' and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]
    if not meshes:
        raise cm.InputError(f'{a.file}: no mesh skinned to {arm.name}')
    before = {'tris': triangles(meshes), 'bones': len(weighted_bones(arm, meshes))}
    for o in rec['objects']:     # animation in a character file is not the body's
        if o.animation_data:
            o.animation_data.action = None

    merged = []
    if not a.keep_fingers:
        for hand in hands(arm):
            fingers = [c.name for c in hand.children_recursive]
            merged += fingers
            for o in meshes:
                target = o.vertex_groups.get(hand.name) or o.vertex_groups.new(name=hand.name)
                for name in fingers:
                    g = o.vertex_groups.get(name)
                    if g is None:
                        continue
                    for v in o.data.vertices:
                        for e in v.groups:
                            if e.group == g.index and e.weight > 0:
                                target.add([v.index], e.weight, 'ADD')
                    o.vertex_groups.remove(g)
        if merged:
            bpy.context.view_layer.objects.active = arm
            for o in bpy.context.view_layer.objects:
                o.select_set(o == arm)
            bpy.ops.object.mode_set(mode='EDIT')
            for name in merged:
                eb = arm.data.edit_bones.get(name)
                if eb is not None:
                    arm.data.edit_bones.remove(eb)
            bpy.ops.object.mode_set(mode='OBJECT')

    # decimate each mesh by the same share, before its armature modifier (else the pose would be applied)
    ratio = min(1.0, a.tris / max(1, before['tris']))
    for o in meshes:
        bpy.context.view_layer.objects.active = o
        for x in bpy.context.view_layer.objects:
            x.select_set(x == o)
        if ratio < 0.999:
            m = o.modifiers.new('Lite', 'DECIMATE')
            m.decimate_type = 'COLLAPSE'
            m.ratio = ratio
            m.use_collapse_triangulate = True
            with cm.silence():
                bpy.ops.object.modifier_move_to_index(modifier=m.name, index=0)
                bpy.ops.object.modifier_apply(modifier=m.name)
        with cm.silence():
            bpy.ops.object.vertex_group_limit_total(group_select_mode='ALL', limit=4)
            bpy.ops.object.vertex_group_normalize_all(group_select_mode='ALL', lock_active=False)
    after = {'tris': triangles(meshes), 'bones': len(weighted_bones(arm, meshes))}

    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    for o in bpy.context.view_layer.objects:
        o.select_set(o == arm or o in meshes)
    bpy.context.view_layer.objects.active = arm
    with cm.silence():
        bpy.ops.export_scene.fbx(
            filepath=out, use_selection=True, object_types={'ARMATURE', 'MESH'}, apply_unit_scale=True,
            apply_scale_options='FBX_SCALE_UNITS', axis_forward='-Z', axis_up='Y', bake_space_transform=False,
            use_mesh_modifiers=False, mesh_smooth_type='FACE', add_leaf_bones=False, use_armature_deform_only=False,
            armature_nodetype='NULL', primary_bone_axis='Y', secondary_bone_axis='X', bake_anim=False, path_mode='STRIP')
    res = {'file': a.file, 'out': out, 'tris': [before['tris'], after['tris']], 'bones': [before['bones'], after['bones']],
           'merged': merged, 'ratio': round(ratio, 4), 'seconds': round(time.time() - t0, 2), 'blender': bpy.app.version_string}
    print(f'{os.path.basename(a.file)} -> {os.path.basename(out)}: {before["tris"]} -> {after["tris"]} triangles, '
          f'{before["bones"]} -> {after["bones"]} weighted bones ({len(merged)} finger bones merged into the hands), '
          f'{res["seconds"]:.1f} s')
    if a.json:
        cm.write_json(a.json, res)


if __name__ == '__main__':
    cm.run_main(_main)
