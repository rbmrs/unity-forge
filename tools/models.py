#!/usr/bin/env python3
"""Environment models for a game (forge-models skill): props, architecture, foliage, tiling surfaces, skies, and
assets with moving parts (doors, chests, vehicles, buildings) and trees with wind.
Search licence-safe libraries, fetch, or build by script in Blender; normalise, measure, gate, look, import.

  python3 models.py search "<English query>" [--source polyhaven|ambientcg] [--type model|texture|hdri]
                    [--mode realistic|stylised] [--platform pc|mobile] [-n N]
  python3 models.py style <game> [--mode M] [--platform P] [--texel-density N] [--add-tones] [--force]
  python3 models.py get <game> --used-for "<role>" [--res 1k|2k] [--kit K] [--name N] [--class C] [--size-m S]
                    [--collider convex|box|none] [--no-import] <key> [<key> ...]        keys: ph:<slug>  acg:<Id>
  python3 models.py build <game> <script.py> [--platform P] [--no-import]
  python3 models.py restyle <game> [--all] [--no-import]
  python3 models.py measure [--px N] <file.fbx|.glb|.gltf|.obj|.blend> [...]
  python3 models.py gate [--class C] [--mode M] [--platform P] <game | kit folder | .model.json | .fbx | .material.json> [...]
  python3 models.py sheet [--out <dir>] <game | kit folder | .model.json | .fbx> [...]
  python3 models.py import <game>
  python3 models.py parts <game | kit folder | asset> [...]                 moving parts: pivots, angles, colliders, sockets
  python3 models.py adopt <file.glb|.fbx|...> [--rule 'Door*=hinge:z:-x:+y'] [--rule 'Wheel*=wheel'] [--save out.blend]
(Windows: python for python3.)

search lists CC0 assets only: key, title, triangles (against the class budget) or resolution, size, licence, author,
downloads. Poly Haven and ambientCG need no key; both publish everything as CC0.
get re-reads each asset's record and the library's licence page, downloads once per machine into the cache
(~/.cache/unity-forge, or $UNITY_FORGE_CACHE), normalises in Blender (real scale, pivot, names, LODs, collider, maps
repacked for URP Lit, restyled by the game's Docs/ModelStyle.json), writes FBX + PNG + sidecars under
Assets/Art/Models/<Kit>/, runs the gates and the contact sheet (Logs/models/), adds the asset to
assets.manifest.json and Docs/ThirdPartyNotices.md, then imports in Unity (materials, prefab with LOD Group and
colliders). build runs one rebuildable Blender script (a SPEC dict at its top; see the skill's example_kit.py) and
then the same gates, sheets and import; a script that builds with model_parts.Assembly writes an asset with moving
parts (gates M1 to M6, a prefab with hinges, wheels and a LOD Group). parts reports their pivots, angles and colliders;
adopt re-pivots a download's named parts onto their hinges and axles, or says why it cannot. restyle makes out-of-style assets again from the cache only (no network),
with the options get stored in each sidecar. gate exits 1 when any gate fails. Every step prints its wall time.
A download is data, never a program: nothing in it is run. Python 3.9+, standard library only; Blender 4.2+ for
everything but search (`forge.py blender` finds it: $BLENDER, PATH, the standard install).
"""
import argparse, hashlib, json, math, os, platform, re, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve()
BLENDER_DIR = HERE.parent / 'blender'
TEMPLATE_GAME = HERE.parents[1] / 'templates' / 'unity-game'
# the template's pieces this skill installs into a game: the import (editor), the moving-part runtime (HingedPart,
# VehicleRig), the tree wind shader and the PlayMode gate for moving parts
TEMPLATE_DIRS = ('Assets/Editor/Tools/Models', 'Assets/Scripts/Parts', 'Assets/Art/Shaders', 'Assets/Tests/PlayMode/Parts')
HOST = {'Darwin': 'mac', 'Windows': 'windows'}.get(platform.system(), 'linux')
PY = 'python' if HOST == 'windows' else 'python3'
UA = {'User-Agent': 'unity-forge-models/1.0 (game asset search)'}
MODELS_DIR = 'Assets/Art/Models'
CC0 = ('CC0 1.0', 'https://creativecommons.org/publicdomain/zero/1.0/')
CC0_LINK = re.compile(r'creativecommons\.org/publicdomain/zero/1\.0')
OTHER_CC = re.compile(r'creativecommons\.org/licenses/([a-z-]+)')
SOURCES = {
    'ph': {'name': 'Poly Haven', 'flag': 'polyhaven', 'api': 'https://api.polyhaven.com',
           'licence_page': 'https://polyhaven.com/license', 'page': 'https://polyhaven.com/a/{id}'},
    'acg': {'name': 'ambientCG', 'flag': 'ambientcg', 'api': 'https://ambientcg.com/api/v3/assets',
            'licence_page': 'https://docs.ambientcg.com/license/', 'page': 'https://ambientcg.com/a/{id}'},
}
PH_TYPES = {'model': 'models', 'texture': 'textures', 'hdri': 'hdris'}
ACG_TYPES = {'texture': 'material', 'hdri': 'hdri'}
DATA_EXT = {'.gltf', '.bin', '.jpg', '.jpeg', '.png', '.exr', '.hdr'}
KITS = {'model': 'Props', 'texture': 'Surfaces', 'hdri': 'Skies'}
# LOD0 triangle caps per class (pc stylised, pc realistic, mobile): the same table as tools/blender/model_kit.py
BUDGETS = {'small_prop': (500, 800, 300), 'medium_prop': (2000, 3000, 1000), 'large_prop': (5000, 15000, 3000),
           'hero_prop': (8000, 25000, 5000), 'modular': (500, 2000, 300), 'rock': (3000, 10000, 800),
           'tree': (3000, 30000, 3000), 'bush': (300, 2000, 200)}
NOISE = re.compile(r'^(Blender \d|Blender quit|FBX version|FBX export|export finished|Fra:|Saved:|Info:|Read prefs|'
                   r'\d\d:\d\d\.\d+ +\w+ +\||Import finished|Data are loaded|\s*$)|DeprecationWarning|^\s+world\.use_nodes')


def die(msg, code=1):
    print(f'models: {msg}', file=sys.stderr)
    sys.exit(code)


class timed:
    """with timed('download') as t: ...   prints 'download  1.2 s' and keeps t.seconds."""

    def __init__(self, label, quiet=False):
        self.label, self.quiet, self.seconds = label, quiet, 0.0

    def __enter__(self):
        self.t = time.time()
        return self

    def __exit__(self, *exc):
        self.seconds = time.time() - self.t
        if not self.quiet and exc[0] is None:
            print(f'  {self.label:<28}{self.seconds:7.1f} s', flush=True)
        return False


# --- Blender ----------------------------------------------------------------------------------------------------------

def find_blender():
    """$BLENDER, else `blender` on PATH, else the standard install (the same order as forge.py blender)."""
    env = os.environ.get('BLENDER')
    if env and Path(env).is_file():
        return Path(env)
    on_path = shutil.which('blender')
    if on_path:
        return Path(on_path)
    if HOST == 'mac':
        for app in (Path('/Applications'), Path.home() / 'Applications'):
            b = app / 'Blender.app' / 'Contents' / 'MacOS' / 'Blender'
            if b.is_file():
                return b
    elif HOST == 'windows':
        base = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Blender Foundation'
        found = [b for b in base.glob('Blender */blender.exe') if b.is_file()]
        if found:
            return max(found, key=lambda b: tuple(int(x) for x in re.findall(r'\d+', b.parent.name)))
    die('Blender not found: install it from blender.org (macOS: /Applications/Blender.app), or set BLENDER to its binary')


