"""forge-models: what a Blender build script imports, and what model_normalise / model_gates / model_sheet share.

A build script starts with one SPEC dict and ends with K.end(); `models.py build <game> <script.py>` runs it in
`blender -b` with this folder on sys.path:

    SPEC = {'kit': 'Depot', 'grid': 1.0, 'assets': {...}}      # every number the kit is built from
    import model_kit as kit
    K = kit.begin(SPEC)                      # empty scene, the game's Docs/ModelStyle.json, Assets/Art/Models/<Kit>/
    pal = K.palette({'white': '#f2f2f2', 'dark': ('#3c4654', 0.0, 0.4)})      # name: hex | (hex, metallic, smoothness[, emission])
    body = kit.box('body', (1, 1, 1)); pal.paint(body, 'white')
    crate = kit.join([body, ...], 'Crate'); kit.bevel_wn(crate, 0.012)
    K.export('Crate', crate, cls='medium_prop', material=pal.bake(crate, 'Crate', size=1024), lods=2, collider='box')
    K.end()

Helpers: grid snap (snap), parts (box, cylinder, prism, join, cut), bevel + weighted normals (bevel_wn), palette UVs
(Palette.map_uvs: one small texture for a whole kit, top-to-bottom gradient per colour), trim UVs (uv_trim), tiling UVs
in metres (uv_box), unique UVs (uv_unwrap), baked maps (Palette.bake: colour regions, AO, edge light, gradient),
LODs (make_lods), colliders (collider_box, collider_hull, collider_boxes), export (FBX + sidecars).
Blender 4.2+ (written against 5.3). Units are metres, Z up, an asset's front faces -Y.
"""
import bpy, bmesh, hashlib, json, math, os, struct, sys, time, zlib
import numpy as np
from mathutils import Matrix, Vector

SCHEMA_MODEL = 'forge-model/v1'
SCHEMA_MATERIAL = 'forge-material/v1'
MODELS_DIR = 'Assets/Art/Models'

# LOD0 triangle caps per class: (pc stylised, pc realistic, mobile). The research's section 3, upper ends.
BUDGETS = {
    'small_prop':  (500, 800, 300),
    'medium_prop': (2000, 3000, 1000),
    'large_prop':  (5000, 15000, 3000),
    'hero_prop':   (8000, 25000, 5000),
    'modular':     (500, 2000, 300),
    'rock':        (3000, 10000, 800),
    'tree':        (3000, 30000, 3000),
    'bush':        (300, 2000, 200),
}
# largest texture side per class: (pc, mobile); reduced LOD levels wanted; material slots allowed; longest side in metres
TEXTURE_PX = {'small_prop': (1024, 512), 'medium_prop': (2048, 1024), 'large_prop': (2048, 1024), 'hero_prop': (4096, 2048),
              'modular': (2048, 1024), 'rock': (2048, 1024), 'tree': (2048, 1024), 'bush': (1024, 512)}
LOD_LEVELS = {'small_prop': 1, 'medium_prop': 2, 'large_prop': 3, 'hero_prop': 3, 'modular': 1, 'rock': 2, 'tree': 3, 'bush': 1}
MATERIAL_SLOTS = {'small_prop': 1, 'medium_prop': 1, 'large_prop': 2, 'hero_prop': 2, 'modular': 2, 'rock': 1, 'tree': 2, 'bush': 1}
SIZE_M = {'small_prop': (0.03, 0.6), 'medium_prop': (0.3, 1.6), 'large_prop': (1.0, 6.0), 'hero_prop': (0.1, 8.0),
          'modular': (0.5, 8.0), 'rock': (0.2, 12.0), 'tree': (1.0, 40.0), 'bush': (0.15, 3.0)}
LOD_MIN_TRIS = 300       # below this an asset needs no reduced level
LOD_SCREEN = {1: [0.02], 2: [0.35, 0.02], 3: [0.5, 0.15, 0.02], 4: [0.5, 0.25, 0.1, 0.02]}   # LOD Group transition heights

DEFAULT_STYLE = {
    'schema': 'forge-model-style/v1',
    'style': '',
    'mode': 'realistic',            # realistic | stylised
    'platform': 'pc',               # pc | mobile
    'texel_density': 512,           # px per metre on PC (third person 512, first person 1024, top down 256); mobile halves it
    'palette': [],                  # '#rrggbb' colours every asset is pulled toward
    'restyle': {
        'blur': 0.0,                # albedo low-pass radius as a share of the texture side (0.01 = 10 px at 1k): removes grime
        'detail': 1.0,              # how much of what the blur removed is put back (1 keeps the source, 0 only the blur)
        'palette_mix': 0.0,         # 0 keeps source colours, 1 moves each region's hue and chroma fully to its palette colour
        'keep_value': 1.0,          # share of the source's own light and dark kept around the palette colour's lightness
        'saturation': 1.0, 'brightness': 1.0, 'contrast': 1.0,
        'gradient': 0.0,            # top-to-bottom lightening by height, +-share of lightness
        'posterise': 0,             # lightness steps for flat and cel styles (0 = off)
        'smoothness_levels': 0,     # broad flat smoothness regions (0 = keep the source map)
        'smoothness_scale': 1.0, 'metallic_scale': 1.0,
        'metallic_snap': False,     # metallic to 0 or 1 (at 0.5): a scan's in-between metallic greys a painted style out
        'normal_strength': 1.0,     # 1 keeps the normal map, 0 flattens it; under 1 it is also low-passed by `blur`
        'ao_strength': 1.0,
        'ao_in_albedo': 0.0,        # built assets: share of baked AO multiplied into the base colour
    },
    'material': {'shader': 'Universal Render Pipeline/Lit', 'filter': 'trilinear', 'floats': {}, 'colors': {}},
}


# --- log and timing ---------------------------------------------------------------------------------------------------

class step:
    """with step('bake'): ...   prints '  bake  1.23 s' and keeps the time for the result file."""
    times = []

    def __init__(self, label):
        self.label = label

    def __enter__(self):
        self.t = time.time()
        return self

    def __exit__(self, *exc):
        dt = time.time() - self.t
        step.times.append((self.label, round(dt, 2)))
        print(f'  {self.label:<28}{dt:7.2f} s', flush=True)
        return False


def script_args():
    """What follows `--` on Blender's command line, as {'name': value} for --name value pairs plus '_' for the rest."""
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    out, rest, i = {}, [], 0
    while i < len(argv):
        if argv[i].startswith('--') and i + 1 < len(argv) and not argv[i + 1].startswith('--'):
            out[argv[i][2:].replace('-', '_')] = argv[i + 1]
            i += 2
        elif argv[i].startswith('--'):
            out[argv[i][2:].replace('-', '_')] = True
            i += 1
        else:
            rest.append(argv[i])
            i += 1
    out['_'] = rest
    return out


def write_json(path, data):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


# --- style profile ----------------------------------------------------------------------------------------------------

def merged(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = merged(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


STYLE_KEYS = ('mode', 'platform', 'texel_density', 'palette', 'restyle', 'material')


def raw_hash(raw):
    """The stamp of a Docs/ModelStyle.json as written (models.py computes the same one)."""
    keep = {k: raw.get(k) for k in STYLE_KEYS}
    return hashlib.sha1(json.dumps(keep, sort_keys=True).encode('utf-8')).hexdigest()[:12]


def load_style(game):
    """The game's Docs/ModelStyle.json over the neutral defaults (a game without one gets the defaults)."""
    path = os.path.join(game, 'Docs', 'ModelStyle.json') if game else ''
    raw = read_json(path) if path and os.path.isfile(path) else {}
    style = merged(DEFAULT_STYLE, raw)
    style['hash'] = raw_hash(raw)
    return style


def style_hash(style):
    """Changes when anything that shapes an asset changes: assets stamped with another hash are out of style."""
    return style.get('hash') or raw_hash({})


def neutral(style):
    r, d = style['restyle'], DEFAULT_STYLE['restyle']
    return all(r.get(k, d[k]) == d[k] for k in d if k != 'ao_in_albedo')


def texel_density(style, platform=None):
    return style['texel_density'] * (0.5 if (platform or style['platform']) == 'mobile' else 1.0)


def tri_budget(cls, mode, platform):
    pc_s, pc_r, mobile = BUDGETS[cls]
    return mobile if platform == 'mobile' else (pc_r if mode == 'realistic' else pc_s)


# --- colour -----------------------------------------------------------------------------------------------------------

def hex_rgb(h):
    h = h.lstrip('#')
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)


def to_linear(c):
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((np.maximum(c, 0) + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(c):
    c = np.clip(np.asarray(c, np.float32), 0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055).astype(np.float32)


_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005]], np.float32)
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660]], np.float32)


def oklab(srgb):
    lms = np.cbrt(to_linear(srgb) @ _M1.T)
    return lms @ _M2.T


def oklab_inv(lab):
    lms = (lab @ np.linalg.inv(_M2).T) ** 3
    return to_srgb(lms @ np.linalg.inv(_M1).T)


def luma(srgb):
    return srgb[..., 0] * 0.2126 + srgb[..., 1] * 0.7152 + srgb[..., 2] * 0.0722


def clamp_albedo(srgb, lo=30 / 255.0, hi=240 / 255.0):
    """Base colour kept inside the range a lit surface can use (30-240 sRGB): brighter whites clip under a strong
    light, darker blacks swallow it. Hue is kept."""
    y = luma(srgb)[..., None]
    out = np.where(y > hi, srgb * (hi / np.maximum(y, 1e-6)), srgb)
    return np.where(y < lo, out + (lo - y), out).astype(np.float32)


