"""Measure a game character and its animation clips, headless (forge-characters skill). No rendering.

  blender -b --factory-startup -P char_measure.py -- <file.fbx|.glb|.blend> [more files or a folder ...]
          [--json out.json] [--rig auto|mixamo|ual|unity|mpfb] [--character <file>] [--height <m>]
          [--clips <names>] [--loop <names>] [--oneshot <names>]

One launch measures a whole pack, in either layout: many clips in one file, or one clip per file (give the files or
their folder; the clips play on the first file that has a skinned mesh, or on --character). `blender -b` only: the
command line resets the session. From other code, call import_file / build / measure on the open scene instead.

  --height    measure as if the character were scaled to this height (Mixamo files import at other sizes)
  --clips     only these clips; --loop / --oneshot overrule the class found for a clip. All three take a comma list
              of names, with * and ? allowed, upper and lower case alike.

What is measured (JSON keys; lengths are world centimetres at the size the file imports, or at --height):
  character   file, rig, height_m, tris, bones, max_influences, materials; "rest" holds the rest-pose facts the
              gates use, "rig_bones" the rig map, "notes" what was skipped or changed
  per clip    name, fps, frames (last frame - first frame: a loop repeats every `frames` frames), seconds
              kind loop | one-shot | pose, loop, in_place, class (the two together), class_from name | seam | flag |
                  still (a pose: nothing moves)
              loop_error_cm / loop_error_deg   first frame against last frame: the largest joint position and
                  rotation difference, after the root travel is taken out (root motion clips)
              root_speed_mps, travel_dir       root motion: root travel / time. In-place loop: the speed of the
                  ground that the planted feet imply (they move backward under the body), and its direction as
                  [right, forward] in the character's own axes (world x, y for an unknown rig)
              contacts {L, R}                  [first, last] frames, counted from 0 at the clip's first frame, where
                  the ball of the foot is within 1.5 cm of its lowest height for 2+ frames (in-place loop: and does
                  not step against the ground's direction, so a low swing is not planted). In a loop a contact can
                  run past the last frame: it wraps to the start
              foot_slide_cm                    worst contact: how far the planted ball leaves the place the ground
                  model puts it (still ground for root motion and one-shots, constant ground speed for in-place loops)
              pop_body                         the same for the hips and the head only (one-shots: a hit reads as a
                  pop in the hands, never in the hips)
              pop_ratio                        largest frame-to-frame acceleration of hips, head, hands and feet as
                  a multiple of that joint's median, at least 0.10 cm/frame2 (hips, head) or 0.25 (hands, feet); a
                  planted foot's median is that of its swing (loops: across the wrap as well; pop_inside / pop_wrap)
              lowest_cm                        lowest skinned vertex against the ground (the armature origin height);
                  grounded_lowest_cm is the same over the frames with a planted foot only (a jump hangs below it)
              contact_gap_cm                   highest that a planted foot's lowest vertex floats during a contact
              object_offset                    the clip keys the armature object away from its rest transform
                  ({scale, turn_deg, move_cm}): the clip is measured as if it started at rest
              notes                            odd cases: no contact (so no speed), hips that leave an in-place
                  one-shot, an object offset. They are also in the top-level "notes", with the clip's name
Bad input prints one line and exits 2; a crash prints its traceback and exits 2.
An unknown or non-human rig gets the generic values only (size, triangles, bones, weights, clip length, loop error,
travel, pops over every bone); "notes" says what was skipped.
"""
import argparse
import contextlib
import fnmatch
import json
import math
import os
import re
import sys
import time
import traceback

import bpy
import numpy as np
from bpy_extras import anim_utils

sys.dont_write_bytecode = True      # the kit's folder stays clean (and it can be read-only)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigmap  # noqa: E402

REF_H = 1.80                 # the centimetre rules come from a 1.80 m character (blender-animator benchmark)
MODEL_EXT = ('.fbx', '.glb', '.gltf')
CONTACT_TOL = 0.015          # ball of foot within this of its lowest height = planted (blender-animator metrics.py)
GROUNDED_TOL = 0.06          # and the foot's lowest vertex within this of the ground: a foot in the air is not planted
# m per frame2: floor for a joint's median acceleration. A joint that is held most of the clip has a median near zero;
# with the limb floor 8x is a one-frame step of 2 cm. Hips and head move less, so their floor is lower.
POP_FLOOR_BODY = 0.0010      # hips, head (the blender-animator benchmark used 0.001 for every joint)
POP_FLOOR_LIMB = 0.0025      # hands, feet, and every bone of an unknown rig
IN_PLACE_TOL = 0.05          # root travel per clip under this = in place
STILL_SPEED = 0.10           # m/s: implied ground speed under this = the feet stand still
ROOT_MOVES = 0.01            # a root bone that moves more than this carries the root motion
MIN_BONE_SHARE = 0.5         # an action plays on a skeleton when this share of the bones it keys are in it
OBJECT_TOL = (1e-3, 0.1, 0.001)     # scale ratio, degrees, metres: a clip's object transform that differs from rest
SKIN_FRAMES = 30            # frames per clip kept with their skin matrices (C4: what cutting influences moves)
FPS_CANDIDATES = (12, 15, 20, 24, 25, 30, 48, 50, 60, 120)
GENERIC_NAMES = {'mixamo.com', 'take 001', 'take001', 'take', 'scene', 'default take', 'unreal take', 'action',
                 'animation', 'armatureaction', 'anim', 'default'}
LAYER_NAMES = {'layer0', 'baselayer', 'base layer', 'layer'}
# Words in a clip name. An explicit loop word wins, then a one-shot word, then a gait word (a loop by convention),
# then a weak one-shot word (Block_Idle and Aim_Loop are loops). A_To_B (Idle_To_Run) is a transition: a one-shot.
LOOP_WORDS = {'loop', 'looping', 'looped', 'cycle'}
ONESHOT_WORDS = {'start', 'stop', 'enter', 'exit', 'land', 'landing', 'attack', 'hit', 'death', 'die', 'dying',
                 'dead', 'jump', 'roll', 'dodge', 'dash', 'shoot', 'reload', 'punch', 'kick', 'slash', 'swing',
                 'cast', 'interact', 'pickup', 'pick', 'throw', 'react', 'reaction', 'impact', 'getup',
                 'vault', 'climb', 'emote', 'wave', 'equip', 'holster', 'parry', 'stagger', 'knockdown', 'knockback'}
WEAK_ONESHOT_WORDS = {'to', 'use', 'open', 'end', 'fire', 'draw', 'turn', 'block'}
GAIT_WORDS = {'idle', 'walk', 'walking', 'run', 'running', 'jog', 'jogging', 'sprint', 'sprinting', 'strafe',
              'strafing', 'crawl', 'crawling', 'swim', 'swimming', 'dance', 'dancing', 'breathing'}
DIRECTIONS = ('forward', 'forward-right', 'right', 'back-right', 'back', 'back-left', 'left', 'forward-left')


@contextlib.contextmanager
def silence():
    """Send stdout and stderr to the null device at the file-descriptor level: the importers print from C."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = [os.dup(1), os.dup(2)]
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        os.dup2(null, 2)
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in saved + [null]:
            os.close(fd)


class InputError(ValueError):
    """A problem with the files or options given: the command line prints it as one line and exits 2."""


def one_line(e):
    """The first non-empty line of an exception's message."""
    return next((ln.strip() for ln in str(e).splitlines() if ln.strip()), type(e).__name__)


