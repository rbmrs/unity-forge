#!/usr/bin/env python3
"""The tracer build (forge-game, "Tracer build"): one timed command from an empty folder to a playable first build.
Run it through the kit's command line, never on its own:

  python3 <forge>/tools/forge.py tracer --slug <slug> --genre third-person|top-down|platformer --style <id> [options]
  python3 <forge>/tools/forge.py tracer --resume <game folder or slug>

Unity runs one at a time (it locks the project). Blender model work, the font and the Freesound downloads run beside it,
each lane in its own staging folder under <game>/Logs/tracer/stage-*, so no lane writes into Assets/ or the manifest
while the editor has the project open; the good stages are merged before the one model import. Every check runs; a
failed one fails the command (exit 1). Docs/Timing.md is written whatever happens: each step's id, lane, time and
result, and the exit checks. --resume skips the steps that Timing.md records as ok and runs the rest and every check
again. The GitHub repo (unless --no-remote) is made and pushed only when every check passes.
Python 3.9+, standard library only.
"""
import hashlib, json, os, re, shlex, shutil, subprocess, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import forge as F

KIT = Path(__file__).resolve().parents[1]
TOOLS = KIT / 'tools'
TEMPLATE = KIT / 'templates' / 'unity-game-tracer'
STYLES = KIT / 'docs' / 'art-styles' / 'styles.json'
PY = sys.executable
UA = {'User-Agent': 'unity-forge-tracer/1.0'}

# genre -> the starter's view and layout family. casual and fps are refused with the reason.
VIEWS = {'third-person': 'third-person', 'top-down': 'top-down', 'platformer': 'platformer'}
REFUSED = {
    'casual': 'a casual game is a phone game played by touch (forge-mobile): the tracer makes desktop games with a '
              'keyboard and mouse brawl or platform loop, which is not a casual game. Make it by the forge-game steps '
              '(new-game --platform mobile).',
    'fps': 'a first-person game needs its own motor and an arms rig (forge-characters, fps): build it by the forge-game '
           'steps.',
}
# The setting a style's games take place in, by the words of its name, settings and moods: which signature set the kit
# builds (tools/blender/model_sets.py: wall, landmark, set pieces, ground dressing, backdrop), the target shapes, the
# ground word for footsteps, and how decor props are picked from Poly Haven: tag and category words that fit (with
# weights), and words that never belong there (a wet-floor sign in a Victorian factory, a plastic crate on a frontier).
NO_MODERN = ('plastic', 'modern', 'contemporary', 'office', 'computer', 'electric', 'electrical', 'electronic',
             'electronics', 'safety', 'caution', 'warning', 'sign', 'signage', 'cone', 'cardboard', 'propane', 'lpg',
             'gasoline', 'petrol', 'aircon', 'fluorescent', 'monobloc', 'tv', 'television', 'phone', 'gaming',
             'console', 'extinguisher', 'bleach', 'cleaner', 'janitorial', 'sanitation', 'microwave', 'laptop',
             'video', 'cd', 'stereo', 'loudspeaker', 'megaphone', 'thermos', 'toy', 'sport', 'sports', 'ball',
             'traffic', 'hazard', 'hose', 'sprinkler', 'utility', 'generator', 'compressor', 'trash', 'garbage')
INDOOR = ('bookshelf', 'cabinet', 'nightstand', 'sofa', 'couch', 'bed', 'bedroom', 'living room', 'dining', 'commode',
          'drawer', 'mirror', 'upholstery', 'ottoman', 'lounge', 'cupboard')
# an open arena is no room: chairs and tables read as furniture left outside; an animal figure or a fish fits no setting
NO_ROOM = ('chair', 'chairs', 'table', 'tables', 'stool', 'desk', 'armchair', 'seating', 'animal', 'animals', 'whale',
           'fish', 'dolphin', 'bird', 'figurine', 'underwater', 'nautical')
NO_PERIOD = ('antique', 'victorian', 'gothic', 'medieval', 'ornate', 'fancy', 'chandelier', 'colonial', 'farmhouse',
             'chinese', 'asian', 'sword', 'shield', 'mace', 'wicker', 'floral', 'tea', 'elegant', 'goblet')
SETTINGS = {
    'steampunk': {
        'words': r'steam|steampunk|clockwork|victorian|airship|brass|foundry|foundries|boiler|undercity|submarine|inventor|'
                 r'zeppelin|factory|factories|whaling|cog|engineering',
        'targets': ['drum', 'crate'], 'ground': 'metal',
        'tags': {'brass': 3, 'copper': 3, 'victorian': 3, 'gear': 3, 'steam': 3, 'clock': 3, 'gauge': 2, 'valve': 2,
                 'pipe': 2, 'pipes': 2, 'wrench': 2, 'machinery': 2, 'factory': 2, 'antique': 2, 'vintage': 2,
                 'lantern': 2, 'iron': 2, 'microscope': 2, 'workshop': 1, 'industrial': 1, 'rusted': 1, 'barrel': 1,
                 'metal': 1, 'tool': 1, 'tools': 1, 'lamp': 1, 'chest': 1, 'crate': 1},
        'cats': ('Tools & Equipment', 'Barrels & Drums', 'Pipes', 'Workshop', 'Lighting/Portable', 'Boxes & Crates'),
        'deny': NO_MODERN + INDOOR + NO_ROOM + ('garden', 'gardening', 'chinese', 'asian', 'plant', 'food', 'radioactive',
                                               'gothic', 'furniture'),
    },
    'frontier': {
        'words': r'frontier|wild west|western|ranch|cowboy|prairie|saloon|homestead|farm|farmland|farmhouse|countryside|rural|'
                 r'mining camp|mining town|gold rush|abandoned town|abandoned mine|roadside|small-town|canyon|rail ?yard|barn',
        'targets': ['drum', 'crate'], 'ground': 'dirt',
        'tags': {'farm': 3, 'farmhouse': 3, 'rustic': 3, 'barrel': 3, 'wagon': 3, 'hay': 3, 'saddle': 3, 'trough': 3,
                 'fence': 3, 'colonial': 2, 'crate': 2, 'wooden': 2, 'wood': 2, 'lantern': 2, 'bucket': 2, 'axe': 2,
                 'rope': 2, 'log': 2, 'stump': 2, 'cart': 2, 'wheel': 2, 'spade': 2, 'wicker': 1, 'basket': 1,
                 'weathered': 1, 'worn': 1, 'old': 1, 'ladder': 1, 'stool': 1, 'bench': 1, 'rock': 1, 'rocks': 1},
        'cats': ('Barrels & Drums', 'Boxes & Crates', 'Baskets & Buckets', 'Hand Tools', 'Garden Tools', 'Logs',
                 'Rocks & Stone', 'Benches', 'Lanterns'),
        'deny': NO_MODERN + INDOOR + NO_ROOM + ('gothic', 'chandelier', 'marble', 'chinese', 'asian', 'ornate', 'fancy',
                                      'industrial', 'ceramic', 'vase', 'katana', 'ninja', 'food', 'radioactive'),
    },
    'scifi': {
        'words': r'space|space station|orbital|research station|mining station|test station|laboratory|laboratories|lab|tech|'
                 r'high-tech|cyber|cyberspace|cyberpunk|neon|digital|future|futuristic|retro-future|corporate|moon|lunar|'
                 r'starship|spaceship|spacecraft|colony|alien|mars|megacity|megacities|computer|mainframe|simulation|'
                 r'research|reactor|mecha|test facility|sterile|android|robot|derelict ship|light-cycle|wireframe',
        'targets': ['crate', 'orb'], 'ground': 'metal',
        'tags': {'circuit': 3, 'computer': 3, 'lab': 3, 'laboratory': 3, 'science': 3, 'spacecraft': 3, 'server': 3,
                 'electronic': 2, 'electronics': 2, 'electrical': 2, 'power': 2, 'generator': 2, 'machine': 2,
                 'machinery': 2, 'steel': 2, 'cable': 2, 'cables': 2, 'space': 2, 'lunar': 2, 'extraterrestrial': 2,
                 'industrial': 1, 'metal': 1, 'utility': 1, 'container': 1, 'equipment': 1, 'modular': 1, 'box': 1},
        'cats': ('Electrical', 'Utility Equipment', 'Devices & Instr', 'Computing', 'Extraterrestrial'),
        'deny': NO_PERIOD + ('wood', 'wooden', 'rustic', 'straw', 'ceramic', 'clay', 'food', 'plant', 'garden',
                             'cardboard', 'toy', 'brass', 'leather', 'fabric', 'machete', 'knife', 'blade', 'axe',
                             'hatchet') + INDOOR + NO_ROOM,
    },
    'medieval': {
        'words': r'medieval|castle|cathedral|gothic|graveyard|abbey|crypt|kingdom|dungeon|fantasy|orc|knight|'
                 r'monastery|monasteries|palace|court|siege|viking|norman|tavern|chapel|fortress|feudal|keep|dragon|crusade|'
                 r'byzantine|roman|moorish|mosque|madrasa|basilica|olympus|troy|trojan|underworld|edo|ninja|dojo|'
                 r'shrine|temple|manuscript|tapestry|haunted',
        'targets': ['urn', 'totem'], 'ground': 'stone',
        'tags': {'medieval': 4, 'gothic': 3, 'castle': 3, 'fort': 3, 'chest': 3, 'sword': 3, 'shield': 3, 'mace': 3,
                 'knight': 3, 'crusades': 3, 'cauldron': 3, 'throne': 3, 'banner': 3, 'stone': 2, 'barrel': 2,
                 'candle': 2, 'candleholders': 2, 'lantern': 2, 'axe': 2, 'statue': 2, 'torch': 2, 'goblet': 2,
                 'chalice': 2, 'wooden': 2, 'wood': 1, 'iron': 1, 'antique': 1, 'rustic': 1, 'ornate': 1,
                 'bucket': 1, 'basket': 1, 'crate': 1, 'pot': 1},
        'cats': ('Weapons/Bladed', 'Weapons/Shields', 'Weapons/Blunt', 'Chests', 'Barrels & Drums', 'Sculptures',
                 'Candles', 'Baskets & Buckets'),
        'deny': NO_MODERN + NO_ROOM + ('gun', 'rifle', 'pistol', 'firearms', 'grenade', 'car', 'tyre', 'tire', 'steel',
                             'industrial', 'metal stool', 'victorian', 'chinese', 'asian', 'food', 'radioactive',
                             'underwater', 'contemporary'),
    },
    'war': {
        'words': r'war|war-torn|military|bunker|checkpoint|wasteland|post-apocalyptic|apocalypse|apocalyptic|battlefield|trench|'
                 r'scrapyard|junkyard|refugee|army|armies|battle|ruined city|fortress city|outpost|warfare|salt flats|'
                 r'barricade|dogfight',
        'targets': ['drum', 'crate'], 'ground': 'gravel',
        'tags': {'military': 4, 'army': 4, 'ammunition': 3, 'ammo': 3, 'jerrycan': 3, 'scrapyard': 3, 'junkyard': 3,
                 'gasmask': 3, 'respirator': 3, 'warfare': 3, 'combat': 2, 'radio': 2, 'tyre': 2, 'tire': 2,
                 'rusted': 2, 'rust': 2, 'fuel': 2, 'barrel': 2, 'crate': 2, 'debris': 2, 'medical': 2, 'survival': 2,
                 'concrete': 2, 'barrier': 2, 'old': 1, 'worn': 1, 'weathered': 1, 'metal': 1, 'trash': 1,
                 'wheel': 1, 'generator': 1},
        'cats': ('Military', 'Tanks & Jerrycans', 'Barrels & Drums', 'Parts & Accessories', 'Traffic & Sa'),
        'deny': ('ornate', 'fancy', 'victorian', 'gothic', 'chandelier', 'vase', 'decorative', 'elegant', 'toy',
                 'gaming', 'sofa', 'couch', 'bed', 'tea', 'floral', 'food', 'chinese', 'asian', 'plant', 'garden',
                 'gardening', 'cleaning', 'bleach') + INDOOR + NO_ROOM,
    },
    'urban': {
        'words': r'city|cities|cityscape|street|backstreet|rooftop|skate|plaza|piazza|subway|diner|suburb|suburban|hotel|'
                 r'office|parking|highway|tokyo|new york|paris|mall|shopping|train yard|downtown|alley|night market|'
                 r'apartment|metro|nightclub|motel|gas station|police station|housing estate|bureau|civic|1920s|1940s|1950s|'
                 r'1960s|1980s|miami|courtroom|heist|garage|town|townhouse|carnival|casino|circus|fairground|theatre|museum|'
                 r'gallery|modernist|studio|living room|bedroom|playground|slum|hostel|harbour district|port city|skyscraper',
        'targets': ['crate', 'drum'], 'ground': 'concrete',
        'tags': {'urban': 4, 'city': 4, 'street': 4, 'hydrant': 4, 'traffic': 3, 'barrier': 3, 'bin': 3, 'trash': 3,
                 'dumpster': 3, 'garbage': 3, 'manhole': 3, 'aircon': 3, 'graffiti': 3, 'road': 2, 'sign': 2,
                 'cone': 2, 'utility': 2, 'electrical': 2, 'bench': 2, 'ventilation': 2, 'cardboard': 2,
                 'concrete': 2, 'security': 2, 'commercial': 2, 'rubbish': 2, 'lamp': 1, 'crate': 1, 'plastic': 1,
                 'box': 1, 'modern': 1},
        'cats': ('Traffic & Sa', 'Utility Equipment', 'Street & Outdoor', 'Electrical', 'Cans, Tins', 'Waste'),
        'deny': NO_PERIOD + NO_ROOM + ('wooden crate', 'chest', 'wicker', 'ceramic', 'tea', 'bed', 'farmhouse', 'garden',
                             'gardening', 'plant'),
    },
    'nature': {
        'words': r'forest|jungle|island|meadow|garden|wilderness|mountain|sea|ocean|coast|coastline|coastal|beach|swamp|'
                 r'cavern|cave|desert|dune|highland|hills|hillside|field|park|ruins|sky island|valley|lake|lakeside|river|'
                 r'riverside|reef|glade|grove|savanna|tundra|snowy|canyon|archipelago|pastoral|pilgrimage|wheat|harbour|'
                 r'seaside|village',
        'targets': ['totem', 'urn'], 'ground': 'grass',
        # alpha-cut plants are candidates again (G21's far-foliage band, #20): the gates decide per asset, and a plant
        # whose nearer LODs lose its outline fails and the next candidate is used
        'tags': {'rock': 3, 'rocks': 3, 'boulder': 3, 'log': 3, 'stump': 3, 'mushroom': 3, 'ruin': 3,
                 'ruins': 3, 'forest': 3, 'stone': 2, 'stones': 2, 'tree': 2, 'trunk': 2, 'branch': 2, 'branches': 2,
                 'roots': 2, 'moss': 2, 'fern': 2, 'plant': 2, 'shrub': 2, 'bush': 2, 'column': 2, 'ancient': 2, 'crate': 2, 'barrel': 2, 'axe': 2, 'statue': 1,
                 'nature': 1, 'natural': 1, 'weathered': 1, 'wooden': 1, 'basket': 1, 'bucket': 1},
        'cats': ('Nature/Rocks', 'Nature/Plants', 'Rocks & Stone', 'Logs', 'Wooden Crates', 'Wooden Barrel', 'Baskets & Buckets',
                 'Axes & Hatchets', 'Digging Tools', 'Fire Pits'),
        'deny': NO_MODERN + NO_ROOM + ('furniture', 'chair', 'table', 'sofa', 'bed', 'potplant', 'terracotta', 'car', 'tyre',
                             'food', 'gothic', 'victorian', 'chandelier', 'industrial', 'steel', 'metal') + INDOOR,
    },
}
# a style family leans toward a setting when its words are few
FAMILY_LEAN = {'sci-fi/neon': 'scifi', 'retro-hardware': 'scifi', 'design/architecture': 'urban', 'noir/monochrome': 'urban',
               'fine-art movement': 'nature', 'painterly': 'nature', 'toon/cel': 'urban', 'anime': 'nature',
               'craft/material': 'nature', 'graphic/flat': 'nature', 'realistic': 'urban'}
