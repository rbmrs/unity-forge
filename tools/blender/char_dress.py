"""Dress a skinned base body in Blender, headless (forge-characters skill): an outfit fitted to the body, hair, held props.

  blender -b --factory-startup -P char_dress.py -- <body.fbx> --recipe <dress.json> --out <folder> [--stem <name>]
          [--clips <clip files ...>] [--check <clip,clip>] [--preview <png>] [--json <report.json>]

The recipe (tools/characters.py writes it from the game's art style and seed) lists the parts: shirt, trousers, boots,
gloves, jacket or coat, vest, hood, helmet, hat, belt, plates, bag, scarf, goggles, back (a long gun on the back), and
the held props (sword, staff, pistol, rifle, tool, lantern), each with its colours and shape numbers.

How a part is made:
  shells      shirt, trousers, boots, gloves, jacket, coat, vest, hood, helmet, plates: the body faces of a region
              (picked by bone weights and landmarks from the skeleton) pushed out along the body's normals, smoothed
              until the anatomy is gone, then pushed out again so every vertex keeps its gap above the layers under it.
              Skin weights are transferred from the nearest body surface. Each open edge gets a hem: a strip back to
              the surface under it, so no gap shows between the cloth and the body. A coat gets a skirt split at the
              front and the back, each half weighted to its thigh.
  bands       belt, straps, sashes, hat bands, goggles: rays cast onto the current outer surface around an axis.
  solids      buckles, pouches, bags, hats, goggle lenses, a long gun on the back: small meshes, rigid to one bone.
  hiding      body faces under a shell, and a shell's faces under an outer shell, are deleted (all but one ring under
              each edge), so nothing under a layer can poke through it.
  materials   two: the body's skin material as it was, and "Outfit": one atlas for clothes (painted in the body's UV
              layout), hair (the pack's hair texture tinted), eyes and swatches for solids and props, with a metallic
              and smoothness map. The body's Eyes and Eyebrows meshes join the outfit mesh. Two skinned meshes in all.
  props       one FBX each, origin at the grip: grip along +Z, forward (a barrel, a lantern's body) along -Y in Blender,
              which Unity reads as +Y and +Z. The Unity builder puts it on a hand socket.

--clips and --check: the poke-through check. Every clip named in --check (from the files in --clips) is sampled on the
dressed body (linear blend skinning, as Unity plays it); every vertex that stands under an outer layer in the rest
pose (a kept edge ring of the body, a kept edge ring of an inner layer) must stay under it. The report gives the worst
depth per joint region (knees, elbows, hips, shoulders) and per clip.

--preview also renders the see-through sheet (gate C32, seethrough.png): the dressed body over a key colour from 8
level views and 5 from above, two-sided as Unity draws the outfit; a hole straight through it shows in magenta.

Output in --out: <stem>.fbx (armature, Body, Outfit; the outfit in triangles), <stem>_Outfit.png, <stem>_Outfit_MS.png (R metallic,
A smoothness), <stem>_<Prop>.fbx per prop, and the report (--json): parts, triangles, coverage, poke-through, props.
Bad input prints one line and exits 2; a crash prints its traceback and exits 2.
"""
import argparse
import json
import math
import os
import sys
import tempfile
import time

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import char_measure as cm  # noqa: E402

ATLAS = 2048
CELLS = 8                    # swatch grid in the bottom-right quadrant
POKE_LIMIT_CM = 1.0          # proposal: a body vertex under the outfit may come out of it at most this far (1.80 m body)
POKE_RANGE = 0.035           # metres: an outer surface further than this does not cover the vertex
ZONES = ('hips', 'torso', 'chest', 'neck', 'head', 'arm', 'hand', 'leg', 'foot')
FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')
# worn items that sit on the cloth as rigid things, not cloth: left out of the poke-through pairs
SLEEVE_MAX = 0.88
BODY_GAP = 0.003    # every layer at least this far off the body at rest (C28 asks 1 mm)
SOLIDS = ('pouch', 'buckle', 'backpack', 'satchel', 'hat', 'helmet', 'goggle', 'lens', 'cargo', 'chest', 'back', 'cap',
          'holster', 'hair', 'Eye', 'eye', 'lace')
KEEP_UNDER = 0.022          # metres: an inner layer stays this far in under the front opening of the layer over it
KEEP_UNDER_GARMENT = 0.04     # metres: a pack's part stays this far in under the open edges of a layer over it
JOINTS = {'knee': ('thigh', 'calf'), 'elbow': ('upperarm', 'lowerarm'), 'hip': ('pelvis', 'thigh'),
          'shoulder': ('clavicle', 'upperarm', 'spine_03'), 'neck': ('head', 'neck'), 'wrist': ('lowerarm', 'hand'),
          'ankle': ('calf', 'foot'), 'waist': ('pelvis', 'spine'), 'back': ('spine_01', 'spine_02', 'spine_03')}


def zone_of(bone):
    b = bone.lower()
    if b.startswith(('thigh', 'calf')):
        return 'leg'
    if b.startswith(('foot', 'ball')):
        return 'foot'
    if b.startswith(('upperarm', 'lowerarm')):
        return 'arm'
    if b.startswith('hand') or b.startswith(FINGERS):
        return 'hand'
    if b.startswith('head'):
        return 'head'
    if b.startswith('neck'):
        return 'neck'
    if b.startswith(('spine_03', 'clavicle')):
        return 'chest'
    if b.startswith(('spine',)):
        return 'torso'
    return 'hips'


def gloss(kind, smooth):
    """Cloth and leather stay rough (roughness 0.8 or more: no latex trousers); plastic, metal and glass may shine."""
    return smooth if kind in ('plastic', 'metal', 'glass') else min(smooth, 0.2 if kind == 'leather' else 0.12)


def rgb(hexstr):
    h = hexstr.lstrip('#')
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)])


def srgb_to_linear(c):
    """The atlas is painted in sRGB, as the PNG stores it: palette colours go in as they are."""
    return np.asarray(c, float)


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------------------------------------------------- the body
class Body:
    """The base body in world space: vertices, normals, faces, UVs, weights, zones and landmarks."""

    def __init__(self, arm, obj, eyes, brows):
        self.arm, self.obj = arm, obj
        bpy.context.view_layer.update()
        me = obj.data
        self.mw = np.array(obj.matrix_world)
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get('co', co)
        self.V = (np.c_[co.reshape(n, 3), np.ones(n)] @ self.mw.T)[:, :3]
        nr = np.empty(n * 3, np.float32)
        me.vertex_normals.foreach_get('vector', nr)
        R = self.mw[:3, :3]
        self.N = nr.reshape(n, 3) @ np.linalg.inv(R)       # normals: inverse transpose
        self.N /= np.maximum(np.linalg.norm(self.N, axis=1, keepdims=True), 1e-9)
        self.faces = [tuple(p.vertices) for p in me.polygons]
        uvl = me.uv_layers.get('UVMap') or me.uv_layers[0]
        uv = np.empty(len(me.loops) * 2, np.float32)
        uvl.data.foreach_get('uv', uv)
        uv = uv.reshape(-1, 2)
        self.face_uv = [uv[p.loop_start:p.loop_start + p.loop_total].copy() for p in me.polygons]
        self.bones = [b.name for b in arm.data.bones]
        self.bi = {b: i for i, b in enumerate(self.bones)}
        B = len(self.bones)
        self.W = np.zeros((n, B), np.float32)
        gmap = {g.index: self.bi[g.name] for g in obj.vertex_groups if g.name in self.bi}
        for v in me.vertices:
            for g in v.groups:
                if g.group in gmap:
                    self.W[v.index, gmap[g.group]] = g.weight
        s = self.W.sum(1, keepdims=True)
        self.W = np.where(s > 0, self.W / np.maximum(s, 1e-9), self.W)
        zone_m = np.zeros((B, len(ZONES)), np.float32)
        for i, b in enumerate(self.bones):
            zone_m[i, ZONES.index(zone_of(b))] = 1
        Zv = self.W @ zone_m
        self.F = len(self.faces)
        self.fc = np.array([self.V[list(f)].mean(0) for f in self.faces])
        fz = np.array([Zv[list(f)].sum(0) for f in self.faces])
        self.fzone = np.array([ZONES[i] for i in fz.argmax(1)])
        # how much the head moves each face: a collar stops below the skin the head carries, or the chin and the jaw
        # come through it whenever the head turns
        hw = self.W[:, self.bi['Head']] if 'Head' in self.bi else np.zeros(n)
        self.fhead = np.array([hw[list(f)].max() for f in self.faces])
        carried = self.V[hw > 0.04]
        self.head_low = float(np.percentile(carried[:, 2], 2)) - 0.006 if len(carried) else 1e9
        # neighbours: faces that share a vertex
        self.vf = [[] for _ in range(n)]
        for fi, f in enumerate(self.faces):
            for v in f:
                self.vf[v].append(fi)
        self._landmarks(eyes, brows)

    def head(self, name):
        b = self.arm.data.bones[name]
        return np.array(self.arm.matrix_world @ b.head_local)

    def tail(self, name):
        b = self.arm.data.bones[name]
        return np.array(self.arm.matrix_world @ b.tail_local)

    def _landmarks(self, eyes, brows):
        h = self.head
        self.right = h('thigh_r') - h('thigh_l')
        self.right[2] = 0
        self.right /= np.linalg.norm(self.right)
        self.up = np.array([0.0, 0.0, 1.0])
        self.fwd = np.cross(self.up, self.right)
        self.ground = float(self.V[:, 2].min())
        self.top = float(self.V[:, 2].max())
        self.H = self.top - self.ground
        L = {}
        L['hip'] = float(h('thigh_l')[2])
        L['pelvis'] = float(h('pelvis')[2])
        L['waist'] = float(h('pelvis')[2] + 0.45 * (h('spine_01')[2] - h('pelvis')[2]))
        L['navel'] = float(h('spine_01')[2])
        L['chest'] = float(h('spine_03')[2])
        L['shoulder'] = float(h('upperarm_l')[2])
        L['neck'] = float(h('neck_01')[2])
        L['head'] = float(h('Head')[2])
        L['knee'] = float(h('calf_l')[2])
        L['ankle'] = float(h('foot_l')[2])
        L['top'] = self.top
        hv = self.V[self.W[:, self.bi['Head']] > 0.5]
        self.head_c = np.array([(hv[:, 0].min() + hv[:, 0].max()) / 2, (hv[:, 1].min() + hv[:, 1].max()) / 2,
                                (hv[:, 2].min() + hv[:, 2].max()) / 2])
        self.head_r = np.array([(hv[:, 0].max() - hv[:, 0].min()) / 2, (hv[:, 1].max() - hv[:, 1].min()) / 2])
        L['brow'] = L['head'] + 0.09
        if brows:
            L['brow'] = float(min((brows.matrix_world @ v.co).z for v in brows.data.vertices))
        L['eye'] = float(np.mean([(eyes.matrix_world @ v.co).z for v in eyes.data.vertices])) if eyes else L['brow'] - 0.02
        L['chin'] = L['head'] - 0.03
        self.L = L
        self.arm_axis = {}
        for s in 'lr':
            self.arm_axis[s] = (h(f'upperarm_{s}'), h(f'hand_{s}'))
        # per face: the side (by x along right), its arm parameter (0 shoulder joint, 0.5 elbow, 1 wrist), front depth
        side = (self.fc @ self.right) > 0
        self.fside = np.where(side, 'r', 'l')
        t = np.zeros(self.F)
        for s in 'lr':
            a, b = self.arm_axis[s]
            d = b - a
            m = self.fside == s
            t[m] = ((self.fc[m] - a) @ d) / (d @ d)
        self.ft = t
        self.flat = self.fc @ self.right                # lateral, + right
        spine = [h(n) for n in ('pelvis', 'spine_01', 'spine_02', 'spine_03', 'neck_01', 'Head')]
        zs = np.array([p[2] for p in spine])
        ys = np.array([p @ self.fwd for p in spine])
        self.spine_fwd = lambda z: np.interp(z, zs, ys)
        self.ffront = self.fc @ self.fwd - self.spine_fwd(self.fc[:, 2])
        self.fz = self.fc[:, 2]

    def params(self, P, W=None):
        """What the cuts read at each point: height z, the arm parameter t (0 shoulder joint, 0.5 elbow, 1 wrist; by
        the side the point is on), lateral (+ right of the centre line), front (ahead of the spine line), the head's
        weight, the distance to each shoulder joint, the head-centred front and the point itself."""
        P = np.asarray(P)
        c = self.head('pelvis') @ self.right
        lat = P @ self.right - c
        t = np.zeros(len(P))
        for s in 'lr':
            a, b = self.arm_axis[s]
            d = b - a
            m = (lat > 0) if s == 'r' else (lat <= 0)
            t[m] = ((P[m] - a) @ d) / (d @ d)
        out = {'z': P[:, 2], 't': t, 'lat': lat, 'front': P @ self.fwd - self.spine_fwd(P[:, 2]),
               'hfront': (P - self.head_c) @ self.fwd, 'P': P,
               'sh': np.minimum(np.linalg.norm(P - self.arm_axis['l'][0], axis=1),
                                np.linalg.norm(P - self.arm_axis['r'][0], axis=1))}
        out['head'] = W[:, self.bi['Head']] if W is not None and 'Head' in self.bi else np.zeros(len(P))
        return out

    def neighbours_all(self, mask):
        """Faces in mask whose every vertex-neighbour is also in mask (mask eroded by one ring)."""
        out = mask.copy()
        for fi in np.nonzero(mask)[0]:
            for v in self.faces[fi]:
                if not all(mask[g] for g in self.vf[v]):
                    out[fi] = False
                    break
        return out


# ---------------------------------------------------------------------------------------------------------- pieces
class Piece:
    """A part of the outfit mesh: world vertices, faces, per-corner atlas UVs, bone weights."""

    def __init__(self, name, B):
        self.name = name
        self.V = np.zeros((0, 3))
        self.faces = []
        self.uvs = []
        self.W = np.zeros((0, B), np.float32)
        self.body_face = []          # the body face each face came from (-1: none)
        self.trim = []               # face is in the edge ring (painted with the trim colour)

    def add(self, V, faces, uvs, W, body_face=None, trim=None):
        base = len(self.V)
        self.V = np.vstack([self.V, V])
        self.W = np.vstack([self.W, W.astype(np.float32)])
        self.faces += [tuple(base + i for i in f) for f in faces]
        self.uvs += [np.asarray(u, float) for u in uvs]
        self.body_face += list(body_face) if body_face is not None else [-1] * len(faces)
        self.trim += list(trim) if trim is not None else [False] * len(faces)


def clip(st, faces, uvs, bfs, f, cut_id):
    """Keeps the part of each face where f >= 0: faces across f = 0 are cut there (a new vertex on each crossed edge,
    every per-vertex array and the corner UVs interpolated), faces wholly below go. A clean edge along any smooth cut
    (a plane, a sphere, a curve), never the stair of the body's faces."""
    n0 = len(st['P0'])
    new, add = {}, {k: [] for k in st}

    def cut(a, c):
        key = (a, c) if a < c else (c, a)
        if key not in new:
            t = f[a] / (f[a] - f[c])
            for k in ('P0', 'N0', 'O'):
                add[k].append(st[k][a] + (st[k][c] - st[k][a]) * t)
            # the weights: a blend of the two ends, unless that blend needs more than 4 bones (cut back to 4 it moved
            # such a vertex up to 1.5 cm off its body in a pose): then the kept end's
            near = a if f[a] >= 0 else c     # the end the layer keeps: never the head's side of a collar
            if np.count_nonzero((st['W'][a] > 0.01) | (st['W'][c] > 0.01)) <= 4:
                add['W'].append(st['W'][a] + (st['W'][c] - st['W'][a]) * t)
                add['S'].append(st['S'][a] if t < 0.5 else st['S'][c])
                add['A'].append(st['A'][a] if t < 0.5 else st['A'][c])
                add['Z'].append(st['A'][c] if t < 0.5 else st['A'][a])
                add['T'].append(min(t, 1 - t) if st['A'][a] != st['A'][c] else 0.0)
            else:
                add['W'].append(st['W'][near])
                add['S'].append(st['S'][near])
                add['A'].append(st['A'][near])
                add['Z'].append(st['A'][near])
                add['T'].append(0.0)
            add['C'].append(cut_id)
            new[key] = n0 + len(add['S']) - 1
        return new[key]
    F, U, B = [], [], []
    for face, uv, bf in zip(faces, uvs, bfs):
        kin = [f[v] >= 0 for v in face]
        if all(kin):
            F.append(face), U.append(uv), B.append(bf)
            continue
        if not any(kin):
            continue
        out, ouv = [], []
        m = len(face)
        for i in range(m):
            a, c = face[i], face[(i + 1) % m]
            if f[a] >= 0:
                out.append(a)
                ouv.append(uv[i])
            if (f[a] >= 0) != (f[c] >= 0):
                t = f[a] / (f[a] - f[c])
                out.append(cut(a, c))
                ouv.append(uv[i] + (uv[(i + 1) % m] - uv[i]) * t)
        if len(out) >= 3:
            F.append(tuple(out)), U.append(np.array(ouv)), B.append(bf)
    st2 = {k: (np.vstack([st[k], np.array(add[k])]) if add[k] and np.ndim(st[k]) > 1 else
               np.concatenate([st[k], np.array(add[k])]) if add[k] else st[k]) for k in st}
    # drop the vertices no face uses
    used = sorted({v for f_ in F for v in f_})
    loc = {v: i for i, v in enumerate(used)}
    st2 = {k: v[used] for k, v in st2.items()}
    F = [tuple(loc[v] for v in f_) for f_ in F]
    return st2, F, U, B


def pad(piece, n, check):
    """New vertices on a layer: no source body vertex; check 2 = tested against the body, 0 = not tested."""
    if hasattr(piece, 'src') and n > 0:
        piece.src = np.concatenate([piece.src, np.full(n, -1)])
        piece.src2 = np.concatenate([piece.src2, np.full(n, -1)])
        piece.srct = np.concatenate([piece.srct, np.zeros(n)])
        piece.check = np.concatenate([piece.check, np.full(n, check)])


def edges_of(faces):
    e = {}
    for fi, f in enumerate(faces):
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            k = (a, b) if a < b else (b, a)
            e.setdefault(k, []).append((fi, a, b))
    return e


def laplace(P, faces, iters, lam=0.5, pinned=None):
    """Laplacian smoothing; boundary vertices move along the boundary only."""
    if iters <= 0 or not len(P):
        return P
    E = edges_of(faces)
    inner = np.array([k for k, v in E.items() if len(v) > 1], int).reshape(-1, 2)
    bnd = np.array([k for k, v in E.items() if len(v) == 1], int).reshape(-1, 2)
    on_b = np.zeros(len(P), bool)
    on_b[bnd.ravel()] = True
    allE = np.vstack([inner, bnd]) if len(bnd) else inner
    P = P.copy()
    for _ in range(iters):
        S, d = np.zeros_like(P), np.zeros(len(P))
        for EE, who in ((allE, ~on_b), (bnd, on_b)):
            if not len(EE):
                continue
            m = who[EE[:, 0]] | who[EE[:, 1]]
            ee = EE[m]
            for a, b in ((0, 1), (1, 0)):
                sel = who[ee[:, a]]
                np.add.at(S, ee[sel, a], P[ee[sel, b]])
                np.add.at(d, ee[sel, a], 1)
        D = np.where(d[:, None] > 0, S / np.maximum(d, 1)[:, None] - P, 0)
        if pinned is not None:
            D[pinned] = 0
        P += lam * D
    return P


def bvh_of(V, faces):
    return BVHTree.FromPolygons([tuple(map(float, v)) for v in V], [tuple(f) for f in faces], all_triangles=False)


def push_out(P, bvh, gap, reach=None):
    """Every point at least gap (scalar or per point) above the surface, along the nearest face normal (only where
    that face lies within reach, when given: a far face's plane says nothing about a point)."""
    gap = np.broadcast_to(np.asarray(gap, float), (len(P),))
    out = P.copy()
    for i, p in enumerate(P):
        loc, nrm, _idx, _d = bvh.find_nearest(Vector(p)) if reach is None else bvh.find_nearest(Vector(p), reach)
        if loc is None:
            continue
        loc, nrm = np.array(loc), np.array(nrm)
        s = (p - loc) @ nrm
        if s < gap[i]:
            out[i] = p + nrm * (gap[i] - s)
    return out


class Weights:
    """Skin weights from the nearest point of the body surface."""

    def __init__(self, body):
        self.body = body
        self.cache = {}

    def tree(self, zones):
        key = tuple(sorted(zones)) if zones else None
        if key not in self.cache:
            b = self.body
            tris = []
            for fi, f in enumerate(b.faces):
                if zones and b.fzone[fi] not in zones:
                    continue
                for k in range(1, len(f) - 1):
                    tris.append((f[0], f[k], f[k + 1]))
            tris = np.array(tris)
            self.cache[key] = (tris, BVHTree.FromPolygons([tuple(map(float, v)) for v in b.V], [tuple(t) for t in tris]))
        return self.cache[key]

    def at(self, P, zones=None):
        """Weights of the nearest body surface (only faces of these zones, when given)."""
        b = self.body
        tris, bvh = self.tree(zones)
        out = np.zeros((len(P), b.W.shape[1]), np.float32)
        for i, p in enumerate(P):
            loc, _n, idx, _d = bvh.find_nearest(Vector(p))
            t = tris[idx]
            A, Bv, C = b.V[t[0]], b.V[t[1]], b.V[t[2]]
            q = np.array(loc)
            v0, v1, v2 = Bv - A, C - A, q - A
            d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
            den = d00 * d11 - d01 * d01
            if abs(den) < 1e-12:
                bc = np.array([1.0, 0, 0])
            else:
                vv = (d11 * d20 - d01 * d21) / den
                ww = (d00 * d21 - d01 * d20) / den
                bc = np.clip(np.array([1 - vv - ww, vv, ww]), 0, 1)
                bc /= bc.sum()
            out[i] = bc @ b.W[t]
        return out

    def at_src(self, P):
        """Weights of the nearest body surface, with the triangle's three vertices and the point's barycentric
        weights in it (the check carries the layer with those three points)."""
        b = self.body
        tris, bvh = self.tree(None)
        W = np.zeros((len(P), b.W.shape[1]), np.float32)
        S = np.zeros((len(P), 3), int)
        Bc = np.zeros((len(P), 3))
        for i, p in enumerate(P):
            loc, _n, idx, _d = bvh.find_nearest(Vector(p))
            t = tris[idx]
            A, Bv, C = b.V[t[0]], b.V[t[1]], b.V[t[2]]
            v0, v1, v2 = Bv - A, C - A, np.array(loc) - A
            d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
            den = d00 * d11 - d01 * d01
            if abs(den) < 1e-12:
                bc = np.array([1.0, 0, 0])
            else:
                vv = (d11 * d20 - d01 * d21) / den
                ww = (d00 * d21 - d01 * d20) / den
                bc = np.clip(np.array([1 - vv - ww, vv, ww]), 0, 1)
                bc /= bc.sum()
            W[i], S[i], Bc[i] = bc @ b.W[t], t, bc
        return W, S, Bc


def rigid(B, bi, bone, n):
    W = np.zeros((n, B), np.float32)
    W[:, bi[bone]] = 1
    return W


def limit4(W):
    W = W.copy()
    if W.shape[1] > 4:
        keep = np.argsort(-W, axis=1)[:, :4]
        mask = np.zeros_like(W, bool)
        np.put_along_axis(mask, keep, True, axis=1)
        W[~mask] = 0
    W[W < 0.01] = 0
    s = W.sum(1, keepdims=True)
    return np.where(s > 0, W / np.maximum(s, 1e-9), W)


# ---------------------------------------------------------------------------------------------------------- the atlas
class Atlas:
    """Quadrants: bottom-left the clothes in body UV space, top-left hair, bottom-right swatch cells, top-right eyes."""

    def __init__(self, size, seed):
        self.size = size
        self.rng = np.random.default_rng(seed)
        self.cells = {}
        self.cell_info = []

    def body_uv(self, uv):
        return np.asarray(uv) * 0.5

    def hair_uv(self, uv):
        return np.array([0.0, 0.5]) + np.clip(np.asarray(uv), 0, 1) * 0.5

    def cell(self, colour, kind='cloth', metal=0.0, smooth=0.3):
        smooth = gloss(kind, smooth)
        key = (colour, kind, round(metal, 2), round(smooth, 2))
        if key not in self.cells:
            if len(self.cell_info) >= CELLS * CELLS:
                key = min(self.cells, key=lambda k: np.abs(rgb(k[0]) - rgb(colour)).sum())
            else:
                self.cells[key] = len(self.cell_info)
                self.cell_info.append(key)
        i = self.cells[key]
        cx, cy = i % CELLS, i // CELLS
        w = 0.5 / CELLS
        return (0.5 + cx * w + w * 0.12, cy * w + w * 0.12, w * 0.76)     # (u0, v0, span) with a margin

    def project(self, V, faces, cell, frame=None):
        """Per-corner UVs inside a cell: each face planar-projected along its dominant axis."""
        u0, v0, span = cell
        P = V if frame is None else (V - frame[0]) @ frame[1].T
        lo, hi = P.min(0), P.max(0)
        ext = np.maximum(hi - lo, 1e-6)
        uvs = []
        for f in faces:
            pts = P[list(f)]
            n = np.cross(pts[1] - pts[0], pts[2] - pts[0])
            ax = int(np.abs(n).argmax())
            a, b = [k for k in range(3) if k != ax]
            q = (pts[:, [a, b]] - lo[[a, b]]) / ext[[a, b]]
            uvs.append(np.c_[u0 + q[:, 0] * span, v0 + q[:, 1] * span])
        return uvs