def run_main(main):
    """The command line entry point: arguments after `--`. Bad input prints one line, a crash its traceback and one
    line; both exit 2 (exit 1 is a failed gate). Blender itself exits 0 after a script that raises."""
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    try:
        main(argv)
    except InputError as e:
        sys.stdout.flush()
        print(f'error: {e}', file=sys.stderr)
        sys.stderr.flush()
        sys.exit(2)
    except Exception as e:      # noqa: BLE001 - every crash must exit non-zero
        sys.stdout.flush()
        traceback.print_exc()
        print(f'error: {type(e).__name__}: {one_line(e)}', file=sys.stderr)
        sys.stderr.flush()
        sys.exit(2)


def patterns(text):
    return [p.strip().lower() for p in (text or '').split(',') if p.strip()]


def matches(name, pats):
    return any(fnmatch.fnmatchcase(name.lower(), p) for p in pats)


# ---------------------------------------------------------------- Blender 5 slotted actions
def channelbag(act, slot):
    """The F-curves of one slot of an action, or None. Always by slot, never by index: an action can hold several."""
    return anim_utils.action_get_channelbag_for_slot(act, slot)


def bone_slots(arm, act):
    """[(bones of this armature it keys, bones it keys, slot)] for every object slot of `act`, most matching first.
    A clip imported with another copy of the skeleton plays by bone name, so the slot's own name does not matter."""
    out = []
    for slot in act.slots:
        if slot.target_id_type not in ('OBJECT', 'UNSPECIFIED'):
            continue
        cb = channelbag(act, slot)
        if cb is None:
            continue
        keyed = {fc.data_path.split('"')[1] for fc in cb.fcurves if fc.data_path.startswith('pose.bones["')}
        out.append((len(keyed & set(arm.pose.bones.keys())), len(keyed), slot))
    return sorted(out, key=lambda t: -t[0])


def armature_slot(arm, act, notes=None):
    """The slot of `act` that animates this armature's bones, or None: the one with the most matching bones, when at
    least MIN_BONE_SHARE of the bones it keys are in the skeleton. Notes say why an action is skipped, and which other
    slots that animate this skeleton are dropped."""
    slots = bone_slots(arm, act)
    good = [t for t in slots if t[0] and t[0] >= MIN_BONE_SHARE * t[1]]
    if notes is not None:
        if not good and slots and not any(t[1] for t in slots):
            notes.append(f'{act.name}: keys only object channels (no bone), skipped')
        elif not good and any(t[1] for t in slots):
            n, m, _ = slots[0]
            notes.append(f'{act.name}: only {n} of the {m} bones it keys are in this skeleton, skipped')
        elif len(good) > 1:
            notes.append(f'{act.name}: {len(good)} slots animate this skeleton; measured {good[0][2].name_display!r}, '
                         'dropped ' + ', '.join(repr(t[2].name_display) for t in good[1:]))
    return good[0][2] if good else None


def slot_range(act, slot):
    """(first, last) frame of one slot: an action's own range spans all its slots (a prop keyed to frame 200 would
    stretch a 40-frame walk). A manual frame range on the action wins."""
    if act.use_frame_range:
        return tuple(act.frame_range)
    cb = channelbag(act, slot)
    ranges = [tuple(fc.range()) for fc in cb.fcurves if len(fc.keyframe_points)] if cb else []
    if not ranges:
        return tuple(act.frame_range)
    return min(r[0] for r in ranges), max(r[1] for r in ranges)


def key_fps(actions, scene_fps):
    """glTF stores seconds and Blender places its keys with the scene's frame rate. The clips' own rate is the common
    rate on which the most keys fall on a whole frame (the lowest such rate; a resampled clip can have odd keys)."""
    times = []
    for act in actions:
        for slot in act.slots:
            cb = channelbag(act, slot)
            for fc in list(cb.fcurves)[:24] if cb else ():
                co = np.empty(len(fc.keyframe_points) * 2)
                fc.keyframe_points.foreach_get('co', co)
                times.append(co[0::2])
    if not times:
        return scene_fps
    t = np.concatenate(times)           # every key counts, so the usual spacing outvotes a few odd curves
    t = (t - t.min()) / scene_fps
    fit = {fps: float((np.abs(t * fps - np.round(t * fps)) < 0.02).mean()) for fps in FPS_CANDIDATES}
    best = max(fit.values())
    return float(min(fps for fps, share in fit.items() if share >= best - 0.02)) if best >= 0.8 else scene_fps


# ---------------------------------------------------------------- import
def import_file(path):
    """Import one FBX or glTF into the open scene. Returns a record: path, objects, actions, fps, step (scene frames
    per clip frame: 1 for FBX; glTF keys can sit between scene frames)."""
    sc = bpy.context.scene
    objs, acts = set(bpy.data.objects), set(bpy.data.actions)
    ext = os.path.splitext(path)[1].lower()
    if ext not in MODEL_EXT:
        raise InputError(f'{path}: not one of {", ".join(MODEL_EXT)}, .blend')
    try:
        with silence():
            if ext != '.fbx':
                bpy.ops.import_scene.gltf(filepath=path)
            elif 'fbx_import' in dir(bpy.ops.wm):        # the C++ importer (Blender 4.5+): about ten times faster
                bpy.ops.wm.fbx_import(filepath=path)
            else:
                bpy.ops.import_scene.fbx(filepath=path)
    except RuntimeError as e:                            # a corrupt or unsupported file
        raise InputError(f'{path}: cannot import: ' + one_line(e)) from e
    scene_fps = sc.render.fps / sc.render.fps_base   # the FBX importers set the scene to the file's rate
    new_acts = [a for a in bpy.data.actions if a not in acts]
    fps = scene_fps if ext == '.fbx' else key_fps(new_acts, scene_fps)
    return {'path': path, 'objects': [o for o in bpy.data.objects if o not in objs], 'actions': new_acts,
            'fps': fps, 'step': scene_fps / fps}


def scene_record(path):
    """The record for the open .blend: everything in it."""
    sc = bpy.context.scene
    return {'path': path, 'objects': list(sc.objects), 'actions': list(bpy.data.actions),
            'fps': sc.render.fps / sc.render.fps_base, 'step': 1.0}


def expand(paths):
    """Files as given; a folder becomes its model files, sorted."""
    out = []
    for p in paths:
        if os.path.isdir(p):
            out += [os.path.join(p, f) for f in sorted(os.listdir(p)) if f.lower().endswith(MODEL_EXT)]
        else:
            out.append(p)
    return out


