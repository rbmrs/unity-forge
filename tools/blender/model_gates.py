"""forge-models: numeric gates on an exported asset, read back from its FBX and PNGs as Unity will get them.

    blender -b --factory-startup --python model_gates.py -- [--class C] [--mode M] [--platform P] [--game <dir>]
            [--json out.json] <asset.model.json | material.json> [...]
    blender -b --factory-startup --python model_gates.py -- --measure [--px N] <file.fbx|.glb|.gltf|.obj|.blend> [...]

Each gate prints its value, its limit and PASS, WARN or FAIL. FAIL is a fact about the files (budget, pivot, UVs,
round trip). WARN is a heuristic or something a download cannot change without a rebake: read it, decide, say why.
Never loosen a limit to pass: fix the asset. Gate numbers follow skills/forge-models/references/gates.md.
"""
import math, os, sys
sys.dont_write_bytecode = True       # no __pycache__ in the kit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, bmesh
import numpy as np
from mathutils import Vector, kdtree
import model_kit as kit
import model_parts as parts

RASTER = 1024
PASS, WARN, FAIL, INFO = 'PASS', 'WARN', 'FAIL', 'INFO'


class Report:
    def __init__(self, name):
        self.name = name
        self.rows = []

    def add(self, gate, title, status, value, limit='', note=''):
        self.rows.append({'gate': gate, 'title': title, 'status': status, 'value': value, 'limit': limit, 'note': note})

    def check(self, gate, title, ok, value, limit='', note='', soft=False):
        self.add(gate, title, PASS if ok else (WARN if soft else FAIL), value, limit, note)

    @property
    def failed(self):
        return [r for r in self.rows if r['status'] == FAIL]

    def show(self):
        print(f'\n{self.name}')
        for r in self.rows:
            print(f"  {r['gate']:<4} {r['title']:<22} {r['status']:<5} {str(r['value']):<34} {str(r['limit']):<26} {r['note']}")
        n = {s: sum(1 for r in self.rows if r['status'] == s) for s in (PASS, WARN, FAIL)}
        print(f"  => {'FAIL' if n[FAIL] else 'PASS'}  ({n[PASS]} pass, {n[WARN]} warn, {n[FAIL]} fail)", flush=True)


def fmt(v, d=3):
    return 'x'.join(f'{x:.{d}f}' for x in v)


def topology(obj):
    """Counts on the welded mesh: edges with more than two faces, open borders, loose verts, zero-area faces, verts
    within 0.1 mm of another in the same shell, flipped neighbours, signed volume."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    multi = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    border = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    loose = sum(1 for v in bm.verts if not v.link_faces) + sum(1 for e in bm.edges if not e.link_faces)
    zero = sum(1 for f in bm.faces if f.calc_area() < 1e-9)
    flipped = sum(1 for e in bm.edges if len(e.link_faces) == 2 and not e.is_contiguous)
    parent = list(range(len(bm.verts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for e in bm.edges:
        a, b = find(e.verts[0].index), find(e.verts[1].index)
        if a != b:
            parent[b] = a
    tree = kdtree.KDTree(len(bm.verts))
    for v in bm.verts:
        tree.insert(v.co, v.index)
    tree.balance()
    doubles = 0
    for v in bm.verts:
        for _, j, _ in tree.find_range(v.co, 1e-4):
            if j > v.index and find(j) == find(v.index):
                doubles += 1
    volume = bm.calc_volume(signed=True) if border == 0 and multi == 0 else None
    shells = len({find(i) for i in range(len(bm.verts))})
    # hard edges the chamfer missed: sharper than 60 degrees between two faces of more than 4 cm2 each
    hard = razor = 0
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        ang = e.calc_face_angle(0.0)
        if ang > math.radians(30) and e.is_convex:      # a crease takes no highlight: only convex edges need a chamfer
            hard += 1
            if ang > math.radians(60) and all(f.calc_area() > 4e-4 for f in e.link_faces):
                razor += 1
    bm.free()
    return {'multi': multi, 'border': border, 'loose': loose, 'zero': zero, 'flipped': flipped, 'doubles': doubles,
            'volume': volume, 'shells': shells, 'hard': hard, 'razor': razor}


def normal_deviation(obj):
    """Largest angle (degrees) between a corner's shading normal and its face normal, on faces over 1% of the area."""
    me = obj.data
    n = len(me.polygons)
    area = np.empty(n, np.float32)
    me.polygons.foreach_get('area', area)
    fn = np.empty(n * 3, np.float32)
    me.polygons.foreach_get('normal', fn)
    fn = fn.reshape(-1, 3)
    cn = np.empty(len(me.loops) * 3, np.float32)
    me.corner_normals.foreach_get('vector', cn)
    cn = cn.reshape(-1, 3)
    start = np.empty(n, np.int32)
    total = np.empty(n, np.int32)
    me.polygons.foreach_get('loop_start', start)
    me.polygons.foreach_get('loop_total', total)
    # coplanar triangles of one flat face count together
    big = np.where(area > 0.01 * area.sum())[0]
    worst = 0.0
    for i in big:
        d = cn[start[i]:start[i] + total[i]] @ fn[i]
        worst = max(worst, float(np.degrees(np.arccos(np.clip(d.min(), -1, 1)))))
    return worst


silhouette_iou = kit.silhouette_iou


def cutout_alphas(obj, materials):
    """{slot index: (alpha mip pyramid, cutoff)} for the object's alpha-clip slots (cutout leaves, grilles). Each level
    is the one before box-filtered 2 x 2, as mipmaps are."""
    out = {}
    for i, m in enumerate(obj.data.materials):
        found = materials.get(m.name) if m else None
        if found and found[0].get('alpha_clip') and found[0].get('base_map'):
            img = kit.load_image(os.path.join(found[1], found[0]['base_map']))
            if img.shape[2] >= 4:
                pyr = [img[..., 3].astype(np.float32)]
                while min(pyr[-1].shape) > 1:
                    a = pyr[-1]
                    h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
                    pyr.append(a[:h, :w].reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3)))
                out[i] = (pyr, float(found[0].get('cutoff', 0.5)))
    return out