def noise2(shape, scale, rng):
    """Smooth value noise in 0..1: a coarse random grid, upsampled bilinearly."""
    h, w = shape
    gh, gw = max(2, int(h / scale) + 2), max(2, int(w / scale) + 2)
    g = rng.random((gh, gw))
    y = np.linspace(0, gh - 1.001, h)
    x = np.linspace(0, gw - 1.001, w)
    y0, x0 = y.astype(int), x.astype(int)
    fy, fx = (y - y0)[:, None], (x - x0)[None, :]
    fy, fx = fy * fy * (3 - 2 * fy), fx * fx * (3 - 2 * fx)
    a = g[y0][:, x0]
    b = g[y0][:, x0 + 1]
    c = g[y0 + 1][:, x0]
    d = g[y0 + 1][:, x0 + 1]
    return a * (1 - fx) * (1 - fy) + b * fx * (1 - fy) + c * (1 - fx) * fy + d * fx * fy


def raster_faces(face_uvs, size):
    """A map of texels (size x size, row 0 = v 0) to the index of the face whose UV polygon covers them (-1 none)."""
    out = np.full((size, size), -1, np.int32)
    for fi, uv in enumerate(face_uvs):
        P = uv * size - 0.5
        for k in range(1, len(P) - 1):
            tri = np.array([P[0], P[k], P[k + 1]])
            x0, y0 = np.floor(tri.min(0)).astype(int)
            x1, y1 = np.ceil(tri.max(0)).astype(int)
            x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, size - 1), min(y1, size - 1)
            if x1 < x0 or y1 < y0:
                continue
            xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
            px, py = xs.ravel(), ys.ravel()
            (ax, ay), (bx, by), (cx, cy) = tri
            d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(d) < 1e-12:
                continue
            l1 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d
            l2 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d
            l3 = 1 - l1 - l2
            e = -0.02
            m = (l1 >= e) & (l2 >= e) & (l3 >= e)
            out[py[m], px[m]] = fi
    return out


def raster_bary(face_uvs, face_verts, size):
    """As raster_faces, and per texel the three vertices of the triangle (a fan of the face) it lies in and its
    barycentric weights: any per-vertex value (a position, a normal) can be read at each texel."""
    fid = np.full((size, size), -1, np.int32)
    vid = np.zeros((size, size, 3), np.int64)
    lam = np.zeros((size, size, 3), np.float32)
    for fi, (uv, fv) in enumerate(zip(face_uvs, face_verts)):
        P = np.asarray(uv) * size - 0.5
        for k in range(1, len(P) - 1):
            tri = np.array([P[0], P[k], P[k + 1]])
            x0, y0 = np.floor(tri.min(0)).astype(int)
            x1, y1 = np.ceil(tri.max(0)).astype(int)
            x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, size - 1), min(y1, size - 1)
            if x1 < x0 or y1 < y0:
                continue
            xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
            px, py = xs.ravel(), ys.ravel()
            (ax, ay), (bx, by), (cx, cy) = tri
            d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(d) < 1e-12:
                continue
            l1 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d
            l2 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d
            l3 = 1 - l1 - l2
            m = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
            L = np.clip(np.stack([l1, l2, l3], 1)[m], 0, None)
            L /= np.maximum(L.sum(1, keepdims=True), 1e-9)
            fid[py[m], px[m]] = fi
            vid[py[m], px[m]] = (fv[0], fv[k], fv[k + 1])
            lam[py[m], px[m]] = L
    return fid, vid, lam


def dilate(img, filled, steps):
    """Spreads filled texels into empty neighbours, steps times (UV seams stay clean when mipmapped)."""
    img, filled = img.copy(), filled.copy()
    for _ in range(steps):
        acc = np.zeros_like(img)
        cnt = np.zeros(filled.shape)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            s = np.roll(np.roll(filled, dy, 0), dx, 1)
            acc += np.roll(np.roll(img, dy, 0), dx, 1) * s[..., None]
            cnt += s
        grow = (~filled) & (cnt > 0)
        img[grow] = acc[grow] / cnt[grow][:, None]
        filled |= grow
    return img


def load_image(path):
    im = bpy.data.images.load(path, check_existing=False)
    w, h = im.size
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    return px.reshape(h, w, 4)


def resize(img, size):
    h, w = img.shape[:2]
    ys = (np.arange(size) * h / size).astype(int)
    xs = (np.arange(size) * w / size).astype(int)
    if h >= 2 * size:     # box filter by striding twice, then pick
        k = h // size
        img = img[:k * size, :k * size].reshape(size, k, size, k, -1).mean((1, 3))
        return img
    return img[ys][:, xs]


def save_png(path, rgba, linear_to_srgb=False):
    h, w = rgba.shape[:2]
    im = bpy.data.images.new(os.path.basename(path), w, h, alpha=True)
    if not linear_to_srgb:
        im.colorspace_settings.name = 'Non-Color'
    im.pixels.foreach_set(np.ascontiguousarray(rgba, np.float32).ravel())
    im.filepath_raw = path
    im.file_format = 'PNG'
    im.save()
    bpy.data.images.remove(im)


# ---------------------------------------------------------------------------------------------------------- the dresser
class Dresser:
    def __init__(self, body, recipe, atlas):
        self.b = body
        self.r = recipe
        self.atlas = atlas
        self.B = len(body.bones)
        self.wt = Weights(body)
        self.shells = []          # dicts: name, order, faces (body face ids kept), piece, occludes, colour, trim, ...
        self.pieces = []          # Pieces that are not shells
        self.paint = {}           # body face -> (order, colour, trim colour, pattern, kind)
        self.notes = []
        self.parts = []

    # -- the current outer surface, for the bands and solids
    def surface(self, zones=None):
        b = self.b
        V = [b.V]
        F = [[f for fi, f in enumerate(b.faces) if zones is None or b.fzone[fi] in zones]]
        off = len(b.V)
        for s in self.shells:
            p = s['piece']
            keep = [f for f, bf in zip(p.faces, p.body_face) if zones is None or (bf >= 0 and b.fzone[bf] in zones)]
            V.append(p.V)
            F.append([tuple(i + off for i in f) for f in keep])
            off += len(p.V)
        V = np.vstack(V)
        F = [f for ff in F for f in ff]
        Wall = np.vstack([b.W] + [s['piece'].W for s in self.shells])
        self.surface_w = np.array([Wall[list(f)].mean(0) for f in F]) if F else np.zeros((0, b.W.shape[1]))
        return bvh_of(V, F)

    def inner_bvh(self):
        return self.surface()

    def body_bvh(self):
        if getattr(self, '_body_bvh', None) is None:
            self._body_bvh = bvh_of(self.b.V, self.b.faces)
        return self._body_bvh

    # -- shells
    def shell(self, name, mask, offset, smooth=8, gap=None, order=None, colour='#808080', trim=None, pattern='plain',
              kind='cloth', metal=0.0, smoothness=0.3, occludes=True, stiff=False, lips=True, rigid_bone=None,
              ground=False, camo=None, final=0, final_gap=0.003, cuts=(), tape=0.012, tapes=None, hem_follow=None):
        """A layer over the body: the body faces of mask, cut along smooth surfaces (cuts: (name, fn); fn of the
        vertex parameters, the layer keeps fn >= 0), pushed out along the body's normals, smoothed, pushed out again
        to keep its gap over the layers under it. Each open edge gets a hem back to the surface under it and a trim
        tape on top (tapes: per cut name, its width; a lapel or a cuff is a wide one)."""
        b = self.b
        if cuts:      # faces where any corner is kept by every cut: the cuts make the edge
            keepv = np.ones((len(b.V), len(cuts)), bool)
            pv = b.params(b.V, b.W)
            for k, (_n, fn) in enumerate(cuts):
                keepv[:, k] = fn(pv) >= 0
            fk = np.array([[keepv[list(f), k].any() for k in range(len(cuts))] for f in b.faces])
            mask = mask & fk.all(1)
        fids = np.nonzero(mask)[0]
        if not len(fids):
            self.notes.append(f'{name}: no body faces in its region')
            return None
        used = sorted({v for fi in fids for v in b.faces[fi]})
        loc = {v: i for i, v in enumerate(used)}
        faces = [tuple(loc[v] for v in b.faces[fi]) for fi in fids]
        uvs = [self.atlas.body_uv(b.face_uv[fi]) for fi in fids]
        bfs = list(fids)
        offv = np.broadcast_to(np.asarray(offset, float), (len(b.V),))
        st = {'P0': b.V[used].copy(), 'N0': b.N[used].copy(), 'O': offv[used].copy(), 'W': b.W[used].copy(),
              'S': np.array(used), 'A': np.array(used), 'Z': np.array(used), 'T': np.zeros(len(used)),
              'C': np.full(len(used), -1)}
        for k, (_n, fn) in enumerate(cuts):
            st, faces, uvs, bfs = clip(st, faces, uvs, bfs, fn(b.params(st['P0'], st['W'])), k)
        if not faces:
            self.notes.append(f'{name}: nothing left after its cuts')
            return None
        P0, N0, off, Wsrc = st['P0'], st['N0'], st['O'], st['W']
        fault = os.environ.get('FORGE_DRESS_FAULT', '') if name == 'shirt' else ''   # regression cases for the check
        if fault == 'thin':
            off = off * 0 + 0.0012
            gap, smooth = 0.0004, 30
        N0 = N0 / np.maximum(np.linalg.norm(N0, axis=1, keepdims=True), 1e-9)
        n = len(P0)
        dirs = N0.copy()
        sole = np.zeros(n, bool)
        toe = np.zeros(n)
        if ground:      # the sole: pushed out sideways only, and it stays on the ground
            low = P0[:, 2] < b.ground + 0.03
            dirs[low & (dirs[:, 2] < 0), 2] = 0.0
            dirs /= np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-6)
            sole = P0[:, 2] < b.ground + 0.012
            ahead = (P0 - P0.mean(0)) @ b.fwd
            toe = smoothstep(0.0, 0.08, ahead) * (P0[:, 2] < b.ground + 0.06)
            off = off + 0.01 * toe
        P = P0 + dirs * off[:, None]
        sole_z = P[sole, 2].copy()
        inner = self.inner_bvh()
        gap = off * 0.65 if gap is None else np.broadcast_to(np.asarray(gap, float), (n,)).copy()
        final_gap = np.broadcast_to(np.asarray(final_gap, float), (n,)).copy()
        if ground:      # toes: far enough off that their bumps melt into one toe cap
            gap += 0.008 * toe
            final_gap += 0.01 * toe
        for _ in range(4):
            P = laplace(P, faces, smooth, 0.5)
            P[sole, 2] = np.minimum(P[sole, 2], sole_z)
            P = push_out(P, inner, gap)
        if final:       # a last smoothing that may come closer than gap (toes, knuckles), never inside
            P = laplace(P, faces, final, 0.5)
            P[sole, 2] = np.minimum(P[sole, 2], sole_z)
            P = push_out(P, inner, final_gap)
        # and never inside the body itself: the nearest face of the layers under it can be a hem or a tape that faces
        # inward, and a jacket over one sank 1.8 cm into the chest at rest (gate C28's thinnest layer)
        P = push_out(P, self.body_bvh(), np.minimum(gap, BODY_GAP))
        if ground:      # soles: nothing below the body's lowest point
            P[:, 2] = np.maximum(P[:, 2], b.ground)
        # the weights of the body point each layer vertex grew from (interpolated along a cut): every layer over a
        # body point moves as that point does, so layers keep their order in every pose
        W = Wsrc.copy()
        if fault == 'rigid':
            W = rigid(self.B, b.bi, 'spine_03', n)
        elif fault == 'blur':
            nb = {}
            for f in faces:
                for i_ in f:
                    nb.setdefault(i_, set()).update(f)
            for _k in range(15):
                W = np.array([W[list(nb[i_])].mean(0) for i_ in range(n)])
        follow_hem = np.zeros(n)
        if hem_follow:   # a jacket's or a coat's hem rides on the thighs: toward the leg under it, near the hem
            hz, hh = hem_follow
            follow_hem = 0.7 * (1 - smoothstep(hz, hz + hh, P0[:, 2]))
            pick = np.nonzero(follow_hem > 0.02)[0]
            if len(pick):
                legw = self.wt.at(P0[pick], ('leg',))
                W[pick] = W[pick] * (1 - follow_hem[pick, None]) + legw * follow_hem[pick, None]
        if stiff:        # plates: one blend of weights for the whole plate, so it moves as one piece
            W = np.repeat(W.mean(0, keepdims=True), n, 0)
        if rigid_bone:
            W = rigid(self.B, b.bi, rigid_bone, n)
        E = edges_of(faces)
        piece = Piece(name, self.B)
        piece.add(P, faces, uvs, W, body_face=bfs, trim=[False] * len(faces))
        piece.src = st['S'].copy()
        piece.src2 = st['Z'].copy()       # a vertex on a cut lies between two body vertices: the other one and how far
        piece.srct = st['T'].copy()
        if not (stiff or rigid_bone):
            follow_under(self, piece, order if order is not None else len(self.shells))
        piece.check = np.where(follow_hem > 0.02, 2, 2 if (stiff or rigid_bone) else 1)
        self._trim = trim or '#%02x%02x%02x' % tuple(int(x * 255 * 0.62) for x in rgb(colour))
        self._kind, self._metal, self._smooth = kind, metal, smoothness
        if lips:
            self.lips(piece, E, inner, P)
            self.tape(piece, E, P, st['C'], [c[0] for c in cuts], tape, tapes or {})
        order = len(self.shells) if order is None else order
        s = {'name': name, 'order': order, 'piece': piece, 'occludes': occludes, 'colour': colour, 'trim': trim,
             'pattern': pattern, 'kind': kind, 'metal': metal, 'smooth': smoothness, 'faces': set(int(x) for x in bfs),
             'camo': camo, 'cuts': list(cuts)}
        self.shells.append(s)
        return s

    def tape(self, piece, E, P, cut_of, cut_names, width, widths):
        """A trim tape over each open edge of a layer: a band lying on the cloth along the edge, 2.5 mm proud, in the
        trim colour, with a rolled edge. Its width per cut (a lapel, a cuff) or the default."""
        bedges = [(fi, a, c) for k, v in E.items() if len(v) == 1 for (fi, a, c) in v]
        if not bedges or width <= 0:
            return
        fn = np.zeros((len(piece.faces), 3))
        for fi, f in enumerate(piece.faces):
            if len(f) >= 3:
                q = piece.V[list(f)]
                fn[fi] = np.cross(q[1] - q[0], q[2] - q[0])
        vn, inward, tang = {}, {}, {}
        for fi, a, c in bedges:
            cen = piece.V[list(piece.faces[fi])].mean(0)
            mid = (P[a] + P[c]) / 2
            for v in (a, c):
                vn[v] = vn.get(v, 0) + fn[fi]
                inward[v] = inward.get(v, 0) + (cen - mid)
                tang[v] = tang.get(v, 0) + (P[c] - P[a])
        cell = self.atlas.cell(self._trim, self._kind, self._metal, min(self._smooth, 0.25))
        u0, v0, sp = cell
        idx = {}
        NV, NW = [], []
        for v in vn:
            n = vn[v] / max(np.linalg.norm(vn[v]), 1e-9)
            t = np.cross(n, tang[v])      # across the edge, on the cloth; toward the cloth's side of it
            if t @ inward[v] < 0:
                t = -t
            t /= max(np.linalg.norm(t), 1e-9)
            k = cut_of[v] if v < len(cut_of) else -1
            w = widths.get(cut_names[k], width) if k >= 0 else width
            if callable(w):
                w = float(w(P[v]))
            lift = 0.0025 + (0.002 if w > 0.02 else 0.0)
            base = len(piece.V) + len(NV)
            NV += [P[v] + n * lift, P[v] + n * lift + t * w]
            NW += [piece.W[v], piece.W[v]]
            idx[v] = base
        piece.V = np.vstack([piece.V, np.array(NV)])
        piece.W = np.vstack([piece.W, np.array(NW, np.float32)])
        for fi, a, c in bedges:
            if a not in idx or c not in idx:
                continue
            ao, ai, co, ci = idx[a], idx[a] + 1, idx[c], idx[c] + 1
            for f in ((ao, co, ci, ai), (c, a, ao, co)):
                piece.faces.append(f)
                piece.uvs.append(np.array([[u0, v0], [u0 + sp, v0], [u0 + sp, v0 + sp], [u0, v0 + sp]]))
                piece.body_face.append(-1)
                piece.trim.append(True)
        if hasattr(piece, 'src'):
            pad(piece, len(NV), 0)

    def lips(self, piece, E, inner, P):
        """A hem: each open edge joined back to the surface under it (when that surface is near)."""
        bedges = [(a, b2) for k, v in E.items() if len(v) == 1 for (_fi, a, b2) in v]
        if not bedges:
            return
        verts = sorted({v for e in bedges for v in e})
        idx = {}
        NV, NW, NU = [], [], []
        uv_of = {}
        for f, uv in zip(piece.faces, piece.uvs):
            for v, u in zip(f, uv):
                uv_of[v] = u
        for v in verts:
            p = P[v]
            loc, nrm, _i, dist = inner.find_nearest(Vector(p))
            if loc is None or dist > 0.03:
                continue
            q = np.array(loc) + np.array(nrm) * 0.0015
            idx[v] = len(piece.V) + len(NV)
            NV.append(q)
            NW.append(piece.W[v])
            NU.append(uv_of.get(v, np.zeros(2)))
        if not NV:
            return
        faces, uvs = [], []
        for a, c in bedges:
            if a in idx and c in idx:
                faces.append((c, a, idx[a] - len(piece.V), idx[c] - len(piece.V)))
        # add() offsets faces by the base: rebuild with absolute indices
        base = len(piece.V)
        piece.V = np.vstack([piece.V, np.array(NV)])
        piece.W = np.vstack([piece.W, np.array(NW, np.float32)])
        pad(piece, len(NV), 0)
        cell = self.atlas.cell(self._trim, self._kind, self._metal, self._smooth)
        for c, a, ia, ic in faces:
            piece.faces.append((c, a, base + ia, base + ic))
            u0, v0, span = cell
            piece.uvs.append(np.array([[u0, v0], [u0 + span, v0], [u0 + span, v0 + span], [u0, v0 + span]]))
            piece.body_face.append(-1)
            piece.trim.append(True)

    def skirt(self, s, length, flare, rows=4, hem=None):
        """A coat's skirt: rows hung from the shell's lowest open edge, split at the front and the back, each half
        weighted more and more to its thigh going down; both sides of the cloth."""
        b, p = self.b, s['piece']
        shell_faces = [f if bf >= 0 else () for f, bf in zip(p.faces, p.body_face)]    # the hems (lips) left out
        E = edges_of(shell_faces)
        bedges = [(fi, a, c) for k, v in E.items() if len(v) == 1 for (fi, a, c) in v]
        zcut = (hem if hem is not None else min(p.V[a][2] for _f, a, _c in bedges)) + 0.05
        # the hem: open edges low on the body with their face above them
        low = [(a, c) for fi, a, c in bedges if p.V[a][2] < zcut and p.V[c][2] < zcut
               and p.V[list(p.faces[fi])].mean(0)[2] > (p.V[a][2] + p.V[c][2]) / 2]
        if os.environ.get('FORGE_DRESS_DEBUG'):
            zs = sorted(round(float(p.V[a][2]), 3) for _f, a, _c in bedges)
            print(f'  skirt: {len(bedges)} open edges, z {zs[:3]}..{zs[-3:]}, hem {hem}, zcut {zcut:.3f}, low {len(low)}')
        if not low:
            return
        centre = np.array([0.0, 0.0])
        cx = b.head('pelvis')
        # split at the back: drop the low edge that crosses the back centre line
        def lat(v):
            return p.V[v] @ b.right
        keep = []
        for a, c in low:
            back = (p.V[a] @ b.fwd - b.spine_fwd(p.V[a][2])) < 0
            if back and np.sign(lat(a) - cx @ b.right) != np.sign(lat(c) - cx @ b.right):
                continue
            keep.append((a, c))
        top = sorted({v for e in keep for v in e})
        uv_of = {}
        for f, uv in zip(p.faces, p.uvs):
            for v, u in zip(f, uv):
                uv_of[v] = u
        thigh = {s_: b.bi[f'thigh_{s_}'] for s_ in 'lr'}
        rows_idx = {v: [v] for v in top}
        NV, NW, NU = [], [], []
        for v in top:
            q = p.V[v]
            radial = q - cx
            radial[2] = 0
            radial /= max(np.linalg.norm(radial), 1e-6)
            side = 'r' if (q - cx) @ b.right > 0 else 'l'
            thigh_w = rigid(self.B, b.bi, f'thigh_{side}', 1)[0]
            for k in range(1, rows + 1):
                f = k / rows
                pos = q + np.array([0, 0, -length * f]) + radial * flare * f
                # each half of the skirt hangs from the hem and goes over to its thigh going down: its lowest row moves
                # as the thigh does (the nearest leg surface was a buttock's at the back: the thigh swung 6 cm into it)
                g = f
                w = p.W[v] * (1 - g) + thigh_w * g
                rows_idx[v].append(len(p.V) + len(NV))
                NV.append(pos)
                NW.append(w)
                NU.append(uv_of[v] + np.array([0.0, -0.002 * k]))
        base = len(p.V)
        allV = np.vstack([p.V, np.array(NV)])
        # keep the cloth off the legs and the layers under it, as they stand
        newi = np.arange(base, len(allV))
        leg_surface = self.surface(zones=('leg', 'hips', 'torso', 'foot'))
        allV[newi] = push_out(allV[newi], leg_surface, 0.04)
        allV[newi] = laplace_rows(allV, newi)
        p.V = allV
        p.W = np.vstack([p.W, np.array(NW, np.float32)])
        cell = self.atlas.cell(s['colour'], s['kind'], s['metal'], s['smooth'])
        tcell = self.atlas.cell(s['trim'] or s['colour'], s['kind'], s['metal'], s['smooth'])
        p.skirt_from = len(p.faces)
        sk_faces = []
        for a, c in keep:
            ra, rc = rows_idx[a], rows_idx[c]
            for k in range(rows):
                sk_faces.append(((c, a, ra[k + 1], rc[k + 1]) if k == 0 else (rc[k], ra[k], ra[k + 1], rc[k + 1]), k == rows - 1))
        uv_cloth = self.atlas.project(p.V, [f for f, _t in sk_faces], cell)
        for (f, last), uv in zip(sk_faces, uv_cloth):
            p.faces.append(f)
            p.uvs.append(uv)
            p.body_face.append(-1)
            p.trim.append(last)
        # the inside of the cloth: the same rows 4 mm in, faces reversed, joined at the hem
        inner_i = {}
        for v in top:
            for k in range(1, rows + 1):
                i = rows_idx[v][k]
                q = p.V[i].copy()
                radial = q - cx
                radial[2] = 0
                radial /= max(np.linalg.norm(radial), 1e-6)
                inner_i[(v, k)] = len(p.V)
                p.V = np.vstack([p.V, q - radial * 0.004])
                p.W = np.vstack([p.W, p.W[i:i + 1]])
        u0, v0, sp = tcell
        flat = np.array([[u0, v0], [u0 + sp, v0], [u0 + sp, v0 + sp], [u0, v0 + sp]])
        for a, c in keep:
            for k in range(1, rows):
                p.faces.append((inner_i[(a, k)], inner_i[(c, k)], inner_i[(c, k + 1)], inner_i[(a, k + 1)]))
                p.uvs.append(flat * 0.0 + np.array([cell[0] + cell[2] / 2, cell[1] + cell[2] / 2]))
                p.body_face.append(-1)
                p.trim.append(False)
            p.faces.append((rows_idx[c][rows], rows_idx[a][rows], inner_i[(a, rows)], inner_i[(c, rows)]))
            p.uvs.append(flat)
            p.body_face.append(-1)
            p.trim.append(True)
        pad(p, len(p.V) - len(p.src), 2)
        s['skirt'] = True

    # -- bands: rays onto the outer surface around an axis
    def band(self, name, centre, u, v, width, thick, gap, colour, kind='leather', metal=0.0, smoothness=0.35,
             zones=None, segments=40, arc=(0.0, 2 * math.pi), bone=None, rigid_bone=None):
        """A band around the line through centre along u x v: for each angle a ray from outside, in the plane spanned
        by u and v, onto the surface; three rays across its width so both edges follow the surface."""
        b = self.b
        surf = self.surface(zones)
        nrm_axis = np.cross(u, v)
        nrm_axis /= np.linalg.norm(nrm_axis)
        closed = abs(arc[1] - arc[0] - 2 * math.pi) < 1e-6
        n = segments if closed else segments + 1
        rows = []
        for k in range(n):
            a = arc[0] + (arc[1] - arc[0]) * k / segments
            d = math.cos(a) * u + math.sin(a) * v
            row = []
            for w in (-width / 2, width / 2):
                o = centre + nrm_axis * w + d * 1.0
                hit, hn, fi_, _dist = surf.ray_cast(Vector(o), Vector(-d), 1.0)
                if hit is None:
                    row = None
                    break
                hit, hn = np.array(hit), np.array(hn)
                row.append((hit + hn * gap, hn, self.surface_w[fi_]))
            rows.append(row)
        good = [r for r in rows if r is not None]
        if len(good) < 3:
            self.notes.append(f'{name}: the band found no surface')
            return None
        # missing rays (a gap between limbs): take the neighbours' average
        for i, r in enumerate(rows):
            if r is None:
                j = next((rows[(i + s) % n] for s in range(1, n) if rows[(i + s) % n] is not None), good[0])
                rows[i] = j
        V, faces, BW = [], [], []
        for (p0, n0, w0), (p1, n1, w1) in rows:
            V += [p0, p1, p0 - n0 * thick, p1 - n1 * thick]
            BW += [w0, w1, w0, w1]
        V = np.array(V)
        # outer face of each segment and its two side faces (the inside lies on the body)
        segs = range(n) if closed else range(n - 1)
        for k in segs:
            a, c = 4 * k, 4 * ((k + 1) % n)
            faces.append((a, c, c + 1, a + 1))          # outer
            faces.append((a + 2, c + 2, c, a))          # one side
            faces.append((a + 1, c + 1, c + 3, a + 3))  # other side
        # orient: the outer face's normal must point away from the axis
        f0 = faces[0]
        nn = np.cross(V[f0[1]] - V[f0[0]], V[f0[2]] - V[f0[0]])
        mid = V[list(f0)].mean(0)
        if nn @ (mid - centre - nrm_axis * ((mid - centre) @ nrm_axis)) < 0:
            faces = [tuple(reversed(f)) for f in faces]
        cell = self.atlas.cell(colour, kind, metal, smoothness)
        uvs = self.atlas.project(V, faces, cell)
        # the weights of the cloth (or skin) each ray landed on: the band moves as the layer under it does
        W = rigid(self.B, b.bi, rigid_bone, len(V)) if rigid_bone else np.array(BW, np.float32)
        piece = Piece(name, self.B)
        piece.add(V, faces, uvs, W)
        self.pieces.append(piece)
        return piece, rows

    # -- solids
    def solid(self, name, bm, matrix, colour, kind='leather', metal=0.0, smoothness=0.35, bone=None, weights=None,
              zones=None):
        bm.transform(matrix)
        bm.verts.ensure_lookup_table()
        V = np.array([v.co for v in bm.verts])
        faces = [tuple(v.index for v in f.verts) for f in bm.faces]
        bm.free()
        cell = self.atlas.cell(colour, kind, metal, smoothness)
        uvs = self.atlas.project(V, faces, cell)
        if weights is not None:
            W = np.repeat(np.asarray(weights, np.float32)[None], len(V), 0)
        elif bone:
            W = rigid(self.B, self.b.bi, bone, len(V))
        else:
            W = self.wt.at(V, zones)
        piece = Piece(name, self.B)
        piece.add(V, faces, uvs, W)
        self.pieces.append(piece)
        return piece

    def layer_weights(self, P, zones=None):
        """Weights for a band lying on the cloth: the weights of the nearest cloth vertex (so the band moves as the
        layer under it does), else of the nearest body surface."""
        from mathutils.kdtree import KDTree
        src = [(s_['piece'].V[:len(s_['piece'].src)], s_['piece'].W[:len(s_['piece'].src)]) for s_ in self.shells
               if hasattr(s_['piece'], 'src') and not s_['name'].startswith(('pauldron', 'chestplate', 'helmet'))]
        if not src:
            return self.wt.at(P, zones)
        V = np.vstack([v for v, _w in src])
        W = np.vstack([w for _v, w in src])
        kd = KDTree(len(V))
        for i, v in enumerate(V):
            kd.insert(Vector(v), i)
        kd.balance()
        out = self.wt.at(P, zones)
        for i, p_ in enumerate(P):
            _co, j, dist = kd.find(Vector(p_))
            if dist < 0.04:
                out[i] = W[j]
        return out

    def hit(self, origin, direction, zones=None):
        surf = self.surface(zones)
        loc, nrm, _i, _d = surf.ray_cast(Vector(origin), Vector(direction), 2.0)
        return (np.array(loc), np.array(nrm)) if loc is not None else (None, None)