def fit_albedo_range(srgb, sel=None, lo=32 / 255.0, hi=238 / 255.0):
    """A scan's base colour brought inside the range a lit surface can use, by a smooth curve, not a clamp: the
    darks lifted (black point raised, a grey added), the brights compressed (scaled), every texel keeping its order
    and its local detail; texels well inside the range do not move. sel: the texels that count and are fitted
    (others are left as they are, e.g. metal). Returns (fitted, share of the selected texels outside 30-240 sRGB
    before)."""
    rgb = srgb[..., :3].astype(np.float32)
    y = luma(rgb)
    pick = np.ones(y.shape, bool) if sel is None else sel
    if not pick.any():
        return srgb, 0.0
    outside = float(((y < 30 / 255.0) | (y > 240 / 255.0))[pick].mean())
    if outside == 0.0:
        return srgb, 0.0
    k1 = 2.6 * lo                       # under k1: y + lo (1 - y/k1)^2: 0 -> lo, k1 -> k1, rising all the way
    out = rgb + np.where(y < k1, lo * (1.0 - y / k1) ** 2, 0.0)[..., None]
    lo2, z = 1.0 - hi, 1.0 - luma(out)
    k2 = 2.6 * lo2                      # the same curve from the white end, as a scale (hue kept)
    z2 = np.where(z < k2, z + lo2 * (1.0 - z / k2) ** 2, z)
    out = out * ((1.0 - z2) / np.maximum(1.0 - z, 1e-6))[..., None]
    out = np.where(pick[..., None], np.clip(out, 0, 1), rgb).astype(np.float32)
    if srgb.shape[-1] == 4:
        out = np.concatenate([out, srgb[..., 3:4]], axis=-1)
    return out, outside


_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750],
                 [0.0193339, 0.1191920, 0.9503041]], np.float64)
_D65 = np.array([0.95047, 1.0, 1.08883], np.float64)


def cielab(srgb):
    """CIE L*a*b* (D65) of sRGB-encoded colours (..., 3)."""
    xyz = (to_linear(srgb).astype(np.float64) @ _XYZ.T) / _D65
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def ciede2000(lab1, lab2):
    """CIEDE2000 colour difference (kL = kC = kH = 1) of two broadcastable (..., 3) CIELAB arrays."""
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]
    cbar = (np.hypot(a1, b1) + np.hypot(a2, b2)) / 2
    g = 0.5 * (1 - np.sqrt(cbar ** 7 / (cbar ** 7 + 25.0 ** 7)))
    a1p, a2p = a1 * (1 + g), a2 * (1 + g)
    c1p, c2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dl, dc = L2 - L1, c2p - c1p
    dh = h2p - h1p
    dh = np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    dh = np.where(c1p * c2p == 0, 0, dh)
    dH = 2 * np.sqrt(c1p * c2p) * np.sin(np.radians(dh / 2))
    lbar, cbarp = (L1 + L2) / 2, (c1p + c2p) / 2
    hsum = h1p + h2p
    hbar = np.where(c1p * c2p == 0, hsum,
                    np.where(np.abs(h1p - h2p) <= 180, hsum / 2, np.where(hsum < 360, (hsum + 360) / 2, (hsum - 360) / 2)))
    t = (1 - 0.17 * np.cos(np.radians(hbar - 30)) + 0.24 * np.cos(np.radians(2 * hbar))
         + 0.32 * np.cos(np.radians(3 * hbar + 6)) - 0.20 * np.cos(np.radians(4 * hbar - 63)))
    sl = 1 + 0.015 * (lbar - 50) ** 2 / np.sqrt(20 + (lbar - 50) ** 2)
    sc = 1 + 0.045 * cbarp
    sh = 1 + 0.015 * cbarp * t
    rt = -2 * np.sqrt(cbarp ** 7 / (cbarp ** 7 + 25.0 ** 7)) * np.sin(np.radians(60 * np.exp(-((hbar - 275) / 25) ** 2)))
    return np.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dH / sh) ** 2 + rt * (dc / sc) * (dH / sh))


STATS_PX = 512          # albedo statistics are taken at this side, so textures of any size compare


def albedo_stats(alb, palette=None, cover=None):
    """How an albedo reads against a style: {'de_median': median CIEDE2000 of the covered texels to their nearest
    palette colour (None without a palette), 'de_p90', 'detail': median |L* - L* blurred 2 px| (fine grain and grime,
    L* units at 512 px), 'contrast': standard deviation of L* (light and dark across the asset)}.
    alb: (h, w, 3|4) sRGB-encoded; cover: (h, w) or (STATS_PX, STATS_PX) bool of the texels the mesh uses."""
    a = alb[..., :3].astype(np.float32)
    if a.shape[0] != a.shape[1] or a.shape[0] != STATS_PX:
        a = resize(a, STATS_PX)
    lab = cielab(a)
    sel = np.ones(a.shape[:2], bool)
    if cover is not None:
        c = np.asarray(cover)
        if c.shape != sel.shape:
            c = resize(c.astype(np.float32)[..., None], STATS_PX)[..., 0] > 0.5
        if c.sum() > 64:
            sel = c
    L = lab[..., 0].astype(np.float32)
    hp = np.abs(L - box_blur(L[..., None], 2, True)[..., 0])
    # the median, so a few hard paint borders (a built asset's panels) do not count as grain; a scan's noise does
    out = {'detail': round(float(np.median(hp[sel])), 2), 'contrast': round(float(L[sel].std()), 2),
           'de_median': None, 'de_p90': None}
    if palette:
        pal = cielab(np.array([hex_rgb(h) for h in palette], np.float32))
        px = lab[sel]
        if len(px) > 40000:
            px = px[np.linspace(0, len(px) - 1, 40000).astype(int)]
        de = ciede2000(px[:, None, :], pal[None, :, :]).min(axis=1)
        out['de_median'] = round(float(np.median(de)), 2)
        out['de_p90'] = round(float(np.percentile(de, 90)), 2)
    return out


# --- images (arrays are float32, rows bottom-up like Blender and UV space, values as stored in the file) -------------

def load_image(path):
    """(h, w, 4) float32 of the file's own values: no colour management, alpha left as stored."""
    img = bpy.data.images.load(path, check_existing=False)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    w, h = img.size
    if w == 0 or h == 0:
        bpy.data.images.remove(img)
        raise ValueError(f'{path}: not an image Blender can read')
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h, w, 4)


def write_png(path, arr):
    """8-bit PNG from a float (0..1) or uint8 array (h, w, 1|3|4), rows bottom-up. Written here, byte for byte:
    Blender's own save would colour-manage and premultiply a channel-packed mask."""
    a = np.asarray(arr)
    if a.dtype != np.uint8:
        a = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    if a.ndim == 2:
        a = a[..., None]
    h, w, c = a.shape
    rows = a[::-1].reshape(h, w * c)
    up = rows.copy()
    up[1:] = rows[1:] - rows[:-1]                       # filter 2 (Up): modulo 256 by uint8 arithmetic
    raw = np.empty((h, 1 + w * c), np.uint8)
    raw[:, 0] = 2
    raw[0, 0] = 0
    raw[:, 1:] = up

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, {1: 0, 3: 2, 4: 6}[c], 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw.tobytes(), 6)) + chunk(b'IEND', b''))
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(png)
    os.replace(tmp, path)


def pow2(n):
    return 1 << max(0, int(round(math.log2(max(1, n)))))


def is_pow2(n):
    return n > 0 and (n & (n - 1)) == 0


def resize(arr, size):
    """To size x size. Power-of-two reductions average whole blocks; anything else goes through Blender's scaler."""
    h, w = arr.shape[:2]
    if (w, h) == (size, size):
        return arr
    if w == h and w > size and w % size == 0:
        f = w // size
        return arr.reshape(size, f, size, f, -1).mean(axis=(1, 3)).astype(np.float32)
    c = arr.shape[2]
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :c] = arr
    img = bpy.data.images.new('forge_resize', w, h, alpha=True, float_buffer=True)
    img.colorspace_settings.name = 'Non-Color'
    img.pixels.foreach_set(rgba.ravel())
    img.scale(size, size)
    px = np.empty(size * size * 4, np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(size, size, 4)[..., :c]


def box_blur(img, r, wrap=True):
    """Two passes of a box filter of radius r pixels (close to a Gaussian), wrapping at the borders."""
    r = int(round(r))
    if r < 1:
        return img
    out = img.astype(np.float32)
    for _ in range(2):
        for axis in (0, 1):
            pad = [(0, 0)] * out.ndim
            pad[axis] = (r + 1, r)
            c = np.cumsum(np.pad(out, pad, mode='wrap' if wrap else 'edge'), axis=axis, dtype=np.float64)
            n = out.shape[axis]
            hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
            lo = np.take(c, np.arange(0, n), axis=axis)
            out = ((hi - lo) / (2 * r + 1)).astype(np.float32)
    return out


def dilate(img, cover, rounds=16):
    """Fills texels outside `cover` from their covered neighbours, `rounds` texels deep (edge padding)."""
    img = img.copy()
    cover = cover.copy()
    for _ in range(rounds):
        if cover.all():
            break
        acc = np.zeros_like(img)
        cnt = np.zeros(cover.shape, np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            c = np.roll(cover, (dy, dx), (0, 1))
            acc += np.roll(img, (dy, dx), (0, 1)) * c[..., None]
            cnt += c
        new = (~cover) & (cnt > 0)
        img[new] = acc[new] / cnt[new][..., None]
        cover |= new
    return img


# --- UV rasteriser (gates, restyle gradient) -------------------------------------------------------------------------

def mesh_arrays(mesh, uv_layer=None):
    """Triangles of a mesh as arrays: co (T,3,3) local, uv (T,3,2) or None, material index (T,), polygon index (T,)."""
    mesh.calc_loop_triangles()
    n = len(mesh.loop_triangles)
    vi = np.empty(n * 3, np.int32)
    li = np.empty(n * 3, np.int32)
    mi = np.empty(n, np.int32)
    pi = np.empty(n, np.int32)
    mesh.loop_triangles.foreach_get('vertices', vi)
    mesh.loop_triangles.foreach_get('loops', li)
    mesh.loop_triangles.foreach_get('material_index', mi)
    mesh.loop_triangles.foreach_get('polygon_index', pi)
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)[vi].reshape(n, 3, 3)
    uv = None
    layer = mesh.uv_layers.get(uv_layer) if uv_layer else (mesh.uv_layers.active or (mesh.uv_layers[0] if mesh.uv_layers else None))
    if layer is not None:
        u = np.empty(len(mesh.loops) * 2, np.float32)
        layer.uv.foreach_get('vector', u)
        uv = u.reshape(-1, 2)[li].reshape(n, 3, 2)
    return co, uv, mi, pi


def tri_area(p):
    return 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)


def uv_area(uv):
    a, b, c = uv[:, 0], uv[:, 1], uv[:, 2]
    return 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1]))