def open_inputs(files, character=None):
    """COMMAND LINE ONLY: resets the session (factory settings, or opens the .blend), then imports every file.
    Never call this from code that runs inside someone's open Blender."""
    files = [f for f in expand(files) if not (character and os.path.realpath(f) == os.path.realpath(character))]
    missing = [f for f in ([character] if character else []) + files if not os.path.isfile(f)]
    if missing or not files:
        raise InputError('no such file: ' + ', '.join(missing) if missing else 'no model file given')
    odd = [f for f in files if not f.lower().endswith(MODEL_EXT + ('.blend',))]
    if odd:
        raise InputError(f'not a model file (.fbx .glb .gltf, or one .blend): {", ".join(odd)}')
    if files[0].lower().endswith('.blend'):
        if len(files) > 1 or character:
            raise InputError('a .blend is measured on its own: give one file')
        try:
            with silence():
                bpy.ops.wm.open_mainfile(filepath=files[0], use_scripts=False)    # never runs the file's own scripts
        except RuntimeError as e:
            raise InputError(f'{files[0]}: cannot open: ' + one_line(e)) from e
        return [scene_record(files[0])]
    with silence():
        bpy.ops.wm.read_factory_settings(use_empty=True)
    return [import_file(f) for f in ([character] if character else []) + files]


def bound_meshes(arm):
    """Meshes this armature deforms or carries: an Armature modifier on it, or parented under it. Lower LODs and
    meshes hidden from render are left out."""
    out = []
    for o in bpy.data.objects:
        if o.type != 'MESH' or not len(o.data.vertices) or o.hide_render or re.search(r'[_ .-]LOD[1-9]\d*$', o.name, re.I):
            continue
        p = o.parent
        while p is not None and p != arm:
            p = p.parent
        if p == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers):
            out.append(o)
    return out


def clip_name(action_name, stem, single):
    """`Armature|Walk_Loop` -> Walk_Loop. A take with a generic name (`mixamo.com`) takes the file's name, and so
    does the only clip of a `Character@Clip.fbx` file."""
    parts = [p for p in action_name.split('|') if p.strip() and p.strip().lower() not in LAYER_NAMES]
    name = re.sub(r'\.\d{3}$', '', parts[-1] if parts else action_name)
    if name.lower() in GENERIC_NAMES or (single and '@' in stem):
        name = stem.split('@')[-1]
    return name