def laplace_rows(V, idx):
    return V[idx]


def frame_matrix(origin, x, y, z):
    M = Matrix.Identity(4)
    for i in range(3):
        M[i][0], M[i][1], M[i][2], M[i][3] = x[i], y[i], z[i], origin[i]
    return M


def box(sx, sy, sz, bevel=0.0):
    """A box of these sizes along local x, y and z, centred on the origin, its edges bevelled."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=1, affect='EDGES', profile=0.5)
    return bm


def cylinder(r1, r2, depth, segments=16, caps=True):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=caps, cap_tris=False, segments=segments, radius1=r1, radius2=r2, depth=depth)
    return bm


# ---------------------------------------------------------------------------------------------------------- the parts
def build_parts(d, recipe):
    b = d.b
    L = b.L
    fz, ft, zone, front, lat = b.fz, b.ft, b.fzone, b.ffront, b.flat
    torso = np.isin(zone, ('hips', 'torso', 'chest'))
    parts = sorted(recipe.get('parts', []), key=lambda p: p.get('order', 0))
    has = {p['part'] for p in parts}
    boots = next((p for p in parts if p['part'] == 'boots'), None)
    boot_top = {'ankle': L['ankle'] + 0.09, 'mid': L['ankle'] + 0.22, 'knee': L['knee'] - 0.05}.get(
        (boots or {}).get('height', 'mid'), L['ankle'] + 0.22) if boots else None
    for p in parts:
        kind = p['part']
        col, trim = p.get('color', '#777777'), p.get('trim')
        common = dict(colour=col, trim=trim, pattern=p.get('pattern', 'plain'), kind=p.get('kind', 'cloth'),
                      metal=p.get('metal', 0.0), smoothness=p.get('smooth', 0.3), order=p.get('order', 0),
                      camo=p.get('camo'))
        nohead = ('collar', lambda q: b.head_low - q['z'])    # stop below the skin the head carries: a plane
        if kind == 'trousers':
            length = p.get('length', 'long')
            cuff = {'long': L['ankle'] + 0.03, 'shorts': L['knee'] + 0.07, 'capri': L['knee'] - 0.13}[length]
            if boot_top and length == 'long' and p.get('tucked', True):
                cuff = boot_top - 0.05
            top = L['waist'] + 0.025
            m = torso | (zone == 'leg')
            baggy = p.get('baggy', 0.0)
            vz = b.V[:, 2]
            off = (0.012 + 0.006 * smoothstep(L['knee'] + 0.05, L['hip'], vz)
                   + baggy * 0.026 * smoothstep(L['hip'] - 0.05, L['knee'], vz) * (1 - smoothstep(L['knee'] - 0.1, L['ankle'], vz) * 0.4))
            d.shell('trousers', m, off, smooth=16, cuts=[('top', lambda q: top - q['z']), ('hem', lambda q: q['z'] - cuff)],
                    tapes={'top': 0.0, 'hem': 0.014}, **common)
            if p.get('pockets'):
                worn = {pr.get('holster') for pr in recipe.get('props', [])}
                sides = ''.join(x for x, taken in (('l', 'belt'), ('r', 'hip')) if taken not in worn and not (taken == 'hip' and True in worn))
                cargo_pockets(d, p, sides)     # a pocket never sits under a holster or a tool on the belt
        elif kind == 'shirt':
            hem = L['waist'] - 0.02 if p.get('tucked', True) else L['hip'] - 0.055
            collar = L['neck'] + {'crew': 0.015, 'high': 0.05, 'v': 0.015}[p.get('collar', 'crew')]
            sleeve = p.get('sleeve', 0.95)
            m = (torso | np.isin(zone, ('leg', 'neck', 'arm'))) & ~np.isin(zone, ('head', 'hand', 'foot'))
            cuts = [('hem', lambda q: q['z'] - hem), ('collar', lambda q: collar - q['z']), nohead,
                    ('sleeve', lambda q: sleeve - q['t'])]
            if p.get('collar') == 'v':
                vb = L['chest'] + 0.04
                cuts.append(('vneck', lambda q: np.maximum.reduce([np.abs(q['lat']) - (0.9 * (q['z'] - vb) + 0.012),
                                                                   -q['front'], vb - q['z']])))
            loose = p.get('loose', 0.0)
            vz = b.V[:, 2]
            off = 0.011 + 0.006 * smoothstep(L['navel'] - 0.05, L['chest'], vz) + loose * 0.016 * (1 - smoothstep(L['navel'], L['chest'] + 0.05, vz))
            d.shell('shirt', m, off, smooth=22, cuts=cuts,
                    tapes={'sleeve': 0.022 if sleeve > 0.8 else 0.016, 'hem': 0.0 if p.get('tucked', True) else 0.014}, **common)
        elif kind == 'boots':
            m = (zone == 'foot') | (zone == 'leg')
            vz = b.V[:, 2]
            off = (0.012 + 0.007 * (1 - smoothstep(b.ground, b.ground + 0.035, vz))
                   + 0.008 * smoothstep(boot_top - 0.08, boot_top, vz) * (1 if p.get('cuff', False) else 0))
            sb = d.shell('boots', m, off, smooth=14, ground=True, gap=0.008, final=25, final_gap=0.004,
                         cuts=[('top', lambda q: boot_top - q['z'])], tapes={'top': 0.02}, **common)
            if sb:
                foot_loft(d, sb, p)
        elif kind == 'gloves':
            cuff = p.get('cuff', 0.9)
            m = np.isin(zone, ('hand', 'arm'))
            d.shell('gloves', m, 0.0038, smooth=1, gap=0.0028, cuts=[('cuff', lambda q: q['t'] - cuff)],
                    tapes={'cuff': 0.018 if cuff < 0.85 else 0.01}, **common)
        elif kind in ('jacket', 'coat', 'vest'):
            length = p.get('length', 'waist' if kind == 'vest' else 'hip')
            # a vest's hem ring stays below the crease at the small of the back (spine_01 to spine_02): 6.5 cm over the
            # waist, the coat over it folded there in a jump and the ring came 2 cm through it
            hem = {'waist': L['waist'] + (0.045 if kind == 'vest' else -0.02), 'hip': L['hip'] - 0.07, 'thigh': L['hip'] - 0.07,
                   'knee': L['hip'] - 0.07}[length]
            collar = L['neck'] + (0.03 if p.get('collar', True) else 0.012)
            # the cuff stays above the wrist: past t 0.9 the skin takes the hand's weights, and a bent wrist turned it
            # out through a 0.95 cuff (a jab, 1.0 cm); a 0.9 cuff edge sat on a female forearm vertex (1.0 cm at rest)
            sleeve = min(p.get('sleeve', 0.95), SLEEVE_MAX)
            m = (torso | np.isin(zone, ('leg', 'neck', 'arm'))) & ~np.isin(zone, ('head', 'hand', 'foot'))
            cuts = [('hem', lambda q: q['z'] - hem), ('collar', lambda q: collar - q['z']), nohead]
            if kind == 'vest':
                m &= ~((zone == 'arm') | (zone == 'neck'))
                cuts += [('armhole', lambda q: q['sh'] - 0.15), ('neckline', lambda q: (L['neck'] - 0.025) - q['z'])]
            else:
                cuts.append(('sleeve', lambda q: sleeve - q['t']))
            top = L['chest'] + 0.11
            if p.get('open', True):
                w = p.get('opening', 0.03)
                # the opening: a smooth V from the chest, straight below
                cuts.append(('open', lambda q: np.maximum.reduce([np.abs(q['lat']) - (w + 0.32 * np.clip(q['z'] - (top - 0.12), 0, 1)),
                                                                 0.02 - q['front'], q['z'] - (top + 0.08)])))
            vz = b.V[:, 2]
            # a vest lies close over the shirt: the further a layer stands off the body, the more a bend (a crouch,
            # a roll) moves it away from the layer under it (2 cm off, a shirt came 2.2 cm through a vest)
            base = {'vest': 0.015, 'jacket': 0.022, 'coat': 0.026}[kind]
            # a hip coat stands 2.6 cm off: with a full centimetre more below spine_02 its front and its seat stood so far
            # off the creases (spine_01 to spine_02 over the belly, the pelvis to the thigh) that a crouch, a jab or a
            # hit from the side folded it over itself there, the shirt 2.0 cm and the trousers 2.5 cm through it (#33).
            # Half a centimetre less up to there; the chest keeps its room (less there moved the crease up to spine_03)
            mid = 0.5 * (L['navel'] + L['chest'])
            belly = 0.01 - (0.005 * (1 - smoothstep(mid, mid + 0.06, vz)) if kind == 'coat' and length == 'hip' else 0.0)
            off = base + belly * (1 - smoothstep(L['navel'], L['chest'], vz)) + 0.004 * smoothstep(L['navel'], L['chest'], vz)
            if p.get('collar', True) and kind != 'vest':
                off = off + 0.012 * smoothstep(L['neck'] - 0.03, collar, vz)
            # room at the hem, over the belly and round the armholes: the layers under them move most there
            off = off + (0.004 if kind == 'vest' else 0.012) * (1 - smoothstep(hem, hem + 0.1, vz))
            if kind == 'vest':
                sh = np.minimum(np.linalg.norm(b.V - b.arm_axis['l'][0], axis=1), np.linalg.norm(b.V - b.arm_axis['r'][0], axis=1))
                off = off + 0.014 * (1 - smoothstep(0.12, 0.2, sh))
            lapel = (lambda pt: 0.012 + 0.038 * float(smoothstep(L['chest'] - 0.02, top, pt[2]))) if kind != 'vest' and p.get('collar', True) else 0.012
            skirted = kind == 'coat' or length in ('thigh', 'knee')
            s = d.shell(kind, m, off, smooth=22, cuts=cuts, tapes={'open': lapel, 'sleeve': 0.026, 'collar': 0.022,
                                                                    'hem': 0.0 if skirted else 0.016, 'armhole': 0.01,
                                                                    'neckline': 0.012},
                        **common)
            if s and p.get('pockets'):
                chest_pockets(d, p, s)
            if s and length in ('thigh', 'knee'):
                # the hem stays above the knee: a flap that follows the thigh cannot also follow a bent knee
                # (a deep squat folds the calf against the back of the thigh: a lower hem is pinched by it)
                bottom = {'thigh': L['knee'] + 0.2, 'knee': L['knee'] + 0.14}.get(length, L['knee'] + 0.22)
                d.skirt(s, max(0.05, hem - bottom), p.get('flare', 0.07) + 0.02, hem=hem)
        elif kind == 'hood':
            zc = (L['chin'] + L['brow']) / 2 + 0.012
            m = np.isin(zone, ('head', 'neck', 'chest'))
            cuts = [('face', lambda q: np.maximum((q['lat'] / 0.082) ** 2 + ((q['z'] - zc) / 0.105) ** 2 - 1.0, -(q['hfront'] - 0.03))),
                    ('yoke', lambda q: q['z'] - (L['shoulder'] - 0.03)), ('side', lambda q: -0.1 - q['t'])]
            vz = b.V[:, 2]
            back = np.clip(-((b.V - b.head_c) @ b.fwd) / 0.09, 0, 1)
            upper = smoothstep(L['eye'] - 0.04, L['top'], vz)
            off = 0.016 + 0.02 * upper + 0.03 * back * upper + 0.01 * smoothstep(L['neck'], L['chin'], vz)
            d.shell('hood', m, off, smooth=26, cuts=cuts, tapes={'face': 0.018, 'yoke': 0.012}, **common)
        elif kind == 'helmet' and p.get('style', 'dome') != 'full':
            helmet(d, p)
        elif kind == 'helmet':
            m = np.isin(zone, ('head', 'neck'))
            cuts = [('slit', lambda q: np.maximum.reduce([np.abs(q['lat']) - 0.055, -q['hfront'], np.abs(q['z'] - (L['eye'] - 0.012)) - 0.035])),
                    ('bottom', lambda q: q['z'] - (L['neck'] + 0.02))]
            d.shell('helmet', m, 0.022, smooth=30, gap=0.014, rigid_bone='Head', cuts=cuts, **common)
        elif kind == 'garment':
            garment(d, p)
            continue
        elif kind == 'plates':
            mc, mm, sm = p.get('color', '#888888'), p.get('metal', 0.9), p.get('smooth', 0.6)
            pc = dict(colour=mc, trim=p.get('trim'), pattern='plain', kind=p.get('kind', 'metal'), metal=mm, smoothness=sm,
                      order=p.get('order', 0), occludes=False, stiff=True)
            soft = dict(pc, stiff=False)     # a pauldron bends with the shoulder: stiff, the shirt came through it
            if p.get('chest', True):
                d.shell('chestplate', torso, 0.03, smooth=70, gap=0.02, tape=0.01, cuts=[
                    ('low', lambda q: q['z'] - (L['navel'] + 0.03)), ('high', lambda q: (L['shoulder'] - 0.01) - q['z']),
                    ('side', lambda q: 0.17 - np.abs(q['lat'])), ('front', lambda q: q['front'])], **pc)
            if p.get('pauldrons', True):
                for s_ in 'lr':
                    a = b.arm_axis[s_][0]
                    sel = np.isin(zone, ('chest', 'arm')) & (b.fside == s_)
                    # a cap over the shoulder: up and out from the joint, never round under the arm (the armpit folds
                    # shut when the arm comes down, and the shirt there came 2.6 cm through the pauldron's underside)
                    cap = b.up * 0.8 + b.right * (0.6 if s_ == 'r' else -0.6)
                    cap /= np.linalg.norm(cap)
                    d.shell(f'pauldron_{s_}', sel, 0.028, smooth=30, gap=0.018, tape=0.01, cuts=[
                        ('round', lambda q, a=a: 0.115 - np.linalg.norm(q['P'] - a, axis=1)),
                        ('low', lambda q, a=a: q['z'] - (a[2] - 0.035)),
                        ('cap', lambda q, a=a, cap=cap: ((q['P'] - a) @ cap) / np.maximum(np.linalg.norm(q['P'] - a, axis=1), 1e-6) - 0.2)],
                        **soft)
            if p.get('bracers', False):
                d.shell('bracers', zone == 'arm', 0.016, smooth=12, gap=0.012, tape=0.008,
                        cuts=[('a', lambda q: q['t'] - 0.6), ('b', lambda q: 0.9 - q['t'])], **dict(pc, stiff=False))
            if p.get('greaves', False):
                d.shell('greaves', zone == 'leg', 0.022, smooth=16, gap=0.016, tape=0.008, cuts=[
                    ('a', lambda q: q['z'] - (L['ankle'] + 0.12)), ('b', lambda q: (L['knee'] + 0.06) - q['z']),
                    ('c', lambda q: q['front'] + 0.02)], **dict(pc, stiff=False))
        for s_ in d.shells:       # the part's recipe, for its painted detail (pockets, a zip, panels)
            s_.setdefault('spec', p)
        if kind not in ('belt', 'bag', 'scarf', 'hat', 'goggles', 'back'):
            d.parts.append(kind)
    # bands and solids after the shells: they sit on the outermost surface
    for p in parts:
        kind = p['part']
        if kind == 'belt':
            # a belt never straddles the hem of a waist-length vest or jacket: their edge would come through it
            short = [q for q in parts if q['part'] in ('vest', 'jacket') and q.get('length', 'waist' if q['part'] == 'vest' else 'hip') == 'waist']
            if short and 'raise' not in p:
                p = dict(p, raise_=-0.005)
            belt(d, p)
        elif kind == 'bag':
            bag(d, p)
        elif kind == 'scarf':
            c = b.head('neck_01') + np.array([0, 0, 0.035])
            d.band('scarf', c, b.right, b.fwd, 0.06, 0.02, 0.012, p.get('color', '#884422'), 'cloth', zones=('neck', 'chest'),
                   segments=28)
            d.parts.append('scarf')
        elif kind == 'hat':
            hat(d, p)
            d.parts.append('hat')
        elif kind == 'goggles':
            goggles(d, p)
            d.parts.append('goggles')
        elif kind == 'back':
            back_gear(d, p, recipe)
            d.parts.append('back')
    if any(pr.get('holster') in (True, 'hip') for pr in recipe.get('props', [])):
        holster(d, next(pr for pr in recipe['props'] if pr.get('holster') in (True, 'hip')))
        d.parts.append('holster')


def helmet(d, p):
    """A dome over the head (and its hair) cut by a plane that rises to the front, with a brim: dome (a steel helmet,
    narrow brim), brim (a wide flat brim), cap (a close skull cap, no brim). Rigid on the head."""
    b = d.b
    style = p.get('style', 'dome')
    zc = b.L['brow'] + 0.025
    c, rx, ry = head_ring(d, zc, 0.0)
    tops = [b.top] + [float(x.V[:, 2].max()) for x in d.pieces if x.name.startswith('hair') and len(x.V)]
    gap = 0.016 if style != 'cap' else 0.009
    rz = max(tops) - zc + gap
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=28, v_segments=16, radius=1.0)
    bmesh.ops.scale(bm, vec=(rx + gap + 0.004, ry + gap + 0.004, rz), verts=bm.verts)
    # the cut: at the brow in front, lower over the ears and the nape
    front = -0.012 if style != 'cap' else 0.0
    back = -0.07 if style == 'dome' else -0.045
    nrm = Vector((0.0, (front - back) / (2 * (ry + gap)), -1.0)).normalized()
    co = Vector((0.0, 0.0, (front + back) / 2))
    bmesh.ops.bisect_plane(bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces), plane_co=co, plane_no=nrm,
                           clear_inner=False, clear_outer=True)
    brim = {'dome': 0.024, 'brim': 0.05, 'cap': 0.0}.get(style, 0.024)
    if brim > 0:
        edges = [e for e in bm.edges if len(e.link_faces) == 1]
        ret = bmesh.ops.extrude_edge_only(bm, edges=edges)
        for v in [x for x in ret['geom'] if isinstance(x, bmesh.types.BMVert)]:
            r = Vector((v.co.x, v.co.y, 0.0))
            if r.length > 1e-6:
                r.normalize()
            v.co += r * brim + Vector((0, 0, -brim * (0.45 if style == 'dome' else 0.12)))
    # local frame: x right, y forward, z up, at the head's centre line
    M = frame_matrix(c, b.right, b.fwd, b.up)
    bm.transform(M)
    bm.verts.ensure_lookup_table()
    V = np.array([v.co for v in bm.verts])
    head = d.surface(zones=('head', 'neck'))
    V = push_out(V, head, 0.01)
    for v, q in zip(bm.verts, V):
        v.co = Vector(q)
    d.solid('helmet', bm, Matrix.Identity(4), p.get('color', '#5a5a4a'), p.get('kind', 'metal'), p.get('metal', 0.3),
            p.get('smooth', 0.35), bone='Head')
    if style != 'cap':      # a chin strap from temple to temple under the jaw
        cz = (b.L['chin'] + b.L['eye']) / 2
        cc = np.array([b.head_c[0], b.head_c[1], cz]) - b.fwd * 0.01
        d.band('chin_strap', cc, b.right, -b.up, 0.014, 0.003, 0.004, p.get('strap', '#2a2620'), 'leather', zones=('head', 'neck'),
               segments=18, arc=(math.radians(-80), math.radians(80)), rigid_bone='Head')
    if p.get('band'):
        hb = cylinder(1.0, 1.0, 0.022, 28, caps=False)
        bmesh.ops.scale(hb, vec=(rx + gap + 0.007, ry + gap + 0.007, 1.0), verts=hb.verts)
        d.solid('helmet_band', hb, frame_matrix(c + b.up * 0.03, b.right, b.fwd, b.up), p['band'], 'cloth', bone='Head')


def foot_loft(d, s, p):
    """The foot of a boot: rounded sections lofted from the heel to the toe around the foot's vertices (a shell of a
    foot shows its toes). The shell's own foot faces stay as cover for the body and are not drawn."""
    b = d.b
    L = b.L
    gap = p.get('gap', 0.011)
    zone_f = (b.W[:, [b.bi[n] for n in b.bones if zone_of(n) == 'foot']].sum(1) > 0.5)
    for side in 'lr':
        foot = b.head(f'foot_{side}')
        tip = b.head(f'ball_leaf_{side}') if f'ball_leaf_{side}' in b.bi else b.tail(f'ball_{side}')
        ax = tip - foot
        ax[2] = 0
        ax /= np.linalg.norm(ax)
        lat_ax = np.cross(ax, b.up)
        sel = np.sign((b.V - b.head('pelvis')) @ b.right) == (1 if side == 'r' else -1)
        Pf = b.V[sel & (b.V[:, 2] < L['ankle'] + 0.06)]
        if len(Pf) < 20:
            continue
        a = (Pf - foot) @ ax
        la = (Pf - foot) @ lat_ax
        lo, hi = a.min() - 0.004, a.max() + 0.012
        stations = np.linspace(lo, hi, 12)
        rows = []
        for k, st in enumerate(stations):
            m = np.abs(a - np.clip(st, a.min() + 0.006, a.max() - 0.006)) < 0.014
            q = Pf[m] if m.sum() >= 3 else Pf
            ll = (q - foot) @ lat_ax
            w = (ll.max() - ll.min()) / 2 + gap
            c = (ll.max() + ll.min()) / 2
            h = q[:, 2].max() - b.ground + gap
            rows.append([w, c, h])
        rows = np.array(rows)
        # smooth the profile, round the toe and the heel
        for _ in range(2):
            rows[1:-1] = (rows[:-2] + 2 * rows[1:-1] + rows[2:]) / 4
        t = np.linspace(0, 1, len(stations))
        rows[:, 0] *= 0.55 + 0.45 * np.sqrt(np.clip(np.minimum(t, 1 - t) / 0.18, 0, 1))
        rows[:, 2] *= 0.6 + 0.4 * np.sqrt(np.clip((1 - t) / 0.2, 0, 1))
        M = 18
        sneaker = p.get('kind') == 'plastic'      # a trainer: a deeper sole in a colour apart from the upper, laces
        sole_h = 0.026 if sneaker else 0.016
        for name, rr, col_k in (('boot_foot', rows, None), ('sole', rows * [1.06, 1.0, 0.0] + [0.002, 0, sole_h], 'sole')):
            loft(d, side, name, foot, ax, lat_ax, stations, rr, M, p, col_k)
        if p.get('height', 'mid') in ('ankle', 'mid') and p.get('kind') in ('plastic', 'leather'):
            # laces across the instep: bars lying on the top of the foot, 3 to 5 of them, following its slope
            light = sum(rgb(p.get('color', '#1e1e1c')) * LUMA) > 0.45
            lace = '#2a2826' if light else '#ece8e0'
            n_l = 4 if sneaker else 5
            for j in range(n_l):
                st = lo + (hi - lo) * (0.42 + 0.22 * j / (n_l - 1))
                hz = np.interp(st, stations, rows[:, 2])
                slope = (np.interp(st + 0.01, stations, rows[:, 2]) - np.interp(st - 0.01, stations, rows[:, 2])) / 0.02
                c = np.interp(st, stations, rows[:, 1])
                w = np.interp(st, stations, rows[:, 0])
                o = foot + ax * st + lat_ax * c
                o[2] = b.ground + hz + 0.0025
                y = ax + b.up * slope
                y /= np.linalg.norm(y)
                zz = np.cross(lat_ax, y)
                if zz @ b.up < 0:
                    zz = -zz
                d.solid(f'lace_{side}{j}', box(min(0.6 * w, 0.03), 0.006, 0.004, 0.001),
                        frame_matrix(o - zz * 0.001, lat_ax, y, zz), lace, 'cloth', bone=f'foot_{side}')
    s['drop_zone'] = (('foot', 'leg'), L['ankle'] + 0.025)