def raster_uv(uv, size, attr=None, ids=None):
    """Triangles drawn into a size x size texel grid (a texel counts when its centre is inside).
    Returns (count per texel, attribute image or None, id image or None). attr (T,3,k) is interpolated; ids (T,) is
    written flat (-1 where nothing is)."""
    count = np.zeros((size, size), np.int16)
    out = np.zeros((size, size, attr.shape[2]), np.float32) if attr is not None else None
    idimg = np.full((size, size), -1, np.int32) if ids is not None else None
    p = uv.astype(np.float64) * size
    lo = np.floor(p.min(axis=1)).astype(int)
    hi = np.ceil(p.max(axis=1)).astype(int)
    for t in range(len(p)):
        x0, y0 = max(lo[t, 0], 0), max(lo[t, 1], 0)
        x1, y1 = min(hi[t, 0], size), min(hi[t, 1], size)
        if x1 <= x0 or y1 <= y0:
            continue
        (ax, ay), (bx, by), (cx, cy) = p[t]
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        xs = np.arange(x0, x1) + 0.5
        ys = np.arange(y0, y1) + 0.5
        gx, gy = np.meshgrid(xs, ys)
        w0 = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / d
        w1 = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / d
        w2 = 1.0 - w0 - w1
        inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not inside.any():
            continue
        count[y0:y1, x0:x1] += inside
        if out is not None:
            val = w0[..., None] * attr[t, 0] + w1[..., None] * attr[t, 1] + w2[..., None] * attr[t, 2]
            out[y0:y1, x0:x1][inside] = val[inside]
        if idimg is not None:
            idimg[y0:y1, x0:x1][inside] = ids[t]
    return count, out, idimg


def uv_islands(mesh, uv_layer=None):
    """Island id per polygon: polygons joined by a mesh edge whose two UV corners agree on both sides."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    layer = (bm.loops.layers.uv.get(uv_layer) if uv_layer else None) or bm.loops.layers.uv.active
    parent = list(range(len(bm.faces)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    if layer is not None:
        for e in bm.edges:
            if len(e.link_loops) != 2:
                continue
            l1, l2 = e.link_loops
            a1, b1 = l1[layer].uv, l1.link_loop_next[layer].uv
            b2, a2 = l2[layer].uv, l2.link_loop_next[layer].uv      # the second face runs the edge the other way
            if (a1 - a2).length < 1e-5 and (b1 - b2).length < 1e-5:
                ra, rb = find(l1.face.index), find(l2.face.index)
                if ra != rb:
                    parent[rb] = ra
    roots = {}
    ids = np.array([roots.setdefault(find(i), len(roots)) for i in range(len(bm.faces))], np.int32)
    bm.free()
    return ids


def silhouette_iou(a, b, px):
    """Smallest IoU of two meshes' filled outlines over the three axis views, the taller side px pixels."""
    ca = mesh_arrays(a.data)[0]
    cb = mesh_arrays(b.data)[0]
    lo = np.minimum(ca.reshape(-1, 3).min(0), cb.reshape(-1, 3).min(0))
    hi = np.maximum(ca.reshape(-1, 3).max(0), cb.reshape(-1, 3).max(0))
    span = float(max(hi - lo)) or 1.0
    worst = 1.0
    for axes in ((0, 2), (1, 2), (0, 1)):
        masks = []
        for c in (ca, cb):
            uv = (c[..., axes] - lo[list(axes)]) / span
            masks.append(raster_uv(uv, px)[0] > 0)
        union = (masks[0] | masks[1]).sum()
        if union:
            worst = min(worst, float((masks[0] & masks[1]).sum()) / float(union))
    return worst


def surface_points(co, n, seed=0):
    """n points spread over triangles co (T,3,3) by area (the same points for the same mesh and seed)."""
    area = tri_area(co).astype(np.float64)
    if area.sum() <= 0:
        return co.reshape(-1, 3)
    rng = np.random.default_rng(seed)
    t = rng.choice(len(co), size=n, p=area / area.sum())
    r1, r2 = np.sqrt(rng.random(n))[:, None], rng.random(n)[:, None]
    return (1 - r1) * co[t, 0] + r1 * (1 - r2) * co[t, 1] + r1 * r2 * co[t, 2]


def surface_distance(a, b, n=20000):
    """How far two meshes' surfaces are apart, both ways (points on each to the nearest point on the other), as a
    share of a's bounding-box diagonal: {'p99', 'max'} (max is the Hausdorff distance of the samples)."""
    from mathutils.bvhtree import BVHTree
    out = []
    ca, cb = mesh_arrays(a.data)[0], mesh_arrays(b.data)[0]
    lo, hi = ca.reshape(-1, 3).min(0), ca.reshape(-1, 3).max(0)
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    for src, dst in ((ca, b), (cb, a)):
        tree = BVHTree.FromPolygons([v.co.copy() for v in dst.data.vertices], [tuple(p.vertices) for p in dst.data.polygons])
        for p in surface_points(src, n):
            hit = tree.find_nearest(Vector(p.tolist()))
            out.append(hit[3] if hit[0] is not None else 0.0)
    d = np.array(out) / diag
    return {'p99': round(float(np.percentile(d, 99)), 4), 'max': round(float(d.max()), 4)}


def up_down_light(alb, co, uv, sel=None):
    """Area-weighted luminance of up-facing over down-facing faces sampled from an albedo (baked light in a scan:
    gate G16), or None when either side has under 2% of the area."""
    nrm = np.cross(co[:, 1] - co[:, 0], co[:, 2] - co[:, 0])
    nz = nrm[:, 2] / np.maximum(np.linalg.norm(nrm, axis=1), 1e-12)
    area = tri_area(co)
    sel = np.ones(len(co), bool) if sel is None else sel
    h, w = alb.shape[:2]
    cuv = uv.mean(axis=1)
    tx = np.clip((cuv[:, 0] % 1.0 * w).astype(int), 0, w - 1)
    ty = np.clip((cuv[:, 1] % 1.0 * h).astype(int), 0, h - 1)
    lum = luma(to_linear(alb[ty, tx, :3]))
    up, down = sel & (nz > 0.7), sel & (nz < -0.7)
    if area[up].sum() <= 0.02 * area[sel].sum() or area[down].sum() <= 0.02 * area[sel].sum():
        return None
    return float((lum[up] * area[up]).sum() / area[up].sum()) / max(float((lum[down] * area[down]).sum() / area[down].sum()), 1e-4)


# --- restyle (the game's Docs/ModelStyle.json applied to a texture set) ---------------------------------------------

def palette_weights(ref, pal):
    """How much each palette colour owns each region (ref, Oklab): (w (h, w, n) summing to 1, palette in Oklab).
    Coloured regions go to the palette colours of their hue family, and among those to the one nearest in lightness
    and chroma (a brown crate to the palette's wood, not to the orange accent of the same hue); neutral regions go to
    the palette's greys by lightness."""
    p = oklab(np.array(pal, np.float32))                                  # (n, 3)
    pc = np.hypot(p[:, 1], p[:, 2])
    ph = np.arctan2(p[:, 2], p[:, 1])
    c = np.hypot(ref[..., 1], ref[..., 2])
    hue = np.arctan2(ref[..., 2], ref[..., 1])
    chroma = pc > 0.04
    dl = ref[..., None, 0] - p[:, 0]
    w_col = np.zeros(ref.shape[:2] + (len(p),), np.float32)
    w_grey = np.zeros_like(w_col)
    if chroma.any():
        dh = np.angle(np.exp(1j * (hue[..., None] - ph)))
        near = np.exp(-(dl / 0.22) ** 2 - ((c[..., None] - pc) / 0.10) ** 2)
        w_col = np.where(chroma, np.exp(-(dh / math.radians(24)) ** 2) * (0.02 + near), 0.0) + 1e-9
        w_col /= w_col.sum(axis=-1, keepdims=True)
    if (~chroma).any():
        w_grey = np.where(~chroma, np.exp(-(dl / 0.18) ** 2), 0.0) + 1e-9
        w_grey /= w_grey.sum(axis=-1, keepdims=True)
    # sharpened: a brown between the orange and the red of a palette goes to one of them, never to their average
    # (an average is a colour the palette does not have); region borders stay soft because ref is blurred
    w_col, w_grey = w_col ** 6, w_grey ** 6
    w_col /= np.maximum(w_col.sum(axis=-1, keepdims=True), 1e-30)
    w_grey /= np.maximum(w_grey.sum(axis=-1, keepdims=True), 1e-30)
    # neutral regions (Oklab chroma under 0.03: concrete, steel, plaster) to the greys, coloured ones (over 0.055:
    # wood, paint) to the hues; a narrow blend between, so few texels sit between two palette colours
    t = np.clip((c - 0.03) / 0.025, 0, 1)
    t = (t * t * (3 - 2 * t))[..., None]
    if not chroma.any():
        t = np.zeros_like(t)
    elif not (~chroma).any():
        t = np.ones_like(t)
    return w_grey * (1 - t) + w_col * t, p


def restyle_albedo(alb, style, height=None, wrap=True):
    """alb (h,w,3) sRGB-encoded -> restyled: low-pass (grime out, `detail` of it put back), each region moved toward
    the palette colour that owns it: hue and chroma by palette_mix; lightness so that each palette colour's regions
    take its lightness on average (by palette_mix) and keep `keep_value` of their own light and dark around it.
    Then grade, height gradient, posterise. palette_mix 1 with keep_value 0 gives the palette colours themselves
    under the kept detail. A material keeps its identity only as far as the palette has a tone for it (`style`
    warns when wood, stone or metal tones are missing)."""
    r = style['restyle']
    size = alb.shape[0]
    lab = oklab(alb[..., :3])
    radius = r['blur'] * size
    smooth = box_blur(lab, radius, wrap) if radius >= 1 else lab
    detail = lab - smooth
    base = smooth.copy()
    pal = [hex_rgb(c) for c in style.get('palette') or []]
    k = float(np.clip(r['palette_mix'], 0.0, 1.0))
    if pal and k > 0:
        keep = float(np.clip(r['keep_value'], 0.0, 1.0))
        ref = box_blur(smooth, max(radius, size / 256), wrap)             # regions, never single texels
        w, p = palette_weights(ref, pal)
        own = w.reshape(-1, len(p))
        mean_l = (own * ref[..., 0].reshape(-1, 1)).sum(0) / np.maximum(own.sum(0), 1e-6)    # each colour's regions, now
        target_ab = w @ p[:, 1:]
        target_l = (w * (p[:, 0] + keep * (ref[..., None, 0] - mean_l))).sum(-1)
        base[..., 1:] += (target_ab - ref[..., 1:]) * k
        base[..., 0] += (target_l - ref[..., 0]) * k
    lab = base + detail * r['detail']
    lab[..., 1:] *= r['saturation']
    lab[..., 0] = (lab[..., 0] - 0.5) * r['contrast'] + 0.5
    lab[..., 0] *= r['brightness']
    if height is not None and r['gradient']:
        lab[..., 0] *= 1.0 + r['gradient'] * (2.0 * height - 1.0)
    if r['posterise']:
        n = int(r['posterise'])
        lab[..., 0] = (np.floor(np.clip(lab[..., 0], 0, 0.9999) * n) + 0.5) / n
    return np.clip(oklab_inv(lab.astype(np.float32)), 0, 1)