def outline(obj, axes, lo, span, px, alphas):
    """The filled outline of a mesh seen along one axis, as rendered at `px` pixels: a cutout triangle counts only
    where its texture's alpha, box-filtered to the size the triangle has on screen (the mip a GPU would pick), passes
    the cutoff. A distant leaf card is a blob, not its leaves."""
    co, uv, mi, _ = kit.mesh_arrays(obj.data)
    p2 = (co[..., list(axes)] - lo[list(axes)]) / span
    cut = np.array([m in alphas for m in mi]) if alphas and uv is not None else np.zeros(len(co), bool)
    mask = kit.raster_uv(p2[~cut], px)[0] > 0 if (~cut).any() else np.zeros((px, px), bool)
    for t in np.where(cut)[0]:
        count, at, _ = kit.raster_uv(p2[t:t + 1], px, attr=uv[t:t + 1])
        hit = count > 0
        if not hit.any():
            continue
        pyr, cutoff = alphas[mi[t]]
        h0, w0 = pyr[0].shape
        uv_area = abs(float(kit.uv_area(uv[t:t + 1])[0])) * h0 * w0          # texels
        tpp = math.sqrt(uv_area / max(int(hit.sum()), 1))                     # texels per screen pixel
        alpha = pyr[min(len(pyr) - 1, max(0, int(math.floor(math.log2(max(tpp, 1.0))))))]
        h, w = alpha.shape
        u = at[hit]
        x = np.clip((u[:, 0] % 1.0 * w).astype(int), 0, w - 1)
        y = np.clip((u[:, 1] % 1.0 * h).astype(int), 0, h - 1)
        sub = np.zeros_like(hit)
        sub[hit] = alpha[y, x] >= cutoff
        mask |= sub
    return mask


def silhouette_iou_cut(a, b, px, materials, band=0):
    """silhouette_iou with cutout materials drawn by their alpha (what a player sees of a leaf card). band > 0 returns
    (plain IoU, band IoU), each the worst of the three views: see band_iou."""
    al, bl = cutout_alphas(a, materials), cutout_alphas(b, materials)
    if not al and not bl and not band:
        return silhouette_iou(a, b, px)
    ca, cb = kit.mesh_arrays(a.data)[0].reshape(-1, 3), kit.mesh_arrays(b.data)[0].reshape(-1, 3)
    lo = np.minimum(ca.min(0), cb.min(0))
    hi = np.maximum(ca.max(0), cb.max(0))
    span = float(max(hi - lo)) or 1.0
    worst = worst_band = 1.0
    for axes in ((0, 2), (1, 2), (0, 1)):
        ma, mb = outline(a, axes, lo, span, px, al), outline(b, axes, lo, span, px, bl)
        union = (ma | mb).sum()
        if union:
            worst = min(worst, float((ma & mb).sum()) / float(union))
            if band:
                worst_band = min(worst_band, band_iou(ma, mb, band))
    return (worst, worst_band) if band else worst


def grow(mask, r=1):
    """mask grown by r pixels along rows and columns (each step adds the 4 neighbours: within r px, city-block)."""
    m = mask.copy()
    for _ in range(r):
        g = m.copy()
        g[1:] |= m[:-1]
        g[:-1] |= m[1:]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        m = g
    return m


def band_iou(ma, mb, r=1):
    """IoU where a pixel in one outline only is no mismatch when the other outline is within r px of it (a 1-px edge
    shift, which a player cannot see on a few-pixel leaf). A missing or moved leaf still counts in full."""
    union = int((ma | mb).sum())
    if not union:
        return 1.0
    miss = (ma & ~grow(mb, r)) | (mb & ~grow(ma, r))
    return 1.0 - float(miss.sum()) / float(union)


FOLIAGE_SHARE = 0.5      # cutouts at least this share of LOD0's surface: foliage
FAR_SCREEN = 0.1         # a level the LOD Group shows only below this screen height is a far level (<= 108 px)
FAR_BAND_PX = 1          # G21's visibility band on such a level of foliage


def cutout_share(obj, materials):
    """Share of a mesh's surface drawn by cutout materials (leaf cards are most of a plant, a grille a part of a lamp)."""
    alphas = cutout_alphas(obj, materials)
    if not alphas:
        return 0.0
    co, _, mi, _ = kit.mesh_arrays(obj.data)
    area = kit.tri_area(co)
    return float(area[np.isin(mi, list(alphas))].sum() / max(float(area.sum()), 1e-12))


def g21_rows(R, lod0, lv, i, last, screen, materials, note=''):
    """G21 for LOD i, shown below `screen` of the screen height. The farthest level of foliage, shown at most
    FAR_SCREEN, passes on the band IoU (FAR_BAND_PX); its plain IoU is reported next to it. All else: plain IoU."""
    px = int(min(512, max(48, screen * 1080)))
    far = i == last and screen <= FAR_SCREEN + 1e-6 and cutout_share(lod0, materials) >= FOLIAGE_SHARE
    if not far:
        iou = silhouette_iou_cut(lod0, lv, px, materials)
        R.check('G21', f'LOD{i} silhouette', iou >= 0.92, f'IoU {iou:.3f} at {px} px', '>= 0.92', note)
        return
    iou, tol = silhouette_iou_cut(lod0, lv, px, materials, band=FAR_BAND_PX)
    R.check('G21', f'LOD{i} silhouette', tol >= 0.92, f'band IoU {tol:.3f} at {px} px', '>= 0.92',
            f'far foliage: a {FAR_BAND_PX}-px edge shift is no mismatch')
    R.add('G21', f'LOD{i} silhouette plain', INFO, f'IoU {iou:.3f} at {px} px', '', 'information')


def texture_checks(R, mside, folder, cls, platform, mode, cover=None):
    """G14 and G15 on one material's PNG set; returns the base map array (or None)."""
    name = mside['name']
    cap = kit.TEXTURE_PX[cls][1 if platform == 'mobile' else 0]
    alb = mask = None
    for key in ('base_map', 'normal_map', 'mask_map', 'emission_map'):
        f = mside.get(key)
        if not f:
            continue
        path = os.path.join(folder, f)
        if not os.path.isfile(path):
            R.add('G14', f'texture {key}', FAIL, 'missing', f, name)
            continue
        img = kit.load_image(path)
        h, w = img.shape[:2]
        size = mside.get('max_px_mobile' if platform == 'mobile' else 'max_px_pc', max(w, h))
        R.check('G14', f'texture {key}', kit.is_pow2(w) and kit.is_pow2(h) and min(size, max(w, h)) <= cap,
                f'{w}x{h} (imports at {min(size, max(w, h))})', f'power of two, <= {cap}', name)
        if key == 'base_map':
            alb = img
        elif key == 'mask_map':
            mask = img
        elif key == 'normal_map':
            mean = img[..., :3].reshape(-1, 3).mean(0)
            R.check('G14', 'normal map tangent', abs(mean[0] - 0.5) < 0.06 and abs(mean[1] - 0.5) < 0.06 and mean[2] > 0.7,
                    f'mean {mean[0]:.2f} {mean[1]:.2f} {mean[2]:.2f}', '0.5 0.5 >0.7 (OpenGL, +Y)', name)
    if alb is not None and mside.get('kind') != 'palette':
        lum = kit.luma(alb[..., :3]) * 255.0
        sel = np.ones(lum.shape, bool) if cover is None or cover.shape != lum.shape else cover
        if mside.get('alpha_clip') and alb.shape[-1] == 4:     # texels a cutout's alpha hides are never seen
            sel = sel & (alb[..., 3] >= mside.get('cutoff', 0.5))
        metal = (mask[..., 0] > 0.5) if mask is not None and mask.shape[:2] == lum.shape else np.zeros(lum.shape, bool)
        non = sel & ~metal
        soft = mode != 'realistic'
        if non.any():
            share = float(((lum >= 30) & (lum <= 240))[non].mean())
            # the source's share outside, before normalise fitted it (only a scan at most 5 % outside is fitted)
            src = mside.get('albedo_outside')
            was = '' if src is None else f" (source {src * 100:.1f}% outside{', fitted' if mside.get('albedo_fitted') else ''})"
            R.check('G15', 'albedo range', share >= 0.98, f'{share * 100:.1f}% in 30-240 sRGB{was}', '>= 98%',
                    name + (' (a style palette may sit outside the physical range)' if soft and share < 0.98 else ''), soft=soft)
        if (sel & metal).sum() > 0.01 * sel.sum():
            share = float((lum >= 180)[sel & metal].mean())
            R.check('G15', 'metal albedo', share >= 0.98, f'{share * 100:.1f}% >= 180 sRGB', '>= 98%', name, soft=True)
        if mask is not None and mask.shape[:2] == lum.shape and non.any():
            # a surface is metal or it is not: a scan's metallic map held at, say, 0.28 greys the albedo out in URP
            mid = (mask[..., 0] > 0.1) & (mask[..., 0] < 0.9)
            share = float(mid[non].mean())
            R.check('G15', 'metallic 0 or 1', share <= 0.25, f'{share * 100:.0f}% of non-metal texels at 0.1-0.9 '
                    f'(median {float(np.median(mask[..., 0][non])):.2f})', '<= 25%', name, soft=True)
    return alb