def loft(d, side, name, foot, ax, lat_ax, stations, rows, M, p, col_k):
    b = d.b
    if True:
        V, faces = [], []
        for st, (w, c, h) in zip(stations, rows):
            base = foot + ax * st
            base[2] = b.ground
            for j in range(M):
                th = 2 * math.pi * j / M
                cx, sz = math.cos(th), math.sin(th)
                x = c + w * np.sign(cx) * abs(cx) ** 0.6
                z = h / 2 + h / 2 * np.sign(sz) * abs(sz) ** (0.6 if sz > 0 else 0.25)
                V.append(base + lat_ax * x + b.up * max(z, 0.0))
        n = len(stations)
        for k in range(n - 1):
            for j in range(M):
                a0, a1 = k * M + j, k * M + (j + 1) % M
                b0, b1 = a0 + M, a1 + M
                faces.append((a0, a1, b1, b0))
        V = np.array(V)
        # end caps: a fan around each end's centre
        for k, flip in ((0, True), (n - 1, False)):
            ci = len(V)
            V = np.vstack([V, V[k * M:(k + 1) * M].mean(0)])
            for j in range(M):
                f = (k * M + j, k * M + (j + 1) % M, ci)
                faces.append(f if not flip else tuple(reversed(f)))
        # outward: the first side face's normal must point away from the axis
        f0 = faces[0]
        nn = np.cross(V[f0[1]] - V[f0[0]], V[f0[2]] - V[f0[0]])
        mid = V[list(f0)].mean(0)
        axis_pt = foot + ax * ((mid - foot) @ ax)
        axis_pt[2] = mid[2] - (mid - axis_pt) @ b.up * 0 + rows[0][2] / 2
        if nn @ (mid - axis_pt) < 0:
            faces = [tuple(reversed(f)) for f in faces]
        light = sum(rgb(p.get('color', '#1e1e1c')) * LUMA) > 0.45
        sole = ('#2e2a26' if light else '#e6e2da') if p.get('kind') == 'plastic' else '#141210'
        colour = p.get('sole', sole) if col_k else p.get('color', '#1e1e1c')
        cell = d.atlas.cell(colour, p.get('kind', 'leather'), p.get('metal', 0.0), 0.2 if col_k else p.get('smooth', 0.4))
        uvs = d.atlas.project(V, faces, cell)
        W = d.wt.at(V, ('foot', 'leg'))
        piece = Piece(f'{name}_{side}', d.B)
        piece.add(V, faces, uvs, W)
        d.pieces.append(piece)


def holster(d, pr):
    """A holster on the right hip for a pistol held only while it shoots: 17 cm below the hip joint, on the outside of
    the thigh (Unity's HolsterSocket_R is placed by the same rule), rigid on the thigh. At 13 cm the grip rode up into
    the hip as the thigh swung."""
    b = d.b
    a = b.head('thigh_r')
    o = np.array([a[0], a[1], b.L['hip'] - 0.17]) + b.right * 0.6
    q, n = d.hit(o, -b.right, zones=('leg', 'hips'))
    if q is None:
        return
    col = pr.get('colors', {}).get('holster', '#3a2a1c')
    d.solid('holster', box(0.034, 0.072, 0.15, 0.01), frame_matrix(q + b.right * 0.045 - b.up * 0.02, b.right, b.fwd, b.up),
            col, 'leather', bone='thigh_r')


def cargo_pockets(d, p, sides='lr'):
    b = d.b
    for s_ in sides:
        side = 1 if s_ == 'r' else -1
        a = b.head(f'thigh_{s_}')
        z = (b.L['hip'] + b.L['knee']) / 2 + 0.02
        o = np.array([a[0], a[1], z]) + b.right * side * 0.6
        q, n = d.hit(o, -b.right * side, zones=('leg', 'hips'))
        if q is None:
            continue
        n = b.right * side
        x = np.cross(b.up, n)
        d.solid(f'cargo_{s_}', box(0.11, 0.035, 0.13, 0.01), frame_matrix(q + n * 0.012, x, n, b.up),
                p.get('pocket', p.get('color', '#555555')), 'cloth', zones=('leg',))


def chest_pockets(d, p, s):
    b = d.b
    for side in (-1, 1):
        o = b.head('spine_03') + b.right * side * 0.085 - b.up * 0.05 + b.fwd * 0.6
        q, n = d.hit(o, -b.fwd, zones=('chest', 'torso'))
        if q is None:
            continue
        n = n - b.up * (n @ b.up)
        n /= max(np.linalg.norm(n), 1e-6)
        x = np.cross(b.up, n)
        d.solid(f'chest_pocket_{side}', box(0.1, 0.03, 0.11, 0.008), frame_matrix(q + n * 0.01, x, n, b.up),
                p.get('pocket', p.get('color', '#555555')), 'cloth', bone='spine_03')


def flare_rim(d, s, amount):
    """A helmet's brim: its hem pushed out and down."""
    p = s['piece']
    lip = [i for i, (f, bf) in enumerate(zip(p.faces, p.body_face)) if bf < 0]
    verts = sorted({v for i in lip for v in p.faces[i][2:]})
    c = d.b.head_c
    for v in verts:
        r = p.V[v] - c
        r[2] = 0
        r /= max(np.linalg.norm(r), 1e-6)
        p.V[v] = p.V[v] + r * amount + np.array([0, 0, -amount * 0.3])


def belt(d, p):
    b = d.b
    z = b.L['waist'] + p.get('raise', p.get('raise_', 0.0))
    c = b.head('pelvis').copy()
    c[2] = z
    d.belt_band = (z - p.get('width', 0.04) / 2 + 0.004, z + p.get('width', 0.04) / 2 - 0.004)
    res = d.band('belt', c, b.right, b.fwd, p.get('width', 0.04), 0.008, 0.011, p.get('color', '#3a2a1c'), 'leather',
                 zones=('hips', 'torso', 'leg'), segments=48)
    d.parts.append('belt')
    if not res:
        return
    _piece, rows = res
    buckle = p.get('buckle', '#b5802e')
    pts = [(np.mean([r[0][0], r[1][0]], 0), np.mean([r[0][1], r[1][1]], 0)) for r in rows]
    pelvis = b.bi['pelvis']

    def on(angle):
        # the row nearest the angle (0 = front, +90 = right)
        best = None
        for q, n in pts:
            v = q - c
            a = math.degrees(math.atan2(v @ b.right, v @ b.fwd))
            dd = abs((a - angle + 180) % 360 - 180)
            if best is None or dd < best[0]:
                best = (dd, q, n)
        return best[1], best[2]

    q, n = on(0)
    n = n - b.up * (n @ b.up)
    n /= max(np.linalg.norm(n), 1e-6)
    x = np.cross(b.up, n)
    d.solid('buckle', box(0.05, 0.012, 0.04, 0.003), frame_matrix(q + n * 0.006, x, n, b.up), buckle, 'metal', 0.9, 0.6,
            bone='pelvis')
    for i in range(p.get('pouches', 0)):
        angle = (-55, 55, 150, -150, 100, -100)[i % 6]
        q, n = on(angle)
        n = n - b.up * (n @ b.up)
        n /= max(np.linalg.norm(n), 1e-6)
        x = np.cross(b.up, n)
        w = d.wt.at(np.array([q]), ('hips', 'torso'))[0]
        d.solid(f'pouch_{i}', box(0.075, 0.04, 0.085, 0.006), frame_matrix(q + n * 0.024 - b.up * 0.015, x, n, b.up),
                p.get('pouch', p.get('color', '#3a2a1c')), 'leather', weights=w if angle in (150, -150) else None,
                bone='pelvis' if angle not in (150, -150) else None)


def bag(d, p):
    b = d.b
    style = p.get('style', 'backpack')
    col, strap = p.get('color', '#5a4a3a'), p.get('strap', '#3a2a1c')
    if style == 'backpack':
        c = b.head('spine_03').copy()
        q, n = d.hit(c - b.fwd * 0.6 - b.up * 0.06, b.fwd, zones=('chest', 'torso'))
        if q is None:
            return
        n = -b.fwd
        x = np.cross(b.up, n)
        d.solid('backpack', box(0.27, 0.13, 0.36, 0.02), frame_matrix(q + n * 0.075, x, n, b.up), col, 'cloth', bone='spine_03')
        d.solid('backpack_flap', box(0.24, 0.03, 0.10, 0.01), frame_matrix(q + n * 0.13 + b.up * 0.12, x, n, b.up), strap,
                'leather', bone='spine_03')
        for s_ in (-1, 1):
            cc = b.head('spine_03') + b.right * s_ * 0.095 + b.up * 0.03
            d.band(f'strap_{s_}', cc, b.fwd, b.up, 0.038, 0.006, 0.007, strap, 'leather', zones=('chest', 'neck', 'torso'),
                   segments=16, arc=(math.radians(-60), math.radians(240)))
    else:   # satchel on the hip, strap across from the other shoulder
        side = p.get('side', 1)
        c = (b.head('spine_02') + b.head('spine_03')) / 2
        tilt = math.radians(38) * side
        u = b.right * math.cos(tilt) + b.up * math.sin(tilt)
        d.band('sash', c, u, b.fwd, 0.04, 0.006, 0.008, strap, 'leather', zones=('chest', 'torso', 'hips', 'neck'),
               segments=40)
        hp = b.head('pelvis') + b.right * side * 0.19 - b.up * 0.03
        q, n = d.hit(hp + b.right * side * 0.6, -b.right * side, zones=('hips', 'leg', 'torso'))
        if q is None:
            return
        n = b.right * side
        x = np.cross(b.up, n)
        w = d.wt.at(np.array([q]), ('hips', 'leg'))[0]
        d.solid('satchel', box(0.21, 0.07, 0.17, 0.012), frame_matrix(q + n * 0.045, x, n, b.up), col, 'leather',
                weights=w)
    d.parts.append('bag')


def head_ring(d, z, extra=0.0):
    """Centre and half axes of the head (and hair) at a height."""
    b = d.b
    pts = [b.V[(np.abs(b.V[:, 2] - z) < 0.02) & (b.W[:, b.bi['Head']] > 0.3)]]
    for piece in d.pieces:
        if piece.name.startswith('hair'):
            pts.append(piece.V[np.abs(piece.V[:, 2] - z) < 0.02])
    P = np.vstack([x for x in pts if len(x)])
    lx, ly = P @ b.right, P @ b.fwd
    c = b.right * (lx.min() + lx.max()) / 2 + b.fwd * (ly.min() + ly.max()) / 2
    c[2] = z
    return c, (lx.max() - lx.min()) / 2 + extra, (ly.max() - ly.min()) / 2 + extra


def hat(d, p):
    b = d.b
    style = p.get('style', 'wide')
    z = b.L['brow'] + 0.02
    c, rx, ry = head_ring(d, z, 0.012)
    crown_h = {'wide': 0.11, 'top': 0.17, 'cap': 0.07, 'bowler': 0.09}[style]
    brim = {'wide': 0.085, 'top': 0.04, 'cap': 0.0, 'bowler': 0.03}[style]
    col, band_c = p.get('color', '#5a3d28'), p.get('band', '#2a1a10')
    R = max(rx, ry)
    sx, sy = rx / R, ry / R
    M = frame_matrix(c, b.right, b.fwd, b.up) @ Matrix.Diagonal((sx, sy, 1.0, 1.0))
    top_r = {'wide': 0.86, 'top': 1.04, 'cap': 0.7, 'bowler': 0.75}[style]
    crown = cylinder(R, R * top_r, crown_h, 24)
    bmesh.ops.translate(crown, vec=(0, 0, crown_h / 2), verts=crown.verts)
    if style in ('wide', 'bowler', 'cap'):   # a dent and a rounded top
        for v in crown.verts:
            if v.co.z > crown_h * 0.95:
                v.co.z -= 0.012 if style == 'wide' else -0.01
    d.solid('hat_crown', crown, M, col, 'cloth', 0.0, 0.25, bone='Head')
    bandm = cylinder(R * 1.02, R * (1.02 - (1 - top_r) * 0.25), 0.026, 24, caps=False)
    bmesh.ops.translate(bandm, vec=(0, 0, 0.016), verts=bandm.verts)
    d.solid('hat_band', bandm, M, band_c, 'leather', 0.0, 0.3, bone='Head')
    if brim > 0:
        bm = cylinder(R + brim, R + brim, 0.008, 32)
        for v in bm.verts:
            r = math.hypot(v.co.x, v.co.y)
            f = max(0.0, (r - R) / brim)
            ang = math.atan2(v.co.y, v.co.x)
            if style == 'wide':     # sides up, front and back down a little
                v.co.z += f * f * (0.035 * abs(math.cos(ang)) - 0.012 * abs(math.sin(ang)))
        d.solid('hat_brim', bm, M, col, 'cloth', 0.0, 0.25, bone='Head')
    if style == 'cap':
        vis = box(R * 1.3, 0.075, 0.008, 0.004)
        Mv = frame_matrix(c + b.fwd * (ry + 0.03) + b.up * 0.005, b.right, b.fwd, b.up)
        d.solid('cap_visor', vis, Mv, col, 'cloth', bone='Head')


def goggles(d, p):
    b = d.b
    z = b.L['brow'] + 0.04
    c, rx, ry = head_ring(d, z, 0.006)
    d.band('goggle_strap', c, b.right, b.fwd, 0.028, 0.005, 0.006, p.get('strap', '#2a1a10'), 'leather', zones=('head',),
           segments=32, rigid_bone='Head')
    for s_ in (-1, 1):
        o = c + b.right * s_ * 0.034 + b.fwd * (ry + 0.25)
        q, n = d.hit(o, -b.fwd, zones=('head',))
        if q is None:
            continue
        n = (b.fwd * 0.8 + b.up * 0.6)
        n /= np.linalg.norm(n)
        x = b.right
        y = np.cross(n, x)
        M = frame_matrix(q + b.fwd * 0.012, x, y, n)
        ring = cylinder(0.024, 0.022, 0.024, 16)
        d.solid(f'goggle_{s_}', ring, M, p.get('frame', '#b5802e'), 'metal', 0.95, 0.7, bone='Head')
        lens = cylinder(0.019, 0.019, 0.026, 16)
        d.solid(f'lens_{s_}', lens, M, p.get('lens', '#5a6b5e'), 'glass', 0.2, 0.9, bone='Head')


def back_gear(d, p, recipe):
    b = d.b
    c = b.head('spine_03') - b.up * 0.05
    q, n = d.hit(c - b.fwd * 0.6, b.fwd, zones=('chest', 'torso'))
    if q is None:
        return
    kind = p.get('kind', 'rifle')
    bm = prop_mesh(kind, p, d)
    ang = math.radians(p.get('angle', 38))
    up = b.up * math.cos(ang) + b.right * math.sin(ang)
    out = -b.fwd
    x = np.cross(up, out)
    # prop convention: grip along +Z, forward along -Y: lay the gun along the back, muzzle up over a shoulder
    # lay it flat on the back: its thickness (local X) out of the back, its barrel (local -Y) up the diagonal
    yy = -up
    zz = np.cross(out, yy)
    M = frame_matrix(q + out * 0.05, out, yy, zz)
    for piece_bm, col, kind_m, metal, smooth in bm:
        d.solid(f'back_{kind}', piece_bm, M, col, kind_m, metal, smooth, bone='spine_03')
    d.band('back_sling', (b.head('spine_02') + b.head('spine_03')) / 2,
           b.right * math.cos(-ang) + b.up * math.sin(-ang), b.fwd, 0.03, 0.005, 0.008, p.get('strap', '#2a2a24'),
           'leather', zones=('chest', 'torso', 'hips', 'neck'), segments=40)


# ---------------------------------------------------------------------------------------------------------- props
def prop_mesh(kind, p, d=None):
    """A prop as bmesh parts [(bmesh, colour, kind, metal, smooth)], grip at the origin along +Z, forward along -Y."""
    c = p.get('colors', {})
    metal = c.get('metal', '#a8acb0')
    dark = c.get('dark', '#2a2420')
    wood = c.get('wood', '#6b4a32')
    accent = c.get('accent', '#b5802e')
    out = []

    def add(bm, M, col, k='metal', mt=0.0, sm=0.4):
        bm.transform(M)
        out.append((bm, col, k, mt, sm))

    T = Matrix.Translation
    if kind == 'sword':
        add(cylinder(0.016, 0.016, 0.12, 10), T((0, 0, 0.0)), dark, 'leather', 0, 0.35)
        add(cylinder(0.022, 0.022, 0.03, 10), T((0, 0, -0.072)), accent, 'metal', 0.95, 0.65)
        add(box(0.03, 0.20, 0.022, 0.004), T((0, 0, 0.072)), accent, 'metal', 0.95, 0.65)
        blade = box(0.007, 0.048, 0.78)
        for v in blade.verts:
            f = (v.co.z + 0.39) / 0.78
            v.co.y *= 1 - 0.55 * f ** 3
            if v.co.z > 0.38:
                v.co.y *= 0.05
        add(blade, T((0, 0, 0.08 + 0.39)), metal, 'metal', 1.0, 0.8)
    elif kind == 'staff':
        add(cylinder(0.017, 0.015, 1.62, 10), T((0, 0, 0.12)), wood, 'wood', 0, 0.35)
        for z in (-0.05, 0.07):
            add(cylinder(0.021, 0.021, 0.025, 10), T((0, 0, z)), accent, 'metal', 0.9, 0.6)
        gem = bmesh.new()
        bmesh.ops.create_icosphere(gem, subdivisions=1, radius=0.045)
        add(gem, T((0, 0, 0.98)), c.get('gem', '#2d9cdb'), 'glass', 0.1, 0.9)
        add(cylinder(0.05, 0.012, 0.09, 10, ), T((0, 0, 0.91)), accent, 'metal', 0.9, 0.6)
    elif kind == 'pistol':
        style = p.get('style', 'modern')
        rot = Matrix.Rotation(math.radians(-14), 4, 'X')
        add(box(0.026, 0.036, 0.11, 0.004), rot, dark if style == 'modern' else wood, 'leather', 0, 0.4)
        if style == 'revolver':
            add(box(0.028, 0.08, 0.045, 0.006), T((0, -0.015, 0.075)), metal, 'metal', 1.0, 0.6)
            cyl = cylinder(0.019, 0.019, 0.045, 12)
            cyl.transform(Matrix.Rotation(math.radians(90), 4, 'X'))
            add(cyl, T((0, -0.045, 0.068)), metal, 'metal', 1.0, 0.6)
            bar = cylinder(0.007, 0.007, 0.15, 10)
            bar.transform(Matrix.Rotation(math.radians(90), 4, 'X'))
            add(bar, T((0, -0.14, 0.085)), metal, 'metal', 1.0, 0.7)
        else:
            add(box(0.03, 0.2, 0.035, 0.004), T((0, -0.07, 0.078)), dark, 'metal', 0.6, 0.45)
        add(box(0.006, 0.03, 0.035, 0.002), T((0, -0.03, 0.035)), dark, 'metal', 0.6, 0.4)
    elif kind == 'rifle':
        add(box(0.04, 0.26, 0.07, 0.008), T((0, 0.16, -0.01)), wood, 'wood', 0, 0.35)          # stock
        add(box(0.036, 0.36, 0.055, 0.006), T((0, -0.13, 0.02)), wood, 'wood', 0, 0.35)       # fore
        add(box(0.034, 0.14, 0.05, 0.004), T((0, 0.0, 0.05)), metal, 'metal', 0.9, 0.5)       # receiver
        bar = cylinder(0.009, 0.009, 0.55, 10)
        bar.transform(Matrix.Rotation(math.radians(90), 4, 'X'))
        add(bar, T((0, -0.4, 0.055)), metal, 'metal', 1.0, 0.6)
        add(box(0.024, 0.03, 0.075, 0.004), T((0, -0.02, 0.0)), dark, 'metal', 0.6, 0.4)
    elif kind == 'tool':
        style = p.get('style', 'wrench')
        add(cylinder(0.015, 0.015, 0.36, 10), T((0, 0, 0.1)), wood if style != 'wrench' else metal,
            'wood' if style != 'wrench' else 'metal', 0 if style != 'wrench' else 1, 0.5)
        add(cylinder(0.018, 0.018, 0.1, 10), T((0, 0, 0.0)), dark, 'leather', 0, 0.35)
        if style == 'wrench':
            add(box(0.03, 0.09, 0.03, 0.004), T((0, 0, 0.3)), metal, 'metal', 1.0, 0.6)
            add(box(0.03, 0.025, 0.06, 0.004), T((0, -0.035, 0.34)), metal, 'metal', 1.0, 0.6)
            add(box(0.03, 0.025, 0.06, 0.004), T((0, 0.035, 0.34)), metal, 'metal', 1.0, 0.6)
        else:    # a pick
            head = box(0.03, 0.36, 0.035, 0.004)
            for v in head.verts:
                v.co.z -= 0.25 * (v.co.y ** 2)
            add(head, T((0, 0, 0.28)), metal, 'metal', 1.0, 0.5)
    elif kind == 'lantern':
        add(cylinder(0.006, 0.006, 0.07, 8), Matrix.Rotation(math.radians(90), 4, 'X'), metal, 'metal', 1.0, 0.5)
        body = cylinder(0.055, 0.05, 0.16, 12)
        body.transform(Matrix.Rotation(math.radians(90), 4, 'X'))
        add(body, T((0, -0.13, 0)), c.get('glass', '#ffd66b'), 'glass', 0.0, 0.9)
        for y in (-0.045, -0.215):
            cap = cylinder(0.06, 0.045, 0.025, 12)
            cap.transform(Matrix.Rotation(math.radians(90), 4, 'X'))
            add(cap, T((0, y, 0)), accent, 'metal', 0.95, 0.6)
    return out


def build_prop(kind, p, atlas, out_path, material):
    parts = prop_mesh(kind, p)
    # prop_mesh builds with the grip along +Z and forward along -Y; the file holds the grip along +Y and forward
    # along +Z: the mesh axes Unity reads (CharacterGear sets the prop's own rotation to identity on its socket)
    R = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))
    for bm_, *_rest in parts:
        bm_.transform(R)
    V, F, U = [], [], []
    for bm, col, k, mt, sm in parts:
        bm.verts.ensure_lookup_table()
        base = len(V)
        vv = np.array([v.co for v in bm.verts])
        ff = [tuple(v.index for v in f.verts) for f in bm.faces]
        bm.free()
        cell = atlas.cell(col, k, mt, sm)
        U += atlas.project(vv, ff, cell)
        V += [tuple(x) for x in vv]
        F += [tuple(base + i for i in f) for f in ff]
    me = bpy.data.meshes.new(f'Prop_{kind}')
    me.from_pydata(V, [], F)
    uvl = me.uv_layers.new(name='UVMap')
    uv = np.concatenate([np.asarray(u) for u in U])
    uvl.data.foreach_set('uv', uv.astype(np.float32).ravel())
    me.materials.append(material)
    for poly in me.polygons:
        poly.use_smooth = False
    me.validate()
    ob = bpy.data.objects.new(os.path.splitext(os.path.basename(out_path))[0], me)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.update()
    for o in bpy.data.objects:
        o.select_set(o == ob)
    bpy.context.view_layer.objects.active = ob
    with cm.silence():
        bpy.ops.export_scene.fbx(filepath=out_path, use_selection=True, object_types={'MESH'}, apply_unit_scale=True,
                                 apply_scale_options='FBX_SCALE_UNITS', axis_forward='-Z', axis_up='Y',
                                 bake_space_transform=False, use_mesh_modifiers=False, mesh_smooth_type='FACE',
                                 bake_anim=False, path_mode='STRIP')
    tris = sum(len(pl.vertices) - 2 for pl in me.polygons)
    bpy.data.objects.remove(ob, do_unlink=True)
    return tris


# ---------------------------------------------------------------------------------------------------------- hair, eyes
def take_mesh(obj, atlas_map, B, bi):
    """An existing skinned mesh as a Piece: world vertices, faces, UVs through atlas_map(material name, uv)."""
    me = obj.data
    mw = np.array(obj.matrix_world)
    n = len(me.vertices)
    co = np.empty(n * 3, np.float32)
    me.vertices.foreach_get('co', co)
    V = (np.c_[co.reshape(n, 3), np.ones(n)] @ mw.T)[:, :3]
    uvl = me.uv_layers.get('UVMap') or me.uv_layers[0]
    uv = np.empty(len(me.loops) * 2, np.float32)
    uvl.data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    faces, uvs = [], []
    for poly in me.polygons:
        mat = me.materials[poly.material_index].name if me.materials else ''
        faces.append(tuple(poly.vertices))
        uvs.append(atlas_map(mat, uv[poly.loop_start:poly.loop_start + poly.loop_total]))
    W = np.zeros((n, B), np.float32)
    gmap = {g.index: bi[g.name] for g in obj.vertex_groups if g.name in bi}
    for v in me.vertices:
        for g in v.groups:
            if g.group in gmap:
                W[v.index, gmap[g.group]] = g.weight
    W[W.sum(1) == 0, bi['Head']] = 1
    p = Piece(obj.name, B)
    p.add(V, faces, uvs, W)
    return p