def restyle_smoothness(s, style, wrap=True):
    """Broad flat smoothness regions: scratches and grain out. A surface that is one material becomes one value."""
    r = style['restyle']
    n = int(r['smoothness_levels'])
    if n > 0:
        size = s.shape[0]
        b = box_blur(s[..., None], max(2, size / 64), wrap)[..., 0]
        lo, hi = np.percentile(b, 5), np.percentile(b, 95)
        if hi - lo < 0.2 or n == 1:
            s = np.full_like(s, float(np.median(b)))
        else:
            q = np.round(np.clip((b - lo) / (hi - lo), 0, 1) * (n - 1)) / (n - 1)
            s = box_blur((lo + q * (hi - lo))[..., None], max(1, size / 256), wrap)[..., 0]    # soft region borders
    return np.clip(s * r['smoothness_scale'], 0, 1)


def restyle_normal(nrm, style, wrap=True):
    r = style['restyle']
    k = r['normal_strength']
    if k == 1.0:
        return nrm
    v = nrm[..., :3] * 2.0 - 1.0
    radius = r['blur'] * nrm.shape[0]
    if radius >= 1:
        v = box_blur(v, radius * 0.5, wrap)        # bevels and panel breaks stay, grain goes
    v[..., :2] *= k
    v[..., 2] = np.maximum(v[..., 2], 1e-3)
    v /= np.linalg.norm(v, axis=-1, keepdims=True)
    return v * 0.5 + 0.5


def restyle_set(maps, style, height=None, wrap=True):
    """maps: {'albedo','normal','metallic','smoothness','ao','emission','alpha'} arrays (any may be None), all one
    size, restyled as the profile says. Returns the same keys."""
    if neutral(style):
        return maps
    r = style['restyle']
    out = dict(maps)
    out['albedo'] = restyle_albedo(maps['albedo'], style, height, wrap)
    if maps.get('normal') is not None:
        out['normal'] = restyle_normal(maps['normal'], style, wrap)
    if maps.get('smoothness') is not None:
        out['smoothness'] = restyle_smoothness(maps['smoothness'], style, wrap)
    if maps.get('metallic') is not None:
        m = np.clip(maps['metallic'] * r['metallic_scale'], 0, 1)
        out['metallic'] = (m >= 0.5).astype(np.float32) if r.get('metallic_snap') else m
    if maps.get('ao') is not None:
        out['ao'] = 1.0 - (1.0 - maps['ao']) * r['ao_strength']
    return out


def pack_mask(metallic, ao, smoothness, shape):
    """R metallic, G occlusion, B 0, A smoothness: one texture for URP Lit's _MetallicGlossMap (R, A) and
    _OcclusionMap (G). shape = (height, width)."""
    m = np.zeros((shape[0], shape[1], 4), np.float32)
    m[..., 0] = 0.0 if metallic is None else metallic
    m[..., 1] = 1.0 if ao is None else ao
    m[..., 3] = 0.5 if smoothness is None else smoothness
    return m