STYLE_DE = {'stylised': (6.0, 10.0), 'realistic': (15.0, 25.0)}     # median CIEDE2000 to the palette: WARN, FAIL above
_refs = {}


def built_refs(game):
    """style_stats of the game's built unique materials (what the kit's own assets look like): the measure a
    download's grain and contrast are held to."""
    if not game:
        return []
    if game not in _refs:
        out = []
        root = os.path.join(game, *kit.MODELS_DIR.split('/'))
        for d, _, files in os.walk(root):
            for f in files:
                if not f.endswith('.model.json'):
                    continue
                try:
                    side = kit.read_json(os.path.join(d, f))
                except (OSError, ValueError):
                    continue
                if (side.get('origin') or {}).get('type') != 'built':
                    continue
                for m in side.get('materials', []):
                    path = kit.find_material(d, m['slot'])
                    ms = kit.read_json(path) if path else {}
                    if ms.get('kind') != 'unique' or not ms.get('base_map'):
                        continue
                    st = ms.get('style_stats') or kit.albedo_stats(kit.load_image(os.path.join(os.path.dirname(path), ms['base_map'])))
                    out.append(st)
        _refs[game] = out
    return _refs[game]


def style_measured(R, alb, cover, name, a, mode, download=True):
    """G23: the albedo measured against the style, not only its stamp. Palette distance (median CIEDE2000 of the used
    texels to their nearest palette colour); for a download, grain and contrast against the game's built assets."""
    game = a.get('game')
    style = kit.load_style(game) if game else None
    pal = (style or {}).get('palette') or []
    st = kit.albedo_stats(alb, pal, cover)
    if not pal:
        R.add('G23', 'style: palette distance', INFO, 'no palette', '', name)
    else:
        warn, fail = STYLE_DE[mode]
        v = st['de_median']
        status = PASS if v <= warn else (WARN if v <= fail or mode == 'realistic' else FAIL)
        R.add('G23', 'style: palette distance', status, f"median dE00 {v:.1f} (p90 {st['de_p90']:.1f})",
              f'<= {warn:g}' + (f', FAIL > {fail:g}' if mode == 'stylised' else ' (WARN only)'), name)
    refs = built_refs(game)
    if mode != 'stylised' or not download:
        R.add('G23', 'style: grain, contrast', INFO, f"{st['detail']:.2f}, {st['contrast']:.1f} L*", '',
              name + (' (realistic keeps the source)' if mode != 'stylised' else ' (built: the reference)'))
        return st
    if refs:
        grain = max(0.6, 1.5 * float(np.median([r['detail'] for r in refs])))
        flat = 1.25 * max(r['contrast'] for r in refs)
        src = f'{len(refs)} built'
    else:
        grain, flat, src = 0.8, None, 'no built asset'
    R.check('G23', 'style: grain', st['detail'] <= grain, f"{st['detail']:.2f} L* at {kit.STATS_PX} px", f'<= {grain:.2f} ({src})', name)
    if flat:
        R.check('G23', 'style: contrast', st['contrast'] <= flat, f"{st['contrast']:.1f} L* sd", f'<= {flat:.1f} ({src})', name, soft=True)
    return st


def gate_material(path, a):
    """A texture set on its own (a tiling surface): G14, G15, style."""
    mside = kit.read_json(path)
    R = Report(f"{mside['name']}  (material, {mside.get('kind', '')})")
    cls = a.get('class') or 'modular'
    mode = a.get('mode') or (kit.load_style(a['game'])['mode'] if a.get('game') else 'realistic')
    alb = texture_checks(R, mside, os.path.dirname(os.path.abspath(path)), cls, a.get('platform') or 'pc', mode)
    if alb is not None and mside.get('kind') not in ('palette', 'sky'):
        style_measured(R, alb, None, mside['name'], a, mode, (mside.get('origin') or {}).get('type') == 'download')
    style_gate(R, mside.get('style_hash'), a)
    return R


def style_gate(R, stamp, a, what=''):
    if a.get('game'):
        now = kit.style_hash(kit.load_style(a['game']))
        R.check('G22', 'style stamp', stamp == now, stamp or 'none', now,
                '' if stamp == now else (what or 'made under another Docs/ModelStyle.json') + ': run models.py restyle')