# ---------------------------------------------------------------- the character
class Character:
    """One armature and its meshes: the rig map, the rest-pose facts, and arrays that skin the meshes in numpy
    (linear blend, as Unity does), so that no mesh is evaluated per frame."""

    def __init__(self, arm, rig='auto'):
        self.arm = arm
        bones = arm.data.bones
        self.names = [pb.name for pb in arm.pose.bones]
        self.index = {n: i for i, n in enumerate(self.names)}
        self.nb = B = len(self.names)
        self.parent = np.array([self.index[bones[n].parent.name] if bones[n].parent else -1 for n in self.names], int)
        self.rig = rigmap.detect(self.names, {b.name: b.parent.name if b.parent else None for b in bones}, rig)
        self.meshes = bound_meshes(arm)

        was = arm.data.pose_position
        arm.data.pose_position = 'REST'
        bpy.context.view_layer.update()
        self.MW0 = np.array(arm.matrix_world)
        self.basis0 = arm.matrix_basis.copy()
        self.rest = np.array([np.array(bones[n].matrix_local) for n in self.names]).reshape(B, 4, 4)
        self.rest_inv = np.linalg.inv(self.rest)
        self.rest_world = self.MW0 @ self.rest
        self.skins = [self._skin(o) for o in self.meshes]
        arm.data.pose_position = was
        bpy.context.view_layer.update()

        self.ground = float(self.MW0[2, 3])
        if self.skins:
            zs = np.concatenate([(s['vh'] @ self.MW0.T)[:, 2] for s in self.skins])
        else:   # a clip file without skin: the skeleton stands in for the body
            tails = np.array([np.append(np.array(bones[n].tail_local), 1.0) for n in self.names]) @ self.MW0.T
            zs = np.concatenate([self.rest_world[:, 2, 3], tails[:, 2]])
        self.zmin, self.zmax = float(zs.min()), float(zs.max())
        self.height = max(self.zmax - self.zmin, 1e-6)
        self.scale = self.height / REF_H
        self._frame()
        self._feet()
        self._facts()

    def bone(self, canon):
        name = self.rig.get(canon)
        return self.index[name] if name is not None else None

    def head(self, i):
        """Rest-pose world position of a bone's head."""
        return self.rest_world[i, :3, 3]

    def subtree(self, i):
        keep = np.zeros(self.nb, bool)
        keep[i] = True
        for j in range(self.nb):          # bones are stored parents first
            p = self.parent[j]
            if p >= 0 and keep[p]:
                keep[j] = True
        return keep

    def _skin(self, o):
        """Rest positions in armature space, and per vertex up to 8 bone indices and weights (index nb = follows the
        armature object only)."""
        me, B = o.data, self.nb
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get('co', co)
        rel = np.linalg.inv(self.MW0) @ np.array(o.matrix_world)
        vh = np.c_[co.reshape(n, 3).astype(float), np.ones(n)] @ rel.T
        loops = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get('loop_total', loops)
        skinned = any(m.type == 'ARMATURE' and m.object == self.arm for m in o.modifiers)
        count, wsum = np.zeros(n, int), np.ones(n)
        if skinned:
            gmap = {g.index: self.index[g.name] for g in o.vertex_groups if g.name in self.index}
            per = [sorted(((g.weight, gmap[g.group]) for g in v.groups if g.group in gmap and g.weight > 0), reverse=True)
                   for v in me.vertices]
            count = np.array([len(p) for p in per], int)
            wsum = np.array([sum(w for w, _ in p) for p in per])
            K = int(min(max(count.max(), 1), 8))
            G, W = np.full((n, K), B, int), np.zeros((n, K))
            for i, p in enumerate(per):
                for k, (w, b) in enumerate(p[:K]):
                    G[i, k], W[i, k] = b, w
            total = W.sum(1)
            W[total == 0, 0] = 1.0                    # no weight: Blender leaves the vertex where it is
            W /= W.sum(1, keepdims=True)
        else:
            a = o
            while a.parent is not None and a.parent != self.arm:
                a = a.parent
            rigid = self.index.get(a.parent_bone) if a.parent == self.arm and a.parent_type == 'BONE' else None
            G, W = np.full((n, 1), B if rigid is None else rigid, int), np.ones((n, 1))
            count[:] = 0 if rigid is None else 1
        return {'obj': o, 'n': n, 'vh': vh, 'G': G, 'W': W, 'dom': G[:, 0], 'skinned': skinned, 'count': count,
                'wsum': wsum, 'tris': int((loops - 2).sum()),
                'materials': {s.material.name for s in o.material_slots if s.material}}

    def skin_z(self, rows):
        """World height of every vertex. rows: (nb + 1, 4), row 2 of each bone's world skin matrix."""
        return [np.einsum('nk,nk->n', s['W'], np.einsum('nkj,nj->nk', rows[s['G']], s['vh'])) for s in self.skins]

    def skin_xyz(self, mats):
        """World position of every vertex. mats: (nb + 1, 3, 4), the top rows of each bone's world skin matrix."""
        return [np.einsum('nk,nkij,nj->ni', s['W'], mats[s['G']], s['vh']) for s in self.skins]

    def _frame(self):
        """The character's own axes from the rest pose: right (left hips and shoulders to the right ones),
        forward = up x right."""
        self.right = self.forward = None
        v = np.zeros(3)
        for canon in ('upper_leg', 'upper_arm'):
            l, r = self.bone(canon + '.L'), self.bone(canon + '.R')
            if l is not None and r is not None:
                v += self.head(r) - self.head(l)
        v[2] = 0.0
        if np.linalg.norm(v) < 1e-6:
            return
        v /= np.linalg.norm(v)
        self.facing_off = 0.0
        axis = np.zeros(3)
        axis[int(np.abs(v).argmax())] = np.sign(v[int(np.abs(v).argmax())])
        off = float(np.degrees(np.arccos(np.clip(v @ axis, -1, 1))))
        if off < 10.0:        # a rest pose stands square to the world; a few degrees off is an uneven skeleton
            v, self.facing_off = axis, off
        self.right = v
        self.forward = np.cross([0.0, 0.0, 1.0], self.right)

    def _feet(self):
        """Per side: the bone and bone-space point that stands for the ball of the foot (the toe bone's head; without
        a toe bone, the front of the sole taken from the mesh), and the vertices that belong to the foot."""
        self.ball, self.foot_verts, self.ball_height = {}, {}, {}
        for side in 'LR':
            foot, toes = self.bone(f'foot.{side}'), self.bone(f'toes.{side}')
            if foot is None or self.bone('hips') is None:
                continue
            sub = self.subtree(foot)
            verts = [(k, np.nonzero(sub[np.minimum(s['dom'], self.nb - 1)] & (s['dom'] < self.nb))[0])
                     for k, s in enumerate(self.skins)]
            verts = [(k, ix) for k, ix in verts if len(ix)]
            if verts:
                self.foot_verts[side] = verts
            if toes is not None:
                self.ball[side] = (toes, np.array([0.0, 0.0, 0.0, 1.0]), 'toes')
                continue
            if verts and self.forward is not None:
                pts = np.concatenate([self.skins[k]['vh'][ix] for k, ix in verts]) @ self.MW0.T
                along = pts[:, :3] @ self.forward
                front = pts[along >= np.median(along)]
                p = np.array([front[:, 0].mean(), front[:, 1].mean(), front[:, 2].min(), 1.0])
                how = 'sole'
            else:
                p = self.MW0 @ np.append(np.array(self.arm.data.bones[self.names[foot]].tail_local), 1.0)
                how = 'foot tail'
            self.ball[side] = (foot, np.linalg.inv(self.rest_world[foot]) @ p, how)
        for side, (b, p, _how) in self.ball.items():       # world height of the ball when the character stands
            self.ball_height[side] = self.ground + float((self.rest_world[b] @ p)[2]) - self.zmin
        self.has_feet = len(self.ball) == 2

    def pop_joints(self):
        """(label, bone index or side) of the joints whose acceleration is watched: hips, head, hands and feet; every
        bone when the rig is unknown."""
        if not self.rig.bones:
            return [(n, i) for i, n in enumerate(self.names)]
        out = [(c, self.bone(c)) for c in ('hips', 'head', 'hand.L', 'hand.R') if self.bone(c) is not None]
        return out + [(f'foot.{s}', s) for s in self.ball]

    def _facts(self):
        arm, bones = self.arm, self.arm.data.bones
        s = self.skins
        weighted = np.zeros(self.nb + 1, bool)
        for k in s:
            weighted[np.unique(k['G'][k['W'] > 0])] = True
        has_child = np.zeros(self.nb, bool)
        has_child[self.parent[self.parent >= 0]] = True
        skin = [k for k in s if k['skinned']]
        unweighted = int(sum((k['count'] == 0).sum() for k in skin))
        sum_err = max([float(np.abs(k['wsum'][k['count'] > 0] - 1).max()) for k in skin if (k['count'] > 0).any()],
                      default=0.0)

        def deg(v, axis):
            n = np.linalg.norm(v)
            return float(np.degrees(np.arccos(np.clip(np.dot(v, axis) / n, -1, 1)))) if n > 1e-9 else None

        arms, down, legs = [], [], []
        for side, sign in (('L', -1.0), ('R', 1.0)):
            ua, la = self.bone(f'upper_arm.{side}'), self.bone(f'lower_arm.{side}')
            ul, ll = self.bone(f'upper_leg.{side}'), self.bone(f'lower_leg.{side}')
            if None not in (ua, la) and self.right is not None:
                v = self.head(la) - self.head(ua)
                arms.append(deg(v, sign * self.right))
                down.append(float(np.degrees(np.arcsin(np.clip(-v[2] / max(np.linalg.norm(v), 1e-9), -1, 1)))))
            if None not in (ul, ll):
                legs.append(deg(self.head(ll) - self.head(ul), np.array([0.0, 0.0, -1.0])))
        arms, legs = [a for a in arms if a is not None], [a for a in legs if a is not None]

        facing = off = None
        if self.forward is not None:
            axes = {'+X': (1, 0), '-X': (-1, 0), '+Y': (0, 1), '-Y': (0, -1)}
            facing = max(axes, key=lambda a: self.forward[0] * axes[a][0] + self.forward[1] * axes[a][1])
            off = self.facing_off or deg(self.forward[:2], np.array(axes[facing], float))
        hips = self.bone('hips')
        if hips is not None:
            centre = self.head(hips)[:2]
        elif s:
            pts = np.concatenate([(k['vh'] @ self.MW0.T)[:, :2] for k in s])
            centre = (pts.min(0) + pts.max(0)) / 2
        else:
            centre = self.MW0[:2, 3]
        transforms = []
        for o in [arm] + self.meshes:
            sc = [round(x, 5) for x in o.matrix_world.to_scale()]
            rot = [round(math.degrees(x), 2) for x in o.matrix_world.to_euler()]
            transforms.append({'object': o.name, 'scale': sc, 'rotation_deg': rot})
        self.facts = {
            'height_m': round(self.height, 4), 'tris': int(sum(k['tris'] for k in s)),
            'verts': int(sum(k['n'] for k in s)), 'meshes': len(s),
            'materials': len(set().union(*[k['materials'] for k in s])) if s else 0,
            'bones': self.nb, 'deform_bones': int(sum(bones[n].use_deform for n in self.names)),
            'skin_bones': int(weighted[:self.nb].sum()) if s else None,
            'leaf_bones': int((~has_child & ~weighted[:self.nb]).sum()) if s else int((~has_child).sum()),
            'max_influences': int(max([k['count'].max() for k in s], default=0)),
            'unweighted_verts': unweighted, 'weight_sum_error': round(sum_err, 6),
            'rest_lowest_cm': round((self.zmin - self.ground) * 100, 3) if s else None,
            'origin_offset_cm': round(float(np.linalg.norm(centre - self.MW0[:2, 3])) * 100, 2),
            'facing': facing, 'facing_off_deg': round(off, 2) if off is not None else None,
            'arm_off_t_deg': round(max(arms), 2) if arms else None,
            'arm_down_deg': [round(d, 2) for d in down] if down else None,
            'leg_off_vertical_deg': round(max(legs), 2) if legs else None,
            'ball_from': sorted({b[2] for b in self.ball.values()}), 'transforms': transforms,
        }


def rescale(arm, meshes, factor):
    """Scale the character about the world origin through a parent empty (an action can key the armature's own
    scale, so the armature object is left alone)."""
    group = set([arm] + meshes)
    roots = [o for o in group if o.parent not in group]
    empty = bpy.data.objects.new('CharScale', None)
    bpy.context.scene.collection.objects.link(empty)
    empty.scale = (factor,) * 3
    for o in roots:
        o.parent = empty        # parent inverse stays identity: world = scale x own transform
    bpy.context.view_layer.update()