class EyeWindow:
    """The eye texture laid out over the UV range the eyes use (they wrap past 1), into the top-right quadrant."""

    def __init__(self, objs):
        u = []
        for o in objs:
            me = o.data
            uvl = me.uv_layers.get('UVMap') or me.uv_layers[0]
            arr = np.empty(len(me.loops) * 2, np.float32)
            uvl.data.foreach_get('uv', arr)
            arr = arr.reshape(-1, 2)
            for poly in me.polygons:
                if me.materials and 'eye' in me.materials[poly.material_index].name.lower():
                    u.append(arr[poly.loop_start:poly.loop_start + poly.loop_total])
        u = np.vstack(u) if u else np.array([[0, 0], [1, 1]])
        self.lo, self.hi = u.min(0) - 0.01, u.max(0) + 0.01

    def map(self, uv):
        q = (np.asarray(uv) - self.lo) / (self.hi - self.lo)
        return np.array([0.5, 0.5]) + q * 0.25

    def image(self, tex, size):
        h, w = tex.shape[:2]
        ys = self.lo[1] + (np.arange(size) + 0.5) / size * (self.hi[1] - self.lo[1])
        xs = self.lo[0] + (np.arange(size) + 0.5) / size * (self.hi[0] - self.lo[0])
        iy = ((ys % 1.0) * h).astype(int) % h
        ix = ((xs % 1.0) * w).astype(int) % w
        return tex[iy][:, ix]


# ---------------------------------------------------------------------------------------------------------- cloth detail
FLAT_FAMILIES = ('toon/cel', 'anime', 'graphic/flat', 'craft/material', 'retro-hardware')
LUMA = np.array([0.2126, 0.7152, 0.0722])


def _band(v, a, w, soft=0.0012):
    """1 where a <= v < a + w, soft over one texel (about 1.7 mm on the body): a colour edge with no stair."""
    return smoothstep(a - soft, a + soft, v) * (1 - smoothstep(a + w - soft, a + w + soft, v))


def _apart(c):
    """A colour (as the atlas stores it, sRGB) that reads apart from c: darker under a light colour, lighter over a
    dark one."""
    return c * 0.42 if float(c @ LUMA) > 0.45 else 1 - (1 - c) * 0.35


def cloth_detail(d, s, tex, sel, C, flat, k):
    """The painted detail of one layer (#18 step 4), at its texels (sel): ribbed bands at its edges in the trim colour,
    seams and top-stitching, pockets, a zip or a placket, a print or colour-blocked panels (street and casual), and the
    height for the normal map: the fabric's grain (twill, knit, leather) and folds where the cloth bunches (elbows, the
    backs of the knees, a hem stacked on the shoe, a loose hem). Positions come from the body point under each texel
    (height, lateral, ahead of the spine, the arm parameter), so a pocket sits where it would on the garment. flat: a
    toon, flat or retro style: less grain, the same shapes. Returns the colours and the height."""
    b, L = d.b, d.b.L
    name, kind, spec = s['name'], s['kind'], s.get('spec') or {}
    theme = d.r.get('theme', '')
    q = {key: (v[sel] if isinstance(v, np.ndarray) and len(v) == len(sel) else v) for key, v in tex['q'].items()}
    P, N, zone = tex['P'][sel], tex['N'][sel], tex['zone'][sel]
    iy, ix = tex['iy'][sel].astype(float), tex['ix'][sel].astype(float)
    z, lat, front = q['z'], q['lat'], q['front']
    alat = np.abs(lat)
    n = len(z)
    h = np.zeros(n)
    C = C.copy()
    if kind not in ('cloth', 'leather') or not n:
        return C, h
    rng = np.random.default_rng((int(d.r.get('seed', 0)) + 7919 * (k + 1) + sum(map(ord, name))) & 0xffffffff)
    street = theme in ('street', 'casual')
    base = srgb_to_linear(rgb(s['colour']))
    trim = srgb_to_linear(rgb(s['trim'])) if s.get('trim') else srgb_to_linear(rgb(s['colour'])) * 0.62     # the tape's
    other = _apart(base)
    dark = base * 0.35
    thread = np.clip(base * 1.6 + 0.12, 0, 1) if float(base @ LUMA) < 0.45 else base * 0.5
    armlen = float(np.mean([np.linalg.norm(b.arm_axis[x][1] - b.arm_axis[x][0]) for x in 'lr']))
    scale = {'sleeve': armlen, 'cuff': armlen, 'side': armlen, 'a': armlen, 'b': armlen, 'face': 0.09}
    dist = {c: fn(q) * scale.get(c, 1.0) for c, fn in s.get('cuts', [])}
    wob = np.sin(31 * P[:, 0] + 17 * P[:, 2]) * np.sin(23 * P[:, 1] - 29 * P[:, 2])     # a smooth 3D wobble

    def paint_(mask, colour):
        nonlocal C
        C = C * (1 - mask[:, None]) + np.asarray(colour) * mask[:, None]

    def seam(v, at, groove=0.7, stitch=True):
        """A seam along v == at: a groove, and a row of top-stitching 4 mm to one side."""
        nonlocal h
        h -= groove * _band(v, at - 0.0012, 0.0024)
        if stitch:
            st = _band(v, at + 0.0035, 0.0012, 0.0006)
            h += 0.35 * st
            paint_(st * (0.55 if flat else 0.8), thread)

    # the fabric: twill on trousers, jackets and coats; a knit on shirts and hoods; pebbled leather
    if kind == 'leather':
        h += 0.25 * np.sin(2 * math.pi * (ix * 0.9 + iy * 0.35) / 9 + 2.5 * wob) * np.sin(2 * math.pi * (iy - ix * 0.3) / 11)
    elif name in ('trousers', 'jacket', 'coat', 'vest'):
        h += (0.16 if flat else 0.3) * np.sin(2 * math.pi * (ix + iy) / 6.0)
    else:
        h += (0.1 if flat else 0.18) * np.sin(2 * math.pi * ix / 5.0) * (0.6 + 0.4 * np.sin(2 * math.pi * iy / 9.0))
    # folds where cloth bunches
    t = q['t']
    arm = zone == 'arm'
    leg = zone == 'leg'
    fold = np.zeros(n)
    fold += arm * np.exp(-((t - 0.5) / 0.09) ** 2) * np.sin(2 * math.pi * t * armlen / 0.03 + 3 * wob + 8 * front)
    fold += leg * np.exp(-((z - L['knee']) / 0.07) ** 2) * (1 + 0.6 * (front < 0)) * \
        np.sin(2 * math.pi * z / 0.028 + 2.5 * wob + 12 * lat)
    if name == 'trousers':
        crotch = (front > 0) * np.exp(-((z - (L['hip'] - 0.05)) / 0.06) ** 2) * (alat < 0.13)
        fold += 0.8 * crotch * np.sin(2 * math.pi * (z + 0.9 * alat) / 0.04 + wob)
        if 'hem' in dist:
            fold += (0.6 + spec.get('baggy', 0.3)) * np.exp(-(dist['hem'] / 0.08) ** 2) * np.sin(2 * math.pi * z / 0.03 + 3 * wob)
    if 'hem' in dist and (name == 'jacket' or (name in ('shirt', 'hood') and not spec.get('tucked', True))):
        fold += 0.7 * np.exp(-((dist['hem'] - 0.06) / 0.05) ** 2) * np.sin(2 * math.pi * z / 0.035 + 25 * lat + 2 * wob)
    h += (1.3 if flat else 1.0) * fold
    track = name == 'trousers' and street and rng.random() < 0.45     # track pants: striped, ribbed cuffs
    # ribbed bands and turned hems at the open edges, wider than the tape over the edge, in the tape's colour
    bands = {'shirt': {'collar': 0.02, 'sleeve': 0.03, 'hem': 0.0 if spec.get('tucked', True) else 0.03, 'vneck': 0.02},
             'trousers': {'hem': 0.04, 'top': 0.04},
             'jacket': {'hem': 0.055, 'sleeve': 0.06, 'collar': 0.04},
             'coat': {'sleeve': 0.05, 'collar': 0.04},
             'vest': {'hem': 0.025, 'armhole': 0.02},
             'hood': {'face': 0.035},
             'boots': {'top': 0.035},
             'gloves': {'cuff': 0.03}}.get(name, {})
    D2 = np.full((int(tex['iy'].max()) + 2, int(tex['ix'].max()) + 2), np.nan)
    for c, bw in bands.items():
        if c not in dist or bw <= 0:
            continue
        v = dist[c]
        m = _band(v, -0.01, bw + 0.01)
        if not m.any():
            continue
        # ribs across the edge: a coordinate along the edge, from the direction the distance grows in the atlas
        D2[:] = np.nan
        D2[iy.astype(int), ix.astype(int)] = v
        gy, gx = np.gradient(D2)
        gy = np.nan_to_num(gy[iy.astype(int), ix.astype(int)])
        gx = np.nan_to_num(gx[iy.astype(int), ix.astype(int)])
        gn = np.maximum(np.hypot(gx, gy), 1e-9)
        along = (ix * -gy + iy * gx) / gn
        rib = name in ('shirt', 'jacket', 'hood', 'gloves') or (track and c == 'hem')
        # a street jacket's ribbing stands apart from its body, as on a bomber or a track top
        paint_(m * (1.0 if name != 'shirt' else 0.0), other if street and name == 'jacket' else trim)
        h += m * (0.45 * np.sin(2 * math.pi * along / 5.0) if rib else 0.0)
        seam(v, bw, 0.8)
    # part by part
    if name == 'shirt' and street and not spec.get('tucked', True) and rng.random() < 0.8:
        # a print on the chest of a tee
        zc = L['chest'] - 0.01
        r = np.hypot(lat, z - zc)
        dz = z - zc
        on = front > 0.01
        design = rng.choice(['ring', 'stripes', 'block'])
        if design == 'ring':
            m = (_band(r, 0.032, 0.016) + (1 - smoothstep(0.012, 0.0145, r))) * on
        elif design == 'stripes':
            m = sum(_band(dz, a, 0.013) for a in (-0.04, -0.012, 0.016)) * (1 - smoothstep(0.07, 0.072, alat)) * on
        else:
            box_ = (1 - smoothstep(0.065, 0.067, alat)) * (1 - smoothstep(0.042, 0.044, np.abs(dz)))
            hole = (1 - smoothstep(0.045, 0.047, alat)) * (1 - smoothstep(0.022, 0.024, np.abs(dz)))
            m = np.clip(box_ - hole, 0, 1) * on
        paint_(np.clip(m, 0, 1), other)
    elif name == 'shirt' and spec.get('tucked', True):
        # a placket and buttons down the front, a pocket on the left breast
        on = front > 0.01
        top = L['neck'] - 0.01
        seam(alat, 0.014, 0.5, stitch=False)
        zb = (top - 0.035 - z) % 0.075 - 0.0375
        btn = (1 - smoothstep(0.005, 0.0062, np.hypot(lat, zb))) * on * (z < top - 0.02) * (z > L['waist'])
        paint_(btn, _apart(base))
        h += 0.6 * btn
        edge = np.minimum.reduce([-lat - 0.04, 0.115 + lat, z - (L['chest'] - 0.03), (L['chest'] + 0.05) - z])
        h += 0.25 * on * (edge > 0)
        seam(np.where(on, edge, -1.0), 0.0, 0.5)
    if name == 'trousers':
        top = L['waist'] + 0.025
        sgn = np.sign(lat)
        # the angle round each leg, from its outer side
        ang = np.zeros(n)
        for sd, sg in (('l', -1), ('r', 1)):
            a0, a1 = b.head(f'thigh_{sd}'), b.head(f'foot_{sd}')
            ax = (a1 - a0) / np.linalg.norm(a1 - a0)
            r_ = P - a0 - np.outer((P - a0) @ ax, ax)
            r_ /= np.maximum(np.linalg.norm(r_, axis=1, keepdims=True), 1e-9)
            mm = sgn == sg
            ang[mm] = np.arctan2(r_[mm] @ b.fwd, r_[mm] @ (b.right * sg))
        legs = (z < L['hip'] + 0.06)
        if track:      # two stripes down the outer leg
            for a_ in (0.07, -0.21):
                paint_(_band(ang, a_, 0.14, 0.012) * legs, other)
        else:          # jeans: side seam, front pockets, a fly, back patch pockets, fade on the thighs
            seam(np.abs(ang) * 0.07, 0.0, 0.7, stitch=False)
            fade = (front > 0) * np.exp(-((z - (L['knee'] + L['hip']) / 2) / 0.12) ** 2) * np.exp(-((ang - math.pi / 2) / 0.6) ** 2)
            C *= (1 + 0.3 * fade)[:, None]
            r = np.hypot(alat - 0.165, z - top)
            fr = (front > 0.0) * (alat < 0.17)
            paint_(_band(r, 0.07, 0.004) * fr, dark)
            h -= 0.9 * _band(r, 0.07, 0.004) * fr
            st = _band(r, 0.077, 0.0015, 0.0006) * fr
            paint_(st, thread)
            fly = (front > 0) * (z > L['hip'] - 0.03) * (z < top)
            paint_(_band(lat + 0.032, 0, 0.0015, 0.0006) * fly, thread)
            h -= 0.5 * _band(lat, -0.002, 0.004) * fly
            back = front < -0.02
            zp0, zp1 = L['hip'] - 0.06, L['hip'] + 0.06
            inside = back * (alat > 0.04) * (alat < 0.135) * (z > zp0) * (z < zp1)
            edge = np.minimum.reduce([alat - 0.04, 0.135 - alat, z - zp0, zp1 - z])
            rim = back * _band(edge, 0.0, 0.0035)
            C[inside > 0] *= 0.9
            paint_(rim, dark)
            paint_(back * _band(edge, 0.0055, 0.0015, 0.0006), thread)
            h += 0.3 * inside - 0.6 * rim
    if name in ('jacket', 'coat'):
        top = L['chest'] + 0.11
        torso = np.isin(zone, ('chest', 'torso', 'hips', 'neck'))
        if 'open' in dist:       # a zip just inside each edge of the opening
            lap = (0.012 + 0.038 * smoothstep(L['chest'] - 0.02, top, z)) if spec.get('collar', True) and name != 'vest' else 0.012
            zp = _band(dist['open'] - lap, 0.0, 0.009) * (z < top + 0.06)
            paint_(zp, dark)
            teeth = _band(dist['open'] - lap, 0.0, 0.004) * (z < top + 0.06)
            paint_(teeth, np.array([0.55, 0.55, 0.55]))
            h += teeth * 0.7 * np.sin(2 * math.pi * z / 0.006)
        elif name == 'jacket':   # closed: a zip down the centre front
            on = (front > 0.02) * (z < L['neck'] + 0.03)
            paint_(_band(alat, 0.0, 0.009) * on, dark)
            paint_(_band(alat, 0.0, 0.0035) * on, np.array([0.55, 0.55, 0.55]))
            h += 0.7 * _band(alat, 0.0, 0.0035) * on * np.sin(2 * math.pi * z / 0.006)
        # welt pockets at the hips, slanted
        for sg in (-1, 1):
            u = (lat * sg - 0.105) * math.cos(0.5) + (z - (L['hip'] + 0.075)) * math.sin(0.5)
            v = -(lat * sg - 0.105) * math.sin(0.5) + (z - (L['hip'] + 0.075)) * math.cos(0.5)
            m = (front > 0.0) * (1 - smoothstep(0.06, 0.062, np.abs(u))) * _band(v, -0.006, 0.012)
            paint_(m, dark)
            h -= 0.8 * m
            paint_((front > 0.0) * (1 - smoothstep(0.06, 0.062, np.abs(u))) * _band(v, 0.009, 0.0015, 0.0006), thread)
        if street and name == 'jacket':
            # colour-blocked panels: a yoke over the shoulders, front and back, and the tops of the sleeves
            yz = L['chest'] + 0.075 + 0.05 * (alat / 0.2) ** 2
            yoke = np.maximum(torso * smoothstep(yz - 0.0012, yz + 0.0012, z), arm * (1 - smoothstep(0.3, 0.3 + 0.0024 / armlen, t)))
            paint_(yoke, other)
            seam(np.where(torso, z - yz, -1.0), 0.0, 0.7)
            # and a band under the yoke, round the chest and the back, in the yoke's colour
            paint_(torso * _band(z - yz, -0.032, 0.013), other)
            seam(np.where(arm, (t - 0.3) * armlen, -1.0), 0.0, 0.7)
    if name == 'vest' or (name == 'coat' and 'open' in dist):
        if 'open' in dist:
            zb = (z % 0.07) - 0.035
            btn = (1 - smoothstep(0.0048, 0.006, np.hypot(dist['open'] - 0.024, zb))) * (front > 0) * (z < L['chest'] + 0.08)
            paint_(btn, _apart(base))
            h += 0.6 * btn
    if name == 'hood':
        h += 0.3 * np.sin(2 * math.pi * z / 0.05 + 3 * wob) * (z > L['neck'])
    return np.clip(C, 0, 1), h


# ---------------------------------------------------------------------------------------------------------- painting
def paint(d, atlas, hair_tex, hair_colour, eye_tex, eye_win, size):
    b = d.b
    A = np.zeros((size, size, 3), np.float32)
    MS = np.zeros((size, size, 4), np.float32)
    half = size // 2
    rng = np.random.default_rng(d.r.get('seed', 0))
    # bottom-left: the clothes, in the body's UV layout. Each layer paints the texels its own faces cover, inner layers
    # first: a face cut by a layer's edge is painted up to the cut, so a colour edge follows the smooth cut line, not
    # the stair of the body's faces (#18)
    fmap, vid, lam = raster_bary(b.face_uv, b.faces, half)
    valid = fmap >= 0
    iy, ix = np.nonzero(valid)
    Pt = (b.V[vid[iy, ix]] * lam[iy, ix][..., None]).sum(1)
    Nt = (b.N[vid[iy, ix]] * lam[iy, ix][..., None]).sum(1)
    Nt /= np.maximum(np.linalg.norm(Nt, axis=1, keepdims=True), 1e-9)
    tex = {'P': Pt, 'N': Nt, 'q': b.params(Pt), 'zone': b.fzone[fmap[iy, ix]], 'iy': iy, 'ix': ix}
    shells = sorted(d.shells, key=lambda s: s['order'])
    own = np.full((half, half), -1, np.int32)
    for k, s in enumerate(shells):
        p = s['piece']
        sel = [i for i, (bf, al) in enumerate(zip(p.body_face, p.alive)) if bf >= 0 and al]
        if sel:
            own[(raster_faces([p.uvs[i] * 2.0 for i in sel], half) >= 0) & valid] = k
    filled = np.zeros((half, half), bool)
    sub = np.zeros((half, half, 3), np.float32)
    subms = np.zeros((half, half, 4), np.float32)
    grain = noise2((half, half), 3, rng) - 0.5
    mottle = noise2((half, half), 40, rng) - 0.5
    camo1 = noise2((half, half), 28, rng)
    camo2 = noise2((half, half), 18, rng)
    H = np.zeros((size, size), np.float32)
    hsub = np.zeros((half, half), np.float32)
    flat_style = d.r.get('family', '') in FLAT_FAMILIES
    for k, s in enumerate(shells):
        m = own == k
        if not m.any():
            continue
        base = srgb_to_linear(rgb(s['colour']))
        col = np.broadcast_to(base, (half, half, 3)).copy()
        if s['pattern'] == 'camo':
            cc = s.get('camo') or []
            c2 = srgb_to_linear(rgb(cc[0])) if len(cc) > 0 else base * 0.7
            c3 = srgb_to_linear(rgb(cc[1])) if len(cc) > 1 else base * 1.25
            col = np.where((camo1 > 0.58)[..., None], c2, col)
            col = np.where((camo2 > 0.62)[..., None], c3, col)
        amp = {'cloth': 0.10, 'leather': 0.16, 'metal': 0.06}.get(s['kind'], 0.1) * (0.5 if flat_style else 1.0)
        col = col * (1 + amp * grain[..., None] * 0.6 + amp * mottle[..., None])
        sel = m[iy, ix]
        C, h = cloth_detail(d, s, tex, sel, col[iy[sel], ix[sel]], flat_style, k)
        sub[iy[sel], ix[sel]] = C
        hsub[iy[sel], ix[sel]] = h + 0.4 * mottle[iy[sel], ix[sel]]
        subms[m] = [s['metal'], 0, 0, gloss(s['kind'], s['smooth'])]
        filled |= m
    # seams: the edges of the body's UV islands are where cloth panels meet; a groove along each
    inner = filled.copy()
    for _ in range(3):
        inner &= np.roll(inner, 1, 0) & np.roll(inner, -1, 0) & np.roll(inner, 1, 1) & np.roll(inner, -1, 1)
    hsub[filled & ~inner] -= 0.9
    sub = dilate(sub, filled, 6)
    subms = dilate(subms, filled, 6)
    A[:half, :half] = sub
    MS[:half, :half] = subms
    H[:half, :half] = hsub
    # top-left: hair, its texture's light and shade on the hair colour
    if hair_tex is not None:
        hs = resize(hair_tex, half)[..., :3]
        lum = hs @ np.array([0.3, 0.59, 0.11])
        lum = lum / max(lum.mean(), 1e-6)
        hc = srgb_to_linear(rgb(hair_colour))
        A[half:, :half] = np.clip(lum[..., None] * hc, 0, 1)
        MS[half:, :half] = [0, 0, 0, 0.35]
    # top-right: eyes
    if eye_tex is not None:
        q = size // 4
        A[half:half + q, half:half + q] = eye_win.image(eye_tex, q)[..., :3]
        MS[half:half + q, half:half + q] = [0, 0, 0, 0.85]
    # bottom-right: swatches
    cs = half // CELLS
    for i, (colour, kind, metal, smooth) in enumerate(atlas.cell_info):
        cx, cy = i % CELLS, i // CELLS
        base = srgb_to_linear(rgb(colour))
        g = noise2((cs, cs), 2 if kind != 'metal' else 1.5, rng) - 0.5
        if kind == 'metal':    # brushed
            g = np.repeat(rng.random((1, cs)) - 0.5, cs, 0) * 0.6 + g * 0.4
        elif kind == 'wood':
            yy = np.linspace(0, 6 * math.pi, cs)[:, None]
            g = 0.5 * np.sin(yy + 3 * noise2((cs, cs), 10, rng)) + 0.3 * g
        amp = {'cloth': 0.08, 'leather': 0.14, 'metal': 0.08, 'wood': 0.22, 'glass': 0.03}.get(kind, 0.08)
        tile = np.clip(base * (1 + amp * g[..., None]), 0, 1)
        A[cy * cs:(cy + 1) * cs, half + cx * cs:half + (cx + 1) * cs] = tile
        MS[cy * cs:(cy + 1) * cs, half + cx * cs:half + (cx + 1) * cs] = [metal, 0, 0, gloss(kind, smooth)]
        hk = {'cloth': 0.6, 'leather': 0.9, 'wood': 0.7, 'metal': 0.15, 'plastic': 0.05}.get(kind, 0.1)
        H[cy * cs:(cy + 1) * cs, half + cx * cs:half + (cx + 1) * cs] = g * hk
    if hair_tex is not None:     # strands: the hair texture's light and shade as relief
        H[half:, :half] = (lum - 1.0) * 0.5
    A = np.clip(A, 0, 1)
    rgba = np.concatenate([A, np.ones((size, size, 1), np.float32)], 2)
    # the normal map (OpenGL: green up), from the height field
    dx = (np.roll(H, -1, 1) - np.roll(H, 1, 1)) * 0.9
    dy = (np.roll(H, -1, 0) - np.roll(H, 1, 0)) * 0.9
    Nn = np.stack([-dx, -dy, np.ones_like(H)], 2)
    Nn /= np.linalg.norm(Nn, axis=2, keepdims=True)
    NM = np.concatenate([Nn * 0.5 + 0.5, np.ones((size, size, 1), np.float32)], 2)
    return rgba, MS, NM