def surface_gates(R, lod0, found_materials, side, cls, mode, platform, built, a, label=''):
    """G9 to G16 and G23 on one mesh and the material sidecars of its slots (UVs, textures, style)."""
    A = {'materials': found_materials}
    slots = [m.name if m else '' for m in lod0.data.materials]
    co, uv, mi, pi = kit.mesh_arrays(lod0.data)
    R.check('G9', 'UV0', uv is not None, 'present' if uv is not None else 'none', 'present')
    lm = len(lod0.data.uv_layers) >= 2 or side.get('lightmap_uv') == 'generate' or not side.get('static', True)
    R.check('G9', 'lightmap UVs', lm, 'UV1' if len(lod0.data.uv_layers) >= 2 else side.get('lightmap_uv', 'none'), 'UV1 or generated on import')
    target = kit.texel_density(kit.load_style(a.get('game')), platform) if a.get('game') else (side.get('texel_density_target') or 512.0) * (0.5 if platform == 'mobile' and side.get('platform') != 'mobile' else 1.0)
    if uv is not None:
        islands = kit.uv_islands(lod0.data)
        area = kit.tri_area(co)
        ua = kit.uv_area(uv)
        for si, slot in enumerate(slots):
            found = A['materials'].get(slot)
            if not found:
                continue
            mside, mfolder = found
            kind = mside.get('kind', 'unique')
            sel = mi == si
            if not sel.any():   # a material slot no face uses: nothing to measure
                R.add('G9', 'UVs', INFO, 'unused slot', '', f'{slot}: no face uses this material')
                continue
            cover = None
            if kind == 'palette':
                R.add('G10', 'UVs', INFO, 'palette', '', f'{slot}: corners sit on swatches; overlap, stretch and density do not apply')
            else:
                zero = int(((ua < 1e-12) & (area > 1e-8) & sel).sum())
                R.check('G9', 'zero-area UV faces', zero == 0, zero, '0', slot, soft=not built)
                ok = sel & (area > 1e-10) & (ua > 1e-12)
                if kind == 'unique':
                    count, _, idimg = kit.raster_uv(uv[sel], RASTER, ids=islands[pi[sel]])
                    cover = count > 0
                    over = float((count > 1).sum()) / max(int(cover.sum()), 1)
                    R.check('G10', 'UV overlap', over <= 0.005, f'{over * 100:.2f}% of covered texels', '<= 0.5%', slot, soft=not built)
                    inside = float(uv[sel].min()) >= -1e-4 and float(uv[sel].max()) <= 1 + 1e-4
                    R.check('G11', 'UVs inside 0..1', inside, f'{float(uv[sel].min()):.3f}..{float(uv[sel].max()):.3f}', '0..1', slot, soft=not built)
                    clash = np.zeros(idimg.shape, bool)
                    for dy in range(-3, 4):
                        for dx in range(-3, 4):
                            if (dx or dy) and dx * dx + dy * dy <= 9:
                                other = np.roll(idimg, (dy, dx), (0, 1))
                                clash |= (idimg >= 0) & (other >= 0) & (idimg != other)
                    R.check('G11', 'island padding', int(clash.sum()) == 0, f'{int(clash.sum())} texels closer than 4 px', '0 at 1024 px', slot, soft=not built)
                if ok.any():
                    ratio = ua[ok] / area[ok]
                    order = np.argsort(ratio)
                    cum = np.cumsum(area[ok][order])
                    med = ratio[order][np.searchsorted(cum, cum[-1] / 2)]
                    good = float(area[ok][(ratio >= med * 0.5) & (ratio <= med * 2)].sum() / area[ok].sum())
                    R.check('G12', 'UV stretch', good >= 0.95, f'{good * 100:.1f}% of area within 0.5-2x median', '>= 95%', slot, soft=not built)
                    px = mside.get('size_px') or 1024
                    tile = mside.get('tiling', [1, 1])[0] if kind != 'unique' else 1.0
                    imp = min(px, mside.get('max_px_mobile' if platform == 'mobile' else 'max_px_pc', px))
                    td = imp * tile * math.sqrt(float(med))
                    cap = kit.TEXTURE_PX[cls][1 if platform == 'mobile' else 0]
                    lo_k, hi_k = (0.7, 2.0 if cls == 'hero_prop' else 1.42) if kind == 'unique' else (0.8, 1.25)
                    r = td / target
                    capped = r < lo_k and imp >= cap
                    floor = r > hi_k and imp <= 128
                    R.check('G13', 'texel density', lo_k <= r <= hi_k or capped or floor, f'{td:.0f} px/m ({r:.2f}x)',
                            f'{lo_k}-{hi_k}x of {target:.0f}', slot + (' (at the class texture cap)' if capped else ''), soft=not built)
                    if kind == 'unique':
                        tds = []
                        for isl in np.unique(islands[pi[ok]]):
                            k = ok & (islands[pi] == isl)
                            if area[k].sum() > 0.002 * area[ok].sum():
                                tds.append(math.sqrt(float(ua[k].sum() / area[k].sum())))
                        cv = float(np.std(tds) / np.mean(tds)) if len(tds) > 1 else 0.0
                        R.check('G13', 'density spread', cv <= 0.15, f'CV {cv:.2f} over {len(tds)} islands', '<= 0.15', slot, soft=not built)
            alb = texture_checks(R, mside, mfolder, cls, platform, mode, cover if cover is not None and mside.get('size_px') == RASTER else None)
            # G16 baked light: up-facing against down-facing albedo of the scan as it came (normalise measured it
            # before the restyle, whose height gradient lightens tops on purpose); older sidecars: the file
            if not built and alb is not None and kind == 'unique' and uv is not None:
                ratio, what = mside.get('source_light'), 'source'
                if ratio is None and 'source_light' not in mside:
                    ratio, what = kit.up_down_light(alb, co, uv, sel), 'file'
                if ratio is not None:
                    R.check('G16', 'baked light in albedo', ratio <= 1.3, f'up/down luminance {ratio:.2f} ({what})', '<= 1.3', slot, soft=True)
                else:
                    R.add('G16', 'baked light in albedo', INFO, 'n/a', '', 'too little up- or down-facing area to compare')
            if alb is not None and kind != 'palette':
                scover = None
                if kind == 'unique':
                    suv = uv[sel] % 1.0 if float(uv[sel].max()) > 1.001 or float(uv[sel].min()) < -0.001 else uv[sel]
                    scover = kit.raster_uv(suv, kit.STATS_PX)[0] > 0
                style_measured(R, alb, scover, slot, a, mode, not built or (mside.get('origin') or {}).get('type') == 'download')
            if a.get('game') and mside.get('style_hash') != kit.style_hash(kit.load_style(a['game'])):
                style_gate(R, mside.get('style_hash'), a, f'{slot}: material made under another profile')