# never decor on the ground: what hangs from a ceiling or a wall, doors and windows, paper and clothes, tableware
NOT_DECOR = ('Lighting/Ceiling', 'Lighting/Wall', 'Wall Decor', 'Architecture/Doors', 'Architecture/Windows',
             'Office & Stationery', 'Apparel', 'Food & Kitchen', 'Ground Cover', 'Trees/', 'Leisure/', 'Animal Figures',
             'Furniture/Tables', 'Furniture/Seating/Chairs', 'Furniture/Beds')
TARGET_SOUND = {'drum': ('metal barrel hit', 'metal crash'), 'crate': ('wood impact', 'wood crate break'),
                'orb': ('glass hit', 'glass break'), 'urn': ('ceramic hit', 'pottery break'),
                'totem': ('wood knock', 'wood break')}
LAYOUTS = {'third-person': ['ring', 'lanes', 'clusters'], 'top-down': ['ring', 'lanes', 'clusters'], 'platformer': ['platforms']}
# cue: takes, shortest and longest seconds, placed in the world (mono, 3D)
CUES = {'footstep': (3, 0.08, 0.7, True), 'swing': (2, 0.1, 0.9, True), 'hit': (2, 0.05, 1.0, True),
        'break': (1, 0.2, 2.5, True), 'win': (1, 0.5, 4.0, False), 'lose': (1, 0.5, 4.0, False)}
RMS = {'footstep': -30.0, 'swing': -26.0, 'hit': -22.0, 'break': -22.0, 'win': -22.0, 'lose': -22.0}
WEIGHTS = {'thin': 100, 'extralight': 200, 'light': 300, 'regular': 400, 'medium': 500, 'semibold': 600, 'bold': 700,
           'extrabold': 800, 'black': 900}
PROP_CATEGORIES = {'props', 'industrial', 'furniture', 'decorative', 'tools', 'containers', 'rocks', 'plants', 'seating',
                   'electronics', 'lighting', 'structures', 'shelves', 'table', 'vases', 'appliances', 'nature',
                   'weapons'}


def die(msg, code=1):
    print(f'tracer: {msg}', file=sys.stderr)
    sys.exit(code)


def sha(text):
    return hashlib.sha1(text.encode('utf-8')).hexdigest()


def words_of(text):
    """'PavingStones092' or 'aerial_asphalt_01' -> 'paving stones' / 'aerial asphalt'."""
    text = re.sub(r'([a-z])([A-Z])', r'\1 \2', text.split(':', 1)[-1])
    return ' '.join(w for w in re.split(r'[\s_\-\d]+', text.lower()) if w)


def pascal_key(key):
    ident = key.split(':', 1)[-1]
    return ''.join(p[:1].upper() + p[1:] for p in re.split(r'[_\-]+', ident) if p)


def fetch(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def reachable(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA, method='HEAD'), timeout=15):
            return True
    except urllib.error.HTTPError as e:
        return e.code < 500           # the site answered
    except Exception:
        return False


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


# --- the run: steps with ids, lanes and times; Docs/Timing.md ----------------------------------------------------------

class Run:
    def __init__(self, path, done=None, carried=None, wall_before=0.0):
        self.lock = threading.Lock()
        self.t0 = time.time()
        self.rows = []                      # (id, lane, step, start s, seconds, ok, note)
        self.carried = carried or []        # rows from the run --resume continues
        self.done = done or set()           # ids recorded ok before: skipped
        self.checks = []                    # (check, ok, evidence)
        self.failures = []
        self.ran = False                    # a production step ran in this invocation
        self.wall_before = wall_before
        self.set_game(path)

    def set_game(self, path):
        self.game = path
        self.logs = path / 'Logs' / 'tracer'

    def log(self, name):
        self.logs.mkdir(parents=True, exist_ok=True)
        return self.logs / f'{name}.log'

    def skip(self, sid, force=False):
        return sid in self.done and not force

    def step(self, sid, lane, name, cmd, log=None, ok_codes=(0,), force=False):
        """One command, its output to Logs/tracer/<sid>.log; its exit code (0 for a step skipped on --resume)."""
        if self.skip(sid, force):
            return 0
        log = log or self.log(sid)
        start = time.time()
        try:
            with open(log, 'w', encoding='utf-8', errors='replace') as out:
                out.write('$ ' + ' '.join(shlex.quote(str(c)) for c in cmd) + '\n')
                out.flush()
                code = subprocess.run(F.resolved(cmd), stdout=out, stderr=subprocess.STDOUT).returncode
        except OSError as e:
            code = 127
            with open(log, 'a', encoding='utf-8') as out:
                out.write(f'\n{e}\n')
        self.add(sid, lane, name, start, time.time() - start, code in ok_codes, f'exit {code}, Logs/tracer/{log.name}')
        return code

    def timed(self, sid, lane, name, fn, *args, force=False):
        """A step of our own; its result, or None when it raised (recorded as failed, never a traceback mid-run)."""
        if self.skip(sid, force):
            return True
        start = time.time()
        try:
            result = fn(*args)
        except Exception as e:
            with open(self.log(sid), 'w', encoding='utf-8') as out:
                traceback.print_exc(file=out)
            self.add(sid, lane, name, start, time.time() - start, False, f'{type(e).__name__}: {e}')
            return None
        self.add(sid, lane, name, start, time.time() - start, result is not False, '')
        return result

    def add(self, sid, lane, name, start, seconds, ok, note):
        with self.lock:
            self.ran = True
            self.rows.append((sid, lane, name, start - self.t0, seconds, ok, note))
            print(f'  {time.time() - self.t0:6.0f} s  {lane:<8} {name:<58} {seconds:6.1f} s  {"ok" if ok else "FAILED"}'
                  + (f'  ({note})' if note and not ok else ''), flush=True)

    def ok(self, sid):
        """The step is ok in this run or was ok before (--resume)."""
        mine = [r for r in self.rows if r[0] == sid]
        return mine[-1][5] if mine else sid in self.done

    def fail(self, what):
        with self.lock:
            self.failures.append(what)

    def check(self, name, ok, evidence):
        self.checks.append((name, ok, evidence))
        print(f'  check  {"PASS" if ok else "FAIL"}  {name}: {evidence}', flush=True)


def read_timing(game):
    """(args, ok ids, rows as they were, wall seconds before) from a game's Docs/Timing.md."""
    path = game / 'Docs' / 'Timing.md'
    if not path.is_file():
        die(f'{path} is missing: --resume continues a tracer run (start one with --slug)', 2)
    text = path.read_text(encoding='utf-8')
    m = re.search(r'<!-- tracer-args: (\{.*?\}) -->', text)
    if not m:
        die(f'{path} has no tracer-args line: it was not written by this tracer', 2)
    args = json.loads(m[1])
    wall = re.search(r'<!-- tracer-wall: ([\d.]+) -->', text)
    rows, done, failed = [], set(), set()
    for line in text.splitlines():
        cols = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cols) == 6 and cols[2].startswith('`') and cols[2].endswith('`'):
            sid = cols[2].strip('`')
            ok = cols[5] == 'ok' or cols[5].startswith('ok ')
            rows.append((sid, cols[1], cols[3], cols[0], cols[4], ok))
            if ok:
                done.add(sid)
            else:
                failed.add(sid)
    return args, done, rows, float(wall[1]) if wall else 0.0, failed