# ---------------------------------------------------------------------------------------------------------- hiding
# ---------------------------------------------------------------------------------------------------------- garments
def garment(d, p):
    """A modelled part of an outfit pack (Quaternius' Modular Character Outfits, made for the same rig): imported, moved
    from the pack's body to this one (every bone's rest to this body's, through the part's own weights), pushed out of
    the body and the layers under it with the push spread over the part (its modelled folds and seams stay), weighted
    from the body under it as a generated layer is, and the body faces under it hidden. Its faces keep the pack's UVs:
    they take the second material ("Garment"), the pack's texture restyled."""
    b = d.b
    f = p.get('file', '')
    if not os.path.isfile(f):
        d.notes.append(f'{p["part"]}: {f}: no such file')
        return None
    before = set(bpy.data.objects)
    cm.import_file(os.path.abspath(f))
    objs = [o for o in bpy.data.objects if o not in before]
    parm = next((o for o in objs if o.type == 'ARMATURE'), None)
    meshes = [o for o in objs if o.type == 'MESH' and len(o.data.polygons)]
    if parm is None or not meshes:
        d.notes.append(f'{p["part"]}: {os.path.basename(f)} holds no skinned mesh')
        for o in objs:
            bpy.data.objects.remove(o, do_unlink=True)
        return None
    # each bone's rest on the pack's body, then on this one: M = this rest . pack rest^-1
    M = np.zeros((d.B, 4, 4))
    for name, i in b.bi.items():
        if name in parm.data.bones:
            A = np.array(b.arm.matrix_world @ b.arm.data.bones[name].matrix_local)
            Pm = np.array(parm.matrix_world @ parm.data.bones[name].matrix_local)
            M[i] = A @ np.linalg.inv(Pm)
        else:
            M[i] = np.eye(4)
    V, F, U = [], [], []
    for o in meshes:
        me = o.data
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get('co', co)
        P0 = (np.c_[co.reshape(n, 3), np.ones(n)] @ np.array(o.matrix_world).T)
        W = np.zeros((n, d.B), np.float32)
        gmap = {g.index: b.bi[g.name] for g in o.vertex_groups if g.name in b.bi}
        for v in me.vertices:
            for g in v.groups:
                if g.group in gmap:
                    W[v.index, gmap[g.group]] = g.weight
        s = W.sum(1, keepdims=True)
        W = np.where(s > 0, W / np.maximum(s, 1e-9), 0)
        W[s[:, 0] <= 0, b.bi['pelvis']] = 1
        # linear blend skinning from the pack's rest to this body's
        P1 = np.einsum('nb,bij,nj->ni', W, M, P0)[:, :3]
        uvl = me.uv_layers.get('UVMap') or me.uv_layers[0]
        uv = np.empty(len(me.loops) * 2, np.float32)
        uvl.data.foreach_get('uv', uv)
        uv = uv.reshape(-1, 2)
        base = sum(len(x) for x in V)
        V.append(P1)
        for poly in me.polygons:
            F.append(tuple(base + v for v in poly.vertices))
            U.append(uv[poly.loop_start:poly.loop_start + poly.loop_total].copy())
    for o in objs:
        bpy.data.objects.remove(o, do_unlink=True)
    V = np.vstack(V)
    if p.get('open_front'):
        # a tunic opened at the front below the belt, a V cut along a smooth line (the clip of the generated layers):
        # its slit's edges, each carried by its own thigh, crossed over the crotch and the breeches there came 2.4 cm
        # through them in a walk
        z_top, w0, slope = b.L['hip'] + p['open_front'][0], p['open_front'][1], p['open_front'][2] if len(p['open_front']) > 2 else 0.6
        lat = V @ b.right - b.head('pelvis') @ b.right
        front = V @ b.fwd - b.spine_fwd(V[:, 2])
        fv = np.maximum.reduce([np.abs(lat) - (w0 + slope * np.clip(z_top - V[:, 2], 0, None)), V[:, 2] - z_top, 0.01 - front])
        n_ = len(V)
        st = {'P0': V, 'N0': np.zeros_like(V), 'O': np.zeros(n_), 'W': np.zeros((n_, 1)), 'S': np.arange(n_),
              'A': np.arange(n_), 'Z': np.arange(n_), 'T': np.zeros(n_), 'C': -np.ones(n_, int)}
        st, F, U, _bf = clip(st, F, U, [-1] * len(F), fv, 0)
        V = st['P0']
    # out of the body and of each layer under it, one at a time (against their union, a point between the body and
    # breeches found the body nearest and stayed under the breeches: they showed through a tunic's flaps); the push
    # spread over the part (its modelled folds stay), then the gap held again
    b_ = d.b
    layers = [bvh_of(b_.V, b_.faces)] + [bvh_of(x['piece'].V, [f for f, al in zip(x['piece'].faces, getattr(x['piece'], 'alive', [True] * len(x['piece'].faces))) if al])
                                         for x in d.shells if x['order'] <= p.get('order', 0)]
    gap = p.get('gap', 0.004)

    def out_of_all(P):
        for _ in range(2):
            for L_ in layers:
                P = push_out(P, L_, gap, reach=0.05)
        return P
    Q = out_of_all(V)
    for _ in range(3):
        D = laplace(Q - V, F, 6, 0.5)
        Q = out_of_all(V + D)
    # weights (and the body points the check carries the layer with) from the body surface under each vertex
    W, src3, bary = d.wt.at_src(Q)
    # over another part of the pack, a vertex moves as the part under it does: its weights and body points are those
    # of the nearest vertex of the parts under it, when that is nearer than the body (breeches under a tunic's flaps
    # came 3.7 cm through them at the hip crease, each carried by a different body point)
    under = [x['piece'] for x in d.shells if x.get('garment') and x['order'] < p.get('order', 0)]
    if under:
        from mathutils.kdtree import KDTree
        UV_ = np.vstack([u.V for u in under])
        UW = np.vstack([u.W for u in under])
        US = np.vstack([u.src3 for u in under])
        UB = np.vstack([u.srcw for u in under])
        UC = np.concatenate([u.check for u in under])
        kd = KDTree(len(UV_))
        for i, v in enumerate(UV_):
            kd.insert(Vector(v), i)
        kd.balance()
        bt = d.wt.tree(None)[1]
        for i, q in enumerate(Q):
            _co, j, dist = kd.find(Vector(q))
            if dist < 0.04 and dist < bt.find_nearest(Vector(q))[3] and UC[j] == 1:
                W[i], src3[i], bary[i] = UW[j], US[j], UB[j]
    name = p.get('name') or p['part']
    piece = Piece(name, d.B)
    piece.add(Q, F, U, W, body_face=[-1] * len(F), trim=[False] * len(F))
    order_ = np.argsort(-bary, 1)
    piece.src = np.take_along_axis(src3, order_, 1)[:, 0]
    piece.src2 = np.take_along_axis(src3, order_, 1)[:, 1]
    piece.srct = np.zeros(len(Q))
    piece.src3 = src3
    piece.srcw = bary
    piece.check = np.ones(len(Q), int)
    piece.mat = 1
    piece.skirt_from = 0          # hide() keeps every face of it: none grew from a body face
    # the body faces under it: a ray out along each face's normal meets it within 6 cm
    bvh = bvh_of(Q, F)
    covered = set()
    for fi in range(b.F):
        nrm = b.N[list(b.faces[fi])].mean(0)
        nrm /= max(np.linalg.norm(nrm), 1e-9)
        hit = bvh.ray_cast(Vector(b.fc[fi] + nrm * 0.001), Vector(nrm), 0.06)
        # or the part lies within 1.5 cm of it (a crease: an armpit between a sleeve and a tunic's armhole)
        if hit[0] is not None or bvh.find_nearest(Vector(b.fc[fi]), 0.015)[0] is not None:
            covered.add(fi)
    s = {'name': name, 'order': p.get('order', 0), 'piece': piece, 'occludes': p.get('occludes', True),
         'colour': p.get('color', '#808080'), 'trim': p.get('trim'), 'pattern': 'plain', 'kind': p.get('kind', 'cloth'),
         'metal': 0.0, 'smooth': 0.2, 'faces': covered, 'camo': None, 'garment': True, 'detail': p.get('detail'),
         'metal_colour': p.get('metal_colour')}
    d.shells.append(s)
    d.parts.append(name)
    return s


def carried_by(piece):
    """(weights, three body points, their shares) of each of a layer's own vertices (its lips and tape left out)."""
    if getattr(piece, 'src3', None) is not None:
        n = len(piece.src3)
        return piece.W[:n], piece.src3, piece.srcw, piece.check[:n]
    n = len(piece.src)
    S3 = np.stack([piece.src, np.where(piece.src2 >= 0, piece.src2, piece.src), piece.src], 1)
    SW = np.stack([1 - piece.srct, piece.srct, np.zeros(n)], 1)
    return piece.W[:n], S3, SW, piece.check[:n]


def follow_under(d, piece, order):
    """A generated layer over another cloth layer (a pack's part or a generated shell) moves as that layer does where
    it lies over it: each vertex takes the weights and body points of the layer's nearest vertex within 4 cm (when
    nearer than the body). A pauldron over a tunic came 2.45 cm apart from it in a fall; trousers came 2.4 cm through
    a jacket at the hip in a walk, and a shirt 2.1 cm through a coat at the collar in a jog, each layer carried by the
    body point it grew from (smoothing moves a far layer off it)."""
    under = [x['piece'] for x in d.shells if x['order'] < order and getattr(x['piece'], 'check', None) is not None
             and getattr(x['piece'], 'src', None) is not None]
    under = [carried_by(u) + (u,) for u in under]
    under = [(w, s3, sw, c, u.V[:len(w)]) for w, s3, sw, c, u in under if len(w)]
    if not under:
        return
    from mathutils.kdtree import KDTree
    UV_ = np.vstack([u[4] for u in under])
    kd = KDTree(len(UV_))
    for i, v in enumerate(UV_):
        kd.insert(Vector(v), i)
    kd.balance()
    UW = np.vstack([u[0] for u in under])
    US = np.vstack([u[1] for u in under])
    UB = np.vstack([u[2] for u in under])
    UC = np.concatenate([u[3] for u in under])
    bt = d.wt.tree(None)[1]
    n = len(piece.V)
    S3 = np.stack([piece.src, np.where(piece.src2 >= 0, piece.src2, piece.src), piece.src], 1)
    SW = np.stack([1 - piece.srct, piece.srct, np.zeros(n)], 1)
    for i, q in enumerate(piece.V):
        _co, j, dist = kd.find(Vector(q))
        if dist < 0.04 and dist < bt.find_nearest(Vector(q))[3] and UC[j] == 1:
            piece.W[i], S3[i], SW[i] = UW[j], US[j], UB[j]
            piece.src[i] = US[j][np.argmax(UB[j])]
    piece.src3, piece.srcw = S3, SW


def kmeans(X, k, iters=12, seed=0):
    rng = np.random.default_rng(seed)
    C = X[rng.choice(len(X), size=min(k, len(X)), replace=False)].copy()
    for _ in range(iters):
        lab = np.argmin(((X[:, None, :] - C[None]) ** 2).sum(2), 1)
        for j in range(len(C)):
            if (lab == j).any():
                C[j] = X[lab == j].mean(0)
    lab = np.argmin(((X[:, None, :] - C[None]) ** 2).sum(2), 1)
    return C, lab


def garment_maps(d, tex, size):
    """The pack's texture restyled for this hero: in each part's own UV islands its colours are sorted into three
    groups (the biggest: the part's cloth, the next: its trim, the last: details), each takes the recipe's colour with
    the texture's light and shade kept; metal (the ORM's metallic) takes the metal colour. Returns base, normal, MS."""
    base = resize(load_image(tex['base']), size)[..., :3] if os.path.isfile(tex.get('base', '')) else np.full((size, size, 3), 0.5)
    orm = resize(load_image(tex['orm']), size) if os.path.isfile(tex.get('orm', '')) else None
    nrm = resize(load_image(tex['normal']), size) if os.path.isfile(tex.get('normal', '')) else None
    out = base.copy()
    luma = base @ np.array([0.2126, 0.7152, 0.0722])
    metal = orm[..., 2] > 0.5 if orm is not None else np.zeros((size, size), bool)
    rng = np.random.default_rng(d.r.get('seed', 0))
    done = np.zeros((size, size), bool)
    for s in sorted([x for x in d.shells if x.get('garment')], key=lambda x: x['order']):
        p = s['piece']
        # a face's UVs in the 0..1 tile (a mirrored leg's island sat one tile over, u + 1: left out, it kept the
        # pack's own colour)
        m = raster_faces([np.asarray(u) - np.floor(np.asarray(u).mean(0)) for u in p.uvs], size) >= 0
        # texels two parts share (a boot's tucked trouser leg uses the trousers' island) keep the first part's colours
        m &= ~done
        done |= m
        cloth = m & ~metal
        if cloth.sum() < 50:
            continue
        X = base[cloth]
        sample = X[rng.choice(len(X), size=min(20000, len(X)), replace=False)]
        C, lab = kmeans(sample, 5, seed=int(d.r.get('seed', 0)))
        counts = np.bincount(lab, minlength=len(C))
        L_ = C @ np.array([0.2126, 0.7152, 0.0722])
        hue = C - C.mean(1, keepdims=True)
        chroma = np.linalg.norm(hue, axis=1) / np.maximum(L_, 0.02)     # saturation: a dark green is still green
        # clusters into materials: one hue at several shades is one material (a trouser leg in shadow is still the
        # trousers); grey ones go with the nearest in lightness. The biggest material is the part's cloth, the next
        # its trim, the rest details
        group = -np.ones(len(C), int)
        refs = []
        for j in np.argsort(-counts):
            for gi, r in enumerate(refs):
                cos = hue[j] @ hue[r] / max(np.linalg.norm(hue[j]) * np.linalg.norm(hue[r]), 1e-9)
                same = (chroma[j] > 0.06 and chroma[r] > 0.06 and cos > 0.8) or \
                       (chroma[j] <= 0.06 and chroma[r] <= 0.06 and abs(L_[j] - L_[r]) < 0.15)
                if same:
                    group[j] = gi
                    break
            if group[j] < 0:
                group[j] = len(refs)
                refs.append(j)
        targets = [s['colour'], s['trim'] or '#3a2a1c', s.get('detail') or s['trim'] or '#2a2420']
        # soft membership: the nearest cluster mostly, a little of the next (no hard edge where clusters meet)
        dist = ((X[:, None, :] - C[None]) ** 2).sum(2)
        wgt = np.exp(-(dist - dist.min(1, keepdims=True)) / 0.004)
        wgt /= wgt.sum(1, keepdims=True)
        new = np.zeros_like(X)
        Y = luma[cloth]
        for j in range(len(C)):
            gi = group[j]
            ref = max(L_[refs[gi]], 0.03)       # the shade of the material's own biggest cluster: its light and shade kept
            t = rgb(targets[min(gi, 2)])
            shade_ = np.clip(Y / ref, 0.0, 1.3) ** 0.85     # 2.2: highlights lifted a muted magenta back to neon
            new += wgt[:, j:j + 1] * np.clip(t[None] * shade_[:, None], 0, 1)
        out[cloth] = new
        mt = m & metal
        if mt.any():
            mc = rgb(s.get('metal_colour') or '#9a9ea4')
            ym = luma[mt]
            out[mt] = np.clip(mc[None] * (ym / max(ym.mean(), 0.05))[:, None], 0, 1)
    if orm is not None:      # a little of the pack's ambient occlusion in the colour (the restyle sets no AO map)
        out *= (0.55 + 0.45 * orm[..., :1])
    ms = np.zeros((size, size, 4), np.float32)
    if orm is not None:
        ms[..., 0] = orm[..., 2]
        rough = orm[..., 1]
        ms[..., 3] = np.where(metal, 1 - rough, np.minimum(1 - rough, 0.25))
    else:
        ms[..., 3] = 0.15
    if nrm is None:
        nrm = np.zeros((size, size, 4), np.float32)
        nrm[..., :3] = [0.5, 0.5, 1.0]
    nrm[..., 3] = 1
    rgba = np.concatenate([np.clip(out, 0, 1), np.ones((size, size, 1), np.float32)], 2)
    return rgba, nrm, ms


def hide(d):
    """Body faces under an occluding shell, and a shell's faces under an outer occluding shell, go: all but the ring
    under each edge. Returns the body faces kept (a mask)."""
    b = d.b
    occl = sorted([s for s in d.shells if s['occludes']], key=lambda s: s['order'])
    for s in d.shells:
        s['piece'].alive = [True] * len(s['piece'].faces)
    for p in d.pieces:
        p.alive = [True] * len(p.faces)
    covered = np.zeros(b.F, bool)
    for s in occl:
        covered[list(s['faces'])] = True
    keep_body = ~b.neighbours_all(covered)
    # each shell under the outer ones: kept within KEEP_UNDER of an outer edge, so what shows through an opening is
    # this layer's own smooth edge region, never the stair where it was cut away
    from mathutils.kdtree import KDTree
    for s in d.shells:
        outer = np.zeros(b.F, bool)
        for o in occl:
            if o['order'] > s['order']:
                outer[list(o['faces'])] = True
        edge = outer & ~b.neighbours_all(outer)
        gone = outer.copy()
        if edge.any():
            kd = KDTree(int(edge.sum()))
            for i, fi in enumerate(np.nonzero(edge)[0]):
                kd.insert(Vector(b.fc[fi]), i)
            kd.balance()
            ring = b.neighbours_all(outer)
            for fi in np.nonzero(outer)[0]:
                if not ring[fi]:
                    gone[fi] = False          # the ring under every edge
                elif b.ffront[fi] > 0.02 and abs(b.flat[fi]) < 0.14 and kd.find(Vector(b.fc[fi]))[2] < KEEP_UNDER:
                    gone[fi] = False          # and more under a front opening, where it shows
        # under a belt the outer layer's edge ring is covered too: the inner layer goes there
        band = getattr(d, 'belt_band', None)
        if band is not None:
            gone |= outer & (b.fz > band[0]) & (b.fz < band[1]) & np.isin(b.fzone, ('hips', 'torso', 'leg'))
        p = s['piece']
        p.alive = [not (bf >= 0 and gone[bf]) for bf in p.body_face]
        # a hem or a tape goes with the cloth it edges
        live = {v for f, bf, al in zip(p.faces, p.body_face, p.alive) if bf >= 0 and al for v in f}
        sk = getattr(p, 'skirt_from', len(p.faces))
        p.alive = [al if bf >= 0 or i >= sk else any(v in live for v in f)
                   for i, (f, bf, al) in enumerate(zip(p.faces, p.body_face, p.alive))]
        if s.get('drop_zone'):
            zn, zmax = s['drop_zone']
            p.alive = [al and not (bf >= 0 and b.fzone[bf] in zn and b.fz[bf] < zmax) for al, bf in zip(p.alive, p.body_face)]
        # a hem whose edge faces are all gone goes too
    hide_garments(d)
    return keep_body


def hide_garments(d):
    """A pack's part grew from no body face: its faces under an outer layer go when every corner is covered (a ray out
    along the face's normal meets the outer layer within 4 cm) and the face lies more than KEEP_UNDER_GARMENT from that
    layer's open edges, where it can show. The top of breeches under a tunic came 3.7 cm through it at the hip crease."""
    from mathutils.kdtree import KDTree
    for s in [x for x in d.shells if x.get('garment')]:
        p = s['piece']
        outer = [o for o in d.shells if o['order'] > s['order'] and o['occludes']]
        if not outer:
            continue
        V, F, edge = [], [], []
        base = 0
        for o in outer:
            q = o['piece']
            live = [f for f, al in zip(q.faces, getattr(q, 'alive', [True] * len(q.faces))) if al]
            if not live:
                continue
            V.append(q.V)
            F += [tuple(base + i for i in f) for f in live]
            E = edges_of(live)
            edge += [base + v for k, es in E.items() if len(es) == 1 for v in k]
            base += len(q.V)
        if not F:
            continue
        V = np.vstack(V)
        bvh = bvh_of(V, F)
        kd = KDTree(max(1, len(edge)))
        for i, v in enumerate(edge):
            kd.insert(Vector(V[v]), i)
        kd.balance()
        covered = np.zeros(len(p.V), bool)
        nrm = np.zeros_like(p.V)
        for f in p.faces:
            if len(f) >= 3:
                q = p.V[list(f)]
                n = np.cross(q[1] - q[0], q[2] - q[0])
                for v in f:
                    nrm[v] += n
        nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
        for i, (v, n) in enumerate(zip(p.V, nrm)):
            hit = bvh.ray_cast(Vector(v + n * 0.001), Vector(n), 0.04)
            far = kd.find(Vector(v))[2] > KEEP_UNDER_GARMENT if edge else True
            covered[i] = hit[0] is not None and far
        p.alive = [al and not all(covered[v] for v in f) for f, al in zip(p.faces, p.alive)]


# ---------------------------------------------------------------------------------------------------------- the meshes
def make_outfit_object(d, extra, arm, body_obj, material, garment_material=None):
    pieces = [s['piece'] for s in d.shells] + d.pieces + extra
    V, F, U, W, MI = [], [], [], [], []
    names, part_v, layer_v, src_v, chk_v, src2_v, srct_v, src3_v, srcw_v = [], [], [], [], [], [], [], [], []
    base = 0
    for p in pieces:
        alive = getattr(p, 'alive', [True] * len(p.faces))
        used = sorted({v for f, a in zip(p.faces, alive) if a for v in f})
        if not used:
            continue
        loc = {v: i for i, v in enumerate(used)}
        V.append(p.V[used])
        W.append(p.W[used])
        nm = p.name.split('_')[0] if p.name.startswith(('pouch', 'cargo', 'chest_pocket', 'hat', 'goggle', 'lens', 'strap', 'back', 'boot', 'sole')) else p.name
        if nm not in names:
            names.append(nm)
        part_v += [names.index(nm)] * len(used)
        layer_v += [getattr(p, 'layer', 0)] * len(used)
        src = getattr(p, 'src', None)
        chk = getattr(p, 'check', None)
        src_v += [int(src[i]) if src is not None and i < len(src) else -1 for i in used]
        s2 = getattr(p, 'src2', None)
        st_ = getattr(p, 'srct', None)
        src2_v += [int(s2[i]) if s2 is not None and i < len(s2) else -1 for i in used]
        srct_v += [float(st_[i]) if st_ is not None and i < len(st_) else 0.0 for i in used]
        chk_v += [int(chk[i]) if chk is not None and i < len(chk) else (2 if p.name.startswith(('boot_foot', 'sole')) else 0) for i in used]
        # three body points a vertex is carried with, and their shares (a generated layer: two, along a cut)
        s3, sw = getattr(p, 'src3', None), getattr(p, 'srcw', None)
        for k, i in enumerate(used):
            if s3 is not None and i < len(s3):
                src3_v.append([int(x) for x in s3[i]])
                srcw_v.append([float(x) for x in sw[i]])
            else:
                a0 = src_v[-len(used) + k]
                a1 = src2_v[-len(used) + k]
                t_ = srct_v[-len(used) + k]
                src3_v.append([a0, a1 if a1 >= 0 else a0, a0])
                srcw_v.append([1 - t_, t_, 0.0])
        mi = getattr(p, 'mat', 0)
        for f, uv, a in zip(p.faces, p.uvs, alive):
            if a:
                F.append(tuple(base + loc[v] for v in f))
                U.append(uv)
                MI.append(mi)
        base += len(used)
    V = np.vstack(V)
    W = limit4(np.vstack(W))
    inv = np.linalg.inv(np.array(body_obj.matrix_world))
    Vl = (np.c_[V, np.ones(len(V))] @ inv.T)[:, :3]
    me = bpy.data.meshes.new('Outfit')
    me.from_pydata([tuple(v) for v in Vl], [], F)
    uvl = me.uv_layers.new(name='UVMap')
    uvl.data.foreach_set('uv', np.concatenate(U).astype(np.float32).ravel())
    me.materials.append(material)
    if garment_material is not None:
        me.materials.append(garment_material)
        me.polygons.foreach_set('material_index', np.array(MI, np.int32))
    for poly in me.polygons:
        poly.use_smooth = True
    me.validate(clean_customdata=False)
    ob = bpy.data.objects.new('Outfit', me)
    bpy.context.scene.collection.objects.link(ob)
    ob['part_names'] = names
    ob['part_of_vertex'] = part_v
    ob['layer_of_vertex'] = layer_v
    ob['src_of_vertex'] = src_v
    ob['src2_of_vertex'] = src2_v
    ob['srct_of_vertex'] = srct_v
    ob['check_of_vertex'] = chk_v
    # the body vertices a pack's part covers (the check pairs only those with it); a finger a glove leaves out is never
    # under it (its faces under a glove are gone)
    finger = np.array([d.b.bones[i].lower().startswith(FINGERS) for i in range(len(d.b.bones))])
    on_finger = d.b.W[:, finger].sum(1) > 0.5
    for s_ in d.shells:
        if s_.get('garment') and s_['faces']:
            ob['cover_' + s_['name']] = sorted({int(v) for fi in s_['faces'] for v in d.b.faces[fi] if not on_finger[v]})
    ob['src3_of_vertex'] = [x for r in src3_v for x in r]
    ob['srcw_of_vertex'] = [x for r in srcw_v for x in r]
    ob.parent = arm
    ob.matrix_world = body_obj.matrix_world
    mod = ob.modifiers.new('Armature', 'ARMATURE')
    mod.object = arm
    bones = [bb.name for bb in arm.data.bones]
    for j in np.nonzero(W.sum(0) > 0)[0]:
        g = ob.vertex_groups.new(name=bones[j])
        idx = np.nonzero(W[:, j] > 0)[0]
        for i in idx:
            g.add([int(i)], float(W[i, j]), 'REPLACE')
    return ob


def cut_body(body_obj, keep):
    bm = bmesh.new()
    bm.from_mesh(body_obj.data)
    bm.faces.ensure_lookup_table()
    gone = [bm.faces[i] for i in np.nonzero(~keep)[0]]
    bmesh.ops.delete(bm, geom=gone, context='FACES')
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.to_mesh(body_obj.data)
    bm.free()
    body_obj.data.update()