def gate_asset(sidecar, a):
    kit.reset()
    A = kit.load_asset(sidecar)
    side, folder = A['side'], A['folder']
    cls = a.get('class') or side['class']
    mode = a.get('mode') or side['mode']
    platform = a.get('platform') or side['platform']
    built = side.get('origin', {}).get('type') == 'built'
    R = Report(f"{side['kit']}/{side['name']}  ({cls}, {mode}, {platform}, {'built' if built else 'download'})")
    lods, cols = A['lods'], A['colliders']
    if any(o is None for o in lods + cols) or not lods:
        R.add('G19', 'objects in the FBX', FAIL, sorted(A['objects']), [l['object'] for l in side['lods']], 'names differ from the sidecar')
        return R
    lod0 = lods[0]
    m0 = kit.measure(lod0)
    lo, hi = kit.bounds(lod0)
    dims = [hi[i] - lo[i] for i in range(3)]

    # G1 transforms
    worst = 0.0
    for o in A['objects'].values():
        worst = max(worst, max(abs(x) for x in o.location), max(abs(x) for x in o.rotation_euler), max(abs(x - 1) for x in o.scale))
    R.check('G1', 'transforms applied', worst < 1e-4, f'{worst:.5f}', 'loc 0, rot 0, scale 1')

    # G2 pivot
    pivot = side.get('pivot', 'base')
    cx, cy = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2
    if pivot == 'base':
        off = max(abs(lo.z), abs(cx), abs(cy))
    elif pivot == 'top':
        off = max(abs(hi.z), abs(cx), abs(cy))
    elif pivot == 'corner':
        off = max(abs(lo.x), abs(lo.y), abs(lo.z))
    else:
        off = None
    if off is None:
        R.add('G2', 'pivot', INFO, 'keep', '', 'left where the script put it')
    else:
        R.check('G2', f'pivot ({pivot})', off <= 0.001, f'{off * 1000:.2f} mm off', '<= 1 mm')

    # G3 size
    smin, smax = kit.SIZE_M[cls]
    R.check('G3', 'real-world size', smin <= max(dims) <= smax, f'{fmt(dims)} m', f'longest {smin}-{smax} m ({cls})')
    want = side.get('size_m') or []
    if want:
        tol = 0.001 if built and cls == 'modular' else max(0.002, (0.005 if built else 0.02) * max(want))
        err = max(abs(d - w) for d, w in zip(sorted(dims), sorted(want)))
        R.check('G3', 'size as specified', err <= tol, f'{err * 1000:.1f} mm off {fmt(want)}', f'<= {tol * 1000:.1f} mm')
    grid = side.get('grid') or 0
    if cls == 'modular' and grid and not side.get('backdrop'):
        on = sum(1 for d in dims if abs(d / grid - round(d / grid)) * grid <= 0.001 and round(d / grid) >= 1)
        R.check('G3', 'on the grid', on >= 2, f'{on} of 3 dims multiples of {grid} m', '>= 2')

    # G4 budget, G5 LODs
    backdrop = bool(side.get('backdrop'))           # a far silhouette past the walls: no LODs, a hero's budget
    budget = kit.tri_budget('hero_prop' if backdrop else cls, mode, platform)
    R.check('G4', 'triangles LOD0', m0['tris'] <= budget, m0['tris'], f'<= {budget}')
    tris = [kit.tri_count(o) for o in lods]
    need = kit.LOD_LEVELS[cls] if tris[0] >= kit.LOD_MIN_TRIS and not backdrop else 0
    R.check('G5', 'LOD levels', len(lods) - 1 >= need, f'{len(lods) - 1} reduced ({"/".join(map(str, tris))})',
            f'>= {need}' + ('' if need else ' (a backdrop: seen far only)' if backdrop else f' (LOD0 under {kit.LOD_MIN_TRIS} tris)'))
    for i in range(1, len(lods)):
        r = tris[i] / max(tris[i - 1], 1)
        R.check('G5', f'LOD{i} reduction', r <= 0.55, f'{r:.2f} of LOD{i - 1}', '<= 0.55')

    # G6 topology, G7 normals, G8 razor edges
    t = topology(lod0)
    R.check('G6', 'edges with 3+ faces', t['multi'] == 0, t['multi'], '0')
    open_ok = side.get('open', False)
    if t['border'] and not built:
        R.add('G6', 'open borders', WARN, t['border'], '0 (closed props)', 'a download: check the sheet for holes')
    else:
        R.check('G6', 'open borders', t['border'] == 0 or open_ok, t['border'], '0' + (' (open by tag)' if open_ok else ''))
    R.check('G6', 'loose verts and edges', t['loose'] == 0, t['loose'], '0')
    R.check('G6', 'zero-area faces', t['zero'] == 0, t['zero'], '0')
    R.check('G6', 'doubles in a shell', t['doubles'] == 0, t['doubles'], '0 at 0.1 mm', f"{t['shells']} shells", soft=not built)
    R.check('G7', 'flipped faces', t['flipped'] == 0, t['flipped'], '0')
    if t['volume'] is not None:
        R.check('G7', 'normals point out', t['volume'] > 0, f"volume {t['volume']:.4f} m3", '> 0')
    shading = side.get('shading', '')
    if built and shading == 'weighted':
        dev = normal_deviation(lod0)
        R.check('G7', 'flat faces shade flat', dev <= 5.0, f'{dev:.1f} deg', '<= 5 deg on faces over 1% of the area')
        share = t['razor'] / max(t['hard'], 1)
        R.check('G8', 'unchamfered edges', share <= 0.05, f"{t['razor']} of {t['hard']} hard edges", '<= 5%')

    # materials and UVs, per slot of LOD0
    slots = [m.name if m else '' for m in lod0.data.materials]
    R.check('G17', 'material slots', 0 < len(slots) <= kit.MATERIAL_SLOTS[cls] and all(slots), len(slots), f'1..{kit.MATERIAL_SLOTS[cls]}')
    missing = [s for s in slots if not A['materials'].get(s)]
    R.check('G17', 'material sidecars', not missing, 'all found' if not missing else f'missing {missing}', 'M_<slot>.material.json')
    surface_gates(R, lod0, A['materials'], side, cls, mode, platform, built, a)

    # G18 colliders
    ctypes = [c['type'] for c in side.get('colliders', [])]
    if not cols:
        skip = side.get('no_collider', False) or cls in ('bush',)
        R.check('G18', 'collider', skip, 'none', '>= 1' + (' (none by tag)' if skip else ''))
    else:
        cl = np.min([kit.bounds(c)[0] for c in cols], axis=0)
        ch = np.max([kit.bounds(c)[1] for c in cols], axis=0)
        if side.get('tree'):
            # a tree's collider is its trunk only (branches and leaves let things through): inside the mesh, standing
            # on the trunk's base
            out = max(max(lo[i] - cl[i], ch[i] - hi[i], 0) for i in range(3))
            R.check('G18', 'collider on the trunk', out <= 0.01 and abs(cl[2] - lo[2]) <= 0.05,
                    f'{out * 1000:.0f} mm outside, base {abs(cl[2] - lo[2]) * 1000:.0f} mm off', 'inside, from the base')
            # no wider than 1.5 x the trunk between 0.3 and 1.3 m up (a collider round the crown blocks the player)
            co0 = kit.mesh_arrays(lod0.data)[0].reshape(-1, 3)
            band = co0[(co0[:, 2] >= lo.z + 0.3) & (co0[:, 2] <= lo.z + 1.3)]
            trunk = float(max(np.ptp(band[:, 0]), np.ptp(band[:, 1]))) if len(band) else 0.0
            width = float(max(ch[0] - cl[0], ch[1] - cl[1]))
            R.check('G18', 'collider width', trunk > 0 and width <= 1.5 * trunk, f'{width:.2f} m (trunk {trunk:.2f} m)', '<= 1.5x the trunk')
        else:
            err = max(max(abs(cl[i] - lo[i]), abs(ch[i] - hi[i])) / max(dims[i], 0.4) for i in range(3))
            R.check('G18', 'collider fits', err <= 0.05, f'{err * 100:.1f}% off the render bounds', '<= 5%')
        if side.get('collider_fallback'):
            R.check('G18', 'collider fallback', False, side['collider_fallback'], 'a convex hull', soft=True)
        for c, ty in zip(cols, ctypes):
            n = kit.tri_count(c)
            limit = 255 if ty == 'convex' else max(64, int(0.05 * m0['tris'])) if ty == 'mesh' else 12
            R.check('G18', f'collider {ty}', n <= limit, f'{n} tris', f'<= {limit}', c.name)

    # G19 round trip against what the exporter measured
    exp = [l['tris'] for l in side['lods']]
    R.check('G19', 'round trip: triangles', tris == exp, '/'.join(map(str, tris)), '/'.join(map(str, exp)))
    err = max(abs(d - e) for d, e in zip(dims, side['dims_m']))
    R.check('G19', 'round trip: size', err <= 0.001, f'{err * 1000:.2f} mm', '<= 1 mm')
    R.check('G19', 'round trip: UV layers', len(lod0.data.uv_layers) == side.get('uv_layers', 1), len(lod0.data.uv_layers), side.get('uv_layers', 1))
    want_slots = [m['slot'] for m in side.get('materials', [])]
    R.check('G19', 'round trip: materials', slots == want_slots, ', '.join(slots), ', '.join(want_slots))

    # G21 LOD silhouettes at their switch size
    for i in range(1, len(lods)):
        g21_rows(R, lod0, lods[i], i, len(lods) - 1, side['lods'][i - 1]['screen'], A['materials'],
                 'cutouts by their alpha' if cutout_alphas(lod0, A['materials']) else '')
    # G24 what the budget cut did to a download's LOD0 (measured in normalise against the source as it came)
    src = side.get('source')
    if not built and src:
        red = src.get('reduction', 1.0)
        R.check('G24', 'LOD0 cut from source', red <= 10, f"{src.get('tris')} -> {tris[0]} tris ({red:.1f}x)", '<= 10x: pick a lighter asset')
        if 'iou' in src:
            R.check('G24', 'LOD0 silhouette', src['iou'] >= 0.95, f"IoU {src['iou']:.3f} against the source", '>= 0.95 (3 axes, 512 px)')
            R.check('G24', 'LOD0 surface distance', src['distance_p99'] <= 0.01, f"p99 {src['distance_p99'] * 100:.2f}%, max "
                    f"{src['distance_max'] * 100:.2f}% of the diagonal", 'p99 <= 1%')
    elif not built:
        R.add('G24', 'LOD0 against source', INFO, 'not measured', '', 'made before v1.1: get it again')
    style_gate(R, side.get('style_hash'), a)
    R.add('G20', 'visual', INFO, 'read the contact sheet', '', 'Blockers / Majors / Minors, at least one fix pass')
    return R