def write_timing(run, a, title, style):
    """Docs/Timing.md: every step (carried from an earlier run too), the total, the exit checks, the args for --resume."""
    game = run.game
    if not game.is_dir():
        return None
    wall = time.time() - run.t0
    total = run.wall_before + wall
    mine = sorted(run.rows, key=lambda r: r[3])
    ran_ids = {r[0] for r in mine}
    lines = [f'# Tracer timing: {title}', '',
             f'Made by `forge.py tracer` on {time.strftime("%Y-%m-%d %H:%M")}: genre {a["genre"]}, art style {style}, '
             f'host {F.platform.system()} {F.platform.machine()}.', '',
             'Lanes run side by side: `unity` (one editor at a time), `art` and `blender` (Blender in the background, in '
             'staging folders), `sound` (the font and Freesound). `Start s` is seconds from the start of the run that made '
             'the row (`earlier` for a row carried from the run `--resume` continued).', '',
             '| Start s | Lane | Id | Step | Time s | Result |', '|---:|---|---|---|---:|---|']
    for sid, lane, name, start, secs, ok in run.carried:
        if sid not in ran_ids and (ok or sid.startswith('prop-')):   # a refused prop candidate stays refused
            lines.append(f'| earlier | {lane} | `{sid}` | {name} | {secs} | {"ok" if ok else "FAILED earlier"} |')
    for sid, lane, name, start, secs, ok, note in mine:
        lines.append(f'| {start:.0f} | {lane} | `{sid}` | {name} | {secs:.1f} | {"ok" if ok else "FAILED: " + note.replace("|", "/")} |')
    busy = sum(r[4] for r in mine)
    lines += ['', f'**Total, empty folder to a playable build: {total:.0f} s ({total / 60:.1f} min)**'
              + (f' (this run {wall:.0f} s after {run.wall_before:.0f} s before --resume)' if run.wall_before else '')
              + f'. The steps of this run add up to {busy:.0f} s; lanes side by side saved {max(0.0, busy - wall):.0f} s.', '',
              '## Exit checks', '', '| Check | Result | Evidence |', '|---|---|---|']
    for name, ok, ev in run.checks:
        lines.append(f'| {name} | {"PASS" if ok else "FAIL"} | {ev.replace("|", "/")} |')
    for f in run.failures:
        lines.append(f'| {f.replace("|", "/")} | FAIL | a step failed |')
    lines += ['', 'Not checked by the command: how it plays and looks (the in-play shots and a play round with the person) '
              'and the sounds by ear (automatic picks are listed in Docs/ThirdPartyNotices.md).', '',
              f'<!-- tracer-args: {json.dumps(a, sort_keys=True)} -->', f'<!-- tracer-wall: {total:.1f} -->']
    write(game / 'Docs' / 'Timing.md', '\n'.join(lines) + '\n')
    return total


# --- style, palette, look ----------------------------------------------------------------------------------------------

def hex_rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def rgb_hex(c):
    return '#' + ''.join('%02x' % int(round(max(0.0, min(1.0, v)) * 255)) for v in c)