def build(records, rig='auto', height=None, character=None, notes=None):
    """Choose the character among the imported records, play every clip on it. Returns (Character, clips).
    A clip is a dict: name, source, action, slot, fps, step, frame_start, frames."""
    notes = notes if notes is not None else []
    arms = [o for r in records for o in r['objects'] if o.type == 'ARMATURE']
    if not arms:
        raise InputError('no armature in ' + ', '.join(os.path.basename(r['path']) for r in records))
    if character:
        mine = [o for o in records[0]['objects'] if o.type == 'ARMATURE']
        if not mine:
            raise InputError(f'no armature in {character}')
        arms = mine
    arm = max(arms, key=lambda a: (sum(len(m.data.vertices) for m in bound_meshes(a)), len(a.data.bones)))
    if not len(arm.data.bones):
        raise InputError(f'the armature {arm.name!r} has no bones')
    if len(arms) > 1 and len(records) == 1:
        notes.append(f'{len(arms)} armatures in the file: measured {arm.name!r}, the one with the most skinned vertices')
    if arm.animation_data:
        arm.animation_data.action = None
    if height:
        probe = Character(arm, rig)
        rescale(arm, probe.meshes, height / probe.height)
        notes.append(f'scaled from {probe.height:.3f} m to {height:g} m: every length below is at {height:g} m')
    char = Character(arm, rig)
    char.original_height = probe.height if height else char.height
    if height:
        char.facts['transforms'] = probe.facts['transforms']      # the file's own, not the scaling empty's
    clips, seen = [], set()
    for r in records:
        stem = os.path.splitext(os.path.basename(r['path']))[0]
        usable = []
        for act in r['actions']:
            slot = armature_slot(arm, act, notes)
            if slot is None:
                continue
            a, b = slot_range(act, slot)
            frames = int(round((b - a) / r['step']))
            if frames >= 2:      # a single frame step is a bind pose key, not a clip
                usable.append((act, slot, a, frames))
        for act, slot, a, frames in usable:
            name = base = clip_name(act.name, stem, len(usable) == 1)
            k = 2
            while name in seen:
                name, k = f'{base}_{k}', k + 1
            seen.add(name)
            act.use_fake_user = True
            clips.append({'name': name, 'source': os.path.basename(r['path']), 'action': act, 'slot': slot,
                          'fps': r['fps'], 'step': r['step'], 'frame_start': a, 'frames': frames})
    # extra skeletons that came with clip files: their actions stay, the objects go
    extra = []
    for o in [o for r in records for o in r['objects']] if len(records) > 1 else []:
        p = o
        while p is not None and p is not arm:
            p = p.parent
        if p is None and o not in char.meshes and o.type in ('ARMATURE', 'MESH'):
            extra.append(o)
    for o in extra:
        bpy.data.objects.remove(o, do_unlink=True)
    if not char.skins:
        notes.append('no skinned mesh: height is the skeleton\'s, and triangles, weights and lowest vertex are not measured')
    if not char.rig.bones:
        notes.append(char.rig.note + '. Skipped: contacts, foot slide, facing, rest pose, humanoid bones')
    elif not char.has_feet:
        notes.append('feet or hips not mapped: contacts and foot slide skipped')
    return char, clips


# ---------------------------------------------------------------- sampling
@contextlib.contextmanager
def playing(char):
    """Play clips on the character with its meshes out of the dependency graph; put everything back after."""
    sc, arm = bpy.context.scene, char.arm
    ad = arm.animation_data_create()
    saved = (ad.action, ad.action_slot, sc.frame_current, sc.frame_subframe, [(t, t.mute) for t in ad.nla_tracks],
             [(o, o.hide_viewport) for o in char.meshes], arm.matrix_basis.copy())
    for t in ad.nla_tracks:
        t.mute = True
    for o in char.meshes:
        o.hide_viewport = True
    try:
        yield
    finally:
        ad.action = saved[0]
        if saved[0] is not None and saved[1] is not None:
            ad.action_slot = saved[1]
        for t, m in saved[4]:
            t.mute = m
        for o, h in saved[5]:
            o.hide_viewport = h
        if saved[0] is None:
            arm.matrix_basis = saved[6]
        sc.frame_set(saved[2], subframe=saved[3])


def set_clip(char, clip):
    """Play this clip. The pose and the armature object go back to rest first: a clip keys only some channels
    (glTF, hand-made actions), and what it does not key must not keep the last clip's value."""
    arm, n = char.arm, char.nb
    ad = arm.animation_data_create()
    ad.action = None
    bones = arm.pose.bones
    bones.foreach_set('location', np.zeros(n * 3, np.float32))
    bones.foreach_set('rotation_quaternion', np.tile(np.array([1, 0, 0, 0], np.float32), n))
    bones.foreach_set('rotation_euler', np.zeros(n * 3, np.float32))
    bones.foreach_set('rotation_axis_angle', np.tile(np.array([0, 0, 1, 0], np.float32), n))
    bones.foreach_set('scale', np.ones(n * 3, np.float32))
    arm.matrix_basis = char.basis0
    ad.action = clip['action']
    ad.action_slot = clip['slot']


def clip_frame(clip, i):
    """(whole scene frame, subframe) of the clip's frame i."""
    f = clip['frame_start'] + i * clip['step']
    whole = math.floor(f + 1e-6)
    return whole, min(max(f - whole, 0.0), 0.999999)


def object_offset(rest, now):
    """How a clip's armature object transform differs from rest: {scale, turn_deg, move_cm}, or None when it does not."""
    a, b = rest[:3, :3], now[:3, :3]
    sa, sb = abs(np.linalg.det(a)) ** (1 / 3), abs(np.linalg.det(b)) ** (1 / 3)
    ratio = sb / max(sa, 1e-12)
    turn = float(angle_deg(a / max(sa, 1e-12), b / max(sb, 1e-12)))
    move = float(np.linalg.norm(rest[:3, 3] - now[:3, 3]))
    if abs(ratio - 1) <= OBJECT_TOL[0] and turn <= OBJECT_TOL[1] and move <= OBJECT_TOL[2]:
        return None
    return {'scale': round(float(ratio), 4), 'turn_deg': round(turn, 2), 'move_cm': round(move * 100, 2)}