def write_material(folder, kit_name, name, maps, style, kind='unique', props=None, cover=None):
    """Writes T_<Kit>_<Name>_BaseMap|Normal|Mask|Emission.png and M_<Kit>_<Name>.material.json; returns the sidecar.
    kind: unique (one asset's own UVs) | tiling (UVs in metres) | palette | trim. cover: the texels the mesh uses
    (for the albedo statistics kept in the sidecar)."""
    base = f'{kit_name}_{name}'
    alb = maps['albedo']
    size = max(alb.shape[:2])
    files = {}
    if maps.get('alpha') is not None:
        alb = np.concatenate([alb[..., :3], maps['alpha'][..., None]], axis=-1)
    write_png(os.path.join(folder, f'T_{base}_BaseMap.png'), alb)
    files['base_map'] = f'T_{base}_BaseMap.png'
    if maps.get('normal') is not None:
        write_png(os.path.join(folder, f'T_{base}_Normal.png'), maps['normal'][..., :3])
        files['normal_map'] = f'T_{base}_Normal.png'
    if any(maps.get(k) is not None for k in ('metallic', 'smoothness', 'ao')):
        write_png(os.path.join(folder, f'T_{base}_Mask.png'), pack_mask(maps.get('metallic'), maps.get('ao'), maps.get('smoothness'), alb.shape[:2]))
        files['mask_map'] = f'T_{base}_Mask.png'
    em = maps.get('emission')
    if em is not None and float(em.max()) > 0.004:
        write_png(os.path.join(folder, f'T_{base}_Emission.png'), em[..., :3])
        files['emission_map'] = f'T_{base}_Emission.png'
    m = style.get('material', {})
    stats = albedo_stats(alb, style.get('palette'), cover) if kind != 'palette' else None
    side = {
        'schema': SCHEMA_MATERIAL, 'name': f'M_{base}', 'kit': kit_name, 'kind': kind,
        'shader': m.get('shader') or 'Universal Render Pipeline/Lit',
        'base_map': files.get('base_map', ''), 'normal_map': files.get('normal_map', ''),
        'mask_map': files.get('mask_map', ''), 'emission_map': files.get('emission_map', ''),
        'base_color': [1, 1, 1, 1], 'metallic': 0.0, 'smoothness': 0.5, 'bump_scale': 1.0, 'occlusion': 1.0,
        'emission_color': [1, 1, 1] if 'emission_map' in files else [0, 0, 0], 'emission_intensity': 1.0,
        'alpha_clip': maps.get('alpha') is not None, 'cutoff': 0.5, 'double_sided': False,
        'tiling': [1.0, 1.0], 'size_px': size, 'max_px_pc': size, 'max_px_mobile': max(32, size // 2),
        'filter': m.get('filter', 'trilinear'), 'mipmaps': True, 'aniso': 4 if kind == 'tiling' else 1,
        'floats': m.get('floats', {}), 'colors': m.get('colors', {}),
        'style_hash': style_hash(style),
    }
    if stats:
        side['style_stats'] = stats                  # what the albedo measured as written (gate G23 reads built ones)
    side.update(props or {})
    # JsonUtility reads no dictionaries: the override table goes out as two lists
    side['float_names'], side['float_values'] = list(side['floats'].keys()), [float(v) for v in side['floats'].values()]
    side['color_names'] = list(side['colors'].keys())
    side['color_values'] = [' '.join(str(x) for x in v) if not isinstance(v, str) else v for v in side['colors'].values()]
    write_json(os.path.join(folder, f'M_{base}.material.json'), side)
    return side


# --- scene and parts --------------------------------------------------------------------------------------------------

def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.unit_settings.system = 'METRIC'
    s.unit_settings.scale_length = 1.0
    return s


def snap(v, grid):
    """A number or a vector to the nearest multiple of grid."""
    if isinstance(v, (int, float)):
        return round(v / grid) * grid
    return type(v)(round(x / grid) * grid for x in v)


def link(obj):
    bpy.context.scene.collection.objects.link(obj)
    return obj


def new_object(name, bm):
    me = bpy.data.meshes.new(name)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    return link(bpy.data.objects.new(name, me))


def box(name, size, loc=(0, 0, 0), anchor='base'):
    """A box of size (x, y, z) m. anchor: 'base' = loc is the centre of its bottom, 'center', 'corner' = min corner."""
    sx, sy, sz = size
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    off = {'base': (0, 0, sz / 2), 'center': (0, 0, 0), 'corner': (sx / 2, sy / 2, sz / 2)}[anchor]
    for v in bm.verts:
        v.co = Vector((v.co.x * sx + off[0] + loc[0], v.co.y * sy + off[1] + loc[1], v.co.z * sz + off[2] + loc[2]))
    return new_object(name, bm)


def cylinder(name, radius, height, segments=24, loc=(0, 0, 0), radius_top=None, axis='z'):
    """A capped cylinder or cone frustum standing on loc (axis 'z'), or lying along 'x' / 'y' centred on loc."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments, radius1=radius,
                          radius2=radius if radius_top is None else radius_top, depth=height)
    for v in bm.verts:
        x, y, z = v.co
        if axis == 'z':
            v.co = Vector((x + loc[0], y + loc[1], z + height / 2 + loc[2]))
        elif axis == 'x':
            v.co = Vector((z + loc[0], y + loc[1], x + loc[2]))
        else:
            v.co = Vector((x + loc[0], z + loc[1], y + loc[2]))
    if axis != 'z':                     # swapping two axes mirrors the mesh: its faces would point inward
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    return new_object(name, bm)


def prism(name, profile, depth, loc=(0, 0, 0)):
    """A closed XZ profile [(x, z), ...] (counter-clockwise seen from -Y) extruded `depth` along Y, centred in Y."""
    bm = bmesh.new()
    front = [bm.verts.new((x + loc[0], -depth / 2 + loc[1], z + loc[2])) for x, z in profile]
    back = [bm.verts.new((x + loc[0], depth / 2 + loc[1], z + loc[2])) for x, z in profile]
    bm.faces.new(front)
    bm.faces.new(list(reversed(back)))
    n = len(profile)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((front[j], front[i], back[i], back[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return new_object(name, bm)


def lathe(name, profile, segments=24, loc=(0, 0, 0)):
    """A profile [(radius, z), ...] from bottom to top turned around Z. A radius of 0 at either end closes it on the
    axis; otherwise the end is capped flat."""
    bm = bmesh.new()
    rings = []
    for r, z in profile:
        if r <= 1e-6:
            rings.append([bm.verts.new((loc[0], loc[1], z + loc[2]))])
        else:
            rings.append([bm.verts.new((loc[0] + r * math.cos(2 * math.pi * i / segments),
                                        loc[1] + r * math.sin(2 * math.pi * i / segments), z + loc[2])) for i in range(segments)])
    for a, b in zip(rings, rings[1:]):
        for i in range(segments):
            j = (i + 1) % segments
            if len(a) == 1 and len(b) == 1:
                continue
            if len(a) == 1:
                bm.faces.new((a[0], b[j], b[i]))
            elif len(b) == 1:
                bm.faces.new((a[i], a[j], b[0]))
            else:
                bm.faces.new((a[i], a[j], b[j], b[i]))
    if len(rings[0]) > 1:
        bm.faces.new(list(reversed(rings[0])))
    if len(rings[-1]) > 1:
        bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return new_object(name, bm)


def active(obj):
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def join(objs, name):
    """One object from several, shells left as they are (material slots kept). Use union() instead when parts
    overlap or share a plane: joined parts keep their hidden faces, and two faces in one plane flicker."""
    objs = [o for o in objs if o is not None]
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    obj.name = name
    obj.data.name = name
    apply_transforms(obj)
    return obj


def duplicate(obj, name):
    new = obj.copy()
    new.data = obj.data.copy()
    new.name = name
    new.data.name = name
    return link(new)


def apply_transforms(obj):
    """Bakes the object's transform into its mesh: location 0, rotation 0, scale 1. A location or rotation a script
    just set counts: the world matrix is brought up to date first."""
    bpy.context.view_layer.update()
    m = obj.matrix_world.copy()
    obj.data.transform(m)
    obj.matrix_world.identity()
    if m.determinant() < 0:
        obj.data.flip_normals()
    obj.data.update()


def apply_modifiers(obj):
    active(obj)
    for m in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)


def cut(obj, cutter, keep_cutter=False):
    """Boolean difference: obj minus cutter."""
    m = obj.modifiers.new('cut', 'BOOLEAN')
    m.operation = 'DIFFERENCE'
    m.object = cutter
    m.solver = 'EXACT'
    for mat in cutter.data.materials:               # the cut's inner faces take the cutter's paint
        if mat.name not in [x.name for x in obj.data.materials]:
            obj.data.materials.append(mat)
    apply_modifiers(obj)
    if not keep_cutter:
        bpy.data.objects.remove(cutter, do_unlink=True)
    return tidy(obj)


def union(objs, name):
    """One closed shell from overlapping parts (boolean union): no hidden inner faces, paints kept per face."""
    base = objs[0]
    for o in objs[1:]:
        for mat in o.data.materials:
            if mat.name not in [m.name for m in base.data.materials]:
                base.data.materials.append(mat)
        m = base.modifiers.new('union', 'BOOLEAN')
        m.operation = 'UNION'
        m.object = o
        m.solver = 'EXACT'
        m.material_mode = 'TRANSFER'
        apply_modifiers(base)
        bpy.data.objects.remove(o, do_unlink=True)
    base.name = base.data.name = name
    apply_transforms(base)
    return tidy(base)


def tidy(obj):
    """After booleans: faces in one plane with one paint become one face, points left in the middle of straight edges
    go."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(0.5), verts=bm.verts, edges=bm.edges, delimit={'MATERIAL'})
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return obj


def cleanup(obj, merge=1e-4):
    """Welds doubles, drops loose geometry and zero-area faces, makes normals point out."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=merge)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-6)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return obj


EDGE_ATTR = 'forge_edge'      # per face: +1 chamfer on a convex edge, -1 fillet in a crease, 0 elsewhere


def bevel_wn(obj, width=0.015, segments=1, angle=30.0, flat=False, creases=False):
    """The mid-poly finish: chamfer every convex edge sharper than `angle` degrees (creases=True: the concave ones
    too), triangulate, then weighted normals so the large faces shade flat and the chamfers carry the highlight.
    Chamfer faces are tagged (face attribute forge_edge) so the palette and the bake can light them.
    flat=True keeps hard facets instead (faceted and low-poly styles)."""
    cleanup(obj)
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    if width > 0 and not flat:
        tag = bm.faces.layers.float.get(EDGE_ATTR) or bm.faces.layers.float.new(EDGE_ATTR)
        limit = math.radians(angle)
        edges = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > limit and (creases or e.is_convex)]
        made = bmesh.ops.bevel(bm, geom=edges, offset=width, offset_type='OFFSET', segments=segments, profile=0.5,
                               affect='EDGES', clamp_overlap=True)['faces'] if edges else []
        new = set(made)
        todo = []
        for f in made:
            votes = [1 if e.is_convex else -1 for e in f.edges
                     if len(e.link_faces) == 2 and any(g not in new for g in e.link_faces) and e.calc_face_angle(0.0) > 1e-3]
            if votes:
                f[tag] = 1.0 if sum(votes) >= 0 else -1.0
            else:
                todo.append(f)
        for f in todo:                         # corner and inner faces take their neighbours' sign
            near = [g[tag] for e in f.edges for g in e.link_faces if g is not f and g in new and g[tag] != 0.0]
            f[tag] = (1.0 if sum(near) >= 0 else -1.0) if near else 1.0
    # triangles now, so no later step can make a zero-area one out of an n-gon with points in a line
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    for _ in range(4):
        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3], quad_method='BEAUTY', ngon_method='BEAUTY')
        thin = [f for f in bm.faces if f.calc_area() < 1e-9]
        if not thin:
            break
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-5)
        thin = [f for f in bm.faces if f.is_valid and f.calc_area() < 1e-9]
        if thin:                                # a sliver between three points in a line: give it to its long edge's neighbour
            for f in thin:
                if not f.is_valid:
                    continue
                e = max(f.edges, key=lambda e: e.calc_length())
                if len(e.link_faces) == 2:
                    bmesh.ops.dissolve_edges(bm, edges=[e], use_verts=False)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    # dissolving slivers can leave a face wound against its neighbours: wind every shell outward again
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    # an unchamfered concave edge sharper than 60 degrees (a room's inner corner) stays a hard edge: weighted
    # normals must not blend a wall into the floor it meets
    bm.edges.index_update()
    sharp = [e.index for e in bm.edges if len(e.link_faces) == 2 and not e.is_convex and e.calc_face_angle(0.0) > math.radians(60)]
    bm.to_mesh(me)
    bm.free()
    if flat:
        me.shade_flat()
        return obj
    me.shade_smooth()
    if sharp:
        attr = me.attributes.get('sharp_edge') or me.attributes.new('sharp_edge', 'BOOLEAN', 'EDGE')
        flags = np.zeros(len(me.edges), bool)
        flags[sharp] = True
        attr.data.foreach_set('value', flags)
    w = obj.modifiers.new('weighted', 'WEIGHTED_NORMAL')
    w.mode = 'FACE_AREA'
    w.weight = 100
    w.keep_sharp = True
    apply_modifiers(obj)
    return obj


def edge_tags(mesh):
    """forge_edge per polygon as an array (zeros when the mesh was never bevelled)."""
    out = np.zeros(len(mesh.polygons), np.float32)
    a = mesh.attributes.get(EDGE_ATTR)
    if a is not None and a.domain == 'FACE' and len(a.data) == len(out):
        a.data.foreach_get('value', out)
    return out


def weighted_normals(obj, angle=35.0):
    """Weighted normals again after a decimate, with edges sharper than `angle` kept hard."""
    me = obj.data
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(angle))
    w = obj.modifiers.new('weighted', 'WEIGHTED_NORMAL')
    w.mode = 'FACE_AREA'
    w.weight = 100
    w.keep_sharp = True
    apply_modifiers(obj)
    return obj


def triangulate(obj):
    m = obj.modifiers.new('tri', 'TRIANGULATE')
    m.quad_method = 'FIXED'
    m.ngon_method = 'BEAUTY'
    m.keep_custom_normals = True
    apply_modifiers(obj)
    return obj


def set_pivot(obj, pivot='base'):
    """Moves the mesh so the object's origin is at the centre of its base ('base'), its min corner ('corner') or left
    where it is ('keep')."""
    if pivot == 'keep':
        return obj
    lo, hi = bounds(obj)
    obj.data.transform(Matrix.Translation(-pivot_offset(lo, hi, pivot)))
    obj.data.update()
    return obj


def pivot_offset(lo, hi, pivot):
    """Where the origin goes: 'base' centre of the bottom (props, walls), 'top' centre of the top (floors: the walked
    surface at height 0), 'corner' the min corner, 'keep' where the script left it."""
    cx, cy = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2
    return {'base': Vector((cx, cy, lo.z)), 'top': Vector((cx, cy, hi.z)), 'corner': Vector(lo), 'keep': Vector()}[pivot]


def bounds(obj):
    co = np.empty(len(obj.data.vertices) * 3, np.float32)
    obj.data.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    return Vector(co.min(axis=0).tolist()), Vector(co.max(axis=0).tolist())


def tri_count(obj):
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


# --- UVs --------------------------------------------------------------------------------------------------------------

def uv_layer(obj, name='UVMap'):
    me = obj.data
    return me.uv_layers.get(name) or me.uv_layers.new(name=name)


def uv_box(obj, metres=1.0):
    """Tiling UVs: every face projected along its dominant axis, 1 UV unit = `metres` (pair with a tiling material
    whose sidecar tiling is 1 / its real size)."""
    me = obj.data
    layer = uv_layer(obj)
    for poly in me.polygons:
        n = poly.normal
        a = max(range(3), key=lambda i: abs(n[i]))
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            u, v = ((co.y, co.z) if a == 0 else (co.x, co.z) if a == 1 else (co.x, co.y))
            if (a == 0 and n.x < 0) or (a == 1 and n.y > 0):
                u = -u
            layer.uv[li].vector = (u / metres, v / metres)
    return obj


def uv_unwrap(obj, angle=66.0, margin=0.02):
    """Unique UVs for a baked or painted texture: Smart UV Project, islands at one density, packed into 0..1."""
    uv_layer(obj)
    active(obj)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle), island_margin=margin, area_weight=0.0,
                             correct_aspect=True, scale_to_bounds=False)
    bpy.ops.uv.average_islands_scale()
    try:                                    # islands nested into each other's holes (frames, rings)
        bpy.ops.uv.pack_islands(shape_method='CONCAVE', margin_method='FRACTION', margin=margin * 0.5, rotate=True)
    except TypeError:
        bpy.ops.uv.pack_islands(margin=margin, rotate=True)
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj


def uv_trim(obj, strips, metres=1.0, pick=None):
    """Trim-sheet UVs. strips: {'name': (v0, v1)} bands of the sheet (0..1, full width, tiling along U). Each face goes
    to the strip pick(face) names (default: its material's name): its long direction runs along U at 1 UV unit =
    `metres`, its short direction fills the band."""
    me = obj.data
    layer = uv_layer(obj)
    for poly in me.polygons:
        key = pick(poly) if pick else me.materials[poly.material_index].name.split(':')[-1]
        if key not in strips:
            continue
        v0, v1 = strips[key]
        n = poly.normal
        up = Vector((0, 0, 1)) if abs(n.z) < 0.9 else Vector((0, 1, 0))
        t = n.cross(up).normalized()
        b = n.cross(t).normalized()
        pts = [me.vertices[me.loops[li].vertex_index].co for li in poly.loop_indices]
        ts, bs = [p.dot(t) for p in pts], [p.dot(b) for p in pts]
        if max(bs) - min(bs) > max(ts) - min(ts):
            ts, bs = bs, ts
        lo, span = min(bs), max(max(bs) - min(bs), 1e-6)
        for li, tt, bb in zip(poly.loop_indices, ts, bs):
            layer.uv[li].vector = (tt / metres, v0 + (bb - lo) / span * (v1 - v0))
    return obj


class Palette:
    """Named paints for a kit: name -> hex or (hex, metallic, smoothness[, emission]). paint() tags a part; then
    either map_uvs() (one tiny gradient-palette texture for the whole kit: no bake, no texel density) or bake()
    (unique UVs and baked maps per asset: colour regions, AO, edge light, gradient)."""
    COLUMN = 8      # texels per colour column
    HEIGHT = 64

    def __init__(self, K, paints, name='Palette', gradient=None, edge=0.25, props=None):
        self.K = K
        self.props = dict(props or {})   # extra material sidecar keys for the palette set (another shader, say)
        self.name = name
        self.paints = {}
        for key, v in paints.items():
            v = (v,) if isinstance(v, str) else tuple(v)
            self.paints[key] = {'hex': v[0], 'metallic': v[1] if len(v) > 1 else 0.0,
                                'smoothness': v[2] if len(v) > 2 else 0.5, 'emission': v[3] if len(v) > 3 else 0.0}
        self.keys = list(self.paints)
        self.gradient = K.style['restyle']['gradient'] if gradient is None else gradient
        self.edge = edge            # how much lighter and smoother chamfer faces are (0 = off)
        self.side = None

    def paint(self, obj, key):
        """All faces of a part take this paint (join parts afterwards)."""
        if key not in self.paints:
            raise KeyError(f'no paint "{key}" in the palette: {", ".join(self.keys)}')
        mat = bpy.data.materials.get('PAL:' + key) or bpy.data.materials.new('PAL:' + key)
        mat.diffuse_color = (*to_linear(hex_rgb(self.paints[key]['hex'])), 1.0)
        obj.data.materials.clear()
        obj.data.materials.append(mat)
        for p in obj.data.polygons:
            p.material_index = 0
        return obj

    def _key(self, obj, poly):
        return obj.data.materials[poly.material_index].name.split(':', 1)[-1].split('.')[0]

    def write(self):
        """The kit's palette texture set and material sidecar (written once). Two columns per paint: the paint, and
        the paint a little lighter and smoother for chamfer faces."""
        if self.side:
            return self.side
        n = len(self.keys) * 2
        w = max(16, 1 << math.ceil(math.log2(n * self.COLUMN)))
        h = self.HEIGHT
        ramp = np.linspace(-1.0, 1.0, h, dtype=np.float32) * self.gradient
        alb = np.zeros((h, w, 3), np.float32)
        metal = np.zeros((h, w), np.float32)
        smooth = np.full((h, w), 0.5, np.float32)
        emis = np.zeros((h, w, 3), np.float32)
        for i, key in enumerate(self.keys):
            p = self.paints[key]
            for edge in (0, 1):
                lab = np.repeat(oklab(hex_rgb(p['hex']))[None, :], h, axis=0)
                lab[:, 0] = lab[:, 0] * (1.0 + ramp) + (self.edge * 0.25 if edge else 0.0)
                c = i * 2 + edge
                x0, x1 = c * self.COLUMN, (c + 1) * self.COLUMN if c < n - 1 else w
                alb[:, x0:x1] = clamp_albedo(np.clip(oklab_inv(lab), 0, 1))[:, None, :]
                metal[:, x0:x1] = p['metallic']
                smooth[:, x0:x1] = min(1.0, p['smoothness'] + (self.edge * 0.3 if edge else 0.0))
                if p['emission'] > 0:
                    emis[:, x0:x1] = hex_rgb(p['hex'])
        glow = max([p['emission'] for p in self.paints.values()] + [0.0])
        self.width = w
        self.side = write_material(self.K.out, self.K.kit, self.name,
                                   {'albedo': alb, 'metallic': metal, 'smoothness': smooth, 'ao': np.ones((h, w), np.float32),
                                    'emission': emis if glow > 0 else None},
                                   self.K.style, kind='palette',
                                   props=dict({'mipmaps': False, 'filter': 'bilinear', 'emission_intensity': glow or 1.0,
                                               'max_px_mobile': w, 'max_px_pc': max(w, h)}, **self.props))
        return self.side

    def map_uvs(self, obj, height=None):
        """Palette UVs: each face corner goes to its paint's column (chamfer faces to the lighter one), at the height
        of its vertex, so every colour runs dark to light from the asset's foot to its top; height = (z0, z1) fixes
        the range for a whole kit. Leaves the object with one material slot, the kit's palette material."""
        side = self.write()
        me = obj.data
        lo, hi = bounds(obj)
        z0, z1 = height if height else (lo.z, hi.z)
        layer = uv_layer(obj)
        gut = 2.0 / self.HEIGHT
        tags = edge_tags(me)
        for poly in me.polygons:
            c = self.keys.index(self._key(obj, poly)) * 2 + (1 if tags[poly.index] > 0 else 0)
            u = (c + 0.5) * self.COLUMN / self.width
            for li in poly.loop_indices:
                z = me.vertices[me.loops[li].vertex_index].co.z
                t = min(1.0, max(0.0, (z - z0) / max(z1 - z0, 1e-6)))
                layer.uv[li].vector = (u, gut + t * (1.0 - 2.0 * gut))
        single_material(obj, side['name'][2:])
        return side

    def bake(self, obj, name, size=1024, samples=32, edge=None, ao_in_albedo=None, margin=None, unwrap=True, dirt=0.0,
             dirt_height=0.35, ao_distance=None):
        """Unique UVs and baked maps for one asset: base colour from the paints with the height gradient, AO, lighter
        and smoother chamfers (edge = strength, default the palette's), and the paints' metallic, smoothness and
        emission. Writes T_<Kit>_<Name>_*.png and the material sidecar; leaves the object with that one slot."""
        K = self.K
        edge = self.edge if edge is None else edge
        if unwrap:
            uv_unwrap(obj)
        scene = bpy.context.scene
        scene.render.engine = 'CYCLES'
        scene.cycles.device = 'CPU'
        scene.cycles.samples = samples
        scene.cycles.use_denoising = False
        scene.render.bake.margin = margin if margin is not None else max(4, size // 128)
        scene.render.bake.use_clear = True
        scene.render.bake.target = 'IMAGE_TEXTURES'
        if ao_distance:                     # contact shadow, not a room's worth of darkness
            if scene.world is None:
                scene.world = bpy.data.worlds.new('forge_bake_world')
            scene.world.light_settings.distance = ao_distance
        scene.render.bake.use_selected_to_active = False
        img = bpy.data.images.new('forge_bake', size, size, alpha=False, float_buffer=True)
        img.colorspace_settings.name = 'Non-Color'
        lo, hi = bounds(obj)
        trees = []
        for mat in obj.data.materials:
            p = self.paints[mat.name.split(':', 1)[-1].split('.')[0]]
            if mat.node_tree is None:
                mat.use_nodes = True
            nt = mat.node_tree
            nt.nodes.clear()
            tex = nt.nodes.new('ShaderNodeTexImage')
            tex.image = img
            out = nt.nodes.new('ShaderNodeOutputMaterial')
            emit = nt.nodes.new('ShaderNodeEmission')
            diff = nt.nodes.new('ShaderNodeBsdfDiffuse')
            attr = nt.nodes.new('ShaderNodeAttribute')
            attr.attribute_type = 'GEOMETRY'
            attr.attribute_name = EDGE_ATTR
            nt.nodes.active = tex
            trees.append((nt, out, emit, diff, attr, p))
        active(obj)

        def run(kind, setup):
            for nt, out, emit, diff, attr, p in trees:
                for l in list(out.inputs['Surface'].links) + list(emit.inputs['Color'].links):
                    nt.links.remove(l)
                setup(nt, out, emit, diff, attr, p)
            bpy.ops.object.bake(type=kind)
            px = np.empty(size * size * 4, np.float32)
            img.pixels.foreach_get(px)
            return px.reshape(size, size, 4)[..., :3].copy()

        def flat(value):
            def setup(nt, out, emit, diff, attr, p):
                emit.inputs['Color'].default_value = (*value(p), 1.0)
                nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])
            return setup

        def tags(nt, out, emit, diff, attr, p):
            nt.links.new(attr.outputs['Fac'], emit.inputs['Color'])
            nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])

        def lit(nt, out, emit, diff, attr, p):
            nt.links.new(diff.outputs['BSDF'], out.inputs['Surface'])

        with step(f'bake {name} {size}px'):
            colour = run('EMIT', flat(lambda p: tuple(to_linear(hex_rgb(p['hex'])))))
            pbr = run('EMIT', flat(lambda p: (p['metallic'], p['smoothness'], min(1.0, p['emission']))))
            has_tags = edge > 0 and obj.data.attributes.get(EDGE_ATTR) is not None
            chamfer = run('EMIT', tags)[..., 0] if has_tags else None
            ao = run('AO', lit)[..., 0]
        bpy.data.images.remove(img)
        written = (colour.sum(axis=-1) + pbr.sum(axis=-1)) > 0        # islands and their margin

        def fill(a):
            a[~written] = a[written].mean(axis=0) if written.any() else 0.5
            return a

        # height from the UVs themselves, then the look
        co, uv, _, _ = mesh_arrays(obj.data)
        zn = ((co[..., 2:3] - lo.z) / max(hi.z - lo.z, 1e-6)).astype(np.float32)
        count, height, _ = raster_uv(uv, size, attr=zn)
        height = dilate(height, count > 0, rounds=scene.render.bake.margin + 2)[..., 0]
        lab = oklab(to_srgb(colour))
        lab[..., 0] *= 1.0 + self.gradient * (2.0 * height - 1.0)
        k = K.style['restyle']['ao_in_albedo'] if ao_in_albedo is None else ao_in_albedo
        lab[..., 0] *= 1.0 - k * (1.0 - ao) * (1.0 - pbr[..., 0])       # never into metal: its colour is its reflectance
        if dirt > 0:                       # grime near the ground: darker over the lowest dirt_height metres
            frac = min(0.25, dirt_height / max(hi.z - lo.z, 1e-3))     # never more than the lowest quarter
            t = np.clip(height / frac, 0, 1)
            lab[..., 0] *= 1.0 - dirt * (1.0 - t * t * (3 - 2 * t))
        smooth = pbr[..., 1].copy()
        if chamfer is not None:
            e = np.clip(chamfer, 0, 1)                    # the fillets in creases (negative) are left to the AO
            lab[..., 0] += e * edge * 0.25
            smooth = np.clip(smooth + e * edge * 0.3, 0, 1)
        alb = clamp_albedo(np.clip(oklab_inv(lab.astype(np.float32)), 0, 1))
        emis = to_srgb(colour) * pbr[..., 2:3]
        glow = max([p['emission'] for *_, p in trees] + [0.0])
        side = write_material(K.out, K.kit, name,
                              {'albedo': fill(alb), 'metallic': pbr[..., 0], 'smoothness': fill(smooth), 'ao': fill(ao),
                               'emission': emis if glow > 0 else None},
                              K.style, kind='unique', props={'emission_intensity': glow or 1.0}, cover=count > 0)
        single_material(obj, side['name'][2:])
        return side


