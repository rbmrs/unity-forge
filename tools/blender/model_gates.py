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
from mathutils import kdtree
import model_kit as kit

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
        metal = (mask[..., 0] > 0.5) if mask is not None and mask.shape[:2] == lum.shape else np.zeros(lum.shape, bool)
        non = sel & ~metal
        soft = mode != 'realistic'
        if non.any():
            share = float(((lum >= 30) & (lum <= 240))[non].mean())
            R.check('G15', 'albedo range', share >= 0.98, f'{share * 100:.1f}% in 30-240 sRGB', '>= 98%',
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
    if cls == 'modular' and grid:
        on = sum(1 for d in dims if abs(d / grid - round(d / grid)) * grid <= 0.001 and round(d / grid) >= 1)
        R.check('G3', 'on the grid', on >= 2, f'{on} of 3 dims multiples of {grid} m', '>= 2')

    # G4 budget, G5 LODs
    budget = kit.tri_budget(cls, mode, platform)
    R.check('G4', 'triangles LOD0', m0['tris'] <= budget, m0['tris'], f'<= {budget}')
    tris = [kit.tri_count(o) for o in lods]
    need = kit.LOD_LEVELS[cls] if tris[0] >= kit.LOD_MIN_TRIS else 0
    R.check('G5', 'LOD levels', len(lods) - 1 >= need, f'{len(lods) - 1} reduced ({"/".join(map(str, tris))})',
            f'>= {need}' + ('' if need else f' (LOD0 under {kit.LOD_MIN_TRIS} tris)'))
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

    # G18 colliders
    ctypes = [c['type'] for c in side.get('colliders', [])]
    if not cols:
        skip = side.get('no_collider', False) or cls in ('bush',)
        R.check('G18', 'collider', skip, 'none', '>= 1' + (' (none by tag)' if skip else ''))
    else:
        cl = np.min([kit.bounds(c)[0] for c in cols], axis=0)
        ch = np.max([kit.bounds(c)[1] for c in cols], axis=0)
        err = max(max(abs(cl[i] - lo[i]), abs(ch[i] - hi[i])) / max(dims[i], 0.4) for i in range(3))
        R.check('G18', 'collider fits', err <= 0.05, f'{err * 100:.1f}% off the render bounds', '<= 5%')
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
        px = int(min(512, max(48, side['lods'][i - 1]['screen'] * 1080)))
        iou = silhouette_iou(lod0, lods[i], px)
        R.check('G21', f'LOD{i} silhouette', iou >= 0.92, f'IoU {iou:.3f} at {px} px', '>= 0.92')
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
            R = gate_material(path, a) if path.endswith('.material.json') else gate_asset(path, a)
        R.show()
        reports.append(R)
    if a.get('json'):
        kit.write_json(a['json'], [{'name': R.name, 'failed': len(R.failed), 'rows': R.rows} for R in reports])
    bad = sum(1 for R in reports if R.failed)
    print(f'\n{len(reports) - bad} of {len(reports)} assets pass')


if __name__ == '__main__':
    main()