def sample(char, clip):
    """Read every bone on every frame of a clip (frames + 1 samples) and skin the meshes for the lowest vertex."""
    sc, arm, B = bpy.context.scene, char.arm, char.nb
    n = clip['frames'] + 1
    M, MW = np.empty((n, B, 4, 4)), np.empty((n, 4, 4))
    buf = np.empty(B * 16, np.float32)
    set_clip(char, clip)
    for i in range(n):
        whole, sub = clip_frame(clip, i)
        sc.frame_set(whole, subframe=sub)
        arm.pose.bones.foreach_get('matrix', buf)
        M[i] = buf.reshape(B, 4, 4).transpose(0, 2, 1)      # Blender stores matrices column-major
        MW[i] = np.array(arm.matrix_world)
    # An action that keys the armature object's own transform replaces the rest transform the character facts come
    # from (a file saved at scale 2 whose clips key scale 1). Measure the clip as if it started at rest, and say so.
    fix = char.MW0 @ np.linalg.inv(MW[0])
    off = object_offset(char.MW0, MW[0])
    if off:
        MW = fix @ MW
    W = MW[:, None] @ M
    S = {'n': n, 'pos': W[..., :3, 3], 'object_offset': off}
    # joint rotations relative to the parent, scale removed
    L = M.copy()
    has = char.parent >= 0
    L[:, has] = np.linalg.inv(M[:, char.parent[has]]) @ M[:, has]
    R = L[..., :3, :3]
    S['R'] = R / np.maximum(np.linalg.norm(R, axis=-2, keepdims=True), 1e-12)
    S['ball'] = {s: (W[:, b] @ p)[:, :3] for s, (b, p, _how) in char.ball.items()}
    if char.skins:
        X = W @ char.rest_inv
        rows = np.concatenate([X[:, :, 2, :], MW[:, None, 2, :]], axis=1)     # (n, B + 1, 4)
        keep = np.unique(np.linspace(0, n - 1, min(n, SKIN_FRAMES)).round().astype(int))
        S['skin'] = np.concatenate([X[keep, :, :3, :], MW[keep, None, :3, :]], axis=1)      # (frames, B + 1, 3, 4)
        low, foot = np.empty(n), {s: np.empty(n) for s in char.foot_verts}
        for i in range(n):
            z = char.skin_z(rows[i])
            low[i] = min(a.min() for a in z)
            for s, verts in char.foot_verts.items():
                foot[s][i] = min(z[k][ix].min() for k, ix in verts)
        S['low'], S['low_foot'] = low, foot
    return S