def single_material(obj, name):
    """One slot named `name` on every face (the FBX carries the name; Unity maps it to M_<name>)."""
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.material_index = 0
    return mat


# --- LODs and colliders -----------------------------------------------------------------------------------------------

def make_lods(obj, levels=2, ratio=0.5, smooth_angle=35.0, flat=False):
    """Reduced copies of a finished LOD0 by edge collapse (chamfers go first): level n keeps ratio**n of LOD0's
    triangles. Returns [lod1, lod2, ...] and stops at the first level the collapse cannot reach (many separate
    shells stall early): author that level instead and pass it as lod_objects. Custom normals are rebuilt."""
    out, base = [], tri_count(obj)
    for i in range(1, levels + 1):
        lod = duplicate(obj, f'{obj.name}_lod{i}')
        m = lod.modifiers.new('decimate', 'DECIMATE')
        m.decimate_type = 'COLLAPSE'
        m.ratio = ratio ** i * 0.98
        m.use_collapse_triangulate = True
        apply_modifiers(lod)
        got, want = tri_count(lod), base * ratio ** i
        if got > want * 1.1:
            print(f'  LOD{i} stalled at {got} tris (wanted {want:.0f}): build this level from fewer parts and pass lod_objects=[...]')
            bpy.data.objects.remove(lod, do_unlink=True)
            break
        if flat:
            lod.data.shade_flat()
        else:
            weighted_normals(lod, smooth_angle)
        out.append(lod)
    return out