# --- assets with moving parts: M1 to M6, then the G gates on the parts ----------------------------------------------

def worst_part(values):
    """[(part, value)] -> (worst value, 'part' or '')."""
    if not values:
        return 0.0, ''
    p, v = max(values, key=lambda x: x[1])
    return v, p


def gate_assembly(sidecar, a):
    kit.reset()
    A = parts.load_assembly(sidecar)
    side, objs, root = A['side'], A['objects'], A['root']
    cls = a.get('class') or side['class']
    mode = a.get('mode') or side['mode']
    platform = a.get('platform') or side['platform']
    built = side.get('origin', {}).get('type') == 'built'
    prows = side.get('parts', [])
    R = Report(f"{side['kit']}/{side['name']}  (assembly {side['assembly']}: {len(prows)} parts, {cls}, {mode}, {platform}, "
               f"{'built' if built else 'download'})")
    want = [side.get('root', '')] + [p['node'] for p in prows] + [r['object'] for p in prows for r in p['lods']] + \
           [c['object'] for p in prows for c in p['colliders']] + [s['node'] for s in side.get('sockets', [])]
    missing = sorted({n for n in want if n not in objs})
    R.check('G19', 'objects in the FBX', not missing, 'all found' if not missing else ', '.join(missing[:5]),
            f'{len(set(want))} named in the sidecar')
    if missing or root is None:
        return R
    inv = root.matrix_world.inverted()

    # M1: every child at rest: rotation 0, scale 1; meshes and colliders sit on their part's origin
    rot, sca, off = [], [], []
    for o in objs.values():
        if o is root:
            continue
        _, q, sc = o.matrix_local.decompose()
        rot.append((o.name, math.degrees(q.angle) if q.angle <= math.pi else 360 - math.degrees(q.angle)))
        sca.append((o.name, max(abs(x - 1) for x in sc)))
        if o.type == 'MESH':
            off.append((o.name, o.matrix_local.to_translation().length))
    _, rq, rs = root.matrix_world.decompose()
    rot.append((root.name + ' (root, world)', min(math.degrees(rq.angle), 360 - math.degrees(rq.angle))))
    sca.append((root.name + ' (root, world)', max(abs(x - 1) for x in rs)))
    v, n = worst_part(rot)
    R.check('M1', 'child rotations 0', v <= 0.01, f'{v:.3f} deg', '<= 0.01 deg', n if v > 0.01 else f'{len(rot)} nodes')
    v, n = worst_part(sca)
    R.check('M1', 'child scales 1', v <= 1e-4, f'{v:.5f}', '<= 0.0001', n if v > 1e-4 else '')
    v, n = worst_part(off)
    R.check('M1', 'meshes on their part', v <= 1e-4, f'{v * 1000:.2f} mm', '0: no offset under the part', n if v > 1e-4 else '')
    piv = []
    for p in prows:
        got = inv @ objs[p['node']].matrix_world.to_translation()
        piv.append((p['name'], (got - Vector(p['pivot'])).length))
    v, n = worst_part(piv)
    R.check('M1', 'part origins as designed', v <= 0.001, f'{v * 1000:.2f} mm', '<= 1 mm', n)

    def lod0_of(p):
        return [objs[r['object']] for r in p['lods'] if r['level'] == 0]

    # M2 pivots, M3 wheel run-out
    hinges = [p for p in prows if p['role'] == 'hinge']
    wheels = [p for p in prows if p['role'] == 'wheel']
    for p in hinges:
        d = parts.hinge_offset(lod0_of(p), p['axis'], p.get('knuckle', 0.0))
        R.check('M2', f"pivot on hinge: {p['name']}", d <= parts.PIVOT_TOL, f'{d * 1000:.2f} mm from the hinge corner',
                '<= 1 mm' + (f" (knuckle {p['knuckle'] * 1000:.0f} mm)" if p.get('knuckle') else ''))
    for p in wheels:
        d, run, radius = parts.wheel_runout(lod0_of(p), p['axis'])
        R.check('M2', f"pivot on axle: {p['name']}", d <= parts.PIVOT_TOL, f'{d * 1000:.2f} mm', '<= 1 mm', f'radius {radius:.3f} m')
        worst, at = run, 0
        for r in p['lods']:                          # every level: a reduced wheel that wobbles shows at distance too
            o = objs.get(r['object'])
            if o is not None:
                _, rr, _ = parts.wheel_runout([o], p['axis'])
                if rr > worst:
                    worst, at = rr, r['level']
        R.check('M3', f"wheel run-out: {p['name']}", worst <= parts.RUNOUT_TOL, f'{worst * 1000:.2f} mm (worst LOD{at})', '<= 1 mm, every LOD')
    if not hinges and not wheels:
        R.add('M2', 'pivots', INFO, 'no hinge or wheel', '', '')

    # M4 colliders
    need = [p for p in prows if p['role'] in ('shell', 'hinge')]
    bare = [p['name'] for p in need if not p['colliders']]
    R.check('M4', 'colliders present', not bare and any(p['colliders'] for p in prows),
            'every shell and hinge' if not bare else f'none on {", ".join(bare)}', '>= 1 per shell and hinge')
    worst_tris = []
    over, under = [], []
    for p in prows:
        cols = [objs[c['object']] for c in p['colliders']]
        for c, row in zip(cols, p['colliders']):
            n = kit.tri_count(c)
            limit = parts.CONVEX_MAX if row['type'] == 'convex' else 12
            worst_tris.append((f"{c.name} ({row['type']}, {n} tris)", n / limit))
        if not cols:
            continue
        lo, hi = kit.bounds(baked := parts.baked_copy(lod0_of(p), p['name'] + '_fit'))
        bpy.data.objects.remove(baked, do_unlink=True)
        cb = parts.baked_copy(cols, p['name'] + '_colfit')
        cl, ch = kit.bounds(cb)
        bpy.data.objects.remove(cb, do_unlink=True)
        dims = hi - lo
        for i in range(3):
            span = max(dims[i], 0.4)
            over.append((p['name'], max(lo[i] - cl[i], ch[i] - hi[i], 0) / span))
            under.append((p['name'], max(cl[i] - lo[i], hi[i] - ch[i], 0) / span))
    v, n = worst_part(worst_tris)
    R.check('M4', 'collider triangles', v <= 1.0, n or 'none', 'convex <= 255, box 12')
    v, n = worst_part(over)
    R.check('M4', 'colliders inside the mesh', v <= 0.05, f'{v * 100:.1f}% past the render bounds', '<= 5%', n)
    v, n = worst_part(under)
    R.check('M4', 'colliders cover the mesh', v <= 0.05, f'{v * 100:.1f}% short of the render bounds', '<= 5%',
            n + (' (handles and trim need no collision)' if v > 0.05 else ''), soft=True)

    # M5 materials
    used = {}
    per = []
    for p in prows:
        ms = {m.name for o in lod0_of(p) for m in o.data.materials if m}
        per.append((p['name'], len(ms)))
        for m in ms:
            used.setdefault(m, []).append(p['name'])
    own = sorted(m for m in used if m.startswith(f"{side['kit']}_{side['name']}"))
    shared = sorted(m for m in used if m not in own)
    ob, sb = side.get('own_budget', parts.MATERIAL_BUDGET_DEFAULT), side.get('shared_budget', 0)
    R.check('M5', 'own materials at LOD0', 0 < len(own) <= ob, f"{len(own)}: {', '.join(own)}", f'<= {ob} (atlas, glass, lights)')
    R.check('M5', 'shared kit materials', len(shared) <= sb, f"{len(shared)}: {', '.join(shared) or 'none'}", f'<= {sb} (tiling, trim)')
    v, n = worst_part(per)
    R.check('M5', 'slots per part', v <= 1, int(v), '1', n if v > 1 else '')
    for slot, found in A['materials'].items():
        if not found:
            continue
        ms = found[0]
        if slot.endswith('Glass'):
            R.check('M5', 'glass transparent', ms.get('surface') == 'transparent', ms.get('surface', 'opaque'), 'transparent', slot)
        if slot.endswith('Lights'):
            R.check('M5', 'lights emissive', bool(ms.get('emission_map')), ms.get('emission_map') or 'no emission map', 'emission map', slot)
    gone = [p['name'] for p in prows if p['role'] in ('interior', 'glass') and p['until'] >= len(side['lods']) - 1 and len(side['lods']) > 1]
    R.check('M5', 'interior and glass drop out', not gone, 'by the last LOD' if not gone else ', '.join(gone), 'not in the last LOD')

    # M6 the sweep, read back from the file
    level0 = {o.name: o for o in parts.level_objects(A, 0)}
    for p in hinges:
        moving = parts.subtree_rows(side, p['node'])
        mov = [o for q in moving for o in lod0_of(q)]
        rest = [o for n, o in level0.items() if o not in mov]
        mw = root.matrix_world
        pivot = mw @ Vector(p['pivot'])
        axis = (mw.to_3x3() @ Vector(p['axis'])).normalized()
        s = parts.sweep(parts.tris_world(mov), parts.tris_world(rest), pivot, axis, p['open'] - p['closed'], sign=p['sign'])
        R.check('M6', f"opens clear: {p['name']}", not s['hits'],
                f"{s['steps']} steps of {s['step']} deg to {p['sign'] * (p['open'] - p['closed']):+.0f} deg" + (f", touches at {s['hits'][:4]}" if s['hits'] else ', no overlap'),
                f"0 overlaps, <= {parts.SWEEP_MM * 1000:.0f} mm a step")
        tw = p.get('towards') or []
        if tw:
            d = float(np.dot(p['open_dir'], tw))
            R.check('M6', f"opens toward: {p['name']}", d > 0, f"open_dir {p['open_dir']}", f'toward {tw}')
    if not hinges:
        R.add('M6', 'opens clear', INFO, 'no hinge', '', '')

    # the G gates on the parts: topology per part, surfaces on LOD0 as one, LODs on the level totals
    topo = {k: [] for k in ('multi', 'border', 'loose', 'zero', 'doubles', 'flipped', 'inside_out', 'dev', 'razor')}
    for p in prows:
        for o in lod0_of(p):
            t = topology(o)
            for k in ('multi', 'border', 'loose', 'zero', 'doubles', 'flipped'):
                topo[k].append((p['name'], t[k]))
            if t['volume'] is not None:
                topo['inside_out'].append((p['name'], 1 if t['volume'] <= 0 else 0))
            if built and side.get('shading') == 'weighted' and p['role'] not in ('glass', 'lights'):
                topo['dev'].append((p['name'], normal_deviation(o)))
                topo['razor'].append((p['name'], t['razor'] / max(t['hard'], 1)))
    for k, gate, title, limit in (('multi', 'G6', 'edges with 3+ faces', 0), ('border', 'G6', 'open borders', 0),
                                  ('loose', 'G6', 'loose verts and edges', 0), ('zero', 'G6', 'zero-area faces', 0),
                                  ('doubles', 'G6', 'doubles in a shell', 0), ('flipped', 'G7', 'flipped faces', 0),
                                  ('inside_out', 'G7', 'normals point out', 0)):
        v, n = worst_part(topo[k])
        total = sum(x for _, x in topo[k])
        R.check(gate, title, total <= limit, total, '0 in every part', n if total else f'{len(topo[k])} meshes',
                soft=(k in ('border', 'doubles') and not built))
    if topo['dev']:
        v, n = worst_part(topo['dev'])
        R.check('G7', 'flat faces shade flat', v <= 5.0, f'{v:.1f} deg', '<= 5 deg', n)
        v, n = worst_part(topo['razor'])
        R.check('G8', 'unchamfered edges', v <= 0.05, f'{v * 100:.1f}% of hard edges', '<= 5% per part', n)

    lod0 = parts.baked_copy(list(level0.values()), 'assembly_lod0')
    lo, hi = kit.bounds(lod0)
    dims = [hi[i] - lo[i] for i in range(3)]
    smin, smax = kit.SIZE_M[cls]
    R.check('G3', 'real-world size', smin <= max(dims) <= smax, f'{fmt(dims)} m', f'longest {smin}-{smax} m ({cls})')
    want = side.get('size_m') or []
    if want:
        tol = max(0.002, 0.005 * max(want))
        err = max(abs(d - w) for d, w in zip(sorted(dims), sorted(want)))
        R.check('G3', 'size as specified', err <= tol, f'{err * 1000:.1f} mm off {fmt(want)}', f'<= {tol * 1000:.1f} mm')
    budget = kit.tri_budget(cls, mode, platform)
    tris = [sum(kit.tri_count(o) for o in parts.level_objects(A, i)) for i in range(len(side['lods']))]
    R.check('G4', 'triangles LOD0', tris[0] <= budget, tris[0], f'<= {budget} (all parts)')
    need_lv = kit.LOD_LEVELS[cls] if tris[0] >= kit.LOD_MIN_TRIS else 0
    R.check('G5', 'LOD levels', len(tris) - 1 >= need_lv, f"{len(tris) - 1} reduced ({'/'.join(map(str, tris))})", f'>= {need_lv}')
    for i in range(1, len(tris)):
        r = tris[i] / max(tris[i - 1], 1)
        R.check('G5', f'LOD{i} reduction', r <= 0.55, f'{r:.2f} of LOD{i - 1}', '<= 0.55')
    slots = sorted({m.name for o in level0.values() for m in o.data.materials if m})
    missing = [x for x in slots if not A['materials'].get(x)]
    R.check('G17', 'material sidecars', not missing, 'all found' if not missing else f'missing {missing}', 'M_<slot>.material.json')
    surface_gates(R, lod0, A['materials'], side, cls, mode, platform, built, a)
    exp = [l['tris'] for l in side['lods']]
    R.check('G19', 'round trip: triangles', tris == exp, '/'.join(map(str, tris)), '/'.join(map(str, exp)))
    err = max(abs(d - e) for d, e in zip(dims, side['dims_m']))
    R.check('G19', 'round trip: size', err <= 0.001, f'{err * 1000:.2f} mm', '<= 1 mm')
    want_slots = sorted(m['slot'] for m in side.get('materials', []))
    R.check('G19', 'round trip: materials', slots == want_slots, ', '.join(slots), ', '.join(want_slots))
    for i in range(1, len(side['lods'])):
        lv = parts.baked_copy(parts.level_objects(A, i), f'assembly_lod{i}')
        if lv is None:
            continue
        px = int(min(512, max(48, side['lods'][i - 1]['screen'] * 1080)))
        iou = silhouette_iou_cut(lod0, lv, px, A['materials'])
        R.check('G21', f'LOD{i} silhouette', iou >= 0.92, f'IoU {iou:.3f} at {px} px', '>= 0.92')
    style_gate(R, side.get('style_hash'), a)
    R.add('G20', 'visual', INFO, 'read the contact sheet', '', 'closed and open; Blockers / Majors / Minors')
    return R