# ---------------------------------------------------------------- analysis
def angle_deg(Ra, Rb):
    """Rotation angle between two stacks of 3x3 rotation matrices."""
    cos = ((Ra * Rb).sum((-1, -2)) - 1.0) / 2.0
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def name_words(name):
    """The words of a clip name, lower case: `Walk_Formal_Loop`, `walkFormalLoop` and `WALK formal-loop` alike."""
    return [w.lower() for w in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+', name)]


def name_hint(name):
    """'loop', 'one-shot' or None from the words of a clip name (see LOOP_WORDS)."""
    words = name_words(name)
    found = set(words)
    if found & LOOP_WORDS:
        return 'loop'
    if found & ONESHOT_WORDS or 'to' in words[1:-1]:
        return 'one-shot'
    if found & GAIT_WORDS:
        return 'loop'
    return 'one-shot' if found & WEAK_ONESHOT_WORDS else None


def runs_of(mask, cyclic):
    """[first, last] index runs of True, 2+ long. cyclic: a run can pass the end and wrap (last >= len)."""
    n = len(mask)
    if cyclic and mask.all():
        return [[0, n - 1]]
    out, i, stop = [], 0, n
    if cyclic and mask[0] and mask[-1]:
        while mask[i]:          # the run that wraps is counted from where it starts, near the end
            i += 1
        stop = n + i
    cur = None
    for k in range(i, stop + 1):
        on = k < stop and mask[k % n]
        if on and cur is None:
            cur = k
        elif not on and cur is not None:
            if k - cur >= 2:
                out.append([cur, k - 1])
            cur = None
    return sorted(out)


def planted_mask(contacts, n):
    """Frames 0 .. n-1 inside any of these [first, last] contacts (a contact past the last frame wraps)."""
    out = np.zeros(n, bool)
    for a, b in contacts:
        out[np.arange(a, b + 1) % n] = True
    return out


def motion_refs(char, samples):
    """(root bone or None, hips bone): the bones whose travel is the clip's travel. For an unknown rig the 'hips' is
    the first bone from the top of the largest hierarchy that moves in any clip."""
    hips = char.bone('hips')
    if hips is not None:
        root = char.bone('root')
        if root is None and char.parent[hips] >= 0:
            root = hips
            while char.parent[root] >= 0:
                root = int(char.parent[root])
        return root, hips
    if not char.nb:
        return None, None
    size = np.array([char.subtree(i).sum() for i in range(char.nb)])
    top = int(np.argmax(np.where(char.parent < 0, size, -1)))
    depth = np.zeros(char.nb, int)
    for j in range(char.nb):
        if char.parent[j] >= 0:
            depth[j] = depth[char.parent[j]] + 1
    under = char.subtree(top)
    order = sorted((j for j in range(char.nb) if under[j] and depth[j] <= 3), key=lambda j: (depth[j], -size[j]))
    for j in order:
        if any(np.linalg.norm(S['pos'][:, j] - S['pos'][0, j], axis=1).max() > ROOT_MOVES * char.scale for S in samples):
            return None, j
    return None, top


def root_excursion(S, root):
    return float(np.linalg.norm((S['pos'][:, root] - S['pos'][0, root])[:, :2], axis=1).max())


def analyse(char, clip, S, refs, forced=None):
    """The numbers for one clip. refs: motion_refs(); forced: 'loop' | 'one-shot' | None."""
    fps, P, s = clip['fps'], clip['frames'], char.scale
    pos, R = S['pos'], S['R']
    root, hips = refs
    r2 = lambda x, d=2: None if x is None else round(float(x), d)                     # noqa: E731
    out = {'name': clip['name'], 'source': clip['source'], 'fps': round(fps, 3), 'frames': P,
           'seconds': round(P / fps, 4), 'frame_start': round(clip['frame_start'], 3)}

    still = (np.linalg.norm(pos - pos[0], axis=2).max() < 0.002 * s and angle_deg(R[:1], R).max() < 0.2)

    # travel: on the root bone when it moves, else on the hips
    carrier = root if root is not None and root_excursion(S, root) > ROOT_MOVES * s else hips
    net = pos[P, carrier] - pos[0, carrier]
    net[2] = 0.0
    travel = float(np.linalg.norm(net))
    moved = travel > IN_PLACE_TOL * s

    def seam(T):
        d = np.linalg.norm(pos[P] - T - pos[0], axis=1)
        return float(d.max()) * 100, char.names[int(d.argmax())]

    seam_deg = float(angle_deg(R[0], R[P]).max())
    seam_cm, seam_bone = seam(net if moved else 0.0)
    hint = name_hint(clip['name'])
    if still:
        kind, why = 'pose', 'still'
    elif forced:
        kind, why = forced, 'flag'
    elif hint:
        kind, why = hint, 'name'
    else:   # no word in the name: a clip that ends close to where it starts is a loop
        kind, why = ('loop' if seam_deg <= 6.0 and seam_cm <= 3.0 * s else 'one-shot'), 'seam'
    if kind != 'one-shot' or carrier == root and root is not None:
        rm = moved
    elif root is not None:      # one-shot on a rig with a root bone that stays still: in place (a death falls, a
        rm = False              # sit-down shifts the hips, and neither is root motion)
    elif char.has_feet:         # no root bone: root motion when the feet end somewhere else too
        feet = sum(S['ball'][x][P] - S['ball'][x][0] for x in 'LR')[:2] / 2
        rm = travel > 0.10 * char.height and float(np.linalg.norm(feet)) > 0.10 * char.height
    else:
        rm = travel > 0.25 * char.height
    if rm != moved:
        seam_cm, seam_bone = seam(net if rm else 0.0)
    loop = kind == 'loop'
    out.update({'kind': kind, 'loop': loop, 'in_place': not rm, 'class_from': why,
                'class': 'pose' if kind == 'pose' else f'{kind} {"root-motion" if rm else "in-place"}',
                'loop_error_cm': r2(seam_cm), 'loop_error_deg': r2(seam_deg), 'loop_error_bone': seam_bone})

    # cyclic series: a loop plays frames 0 .. P-1 and then 0 again, moved on by the root travel of one cycle
    n = P if loop else P + 1
    T = pos[P, carrier] - pos[0, carrier] if loop else np.zeros(3)

    def unwrap(series, k):
        k = np.asarray(k)
        return series[k % n] + (k // n)[:, None] * T

    def contact_runs(masks):
        return [(side, a, b) for side, m in masks.items() for a, b in runs_of(m, loop)]

    def ground_velocity(runs):
        """Treadmill (in-place loop): the median step of a planted ball, along and across the travel. Else still."""
        v = np.zeros(2)
        if loop and not rm and runs:
            d = np.concatenate([np.diff(unwrap(S['ball'][side], np.arange(a, b + 1))[:, :2], axis=0)
                                for side, a, b in runs])
            u = d.mean(0)
            if np.linalg.norm(u) > 1e-9:
                u /= np.linalg.norm(u)
                w = np.array([-u[1], u[0]])
                v = (np.median(d @ u) * u + np.median(d @ w) * w) * fps
            if np.linalg.norm(v) < STILL_SPEED * s:
                v = np.zeros(2)
        return v

    masks = {}
    if char.has_feet:
        for side in 'LR':
            z = S['ball'][side][:n, 2]
            mask = z < z.min() + CONTACT_TOL * s
            if z.min() < char.ball_height[side] - GROUNDED_TOL * s:
                # The foot drops under the ground (an in-place jump hangs it there): planted is then the standing
                # height, and a foot that only passes through that height is not planted.
                step = np.abs(np.diff(z, append=z[:1] if loop else z[-1:]))
                mask = (np.abs(z - char.ball_height[side]) < CONTACT_TOL * s) & (step < 0.5 * CONTACT_TOL * s)
            if side in S.get('low_foot', {}):
                mask &= np.abs(S['low_foot'][side][:n] - char.ground) < GROUNDED_TOL * s
            masks[side] = mask
    runs = contact_runs(masks)
    v = ground_velocity(runs)               # velocity of the ground under the body, m/s
    if np.linalg.norm(v) > 0:
        # A low swing passes near the lowest height too (a crouch walk): a planted ball moves with the ground, so a
        # frame the ball reaches by stepping against the ground direction ends the contact.
        u = v / np.linalg.norm(v)
        for side in masks:
            along = np.diff(unwrap(S['ball'][side], np.arange(-1, n))[:, :2], axis=0) @ u * fps
            masks[side] &= along > -STILL_SPEED * s
        runs = contact_runs(masks)
        v = ground_velocity(runs)
    contacts = {'L': [], 'R': []}
    for side, a, b in runs:
        contacts[side].append([a, b])
    planted = {side: planted_mask(contacts[side], n) for side in contacts}
    slides, gaps = [], []
    for side, a, b in runs:
        k = np.arange(a, b + 1)
        p = unwrap(S['ball'][side], k)[:, :2]
        d = np.linalg.norm(p - p[0] - np.outer((k - a) / fps, v), axis=1)
        slides.append((float(d.max()) * 100, side, a, b))
        if side in S.get('low_foot', {}):
            gaps.append(float((S['low_foot'][side][k % n] - char.ground).max()) * 100)
    worst = max(slides, default=None)
    if rm:
        speed, direction = travel / (P / fps), net[:2] / travel
    elif np.linalg.norm(v) > 0:
        speed, direction = float(np.linalg.norm(v)), -v / np.linalg.norm(v)
    else:
        speed, direction = 0.0, None
    label = None
    if direction is not None and char.forward is not None:
        direction = np.array([direction @ char.right[:2], direction @ char.forward[:2]])
        label = DIRECTIONS[int(round(math.degrees(math.atan2(direction[0], direction[1])) / 45.0)) % 8]
    notes = []
    if loop and not rm and char.has_feet and not runs:
        notes.append('no contact, no speed: root_speed_mps 0 is not measured')
    if kind == 'one-shot' and not rm and moved:
        notes.append(f'in place, but the hips end {travel * 100:.0f} cm from the start: Unity Humanoid reads root '
                     'motion from the body, so the character moves unless Root Transform Position (XZ) is baked into '
                     'the pose')
    if S.get('object_offset'):
        o = S['object_offset']
        notes.append(f'keys the armature object at scale x{o["scale"]:g}, turned {o["turn_deg"]:g} deg, moved '
                     f'{o["move_cm"]:g} cm against the rest transform; measured as if it started at rest')
    out.update({'root_speed_mps': r2(speed, 3),
                'travel_dir': [r2(x, 3) for x in direction] if direction is not None else None,
                'travel_axes': None if direction is None else 'character' if char.forward is not None else 'world',
                'travel': label, 'contacts': contacts,
                'foot_slide_cm': r2(worst[0]) if worst else None,
                'slide_at': {'foot': worst[1], 'frames': [worst[2], worst[3]]} if worst else None,
                'contact_gap_cm': r2(max(gaps)) if gaps else None})

    # pops: second difference of each watched joint, against its own median
    joints = char.pop_joints()
    series = np.stack([S['ball'][j][:n] if isinstance(j, str) else pos[:n, j] for _, j in joints], axis=1)   # (n, J, 3)
    inside = wrap = at = None
    if loop and n >= 4:
        prev, nxt = np.roll(series, 1, 0), np.roll(series, -1, 0)
        prev[0] -= T
        nxt[-1] += T
        acc = np.linalg.norm(nxt - 2 * series + prev, axis=2)          # row k = frame k; rows 0 and n-1 touch the wrap
        frames = np.arange(n)
        is_wrap = (frames == 0) | (frames == n - 1)
    elif n >= 5:
        acc = np.linalg.norm(series[2:] - 2 * series[1:-1] + series[:-2], axis=2)
        frames = np.arange(1, n - 1)
        is_wrap = np.zeros(len(frames), bool)
    else:
        acc = None
    if acc is not None:
        med = np.median(acc, axis=0)
        for col, (_label, j) in enumerate(joints):      # a planted foot is still: its median is that of its swing
            if isinstance(j, str) and contacts[j]:
                swing = ~planted[j][frames]
                if swing.sum() >= 4:
                    med[col] = np.median(acc[swing, col])
        floor = np.array([POP_FLOOR_BODY if label in ('hips', 'head') else POP_FLOOR_LIMB for label, _ in joints]) * s
        ratio = acc / np.maximum(med, floor)
        i, j = np.unravel_index(int(ratio.argmax()), ratio.shape)
        at = {'joint': joints[j][0], 'frame': int(frames[i])}
        inside = float(ratio[~is_wrap].max()) if (~is_wrap).any() else None
        wrap = float(ratio[is_wrap].max()) if is_wrap.any() else None
        body_cols = [c for c, (label, _j) in enumerate(joints) if label in ('hips', 'head')]
        body = float(ratio[:, body_cols].max()) if body_cols else None
    else:
        body = None
    both = [x for x in (inside, wrap) if x is not None]
    out.update({'pop_ratio': r2(max(both), 1) if both else None, 'pop_inside': r2(inside, 1), 'pop_wrap': r2(wrap, 1),
                'pop_at': at, 'pop_body': r2(body, 1)})
    out.update({'lowest_cm': None, 'lowest_frame': None, 'grounded_lowest_cm': None})
    if 'low' in S:
        i = int(S['low'].argmin())
        out.update({'lowest_cm': r2((S['low'][i] - char.ground) * 100), 'lowest_frame': i})
        down = planted['L'] | planted['R']
        if down.any():       # an in-place jump hangs its feet under the origin plane: only frames on the ground count
            out['grounded_lowest_cm'] = r2((S['low'][:n][down].min() - char.ground) * 100)
    out.update({'object_offset': S.get('object_offset'), 'notes': notes})
    return out


def measure(char, clips, loops=(), oneshots=(), files=None, notes=None, raw=False):
    """Sample and analyse every clip. Returns the JSON-ready result (and the raw samples when raw=True)."""
    t0 = time.time()
    with playing(char):
        samples = [sample(char, c) for c in clips]
    refs = motion_refs(char, samples)
    on_root = refs[0] is not None and any(root_excursion(S, refs[0]) > ROOT_MOVES * char.scale for S in samples)
    rows = []
    for c, S in zip(clips, samples):
        forced = 'loop' if matches(c['name'], loops) else 'one-shot' if matches(c['name'], oneshots) else None
        rows.append(analyse(char, c, S, refs, forced))
    notes = list(notes or []) + [f'{r["name"]}: {x}' for r in rows for x in r['notes']]
    f = char.facts
    files = files or []
    res = {'file': files[0] if files else bpy.data.filepath, 'rig': char.rig.name, 'height_m': round(char.original_height, 4),
           'tris': f['tris'], 'bones': f['bones'], 'max_influences': f['max_influences'], 'materials': f['materials'],
           'clips': rows, 'files': files, 'scaled_to_m': f['height_m'] if char.original_height != char.height else None,
           'rig_note': char.rig.note, 'rig_bones': char.rig.bones, 'root_motion_on': None, 'rest': f,
           'notes': notes, 'frames_sampled': int(sum(S['n'] for S in samples)),
           'measure_seconds': round(time.time() - t0, 2), 'blender': bpy.app.version_string}
    if refs[1] is not None:
        res['root_motion_on'] = char.names[refs[0] if on_root else refs[1]]
    return (res, samples) if raw else res


# ---------------------------------------------------------------- output
def table(rows, header):
    """Fixed-width text table: left-align the first two columns, right-align the numbers."""
    rows = [[('-' if c is None else str(c)) for c in r] for r in rows]
    w = [max(len(r[i]) for r in [header] + rows) for i in range(len(header))]
    lines = []
    for r in [header] + rows:
        lines.append('  '.join(c.ljust(w[i]) if i < 2 else c.rjust(w[i]) for i, c in enumerate(r)).rstrip())
    return '\n'.join(lines)


def print_report(res):
    f = res['rest']
    size = f'{res["height_m"]:.2f} m' + (f' (measured at {res["scaled_to_m"]:g} m)' if res['scaled_to_m'] else '')
    print(f'{os.path.basename(res["file"])}: rig {res["rig"]}, {size}, {res["tris"]} tris, {res["bones"]} bones '
          f'({f["skin_bones"] if f["skin_bones"] is not None else "-"} skinned), {res["max_influences"]} influences, '
          f'{res["materials"]} materials, {f["meshes"]} meshes, facing {f["facing"] or "-"}')
    for n in res['notes']:
        print('note: ' + n)
    if res['clips']:
        head = ['clip', 'class', 'fps', 'frames', 'sec', 'seam_cm', 'seam_deg', 'm/s', 'dir', 'contacts', 'slide_cm',
                'pop_x', 'low_cm']
        rows = [[c['name'], c['class'], f'{c["fps"]:g}', c['frames'], f'{c["seconds"]:.2f}', c['loop_error_cm'],
                 c['loop_error_deg'], f'{c["root_speed_mps"]:.2f}', c['travel'] or ('-' if not c['travel_dir'] else 'world'),
                 f'{len(c["contacts"]["L"])}/{len(c["contacts"]["R"])}', c['foot_slide_cm'], c['pop_ratio'],
                 c['lowest_cm']] for c in res['clips']]
        print(table(rows, head))
    else:
        print('no clips')


class Parser(argparse.ArgumentParser):
    def error(self, message):
        """One line instead of the usage block, exit 2 as argparse does."""
        sys.stdout.flush()
        print(f'error: {message} (see --help)', file=sys.stderr)
        sys.stderr.flush()
        sys.exit(2)


def parser(description):
    """The arguments the three character tools share."""
    ap = Parser(prog='blender -b -P ' + os.path.basename(sys.argv[sys.argv.index('-P') + 1]
                                                                          if '-P' in sys.argv else 'char_measure.py') + ' --',
                                 description=description)
    ap.add_argument('files', nargs='+', help='model files (.fbx .glb .gltf, or one .blend) or a folder of them')
    ap.add_argument('--rig', default='auto', choices=['auto'] + list(rigmap.PRESETS))
    ap.add_argument('--character', help='the skinned character, when the files hold clips only')
    ap.add_argument('--height', type=float, help='measure as if the character were this tall (metres)')
    ap.add_argument('--clips', default='', help='only these clips (comma list, * and ? allowed)')
    ap.add_argument('--loop', default='', help='clips to treat as loops whatever their name')
    ap.add_argument('--oneshot', default='', help='clips to treat as one-shots whatever their name')
    ap.add_argument('--json', help='write the result here')
    return ap


def input_files(a):
    """Every file of the parsed arguments, the character first."""
    files = expand(a.files)
    if a.character:
        files = [a.character] + [f for f in files if os.path.realpath(f) != os.path.realpath(a.character)]
    return files


def setup(a):
    """COMMAND LINE ONLY (resets the session): load the files of parsed arguments. Returns (char, clips, notes)."""
    notes = []
    records = open_inputs(a.files, a.character)
    char, clips = build(records, a.rig, a.height, a.character, notes)
    if patterns(a.clips):
        clips = [c for c in clips if matches(c['name'], patterns(a.clips))]
        if not clips:
            raise InputError(f'no clip matches --clips {a.clips}')
    return char, clips, notes


def write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=1)
        fh.write('\n')


def _main(argv):
    t0 = time.time()
    a = parser('Measure a game character and its clips.').parse_args(argv)
    char, clips, notes = setup(a)
    t1 = time.time()
    res = measure(char, clips, patterns(a.loop), patterns(a.oneshot), input_files(a), notes)
    res['seconds'] = round(time.time() - t0, 2)
    print_report(res)
    print(f'{len(clips)} clips, {res["frames_sampled"]} frames in {res["seconds"]:.2f} s '
          f'(import {t1 - t0:.2f} s, measure {res["measure_seconds"]:.2f} s), Blender {res["blender"]}')
    if a.json:
        write_json(a.json, res)
        print(f'wrote {a.json}')


if __name__ == '__main__':
    run_main(_main)