def collider_box(obj, name=None):
    lo, hi = bounds(obj)
    size = hi - lo
    return box(name or obj.name + '_col', tuple(size), tuple((lo + hi) / 2), anchor='center')


def collider_boxes(name, boxes):
    """Compound collider: boxes = [((x0, y0, z0), (x1, y1, z1)), ...] -> one box object each."""
    out = []
    for i, (lo, hi) in enumerate(boxes):
        size = tuple(hi[k] - lo[k] for k in range(3))
        centre = tuple((hi[k] + lo[k]) / 2 for k in range(3))
        out.append(box(f'{name}_col{i}', size, centre, anchor='center'))
    return out


def collider_hull(obj, max_tris=48, name=None):
    """Convex hull of the asset, reduced to at most max_tris triangles (Unity's convex limit is 255)."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    hull = bmesh.ops.convex_hull(bm, input=bm.verts)
    keep = set(g for g in hull['geom'] if isinstance(g, bmesh.types.BMVert))
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v not in keep], context='VERTS')
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in set(g for g in hull['geom'] if isinstance(g, bmesh.types.BMFace))], context='FACES')
    bmesh.ops.triangulate(bm, faces=bm.faces)
    col = new_object(name or obj.name + '_col', bm)
    for _ in range(6):
        n = tri_count(col)
        if n <= max_tris:
            break
        m = col.modifiers.new('decimate', 'DECIMATE')
        m.ratio = max(0.05, max_tris / n * 0.9)
        apply_modifiers(col)
        # a collapsed hull can turn slightly concave: hull it again
        bm = bmesh.new()
        bm.from_mesh(col.data)
        hull = bmesh.ops.convex_hull(bm, input=bm.verts)
        faces = set(g for g in hull['geom'] if isinstance(g, bmesh.types.BMFace))
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in faces], context='FACES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bmesh.ops.triangulate(bm, faces=bm.faces)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(col.data)
        bm.free()
    col.data.materials.clear()
    lo, hi = bounds(obj)                            # the reduced hull sits inside the asset: stretch it back out
    clo, chi = bounds(col)
    for v in col.data.vertices:
        for k in range(3):
            span = chi[k] - clo[k]
            v.co[k] = lo[k] + (v.co[k] - clo[k]) / span * (hi[k] - lo[k]) if span > 1e-6 else v.co[k]
    col.data.update()
    return col


# --- measure and export ----------------------------------------------------------------------------------------------

def measure(obj, tex_px=None):
    """Numbers of one mesh object: tris, verts, dims, bbox, surface m2, UV fill, median texel density (with tex_px)."""
    me = obj.data
    co, uv, mi, _ = mesh_arrays(me)
    lo, hi = bounds(obj) if len(me.vertices) else (Vector(), Vector())
    area = tri_area(co)
    out = {'object': obj.name, 'tris': int(len(co)), 'verts': len(me.vertices),
           'dims_m': [round(hi[i] - lo[i], 4) for i in range(3)],
           'bbox_min': [round(x, 4) for x in lo], 'bbox_max': [round(x, 4) for x in hi],
           'surface_m2': round(float(area.sum()), 4), 'uv_layers': [l.name for l in me.uv_layers],
           'materials': [m.name if m else '' for m in me.materials]}
    if uv is not None and len(co):
        ua = uv_area(uv)
        out['uv_area'] = round(float(ua.sum()), 4)
        ok = (area > 1e-10) & (ua > 1e-12)
        if tex_px and ok.any():
            td = tex_px * np.sqrt(ua[ok] / area[ok])
            order = np.argsort(td)
            cum = np.cumsum(area[ok][order])
            out['texel_density'] = round(float(td[order][np.searchsorted(cum, cum[-1] / 2)]), 1)
    return out


FBX_EXPORT = dict(use_selection=True, object_types={'MESH'}, apply_unit_scale=True, apply_scale_options='FBX_SCALE_ALL',
                  axis_forward='-Z', axis_up='Y', bake_space_transform=True, use_mesh_modifiers=True,
                  mesh_smooth_type='OFF', use_tspace=False, use_triangles=False, add_leaf_bones=False, bake_anim=False,
                  path_mode='STRIP', embed_textures=False, use_custom_props=False,
                  colors_type='LINEAR')     # vertex colours as written: the tree wind masks are data, not sRGB


def export_fbx(path, objs):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.export_scene.fbx(filepath=path, **FBX_EXPORT)


def export_asset(folder, kit_name, name, lod0, lods=(), colliders=(), collider_type='box', cls='medium_prop',
                 mode='stylised', platform='pc', materials=(), style=None, pivot='base', origin=None, extra=None,
                 static=True, uv_kind='unique', size_m=None, grid=None):
    """Names the objects (SM_<Kit>_<Name>_LOD<n>, ..._col<n>), moves the pivot, triangulates, writes the FBX and
    SM_<Kit>_<Name>.model.json. materials: the sidecars from write_material / Palette, in slot order."""
    base = f'SM_{kit_name}_{name}'
    chain = [lod0] + list(lods)
    lo, hi = bounds(lod0)
    off = pivot_offset(lo, hi, pivot)
    for i, o in enumerate(chain):
        apply_transforms(o)
        o.data.transform(Matrix.Translation(-off))
        triangulate(o)
        o.name = o.data.name = f'{base}_LOD{i}'
    for i, c in enumerate(colliders):
        apply_transforms(c)
        c.data.transform(Matrix.Translation(-off))
        c.data.materials.clear()
        triangulate(c)
        c.name = c.data.name = f'{base}_col{i}'
    tex_px = materials[0].get('size_px') if materials else None
    m0 = measure(lod0, tex_px)
    screens = LOD_SCREEN[min(len(chain), 4)]
    side = {
        'schema': SCHEMA_MODEL, 'name': name, 'kit': kit_name, 'class': cls, 'mode': mode, 'platform': platform,
        'fbx': base + '.fbx', 'prefab': name + '.prefab', 'pivot': pivot, 'static': bool(static), 'uv': uv_kind,
        'lightmap_uv': 'generate' if static else 'none',
        'lods': [{'object': o.name, 'tris': tri_count(o), 'screen': screens[i]} for i, o in enumerate(chain)],
        'colliders': [{'object': c.name, 'type': collider_type, 'tris': tri_count(c)} for c in colliders],
        'materials': [{'slot': s['name'][2:], 'material': s['name'], 'kind': s.get('kind', 'unique'),
                       'size_px': s.get('size_px', 0)} for s in materials],
        'lod_materials': sorted({m.name for o in chain[1:] for m in o.data.materials if m} - {s['name'][2:] for s in materials}),
        'tris_lod0': m0['tris'], 'dims_m': m0['dims_m'], 'surface_m2': m0['surface_m2'],
        'texel_density': m0.get('texel_density', 0.0), 'uv_layers': len(m0['uv_layers']),
        'size_m': [round(float(x), 4) for x in size_m] if size_m else [], 'grid': float(grid or 0.0),
        'origin': origin or {'type': 'built'},
        'style_hash': style_hash(style) if style else '', 'texel_density_target': texel_density(style, platform) if style else 0.0,
    }
    side.update(extra or {})
    export_fbx(os.path.join(folder, base + '.fbx'), chain + list(colliders))
    write_json(os.path.join(folder, base + '.model.json'), side)
    return side


# --- assets on disk (gates, sheets) ----------------------------------------------------------------------------------

def find_material(folder, slot):
    """The sidecar M_<slot>.material.json beside the model, else in any sibling kit folder; None if there is none."""
    name = f'M_{slot}.material.json'
    here = os.path.join(folder, name)
    if os.path.isfile(here):
        return here
    root = os.path.dirname(folder)
    for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        other = os.path.join(root, d, name)
        if os.path.isfile(other):
            return other
    return None


def load_asset(sidecar):
    """Imports the FBX a .model.json names into the current scene, as Unity will read it. Returns
    {'side', 'folder', 'lods': [objects], 'colliders': [objects], 'objects': {name: object},
     'materials': {slot: (sidecar dict, its folder) or None}}."""
    side = read_json(sidecar)
    folder = os.path.dirname(os.path.abspath(sidecar))
    before = set(bpy.data.objects)
    # bake_space_transform: the file is Y-up with no node transforms (what Unity reads); read that way, objects
    # arrive with location 0, rotation 0, scale 1, and anything else is a real transform left in the file (gate G1)
    bpy.ops.import_scene.fbx(filepath=os.path.join(folder, side['fbx']), use_custom_normals=True, use_anim=False,
                             bake_space_transform=True)
    objs = {o.name: o for o in bpy.data.objects if o not in before}
    mats = {}
    for o in objs.values():
        for m in (o.data.materials if o.type == 'MESH' else []):
            if m and m.name not in mats:
                path = find_material(folder, m.name)
                mats[m.name] = (read_json(path), os.path.dirname(path)) if path else None
    return {'side': side, 'folder': folder, 'objects': objs, 'materials': mats,
            'lods': [objs.get(l['object']) for l in side.get('lods', [])],
            'colliders': [objs.get(c['object']) for c in side.get('colliders', [])]}


def preview_material(mat, mside, folder, look='final'):
    """Principled nodes from a material sidecar's PNG set, close to URP Lit. look: final | albedo (unlit base map)."""
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    mapping = nt.nodes.new('ShaderNodeMapping')
    coord = nt.nodes.new('ShaderNodeTexCoord')
    nt.links.new(coord.outputs['UV'], mapping.inputs['Vector'])
    tiling = mside.get('tiling', [1, 1])
    mapping.inputs['Scale'].default_value = (tiling[0], tiling[1], 1)

    def image(key, colour):
        if not mside.get(key):
            return None
        n = nt.nodes.new('ShaderNodeTexImage')
        n.image = bpy.data.images.load(os.path.join(folder, mside[key]), check_existing=True)
        n.image.colorspace_settings.name = 'sRGB' if colour else 'Non-Color'
        n.image.alpha_mode = 'CHANNEL_PACKED'
        n.interpolation = 'Closest' if mside.get('filter') == 'point' else 'Linear'
        nt.links.new(mapping.outputs['Vector'], n.inputs['Vector'])
        return n
    base = image('base_map', True)
    if look == 'albedo':
        e = nt.nodes.new('ShaderNodeEmission')
        if base:
            nt.links.new(base.outputs['Color'], e.inputs['Color'])
        nt.links.new(e.outputs['Emission'], out.inputs['Surface'])
        return mat
    b = nt.nodes.new('ShaderNodeBsdfPrincipled')
    nt.links.new(b.outputs['BSDF'], out.inputs['Surface'])
    b.inputs['Metallic'].default_value = mside.get('metallic', 0.0)
    b.inputs['Roughness'].default_value = 1.0 - mside.get('smoothness', 0.5)
    mask = image('mask_map', False)
    colour = base.outputs['Color'] if base else None
    if mask:
        sep = nt.nodes.new('ShaderNodeSeparateColor')
        nt.links.new(mask.outputs['Color'], sep.inputs['Color'])
        nt.links.new(sep.outputs['Red'], b.inputs['Metallic'])
        inv = nt.nodes.new('ShaderNodeMath')
        inv.operation = 'SUBTRACT'
        inv.inputs[0].default_value = 1.0
        nt.links.new(mask.outputs['Alpha'], inv.inputs[1])
        nt.links.new(inv.outputs['Value'], b.inputs['Roughness'])
        if colour:
            mul = nt.nodes.new('ShaderNodeMix')
            mul.data_type = 'RGBA'
            mul.blend_type = 'MULTIPLY'
            mul.inputs['Factor'].default_value = 0.6
            nt.links.new(colour, mul.inputs['A'])
            nt.links.new(sep.outputs['Green'], mul.inputs['B'])
            colour = mul.outputs['Result']
    if colour:
        nt.links.new(colour, b.inputs['Base Color'])
    if base and mside.get('alpha_clip'):
        nt.links.new(base.outputs['Alpha'], b.inputs['Alpha'])
    nrm = image('normal_map', False)
    if nrm:
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nm.inputs['Strength'].default_value = mside.get('bump_scale', 1.0)
        nt.links.new(nrm.outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
    em = image('emission_map', True)
    if em:
        nt.links.new(em.outputs['Color'], b.inputs['Emission Color'])
        b.inputs['Emission Strength'].default_value = mside.get('emission_intensity', 1.0)
    return mat


class Kit:
    """One build run: where files go, the style profile, and the table printed at the end."""

    def __init__(self, spec):
        a = script_args()
        self.spec = spec
        self.kit = spec['kit']
        self.game = a.get('game') or spec.get('game') or ''
        self.style = load_style(self.game)
        self.mode = spec.get('mode') or self.style['mode']
        self.platform = a.get('platform') or spec.get('platform') or self.style['platform']
        self.td = texel_density(self.style, 'pc')
        self.out = a.get('out') or (os.path.join(self.game, *MODELS_DIR.split('/'), self.kit) if self.game else os.path.abspath(self.kit))
        self.result = a.get('result')
        self.script = a.get('script') or ''
        os.makedirs(self.out, exist_ok=True)
        self.assets = []
        self.t0 = time.time()
        reset()
        print(f'kit {self.kit}: mode {self.mode}, platform {self.platform}, {self.td:.0f} px/m, style {style_hash(self.style)} -> {self.out}')

    def palette(self, paints, name='Palette', gradient=None, edge=0.25, props=None):
        return Palette(self, paints, name, gradient, edge, props)

    def material_ref(self, kit_name, name):
        """A material another kit owns (a downloaded tiling set, say): its sidecar, for materials=[...]. Give the
        mesh UVs in metres with uv_box."""
        path = os.path.join(os.path.dirname(self.out), kit_name, f'M_{kit_name}_{name}.material.json')
        if not os.path.isfile(path):
            raise FileNotFoundError(f'{path}: get or build that material first')
        return read_json(path)

    def unique_px(self, obj, cap=None):
        """The power-of-two texture side that puts a uniquely unwrapped asset nearest the scene's texel density."""
        lo, hi = bounds(obj)
        co, _, _, _ = mesh_arrays(obj.data)
        ideal = self.td * math.sqrt(float(tri_area(co).sum()) / 0.6)
        return int(min(cap or 4096, max(128, pow2(ideal))))

    def export(self, name, lod0, cls='medium_prop', material=None, materials=None, lods=0, collider='box',
               pivot='base', static=True, uv='unique', size_m=None, flat=False, lod_objects=None, extra=None,
               shading=None):
        """One asset out: LODs (lods = how many levels to make by edge collapse, then lod_objects = levels you built,
        each with its own material slot, e.g. palette-mapped), collider ('box', 'hull', 'none', or a list of objects
        from collider_boxes), FBX and sidecars. Returns the model sidecar."""
        t = time.time()
        mats = materials or ([material] if material else [])
        chain = (make_lods(lod0, lods, flat=flat) if lods else []) + list(lod_objects or [])
        if collider == 'box':
            cols, ctype = [collider_box(lod0)], 'box'
        elif collider == 'hull':
            cols, ctype = [collider_hull(lod0)], 'convex'
        elif collider in ('none', None):
            cols, ctype = [], 'none'
        elif collider == 'capsule':
            cols, ctype = [collider_box(lod0)], 'capsule'
        elif isinstance(collider, tuple) and collider and collider[0] == 'capsule':     # ('capsule', obj): fitted to obj
            cols, ctype = [collider_box(collider[1], lod0.name + '_col')], 'capsule'
            bpy.data.objects.remove(collider[1], do_unlink=True)
        else:
            cols, ctype = list(collider), 'box'
        side = export_asset(self.out, self.kit, name, lod0, chain, cols, ctype, cls, self.mode, self.platform, mats,
                            self.style, pivot, {'type': 'built', 'script': self.script.replace(os.sep, '/')},
                            static=static, uv_kind=uv, size_m=size_m, grid=self.spec.get('grid'),
                            extra=dict({'shading': shading or ('flat' if flat else 'weighted')}, **(extra or {})))
        side['seconds'] = round(time.time() - t, 2)
        self.assets.append(side)
        for o in [lod0] + chain + cols:           # gone before the next asset: a hidden object still occludes its bake
            bpy.data.objects.remove(o, do_unlink=True)
        return side

    def end(self):
        print('\nasset                     class         tris LODs            dims m                 px/m   materials')
        for s in self.assets:
            print(f"{s['name']:<25} {s['class']:<12} {'/'.join(str(l['tris']) for l in s['lods']):<20} "
                  f"{'x'.join(f'{d:.2f}' for d in s['dims_m']):<22} {s['texel_density']:<6.0f} "
                  f"{', '.join(m['material'] for m in s['materials'])}")
        print(f'{len(self.assets)} assets in {time.time() - self.t0:.1f} s')
        if self.result:
            write_json(self.result, {'kit': self.kit, 'out': self.out, 'seconds': round(time.time() - self.t0, 2),
                                     'steps': step.times,
                                     'assets': [os.path.join(self.out, s['fbx'][:-4] + '.model.json') for s in self.assets]})


def begin(spec):
    return Kit(spec)