# ---------------------------------------------------------------------------------------------------------- the check
def poke_check(arm, body_obj, outfit_obj, clip_files, names, frames=10, ref_obj=None):
    """Every vertex that stands under an outer layer at rest must stay under it in every sampled pose.

    At rest each watched vertex (a kept body vertex under the outfit, a kept vertex of a layer under a higher layer) is
    paired with the outer face nearest to it (within POKE_RANGE, the vertex behind it). In a pose, both skinned as
    Unity skins them, the vertex must stay behind the plane of that face: how far it comes out is the poke depth."""
    rec0 = {'path': 'dressed', 'objects': [arm, body_obj, outfit_obj] + ([ref_obj] if ref_obj else []), 'actions': [],
            'fps': 30.0, 'step': 1.0}
    recs = [rec0] + [cm.import_file(f) for f in clip_files]
    notes = []
    char, clips = cm.build(recs, character=True, notes=notes)
    want = [c for c in clips if c['name'] in names] if names else clips
    missing = sorted(set(names) - {c['name'] for c in want}) if names else []
    sk = {s['obj'].name: k for k, s in enumerate(char.skins)}
    kb, ko = sk[body_obj.name], sk[outfit_obj.name]
    sb, so = char.skins[kb], char.skins[ko]
    MW0 = char.MW0
    rest_b = (sb['vh'] @ MW0.T)[:, :3]
    rest_o = (so['vh'] @ MW0.T)[:, :3]
    of = [tuple(p.vertices) for p in outfit_obj.data.polygons]
    layer = np.array(outfit_obj['layer_of_vertex'], int)
    pnames = list(outfit_obj['part_names'])
    pv = np.array(outfit_obj['part_of_vertex'], int)
    face_layer = np.array([layer[list(f)].min() for f in of])
    face_part = np.array([pv[f[0]] for f in of])
    solid_part = np.array([n.startswith(SOLIDS) for n in pnames])
    # the layer itself against the whole body (ref_obj: the body before its covered faces went)
    kr = sk.get(ref_obj.name) if ref_obj else None
    srcv = np.array(outfit_obj['src_of_vertex'], int)
    chk = np.array(outfit_obj['check_of_vertex'], int)
    if kr is not None:
        sr = char.skins[kr]
        rest_r = (sr['vh'] @ MW0.T)[:, :3]
        rf = [tuple(p.vertices) for p in ref_obj.data.polygons]
        rtri = np.array([(f[0], f[k], f[k + 1]) for f in rf for k in range(1, len(f) - 1)])
        cloth = np.nonzero((chk == 1) & (srcv >= 0))[0]          # layers grown from a body vertex
        tested = np.nonzero(chk > 0)[0]                           # and everything else lying on the body
        rbvh = bvh_of(rest_r, rf)

        def signed(bvh, pts):
            out = np.empty(len(pts))
            for i, p_ in enumerate(pts):
                loc, nrm, _j, dist = bvh.find_nearest(Vector(p_))
                out[i] = (p_ - np.array(loc)) @ np.array(nrm) if loc is not None else 1.0
            return out
        rest_sd = signed(rbvh, rest_o[tested])
        _sd_cloth = signed(rbvh, rest_o[cloth]) if len(cloth) else np.ones(0)
        thin = np.percentile(_sd_cloth, 1) if len(cloth) else 1.0
        # the thinnest part: where the 1st-percentile figure comes from
        thin_part = {pnames[k]: round(float(np.percentile(_sd_cloth[pv[cloth] == k], 1)) * 1000, 1)
                     for k in sorted(set(pv[cloth].tolist()))}
        if os.environ.get('FORGE_DRESS_DEBUG'):
            for k in sorted(set(pv[cloth].tolist())):
                sel = cloth[pv[cloth] == k]
                sd_ = _sd_cloth[pv[cloth] == k]
                o_ = np.argsort(sd_)[:max(1, len(sd_) // 100)]
                print(f'    thin {pnames[k]}: {len(o_)} of {len(sd_)}; z {np.round(np.percentile(rest_o[sel[o_], 2], [5, 50, 95]), 3)} '
                      f'x {np.round(np.percentile(rest_o[sel[o_], 0], [5, 50, 95]), 3)} y {np.round(np.percentile(rest_o[sel[o_], 1], [5, 50, 95]), 3)} mm {np.round(sd_[o_[:5]] * 1000, 1)}')
                for j in o_[:20]:
                    print(f'      {pnames[k]} v{sel[j]} {np.round(rest_o[sel[j]], 3)} {sd_[j] * 1000:.1f} mm src {srcv[sel[j]]} {np.round(rest_r[srcv[sel[j]]], 3)}')
        S3 = np.array(outfit_obj['src3_of_vertex'], int).reshape(-1, 3)
        SW = np.array(outfit_obj['srcw_of_vertex'], float).reshape(-1, 3)
        s2 = S3[:, 1]
        stt = SW[:, 1]
        # layers over one body vertex, outermost last: in a pose each stays outside the one under it
        stacks = {}
        for i in cloth:
            stacks.setdefault(int(srcv[i]), []).append(i)
        lp_in, lp_out = [], []
        for v, ids in stacks.items():
            ids = sorted(ids, key=lambda i: layer[i])
            for a_, c_ in zip(ids, ids[1:]):
                if layer[c_] > layer[a_]:
                    lp_in.append(a_)
                    lp_out.append(c_)
        lp_in, lp_out = np.array(lp_in, int), np.array(lp_out, int)
        if len(lp_in):
            NR = None
            n_ = np.cross(rest_r[rtri[:, 1]] - rest_r[rtri[:, 0]], rest_r[rtri[:, 2]] - rest_r[rtri[:, 0]])
            NR = np.zeros_like(rest_r)
            for k in range(3):
                np.add.at(NR, rtri[:, k], n_)
            NR /= np.maximum(np.linalg.norm(NR, axis=1, keepdims=True), 1e-12)
            sv0 = srcv[lp_in]
            gap0 = (np.einsum('ij,ij->i', rest_o[lp_in] - rest_r[sv0], NR[sv0])
                    - np.einsum('ij,ij->i', rest_o[lp_out] - rest_r[sv0], NR[sv0]))
        skirt = np.nonzero((chk == 2) & (srcv < 0) & np.array([pnames[pv[i]] in ('coat', 'jacket') for i in range(len(pv))]))[0]

        def vnormals(P):
            n_ = np.cross(P[rtri[:, 1]] - P[rtri[:, 0]], P[rtri[:, 2]] - P[rtri[:, 0]])
            N_ = np.zeros_like(P)
            for k in range(3):
                np.add.at(N_, rtri[:, k], n_)
            return N_ / np.maximum(np.linalg.norm(N_, axis=1, keepdims=True), 1e-12)
    deform = {'drift': 0.0, 'pen': 0.0, 'pen_share': 0.0, 'order': 0.0, 'skirt': 0.0, 'thin_mm': float(thin * 1000) if kr is not None else -1,
              'clip_drift': {}, 'clip_pen': {}, 'thin_part_mm': thin_part if kr is not None else {}}
    cloth_face = ~solid_part[face_part]

    def normals(obj):
        me = obj.data
        nr = np.empty(len(me.vertices) * 3, np.float32)
        me.vertex_normals.foreach_get('vector', nr)
        R = np.array(obj.matrix_world)[:3, :3]
        n = nr.reshape(-1, 3) @ np.linalg.inv(R)
        return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    nb_rest, no_rest = normals(body_obj), normals(outfit_obj)
    # faces as fans of triangles, for centroids and normals in numpy
    tri, tri_face = [], []
    for fi, f in enumerate(of):
        for k in range(1, len(f) - 1):
            tri.append((f[0], f[k], f[k + 1]))
            tri_face.append(fi)
    tri, tri_face = np.array(tri), np.array(tri_face)

    def planes(P):
        n = np.cross(P[tri[:, 1]] - P[tri[:, 0]], P[tri[:, 2]] - P[tri[:, 0]])
        N = np.zeros((len(of), 3))
        np.add.at(N, tri_face, n)
        N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        C = np.zeros((len(of), 3))
        cnt = np.zeros(len(of))
        for k in range(3):
            np.add.at(C, tri_face, P[tri[:, k]])
            np.add.at(cnt, tri_face, 1)
        return C / np.maximum(cnt, 1)[:, None] / 1.0, N

    rest_C, rest_N = planes(rest_o)
    # each face's candidates: faces of the same part whose centres lie within 7 cm of it at rest
    by_part = {}
    for fi, pt in enumerate(face_part):
        by_part.setdefault(pt, []).append(fi)
    near = {}

    def candidates(f0):
        if f0 not in near:
            same = np.array(by_part[face_part[f0]])
            d = np.linalg.norm(rest_C[same] - rest_C[f0], axis=1)
            near[f0] = same[(d < 0.07) & (rest_N[same] @ rest_N[f0] > 0.3)]
        return near[f0]

    def pair(points, pnormals, faces_sel):
        """(indices of points behind an outer cloth face at rest that faces the same way, the face each is paired with)."""
        faces_sel = faces_sel[cloth_face[faces_sel]]
        if not len(faces_sel):
            return np.zeros(0, int), np.zeros(0, int)
        bvh = bvh_of(rest_o, [of[i] for i in faces_sel])
        idx, fs = [], []
        for i, p in enumerate(points):
            loc, nrm, j, dist = bvh.find_nearest(Vector(p))
            if loc is not None and dist < POKE_RANGE and (p - np.array(loc)) @ np.array(nrm) < -0.0005 \
                    and np.array(nrm) @ pnormals[i] > 0.3:
                f0 = faces_sel[j]
                q = p - rest_C[f0]
                # under the face, not beside its edge: a vertex past the edge of a layer is not under it
                if np.linalg.norm(q - (q @ rest_N[f0]) * rest_N[f0]) <= 0.8 * fradius[f0]:
                    idx.append(i)
                    fs.append(f0)
        return np.array(idx, int), np.array(fs, int)
    watched = []      # (positions source: 'b' or 'o', vertex indices, paired faces, inner part names)
    fradius = np.zeros(len(of))
    for fi, f in enumerate(of):
        fradius[fi] = np.linalg.norm(rest_o[list(f)] - rest_C[fi], axis=1).max()
    wb, fb = pair(rest_b, nb_rest, np.arange(len(of)))
    # a body vertex is under a pack's part only where that part covers it (a ray out of a body face it is a corner of
    # met the part): a thumb tip near a fingerless glove's edge lay 3 cm behind the glove in the T pose, out of it in
    # any other
    cover = {k[len('cover_'):]: v for k, v in outfit_obj.items() if k.startswith('cover_')}
    if cover and len(wb):
        from mathutils.kdtree import KDTree
        whole = (char.skins[kr]['vh'] @ MW0.T)[:, :3] if kr is not None else rest_b
        kdw = KDTree(len(whole))
        for i, v in enumerate(whole):
            kdw.insert(Vector(v), i)
        kdw.balance()
        sets = {name: set(v) for name, v in cover.items()}
        ok_ = [pnames[face_part[f0]] not in sets or kdw.find(Vector(rest_b[i]))[1] in sets[pnames[face_part[f0]]]
               for i, f0 in zip(wb, fb)]
        wb, fb = wb[np.array(ok_, bool)], fb[np.array(ok_, bool)]
    watched.append(('b', wb, fb, np.array(['body'] * len(wb), object)))
    for L in sorted(set(layer.tolist())):
        idx = np.nonzero((layer == L) & ~solid_part[pv] & (chk > 0))[0]
        sel = np.nonzero(face_layer > L)[0]
        w, f = pair(rest_o[idx], no_rest[idx], sel)
        if len(w):
            watched.append(('o', idx[w], f, np.array([pnames[pv[i]] for i in idx[w]], object)))
    bones = char.names

    def region(G, Wt, i):
        top = [bones[g].lower() for g, w in zip(G[i], Wt[i]) if g < len(bones) and w > 0.05]
        for name, keys in JOINTS.items():
            if sum(any(t.startswith(k) for t in top) for k in keys) >= 2:
                return name
        return 'other'
    regions = [np.array([region((sb if src == 'b' else so)['G'], (sb if src == 'b' else so)['W'], i) for i in idx], object)
               for src, idx, _f, _n in watched]
    k = cm.REF_H / char.height * 100
    worst, pairs, per_clip, body_worst = {}, {}, {}, {}
    clip_split = {}      # per clip: [body through cloth, cloth through cloth] (cm), the two halves of gate C28
    flat_pairs = []
    for src, idx, fs, inner in watched:
        cv, cf = [], []
        for j, f0 in enumerate(fs):
            c = candidates(f0)
            cv += [j] * len(c)
            cf += list(c)
        flat_pairs.append((np.array(cv, int), np.array(cf, int)))
    for clip in want:
        S = cm.sample(char, clip)
        mats = S['skin']
        steps = np.unique(np.linspace(0, len(mats) - 1, min(frames, len(mats))).round().astype(int))
        cw, cwb, cwl = 0.0, 0.0, 0.0
        for fr in steps:
            pos = char.skin_xyz(mats[fr])
            pb, po = pos[kb], pos[ko]
            C, N = planes(po)
            if kr is not None:
                pr = pos[kr]
                k_ = cm.REF_H / char.height * 100
                # where each layer vertex would be with the weights of the body under it: a layer that does not
                # follow its body (rigid, blurred weights) leaves that place
                if len(cloth):
                    X = mats[fr]
                    vh = so['vh'][cloth]
                    ideal = 0
                    for c3 in range(3):
                        sv_ = S3[cloth, c3]
                        ideal = ideal + np.einsum('mk,mkij,mj->mi', sr['W'][sv_], X[sr['G'][sv_]], vh) * SW[cloth, c3][:, None]
                    drift = np.linalg.norm(po[cloth] - ideal, axis=1) * k_
                else:
                    drift = np.zeros(1)
                sd = signed(bvh_of(pr, rf), po[tested])
                # inside the body: deeper than 0.5 cm, and deeper than it stood at rest (a hem lip lies on the body)
                inside = (sd < -0.005) & (sd < rest_sd - 0.005)
                pen = float(np.percentile(np.maximum(0, -sd[inside]), 95)) * k_ if inside.any() else 0.0
                share = float(inside.mean()) if len(inside) else 0.0
                NB = vnormals(pr)
                order = 0.0
                if len(lp_in):
                    sv = srcv[lp_in]
                    rin = np.einsum('ij,ij->i', po[lp_in] - pr[sv], NB[sv])
                    rout = np.einsum('ij,ij->i', po[lp_out] - pr[sv], NB[sv])
                    # how much further the inner layer comes out over the outer one than it did at rest
                    ov = np.maximum(0, (rin - rout) - np.maximum(0, gap0))
                    order = float(np.max(ov)) * k_
                sk_ = 0.0
                if len(skirt):        # a coat's skirt stays outside the trousers (1 cm off the body)
                    sdk = signed(bvh_of(pr, rf), po[skirt])
                    sk_ = float(np.max(np.maximum(0, 0.01 - sdk))) * k_
                    if os.environ.get('FORGE_DRESS_DEBUG') and sk_ > 2:
                        j = int(np.argmin(sdk))
                        near_b = int(np.argmin(np.linalg.norm(pr - po[skirt[j]], axis=1)))
                        nb_ = [bones[g] for g, w in zip(sr['G'][near_b], sr['W'][near_b]) if g < len(bones) and w > 0.2]
                        print(f'    skirt {clip["name"]} {sk_:.2f} cm v{skirt[j]} rest {np.round(rest_o[skirt[j]], 3)} rest_sd {rest_sd[np.searchsorted(tested, skirt[j])] * 100:.1f} into {nb_}')
                if os.environ.get('FORGE_DRESS_DEBUG') and float(drift.max()) > 1.0:
                    for j in np.argsort(-drift)[:3]:
                        i = cloth[j]
                        print(f'    drift {clip["name"]} {drift[j]:.2f} cm {pnames[pv[i]]} v{i} rest {np.round(rest_o[i], 3)} src {srcv[i]},{s2[i]} t {stt[i]:.2f}')
                    sdi = np.argsort(sd)[:3]
                    for j in sdi:
                        i = tested[j]
                        print(f'    pen {clip["name"]} {sd[j] * 100:.2f} cm {pnames[pv[i]]} v{i} rest {np.round(rest_o[i], 3)} rest_sd {rest_sd[j] * 100:.2f}')
                deform['drift'] = max(deform['drift'], float(drift.max()))
                deform['pen'] = max(deform['pen'], pen)
                deform['pen_share'] = max(deform['pen_share'], share)
                deform['order'] = max(deform['order'], order)
                deform['skirt'] = max(deform['skirt'], sk_)
                cwl = max(cwl, sk_)
                deform['clip_drift'][clip['name']] = round(max(deform['clip_drift'].get(clip['name'], 0), float(drift.max())), 2)
                deform['clip_pen'][clip['name']] = round(max(deform['clip_pen'].get(clip['name'], 0), share * 100), 2)
            for (src, idx, fs, inner), reg, (cv, cf) in zip(watched, regions, flat_pairs):
                if not len(idx):
                    continue
                P = (pb if src == 'b' else po)[idx]
                # each candidate face: the depth of the vertex along its normal, and whether the vertex stands over it
                Q = P[cv] - C[cf]
                dep = np.einsum('ij,ij->i', Q, N[cf])
                lat = np.linalg.norm(Q - dep[:, None] * N[cf], axis=1)
                over = lat <= fradius[cf]
                score = np.where(over, np.abs(dep), np.inf)
                best = np.full(len(idx), np.inf)
                np.minimum.at(best, cv, score)
                pick = over & (score == best[cv]) & np.isfinite(score)
                depth = np.full(len(idx), -1.0)
                hitf = np.full(len(idx), -1)
                depth[cv[pick]] = dep[pick]
                hitf[cv[pick]] = cf[pick]
                # a vertex no face is over any more is scored against the face it is nearest beside: it slipped out
                # from under the cloth, and if it stands in front of that face it came through
                lost_v = np.nonzero(hitf < 0)[0]
                if len(lost_v):
                    lat_n = np.where(np.isin(cv, lost_v), lat / np.maximum(fradius[cf], 1e-6), np.inf)
                    bl = np.full(len(idx), np.inf)
                    np.minimum.at(bl, cv, lat_n)
                    pk = np.isin(cv, lost_v) & (lat_n == bl[cv]) & np.isfinite(lat_n)
                    depth[cv[pk]] = dep[pk]
                    hitf[cv[pk]] = cf[pk]
                if src == 'b' and len(idx):      # a body vertex no cloth face is over any more: it came out sideways
                    lost = float(len(lost_v) / len(idx))
                    if os.environ.get('FORGE_DRESS_DEBUG') and lost > 0.05:
                        print(f'    lost {clip["name"]} {len(lost_v)}/{len(idx)}', [(inner[j], round(float(rest_b[idx[j]][2]), 2), pnames[face_part[fs[j]]]) for j in lost_v[:6]])
                    deform['lost'] = max(deform.get('lost', 0.0), lost)
                bad = np.nonzero(depth > 0)[0]
                for j in bad:
                    dcm = float(depth[j]) * k
                    worst[reg[j]] = max(worst.get(reg[j], 0.0), dcm)
                    key = f'{inner[j]} through {pnames[face_part[hitf[j]]]}'
                    pairs[key] = max(pairs.get(key, 0.0), dcm)
                    if inner[j] == 'body':
                        body_worst[reg[j]] = max(body_worst.get(reg[j], 0.0), dcm)
                    if os.environ.get('FORGE_DRESS_DEBUG') and dcm > float(os.environ.get("FORGE_DRESS_MIN", 2)) and clip['name'] == os.environ.get('FORGE_DRESS_CLIP', 'Idle_Loop'):
                        src_rest = rest_b if src == 'b' else rest_o
                        sk_ = sb if src == 'b' else so
                        bn = [bones[g] for g, w in zip(sk_['G'][idx[j]], sk_['W'][idx[j]]) if g < len(bones) and w > 0.05]
                        print(f'    {clip["name"]} fr {fr}: {inner[j]} v{idx[j]} rest {np.round(src_rest[idx[j]], 3)} {bn} '
                              f'through {pnames[face_part[hitf[j]]]} f{hitf[j]} (paired f{fs[j]}) {dcm:.1f} cm')
                if len(bad):
                    cw = max(cw, float(depth[bad].max()) * k)
                    body_ = inner[bad] == 'body'
                    if body_.any():
                        cwb = max(cwb, float(depth[bad][body_].max()) * k)
                    if (~body_).any():
                        cwl = max(cwl, float(depth[bad][~body_].max()) * k)
        per_clip[clip['name']] = round(cw, 2)
        clip_split[clip['name']] = [round(cwb, 2), round(cwl, 2)]
    top = sorted(pairs.items(), key=lambda x: -x[1])[:8]
    layer_worst = max([v for p_, v in pairs.items() if not p_.startswith('body ')] + [deform.get('skirt', 0.0)], default=0.0)
    deform.pop('order', None)      # along the source normal: unreliable where smoothing moved a layer sideways
    deform['lost'] = round(deform.get('lost', 0.0), 4)
    return {'watched': int(sum(len(w[1]) for w in watched)), 'watched_body': int(len(wb)),
            'body_worst': round(max(body_worst.values(), default=0.0), 2), 'layers_worst': round(layer_worst, 2),
            'worst_cm': {r: round(v, 2) for r, v in worst.items()}, 'pairs_cm': {p: round(v, 2) for p, v in top},
            'body_cm': {r: round(v, 2) for r, v in body_worst.items()},
            'clips': per_clip, 'clip_split': clip_split, 'missing_clips': missing, 'limit_cm': POKE_LIMIT_CM, 'frames_per_clip': frames,
            'deform': {k: (round(v, 3) if isinstance(v, float) else v) for k, v in deform.items()}, 'notes': notes}


# ---------------------------------------------------------------------------------------------------------- preview
def preview(arm, objs, path, props=()):
    """Turnaround with the atlas textures (Workbench, texture colour): front, three-quarter, side, back."""
    sc = bpy.context.scene
    try:
        sc.render.engine = 'BLENDER_WORKBENCH'
    except TypeError:
        pass
    sh = sc.display.shading
    sh.light, sh.color_type = 'STUDIO', 'TEXTURE'
    sh.show_shadows, sh.show_cavity = True, True
    sc.display.render_aa = '8'
    world = bpy.data.worlds.new('PreviewWorld')
    world.color = (0.55, 0.57, 0.6)
    sc.world = world
    sc.view_settings.view_transform = 'Standard'
    r = sc.render
    if hasattr(r.image_settings, 'media_type'):
        r.image_settings.media_type = 'IMAGE'
    r.image_settings.file_format = 'PNG'
    r.resolution_x, r.resolution_y, r.resolution_percentage = 400, 720, 100
    cam = bpy.data.objects.new('PreviewCam', bpy.data.cameras.new('PreviewCam'))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = 2.1
    bb = np.vstack([np.array([o.matrix_world @ Vector(c) for c in o.bound_box]) for o in objs])
    c = (bb.min(0) + bb.max(0)) / 2
    if os.environ.get('FORGE_DRESS_HIDE'):           # debugging: leave an object out of the picture
        for o in objs:
            o.hide_render = o.name in os.environ['FORGE_DRESS_HIDE'].split(',')
    focus = os.environ.get('FORGE_DRESS_FOCUS')      # "z,size": a close look (debugging)
    if focus:
        c[2], cam.data.ortho_scale = map(float, focus.split(','))
    tiles = []
    tmp = tempfile.mkdtemp()
    fwd = np.array([0.0, 1.0, 0.0])
    for i, ang in enumerate((0, 40, 90, 180)):
        a = math.radians(ang)
        d = np.array([math.sin(a) * 1, math.cos(a), 0.0])
        pos = c + d * 6 + np.array([0, 0, 0.3])
        cam.location = Vector(pos)
        cam.rotation_euler = (Vector(c) - Vector(pos)).to_track_quat('-Z', 'Y').to_euler()
        f = os.path.join(tmp, f't{i}.png')
        r.filepath = f
        with cm.silence():
            bpy.ops.render.render(write_still=True)
        tiles.append(load_image(f))
    sheet = np.concatenate(tiles, 1)
    save_png(path, sheet, linear_to_srgb=True)


# ---------------------------------------------------------------------------------------------------- the see-through
SEE_KEY = (0.0, 1.0, 0.0)      # the key colour behind the body in the see-through sheet
SEE_EYE = (0, 45, 90, 135, 180, 225, 270, 315)        # level views (degrees round the body; 0 is its front)
SEE_ABOVE = ((0, 50), (90, 50), (180, 50), (270, 50), (0, 88))      # views from above: (round, elevation)
SEE_LIMIT_PX = 12      # proposal: no see-through hole larger than this in any view (about 1 cm across at 2.9 mm a pixel)


def without_parts(ob, prefixes):
    """A copy of the outfit object without the faces of the parts named (hair: a pack's hair cards are thin and
    one-sided by design; the gate judges the clothes and the body, not them)."""
    names = list(ob['part_names'])
    pv = np.array(ob['part_of_vertex'])
    drop = np.array([n.startswith(prefixes) for n in names])[pv]
    cp = ob.copy()
    cp.data = ob.data.copy()
    cp.name = ob.name + '_See'
    bpy.context.scene.collection.objects.link(cp)
    bm = bmesh.new()
    bm.from_mesh(cp.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if any(drop[v.index] for v in f.verts)], context='FACES_ONLY')
    bm.to_mesh(cp.data)
    bm.free()
    return cp


def largest_region(mask):
    """The pixel count of the largest 8-connected region of a mask (a short flood fill: holes are few pixels)."""
    left = set(zip(*np.nonzero(mask)))
    best = 0
    while left:
        stack = [left.pop()]
        n = 0
        while stack:
            y, x = stack.pop()
            n += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    q = (y + dy, x + dx)
                    if q in left:
                        left.remove(q)
                        stack.append(q)
        best = max(best, n)
    return int(best)


def thick_only(hole):
    """A mask less its lines one pixel thin: the raster's own outline (a back face past the horizon of a curved
    surface covers the outline's last pixel). Only a hole at least two pixels across in both ways stays."""
    core = hole.copy()
    core[1:] &= hole[:-1]
    core[:-1] &= hole[1:]
    core[:, 1:] &= hole[:, :-1]
    core[:, :-1] &= hole[:, 1:]
    grown = core.copy()
    grown[1:] |= core[:-1]
    grown[:-1] |= core[1:]
    grown[:, 1:] |= core[:, :-1]
    grown[:, :-1] |= core[:, 1:]
    return hole & grown


def see_through(objs, solid, path, res=(400, 720), top_res=640):
    """Gate C32: where a camera sees straight through the dressed body. The outfit's material is two-sided in Unity
    (_Cull 0: back faces drawn, their normals turned), so an open or inward hem shows the cloth's inside, not the
    background. Each view is rendered over the key colour with back faces drawn, and the whole body alone (solid: before
    its covered faces went): a key-colour pixel where the whole body stands is a hole. A third render with back faces
    culled records what a one-sided outfit would show (largest_one_sided), not judged. Eight level views and five from
    above (four sides at 50 degrees, one straight down), ortho, no anti-aliasing; lines one pixel thin are left out.
    Returns pixels, views ({name: pixels}), largest (the largest hole in pixels) and its view, ok and the sheet: the
    two-sided render over the key colour, holes in magenta, level views on top, views from above below."""
    sc = bpy.context.scene
    try:
        sc.render.engine = 'BLENDER_WORKBENCH'
    except TypeError:
        pass
    sh = sc.display.shading
    sh.light, sh.color_type = 'STUDIO', 'TEXTURE'
    sh.show_shadows, sh.show_cavity = False, False
    try:
        sc.display.render_aa = 'OFF'
    except TypeError:
        pass
    sc.view_settings.view_transform = 'Standard'
    r = sc.render
    r.film_transparent = True
    if hasattr(r.image_settings, 'media_type'):
        r.image_settings.media_type = 'IMAGE'
    r.image_settings.file_format = 'PNG'
    r.image_settings.color_mode = 'RGBA'
    hidden = {o.name: o.hide_render for o in bpy.data.objects}
    cam = bpy.data.objects.new('SeeCam', bpy.data.cameras.new('SeeCam'))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type = 'ORTHO'
    bb = np.vstack([np.array([o.matrix_world @ Vector(c) for c in o.bound_box]) for o in objs])
    c = (bb.min(0) + bb.max(0)) / 2
    tall = float(bb[:, 2].max() - bb[:, 2].min())
    wide = float(max(bb[:, 0].max() - bb[:, 0].min(), bb[:, 1].max() - bb[:, 1].min()))
    tmp = tempfile.mkdtemp()
    views = [(f'level {a}', a, 0, res, tall * 1.08) for a in SEE_EYE] + \
            [(f'above {a}/{e}', a, e, (top_res, top_res), max(tall, wide) * 1.08) for a, e in SEE_ABOVE]
    counts, raw, biggest, culled_big, tiles = {}, {}, {}, {}, []
    for k, (name, ang, el, rs, scale) in enumerate(views):
        r.resolution_x, r.resolution_y, r.resolution_percentage = rs[0], rs[1], 100
        cam.data.ortho_scale = scale
        a, e = math.radians(ang), math.radians(el)
        d = np.array([math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)])   # 0: in front (the body faces +Y)
        pos = c + d * 8
        cam.location = Vector(pos)
        cam.rotation_euler = (Vector(c) - Vector(pos)).to_track_quat('-Z', 'Y').to_euler()
        shots = []
        for cull, keep in ((True, objs), (False, objs), (False, solid)):
            sh.show_backface_culling = cull
            for o in bpy.data.objects:
                if o.type == 'MESH':
                    o.hide_render = o not in keep
            r.filepath = os.path.join(tmp, f'v{k}{len(shots)}.png')
            with cm.silence():
                bpy.ops.render.render(write_still=True)
            shots.append(load_image(r.filepath))
        culled, both, whole = shots
        # the outfit is two-sided in Unity (its material draws back faces, _Cull 0): a hole is the key colour, with
        # back faces drawn, where the whole body stands (a camera sees straight through). What a one-sided outfit
        # would show (back faces only) is recorded beside it, not judged
        straight = (both[..., 3] < 0.5) & (whole[..., 3] > 0.5)
        culled_bg = culled[..., 3] < 0.5
        one_sided = culled_bg & ((both[..., 3] > 0.5) | (whole[..., 3] > 0.5))
        raw[name] = int(straight.sum())
        hole = thick_only(straight)
        counts[name] = int(hole.sum())
        biggest[name] = largest_region(hole)
        culled_big[name] = largest_region(thick_only(one_sided))
        a_ = both[..., 3:4]
        img = both[..., :3] * a_ + np.array(SEE_KEY) * (1 - a_)
        img[hole] = (1.0, 0.0, 1.0)
        tiles.append(np.concatenate([img, np.ones(img.shape[:2] + (1,))], 2))
    sh.show_backface_culling = False
    r.film_transparent = False
    for o in bpy.data.objects:
        o.hide_render = hidden.get(o.name, o.hide_render)
    bpy.data.objects.remove(cam, do_unlink=True)
    level = np.concatenate(tiles[:len(SEE_EYE)], 1)
    above = np.concatenate(tiles[len(SEE_EYE):], 1)
    w = max(level.shape[1], above.shape[1])
    pad_ = lambda t: np.concatenate([t, np.zeros((t.shape[0], w - t.shape[1], 4)) + (0.2, 0.2, 0.2, 1)], 1) if t.shape[1] < w else t
    sheet = np.concatenate([pad_(above), pad_(level)], 0)     # load_image rows run bottom-up: level views end on top
    save_png(path, sheet, linear_to_srgb=True)
    worst = max(biggest, key=biggest.get)
    return {'pixels': int(sum(counts.values())), 'views': counts, 'raw': int(sum(raw.values())),
            'largest': biggest[worst], 'largest_view': worst, 'limit': SEE_LIMIT_PX, 'ok': biggest[worst] <= SEE_LIMIT_PX,
            'mm_per_px': round(tall * 1.08 / res[1] * 1000, 2), 'sheet': path, 'two_sided': True,
            'largest_one_sided': max(culled_big.values()), 'largest_one_sided_view': max(culled_big, key=culled_big.get)}