def measure_file(path, px):
    kit.reset()
    ext = os.path.splitext(path)[1].lower()
    if ext == '.fbx':
        bpy.ops.import_scene.fbx(filepath=path, use_custom_normals=True, use_anim=False, bake_space_transform=True)
    elif ext in ('.glb', '.gltf'):
        bpy.ops.import_scene.gltf(filepath=path, merge_vertices=True)
    elif ext == '.obj':
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == '.blend':
        bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
    else:
        print(f'{path}: not a model file (fbx, glb, gltf, obj, blend)')
        return
    print(f'\n{path}')
    print('object                               tris   verts  dims m               m2      uv   px/m   materials')
    total = 0
    for o in sorted((o for o in bpy.data.objects if o.type == 'MESH'), key=lambda o: o.name):
        kit.apply_transforms(o)
        m = kit.measure(o, px)
        total += m['tris']
        print(f"{o.name[:36]:<36} {m['tris']:<6} {m['verts']:<6} {fmt(m['dims_m'], 2):<20} {m['surface_m2']:<7.2f} "
              f"{m.get('uv_area', 0):<4.2f} {m.get('texel_density', 0):<6.0f} {', '.join(m['materials'])}")
    print(f'total {total} tris' + (f'; px/m at a {px} px texture' if px else '; pass --px N for texel density'))


def main():
    a = kit.script_args()
    if a.get('measure'):
        for path in a['_']:
            measure_file(path, int(a['px']) if a.get('px') else None)
        return
    reports = []
    for path in a['_']:
        with kit.step(f'gates {os.path.basename(path)[:40]}'):
            if path.endswith('.material.json'):
                R = gate_material(path, a)
            else:
                R = gate_assembly(path, a) if kit.read_json(path).get('assembly') else gate_asset(path, a)
        R.show()
        reports.append(R)
    if a.get('json'):
        kit.write_json(a['json'], [{'name': R.name, 'failed': len(R.failed), 'rows': R.rows} for R in reports])
    bad = sum(1 for R in reports if R.failed)
    print(f'\n{len(reports) - bad} of {len(reports)} assets pass')


if __name__ == '__main__':
    main()