def palette_roles(palette):
    """The colours a tracer scene needs, picked from the style's palette by lightness and colourfulness."""
    import colorsys
    cols = [hex_rgb(h) for h in palette if re.match(r'^#[0-9a-fA-F]{6}$', h)] or \
        [hex_rgb(h) for h in ('#f2f2f2', '#3c4654', '#e8553d', '#f2d15c', '#7fb8e0', '#6b7a5a')]

    def luma(c):
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def chroma(c):
        return max(c) - min(c)

    def mix(x, y, t):
        return tuple(x[i] + (y[i] - x[i]) * t for i in range(3))

    def hue(c):
        return colorsys.rgb_to_hsv(*c)[0]

    by_luma = sorted(cols, key=luma)
    by_chroma = sorted(cols, key=chroma, reverse=True)
    accent = by_chroma[0]
    others = [c for c in by_chroma[1:] if min(abs(hue(c) - hue(accent)), 1 - abs(hue(c) - hue(accent))) > 0.08]
    accent2 = (others or by_chroma[1:] or [accent])[0]
    blues = [c for c in cols if 0.5 < hue(c) < 0.7 and chroma(c) > 0.1 and luma(c) > 0.35]
    # no blue in the palette (a grey or warm style): its lightest colour, a little darker, never a blue it lacks
    sky = max(blues, key=luma) if blues else mix(by_luma[-1], by_luma[len(by_luma) // 2], 0.3)
    greens = [c for c in cols if 0.15 < hue(c) < 0.45 and chroma(c) > 0.1]
    ground = min(greens, key=luma) if greens else by_luma[min(1, len(by_luma) - 1)]
    white = (1.0, 1.0, 1.0)
    return {'light': rgb_hex(by_luma[-1]), 'dark': rgb_hex(by_luma[0]), 'accent': rgb_hex(accent),
            'accent2': rgb_hex(accent2), 'sky': rgb_hex(sky), 'horizon': rgb_hex(mix(sky, white, 0.55)),
            'ground': rgb_hex(ground), 'sun': rgb_hex(mix(white, (1.0, 0.85, 0.6), 0.25))}


def guide_part(guide, head):
    m = re.search(rf'^### {head}\s*\n(.*?)(?=^#{{2,3}} |\Z)', guide, re.M | re.S)
    return m[1] if m else ''


def style_look(guide):
    """Post, fog and shadows from the art guide's words (Lighting and atmosphere, Post-processing)."""
    light, post = guide_part(guide, 'Lighting and atmosphere'), guide_part(guide, 'Post-processing')
    if re.search(r'tonemapping[^.]{0,20}\bnone\b|no tonemapping|tonemapping off', post, re.I):
        tone = 'None'
    elif re.search(r'\bACES\b', post):
        tone = 'ACES'
    else:
        tone = 'Neutral'

    def said(word, negations):
        return bool(re.search(word, post, re.I)) and not re.search(negations, post, re.I)

    def number(pattern):
        m = re.search(pattern, post, re.I)
        return float(m[1]) if m else 0.0
    low_sun = re.search(r'(?:light|sun)[^.]{0,40}?\bat (\d+)(?: to (\d+))? degrees', light, re.I)
    fog = bool(re.search(r'\bfog\b|\bhaze\b|\bmist\b', light, re.I)) and not re.search(r'fog off|no fog|without fog|fog is off', light, re.I)
    return {'tonemapping': tone, 'bloom': said(r'\bbloom\b', r'\bno bloom|bloom off|without bloom|no\b[^.]{0,30}\bbloom'),
            'fog': fog, 'fogDensity': 0.012,
            'hardShadows': bool(re.search(r'hard shadows?|sharp shadows?|shadows? (?:are |is )?hard|soft shadows off', light, re.I)),
            'sunPitch': float(low_sun[2] or low_sun[1]) if low_sun else 50.0, 'sunYaw': -35.0, 'sunIntensity': 1.3,
            # the camera fill (a share of the sun): low for a low-key guide, where the dark side is the look
            'fill': 0.25 if re.search(r'low[- ]key|chiaroscuro|silhouett|noir', light, re.I) else 0.6,
            'fillMin': 0.4 if re.search(r'low[- ]key|chiaroscuro|silhouett|noir', light, re.I) else 0.9,
            'saturation': max(-100.0, min(100.0, number(r'saturation\s*([+-]?\d+)'))),
            'contrast': max(-100.0, min(100.0, number(r'contrast\s*([+-]?\d+)'))),
            'vignette': said(r'\bvignette\b', r'no vignette|no\b[^.]{0,30}\bvignette'),
            'grain': said(r'film grain|\bgrain\b', r'no grain|no\b[^.]{0,30}\bgrain')}


# styles whose words point the wrong way, set by hand (id: setting). styles.json has no setting field; when it gets one,
# setting_of prefers it over this table and the words.
SETTING_OVERRIDES = {
    '040': 'scifi',          # vector display: deep space, a trench run in a wireframe battlefield (not a war trench)
    '062': 'steampunk',      # blueprint: engineering workshop, factory floor, machine interior
    '036': 'urban',          # PS1: foggy abandoned town, megacity slums
    '053': 'urban',          # porcelain: imperial China, Dutch canal town, tea house
    '025': 'nature',         # watercolour: ruined temples in pale deserts, underwater caverns (ruins, not a keep)
}


def setting_words(name):
    """SETTINGS[name]'s words as one pattern on whole words: 'court' never in 'courtyard', 'mall' never in 'small',
    a plural s or es allowed."""
    return re.compile(r'\b(?:' + SETTINGS[name]['words'] + r')(?:s|es)?\b', re.I)


def setting_of(style, given=None):
    """(setting, why): --set when given; else the style's own 'setting' field (styles.json) or SETTING_OVERRIDES; else
    the SETTINGS entry whose words the style's name (x3), first setting (x3), other settings (x2) and moods (x1) hit
    most, on whole words; a style family breaks a tie or fills in when nothing hits."""
    if given:
        return given, 'given (--set)'
    if style.get('setting') in SETTINGS:
        return style['setting'], 'the style\'s own setting (styles.json)'
    if style.get('id') in SETTING_OVERRIDES:
        return SETTING_OVERRIDES[style['id']], 'set by hand for this style (tracer.py SETTING_OVERRIDES)'
    parts = [(style['name'], 3)] + [(t, 3 if i == 0 else 2) for i, t in enumerate(style.get('settings', []))] + \
        [(t, 1) for t in style.get('moods', [])]
    scores = {}
    for name in SETTINGS:
        pat = setting_words(name)
        scores[name] = sum(w * len(pat.findall(t)) for t, w in parts)
    lean = FAMILY_LEAN.get(style.get('family'), 'nature')
    scores[lean] += 0.5
    best = max(SETTINGS, key=lambda k: scores[k])
    hits = ', '.join(f'{k} {v:g}' for k, v in sorted(scores.items(), key=lambda kv: -kv[1]) if v >= 1)
    return best, f'by the words of its name, settings and moods ({hits or "none: its family " + style.get("family", "")})'


# --- fonts: the guide's font from google/fonts, or a local one with its licence --------------------------------------

def guide_fonts(guide):
    """[(family, weight, italic)] the guide's UI section names, in order ("such as Rye, Vast Shadow or ...")."""
    ui = guide_part(guide, 'UI and effects') + ' ' + guide_part(guide, 'UI and typography')
    out = []
    for m in re.finditer(r'such as ((?:[A-Z0-9][\w\']*(?:, | or | |$)?)+)', ui):
        for name in re.split(r', | or ', m[1]):
            parts = [p for p in name.strip().split() if p]
            weight, italic = 400, False
            while parts and (parts[-1].lower() in WEIGHTS or parts[-1].lower() == 'italic'):
                w = parts.pop().lower()
                if w == 'italic':
                    italic = True
                else:
                    weight = WEIGHTS[w]
            if parts:
                out.append((' '.join(parts), weight, italic))
    return out


def google_font(family, weight, italic):
    """(dir url, chosen file, METADATA text) for a family on google/fonts, or None."""
    slug = re.sub(r'[^a-z0-9]', '', family.lower())
    for licence_dir in ('ofl', 'apache'):
        base = f'https://raw.githubusercontent.com/google/fonts/main/{licence_dir}/{slug}'
        try:
            meta = fetch(base + '/METADATA.pb').decode('utf-8', 'replace')
        except Exception:
            continue
        fonts = re.findall(r'fonts \{\s*name: "[^"]*"\s*style: "(\w+)"\s*weight: (\d+)\s*filename: "([^"]+)"', meta)
        if not fonts:
            continue
        want = 'italic' if italic else 'normal'
        best = min(fonts, key=lambda f: (f[0] != want, abs(int(f[1]) - weight)))
        return base, best[2], meta, licence_dir
    return None


def resolve_font(a, guide):
    """What the font step will bring: {'source': 'google'|'local', ...}; dies with the reason when it cannot."""
    if a['font']:
        font = Path(a['font']).expanduser().resolve()
        if not font.is_file() or font.suffix.lower() not in ('.ttf', '.otf'):
            die(f'--font {a["font"]}: a .ttf or .otf file', 2)
        if not a.get('font_url') or not a.get('font_licence'):
            die('a local --font needs --font-url (where it came from) and --font-licence (its licence file)', 2)
        lic = Path(a['font_licence']).expanduser().resolve()
        family = re.sub(r'[^a-z0-9]', '', font.stem.split('-')[0].lower())
        if not lic.is_file() or family not in re.sub(r'[^a-z0-9]', '', lic.name.lower()):
            die(f'--font-licence {a["font_licence"]}: the licence file must be named for the font ({font.stem.split("-")[0]}-OFL.txt)', 2)
        name = licence_name(lic.read_text(encoding='utf-8', errors='replace'))
        if not name:
            die(f'{lic.name} is not the SIL Open Font License 1.1 or the Apache License 2.0 text', 2)
        return {'source': 'local', 'file': str(font), 'licence_file': str(lic), 'licence': name, 'url': a['font_url'],
                'family': font.stem.split('-')[0]}
    tried = []
    for family, weight, italic in guide_fonts(guide):
        found = google_font(family, weight, italic)
        tried.append(family)
        if found:
            base, file, meta, licence_dir = found
            return {'source': 'google', 'family': re.search(r'^name: "([^"]+)"', meta, re.M)[1], 'base': base, 'file': file,
                    'licence': 'SIL Open Font License 1.1' if licence_dir == 'ofl' else 'Apache License 2.0',
                    'licence_dir': licence_dir}
    die('no font: the guide names ' + (', '.join(tried) or 'no font in its UI section') + ', none found on google/fonts. '
        'Pass --font <file.ttf> --font-url <its page> --font-licence <its licence file>', 2)


def licence_name(text):
    if re.search(r'SIL OPEN FONT LICEN[CS]E\s+Version 1\.1', text, re.I) and re.search(r'PERMISSION\s*&\s*CONDITIONS', text, re.I):
        return 'SIL Open Font License 1.1'
    if re.search(r'Apache License', text) and re.search(r'Version 2\.0', text):
        return 'Apache License 2.0'
    return None


def bring_font(stage, info):
    """The font and its licence into the stage's Assets/Art/Fonts, with a manifest entry and a notice."""
    out = stage / 'Assets' / 'Art' / 'Fonts'
    out.mkdir(parents=True, exist_ok=True)
    family = info['family']
    stem = re.sub(r'[^A-Za-z0-9]', '', family)
    if info['source'] == 'google':
        data = fetch(f"{info['base']}/{urllib.parse.quote(info['file'])}", timeout=120)
        name = Path(info['file']).name
        lic_text = fetch(f"{info['base']}/{'OFL.txt' if info['licence_dir'] == 'ofl' else 'LICENSE.txt'}").decode('utf-8', 'replace')
        if licence_name(lic_text) != info['licence']:
            raise ValueError(f'the licence beside {name} on google/fonts is not the {info["licence"]} text')
        url = 'https://fonts.google.com/specimen/' + family.replace(' ', '+')
        (out / name).write_bytes(data)
    else:
        name = Path(info['file']).name
        shutil.copyfile(info['file'], str(out / name))
        lic_text = Path(info['licence_file']).read_text(encoding='utf-8', errors='replace')
        url = info['url']
    lic = f'{stem}-{"OFL" if "Open Font" in info["licence"] else "LICENSE"}.txt'
    write(out / lic, lic_text)
    holder = re.search(r'Copyright[^\n]*', lic_text)
    licence_url = 'https://openfontlicense.org' if 'Open Font' in info['licence'] else 'https://www.apache.org/licenses/LICENSE-2.0'
    files = [f'Assets/Art/Fonts/{name}', f'Assets/Art/Fonts/{lic}']
    manifest = json.loads((stage / 'assets.manifest.json').read_text(encoding='utf-8'))
    manifest['assets'].append({'name': family, 'source': 'Google Fonts' if info['source'] == 'google' else 'font file',
                               'url': url, 'author': holder[0].strip() if holder else '', 'licence': info['licence'],
                               'licence_url': licence_url, 'store': False, 'files': files, 'used_for': 'UI font',
                               'changes': 'none (a TextMeshPro font asset is made from it)', 'kind': 'font'})
    write(stage / 'assets.manifest.json', json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    with open(stage / 'Docs' / 'ThirdPartyNotices.md', 'a', encoding='utf-8', newline='\n') as f:
        f.write(f"\n## {family}\n\n{holder[0].strip() if holder else 'See the licence file'}, {url}. {info['licence']} "
                f"({licence_url}). Files: `{files[0]}`, licence `{files[1]}`. Used for the UI font. Changes: none.\n")
    return files[0]


# --- props: picked from Poly Haven by the style's settings --------------------------------------------------------------

PH_LIST_DAYS = 7         # the Poly Haven model list is fetched again when the cached copy is older


def ph_models():
    """Poly Haven's model list, cached under <cache>/models/api for PH_LIST_DAYS. A network error with a cached copy
    uses the old copy; with none it raises (the caller goes on without props)."""
    cache = Path(os.environ.get('UNITY_FORGE_CACHE') or Path.home() / '.cache' / 'unity-forge') / 'models' / 'api' / 'ph_models.json'
    old = None
    try:
        old = json.loads(cache.read_text(encoding='utf-8'))
        if time.time() - cache.stat().st_mtime < PH_LIST_DAYS * 86400:
            return old
    except (OSError, ValueError):
        pass
    try:
        data = json.loads(fetch('https://api.polyhaven.com/assets?t=models', timeout=60))
    except (OSError, ValueError) as e:            # URLError, a timeout, a bad answer
        if old is not None:
            print(f'  note: the Poly Haven list could not be refreshed ({e}): the cached copy is used')
            return old
        raise
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data), encoding='utf-8')
    return data


def guess_mode(guide, style_id):
    """(mode, palette key): realistic or stylised, as models.py style will decide it from the guide (the gates' budgets
    depend on it), and the palette key a stylised gate verdict is recorded under (models.palette_key)."""
    try:
        import models as M
        mode = M.detect_mode(guide, style_id)[0]
        return mode, M.palette_key(mode, M.guide_palette(guide))
    except Exception:
        return 'realistic', None


def pick_props(style, seed, setting, mode='realistic', arena=26.0, n=4, style_key=None):
    """(candidate keys best first, rows): CC0 Poly Haven models ranked by fit to the setting, not by keyword hits.
    A model is out when a word of the setting's deny list is in its tags, name or category (a modern item in a period
    setting), when it hangs from a ceiling or a wall, when it is too small to read in the arena, when its triangles
    would be cut more than 10x to the class budget of the game's mode (gate G24), when no weight-3 tag of the setting
    and no category of it is in it (a vintage chair is not steampunk), or when it failed its gates before in this mode
    (the gate record, models.gate_known: same scripts, same palette when stylised, under 30 days old). The rest score by the setting's weighted tags and categories, the size against the
    arena (props near arena / 18 read best), a cut that keeps the outline, and a pass in the gate record; a kind
    already ranked (a second barrel) counts less. rows: every scored or refused model with why, for Docs/Tracer.json."""
    import math
    try:
        import models as M
        budgets = M.BUDGETS
    except Exception:
        M = None
        budgets = {'small_prop': (500, 800, 300), 'medium_prop': (2000, 3000, 1000), 'large_prop': (5000, 15000, 3000)}
    prof = SETTINGS[setting]
    deny = set(prof['deny'])
    want_size = max(0.8, arena / 18.0)
    rows = []
    for key, m in ph_models().items():
        cats = m.get('categories', [])
        path = m.get('category', '') or ''
        if 'rigged' in cats or not (set(cats) & PROP_CATEGORIES):
            continue
        dims = [d / 1000.0 for d in m.get('dimensions', [])] or [0]
        size = max(dims)
        words = set(words_of(' '.join(m.get('tags', []) + [m.get('name', '')])).split())
        phrase = ' '.join(m.get('tags', []) + [m.get('name', ''), path]).lower()
        why, out = [], None
        bad = sorted(w for w in deny if (w in words if ' ' not in w else w in phrase))
        if bad:
            out = f'not in a {setting} setting ({", ".join(bad[:3])})'
        elif any(c in path for c in NOT_DECOR):
            out = f'not floor decor ({path})'
        elif not (0.3 <= size <= 2.6):
            out = f'{size:.2f} m: not a prop size'
        if out:
            rows.append({'key': 'ph:' + key, 'score': None, 'why': out})
            continue
        fit = sum(w for t, w in prof['tags'].items() if t in words)
        fit_cats = [c for c in prof['cats'] if c.lower() in path.lower()]
        strong = [t for t, w in prof['tags'].items() if w >= 3 and t in words]
        if not strong and not fit_cats:
            continue                                      # nothing that marks the setting in it: not even listed
        cls = 'small_prop' if size < 0.6 else 'medium_prop' if size < 1.6 else 'large_prop'
        budget = budgets[cls][0 if mode == 'stylised' else 1]
        cut = m.get('polycount', 0) / max(budget, 1)
        if cut > 10:
            rows.append({'key': 'ph:' + key, 'score': None, 'why': f'{cut:.0f}x over the {cls} budget ({mode}): gate G24'})
            continue
        known, known_why = (M.gate_known('ph:' + key, mode, style_key) if M else (None, 'no models.py'))
        rec = known or {}
        if rec.get('verdict') == 'fail':
            rows.append({'key': 'ph:' + key, 'score': None,
                         'why': f"failed its gates here before ({mode}, {rec.get('date', '')}): {'; '.join(rec.get('fails', [])[:2])}"})
            continue
        score = float(min(fit, 9))
        why.append('tags ' + ', '.join(t for t in prof['tags'] if t in words) if fit else 'no tag')
        if fit_cats:
            score += 2
            why.append(f'category {path}')
        r = size / want_size
        if 0.55 <= r <= 1.8:
            score += 2
            why.append(f'{size:.2f} m reads in a {arena:g} m arena')
        elif r < 0.4:
            score -= 2
            why.append(f'{size:.2f} m: small in a {arena:g} m arena')
        if cut > 6:
            score -= 2
            why.append(f'cut {cut:.1f}x (gate G24 near)')
        elif cut <= 3:
            score += 1
            why.append(f'cut {cut:.1f}x')
        if rec.get('verdict') == 'pass':
            score += 3
            why.append(f"passed its gates here ({mode}, {rec.get('date', '')})")
        elif known_why != 'never gated here':
            why.append(f'gate record not used: {known_why}')
        score += 0.3 * math.log10(1 + m.get('download_count', 0)) + (int(sha(key + str(seed))[:4], 16) % 100) / 400.0
        rows.append({'key': 'ph:' + key, 'score': round(score, 2), 'why': '; '.join(why),
                     'kind': path.split('/')[-1] or (cats[0] if cats else '')})
    ranked = sorted([r for r in rows if r['score'] is not None], key=lambda r: -r['score'])
    # a kind already chosen (a second barrel, a third crate) counts less: the first picks cover different things
    order, kinds = [], {}
    pool = ranked[:max(30, n * 8)]
    while pool:
        best = max(pool, key=lambda r: r['score'] - 2.5 * kinds.get(r['kind'], 0))
        pool.remove(best)
        kinds[best['kind']] = kinds.get(best['kind'], 0) + 1
        order.append(best)
    for i, r in enumerate(order):
        r['rank'] = i + 1
    return [r['key'] for r in order], order + [r for r in rows if r['score'] is None]


# --- sound ------------------------------------------------------------------------------------------------------------

def sound_queries(cue, style, genre, ground_words, target):
    mood = (style.get('moods') or [''])[0]
    hit, brk = TARGET_SOUND.get(target, ('impact hit', 'break debris'))
    q = {'footstep': ([f'footstep {ground_words}'] if ground_words else []) + ['footstep'],
         'swing': (['whoosh fast'] if genre == 'top-down' else ['whoosh swing']) + ['swoosh'],
         'hit': [hit, 'impact hit'],
         'break': [brk, 'break debris'],
         'win': [f'{mood} success jingle', 'success jingle', 'victory'],
         'lose': [f'{mood} game over', 'game over', 'fail sound']}
    return [x.strip() for x in q[cue] if x.strip()]


def used_elsewhere(game, cue):
    """Freesound ids other games in the games folder use for this cue."""
    out = set()
    for m in game.parent.glob('*/assets.manifest.json'):
        if m.parent == game:
            continue
        try:
            for e in json.loads(m.read_text(encoding='utf-8')).get('assets', []):
                if e.get('source') == 'Freesound' and e.get('used_for') == f'{cue} (tracer)':
                    out.add('fs:' + e['url'].rstrip('/').split('/')[-1])
        except (OSError, ValueError, KeyError):
            pass
    return out


def pick_sounds(run, game, style, genre, ground_words, target, seed, wanted):
    """{cue: [keys]}: --sfx keys, else clips that fit the cue's length from its queries (the style's mood and the
    target's material first, plain words after), most downloaded first, without the clips other games use for the
    cue when enough others fit, rotated by the seed. A query that fails or finds too little never stops the run."""
    picks, notes = {}, []
    for cue, (takes, lo, hi, spatial) in CUES.items():
        if wanted.get(cue):
            picks[cue] = wanted[cue]
            continue
        rows = []
        for i, query in enumerate(sound_queries(cue, style, genre, ground_words, target)):
            code = run.step(f'sfx-search-{cue}-{i}', 'sound', f'search "{query}" ({cue})', [PY, TOOLS / 'sfx.py', 'search', query,
                            '--license', 'cc0', '-n', '40'], force=True)
            log = run.log(f'sfx-search-{cue}-{i}')
            for line in log.read_text(encoding='utf-8', errors='replace').splitlines() if code == 0 else []:
                cols = line.split('\t')
                if len(cols) >= 6 and cols[0].startswith('fs:') and cols[0] not in [r[0] for r in rows]:
                    try:
                        rows.append((cols[0], float(cols[2].rstrip('s')), int(cols[3].split('=')[1]), cols[1]))
                    except (ValueError, IndexError):
                        pass
            if len([r for r in rows if lo <= r[1] <= hi]) >= takes * 3:
                break
        fit = [r for r in rows if lo <= r[1] <= hi]
        if len(fit) < takes:
            # the best available: the clips nearest the cue's length
            extra = sorted([r for r in rows if r not in fit], key=lambda r: min(abs(r[1] - lo), abs(r[1] - hi)))
            fit += extra[:takes - len(fit)]
            notes.append(f'{cue}: only {len(fit)} clip(s) near {lo}-{hi} s')
        taken = {k for ks in picks.values() for k in ks}     # one clip serves one cue: the manifest keys a clip by its cue
        fit = [r for r in fit if r[0] not in taken] or fit
        other = used_elsewhere(game, cue)
        fresh = [r for r in fit if r[0] not in other]
        pool = (fresh if len(fresh) >= takes else fit)[:max(takes * 3, takes)]
        start = (seed // 7) % len(pool) if pool else 0
        chosen = (pool[start:] + pool[:start])[:takes]
        picks[cue] = [r[0] for r in chosen]
        print(f'           sound    {cue}: ' + (', '.join(f'{r[0]} "{r[3][:28]}" {r[1]:.2f}s dl={r[2]}' for r in chosen)
                                                or 'WARNING: nothing found: give one with --sfx'), flush=True)
    for n in notes:
        print(f'           sound    WARNING: {n}')
    return picks


# --- stages ------------------------------------------------------------------------------------------------------------

def stage_folder(run, game, name):
    """A copy of what a lane reads from the game, outside Assets/: the lane writes there, the tracer merges it. Kept
    between runs, so --resume finds what an ok step made."""
    stage = run.logs / f'stage-{name}'
    for rel in ('ProjectSettings/ProjectVersion.txt', 'Docs/ArtStyle.md', 'Docs/ModelStyle.json', 'Platform.json'):
        if (game / rel).is_file():
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(game / rel), str(stage / rel))
    for asmdef in (game / 'Assets' / 'Editor' / 'Tools').glob('*.EditorTools.asmdef'):
        (stage / 'Assets' / 'Editor' / 'Tools').mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(asmdef), str(stage / 'Assets' / 'Editor' / 'Tools' / asmdef.name))
    if not (stage / 'assets.manifest.json').is_file():
        manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
        manifest['assets'] = []
        write(stage / 'assets.manifest.json', json.dumps(manifest, indent=2) + '\n')
        write(stage / 'Docs' / 'ThirdPartyNotices.md', '')
    return stage