def blender(script, args, expr=None, show=True, tail=40):
    """One `blender -b` run of a script with arguments; (exit code, its printed lines without Blender's own noise).
    Factory startup and no auto-run scripts: nothing from the user's Blender or from a file it opens runs."""
    cmd = [str(find_blender()), '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1']
    if expr:
        cmd += ['--python-expr', expr]
    cmd += ['--python', str(script), '--'] + [str(a) for a in args]
    p = subprocess.Popen(cmd, cwd=str(BLENDER_DIR), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines = []
    for raw in p.stdout:
        line = raw.decode('utf-8', 'replace').rstrip('\r\n')
        if NOISE.search(line):
            continue
        lines.append(line)
        if show:
            print(line, flush=True)
    code = p.wait()
    if code != 0 and not show and tail:
        print('\n'.join(lines[-tail:]))
    return code, lines


# --- the game ---------------------------------------------------------------------------------------------------------

def game_root(path):
    """The Unity project a path is in (the folder holding ProjectSettings/ProjectVersion.txt), or None."""
    p = Path(path).resolve()
    for d in [p] + list(p.parents):
        if (d / 'ProjectSettings' / 'ProjectVersion.txt').is_file():
            return d
    return None


def need_game(path):
    root = Path(path).resolve()
    if not (root / 'assets.manifest.json').is_file() or not (root / 'ProjectSettings' / 'ProjectVersion.txt').is_file():
        die(f'{root}: not a unity-forge game (no assets.manifest.json or no ProjectSettings/ProjectVersion.txt)', 2)
    return root


def project_name(game):
    tools = sorted((game / 'Assets' / 'Editor' / 'Tools').glob('*.EditorTools.asmdef'))
    if not tools:
        die(f'no Assets/Editor/Tools/<Project>.EditorTools.asmdef in {game}: not a unity-forge game', 2)
    return tools[0].name[:-len('.EditorTools.asmdef')]


def platform_of(game):
    try:
        return 'mobile' if json.loads((game / 'Platform.json').read_text(encoding='utf-8')).get('platform') == 'mobile' else 'pc'
    except (OSError, ValueError):
        return 'pc'


def load_style(game):
    try:
        return json.loads((game / 'Docs' / 'ModelStyle.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def style_stamp(raw):
    """The stamp tools/blender/model_kit.py writes into every sidecar (raw_hash there): the same keys, the same way."""
    keep = {k: raw.get(k) for k in ('mode', 'platform', 'texel_density', 'palette', 'restyle', 'material')}
    return hashlib.sha1(json.dumps(keep, sort_keys=True).encode('utf-8')).hexdigest()[:12]


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def ensure_unity_tools(game):
    """The Unity side (import, moving-part runtime, wind shader, PlayMode gate: TEMPLATE_DIRS) copied from the kit's
    template into a game made before it, or refreshed when the kit's copy changed."""
    project = project_name(game)
    changed = []
    for rel in TEMPLATE_DIRS:
        src_dir = TEMPLATE_GAME / rel
        for src in sorted(src_dir.rglob('*')) if src_dir.is_dir() else []:
            if not src.is_file() or src.name == '.DS_Store' or src.suffix == '.meta':
                continue
            text = src.read_text(encoding='utf-8').replace('__PROJECT__', project).replace('\r\n', '\n')
            out = game / rel / src.relative_to(src_dir).as_posix().replace('__PROJECT__', project)
            if not out.is_file() or out.read_text(encoding='utf-8') != text:
                write_text(out, text)
                changed.append(out.relative_to(game).as_posix())
    # WheelCollider lives in the built-in Vehicles module (VehicleRig needs it); a game made before it lacks it
    manifest = game / 'Packages' / 'manifest.json'
    try:
        data = json.loads(manifest.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
    if data is not None and 'com.unity.modules.vehicles' not in data.get('dependencies', {}):
        data.setdefault('dependencies', {})['com.unity.modules.vehicles'] = '1.0.0'
        write_text(manifest, json.dumps(data, indent=2) + '\n')
        changed.append('Packages/manifest.json (com.unity.modules.vehicles)')
    if changed:
        print(f'  Unity tools written: {", ".join(changed)}')
    return changed


def unity_import(game):
    """The game's own runner imports everything under Assets/Art/Models: materials, prefabs, LOD Groups, colliders."""
    ensure_unity_tools(game)
    runner = game / 'Scripts' / 'forge.py'
    if not runner.is_file():
        die(f'{runner} is missing: not a unity-forge 0.4+ game', 2)
    method = f'{project_name(game)}.EditorTools.Models.ModelImport.Run'
    with timed('unity import') as t:
        code = subprocess.run([sys.executable, str(runner), 'step', '--method', method]).returncode
    if code != 0:
        print(f'unity import FAILED (exit {code}): read Logs/forge/step_ModelImport.Run.log; close the editor if it has the game open')
    return code


def sidecars(paths, models=True, materials=False):
    """.model.json (and .material.json) files named by the arguments: a game, a kit folder, a sidecar, or an FBX."""
    out = []
    for raw in paths:
        p = Path(raw).resolve()
        if p.is_dir():
            root = p / MODELS_DIR if (p / MODELS_DIR).is_dir() else p
            found = sorted(root.rglob('*.model.json')) if models else []
            if materials:
                used = set()
                for f in found:
                    try:
                        side = json.loads(f.read_text(encoding='utf-8'))
                        used.update(m['material'] for m in side.get('materials', []))
                        used.update('M_' + m for m in side.get('lod_materials', []))     # far-LOD materials belong to their model
                    except (OSError, ValueError):
                        pass
                # a material no model uses is a surface on its own: gate it too
                found += [f for f in sorted(root.rglob('*.material.json'))
                          if f.name[:-len('.material.json')] not in used and not f.name.startswith('Sky_')]
            out += found
        elif p.name.endswith('.fbx'):
            out.append(p.with_name(p.name[:-4] + '.model.json'))
        else:
            out.append(p)
    missing = [str(p) for p in out if not p.is_file()]
    if missing:
        die(f'no such sidecar: {", ".join(missing)}', 2)
    if not out:
        die('nothing to do: no .model.json under ' + ', '.join(str(p) for p in paths), 2)
    return out


def run_gates(files, game=None, cls=None, mode=None, plat=None, failed_rows=None):
    """(number of assets with a FAIL, {sidecar name: 'pass'|'fail'}); failed_rows, a dict, gets {sidecar name:
    ['G24 LOD0 cut from source', ...]} (each failed gate's id and title)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'gates.json'
        args = ['--json', out]
        for k, v in (('--game', game), ('--class', cls), ('--mode', mode), ('--platform', plat)):
            if v:
                args += [k, v]
        code, _ = blender(BLENDER_DIR / 'model_gates.py', args + list(files))
        if code != 0 or not out.is_file():
            die('the gate run itself failed (see above)', 3)
        reports = json.loads(out.read_text(encoding='utf-8'))
    verdict = {Path(f).name: ('fail' if r['failed'] else 'pass') for f, r in zip(files, reports)}
    if failed_rows is not None:
        for f, r in zip(files, reports):
            failed_rows[Path(f).name] = [f"{x['gate']} {x['title']}" for x in r.get('rows', []) if x.get('status') == 'FAIL']
    return sum(1 for r in reports if r['failed']), verdict


def run_sheets(files, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    code, lines = blender(BLENDER_DIR / 'model_sheet.py', ['--out', out_dir] + list(files))
    if code != 0:
        print('contact sheets FAILED (see above)')
    return [l.split()[1] for l in lines if l.startswith('[sheet]')]


# --- the network ------------------------------------------------------------------------------------------------------

def cache_dir():
    root = Path(os.environ.get('UNITY_FORGE_CACHE') or Path.home() / '.cache' / 'unity-forge') / 'models'
    root.mkdir(parents=True, exist_ok=True)
    return root


def fetch(url, timeout=60, tries=4):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503) or n == tries - 1:
                raise
            time.sleep(int(e.headers.get('Retry-After') or 0) or 3 * (n + 1))


def fetch_json(url, timeout=60):
    return json.loads(fetch(url, timeout).decode('utf-8'))


def download(url, dest, size=None, md5=None, limit_mb=400):
    """One data file into the cache, once: fetched into a new empty folder, checked (size, md5), then moved in whole.
    Returns the bytes fetched (0 when the cache already had it)."""
    dest = Path(dest)
    if dest.suffix.lower() not in DATA_EXT | {'.zip'}:
        raise ValueError(f'{dest.name}: only data files are downloaded')
    if dest.is_file() and (size is None or dest.stat().st_size == size):
        return 0
    if size and size > limit_mb * 1024 * 1024:
        raise ValueError(f'{dest.name} is {size / 1e6:.0f} MB: over the {limit_mb} MB limit (pick a lower --res)')
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='dl-', dir=str(cache_dir())))
    try:
        part = tmp / 'file.part'
        h = hashlib.md5()
        got = 0
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(part, 'wb') as f:
            while True:
                block = r.read(1 << 16)
                if not block:
                    break
                got += len(block)
                if got > limit_mb * 1024 * 1024:
                    raise ValueError(f'{dest.name}: more than {limit_mb} MB, stopped')
                h.update(block)
                f.write(block)
        if size is not None and got != size:
            raise ValueError(f'{dest.name}: {got} bytes, the library says {size}')
        if md5 and h.hexdigest() != md5:
            raise ValueError(f'{dest.name}: md5 differs from the library\'s')
        os.replace(str(part), str(dest))
        return got
    finally:
        shutil.rmtree(str(tmp), ignore_errors=True)


def safe_rel(rel):
    """A file path from a library's listing, kept only if it stays inside its folder and is a data file."""
    p = PurePosixPath(rel.replace('\\', '/'))
    if p.is_absolute() or '..' in p.parts or p.suffix.lower() not in DATA_EXT or any(part.startswith('.') for part in p.parts):
        raise ValueError(f'refused file path from the library: {rel}')
    return p


_licence = {}


def site_licence(src):
    """The library's own licence page, read now: it must name CC0 1.0 and no other Creative Commons licence.
    Poly Haven and ambientCG license the whole library at once; their APIs carry no per-asset licence field."""
    if src not in _licence:
        page = fetch(SOURCES[src]['licence_page']).decode('utf-8', 'replace')
        other = sorted(set(OTHER_CC.findall(page)))
        if not CC0_LINK.search(page) or other:
            raise ValueError(f"{SOURCES[src]['licence_page']} no longer reads as CC0 only "
                             f"({'also ' + ', '.join(other) if other else 'no CC0 1.0 link'}): nothing fetched")
        _licence[src] = CC0
    return _licence[src]


def pascal(slug):
    return ''.join(w[:1].upper() + w[1:] for w in re.split(r'[^A-Za-z0-9]+', slug) if w) or 'Asset'


def ph_listing(kind):
    """Every Poly Haven asset of one type with its metadata; cached for a day."""
    path = cache_dir() / 'api' / f'ph_{kind}.json'
    if path.is_file() and time.time() - path.stat().st_mtime < 86400:
        return json.loads(path.read_text(encoding='utf-8'))
    data = fetch_json(f"{SOURCES['ph']['api']}/assets?t={kind}")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, json.dumps(data))
    return data


def auto_class(dims_m):
    longest = max(dims_m)
    return 'small_prop' if longest < 0.6 else 'medium_prop' if longest < 1.6 else 'large_prop'


def budget(cls, mode, plat):
    s, r, m = BUDGETS[cls]
    return m if plat == 'mobile' else (r if mode == 'realistic' else s)


def mb(n):
    return f'{n / 1e6:.1f}MB'


# --- search -----------------------------------------------------------------------------------------------------------

def search(a):
    kind = a.type
    sources = [a.source] if a.source else (['polyhaven'] if kind == 'model' else ['polyhaven', 'ambientcg'])
    rows = []
    with timed('search', quiet=True) as t:
        if 'polyhaven' in sources:
            rows += search_ph(a, kind)
        if 'ambientcg' in sources:
            if kind == 'model':
                print('(ambientCG models are photogrammetry without dimensions: not in v1; use Poly Haven for models)')
            else:
                rows += search_acg(a, kind)
    for r in rows:
        print('\t'.join(r))
    if not rows:
        print('(none)')
    if a.mode == 'stylised':
        print('# stylised: no keyless stylised library in v1. Build the asset by script (models.py build), or get a '
              'download: it is restyled by Docs/ModelStyle.json.')
    print(f'# {len(rows)} results in {t.seconds:.1f} s; all CC0')


def search_ph(a, kind):
    t = PH_TYPES[kind]
    found = fetch_json(f"{SOURCES['ph']['api']}/search?" + urllib.parse.urlencode({'q': a.query, 't': t}))
    listing = ph_listing(t)
    site_licence('ph')
    rows = []
    for hit in found.get('results', []):
        slug = hit['slug']
        info = listing.get(slug)
        if not info or info.get('staging'):
            continue
        author = ', '.join(info.get('authors', {}))
        if kind == 'model':
            dims = [d / 1000.0 for d in info.get('dimensions', [0, 0, 0])]
            cls = auto_class(dims)
            cap = budget(cls, a.mode, a.platform)
            tris = info.get('polycount', 0)
            what = f'tris={tris}' + (f'>{cap}x10({cls}: TOO DENSE, the cut would wreck LOD0; pick another)' if tris > 10 * cap else
                                     f'>{cap}({cls}: LOD0 will be reduced {tris / cap:.1f}x)' if tris > cap else f'({cls})')
            size = 'x'.join(f'{d:.2f}' for d in dims) + 'm'
        else:
            what = f"res={info.get('max_resolution', [0])[0] // 1024}k"
            dims = info.get('dimensions') or []
            size = 'x'.join(f'{d / 1000.0:.1f}' for d in dims[:2]) + 'm' if kind == 'texture' and dims else '-'
        rows.append([f'ph:{slug}', info.get('name', slug), what, f'size={size}', CC0[0], author,
                     f"dl={info.get('download_count', 0)}", info.get('category', '')])
        if len(rows) >= a.n:
            break
    return rows


def search_acg(a, kind):
    q = {'type': ACG_TYPES[kind], 'q': a.query, 'limit': a.n, 'sort': 'popular',
         'include': 'title,downloads,downloadStatistics,dimensions,maps,technique'}
    data = fetch_json(SOURCES['acg']['api'] + '?' + urllib.parse.urlencode(q))
    site_licence('acg')
    rows = []
    for x in data.get('assets', []):
        sizes = {d['attributes']: d['size'] for d in x.get('downloads', [])}
        res = sorted((k.split('-')[0] for k in sizes), key=lambda s: int(re.sub(r'\D', '', s) or 0))
        small = sizes.get('1K-JPG') or sizes.get('1K') or 0
        size = 'unknown(2m assumed; --size-m)'       # the API's dimensions carry no unit: never trusted for scale
        rows.append([f"acg:{x['id']}", x.get('title', x['id']), f"res={res[-1].lower() if res else '?'}",
                     f'size={size if kind == "texture" else "-"}', CC0[0], 'ambientCG (Lennart Demes)',
                     f"dl={x.get('downloadStatistics', {}).get('total', 0)}",
                     f"{x.get('technique', '')} 1k={mb(small)} maps={','.join(x.get('maps', []))}"])
    return rows


# --- get --------------------------------------------------------------------------------------------------------------

def record_of(path, read, offline):
    """A library's record of one asset: read now and kept beside the downloads, or (offline) the kept copy."""
    if offline:
        if not path.is_file():
            raise ValueError(f'not in the cache ({path}): `get` it once with the network')
        return json.loads(path.read_text(encoding='utf-8'))
    data = read()
    write_text(path, json.dumps(data))
    return data


def read_ph(slug, res, offline=False):
    """One Poly Haven asset from its own record: what it is, who made it, the files to fetch at this resolution."""
    api = SOURCES['ph']['api']
    keep = cache_dir() / 'ph' / slug
    info = record_of(keep / 'info.json', lambda: fetch_json(f'{api}/info/{urllib.parse.quote(slug)}'), offline)
    if not isinstance(info, dict) or 'type' not in info or info.get('staging'):
        raise ValueError('not a published Poly Haven asset')
    kind = {0: 'hdri', 1: 'texture', 2: 'model'}[info['type']]
    files = record_of(keep / 'files.json', lambda: fetch_json(f'{api}/files/{urllib.parse.quote(slug)}'), offline)
    root = cache_dir() / 'ph' / slug / res
    out = {'kind': kind, 'title': info.get('name', slug), 'author': ', '.join(info.get('authors', {})),
           'url': SOURCES['ph']['page'].format(id=slug), 'source': 'Poly Haven', 'fetch': [], 'info': info}
    if kind == 'model':
        g = files.get('gltf', {}).get(res, {}).get('gltf')
        if not g:
            raise ValueError(f'no glTF at {res}')
        name = PurePosixPath(urllib.parse.urlparse(g['url']).path).name
        out['gltf'] = root / safe_rel(name)
        out['fetch'].append((g['url'], out['gltf'], g.get('size'), g.get('md5')))
        for rel, f in g.get('include', {}).items():
            out['fetch'].append((f['url'], root / safe_rel(rel), f.get('size'), f.get('md5')))
        out['dims_mm'] = info.get('dimensions')
    elif kind == 'texture':
        maps = {}
        lower = {k.lower(): k for k in files}
        for role, names in (('color', ('diffuse', 'diff', 'albedo', 'color', 'col_1', 'col1')), ('normal', ('nor_gl',)),
                            ('arm', ('arm',)), ('roughness', ('rough',)), ('ao', ('ao',)), ('metallic', ('metal',))):
            key = next((lower[n] for n in names if n in lower), None)
            f = files.get(key, {}).get(res, {}).get('jpg') if key else None
            if f:
                maps[role] = root / safe_rel(PurePosixPath(urllib.parse.urlparse(f['url']).path).name)
                out['fetch'].append((f['url'], maps[role], f.get('size'), f.get('md5')))
        if 'arm' in maps:                                # one file carries all three
            for role in ('roughness', 'ao', 'metallic'):
                if role in maps:
                    out['fetch'] = [x for x in out['fetch'] if x[1] != maps[role]]
                    del maps[role]
        if 'color' not in maps:
            raise ValueError(f'no colour map at {res}')
        out['maps'] = maps
        d = info.get('dimensions') or []
        out['size_m'] = d[0] / 1000.0 if d else None
    else:
        f = files.get('hdri', {}).get(res, {}).get('hdr')
        if not f:
            raise ValueError(f'no .hdr at {res}')
        out['hdr'] = root / safe_rel(PurePosixPath(urllib.parse.urlparse(f['url']).path).name)
        out['fetch'].append((f['url'], out['hdr'], f.get('size'), f.get('md5')))
    return out


ACG_MAPS = {'color': '_Color', 'normal': '_NormalGL', 'roughness': '_Roughness', 'ao': '_AmbientOcclusion',
            'metallic': '_Metalness', 'opacity': '_Opacity', 'emission': '_Emission'}


def read_acg(asset_id, res, offline=False):
    q = {'id': asset_id, 'include': 'type,title,url,downloads,dimensions,maps'}
    found = record_of(cache_dir() / 'acg' / asset_id / 'record.json',
                      lambda: fetch_json(SOURCES['acg']['api'] + '?' + urllib.parse.urlencode(q)), offline).get('assets', [])
    if len(found) != 1 or found[0].get('id', '').lower() != asset_id.lower():
        raise ValueError(f'no such asset: acg:{asset_id}')
    x = found[0]
    kind = {'material': 'texture', 'hdri': 'hdri'}.get(x.get('type'))
    if not kind:
        raise ValueError(f"ambientCG type {x.get('type')} is not in v1 (materials and HDRIs only)")
    attr = res.upper() + ('-JPG' if kind == 'texture' else '')
    d = next((d for d in x.get('downloads', []) if d['attributes'] == attr and d['extension'] == 'zip'), None)
    if not d or not d['url'].startswith('https://ambientcg.com/'):
        raise ValueError(f'no {attr} zip')
    root = cache_dir() / 'acg' / x['id'] / attr
    return {'kind': kind, 'title': x.get('title', x['id']), 'author': 'ambientCG (Lennart Demes)', 'source': 'ambientCG',
            'url': SOURCES['acg']['page'].format(id=x['id']), 'zip': (d['url'], root / f"{x['id']}_{attr}.zip", d.get('size')),
            'root': root, 'size_m': None, 'fetch': [], 'id': x['id']}


def unzip_data(zip_path, folder):
    """Image members of a library zip, by name only: no folders, nothing but data files."""
    out = []
    with zipfile.ZipFile(str(zip_path)) as z:
        for m in z.infolist():
            name = PurePosixPath(m.filename).name
            ext = PurePosixPath(name).suffix.lower()
            if m.is_dir() or ext not in ('.jpg', '.jpeg', '.png', '.exr', '.hdr') or name.startswith('.') or m.file_size > 300 * 1024 * 1024:
                continue
            target = folder / name
            if not target.is_file() or target.stat().st_size != m.file_size:
                with z.open(m) as src, open(target, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
            out.append(target)
    return out


KEY = re.compile(r'(ph|acg):([A-Za-z0-9][A-Za-z0-9_\-]*)')       # no dots: a slug never climbs out of its cache folder


def asset_names(game, entry):
    """(kit, name) of an asset already in the game, from the sidecar its manifest entry lists."""
    for f in entry.get('files', []):
        if f.endswith('.model.json') or f.endswith('.material.json'):
            try:
                side = json.loads((game / f).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            kit = side.get('kit') or f.split('/')[-2]
            name = side.get('name', '')
            if f.endswith('.material.json'):
                name = re.sub(rf'^(M|Sky)_{re.escape(kit)}_', '', name)
            return kit, name
    return None, None


def move_asset(game, entry, kit, name):
    """An asset fetched before under another kit or name: its files, the material and prefab Unity made from them,
    and every .meta moved to the new names, so nothing is orphaned and Unity keeps the GUIDs scenes point at."""
    old_kit, old_name = asset_names(game, entry)
    if not old_kit or (old_kit, old_name) == (kit, name):
        return None
    tok_old, tok_new = f'_{old_kit}_{old_name}', f'_{kit}_{name}'
    src, dst = game / MODELS_DIR / old_kit, game / MODELS_DIR / kit
    names = {PurePosixPath(f).name for f in entry.get('files', [])}
    names |= {n[:-len('.material.json')] + '.mat' for n in names if n.endswith('.material.json')}
    names.add(f'{old_name}.prefab')
    moves = []
    for n in sorted(names):
        new = f'{name}.prefab' if n == f'{old_name}.prefab' else n.replace(tok_old, tok_new)
        for suffix in ('', '.meta'):
            if (src / (n + suffix)).is_file():
                moves.append((src / (n + suffix), dst / (new + suffix)))
    clash = [str(d.relative_to(game)) for _, d in moves if d.exists()]
    if clash:
        raise ValueError(f'{kit}/{name} is taken by another asset ({clash[0]}): pick another --name or --kit')
    dst.mkdir(parents=True, exist_ok=True)
    for a, b in moves:
        os.replace(str(a), str(b))
    return f'{old_kit}/{old_name}'


class NormaliseError(ValueError):
    """The download could not be brought to the kit's shape: a fact about the asset (recorded), not the network.
    why: Blender's own error line ('' when Blender crashed, was killed or ran out of memory: nothing to record)."""
    def __init__(self, msg, why=''):
        super().__init__(msg)
        self.why = why


GATE_TOOLS = ('model_normalise.py', 'model_gates.py', 'model_kit.py')
GATE_FAIL_DAYS = 30          # a recorded fail is trusted this long; then the asset is tried again


def tools_hash():
    """The scripts a gate verdict depends on (normalise, gates, kit): a verdict from other scripts is unknown."""
    h = hashlib.sha1()
    for n in GATE_TOOLS:
        try:
            h.update((BLENDER_DIR / n).read_bytes())
        except OSError:
            h.update(n.encode('utf-8'))
    return h.hexdigest()[:12]


def palette_key(mode, palette):
    """What a stylised verdict depends on besides the scripts: the palette the asset is restyled to (gate G23)."""
    keep = [mode, sorted(p.lower() for p in palette or [])]
    return hashlib.sha1(json.dumps(keep).encode('utf-8')).hexdigest()[:12]


def guide_palette(text, add_tones=True):
    """The palette `style --add-tones` writes into Docs/ModelStyle.json from an art-style guide."""
    pal = re.search(r'\*\*Palette:\*\*(.*)', text or '')
    palette = re.findall(r'#[0-9a-fA-F]{6}', pal[1]) if pal else []
    if add_tones and palette:
        palette = palette + list(missing_tones(palette).values())
    return palette


def gate_record(key, mode, verdict, fails, cls=None, tris_in=None, style=None):
    """<cache>/models/gates/<src>_<slug>.json: what the gates said about a key on this machine, per mode, so a picker
    (forge.py tracer) can prefer what passed and skip what failed without downloading it again. Each verdict carries
    the hash of the scripts that gave it and, in stylised mode, the palette key (palette_key): gate_known treats a
    verdict from other scripts or another palette as unknown, and a fail older than GATE_FAIL_DAYS as unknown. One file
    per key: parallel gets never write the same file."""
    m = KEY.fullmatch(key)
    if not m:
        return None
    path = cache_dir() / 'gates' / f'{m[1]}_{m[2]}.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    data['key'] = key
    data[mode] = {'verdict': verdict, 'fails': fails, 'date': time.strftime('%Y-%m-%d'), 'class': cls, 'tris_in': tris_in,
                  'tools': tools_hash(),
                  'style': palette_key(mode, (style or {}).get('palette')) if mode == 'stylised' else None}
    write_text(path, json.dumps(data, indent=1) + '\n')
    return path


def gate_known(key, mode, style_key=None, tools=None):
    """(record or None, why): the recorded verdict for key in mode when it still holds (same scripts, the same palette
    key in stylised mode, a fail under GATE_FAIL_DAYS old); else None and why it does not."""
    m = KEY.fullmatch(key)
    if not m:
        return None, 'no key'
    try:
        data = json.loads((cache_dir() / 'gates' / f'{m[1]}_{m[2]}.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, 'never gated here'
    rec = data.get(mode)
    if not rec:
        other = [k for k in data if k not in ('key', mode)]
        return None, f'only gated in {other[0]} mode' if other else 'never gated here'
    if rec.get('tools') != (tools or tools_hash()):
        return None, 'gated by other scripts'
    if mode == 'stylised' and style_key and rec.get('style') != style_key:
        return None, 'gated on another palette'
    if rec.get('verdict') == 'fail':
        try:
            age = (time.time() - time.mktime(time.strptime(rec.get('date', ''), '%Y-%m-%d'))) / 86400.0
        except ValueError:
            age = GATE_FAIL_DAYS + 1
        if age > GATE_FAIL_DAYS:
            return None, f"a fail {age:.0f} days old"
    return rec, 'recorded'


def get_one(a, game, key, style, offline=False, manifest=None):
    """One key from licence to gated files in the game. Returns (manifest entry, sidecar path or None, step times).
    offline: everything from the machine cache (restyle): the licence and record as get kept them, no network."""
    m = KEY.fullmatch(key)
    if not m:
        raise ValueError('keys look like ph:<slug> or acg:<Id> (letters, digits, - and _)')
    src, ident = m[1], m[2]
    times = {}
    with timed('licence' if not offline else 'record (cache)') as t:
        try:
            licence, licence_url = (a.licence, CC0[1]) if offline else site_licence(src)
            rec = read_ph(ident, a.res, offline) if src == 'ph' else read_acg(ident, a.res, offline)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ValueError(f'no such asset: {key}')
            raise
    times['licence'] = t.seconds
    kind = rec['kind']
    if offline:                                         # restyle: the cache or nothing
        need = [f[1] for f in rec['fetch']] + ([rec['zip'][1]] if rec.get('zip') else [])
        gone = [str(p) for p in need if not Path(p).is_file()]
        if gone:
            raise ValueError(f'not in the cache: {gone[0]}: `get` it once with the network')
    with timed('download', quiet=True) as t:
        got = 0
        if rec.get('zip'):
            url, path, size = rec['zip']
            got += download(url, path, size)
            files = unzip_data(path, rec['root'])
            if kind == 'texture':
                rec['maps'] = {}
                for role, suffix in ACG_MAPS.items():
                    f = next((f for f in files if f.stem.endswith(suffix)), None)
                    if f:
                        rec['maps'][role] = f
                if 'color' not in rec['maps']:
                    raise ValueError('no colour map in the zip')
            else:
                rec['hdr'] = next((f for f in files if f.suffix.lower() == '.hdr'), None) or next((f for f in files if f.suffix.lower() == '.exr'), None)
                if not rec['hdr']:
                    raise ValueError('no .hdr or .exr in the zip')
        with ThreadPoolExecutor(4) as ex:
            got += sum(ex.map(lambda f: download(*f), rec['fetch']))
    times['download'] = t.seconds
    print(f"  {'download':<28}{t.seconds:7.1f} s   {mb(got) if got else 'cached'}")

    name = a.name or pascal(ident)
    kit = a.kit or KITS[kind]
    out = game / MODELS_DIR / kit
    before = next((x for x in (manifest or {}).get('assets', []) if x.get('key') == key), None)
    moved = move_asset(game, before, kit, name) if before else None
    if moved:
        print(f'  moved {moved} -> {kit}/{name} (files, .mat, .prefab and their .meta)')
    out.mkdir(parents=True, exist_ok=True)
    # every option get ran with: restyle makes the asset again from the cache exactly this way
    origin = {'type': 'download', 'source': rec['source'], 'key': key, 'url': rec['url'], 'licence': licence,
              'res': a.res, 'used_for': a.used_for,
              'options': {'kit': kit, 'name': name, 'class': a.cls, 'size_m': a.size_m, 'collider': a.collider}}
    sidecar = None
    if kind == 'hdri':
        with timed('copy') as t:
            ext = rec['hdr'].suffix.lower()
            shutil.copyfile(str(rec['hdr']), str(out / f'HDRI_{kit}_{name}{ext}'))
            # Skybox/Cubemap: the image becomes a cubemap with reflection mips (sky and reflection source in one);
            # set 'shader' to 'Skybox/Panoramic' to keep it a latitude-longitude 2D texture instead
            side = {'schema': 'forge-material/v1', 'name': f'Sky_{kit}_{name}', 'kit': kit, 'kind': 'sky',
                    'shader': 'Skybox/Cubemap', 'base_map': f'HDRI_{kit}_{name}{ext}', 'exposure': 1.0, 'rotation': 0.0,
                    'max_px_pc': 4096, 'max_px_mobile': 2048, 'origin': origin}
            write_text(out / f'Sky_{kit}_{name}.material.json', json.dumps(side, indent=2) + '\n')
        times['normalise'] = t.seconds
        files = [f'HDRI_{kit}_{name}{ext}', f'Sky_{kit}_{name}.material.json']
        result = {'notes': [], 'materials': [side['name']]}
    else:
        job = {'kind': 'model' if kind == 'model' else 'material', 'key': key, 'name': name, 'kit': kit, 'out': str(out),
               'game': str(game), 'class': a.cls or '', 'mode': style.get('mode') or 'realistic',
               'platform': style.get('platform') or platform_of(game), 'res_px': 1024 * int(a.res[0]),
               'collider': a.collider, 'origin': origin}
        if kind == 'model':
            job.update({'gltf': str(rec['gltf']), 'dims_mm': rec.get('dims_mm')})
        else:
            size_m = a.size_m or rec.get('size_m')
            if not size_m:
                print('  note: the library gives no real-world size for this surface: 2 m assumed (pass --size-m)')
            job.update({'maps': {k: str(v) for k, v in rec['maps'].items()}, 'size_m': size_m or 2.0})
        with tempfile.TemporaryDirectory() as tmp:
            job['result'] = str(Path(tmp) / 'result.json')
            write_text(Path(tmp) / 'job.json', json.dumps(job, indent=1))
            with timed('normalise', quiet=True) as t:
                code, lines = blender(BLENDER_DIR / 'model_normalise.py', ['--job', Path(tmp) / 'job.json'], show=False)
            if code != 0 or not Path(job['result']).is_file():
                why = next((l.split(':', 1)[1].strip() for l in reversed(lines) if re.match(r'^\w*Error: ', l)
                            and not l.startswith('Error: script failed')), '')
                raise NormaliseError('normalise failed in Blender' + (f': {why}' if why else ' (its output is above)'), why)
            result = json.loads(Path(job['result']).read_text(encoding='utf-8'))
        for label, sec in result.get('steps', []):
            print(f'    {label:<26}{sec:7.1f} s')
        print(f"  {'normalise':<28}{t.seconds:7.1f} s")
        times['normalise'] = t.seconds
        files = result['files']
        sidecar = Path(result['sidecar'])
    for n in result.get('notes', []):
        print(f'  note: {n}')
    entry = {'name': rec['title'], 'source': rec['source'], 'url': rec['url'], 'author': rec['author'],
             'licence': licence, 'licence_url': licence_url, 'store': False,
             'files': [f'{MODELS_DIR}/{kit}/{f}' for f in files], 'used_for': a.used_for,
             'changes': '; '.join(([f"{a.res} {'glTF' if kind == 'model' else 'maps'} normalised for URP Lit"] if kind != 'hdri' else
                                   [f'{a.res} .hdr as it came, imported as a sky cubemap']) + result.get('notes', [])),
             'kind': {'model': 'model', 'texture': 'material', 'hdri': 'sky'}[kind], 'key': key}
    if kind == 'model':
        entry.update({'tris_lod0': result['tris'][0], 'dims_m': result['dims_m'], 'texel_density': result['texel_density']})
        print(f"  {kit}/{name}: {result['class']}, {'/'.join(map(str, result['tris']))} tris, "
              f"{'x'.join('%.2f' % d for d in result['dims_m'])} m, {result['texel_density']:.0f} px/m, {licence}, {rec['author']}")
        src = result.get('source') or {}
        if 'iou' in src:
            print(f"  LOD0 against the source: {src['reduction']:.1f}x fewer tris, silhouette IoU {src['iou']:.3f}, "
                  f"surface p99 {src['distance_p99'] * 100:.2f}% of the diagonal")
    else:
        print(f"  {kit}/{result['materials'][0]}: {licence}, {rec['author']}")
    for st in result.get('style_stats') or []:
        if st and st.get('de_median') is not None:
            print(f"  style: median dE00 {st['de_median']:.1f} to the palette, grain {st['detail']:.2f}, contrast {st['contrast']:.1f}")
    return entry, sidecar, times


def record(game, entries):
    """assets.manifest.json and Docs/ThirdPartyNotices.md in the sfx.py shape; a key fetched again updates its entry
    (and the folder its notice names, when the asset moved to another kit)."""
    path = game / 'assets.manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    notices = []
    notes = game / 'Docs' / 'ThirdPartyNotices.md'
    for e in entries:
        old = next((x for x in manifest['assets'] if (x.get('key') == e['key'] if x.get('key') else x.get('url') == e['url'])
                    and x.get('kind') == e['kind']), None)
        if old:
            was, now = old['files'][0].rsplit('/', 1)[0], e['files'][0].rsplit('/', 1)[0]
            if was != now and notes.is_file():
                text = notes.read_text(encoding='utf-8')
                head = text.find(f"\n## {old.get('name', e['name'])}\n")
                if head >= 0:
                    end = text.find('\n## ', head + 1)
                    end = len(text) if end < 0 else end
                    write_text(notes, text[:head] + text[head:end].replace(f'`{was}/`', f'`{now}/`') + text[end:])
            old.update(e)
            continue
        manifest['assets'].append(e)
        folder = e['files'][0].rsplit('/', 1)[0]
        notices.append(f"\n## {e['name']}\n\n{e['author']}, {e['url']}. {e['licence']} ({e['licence_url']}). "
                       f"Files: `{folder}/` ({len(e['files'])} files, listed in assets.manifest.json). "
                       f"Used for {e['used_for']}. Changes: {e['changes']}.\n")
    write_text(path, json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    if notices:
        notes = game / 'Docs' / 'ThirdPartyNotices.md'
        notes.parent.mkdir(exist_ok=True)
        with notes.open('a', encoding='utf-8', newline='\n') as f:
            f.write(''.join(notices))


def get(a):
    game = need_game(a.game)
    style = load_style(game)
    if not style:
        print(f'note: no Docs/ModelStyle.json: assets stay as downloaded. Run `{PY} models.py style <game>` first, '
              'so every asset is brought to the art style.')
    t0 = time.time()
    entries, cars, failed, per = [], [], [], []
    manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
    bad = code = 0
    try:
        for key in a.keys:
            print(f'{key}')
            t1 = time.time()
            try:
                entry, sidecar, _ = get_one(a, game, key, style, manifest=manifest)
            except (ValueError, KeyError, zipfile.BadZipFile, urllib.error.URLError, OSError) as e:
                failed.append(key)
                if isinstance(e, NormaliseError) and e.why:      # a fact about the asset; a crash or a kill is not
                    gate_record(key, style.get('mode') or 'realistic', 'fail', [f'normalise: {e.why}'], style=style)
                reason = getattr(e, 'reason', None) if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError) else None
                print(f'  FAIL {key}: ' + (f'network error: {reason}' if reason is not None else str(e)))
                continue
            entries.append(entry)
            if sidecar:
                cars.append((entry, sidecar))
            per.append((key, time.time() - t1))
            print(f"  {'this asset, before gates':<28}{time.time() - t1:7.1f} s")
        if cars and not a.no_gate:
            rows = {}
            with timed('gates'):
                bad, verdict = run_gates([c for _, c in cars], game=str(game), failed_rows=rows)
            for e, c in cars:
                e['gates'] = f"{verdict.get(c.name, 'fail')}@{time.strftime('%Y-%m-%d')}"
                if e.get('kind') == 'model':
                    try:
                        side = json.loads(c.read_text(encoding='utf-8'))
                    except (OSError, ValueError):
                        side = {}
                    gate_record(e['key'], side.get('mode') or style.get('mode') or 'realistic', verdict.get(c.name, 'fail'),
                                rows.get(c.name, []), side.get('class'), (side.get('source') or {}).get('tris'), style)
        models = [c for _, c in cars if c.name.endswith('.model.json')]
        if models and not a.no_sheet:
            with timed('contact sheets'):
                for s in run_sheets(models, game / 'Logs' / 'models'):
                    print(f'  sheet: {s}')
    finally:
        if entries:                      # what finished is recorded even when a later key or step stopped the run
            record(game, entries)
            print(f'  recorded {len(entries)} in assets.manifest.json and Docs/ThirdPartyNotices.md')
    if entries and not a.no_import:
        code = unity_import(game)
    for key, sec in per:
        print(f'  {key:<40}{sec:7.1f} s before gates')
    print(f'{len(entries)} of {len(a.keys)} assets in {time.time() - t0:.1f} s' + (f'; {bad} FAIL a gate' if bad else '')
          + (f"; not fetched: {', '.join(failed)}" if failed else ''))
    if failed or bad or code:
        sys.exit(1)


# --- build ------------------------------------------------------------------------------------------------------------

def build_script(game, script, plat=None):
    """Runs one build script; the .model.json files it wrote."""
    rel = script.relative_to(game).as_posix() if game in script.parents else str(script)
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / 'result.json'
        args = ['--game', game, '--script', rel, '--result', result] + (['--platform', plat] if plat else [])
        expr = f'import sys; sys.dont_write_bytecode = True; sys.path.insert(0, {str(BLENDER_DIR)!r})'
        with timed(f'build {script.name}'):
            code, _ = blender(script, args, expr=expr)
        if code != 0 or not result.is_file():
            raise ValueError(f'{script.name} failed in Blender (see above)')
        return [Path(p) for p in json.loads(result.read_text(encoding='utf-8'))['assets']]


def finish(game, files, a):
    """Gates, sheets and the Unity import for assets just written."""
    bad = 0
    if not a.no_gate:
        with timed('gates'):
            bad, _ = run_gates(files, game=str(game))
    if not a.no_sheet:
        with timed('contact sheets'):
            for s in run_sheets([f for f in files if f.name.endswith('.model.json')], game / 'Logs' / 'models'):
                print(f'  sheet: {s}')
    code = 0 if a.no_import else unity_import(game)
    return bad, code


def build(a):
    game = need_game(a.game)
    script = Path(a.script)
    script = (script if script.is_absolute() else game / script).resolve()
    if not script.is_file():
        die(f'no build script at {script}', 2)
    if not load_style(game):
        print(f'note: no Docs/ModelStyle.json: the script builds with neutral defaults. Run `{PY} models.py style <game>` first.')
    t0 = time.time()
    try:
        files = build_script(game, script, a.platform)
    except ValueError as e:
        die(str(e), 3)
    bad, code = finish(game, files, a)
    print(f'{len(files)} assets in {time.time() - t0:.1f} s ({(time.time() - t0) / max(len(files), 1):.1f} s each)'
          + (f'; {bad} FAIL a gate' if bad else ''))
    if bad or code:
        sys.exit(1)


# --- style ------------------------------------------------------------------------------------------------------------

STYLES_JSON = HERE.parents[1] / 'docs' / 'art-styles' / 'styles.json'
MODE_LINE = re.compile(r'^(?:#+\s*|[-*]\s*)?\**\s*(?:model |asset |art )?mode\s*\**\s*:?\s*\**\s*:?\s*`?(realistic|styli[sz]ed)\b',
                       re.I | re.M)
# families of docs/art-styles/styles.json whose assets are restyled flat; 'realistic' keeps scans as they are
STYLISED_FAMILIES = {'toon/cel', 'anime', 'retro-hardware', 'craft/material', 'graphic/flat'}
# whole words only ("cel" never matches inside "cancel"); "realistic scale" or "realistic anatomy" is about shape, not surface
REALISTIC_WORDS = re.compile(r'\b(photo-?real(?:istic|ism)?|photographic|realis(?:m|tic)(?![- ](?:scale|anatomy|proportion))|'
                             r'scanned|scans?|photogrammetry|physically[- ]based|keep (?:the |their )?(?:full |dense )?PBR(?: maps| detail)?|'
                             r'full PBR|dense PBR)\b', re.I)
STYLISED_WORDS = re.compile(r'\b(styli[sz]ed|toon|cel|cel-shaded|flat(?:-shaded)? colou?rs?|flat shading|low[- ]poly|'
                            r'hand[- ]painted|cartoon(?:y)?|pixel[- ]art|pixelated|voxels?|faceted|unlit|posteri[sz]ed?|'
                            r'palette remap|limited palette|repaint|quanti[sz]e|discard colou?r textures|'
                            r'remove all textures|colou?r textures removed|textures replaced)\b', re.I)
RESTYLE = {
    'stylised': {'blur': 0.008, 'detail': 0.35, 'palette_mix': 0.8, 'keep_value': 0.4, 'saturation': 1.0,
                 'brightness': 1.0, 'contrast': 1.0, 'gradient': 0.08, 'posterise': 0, 'smoothness_levels': 3,
                 'smoothness_scale': 1.0, 'metallic_scale': 1.0, 'metallic_snap': True, 'normal_strength': 0.6,
                 'ao_strength': 1.0, 'ao_in_albedo': 0.3},
    'realistic': {'blur': 0.0, 'detail': 1.0, 'palette_mix': 0.0, 'keep_value': 1.0, 'saturation': 1.0,
                  'brightness': 1.0, 'contrast': 1.0, 'gradient': 0.0, 'posterise': 0, 'smoothness_levels': 0,
                  'smoothness_scale': 1.0, 'metallic_scale': 1.0, 'metallic_snap': False, 'normal_strength': 1.0,
                  'ao_strength': 1.0, 'ao_in_albedo': 0.0},
}


def section(text, head):
    m = re.search(rf'^### {head}\s*\n(.*?)(?=^#{{2,3}} |\Z)', text, re.M | re.S)
    return m[1].strip() if m else ''


def field(text, name):
    m = re.search(rf'^\s*[-*]\s*\*\*{name}:\*\*(.*)$', text, re.M)
    return m[1].strip() if m else ''


def style_family(text, guide_id=None):
    """The guide's family in the kit's docs/art-styles/styles.json, found by its id ('# Art style 013: ...')."""
    gid = guide_id or (re.search(r'^# Art style (\d{3})\b', text, re.M) or [None, None])[1]
    if not gid:
        return None
    try:
        styles = json.loads(STYLES_JSON.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return next((x.get('family') for x in styles if x.get('id') == gid), None)


def detect_mode(text, guide_id=None):
    """(mode, why) for an art bible: an explicit 'Mode: realistic|stylised' line or heading first, then the guide's
    family, then whole words in its Assets and Materials recipe, shading model and surface lines."""
    m = MODE_LINE.search(text)
    if m:
        return ('realistic' if m[1].lower() == 'realistic' else 'stylised'), f'explicit "{m[0].strip()}"'
    family = style_family(text, guide_id)
    if family == 'realistic':
        return 'realistic', f'family {family}'
    if family in STYLISED_FAMILIES:
        return 'stylised', f'family {family}'
    words = ' '.join([section(text, 'Assets'), section(text, 'Materials'), field(text, 'Shading model'),
                      field(text, 'Texture and surface')])
    real = [w.lower() for w in REALISTIC_WORDS.findall(words)]
    styl = [w.lower() for w in STYLISED_WORDS.findall(words)]
    why = (f"family {family or '?'}; realistic words {len(real)} ({', '.join(sorted(set(real))) or '-'}), "
           f"stylised words {len(styl)} ({', '.join(sorted(set(styl))) or '-'})")
    if not text:
        return 'realistic', 'no Docs/ArtStyle.md'
    return ('realistic' if len(real) > len(styl) else 'stylised'), why


def oklab_lch(hexcol):
    """(L, C, hue degrees) in Oklab of '#rrggbb' (pure Python: models.py has no numpy)."""
    rgb = [int(hexcol[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    m1 = ((0.4122214708, 0.5363325363, 0.0514459929), (0.2119034982, 0.6806995451, 0.1073969566),
          (0.0883024619, 0.2817188376, 0.6299787005))
    m2 = ((0.2104542553, 0.7936177850, -0.0040720468), (1.9779984951, -2.4285922050, 0.4505937099),
          (0.0259040371, 0.7827717662, -0.8086757660))
    lms = [sum(a * b for a, b in zip(row, lin)) ** (1 / 3) for row in m1]
    L, A, B = (sum(a * b for a, b in zip(row, lms)) for row in m2)
    return L, math.hypot(A, B), math.degrees(math.atan2(B, A)) % 360


def lch_hex(L, C, h):
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_, m_, s_ = L + 0.3963377774 * a + 0.2158037573 * b, L - 0.1055613458 * a - 0.0638541728 * b, L - 0.0894841775 * a - 1.2914855480 * b
    l3, m3, s3 = l_ ** 3, m_ ** 3, s_ ** 3
    lin = (4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3, -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3,
           -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3)
    srgb = [12.92 * c if c <= 0.0031308 else 1.055 * max(c, 0) ** (1 / 2.4) - 0.055 for c in lin]
    return '#' + ''.join(f'{int(round(min(max(c, 0), 1) * 255)):02x}' for c in srgb)


TONES = {   # what counts as a tone for a material family, in Oklab: (hue range, chroma range, lightness range)
    'wood': ((40, 100), (0.03, 0.13), (0.30, 0.72)),
    'stone': (None, (0.0, 0.035), (0.45, 0.80)),
    'metal': (None, (0.0, 0.04), (0.72, 0.92)),
    'foliage': ((110, 175), (0.03, 0.12), (0.38, 0.62)),     # leaves a tree's shade can sit on (a mint accent is too light)
}


def missing_tones(palette):
    """{'wood'|'stone'|'metal': proposed '#rrggbb'} for each material family the palette has no tone for. Proposals
    are derived from the palette itself: wood from its warmest accent, stone and metal from its greys' tint."""
    lch = [oklab_lch(h) for h in palette]

    def has(tone):
        hue, c, l = TONES[tone]
        return any(c[0] <= C <= c[1] and l[0] <= L <= l[1] and (hue is None or hue[0] <= h <= hue[1]) for L, C, h in lch)
    out = {}
    if not has('wood'):
        warm = [x for x in lch if x[1] > 0.04]
        L, C, h = min(warm, key=lambda x: abs(((x[2] - 65 + 180) % 360) - 180)) if warm else (0.5, 0.08, 65)
        h = h if 45 <= h <= 85 else 65
        mid = sorted(x[0] for x in lch)[len(lch) // 2]          # in the palette's value range: a high-key style gets a light wood
        out['wood'] = lch_hex(min(0.65, max(0.45, mid - 0.15)), min(0.10, max(0.06, C * 0.6)), h)
    greys = [x for x in lch if x[1] < 0.05]                      # the most tinted of the near-greys carries the tint
    tint_c, tint_h = (min(max(greys, key=lambda x: x[1])[1], 0.02), max(greys, key=lambda x: x[1])[2]) if greys else (0.0, 0.0)
    if not has('stone'):
        out['stone'] = lch_hex(0.62, tint_c, tint_h)
    if not has('metal'):
        out['metal'] = lch_hex(0.80, min(tint_c, 0.015), tint_h)
    if not has('foliage'):
        greens = [x for x in lch if 100 <= x[2] <= 185 and x[1] > 0.03]
        L, C, h = max(greens, key=lambda x: x[1]) if greens else (0.5, 0.08, 140)
        out['foliage'] = lch_hex(0.52, min(0.09, max(0.05, C * 0.7)), h)
    return out


def style(a):
    game = need_game(a.game)
    path = game / 'Docs' / 'ModelStyle.json'
    if path.is_file() and not a.force:
        die(f'{path} exists: edit it, or pass --force to write it again from Docs/ArtStyle.md', 2)
    bible = game / 'Docs' / 'ArtStyle.md'
    text = bible.read_text(encoding='utf-8') if bible.is_file() else ''
    title = (re.search(r'^# Art style (.+)$', text, re.M) or [None, ''])[1].strip()
    pal = re.search(r'\*\*Palette:\*\*(.*)', text)
    palette = re.findall(r'#[0-9a-fA-F]{6}', pal[1]) if pal else []
    recipe = {head: section(text, head) for head in ('Assets', 'Materials')}
    found, why = detect_mode(text)
    mode = a.mode or found
    tones = missing_tones(palette) if palette else {}
    if a.add_tones and tones:
        palette = palette + list(tones.values())
    profile = {
        'schema': 'forge-model-style/v1', 'style': title, 'mode': mode,
        'platform': a.platform or platform_of(game), 'texel_density': a.texel_density or 512, 'palette': palette,
        'restyle': dict(RESTYLE[mode]),
        'material': {'shader': 'Universal Render Pipeline/Lit', 'filter': 'trilinear', 'floats': {}, 'colors': {}},
    }
    write_text(path, json.dumps(profile, indent=2) + '\n')
    print(path)
    print(f"mode {mode}{' (--mode)' if a.mode else ''}: {why}")
    print(f"platform {profile['platform']}, {profile['texel_density']} px/m, palette {' '.join(palette) or '(none found)'}")
    if tones and a.add_tones:
        print('added derived tones to the palette: ' + ', '.join(f'{k} {v}' for k, v in tones.items()))
    elif tones:
        print(f"{'WARN' if mode == 'stylised' else 'note'}: the palette has no {', '.join(tones)} tone: a downloaded "
              f"{'/'.join(tones)} asset is pulled to an unrelated colour. Derived from the palette: "
              + ', '.join(f'{k} {v}' for k, v in tones.items()) + '. Add them (style --force --add-tones, or edit '
              '"palette") unless the style really has none.')
    for head in ('Assets', 'Materials'):
        if recipe[head]:
            print(f'\n{head} recipe (Docs/ArtStyle.md): turn it into the numbers above, then get or build\n  {recipe[head]}')
    if not text:
        print('no Docs/ArtStyle.md: adopt a style first (art-style.py use <id> <game>), then run this with --force')


def script_of(game, o):
    """The build script a built asset names: a path relative to the game (absolute when it lives outside), or a bare
    file name from before v1.1, looked for in <game>/Art/Scripts only."""
    p = Path(o.get('script') or '')
    if not p.parts:
        return None
    p = p if p.is_absolute() else game / p
    if not p.is_file() and len(Path(o['script']).parts) == 1:
        p = game / 'Art' / 'Scripts' / o['script']
    return p.resolve() if p.is_file() else None


def restyle(a):
    """Every asset whose style stamp differs from Docs/ModelStyle.json (or all, --all) made again: downloads from the
    machine cache only (no network), with the options `get` stored; built ones through their script."""
    game = need_game(a.game)
    now = style_stamp(load_style(game))
    root = game / MODELS_DIR
    jobs, scripts, failed = {}, [], []
    for f in sorted(root.rglob('*.json')):
        if not (f.name.endswith('.model.json') or f.name.endswith('.material.json')):
            continue
        try:
            s = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError) as e:
            failed.append(f'{f.name}: {e}')
            continue
        if s.get('kind') == 'sky' or (s.get('style_hash') == now and not a.all):
            continue
        o = s.get('origin') or {}
        if o.get('type') == 'download' and o.get('key') not in jobs:
            opt = dict(o.get('options') or {})
            if not o.get('options'):                    # a sidecar from before v1.1: what it says about itself
                cols = [c.get('type') for c in s.get('colliders', [])]
                opt = {'kit': s['kit'], 'name': s['name'] if f.name.endswith('.model.json') else s['name'].split('_', 2)[2],
                       'class': s.get('class') if s.get('class') in BUDGETS else None,
                       'size_m': s.get('size_m') if isinstance(s.get('size_m'), (int, float)) else None,
                       'collider': (cols[0] if cols and cols[0] in ('box', 'convex') else 'none') if f.name.endswith('.model.json') else None}
            jobs[o['key']] = argparse.Namespace(res=o.get('res', '1k'), kit=opt.get('kit'), name=opt.get('name'),
                                                cls=opt.get('class'), used_for=o.get('used_for', ''), size_m=opt.get('size_m'),
                                                collider=opt.get('collider'), licence=o.get('licence') or CC0[0])
        elif o.get('type') == 'built' and o.get('script'):
            p = script_of(game, o)
            if p is None:
                failed.append(f"{f.name}: build script {o['script']} not found (relative to the game, or in Art/Scripts)")
            elif p not in scripts:
                scripts.append(p)
    if not jobs and not scripts and not failed:
        print(f'every asset already carries the style stamp {now}')
        return
    print(f'style {now}: {len(jobs)} downloads (from the cache) and {len(scripts)} build scripts to run again')
    t0 = time.time()
    style_now = load_style(game)
    manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
    entries, files, per = [], [], []
    try:
        for key, g in sorted(jobs.items()):
            print(key)
            t1 = time.time()
            try:
                entry, sidecar, _ = get_one(g, game, key, style_now, offline=True, manifest=manifest)
            except (ValueError, KeyError, zipfile.BadZipFile, OSError) as e:
                failed.append(f'{key}: {e}')
                print(f'  FAIL {key}: {e}')
                continue
            entries.append(entry)
            per.append((key, time.time() - t1))
            if sidecar:
                files.append(sidecar)
        for p in scripts:
            t1 = time.time()
            try:
                made = build_script(game, p)
            except ValueError as e:
                failed.append(str(e))
                print(f'  FAIL {e}')
                continue
            files += made
            per.append((p.name, time.time() - t1))
    finally:
        if entries:
            record(game, entries)
    bad, code = finish(game, files, a) if files else (0, 0)
    for what, sec in per:
        print(f'  {what:<40}{sec:7.1f} s')
    print(f'restyled in {time.time() - t0:.1f} s' + (f'; {bad} FAIL a gate' if bad else ''))
    for f in failed:
        print(f'FAIL {f}')
    if bad or code or failed:
        sys.exit(1)


# --- measure, gate, sheet, import -------------------------------------------------------------------------------------

def measure(a):
    code, _ = blender(BLENDER_DIR / 'model_gates.py', ['--measure'] + (['--px', a.px] if a.px else []) + [Path(f).resolve() for f in a.files])
    sys.exit(code)


def gate(a):
    files = sidecars(a.paths, materials=True)
    game = game_root(files[0])
    t0 = time.time()
    bad, _ = run_gates(files, game=str(game) if game else None, cls=a.cls, mode=a.mode, plat=a.platform)
    print(f'gates on {len(files)} assets in {time.time() - t0:.1f} s')
    sys.exit(1 if bad else 0)


def sheet(a):
    files = sidecars(a.paths)
    game = game_root(files[0])
    out = Path(a.out).resolve() if a.out else (game / 'Logs' / 'models' if game else Path.cwd())
    t0 = time.time()
    made = run_sheets(files, out)
    for s in made:
        print(s)
    print(f'{len(made)} sheets in {time.time() - t0:.1f} s')
    sys.exit(0 if len(made) == len(files) else 1)


def parts_report(a):
    """The moving parts of assemblies, from their sidecars (no Blender): each part's role, pivot, axis, open angle,
    LOD levels and colliders; sockets; materials; the vehicle numbers."""
    files = [f for f in sidecars(a.paths) if json.loads(f.read_text(encoding='utf-8')).get('assembly')]
    if not files:
        die('no asset with moving parts there (a sidecar with "assembly"): build one with model_parts.Assembly', 2)
    for f in files:
        s = json.loads(f.read_text(encoding='utf-8'))
        lods = '/'.join(str(l['tris']) for l in s['lods'])
        print(f"\n{s['kit']}/{s['name']}  {s['assembly']}, {s['class']}, {'x'.join(f'{d:.2f}' for d in s['dims_m'])} m, "
              f"tris {lods}, materials {', '.join(m['material'] for m in s['materials'])}" + (f" (+{', '.join(s['lod_materials'])} far)" if s.get('lod_materials') else ''))
        print('  part                  role      pivot (Blender m)        axis       motion                   shown to  colliders')
        for p in s['parts']:
            if p['role'] == 'hinge':
                motion = f"{p['sign'] * (p['open'] - p['closed']):+.0f} deg in {p['duration']:.1f} s" + (f", TOUCHES {p['sweep_hits'][:2]}" if p.get('sweep_hits') else ', clear')
            elif p['role'] == 'wheel':
                motion = f"r {p['radius']:.3f} m" + (', steers' if p.get('steer') else '') + (', drives' if p.get('drive') else '')
            else:
                motion = ''
            cols = ', '.join(sorted({c['type'] for c in p['colliders']}))
            print(f"  {p['name']:<21} {p['role']:<9} {'(' + ', '.join(f'{x:.3f}' for x in p['pivot']) + ')':<24} "
                  f"{'(' + ' '.join(f'{x:g}' for x in p['axis']) + ')':<10} {motion:<24} LOD{p['until']:<6} "
                  f"{len(p['colliders'])} {cols}")
        for so in s.get('sockets', []):
            print(f"  {so['node']:<21} socket    ({', '.join(f'{x:.3f}' for x in so['pos'])})")
        if s.get('vehicle'):
            print('  vehicle: ' + ', '.join(f'{k} {v}' for k, v in s['vehicle'].items()))


def adopt(a):
    """The normaliser for a downloaded model with moving parts: finds its parts by name and puts each origin on its
    hinge or axle, or says why it cannot. A report; a build script does the same with model_parts.repivot."""
    path = Path(a.file).resolve()
    if not path.is_file():
        die(f'no such file {path}', 2)
    if path.suffix.lower() not in ('.glb', '.gltf', '.fbx', '.obj', '.blend'):
        die(f'{path.name}: not a model file (glb, gltf, fbx, obj, blend)', 2)
    for rule in a.rule:
        if not re.fullmatch(r'[^=]+=(hinge|wheel)(:[xyz-]*)?(:[+-]?[xyz]?)?(:[+-]?[xyz])?', rule):
            die(f"--rule {rule}: write 'Pattern=hinge:axis:edge:toward' (Door=hinge:z:-x:+y) or 'Pattern=wheel:x'", 2)
    args = [path, '--front', a.front] + (['--rules', ';'.join(a.rule)] if a.rule else []) + (['--save', Path(a.save).resolve()] if a.save else [])
    with timed('adopt'):
        code, lines = blender(BLENDER_DIR / 'model_parts.py', args, show=False, tail=0)
    for line in lines:
        if not line.startswith(('Traceback', '  File', 'Error:')) and 'INFO:' not in line:
            print(line)
    sys.exit(code)


def do_import(a):
    sys.exit(unity_import(need_game(a.game)))


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    classes = sorted(BUDGETS)

    s = sub.add_parser('search')
    s.add_argument('query')
    s.add_argument('--source', choices=['polyhaven', 'ambientcg'])
    s.add_argument('--type', choices=['model', 'texture', 'hdri'], default='model')
    s.add_argument('--mode', choices=['realistic', 'stylised'], default='realistic', help='whose triangle budget the listing shows')
    s.add_argument('--platform', choices=['pc', 'mobile'], default='pc')
    s.add_argument('-n', type=int, default=8)
    s.set_defaults(fn=search)

    s = sub.add_parser('style')
    s.add_argument('game')
    s.add_argument('--mode', choices=['realistic', 'stylised'])
    s.add_argument('--platform', choices=['pc', 'mobile'])
    s.add_argument('--texel-density', type=int, help='px per metre on PC: 512 third person, 1024 first person, 256 top down')
    s.add_argument('--add-tones', action='store_true', help='append the derived wood, stone, metal and foliage tones the palette lacks')
    s.add_argument('--force', action='store_true')
    s.set_defaults(fn=style)

    def after(p):
        p.add_argument('--no-gate', action='store_true')
        p.add_argument('--no-sheet', action='store_true')
        p.add_argument('--no-import', action='store_true', help='skip the Unity import (run `models.py import <game>` once after a batch)')

    s = sub.add_parser('get')
    s.add_argument('game')
    s.add_argument('--used-for', required=True, help='the role in the game, for the manifest')
    s.add_argument('--res', choices=['1k', '2k'], default='1k', help='the source maps to download; the PNG side follows the texel density, never above this')
    s.add_argument('--kit', help='folder under Assets/Art/Models (default Props, Surfaces or Skies)')
    s.add_argument('--name', help='asset name (default from the key; one key only)')
    s.add_argument('--class', dest='cls', choices=classes, help='default by size: small, medium or large prop')
    s.add_argument('--size-m', type=float, help='a tiling surface: the metres one tile covers, when the library does not say')
    s.add_argument('--collider', choices=['convex', 'box', 'none'])
    after(s)
    s.add_argument('keys', nargs='+')
    s.set_defaults(fn=get)

    s = sub.add_parser('build')
    s.add_argument('game')
    s.add_argument('script', help='a build script, absolute or inside the game (Art/Scripts/<name>.py)')
    s.add_argument('--platform', choices=['pc', 'mobile'])
    after(s)
    s.set_defaults(fn=build)

    s = sub.add_parser('restyle')
    s.add_argument('game')
    s.add_argument('--all', action='store_true', help='every asset, not only those with an old style stamp')
    after(s)
    s.set_defaults(fn=restyle)

    s = sub.add_parser('measure')
    s.add_argument('--px', help='a texture side, to print texel density')
    s.add_argument('files', nargs='+')
    s.set_defaults(fn=measure)

    s = sub.add_parser('gate')
    s.add_argument('--class', dest='cls', choices=classes, help='default: the class in the sidecar')
    s.add_argument('--mode', choices=['stylised', 'realistic'])
    s.add_argument('--platform', choices=['pc', 'mobile'])
    s.add_argument('paths', nargs='+')
    s.set_defaults(fn=gate)

    s = sub.add_parser('sheet')
    s.add_argument('--out', help='default <game>/Logs/models')
    s.add_argument('paths', nargs='+')
    s.set_defaults(fn=sheet)

    s = sub.add_parser('import')
    s.add_argument('game')
    s.set_defaults(fn=do_import)

    s = sub.add_parser('parts')
    s.add_argument('paths', nargs='+')
    s.set_defaults(fn=parts_report)

    s = sub.add_parser('adopt')
    s.add_argument('file', help='a model file (glb, gltf, fbx, obj, blend): data only, nothing in it runs')
    s.add_argument('--rule', action='append', default=[],
                   help="'Door*=hinge:z:-x:+y' (kind:axis:edge:opens toward) or 'Wheel*=wheel:x'; default: by name")
    s.add_argument('--front', default='auto', choices=['auto', '-y', '+y', '+x', '-x'],
                   help="where the model's front faces as it comes; auto: toward parts named hood, windscreen, headlight...")
    s.add_argument('--save', help='write the re-pivoted scene as a .blend for a build script')
    s.set_defaults(fn=adopt)

    a = ap.parse_args()
    if a.cmd == 'get' and a.name and len(a.keys) > 1:
        die('--name goes with one key', 2)
    for flag in ('kit', 'name'):                     # they become file and material names: T_<Kit>_<Name>_BaseMap.png
        v = getattr(a, flag, None) if a.cmd == 'get' else None
        if v and not re.fullmatch(r'[A-Za-z][A-Za-z0-9]*', v):
            die(f'--{flag} {v}: letters and digits only, starting with a letter (PascalCase)', 2)
    try:
        a.fn(a)
    except OSError as e:
        if not isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError)):
            die(str(e))
        die(f"network error: {getattr(e, 'reason', e)} (check the terminal's proxy settings and that the library answers)")


if __name__ == '__main__':
    main()