# ---------------------------------------------------------------------------------------------------------- the look
LOOK_SHARE = 0.70          # proposal: each look score of a generated outfit at least this share of a pack outfit's (#18)
LOOK_EDGE = 0.10           # a texel step of the render's luma (0..1) this strong is an edge (a seam, a strap, a fold's shadow)
LOOK_NORMAL_PX = 512       # the normal maps are box-filtered to this size first: relief finer than 4 texels is noise


def _render_views(cam, c, path_stub, res, angles=(0, 40, 90, 180)):
    sc = bpy.context.scene
    r = sc.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = res[0], res[1], 100
    out = []
    for i, ang in enumerate(angles):
        a = math.radians(ang)
        d = np.array([math.sin(a), math.cos(a), 0.0])
        pos = c + d * 6 + np.array([0, 0, 0.3])
        cam.location = Vector(pos)
        cam.rotation_euler = (Vector(c) - Vector(pos)).to_track_quat('-Z', 'Y').to_euler()
        r.filepath = f'{path_stub}{i}.png'
        with cm.silence():
            bpy.ops.render.render(write_still=True)
        out.append(load_image(r.filepath))
    return out


def _relief(outfit, maps, below):
    """The outfit's surface relief: the mean tilt (degrees) of its normal maps, box-filtered to LOOK_NORMAL_PX, over
    the faces below the neck, each weighted by its area (hair and eyes left out)."""
    me = outfit.data
    mw = np.array(outfit.matrix_world)
    V = np.array([v.co for v in me.vertices])
    V = (np.c_[V, np.ones(len(V))] @ mw.T)[:, :3]
    uv = np.zeros(len(me.loops) * 2, np.float32)
    me.uv_layers.active.data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    rng = np.random.default_rng(7)
    tot, acc = 0.0, 0.0
    tilt = {}
    for k, img in maps.items():
        if img is None:
            continue
        n = LOOK_NORMAL_PX
        small = resize(img, n)[..., :3] * 2 - 1
        small /= np.maximum(np.linalg.norm(small, axis=2, keepdims=True), 1e-6)
        tilt[k] = np.degrees(np.arccos(np.clip(small[..., 2], -1, 1)))
    for poly in me.polygons:
        k = poly.material_index
        if k not in tilt:
            continue
        idx = list(poly.vertices)
        P = V[idx]
        if P[:, 2].mean() > below:
            continue
        L = uv[poly.loop_start:poly.loop_start + poly.loop_total]
        if k == 0 and (L[:, 1].mean() > 0.5):      # the atlas's top half: hair and eyes
            continue
        for j in range(1, len(idx) - 1):
            area = 0.5 * np.linalg.norm(np.cross(P[j] - P[0], P[j + 1] - P[0]))
            if area <= 0:
                continue
            w = rng.dirichlet((1, 1, 1), 4)
            q = w @ np.array([L[0], L[j], L[j + 1]])
            m = tilt[k]
            xs = np.clip((q[:, 0] % 1.0) * m.shape[1], 0, m.shape[1] - 1).astype(int)
            ys = np.clip((q[:, 1] % 1.0) * m.shape[0], 0, m.shape[0] - 1).astype(int)
            acc += area * float(m[ys, xs].mean())
            tot += area
    return acc / tot if tot else 0.0


def look(body, ref_obj, dressed, outfit, maps):
    """Three numbers for how much an outfit adds to the bare body, from the same turnaround as the preview (front,
    three-quarter, side, back; below the neck, so hair and hats stay out): outline (cm), how far the dressed outline
    stands out from the bare body's, on average along the bare outline; detail (%), the share of outfit pixels on an
    edge of the textured render (seams, straps, cuffs, folds); relief (degrees), the normal maps' mean tilt."""
    sc = bpy.context.scene
    try:
        sc.render.engine = 'BLENDER_WORKBENCH'
    except TypeError:
        pass
    sh = sc.display.shading
    sh.light, sh.color_type = 'STUDIO', 'TEXTURE'
    sh.show_shadows, sh.show_cavity = True, True
    sc.view_settings.view_transform = 'Standard'
    sc.render.film_transparent = True
    cam = sc.camera
    if cam is None:
        cam = bpy.data.objects.new('LookCam', bpy.data.cameras.new('LookCam'))
        sc.collection.objects.link(cam)
        sc.camera = cam
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = 2.1
    res = (300, 540)
    objs = list(dressed) + [ref_obj]
    bb = np.vstack([np.array([o.matrix_world @ Vector(c) for c in o.bound_box]) for o in dressed])
    c = (bb.min(0) + bb.max(0)) / 2
    neck = body.L['neck'] - 0.02
    tmp = tempfile.mkdtemp()
    hidden = {o.name: o.hide_render for o in bpy.data.objects}

    def only(keep):
        for o in bpy.data.objects:
            if o.type == 'MESH':
                o.hide_render = o not in keep
    only([ref_obj])
    bare = _render_views(cam, c, os.path.join(tmp, 'b'), res)
    only(list(dressed))
    full = _render_views(cam, c, os.path.join(tmp, 'd'), res)
    only([outfit])
    alone = _render_views(cam, c, os.path.join(tmp, 'o'), res)
    for o in bpy.data.objects:
        o.hide_render = hidden.get(o.name, o.hide_render)
    sc.render.film_transparent = False
    # the row of the neck: the camera looks level from 0.3 m above the centre, near enough to level at 6 m
    px_m = res[1] / (cam.data.ortho_scale * res[1] / max(res))   # pixels per metre (ortho scale spans the long side)
    cz = c[2]
    row = int(round(res[1] / 2 - (neck - cz) * px_m))       # image rows from the top
    gain, detail = [], []
    for B_, D_, O_ in zip(bare, full, alone):
        # load_image gives rows bottom-up: flip so row 0 is the top
        B_, D_, O_ = B_[::-1], D_[::-1], O_[::-1]
        below = np.zeros(B_.shape[:2], bool)
        below[max(row, 0):] = True
        mb = (B_[..., 3] > 0.5) & below
        md = (D_[..., 3] > 0.5) & below
        mo = (O_[..., 3] > 0.5) & below
        edge = mb & ~(np.roll(mb, 1, 0) & np.roll(mb, -1, 0) & np.roll(mb, 1, 1) & np.roll(mb, -1, 1))
        gain.append((md & ~mb).sum() / max(edge.sum(), 1) / px_m * 100)
        lum = D_[..., :3] @ np.array([0.2126, 0.7152, 0.0722])
        gx = np.abs(np.roll(lum, -1, 1) - np.roll(lum, 1, 1)) / 2
        gy = np.abs(np.roll(lum, -1, 0) - np.roll(lum, 1, 0)) / 2
        g = np.maximum(gx, gy)
        inner = mo & np.roll(mo, 2, 0) & np.roll(mo, -2, 0) & np.roll(mo, 2, 1) & np.roll(mo, -2, 1)   # not the outline
        detail.append((g[inner] > LOOK_EDGE).mean() * 100 if inner.any() else 0.0)
    relief = _relief(outfit, maps, neck)
    return {'outline_cm': round(float(np.mean(gain)), 3), 'detail_pct': round(float(np.mean(detail)), 3),
            'relief_deg': round(float(relief), 3)}


def compare(res, ref_dir, preview_path, out_path):
    """The look against a pack outfit's (its folder's dress.json and preview.png): each score's share of the
    reference's, ok when every share is at least LOOK_SHARE; a contact sheet, this hero above (a red line), the
    reference below (a green line)."""
    with open(os.path.join(ref_dir, 'dress.json'), encoding='utf-8') as fh:
        ref = json.load(fh).get('look') or {}
    mine = res['look']
    share = {k: round(mine[k] / ref[k], 3) if ref.get(k) else 1.0 for k in mine}
    out = {'reference': ref, 'reference_dir': ref_dir, 'share': share, 'limit': LOOK_SHARE,
           'ok': bool(all(v >= LOOK_SHARE for v in share.values())), 'sheet': os.path.basename(out_path)}
    a = load_image(preview_path)
    b = load_image(os.path.join(ref_dir, 'preview.png'))
    w = max(a.shape[1], b.shape[1])

    def band(colour):
        x = np.zeros((8, w, 4), np.float32)
        x[...] = list(colour) + [1.0]
        return x

    def fit(img):
        if img.shape[1] == w:
            return img
        pad_ = np.ones((img.shape[0], w - img.shape[1], 4), np.float32)
        return np.concatenate([img, pad_], 1)
    # load_image rows run bottom-up: the bottom of the array is the top of the picture
    sheet = np.concatenate([band((0.0, 0.5, 0.0)), fit(b), band((0.8, 0.0, 0.0)), fit(a)], 0)
    save_png(out_path, sheet, linear_to_srgb=True)
    return out


# ---------------------------------------------------------------------------------------------------------- main
def _main(argv):
    ap = argparse.ArgumentParser(prog='blender -b -P char_dress.py --')
    ap.add_argument('body')
    ap.add_argument('--recipe', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--stem', default='')
    ap.add_argument('--clips', nargs='*', default=[])
    ap.add_argument('--check', default='')
    ap.add_argument('--preview')
    ap.add_argument('--json')
    ap.add_argument('--reference', help='a pack outfit\'s dress folder: compare the look with it (compare.png)')
    a = ap.parse_args(argv)
    t0 = time.time()
    if not os.path.isfile(a.body):
        raise cm.InputError(f'{a.body}: no such file')
    with open(a.recipe, encoding='utf-8') as fh:
        recipe = json.load(fh)
    stem = a.stem or os.path.splitext(os.path.basename(a.body))[0] + '_Dressed'
    os.makedirs(a.out, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rec = cm.import_file(os.path.abspath(a.body))
    arms = [o for o in rec['objects'] if o.type == 'ARMATURE']
    if not arms:
        raise cm.InputError(f'{a.body}: no armature')
    arm = arms[0]
    for o in rec['objects']:
        if o.animation_data:
            o.animation_data.action = None
    meshes = [o for o in rec['objects'] if o.type == 'MESH']
    body_obj = max(meshes, key=lambda o: len(o.data.vertices))
    eyes = next((o for o in meshes if 'eye' in o.name.lower() and 'brow' not in o.name.lower()), None)
    brows = next((o for o in meshes if 'brow' in o.name.lower()), None)
    for im in bpy.data.images:      # the pack's textures sit beside its model
        f = os.path.join(os.path.dirname(os.path.abspath(a.body)), os.path.basename(im.filepath))
        if os.path.isfile(f):
            im.filepath = f
    body = Body(arm, body_obj, eyes, brows)
    atlas = Atlas(ATLAS, recipe.get('seed', 0))
    d = Dresser(body, recipe, atlas)
    B = len(body.bones)
    timings = {}

    # hair first: hats are sized around it
    hair_info = recipe.get('hair') or {}
    extra = []
    hair_tex = eye_tex = None
    eye_win = EyeWindow([o for o in (eyes, brows) if o])
    if hair_info.get('texture') and os.path.isfile(hair_info['texture']):
        hair_tex = load_image(hair_info['texture'])
    if recipe.get('eye_texture') and os.path.isfile(recipe['eye_texture']):
        eye_tex = load_image(recipe['eye_texture'])

    def amap(mat, uv):
        m = mat.lower()
        if 'eye' in m:
            return eye_win.map(uv)
        return atlas.hair_uv(uv)
    shift = np.zeros(3)
    if hair_info.get('ref') and os.path.isfile(hair_info['ref']):
        before = set(bpy.data.objects)
        r2 = cm.import_file(os.path.abspath(hair_info['ref']))
        ref_body = max([o for o in r2['objects'] if o.type == 'MESH'], key=lambda o: len(o.data.vertices))
        g = ref_body.vertex_groups['Head'].index
        pts = np.array([np.array(ref_body.matrix_world @ v.co) for v in ref_body.data.vertices
                        if any(e.group == g and e.weight > 0.5 for e in v.groups)])
        rc = np.array([(pts[:, 0].min() + pts[:, 0].max()) / 2, (pts[:, 1].min() + pts[:, 1].max()) / 2, pts[:, 2].max()])
        tc = np.array([body.head_c[0], body.head_c[1], body.top])
        shift = tc - rc
        for o in [o for o in bpy.data.objects if o not in before]:
            bpy.data.objects.remove(o, do_unlink=True)
    for key in ('file', 'beard'):
        f = hair_info.get(key)
        if not f or not os.path.isfile(f):
            continue
        before = set(bpy.data.objects)
        r3 = cm.import_file(os.path.abspath(f))
        for o in [o for o in r3['objects'] if o.type == 'MESH']:
            piece = take_mesh(o, amap, B, body.bi)
            piece.V = piece.V + shift
            piece.name = 'hair_' + key
            d.pieces.append(piece)
        for o in [o for o in bpy.data.objects if o not in before]:
            bpy.data.objects.remove(o, do_unlink=True)
    for o in (eyes, brows):
        if o:
            extra.append(take_mesh(o, amap, B, body.bi))
    timings['load'] = round(time.time() - t0, 2)

    t = time.time()
    build_parts(d, recipe)
    timings['parts'] = round(time.time() - t, 2)
    if os.environ.get('FORGE_DRESS_DEBUG'):
        for x in [s_['piece'] for s_ in d.shells] + d.pieces:
            print(f'  piece {x.name}: {len(x.V)} verts, z {x.V[:, 2].min():.3f}..{x.V[:, 2].max():.3f}')
    t = time.time()
    keep = hide(d)
    for p in extra:
        p.alive = [True] * len(p.faces)
    # layers: 0 body; each shell its order + 1; bands and solids above every shell
    top = max([s['order'] for s in d.shells], default=0) + 2
    for s in d.shells:
        s['piece'].layer = s['order'] + 1
    for p in d.pieces + extra:
        p.layer = top
    mat = bpy.data.materials.new('Outfit')
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    atlas_path = os.path.join(a.out, f'{stem}_Outfit.png')
    ms_path = os.path.join(a.out, f'{stem}_Outfit_MS.png')
    # props before painting: their swatches go in the atlas too
    props = []
    for pr in recipe.get('props', []):
        name = pr.get('name') or pr['kind'].title()
        path = os.path.join(a.out, f'{stem}_{name}.fbx')
        props.append((pr, path))
    prop_tris = {}
    for pr, path in props:
        prop_tris[path] = build_prop(pr['kind'], pr, atlas, path, mat)
    rgba, ms, nm = paint(d, atlas, hair_tex, hair_info.get('color', '#3a2a1c'), eye_tex, eye_win, ATLAS)
    save_png(atlas_path, rgba, linear_to_srgb=True)
    save_png(ms_path, ms)
    save_png(os.path.join(a.out, f'{stem}_Outfit_N.png'), nm)
    img = bpy.data.images.load(atlas_path)
    tex.image = img
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.6
    # the second material: the outfit pack's texture, restyled (only when the outfit has a pack's parts)
    gmat = None
    if any(s_.get('garment') for s_ in d.shells):
        grgba, gnm, gms = garment_maps(d, recipe.get('garment_textures', {}), ATLAS)
        g_path = os.path.join(a.out, f'{stem}_Garment.png')
        save_png(g_path, grgba, linear_to_srgb=True)
        save_png(os.path.join(a.out, f'{stem}_Garment_N.png'), gnm)
        save_png(os.path.join(a.out, f'{stem}_Garment_MS.png'), gms)
        gmat = bpy.data.materials.new('Garment')
        gnt = gmat.node_tree
        gbsdf = next(n for n in gnt.nodes if n.type == 'BSDF_PRINCIPLED')
        gtex = gnt.nodes.new('ShaderNodeTexImage')
        gtex.image = bpy.data.images.load(g_path)
        gnt.links.new(gtex.outputs['Color'], gbsdf.inputs['Base Color'])
        gbsdf.inputs['Roughness'].default_value = 0.7
    timings['paint'] = round(time.time() - t, 2)

    t = time.time()
    all_body_area = body_area(body, np.ones(body.F, bool))
    kept_area = body_area(body, keep)
    ref_obj = body_obj.copy()      # the whole body, for the check: posed beside the layers grown from it
    ref_obj.data = body_obj.data.copy()
    ref_obj.name = 'BodyRef'
    bpy.context.scene.collection.objects.link(ref_obj)
    ref_obj.hide_render = True
    cut_body(body_obj, keep)
    outfit = make_outfit_object(d, extra, arm, body_obj, mat, gmat)
    for o in (eyes, brows):
        if o:
            bpy.data.objects.remove(o, do_unlink=True)
    body_obj.name = 'Body'
    timings['meshes'] = round(time.time() - t, 2)

    fbx = os.path.join(a.out, f'{stem}.fbx')
    # the file gets triangles: Unity triangulates a bent quad itself and discarded one it found self-intersecting
    # (#26, gate C32a). The checks below keep the quads (gate C28 pairs vertices with faces as it always did)
    quads = outfit.data
    tris_me = quads.copy()
    bm = bmesh.new()
    bm.from_mesh(tris_me)
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method='SHORT_EDGE', ngon_method='BEAUTY')
    bm.to_mesh(tris_me)
    bm.free()
    outfit.data = tris_me
    bpy.context.view_layer.update()
    for o in bpy.data.objects:
        o.select_set(o in (arm, body_obj, outfit))
    bpy.context.view_layer.objects.active = arm
    with cm.silence():
        bpy.ops.export_scene.fbx(
            filepath=fbx, use_selection=True, object_types={'ARMATURE', 'MESH'}, apply_unit_scale=True,
            apply_scale_options='FBX_SCALE_UNITS', axis_forward='-Z', axis_up='Y', bake_space_transform=False,
            use_mesh_modifiers=False, mesh_smooth_type='FACE', add_leaf_bones=False, use_armature_deform_only=False,
            armature_nodetype='NULL', primary_bone_axis='Y', secondary_bone_axis='X', bake_anim=False, path_mode='STRIP',
            use_custom_props=False)
    tris = {o.name: sum(len(p.vertices) - 2 for p in o.data.polygons) for o in (body_obj, outfit)}
    outfit.data = quads
    bpy.data.meshes.remove(tris_me)
    res = {'file': a.body, 'out': fbx, 'atlas': atlas_path, 'atlas_ms': ms_path, 'stem': stem,
           'garment': bool(gmat), 'garments': [s_['name'] for s_ in d.shells if s_.get('garment')],
           'parts': d.parts, 'theme': recipe.get('theme', ''), 'tris': tris, 'tris_total': sum(tris.values()),
           'materials': [s.material.name for o in (body_obj, outfit) for s in o.material_slots if s.material],
           'skin_left': round(kept_area / max(all_body_area, 1e-9), 4),
           'props': [{'kind': pr['kind'], 'name': pr.get('name') or pr['kind'].title(), 'file': path,
                      'hand': pr.get('hand', 'right'), 'tris': prop_tris[path]} for pr, path in props],
           'notes': d.notes, 'timings': timings, 'blender': bpy.app.version_string}
    if a.preview:
        t = time.time()
        preview(arm, [body_obj, outfit], a.preview)
        timings['preview'] = round(time.time() - t, 2)
        t = time.time()
        judged = without_parts(outfit, ('hair',))
        res['see'] = see_through([body_obj, judged], [ref_obj], os.path.join(a.out, 'seethrough.png'))
        bpy.data.objects.remove(judged, do_unlink=True)
        timings['see'] = round(time.time() - t, 2)
        t = time.time()
        maps = {0: load_image(os.path.join(a.out, f'{stem}_Outfit_N.png'))}
        if gmat is not None:
            maps[1] = load_image(os.path.join(a.out, f'{stem}_Garment_N.png'))
        res['look'] = look(body, ref_obj, [body_obj, outfit], outfit, maps)
        if a.reference:
            res['compare'] = compare(res, a.reference, a.preview, os.path.join(a.out, 'compare.png'))
        timings['look'] = round(time.time() - t, 2)
    if a.clips:
        t = time.time()
        names = [x for x in a.check.split(',') if x] if a.check else []
        ref_obj.hide_render = False
        res['poke'] = poke_check(arm, body_obj, outfit, [os.path.abspath(f) for f in a.clips], names, ref_obj=ref_obj)
        timings['check'] = round(time.time() - t, 2)
        worst = max(res['poke']['worst_cm'].values(), default=0.0)
        res['poke']['worst'] = round(float(worst), 2)
        res['poke']['ok'] = bool(res['poke']['body_worst'] <= POKE_LIMIT_CM)
    res['seconds'] = round(time.time() - t0, 2)
    print(f'{os.path.basename(a.body)} -> {os.path.basename(fbx)}: {", ".join(d.parts)}; {res["tris_total"]} triangles '
          f'({tris}); skin left {res["skin_left"] * 100:.0f} %; {len(props)} prop(s); {res["seconds"]:.1f} s')
    if 'see' in res:
        print(f'  see-through: largest hole {res["see"]["largest"]} px ({res["see"]["largest_view"]}), {res["see"]["pixels"]} '
              f'pixels ({res["see"]["views"]}; {res["see"]["raw"]} with the outline\'s one-pixel lines); one-sided it would be '
              f'{res["see"]["largest_one_sided"]} px ({res["see"]["largest_one_sided_view"]}); sheet {res["see"]["sheet"]}')
    if 'look' in res:
        print(f'  look: {res["look"]}' + (f'; share of the reference {res["compare"]["share"]}' if 'compare' in res else ''))
    if 'poke' in res:
        print(f'  poke-through: worst {res["poke"]["worst"]:.2f} cm ({res["poke"]["worst_cm"]}) over '
              f'{len(res["poke"]["clips"])} clips; limit {POKE_LIMIT_CM} cm; worst pairs {res["poke"]["pairs_cm"]}')
    for n in d.notes:
        print(f'  note: {n}')
    if a.json:
        cm.write_json(a.json, res)


def body_area(body, mask):
    total = 0.0
    for fi in np.nonzero(mask)[0]:
        f = body.faces[fi]
        P = body.V[list(f)]
        for k in range(1, len(f) - 1):
            total += 0.5 * np.linalg.norm(np.cross(P[k] - P[0], P[k + 1] - P[0]))
    return total


if __name__ == '__main__':
    cm.run_main(_main)