def merge_stage(stage, game):
    """A lane's files into the game (Assets/Art, Assets/Audio, Logs/models), its manifest entries and notices. Safe to
    run again: entries and notice sections already there are not added twice."""
    moved = 0
    for rel in ('Assets/Art', 'Assets/Audio', 'Logs/models'):
        src = stage / rel
        for f in sorted(src.rglob('*')) if src.is_dir() else []:
            if f.is_file():
                out = game / f.relative_to(stage)
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(str(f), str(out))
                moved += 1
    path = game / 'assets.manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    for e in json.loads((stage / 'assets.manifest.json').read_text(encoding='utf-8'))['assets']:
        if not [x for x in manifest['assets'] if (x.get('key') and x.get('key') == e.get('key'))
                or (not x.get('key') and x.get('url') == e.get('url') and x.get('kind') == e.get('kind'))]:
            manifest['assets'].append(e)
    write(path, json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    notes_path = game / 'Docs' / 'ThirdPartyNotices.md'
    have = notes_path.read_text(encoding='utf-8') if notes_path.is_file() else ''
    add = [s for s in re.split(r'(?=\n## )', (stage / 'Docs' / 'ThirdPartyNotices.md').read_text(encoding='utf-8'))
           if s.strip() and s.strip() not in have]
    if add:
        with open(notes_path, 'a', encoding='utf-8', newline='\n') as f:
            f.write(''.join(add))
    return moved


def sidecar_prefabs(game, kit=None):
    """{origin key or asset name: prefab path} from the models' sidecars (the prefab name the import gives)."""
    out = {}
    root = game / 'Assets' / 'Art' / 'Models'
    for side in sorted(root.rglob('*.model.json')) if root.is_dir() else []:
        try:
            d = json.loads(side.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if kit and d.get('kit') != kit:
            continue
        path = (side.parent / d.get('prefab', d.get('name', '') + '.prefab')).relative_to(game).as_posix()
        key = (d.get('origin') or {}).get('key')
        out[key or d.get('name')] = path
        out.setdefault(f"{d.get('kit')}/{d.get('name')}", path)
    return out


# --- preflight ----------------------------------------------------------------------------------------------------------

def preflight(a, path, style, guide, resume):
    """Every tool, site, the font and the repo name before anything is made. Dies (exit 2) with the list of problems."""
    rows, bad = [], []

    def row(name, ok, note=''):
        rows.append((name, ok, note))
        if not ok:
            bad.append(f'{name}: {note}')
    row('git', F.has('git'), 'install it (forge.py machine-setup)')
    row('git-lfs', F.quiet('git', 'lfs', 'version')[0] == 0, 'install it (macOS: brew install git-lfs)')
    row('ffmpeg', F.has('ffmpeg'), 'sfx.py decodes clips with it (forge.py machine-setup)')
    row('Blender', F.find_blender() is not None, 'install it from blender.org or set BLENDER')
    if resume:
        row('Unity editor', F.Game(path).find_unity() is not None, 'the game\'s Unity version is not installed')
    else:
        row('Unity 6 editor', bool(F.unity6(F.installed_editors())), 'install Unity 6 through Unity Hub')
    sites = {'freesound.org': 'https://freesound.org/'}
    keys = [k for k in [a['ground'], a['sky'], a['landmark']] + list(a['props'] or []) if k and ':' in k]
    if not a['props'] or any(k.startswith('ph:') for k in keys):
        sites['api.polyhaven.com'] = 'https://api.polyhaven.com/types'
    if any(k.startswith('acg:') for k in keys):
        sites['ambientcg.com'] = 'https://ambientcg.com/'
    if not a['font']:
        sites['raw.githubusercontent.com (fonts)'] = 'https://raw.githubusercontent.com/google/fonts/main/README.md'
    for name, url in sites.items():
        row(f'network: {name}', reachable(url), 'no answer: check the network and the proxy settings')
    font = None
    if not bad:
        font = resolve_font(a, guide)
        row('font', True, f"{font['family']} ({font['licence']}, {'google/fonts ' + font['file'] if font['source'] == 'google' else font['file']})")
    if not a['no_remote']:
        if not F.has('gh') or F.quiet('gh', 'auth', 'status')[0] != 0:
            row('GitHub', False, 'gh missing or not signed in (gh auth login), or pass --no-remote')
        else:
            owner = F.quiet('gh', 'api', 'user', '--jq', '.login')[1].strip()
            exists = F.quiet('gh', 'repo', 'view', f'{owner}/{a["slug"]}', '--json', 'name')[0] == 0
            has_origin = resume and F.git(path, 'remote', 'get-url', 'origin')[0] == 0
            row('GitHub repo name', has_origin or not exists, f'{owner}/{a["slug"]} exists already: choose another slug')
    print('preflight')
    for name, ok, note in rows:
        print(f'  {"ok  " if ok else "FAIL"} {name}' + (f': {note}' if note and (not ok or name == 'font') else ''))
    if bad:
        die('preflight failed: ' + '; '.join(bad), 2)
    return font


# --- the command --------------------------------------------------------------------------------------------------------

def run_tracer(ns):
    os.environ.setdefault('FORGE_KIT', str(KIT))      # the game's Scripts/forge.py names this checkout in review-runs
    styles = {s['id']: s for s in json.loads(STYLES.read_text(encoding='utf-8'))}
    resume = bool(ns.resume)
    if resume:
        path = Path(ns.resume).expanduser()
        if not path.is_dir() and not os.sep in ns.resume:
            path = F.games_folder() / ns.resume
        path = path.resolve()
        a, done, carried, wall_before, failed_before = read_timing(path)
        print(f'tracer --resume {path}: {len(done)} steps ok before are skipped; every check runs again')
    else:
        if not ns.slug or not ns.genre or not ns.style:
            die('--slug, --genre and --style are needed (or --resume <game>)', 2)
        a = {k: getattr(ns, k) for k in ('slug', 'genre', 'style', 'title', 'description', 'path', 'unity', 'no_remote',
                                         'name', 'font', 'font_url', 'font_licence', 'ground', 'sky', 'props', 'landmark',
                                         'target_shape', 'layout', 'sfx', 'arena', 'targets', 'seconds')}
        a['set'] = getattr(ns, 'set', None)              # forge.py tracer --set (a setting in SETTINGS)
        a['sound'] = bool(getattr(ns, 'sound', False))    # forge.py tracer --sound: audio on in the editor and plays
        a['style'] = a['style'].zfill(3)
        if a['font']:
            for k in ('font', 'font_licence'):
                a[k] = str(Path(a[k]).expanduser().resolve()) if a[k] else a[k]
        path = (Path(a['path']).expanduser() if a['path'] else F.games_folder() / a['slug']).resolve()
        if path.exists() and any(path.iterdir()):
            die(f'{path} exists and is not empty: a tracer starts from an empty folder (or --resume {path})', 2)
        done, carried, wall_before, failed_before = set(), [], 0.0, set()
    if a['genre'] in REFUSED:
        die(f"--genre {a['genre']}: {REFUSED[a['genre']]}", 2)
    if a['genre'] not in VIEWS:
        die(f"--genre {a['genre']}: the tracer covers {', '.join(VIEWS)}", 2)
    if a['style'] not in styles:
        die(f"--style {a['style']}: no such art style (python3 {TOOLS / 'art-style.py'} list)", 2)
    style = styles[a['style']]
    if a.get('set') and a['set'] not in SETTINGS:
        die(f"--set {a['set']}: one of {', '.join(SETTINGS)}", 2)
    shapes = ('beacon', 'obelisk', 'arch', 'monolith', 'tower')
    if a['landmark'] and a['landmark'] not in shapes and not re.match(r'^ph:[\w\-]+$', a['landmark']):
        die(f"--landmark {a['landmark']}: one of {', '.join(shapes)}, or a Poly Haven model ph:<slug>", 2)
    sfx_wanted = {}
    for pair in a['sfx'] or []:
        cue, _, keys = pair.partition('=')
        if cue not in CUES or not keys:
            die(f"--sfx {pair}: <cue>=fs:<id>[,fs:<id>] with a cue among {', '.join(CUES)}", 2)
        sfx_wanted[cue] = [k for k in keys.split(',') if k]
    guide = (KIT / 'docs' / 'art-styles' / f"{style['id']}-{style['slug']}.md").read_text(encoding='utf-8')
    font = preflight(a, path, style, guide, resume)

    seed = int(sha(a['slug'] + '/' + a['style'])[:8], 16)
    setting, setting_why = setting_of(style, a.get('set'))
    prof = SETTINGS[setting]
    target_shape = a['target_shape'] or prof['targets'][seed % len(prof['targets'])]
    # the set's own landmark (model_sets) unless --landmark names a shape or a download
    landmark = a['landmark'] or 'set'
    landmark_key = landmark if ':' in landmark else None
    view = VIEWS[a['genre']]
    layout = a['layout'] or LAYOUTS[view][(seed // 11) % len(LAYOUTS[view])]
    if view == 'platformer' and layout != 'platforms':
        die('--layout: a platformer uses the platforms layout', 2)
    arena = float(a['arena'] or {'top-down': 18.0, 'platformer': 24.0}.get(view, 26.0))
    pick_rows, pick_error = [], None
    if a['props']:
        props = a['props']
    else:
        mode, style_key = guess_mode(guide, style['id'])
        try:
            props, pick_rows = pick_props(style, seed, setting, mode, arena, style_key=style_key)
        except (OSError, ValueError) as e:          # no Poly Haven list (network) and none cached: no props
            props, pick_error = [], f'{type(e).__name__}: {e}'
            print(f'  props: none: the Poly Haven model list could not be read ({pick_error})')
    ground_words = words_of(a['ground']) if a['ground'] else prof['ground']
    title = a['title'] or ' '.join(w[:1].upper() + w[1:] for w in a['slug'].split('-'))
    print(f"tracer: {title} ({a['slug']}), {a['genre']}, art style {style['id']} {style['name']}")
    print(f'  setting: {setting} ({setting_why})')
    print(f'  kit: set {setting}, target {target_shape}, landmark {landmark}, layout {layout}, arena {arena:g} m')
    for r in [r for r in pick_rows if 'rank' in r][:8]:
        print(f"  prop {r['rank']}: {r['key']} ({r['score']}): {r['why']}")
    if a['props']:
        print(f'  props given: {", ".join(props)}')
    print(f'  folder {path}; logs in Logs/tracer/; times from the start of this command')
    run = Run(path, done, carried, wall_before)
    run.failed_before = failed_before
    run.setting, run.setting_why, run.pick_rows, run.arena = setting, setting_why, pick_rows, arena
    if pick_error:
        run.fail(f'props: the Poly Haven model list could not be read ({pick_error}); the game has no downloaded props')
    try:
        go(run, a, path, style, guide, font, seed, title, view, layout, target_shape, landmark, landmark_key, props,
           ground_words, sfx_wanted)
    except Exception as e:                   # Timing.md is written whatever happens
        traceback.print_exc()
        run.fail(f'the tracer itself: {type(e).__name__}: {e}')
    finally:
        total = write_timing(run, a, title, f"{style['id']} ({style['name']})")
        if total is not None and (run.game / '.git').is_dir():
            # Timing.md is the run's last word: committed, and pushed when the run pushed
            F.git(run.game, 'add', '-A')
            F.git(run.game, 'commit', '-q', '-m', f'Record the tracer timing ({total:.0f} s)')
            if run.ok('remote') and any(r[0] == 'remote' for r in run.rows):
                F.git(run.game, 'push', '-q', 'origin', 'HEAD')
    bad = run.failures + [c[0] for c in run.checks if not c[1]]
    print()
    if total is not None:
        print(f'total {total:.0f} s ({total / 60:.1f} min); timing: {run.game / "Docs" / "Timing.md"}')
    if bad:
        print('FAILED: ' + '; '.join(bad))
        print(f'fix the cause, then: python3 "{TOOLS / "forge.py"}" tracer --resume "{run.game}"')
        sys.exit(1)
    print('all checks pass. Next: show the person the in-play shots and ask them to play a round (forge-game, "Tracer build").')


def go(run, a, path, style, guide, font, seed, title, view, layout, target_shape, landmark, landmark_key, props,
       ground_words, sfx_wanted):
    # 1. the skeleton (no editor yet, no remote: the repo is made at the end, when every check passed)
    if not path.exists() or not (path / 'ProjectSettings' / 'ProjectVersion.txt').is_file():
        cmd = [PY, TOOLS / 'forge.py', 'new-game', '--slug', a['slug'], '--title', title, '--description',
               a['description'] or f'{title}: tracer build', '--path', str(path), '--no-setup', '--no-remote'] + \
              (['--unity', a['unity']] if a['unity'] else [])
        start = time.time()
        out = subprocess.run(F.resolved(cmd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        run.logs.mkdir(parents=True, exist_ok=True)
        run.log('new-game').write_bytes(out.stdout)
        run.add('new-game', 'main', 'new-game: skeleton, git, LFS', start, time.time() - start, out.returncode == 0,
                f'exit {out.returncode}')
        if out.returncode != 0:
            print(out.stdout.decode('utf-8', 'replace'))
            run.fail('new-game')
            return
    g = F.Game(path.resolve())
    game = g.root
    run.set_game(game)
    # silent unless --sound: the editor, the PlayMode tests and the scripted plays run on the owner's machine
    run.timed('silence', 'main', 'ProjectSettings/AudioManager.asset: audio off (unless --sound)', silence, game,
              bool(a.get('sound')), force=True)
    runner = [PY, game / 'Scripts' / 'forge.py']
    style_ready = threading.Event()
    stages = {}
    chosen = []                                  # the props that passed their gates, in the pool's order
    want = len(a['props']) or 4

    def lane_unity():
        try:
            if run.step('setup', 'unity', 'first open: packages, URP, TextMeshPro, settings', runner + ['setup']) != 0:
                run.fail('setup (Logs/forge/setup_*.log; a licence error needs the person: Unity Hub > sign in)')
                return
            words = {'__PROJECT__': g.project, '__SLUG__': a['slug'], '__TITLE__': title,
                     '__DESCRIPTION__': a['description'] or '', '__UNITY_VERSION__': g.version}
            run.timed('starters', 'unity', 'copy the tracer starters', F.copy_template, TEMPLATE / 'Assets', game / 'Assets', words)
            style_ready.wait()
            if not (game / 'Docs' / 'ModelStyle.json').is_file():
                run.fail('no Docs/ModelStyle.json: the character cannot take the style')
                return
            roles = palette_roles(json.loads((game / 'Docs' / 'ModelStyle.json').read_text(encoding='utf-8')).get('palette', []))
            suit = rgb_hex(tuple(x + (1 - x) * 0.15 for x in hex_rgb(roles['accent'])))
            restyle = run.logs / 'character-restyle.json'
            # rows by kind, then one for every other material: any body the character comes on
            write(restyle, json.dumps({'shader': 'Universal Render Pipeline/Lit', 'materials': [
                {'match': '*hair*', 'color': roles['dark'], 'smoothness': 0.3},
                {'match': '*eye*', 'color': roles['dark']},
                {'match': '*', 'color': suit, 'smoothness': 0.35}]}, indent=1))
            if run.step('character', 'unity', f"character: add --genre {a['genre']} --tier m (import, controller, checks, strip)",
                        [PY, TOOLS / 'characters.py', 'add', game, '--genre', a['genre'], '--tier', 'm', '--name', a['name'],
                         '--restyle', restyle] + (['--force'] if (game / 'Assets' / 'Characters' / a['name']).is_dir() else [])) != 0:
                run.fail('character add (its checks: Logs/tracer/character.log)')
        except Exception as e:
            traceback.print_exc()
            run.fail(f'unity lane: {e}')

    def lane_art():
        try:
            ok = run.step('art-style', 'art', f"art style {style['id']}: Docs/ArtStyle.md",
                          [PY, TOOLS / 'art-style.py', 'use', style['id'], game]) == 0
            ok = ok and run.step('model-style', 'art', 'models.py style: Docs/ModelStyle.json',
                                 [PY, TOOLS / 'models.py', 'style', game, '--add-tones']) == 0
            style_ready.set()
            if not ok:
                run.fail('art style or model style')
                return
            run.timed('kit-script', 'art', 'write Art/Scripts/tracer_kit.py', kit_script, game, a, target_shape,
                      landmark if not landmark_key else 'beacon', view, run.setting)
            stages['kit'] = stage_folder(run, game, 'kit')
            (stages['kit'] / 'Art' / 'Scripts').mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(game / 'Art' / 'Scripts' / 'tracer_kit.py'), str(stages['kit'] / 'Art' / 'Scripts' / 'tracer_kit.py'))

            def props_lane():
                # each download in its own stage (one a gate refuses never takes the others with it), three at a time;
                # a candidate a gate refused in the run --resume continues is not tried again
                given = bool(a['props'])
                lock = threading.Lock()
                def sid(k):
                    return 'prop-' + re.sub(r'\W+', '_', k.split(':', 1)[-1])
                queue = [k for k in props if given or sid(k) not in run.failed_before]
                queue.sort(key=lambda k: sid(k) not in run.done)        # --resume: the ones already in first
                results = {}

                def worker():
                    while True:
                        with lock:
                            if not queue or sum(1 for v in results.values() if v) >= want:
                                return
                            key = queue.pop(0)
                        slug = re.sub(r'\W+', '_', key.split(':', 1)[-1])
                        stages[f'prop-{slug}'] = stage_folder(run, game, f'prop-{slug}')
                        ok = run.step(f'prop-{slug}', 'blender', f'models.py get {key} (restyle, gates, sheet)',
                                      [PY, TOOLS / 'models.py', 'get', stages[f'prop-{slug}'], '--used-for', 'tracer decor',
                                       '--no-import', key]) == 0
                        with lock:
                            results[key] = ok
                        if not ok and given:
                            run.fail(f'prop {key} (gates: Logs/tracer/prop-{slug}.log)')
                        elif not ok:
                            print(f'           blender  WARNING: {key} did not pass (Logs/tracer/prop-{slug}.log): the next candidate')
                workers = [threading.Thread(target=worker) for _ in range(3)]
                for w in workers:
                    w.start()
                for w in workers:
                    w.join()
                for k in props:
                    if results.get(k) and k not in chosen and len(chosen) < want:
                        chosen.append(k)
                if not given and len(chosen) < min(3, want):
                    run.fail(f'only {len(chosen)} props passed their gates of {len(results)} tried (Logs/tracer/prop-*.log)')
                for sid, key, extra, what in (('models-sky', a['sky'], [], 'sky'),
                                              ('models-landmark', landmark_key, ['--kit', 'Landmark', '--class', 'large_prop'], 'landmark')):
                    if not key:
                        continue
                    stages[sid] = stage_folder(run, game, sid)
                    if run.step(sid, 'blender', f'models.py get {key} ({what})', [PY, TOOLS / 'models.py', 'get', stages[sid],
                                '--used-for', f'tracer {what}', '--no-import'] + extra + [key]) != 0:
                        run.fail(f'the {what} download (Logs/tracer/{sid}.log)')
            t = threading.Thread(target=props_lane)
            t.start()
            if a['ground'] and run.step('models-ground', 'blender', f"models.py get {a['ground']} (ground surface)",
                                        [PY, TOOLS / 'models.py', 'get', stages['kit'], '--used-for', 'tracer ground',
                                         '--no-import', a['ground']]) != 0:
                run.fail('ground surface (Logs/tracer/models-ground.log)')
            elif run.step('models-kit', 'blender', 'models.py build tracer_kit.py (built kit, gates, sheets)',
                          [PY, TOOLS / 'models.py', 'build', stages['kit'], 'Art/Scripts/tracer_kit.py', '--no-import']) != 0:
                run.fail('the tracer kit (gates: Logs/tracer/models-kit.log)')
            t.join()
        except Exception as e:
            traceback.print_exc()
            style_ready.set()
            run.fail(f'art lane: {e}')

    def lane_sound():
        try:
            stages['font'] = stage_folder(run, game, 'font')
            stages['sound'] = stage_folder(run, game, 'sound')
            if not run.timed('font', 'sound', f"font {font['family']} into Assets/Art/Fonts ({font['source']})", bring_font,
                             stages['font'], font):
                run.fail('the font (Logs/tracer/font.log)')
            picks_file = run.logs / 'sound-picks.json'
            if run.skip('sound-picks') and picks_file.is_file():
                picks = json.loads(picks_file.read_text(encoding='utf-8'))
            else:
                start = time.time()
                picks = pick_sounds(run, game, style, a['genre'], ground_words, target_shape, seed, sfx_wanted)
                write(picks_file, json.dumps(picks, indent=1))
                run.add('sound-picks', 'sound', 'choose the clips of every cue', start, time.time() - start,
                        all(picks.get(c) for c in CUES), 'a cue has no clip')
            stages['picks'] = picks
            for cue, (takes, lo, hi, spatial) in CUES.items():
                keys = picks.get(cue) or []
                if not keys:
                    continue                 # the sound check names it
                if run.step(f'sfx-{cue}', 'sound', f'sfx.py get {cue}: {" ".join(keys)}',
                            [PY, TOOLS / 'sfx.py', 'get', stages['sound'], '--used-for', f'{cue} (tracer)']
                            + (['--mono'] if spatial else []) + keys) != 0:
                    run.fail(f'sound {cue} (Logs/tracer/sfx-{cue}.log)')
        except Exception as e:
            traceback.print_exc()
            run.fail(f'sound lane: {e}')

    lanes = [threading.Thread(target=f) for f in (lane_unity, lane_art, lane_sound)]
    for t in lanes:
        t.start()
    for t in lanes:
        t.join()

    # 2. the good stages into the game, and the plan (even when a lane failed: --resume continues from there)
    good = {'kit': all(run.ok(s) for s in ('models-kit',) + (('models-ground',) if a['ground'] else ())),
            'models-sky': run.ok('models-sky'), 'models-landmark': run.ok('models-landmark'),
            'font': run.ok('font'),
            'sound': all(run.ok(f'sfx-{c}') for c in CUES if (stages.get('picks') or {}).get(c))}
    for name, stage in [(k, v) for k, v in stages.items() if k != 'picks']:
        if good.get(name) or (name.startswith('prop-') and run.ok(name)):
            run.timed(f'merge-{name}', 'main', f'merge the {name} stage into the game', merge_stage, stage, game, force=True)
    plan = run.timed('plan', 'main', 'write Docs/Tracer.json and the scenarios', write_plan, a, game, title, view, layout,
                     seed, chosen, landmark_key, font, run, force=True)
    if not plan:
        run.fail('Docs/Tracer.json (Logs/tracer/plan.log)')
    if run.failures:
        return
    if run.step('models-import', 'unity', 'models.py import (materials, prefabs, LODs, colliders)',
                [PY, TOOLS / 'models.py', 'import', game], force=run.ran) != 0:
        run.fail('model import (Logs/tracer/models-import.log)')
        return
    if run.step('scene', 'unity', 'scene step TracerScene.Build',
                runner + ['step', '--method', f'{g.project}.EditorSteps.TracerScene.Build'], force=True) != 0:
        run.fail('the tracer scene (Logs/tracer/scene.log)')
    # the art style's render pack (art-style.py use wrote Docs/RenderPack.json): every material, the post pass and the
    # lighting preset in the build scenes, before the shot, the plays and the builds
    if run.step('render-pack', 'unity', 'render pack RenderPackSetup.Apply (materials, post, lighting)',
                runner + ['step', '--method', f'{g.project}.EditorTools.Render.RenderPackSetup.Apply'], force=True) != 0:
        run.fail('the render pack (Logs/tracer/render-pack.log)')
    asset_checks(run, game, a, chosen)
    commit(run, game, 'commit-build', f"Add the tracer build: {a['genre']}, art style {style['id']}, character, kit, "
                                      'sounds and scene')

    # 3. the checks, every one, every run
    code = run.step('check-compile', 'unity', 'compile', runner + ['compile'], force=True)
    run.check('compiles with no errors', code == 0, 'Logs/forge/compile.log')
    code = run.step('check-tests', 'unity', 'PlayMode tests (character gate, tracer smoke test)',
                    runner + ['test', '--platform', 'PlayMode'], force=True)
    tests = test_results(game)
    run.check('PlayMode tests pass (the character through the bridge; the loop to a win, a loss and a restart; the '
              'autopilot off in the saved scene)', code == 0 and tests['failed'] == 0 and tests['tracer'] >= 2,
              f"{tests['passed']} passed, {tests['failed']} failed, {tests['skipped']} skipped; tracer tests: {tests['tracer']}")
    code = run.step('check-render', 'unity', 'render check RenderPackCheck.Run (the pack against the guide)',
                    runner + ['step', '--render', '--method', f'{g.project}.EditorTools.Render.RenderPackCheck.Run'],
                    force=True)
    pngs = sorted((game / 'Logs' / 'render-check').glob(f"{style['id']}-*.png"))
    run.check('render pack matches the guide', code == 0,
              f'exit {code}; ' + (', '.join(f'Logs/render-check/{x.name}' for x in pngs if not x.stem.endswith('-plain'))
                                  or 'no Logs/render-check PNG') + '; Logs/tracer/check-render.log')
    code = run.step('check-shot', 'unity', 'shot (the scene as saved)', runner + ['shot', '--scene', plan['scene']], force=True)
    run.check('scene renders', code == 0 and (game / 'Logs' / 'shots' / 'Tracer.png').is_file(), 'Logs/shots/Tracer.png')
    # flicker before a build: coplanar meshes and decals, projector depth, depth-precision renders (forge-models)
    if any((game / 'Assets' / 'Editor' / 'Tools' / 'Decals').glob('*DecalCheck.cs')):
        code = run.step('check-flicker', 'unity', 'flicker check DecalCheck.Run (z-fighting, decals, jitter renders)',
                        runner + ['step', '--render', '--method', f'{g.project}.EditorTools.Decals.DecalCheck.Run'], force=True)
        run.check('no flicker or z-fighting (coplanar meshes, decal boxes and overlaps, near/far and 0.5 mm renders)',
                  code == 0, 'Logs/decal-check/; Logs/tracer/check-flicker.log')
    # the scripted plays use a development build: the player takes -scenario 2 and 3 and -shots only there
    code = run.step('check-build-dev', 'unity', 'build the development player (scripted plays)',
                    runner + ['build', '--development'], force=True)
    run.check('development player builds', code == 0, 'Logs/forge/build.log')
    if code == 0:
        # a locked Mac screen hangs a windowed player in its Metal present (#21): the rendered play runs offscreen
        # (batchmode with graphics, the shots by Camera.Render), and the retry for a window that hung is not needed
        locked = F.screen_locked()
        if locked:
            print('  the screen is locked: scenario 2 plays offscreen (batchmode with graphics, shots by Camera.Render)')
        for scenario, render, label in ((2, True, 'autopilot plays to a win (rendered, in-play shots)'),
                                        (3, False, 'nobody plays: the clock runs out to a loss')):
            played = game / 'Logs' / 'forge' / 'play.log'
            for attempt in ((1,) if locked else (1, 2)):
                # a player launched in the background can hang after its result (exit 124, the timeout): once more
                code = run.step(f'check-play-{scenario}' + ('' if attempt == 1 else '-retry'), 'player',
                                f'play scenario {scenario}: {label}' + ('' if attempt == 1 else ' (again: exit 124 before)'),
                                runner + ['play', '--scenario', str(scenario), '--seconds', str(a['seconds'] + 60),
                                          '--extra=' + ('-shots' if render else '') + ('' if a.get('sound') else ' -mute')]
                                + ((['--offscreen'] if locked else ['--render']) if render else [])
                                + (['--sound'] if a.get('sound') else []),
                                ok_codes=(0, 124), force=True)
                if code != 124:
                    break
            text = played.read_text(encoding='utf-8', errors='replace') if played.is_file() else ''
            keep = run.logs / f'player-scenario{scenario}.log'
            keep.write_text(text, encoding='utf-8')
            errors = [x for x in text.splitlines() if re.search(r'Exception|\bError\b|error CS', x) and 'Licensing' not in x]
            passed = f'[tracer] scenario {scenario} done: pass' in text
            # still 124: the result line and (scenario 2) the result shot are the proof the play itself ended right
            want = '[tracer] state=Won' if scenario == 2 else '[tracer] state=Lost'
            shot = not render or any((game / 'Build').rglob(f'tracer_s{scenario}_result.jpg'))
            hung = code == 124 and want in text and shot
            run.check(f'play scenario {scenario}: {label}', (code == 0 and passed or hung) and not errors,
                      f'exit {code}' + (f' (the player hung after "{want[9:]}"; result shot saved)' if hung else '')
                      + '; ' + ('"done: pass"' if passed else 'no "done: pass" line') + f'; {len(errors)} error '
                      f'lines; Logs/tracer/{keep.name}')
        shots = sorted((game / 'Build').rglob('tracer_s*.jpg'))
        (game / 'Docs' / 'screenshots').mkdir(parents=True, exist_ok=True)
        for s in shots:
            shutil.copyfile(str(s), str(game / 'Docs' / 'screenshots' / s.name))
        run.check('in-play shots saved', len(shots) >= 3, ', '.join(f'Docs/screenshots/{s.name}' for s in shots) or 'none')
        log2 = (run.logs / 'player-scenario2.log')
        try:
            lit = hero_light([s for s in shots if s.name.startswith('tracer_s2_')],
                             log2.read_text(encoding='utf-8', errors='replace') if log2.is_file() else '')
        except (OSError, subprocess.CalledProcessError) as e:
            lit = []
            print(f'  hero light: could not measure ({e})')
        run.check(f'hero lit from the camera side (hero over scene brightness >= {HERO_MIN} in every in-play shot)',
                  bool(lit) and all(r[4] >= HERO_MIN for r in lit),
                  '; '.join(f'{n} {h:.0f}/{sc:.0f}={r:.2f}' + ('' if found else ' (known framing)')
                            for n, found, h, sc, r in lit) or 'no in-play shots measured')
    silence(game, sound=True)       # the person plays this one: it has sound (scripted plays still pass -mute)
    try:
        code = run.step('check-build', 'unity', 'build the release player (the one the person plays)', runner + ['build'], force=True)
    finally:
        silence(game, sound=bool(a.get('sound')))   # the editor and its tests stay silent
    run.check('release player builds', code == 0, 'Logs/forge/build.log')
    commit(run, game, 'commit-checks', 'Record the tracer checks and in-play shots')

    # 4. the repo, only now that every check passed
    if a['no_remote']:
        return
    if run.failures or any(not c[1] for c in run.checks):
        print('  remote: not made (a check failed): the next --resume makes it when every check passes')
        return
    code = run.step('check-characters', 'main', 'characters.py check (no private-only pack goes public)',
                    [PY, TOOLS / 'characters.py', 'check', game], force=True)
    run.check('characters.py check before the push', code == 0, 'Logs/tracer/check-characters.log')
    if code != 0:
        return
    if F.git(game, 'remote', 'get-url', 'origin')[0] == 0:
        code = run.step('remote', 'main', 'git push', ['git', '-C', game, 'push', '-u', 'origin', 'HEAD'], force=True)
    else:
        owner = F.quiet('gh', 'api', 'user', '--jq', '.login')[1].strip()
        code = run.step('remote', 'main', f"gh repo create {owner}/{a['slug']} --private, push",
                        ['gh', 'repo', 'create', f"{owner}/{a['slug']}", '--private', '--description', title, '--source',
                         game, '--remote', 'origin', '--push'], force=True)
    run.check('pushed to the private GitHub repo', code == 0, 'Logs/tracer/remote.log')


AUDIO_MANAGER = '''%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!11 &1
AudioManager:
  m_ObjectHideFlags: 0
  serializedVersion: 2
  m_Volume: 1
  m_DisableAudio: {off}
'''


def silence(game, sound=False):
    """ProjectSettings/AudioManager.asset m_DisableAudio: 1 (no audio in the editor, its PlayMode tests and the
    players built from it) unless --sound: a tracer's scripted plays and tests run on the owner's machine and must make
    no sound. The players also get -mute (AudioListener.volume 0) for a build with audio on."""
    path = game / 'ProjectSettings' / 'AudioManager.asset'
    off = 0 if sound else 1
    text = path.read_text(encoding='utf-8') if path.is_file() else AUDIO_MANAGER.format(off=off)
    if 'm_DisableAudio:' in text:
        text = re.sub(r'm_DisableAudio: *\d', f'm_DisableAudio: {off}', text)
    else:
        text = text.rstrip('\n') + f'\n  m_DisableAudio: {off}\n'
    write(path, text)
    return f"m_DisableAudio: {off} ({'--sound' if sound else 'silent'})"


def commit(run, game, sid, message):
    """git add -A and commit; a failed commit is a failed step, never a crash (Timing.md is still written)."""
    def do():
        F.git(game, 'add', '-A')
        code, out = F.git(game, 'commit', '-q', '-m', message)
        if code != 0 and 'nothing to commit' not in out:
            raise RuntimeError(out.strip()[:200])
        return F.git(game, 'rev-parse', '--short', 'HEAD')[1].strip()
    sha_ = run.timed(sid, 'main', f'commit: {message[:40]}', do, force=True)
    if sha_ is None:
        run.fail(f'{sid} (git: Logs/tracer/{sid}.log)')


def kit_script(game, a, target_shape, landmark_shape, view, setting=None):
    """Art/Scripts/tracer_kit.py from the template, its SPEC lines set for this game. landmark_shape 'set': the set's
    own landmark."""
    kit = (TEMPLATE / 'Art' / 'Scripts' / 'tracer_kit.py').read_text(encoding='utf-8')
    surface = f"('Surfaces', '{pascal_key(a['ground'])}')" if a['ground'] else 'None'
    own = landmark_shape == 'set'
    for old, new in (("'surface': None", f"'surface': {surface}"), ("'shape': 'drum'", f"'shape': '{target_shape}'"),
                     ("'shape': 'beacon'", f"'shape': '{'beacon' if own else landmark_shape}'"),
                     ("'platform': None", "'platform': {'size': (3.0, 3.0, 0.8)}" if view == 'platformer' else "'platform': None"),
                     ("'set': None", f"'set': {{'name': '{setting}', 'landmark': {own}}}" if setting else "'set': None")):
        if old not in kit:
            raise ValueError(f'tracer_kit.py has no {old}')
        kit = kit.replace(old, new, 1)
    write(game / 'Art' / 'Scripts' / 'tracer_kit.py', kit)


def write_plan(a, game, title, view, layout, seed, props, landmark_key, font, run=None):
    """Docs/Tracer.json (what TracerScene.Build places) from the sidecars, and the three tracer scenarios."""
    style = json.loads((game / 'Docs' / 'ModelStyle.json').read_text(encoding='utf-8'))
    guide = (game / 'Docs' / 'ArtStyle.md').read_text(encoding='utf-8')
    built = sidecar_prefabs(game, 'Tracer')
    got = sidecar_prefabs(game)
    missing = [k for k in list(props) + ([landmark_key] if landmark_key else []) if k not in got]
    if missing:
        raise ValueError(f'no model sidecar for {", ".join(missing)}: its download failed or it was named otherwise '
                         f'(Logs/tracer/prop-*.log, models-landmark.log)')
    decor = ([built.get('Tracer/Column', '')] if 'Tracer/Column' in built else []) + [got[k] for k in props]

    def kind(prefix):
        return [p for n, p in sorted(built.items()) if n.startswith('Tracer/' + prefix)]
    sky = ''
    if a['sky']:
        skies = sorted((game / 'Assets' / 'Art' / 'Models' / 'Skies').glob(f"Sky_*_{pascal_key(a['sky'])}.material.json"))
        if not skies:
            raise ValueError(f"no sky material for {a['sky']}")
        sky = skies[0].relative_to(game).as_posix().replace('.material.json', '.mat')
    cues, files_all = [], []
    manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
    for cue, (takes, lo, hi, spatial) in CUES.items():
        files = [f for e in manifest['assets'] if e.get('source') == 'Freesound' and e.get('used_for') == f'{cue} (tracer)'
                 for f in e['files']]
        cues.append({'cue': cue, 'clips': files, 'volume': 1.0, 'spatial': spatial})
        files_all += files
    if files_all:
        out = subprocess.run([PY, str(TOOLS / 'sfx.py'), 'measure'] + [str(game / f) for f in files_all],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode('utf-8', 'replace')
        rms = {}
        for line in out.splitlines()[1:]:
            cols = line.split('\t')
            try:
                rms[Path(cols[0]).name] = float(cols[5])
            except (IndexError, ValueError):
                pass
        for c in cues:
            levels = [rms[Path(f).name] for f in c['clips'] if Path(f).name in rms]
            if levels:   # each cue's volume from its clips' loudness, so cues of one kind sit level (forge-sound)
                c['volume'] = round(max(0.15, min(1.0, 10 ** ((RMS[c['cue']] - sum(levels) / len(levels)) / 20))), 2)
    controls = {'top-down': 'WASD or left stick move   click, J or X attack\nENTER to start   ESC pause',
                'platformer': 'WASD move   mouse look   SPACE jump   click or J attack\nENTER to start   ESC pause'}
    plan = {
        'title': title, 'view': view, 'layout': layout, 'scene': 'Assets/Scenes/Tracer.unity',
        'character': f"Assets/Characters/{a['name']}/{a['name']}.prefab",
        'arena': float(a['arena'] or {'top-down': 18.0, 'platformer': 24.0}.get(view, 26.0)), 'seed': seed % 100000,
        'set': getattr(run, 'setting', '') or '', 'setPieces': kind('Piece'), 'patches': kind('Patch'),
        'backdrops': kind('Backdrop'),
        'timeLimit': float(a['seconds']), 'ground': built.get('Tracer/Ground', ''), 'wall': built.get('Tracer/Wall', ''),
        'landmark': got[landmark_key] if landmark_key else built.get('Tracer/Landmark', ''),
        'platform': built.get('Tracer/Platform', ''), 'sky': sky,
        'font': 'Assets/Art/Fonts/' + Path(font['file']).name,
        'decor': [d for d in decor if d], 'targets': [built.get('Tracer/Target', '')], 'targetCount': int(a['targets']),
        'targetHealth': 3, 'palette': palette_roles(style.get('palette', [])), 'look': style_look(guide), 'sfx': cues,
        'controls': controls.get(view, 'WASD move   mouse look   SPACE jump   click or J attack\nENTER to start   ESC pause'),
        # why: the setting and each decor prop (the scene step ignores these keys)
        'why': {'setting': f"{getattr(run, 'setting', '')}: {getattr(run, 'setting_why', '')}",
                'props': [{'key': k, 'why': next((r['why'] for r in getattr(run, 'pick_rows', []) if r['key'] == k),
                                                  'given (--props)')} for k in props],
                'refused': [f"{r['key']}: {r['why']}" for r in getattr(run, 'pick_rows', [])
                            if r['score'] is None and r['why'].startswith('not in a')][:8]},
    }
    write(game / 'Docs' / 'Tracer.json', json.dumps(plan, indent=2) + '\n')
    sc = game / 'Assets' / 'Scripts' / 'Scenarios.cs'
    text = sc.read_text(encoding='utf-8')
    scene = plan['scene']
    new = text.replace('public static readonly string[] Scenes = { };',
                       f'public static readonly string[] Scenes = {{ "{scene}", "{scene}", "{scene}" }};')
    new = new.replace('public static readonly string[] Names = { };',
                      'public static readonly string[] Names = { "Tracer: into play", "Tracer: autopilot to a win", '
                      '"Tracer: the clock runs out" };')
    write(sc, new)
    return plan


def asset_checks(run, game, a, chosen):
    """Exit checks 2 to 6 (forge-game, "Tracer build"): from the steps and the reports they leave."""
    report = game / 'Logs' / 'characters' / f"{a['name']}.report.json"
    try:
        r = json.loads(report.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        r = {}
    checks_ok = bool(r) and all(c.get('ok') for c in r.get('checks', []))
    run.check('character: every forge-characters check ok', checks_ok and run.ok('character'),
              f"{sum(1 for c in r.get('checks', []) if c.get('ok'))} of {len(r.get('checks', []))} checks ok "
              f"(Logs/characters/{a['name']}.report.json)")
    used = ['models-kit'] + [s for s in ('models-ground', 'models-sky', 'models-landmark') if s in run.done or
                             any(x[0] == s for x in run.rows)] + ['prop-' + re.sub(r'\W+', '_', k.split(':', 1)[-1]) for k in chosen]
    run.check('environment models pass their gates (no FAIL)', all(run.ok(s) for s in used),
              f'{len(used)} model steps used, all gated (Logs/tracer/models-*.log, prop-*.log; sheets in Logs/models/)')
    mats = r.get('materials', [])
    matched = sum(1 for m in mats if m.get('rule'))
    row = scene_row(game)
    look = '"look"' in (game / 'Docs' / 'Tracer.json').read_text(encoding='utf-8') if (game / 'Docs' / 'Tracer.json').is_file() else False
    run.check('style applied: models restyled, every character material restyled, scene look from the guide',
              run.ok('models-kit') and bool(mats) and matched == len(mats) and ' ok ' in row and look,
              f'character restyle matched {matched} of {len(mats)} materials; kit under Docs/ModelStyle.json; '
              'light, sky, fog, post from Docs/Tracer.json "look"')
    cues = re.search(r'sound_cues=([a-z0-9x,]*)', row)
    have = {c.split('x')[0] for c in (cues[1].split(',') if cues else []) if c}
    run.check('sound on the main actions', set(CUES) <= have, 'cues ' + (', '.join(sorted(have)) or 'none')
              + (f'; missing {", ".join(sorted(set(CUES) - have))}' if set(CUES) - have else ''))
    font = re.search(r'font=([^,]+)', row)
    run.check("UI in the style's font", bool(font) and font[1].strip() != 'none', font[1].strip() if font else 'no scene row')
    run.check('scene step without errors', ' ok ' in row, row.split('[forge] ', 1)[-1][:200] if row else 'no [forge] row')


# the hero's box when the player log has none: the third-person framing puts the body low and in the middle
HERO_BOX = (0.42, 0.50, 0.58, 0.85)
HERO_MIN = 0.7   # the hero's mean brightness against the scene's below this: the camera sees its dark side (#17)


def luma(jpg, w=320, h=200):
    """The picture as rows of grey levels (0-255) at w x h, through ffmpeg (no imaging library needed)."""
    out = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(jpg), '-vf', f'scale={w}:{h},format=gray',
                          '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    return [out[y * w:(y + 1) * w] for y in range(h)]


def mean_in(rows, box):
    h, w = len(rows), len(rows[0])
    x0, y0, x1, y1 = (int(round(v * n)) for v, n in zip(box, (w, h, w, h)))
    px = [b for r in rows[max(y0, 0):min(y1, h)] for b in r[max(x0, 0):min(x1, w)]]
    return sum(px) / len(px) if px else 0.0


def hero_light(shots, log_text):
    """Per in-play shot: the hero's mean brightness over the scene's, the hero's box from the player log
    ("[tracer] shot <label> hero=x0,y0,x1,y1", fractions from the top left) else HERO_BOX. Only the middle of the
    box counts (the body, little floor); the scene is the frame below the window title and HUD."""
    boxes = {m[1]: tuple(float(v) for v in m[2].split(',')) for m in
             re.finditer(r'\[tracer\] shot (\w+) hero=([\d.,-]+)', log_text)}
    out = []
    for jpg in shots:
        label = jpg.stem.rsplit('_', 1)[-1]
        x0, y0, x1, y1 = boxes.get(label, HERO_BOX)
        cx, w = (x0 + x1) / 2, (x1 - x0)
        inner = (cx - w * 0.25, y0 + (y1 - y0) * 0.15, cx + w * 0.25, y0 + (y1 - y0) * 0.75)
        rows = luma(jpg)
        hero, scene = mean_in(rows, inner), mean_in(rows, (0.0, 0.1, 1.0, 0.95))
        out.append((jpg.name, label in boxes, hero, scene, hero / scene if scene else 0.0))
    return out


def scene_row(game):
    log = game / 'Logs' / 'forge' / 'step_TracerScene.Build.log'
    lines = log.read_text(encoding='utf-8', errors='replace').splitlines() if log.is_file() else []
    return next((x for x in lines if '[forge] tracer.scene' in x), '')


def test_results(game):
    xml = game / 'Logs' / 'forge' / 'tests_PlayMode.xml'
    res = {'passed': 0, 'failed': 1, 'skipped': 0, 'tracer': 0}
    if not xml.is_file():
        return res
    r = ET.parse(str(xml)).getroot()
    res.update({k: int(r.get(k) or 0) for k in ('passed', 'failed', 'skipped')})
    res['tracer'] = sum(1 for c in r.iter('test-case') if '.Tracer.Tests.' in (c.get('fullname') or '') and c.get('result') == 'Passed')
    return res
