#!/usr/bin/env python3
"""unity-forge's command line: set up a machine, create a game, run Unity headless in a game. macOS first, then Windows.

Windows: write `python` (or `py`) where this says `python3`.

The kit (<forge> = the unity-forge folder):
  python3 <forge>/tools/forge.py machine-setup [--games <dir>] [--skip-install] [--yes]
  python3 <forge>/tools/forge.py editors
  python3 <forge>/tools/forge.py blender [--version]     prints the Blender binary's path (for `blender -b`)
  python3 <forge>/tools/forge.py new-game --slug <slug> [--title "<Title>"] [--description "<one line>"]
          [--unity <version>] [--platform desktop|mobile] [--orientation landscape|portrait]
          [--path <dir>] [--project <Name>] [--owner <github user>] [--no-setup] [--no-remote]
  python3 <forge>/tools/forge.py tracer --slug <slug> --genre third-person|top-down|platformer --style <id>
          [--title "<Title>"] [--description "<one line>"] [--path <dir>] [--unity <version>] [--no-remote]
          [--name Player] [--font <file.ttf> --font-url <page> --font-licence <Font-OFL.txt>]
          [--ground acg:<Id>|ph:<slug>] [--sky ph:<slug>] [--props ph:<slug> ...] [--landmark <shape>|ph:<slug>]
          [--target-shape drum|totem|crate|orb|urn] [--layout ring|lanes|clusters|platforms]
          [--sfx <cue>=fs:<id>[,fs:<id>] ...] [--arena <m>] [--targets 6] [--seconds 90]
  python3 <forge>/tools/forge.py tracer --resume <game folder or slug>

A game (new-game copies this file to <game>/Scripts/forge.py), run from any folder:
  python3 Scripts/forge.py setup                      first open: packages, URP, settings (new-game runs it)
  python3 Scripts/forge.py compile                    open, import, compile, quit
  python3 Scripts/forge.py step --method <Ns.Class.Method> [--render] [--no-quit]
  python3 Scripts/forge.py test [--platform EditMode|PlayMode] [--filter <name>]
  python3 Scripts/forge.py build [--development] [--backend mono|il2cpp] [--target mac|windows|linux]
  python3 Scripts/forge.py apk                        mobile games: the Android APK
  python3 Scripts/forge.py play [--scenario <n>] [--render | --offscreen] [--seconds 60] [--extra "..."]
  python3 Scripts/forge.py shot [--scene <Assets/...unity>] [--width 1920] [--height 1080]
  python3 Scripts/forge.py cine-build <name>          Cinematics/<name>/BEATS.json -> a Timeline cutscene
  python3 Scripts/forge.py cine <name> [--format store|steam|vertical|gif|stills ...] [--4k] [--gif-start S]
  python3 Scripts/forge.py cine <name> --blender [--preview] [--format store|steam|gif|stills ...]
          [--scenario <n>] [--fps 30] [--width 1920] [--height 1080] [--window] [--sound]
Every flag also takes the old PowerShell spelling (-Method, -Render, -NoQuit, -Scene, -Platform ...).

machine-setup checks the toolchain (git, git-lfs, gh, Unity Hub, ffmpeg; installs what is missing with brew or winget
after asking), git, the unity-forge Claude Code plugin, the games folder ($UNITY_FORGE_GAMES, else ~/UnityGames),
Unity editors and Blender, then lists what only you can do. Safe to run again.
new-game writes <games>/<slug> from templates/unity-game (+ templates/unity-game-mobile for a phone game), commits,
runs the first open, commits again and creates a private GitHub repo, pushed (--no-remote: none).
tracer goes from an empty folder to a playable tracer build (forge-game, "Tracer build"; tools/tracer.py): a preflight
(tools, network, font, repo name; exit 2), new-game, the art style, the model style, the character, a built kit plus
downloads, the style's font, sounds, the tracer starters and scene, then compile, the PlayMode tests, a shot, a
development build and two scripted plays, the release build, and the private GitHub repo made and pushed only when
every check passed. Blender, font and Freesound work runs beside the Unity runs. It writes Docs/Timing.md whatever
happens and exits 1 when a step or check fails; --resume continues from there.
Unity editors: any Unity 6 (6000.x); the newest LTS is recommended. A new game takes the newest installed LTS, else
the newest installed Unity 6 (or --unity, any Unity 6); after that ProjectSettings/ProjectVersion.txt decides. Editors are found in Unity Hub's editors folder
(macOS /Applications/Unity/Hub/Editor, Windows C:\\Program Files\\Unity\\Hub\\Editor, Linux ~/Unity/Hub/Editor), its
secondary install path, and $UNITY_HUB_EDITORS; $UNITY_EDITOR names one editor binary outright.
`build` makes this machine's player: Build/macOS/<Project>.app, Build/Windows/<Project>.exe, Build/Linux.
`shot` renders each build scene (or --scene) from its main camera to Logs/shots/<scene>.png.
`cine-build` checks Cinematics/<name>/BEATS.json (cine_beats.py, beside this file: schema, frames continuous, no
overlaps; exit 2 on an error), writes STORYBOARD.md beside it and builds the cutscene in the editor (CineBuilder):
Assets/Cinematics/<name>/<name>.playable and Assets/Resources/Cinematics/<name>.prefab, which the game plays with
CineCutscene.Play("<name>") and a development player with -cutscene <name> (play --extra "-cutscene <name>").
`cine` captures cutscene <name> (cine-build; its beats are the log's shots) or a shot list in code (Assets/Scripts/
Cinematics/CineShots.cs) in the development player, offscreen (batchmode with graphics; --window for a window),
silent, one PNG a frame at --fps game time (Time.captureFramerate), to Logs/cine/<name>/: frames/, framelog.json and gates.json (cine_gates.py, beside this file: jitter, framing, feet, clipping, and each
output against its format; exit 1 on a FAIL), plus one file per --format: <name>.mp4 (store, H.264), <name>_steam.mp4
(the same, gated to 30-60 s), <name>.gif (1280 wide, <= 8 s, palettegen), stills/<frame>_<shot>.png (each shot's middle
frame and the frames it names); vertical is a second, portrait pass (the presets reframed, not a crop) into vertical/
with <name>_vertical.mp4 (1080x1920) beside the others.
`cine <name> --blender` is the hero-shot path instead: blender/cine_shot.py renders Cinematics/<name>/HERO.json (the
game's own dressed character and clips, planted feet, a gait-smoothed spring camera) to the same Logs/cine/<name>/
frames/ and framelog.json, plus keyart.png, hero.blend and blender_gates.json (ground, pops); the same gates run.
Unity locks a project: close any editor that has it open first. Logs go to <game>/Logs/forge/.
Python 3.9+, standard library only.
"""
import argparse, hashlib, json, os, platform, re, shlex, shutil, subprocess, sys, time, traceback, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HOST = {'Darwin': 'mac', 'Windows': 'windows'}.get(platform.system(), 'linux')
PY = 'python' if HOST == 'windows' else 'python3'
HERE = Path(__file__).resolve()
VERSION = re.compile(r'^(\d+)\.(\d+)\.(\d+)([abfp])(\d+)$')
LTS_API = 'https://services.api.unity.com/unity/editor/release/v1/releases?stream=LTS&limit=25&order=RELEASE_DATE_DESC'
KNOWN_LTS = {'6000.0', '6000.3', '6000.7'}   # used when the release API cannot be reached
PLUGIN = 'unity-forge@rbmrs'
ERRORS = re.compile(r'error CS\d+|\w+Exception: |Aborting batchmode|Scripts have compiler errors|executeMethod .* could not '
                    r'be found|another Unity instance|No valid Unity Editor license|\[forge\]')
# A real licence failure. Every healthy run also logs "[Licensing::Module] Error: Access token is unavailable; failed to
# update": that line is never shown and never counts.
LICENCE_FAILED = re.compile(r'No valid Unity Editor license|No ULF license|[Ll]icen[cs]e (?:is )?(?:not valid|invalid|expired)|'
                            r'[Ee]ntitlement.* (?:not found|denied)|Licensing::\w+\] Error: (?!Access token is unavailable)')


def die(msg, code=1):
    print(f'forge: {msg}', file=sys.stderr)
    sys.exit(code)


def has(cmd):
    return shutil.which(cmd) is not None


def resolved(cmd):
    """The command with its program found on the PATH: Windows cannot start npm's claude.cmd (or any .cmd/.bat) from
    a bare name."""
    cmd = [str(c) for c in cmd]
    return [shutil.which(cmd[0]) or cmd[0]] + cmd[1:]


def quiet(*cmd, cwd=None):
    """Exit code and output (stdout + stderr) of a command; 127 when it is not there."""
    try:
        r = subprocess.run(resolved(cmd), cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError:
        return 127, ''
    return r.returncode, r.stdout.decode('utf-8', 'replace')


# --- Unity editors ------------------------------------------------------------------------------------------------

def vkey(v):
    """A Unity version as a sortable key: 6000.3.28f1 -> (6000, 3, 28, 2, 1) (a < b < f < p); None if not one."""
    m = VERSION.match(v)
    return (int(m[1]), int(m[2]), int(m[3]), 'abfp'.index(m[4]), int(m[5])) if m else None


def line_of(v):
    return '.'.join(v.split('.')[:2])


def hub_folders():
    """The folders Unity Hub installs editors into: $UNITY_HUB_EDITORS, the default one, the secondary install path."""
    home = Path.home()
    folders = [Path(p) for p in os.environ.get('UNITY_HUB_EDITORS', '').split(os.pathsep) if p]
    if HOST == 'mac':
        folders.append(Path('/Applications/Unity/Hub/Editor'))
        config = home / 'Library/Application Support/UnityHub'
    elif HOST == 'windows':
        folders.append(Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Unity' / 'Hub' / 'Editor')
        config = Path(os.environ.get('APPDATA', str(home / 'AppData' / 'Roaming'))) / 'UnityHub'
    else:
        folders.append(home / 'Unity/Hub/Editor')
        config = home / '.config/UnityHub'
    try:  # a JSON string: the folder chosen in Hub > Preferences > Installs, or ""
        secondary = json.loads((config / 'secondaryInstallPath.json').read_text(encoding='utf-8'))
        if isinstance(secondary, str) and secondary.strip():
            folders.append(Path(secondary.strip()))
    except (OSError, ValueError):
        pass
    return folders


def editor_binary(folder, version):
    if HOST == 'mac':
        return folder / version / 'Unity.app' / 'Contents' / 'MacOS' / 'Unity'
    return folder / version / 'Editor' / ('Unity.exe' if HOST == 'windows' else 'Unity')


def playback_engines(binary):
    """An editor's build support modules folder (AndroidPlayer, MacStandaloneSupport, ...)."""
    binary = Path(binary)
    return binary.parents[3] / 'PlaybackEngines' if HOST == 'mac' else binary.parent / 'Data' / 'PlaybackEngines'


def installed_editors():
    """{version: editor binary} for every editor found in Unity Hub's folders (the first folder wins a tie)."""
    found = {}
    for folder in hub_folders():
        try:
            names = sorted(p.name for p in folder.iterdir())
        except OSError:
            continue
        for v in names:
            b = editor_binary(folder, v)
            if vkey(v) and v not in found and b.is_file():
                found[v] = b
    return found


def lts_info():
    """(LTS lines such as {'6000.3'}, the newest LTS release or None) from Unity's release API; known lines offline."""
    try:
        with urllib.request.urlopen(LTS_API, timeout=10) as r:
            versions = [x['version'] for x in json.load(r).get('results', []) if vkey(x.get('version', ''))]
    except Exception:
        return set(KNOWN_LTS), None
    # at most 25 releases come back: keep the known lines too
    return KNOWN_LTS | {line_of(v) for v in versions}, (max(versions, key=vkey) if versions else None)


def describe(v, lines):
    return f'{v} (LTS)' if line_of(v) in lines and 'f' in v else f'{v} (not LTS)'


def unity6(editors):
    return {v: b for v, b in editors.items() if v.startswith('6000.')}


def cmd_editors(a):
    lines, newest = lts_info()
    eds = installed_editors()
    print('Unity editors found:')
    for v in sorted(eds, key=vkey, reverse=True):
        print(f'  {describe(v, lines):24} {eds[v]}' + ('' if v.startswith('6000.') else '   (not Unity 6: unity-forge needs 6000.x)'))
    if not eds:
        print(f'  none (looked in: {", ".join(str(f) for f in hub_folders())})')
    print(f'newest LTS (recommended): {newest or "unknown (offline)"}')
    pick, why = default_editor(eds, lines)
    print(f'a new game takes: {pick + " (" + why + ")" if pick else "nothing yet: install Unity 6 through Unity Hub"}')


def default_editor(eds, lines):
    """(the editor a new game takes, why): the newest installed LTS final release, else the newest installed Unity 6
    (a final release before a preview); (None, reason) with no Unity 6."""
    six = unity6(eds)
    if not six:
        return None, 'no Unity 6 installed'
    lts = [v for v in six if 'f' in v and line_of(v) in lines]
    if lts:
        return max(lts, key=vkey), 'the newest installed LTS'
    finals = [v for v in six if 'f' in v]
    if finals:
        return max(finals, key=vkey), 'no LTS installed: the newest installed Unity 6'
    return max(six, key=vkey), 'no LTS or final release installed: the newest installed Unity 6 preview'


# --- the game's runner ----------------------------------------------------------------------------------------------

class Game:
    """A Unity project made by new-game: its folder, name (the editor tools assembly prefix) and editor."""

    def __init__(self, root):
        self.root = root
        pv = (root / 'ProjectSettings' / 'ProjectVersion.txt').read_text(encoding='utf-8', errors='replace')
        m = re.search(r'm_EditorVersion:\s*(\S+)', pv)
        self.version = m[1] if m else ''
        tools = sorted((root / 'Assets' / 'Editor' / 'Tools').glob('*.EditorTools.asmdef'))
        if not tools:
            die(f'no Assets/Editor/Tools/<Project>.EditorTools.asmdef in {root}: not a unity-forge game', 2)
        self.project = tools[0].name[:-len('.EditorTools.asmdef')]
        try:
            self.platform = json.loads((root / 'Platform.json').read_text(encoding='utf-8')).get('platform', 'desktop')
        except (OSError, ValueError):
            self.platform = 'desktop'
        self.logs = root / 'Logs' / 'forge'
        self.unity = None

    def find_unity(self):
        """$UNITY_EDITOR, else the project's version, else the newest installed later patch of its line (never an older
        editor, never another line)."""
        if os.environ.get('UNITY_EDITOR'):
            if not Path(os.environ['UNITY_EDITOR']).is_file():
                die(f"UNITY_EDITOR={os.environ['UNITY_EDITOR']} is not a file: point it at an editor binary, or unset it", 2)
            return os.environ['UNITY_EDITOR']
        eds = installed_editors()
        if self.version in eds:
            return str(eds[self.version])
        want = vkey(self.version)
        later = [v for v in eds if want and line_of(v) == line_of(self.version) and vkey(v) >= want]
        if later:
            v = max(later, key=vkey)
            print(f'note: Unity {self.version} is not installed; using {v} (same line, later patch)')
            return str(eds[v])
        return None

    def ready(self):
        self.unity = self.find_unity()
        if not self.unity or not Path(self.unity).is_file():
            die(f'Unity {self.version} (ProjectSettings/ProjectVersion.txt) not found: install it through Unity Hub, '
                f'or set UNITY_EDITOR to its editor binary. Installed: {", ".join(sorted(installed_editors(), key=vkey)) or "none"}', 2)
        self.logs.mkdir(parents=True, exist_ok=True)
        self.t0 = time.time()

    def run(self, log, more=(), graphics=False, quit=True):
        """One batchmode editor run; its exit code. An editor that never starts must not show an old log."""
        if log.exists():
            log.unlink()
        cmd = [self.unity, '-batchmode', '-projectPath', str(self.root), '-logFile', str(log)]
        if not graphics:
            cmd.append('-nographics')
        if quit:
            cmd.append('-quit')
        cmd += list(more)
        return subprocess.run(resolved(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode

    def method(self, name):
        return f'{self.project}.EditorTools.{name}'

    def done(self, code):
        print(f'exit code {code} ({int(time.time() - self.t0)} s)')
        sys.exit(code)


def show_errors(log, code=0):
    """The lines of a run's log worth reading: compile errors, exceptions, [forge] rows; licensing errors if it failed."""
    if not log.is_file():
        print(f'no log: {log}')
        return
    lines = log.read_text(encoding='utf-8', errors='replace').splitlines()
    shown = [x.strip() for x in lines if ERRORS.search(x) or (code != 0 and LICENCE_FAILED.search(x))][-40:]
    for line in shown:
        print(line)
    if code != 0 and any(LICENCE_FAILED.search(x) for x in lines):
        print('LICENCE: the editor has no valid licence. Unity Hub > sign in > Settings > Licenses > Add, then run this again.')
    elif code != 0 and not shown:
        print(f'no known error line in the log: read {log} (a licence problem shows there as "No valid Unity Editor license")')


def find_game(given):
    """--game, else the game this file sits in (Scripts/forge.py), else the current folder or one above it."""
    if given:
        root = Path(given).resolve()
    elif (HERE.parents[1] / 'ProjectSettings' / 'ProjectVersion.txt').is_file():
        root = HERE.parents[1]
    else:
        here = Path.cwd().resolve()
        root = next((p for p in [here, *here.parents] if (p / 'ProjectSettings' / 'ProjectVersion.txt').is_file()), None)
        if root is None:
            die('not in a Unity game: run from the game folder, or pass --game <game folder>', 2)
    if not (root / 'ProjectSettings' / 'ProjectVersion.txt').is_file():
        die(f'{root} is not a Unity project (no ProjectSettings/ProjectVersion.txt)', 2)
    return Game(root)


def cmd_setup(a):
    """The first open, in batchmode runs that each need what the one before installed (ProjectSetup.cs)."""
    g = find_game(a.game)
    g.ready()
    steps = [('packages', 'ProjectSetup.AddPackages', False),   # no -quit: exits itself when the Package Manager is done
             ('urp', 'Urp.UrpSetup.Apply', True),
             ('text', 'ProjectSetup.ImportTextEssentials', False),   # no -quit: an import finishes on the update loop
             ('configure', 'ProjectSetup.Configure', True)]
    if g.platform == 'mobile':
        steps.append(('mobile', 'Urp.MobileSetup.Apply', True))
    for name, method, quit in steps:
        log = g.logs / f'setup_{name}.log'
        code = g.run(log, ['-executeMethod', g.method(method)], quit=quit)
        show_errors(log, code)
        print(f'setup {name}: exit code {code}')
        if code != 0:
            g.done(code)
    g.done(0)


def cmd_compile(a):
    g = find_game(a.game)
    g.ready()
    log = g.logs / 'compile.log'
    code = g.run(log)
    show_errors(log, code)
    g.done(code)


def cmd_step(a):
    if not re.match(r'^[A-Za-z_][A-Za-z0-9_.]*\.[A-Za-z_][A-Za-z0-9_]*$', a.method or ''):
        die('pass --method <Namespace.Class.Method> (a static method of an editor step)', 2)
    g = find_game(a.game)
    g.ready()
    log = g.logs / ('step_' + '.'.join(a.method.split('.')[-2:]) + '.log')
    code = g.run(log, ['-executeMethod', a.method], graphics=a.render, quit=not a.no_quit)
    show_errors(log, code)
    g.done(code)


def cmd_test(a):
    g = find_game(a.game)
    g.ready()
    xml = g.logs / f'tests_{a.platform}.xml'
    log = g.logs / f'tests_{a.platform}.log'
    more = ['-runTests', '-testPlatform', a.platform, '-testResults', str(xml)]
    if a.filter:
        more += ['-testFilter', a.filter]
    if xml.exists():
        xml.unlink()
    code = g.run(log, more, graphics=getattr(a, 'render', False), quit=False)   # -runTests quits by itself: never with -quit
    if xml.is_file():
        r = ET.parse(str(xml)).getroot()
        print(f"tests: {r.get('total')} total, {r.get('passed')} passed, {r.get('failed')} failed, {r.get('skipped')} skipped")
        for c in [c for c in r.iter('test-case') if c.get('result') == 'Failed'][:15]:
            m = c.find('failure/message')
            print(f"  FAILED {c.get('fullname')}: {(m.text or '').strip() if m is not None else ''}")
    else:
        show_errors(log, code)
    g.done(code)


TARGETS = {'mac': ('BuildMac', 'macOS'), 'windows': ('BuildWindows', 'Windows'), 'linux': ('BuildLinux', 'Linux')}


def cmd_build(a):
    g = find_game(a.game)
    g.ready()
    method, folder = TARGETS[a.target or HOST]
    log = g.logs / 'build.log'
    more = ['-executeMethod', g.method('BuildPlayer.' + method), '-buildOut', str(g.root / 'Build' / folder)]
    if a.development:
        more.append('-development')
    if a.backend:
        more += ['-backend', a.backend]
    code = g.run(log, more)
    show_errors(log, code)
    g.done(code)


def cmd_apk(a):
    g = find_game(a.game)
    if not (g.root / 'Assets' / 'Editor' / 'Tools' / 'BuildAndroid.cs').is_file():
        die('not a mobile game (no Assets/Editor/Tools/BuildAndroid.cs)', 2)
    g.ready()
    log = g.logs / 'apk.log'
    code = g.run(log, ['-buildTarget', 'Android', '-executeMethod', g.method('BuildAndroid.Build'),
                       '-buildOut', str(g.root / 'Build' / 'Android')])
    show_errors(log, code)
    g.done(code)


def player(g):
    """(the built player for this machine, its working folder) or (None, the folder it should be in)."""
    if HOST == 'mac':
        folder = g.root / 'Build' / 'macOS'
        exes = sorted(folder.glob('*.app/Contents/MacOS/*'))
        return (exes[0] if exes else None), folder
    folder = g.root / 'Build' / ('Windows' if HOST == 'windows' else 'Linux')
    exe = folder / (g.project + ('.exe' if HOST == 'windows' else '.x86_64'))
    return (exe if exe.is_file() else None), folder


REVIEW_WORDS = (('amber', 'brass', 'cedar', 'coral', 'dusky', 'ember', 'frost', 'gold', 'hazel', 'indigo', 'jade',
                 'lemon', 'maple', 'misty', 'noble', 'olive', 'pearl', 'quiet', 'rapid', 'ruby', 'sandy', 'silver',
                 'steel', 'sunny', 'tawny', 'umber', 'velvet', 'windy', 'young', 'zesty', 'copper', 'mossy'),
                ('fox', 'owl', 'heron', 'otter', 'badger', 'lynx', 'raven', 'wolf', 'hare', 'crane', 'bison', 'moose',
                 'finch', 'gecko', 'ibis', 'koala', 'lemur', 'mole', 'newt', 'orca', 'panda', 'quail', 'robin', 'seal',
                 'tiger', 'viper', 'whale', 'yak', 'zebra', 'eagle', 'falcon', 'goose'))


def review_runs():
    return Path(os.environ.get('UNITY_FORGE_CACHE') or Path.home() / '.cache' / 'unity-forge') / 'review-runs.jsonl'


def review_code(*parts):
    """Two words and two digits from a hash of the parts (amber-fox-07): easy to say about a window on screen."""
    h = hashlib.sha1('|'.join(str(p) for p in parts).encode('utf-8')).digest()
    return f'{REVIEW_WORDS[0][h[0] % 32]}-{REVIEW_WORDS[1][h[1] % 32]}-{h[2] % 100:02d}'


def review_entry(g, exe, a, log):
    """A rendered play's code name, recorded in <cache>/review-runs.jsonl (forge.py whois <code> prints it)."""
    agent = os.environ.get('FORGE_AGENT', '')
    started = time.strftime('%Y-%m-%dT%H:%M:%S')
    built = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(exe.stat().st_mtime))
    code = review_code(g.root, built, agent, started, a.scenario)
    genre = style = ''
    try:
        plan = json.loads((g.root / 'Docs' / 'Tracer.json').read_text(encoding='utf-8'))
        genre = {'third-person': 'third-person', 'top-down': 'top-down', 'platformer': 'platformer'}.get(plan.get('view'), plan.get('view', ''))
    except (OSError, ValueError):
        pass
    try:
        m = re.search(r'^# Art style (.+)$', (g.root / 'Docs' / 'ArtStyle.md').read_text(encoding='utf-8'), re.M)
        style = m[1].strip() if m else ''
    except OSError:
        pass
    # the forge checkout that made it: this file's when it is the kit's own tools/forge.py, else FORGE_KIT (the tracer
    # sets it), else unknown (a game's Scripts/forge.py copy run by hand)
    kit = HERE.parent.parent if (HERE.parent.parent / 'templates').is_dir() else Path(os.environ.get('FORGE_KIT') or HERE.parent)
    rev = subprocess.run(['git', '-C', str(kit), 'rev-parse', '--short', 'HEAD'], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True).stdout.strip()
    dirty = subprocess.run(['git', '-C', str(kit), 'status', '--porcelain'], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True).stdout.strip()
    entry = {'code': code, 'time': started, 'game': str(g.root), 'slug': g.root.name, 'genre': genre, 'style': style,
             'kit': f"{kit} @ {rev or '?'}{' (uncommitted changes)' if dirty else ''}", 'agent': agent,
             'scenario': a.scenario, 'built': built, 'log': str(log)}
    path = review_runs()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry) + '\n')
    return entry


def cmd_whois(a):
    path = review_runs()
    found = []
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get('code') == a.code:
                found.append(e)
    if not found:
        die(f'no run named {a.code} in {path}', 1)
    for e in found:
        print(json.dumps(e, indent=2))


def screen_locked():
    """True while the Mac's login session is locked (ioreg's IOConsoleLocked): a windowed player's Metal present never
    returns then. False elsewhere and when it cannot tell."""
    if HOST != 'mac':
        return False
    try:
        out = subprocess.run(['ioreg', '-n', 'Root', '-d1'], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(re.search(r'"IOConsoleLocked"\s*=\s*Yes|"CGSSessionScreenIsLocked"\s*=\s*Yes', out))


def launch_player(g, exe, folder, log, render, seconds, scenario=0, sound=False, review_window=True, review=None,
                  window=(1280, 800), extra=(), offscreen=False):
    """Runs the built player once (render: a window; offscreen: batchmode with a graphics device, for a player that
    renders by hand; else batchmode, no graphics); its exit code, 124 when stopped at the timeout.
    Silent (-mute) unless sound; on a Mac a run with graphics is kept awake by caffeinate."""
    if log.exists():
        log.unlink()
    args = [str(exe), '-logFile', str(log)]
    if render:
        args += ['-screen-fullscreen', '0', '-screen-width', str(window[0]), '-screen-height', str(window[1])]
    else:
        args += ['-batchmode'] if offscreen else ['-batchmode', '-nographics']
    if render and review_window:
        args += ['-review-window']          # the player moves its window to the laptop's built-in screen
    if review:
        args += ['-review-code', review['code'], '-review-slug', review['slug']]
    if scenario > 0:
        args += ['-scenario', str(scenario)]
    args += ['-sound'] if sound else ['-mute']     # a scripted run is silent unless --sound
    args += list(extra)
    if HOST == 'mac' and (render or offscreen) and shutil.which('caffeinate'):
        args = ['caffeinate', '-d', '-i', '--'] + args   # a sleeping display stalls Metal presents: the player would hang
    p = subprocess.Popen(resolved(args), cwd=str(folder), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return p.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        return 124


def cmd_play(a):
    g = find_game(a.game)
    exe, folder = player(g)
    if exe is None:
        die(f'no player build in {folder} (run: {PY} Scripts/forge.py build)', 2)
    g.logs.mkdir(parents=True, exist_ok=True)
    g.t0 = time.time()
    log = g.logs / 'play.log'
    if log.exists():
        log.unlink()
    review = None
    offscreen = getattr(a, 'offscreen', False)
    if a.render and screen_locked():
        # a window would hang in its Metal present: the same play in batchmode with graphics, shots by Camera.Render
        print('the screen is locked: playing offscreen (batchmode with graphics) instead of in a window')
        offscreen = True
    if offscreen:
        a.render = False
    if a.render:
        # a code name on the window (development builds draw it) and in the registry: "the window amber-fox-07"
        review = review_entry(g, exe, a, log)
        print(f"review: {review['code']} · {review['slug']} (forge.py whois {review['code']})")
    code = launch_player(g, exe, folder, log, a.render, a.seconds, scenario=a.scenario, sound=getattr(a, 'sound', False),
                         review_window=not getattr(a, 'no_review_window', False), review=review,
                         extra=shlex.split(a.extra, posix=True), offscreen=offscreen)
    if log.is_file():
        lines = [x.strip() for x in log.read_text(encoding='utf-8', errors='replace').splitlines() if 'Exception' in x or 'Error' in x]
        for x in lines[-20:]:
            print(x)
    if code == 124:
        print(f'stopped after {a.seconds} s (the timeout, not a crash)')
    g.done(code)


def cine_formats(values):
    """--format values (several, or comma-separated) in order, each once; default store."""
    out = []
    flat = [v for x in values or [['store']] for v in (x if isinstance(x, list) else [x])]
    for v in flat:
        for f in re.split(r'[,\s]+', v.strip()):
            if f and f not in out:
                out.append(f)
    return out


def load_cine_gates(name='cine_gates'):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, HERE.parent / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def beats_sheet(g, name):
    """(cine_beats module, BEATS.json path, the sheet) of cutscene name; dies on a missing file or a sheet error."""
    if not (HERE.parent / 'cine_beats.py').is_file():
        die(f'no cine_beats.py beside {HERE.name} (the kit has tools/cine_beats.py; copy it into Scripts/)', 2)
    cb = load_cine_gates('cine_beats')
    path = g.root / 'Cinematics' / name / 'BEATS.json'
    if not path.is_file():
        die(f'no {path.relative_to(g.root)} (forge-cinematics references/beats.md has the format)', 2)
    sheet = cb.load(path)
    errors, warnings = cb.check(sheet, name)
    for w in warnings:
        print(f'WARNING {w}')
    for e in errors:
        print(f'ERROR {e}')
    if errors:
        die(f'{path.relative_to(g.root)}: {len(errors)} error(s); fix the numbers and run again', 2)
    return cb, path, sheet


def cmd_cine_build(a):
    """Cinematics/<name>/BEATS.json -> STORYBOARD.md and a Timeline cutscene (CineBuilder in the editor)."""
    g = find_game(a.game)
    if not re.match(r'^[A-Za-z0-9][A-Za-z0-9_-]*$', a.name):
        die(f"cinematic name '{a.name}': letters, digits, - and _ only", 2)
    cb, path, sheet = beats_sheet(g, a.name)
    board = path.parent / 'STORYBOARD.md'
    board.write_text(cb.storyboard(sheet, a.name), encoding='utf-8')
    print(f'storyboard: {board.relative_to(g.root)}')
    rows = g.root / 'Logs' / 'cine' / a.name / 'beats.build.json'
    rows.parent.mkdir(parents=True, exist_ok=True)
    norm = cb.normalise(sheet, a.name)
    rows.write_text(json.dumps(norm, indent=1) + '\n', encoding='utf-8')
    print(f'{len(norm["beats"])} beats, {norm["frames"]} frames at {norm["fps"]} fps ({norm["frames"] / norm["fps"]:.2f} s)')
    g.ready()
    log = g.logs / 'cine_build.log'
    code = g.run(log, ['-executeMethod', g.method('Cinematics.CineBuilder.Build'), '-cineBeats', str(rows)])
    show_errors(log, code)
    if log.is_file():
        for x in log.read_text(encoding='utf-8', errors='replace').splitlines():
            if x.startswith('[forge] cine-build'):
                print(x.strip())
    g.done(code)


def gif_command(frames, fps, start, length, size, gif_fps, out):
    """ffmpeg: PNG frames -> a palette GIF (palettegen + paletteuse) of length s from start s, size (w, h)."""
    vf = (f'fps={gif_fps},scale={size[0]}:{size[1]}:flags=lanczos,split[a][b];'
          f'[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle')
    return ['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(fps), '-start_number', '0',
            '-i', str(Path(frames) / '%05d.png'), '-ss', f'{start:.3f}', '-t', f'{length:.3f}',
            '-filter_complex', vf, '-loop', '0', str(out)]


def h264_command(frames, fps, crf, out):
    return ['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(fps), '-start_number', '0',
            '-i', str(Path(frames) / '%05d.png'), '-c:v', 'libx264', '-preset', 'slow', '-crf', str(crf),
            '-pix_fmt', 'yuv420p', '-r', str(fps), '-movflags', '+faststart', str(out)]


def cine_capture(g, exe, folder, a, out, width, height, log):
    """One capture pass of shot list a.name at width x height into out/ (frames/, framelog.json). True when it worked."""
    out.mkdir(parents=True, exist_ok=True)
    framelog = out / 'framelog.json'
    if framelog.exists():
        framelog.unlink()
    extra = ['-cinematic', a.name, '-cine-out', str(out), '-cine-fps', str(a.fps), '-cine-width', str(width),
             '-cine-height', str(height)]
    if a.subject:
        extra += ['-cine-subject', a.subject]
    extra += shlex.split(a.extra, posix=True)
    print(f'capturing {a.name} ({width}x{height}{" portrait" if height > width else ""} at {a.fps} fps, '
          f'{"with sound" if a.sound else "silent"}, {"in a window" if a.window else "offscreen"}): {out}')
    # offscreen by default: the player renders each frame by hand into a texture of the asked size, so it needs no
    # window, and a windowed player hangs while the screen is locked (its Metal present never returns)
    code = launch_player(g, exe, folder, log, a.window, a.seconds, scenario=a.scenario, sound=a.sound, review_window=False,
                         window=(960, 540), extra=extra, offscreen=not a.window)
    if log.is_file():
        for x in log.read_text(encoding='utf-8', errors='replace').splitlines():
            if '[cine]' in x or 'Exception' in x:
                print(x.strip())
    if code == 124:
        print(f'stopped after {a.seconds} s (the timeout, not a crash)')
    pngs = sorted((out / 'frames').glob('*.png'))
    if code != 0 or not framelog.is_file() or not pngs:
        print(f'capture failed: exit {code}, {len(pngs)} frames, log {"present" if framelog.is_file() else "missing"} ({log})')
        return False
    return True


def cmd_cine_blender(a):
    """forge.py cine <name> --blender: the Blender hero shot of Cinematics/<name>/HERO.json (blender/cine_shot.py):
    the game's own dressed character and clips, rendered silent to PNG frames plus a key-art still, with the same frame
    log as a Unity capture; ffmpeg makes each --format; cine_gates.py checks it, as it checks a Unity capture."""
    g = find_game(a.game)
    g.t0 = time.time()
    if not re.match(r'^[A-Za-z0-9][A-Za-z0-9_-]*$', a.name):
        die(f"cinematic name '{a.name}': letters, digits, - and _ only", 2)
    sheet = g.root / 'Cinematics' / a.name / 'HERO.json'
    if not sheet.is_file():
        die(f'no {sheet} (the hero sheet: its format is in blender/cine_common.py)', 2)
    script, gates = HERE.parent / 'blender' / 'cine_shot.py', HERE.parent / 'cine_gates.py'
    missing = [f for f in [gates] + [HERE.parent / 'blender' / m for m in HERO_KIT] if not f.is_file()]
    if missing:
        die(f'no {", ".join(str(f) for f in missing)} (new-game copies them; for an older game copy the kit\'s '
            f'tools/blender/{{{",".join(HERO_KIT)}}} into {HERE.parent / "blender"})', 2)
    b = find_blender()
    if b is None:
        die('Blender not found: install it from blender.org (macOS: /Applications/Blender.app), or set BLENDER to its binary', 2)
    if not has('ffmpeg'):
        die('ffmpeg not found (run machine-setup; macOS: brew install ffmpeg)', 2)
    cg = load_cine_gates()
    fmts = cine_formats(a.format)
    bad = [f for f in fmts if f not in cg.FORMATS]
    if bad:
        die(f'--format {", ".join(bad)}: unknown (known: {", ".join(cg.FORMATS)})', 2)
    if 'vertical' in fmts or a.uhd:
        die('--blender renders the hero sheet\'s own resolution: no vertical pass and no --4k (set "resolution" '
            'and "keyart.resolution" in HERO.json)', 2)
    out = g.root / 'Logs' / 'cine' / a.name
    out.mkdir(parents=True, exist_ok=True)
    log = out / 'blender.log'
    cmd = [str(b), '-b', '--factory-startup', '--python-exit-code', '2', '-P', str(script), '--', str(sheet),
           '--root', str(g.root), '--out', str(out)] + (['--preview'] if a.preview else [])
    print(f'rendering hero shot {a.name} in Blender ({"preview, half size" if a.preview else "full size"}, silent): {out}')
    with open(log, 'w') as fh:
        code = subprocess.run(resolved(cmd), stdout=fh, stderr=subprocess.STDOUT).returncode
    for x in log.read_text(encoding='utf-8', errors='replace').splitlines():
        if x.startswith('[cine]') or x.startswith('error') or 'Traceback' in x:
            print(x)
    frames = out / 'frames'
    pngs = sorted(frames.glob('*.png'))
    if code not in (0, 1) or not (out / 'framelog.json').is_file() or not pngs:
        print(f'blender failed: exit {code}, {len(pngs)} frames ({log})')
        g.done(2 if code == 2 else 1)
    flog = cg.load(out / 'framelog.json')
    fps = flog['fps']
    files = {'store': out / f'{a.name}.mp4', 'steam': out / f'{a.name}_steam.mp4', 'gif': out / f'{a.name}.gif',
             'stills': out / 'stills'}
    outputs = []
    for f in fmts:
        if files[f].is_dir():
            shutil.rmtree(files[f])
        elif files[f].exists():
            files[f].unlink()
        if f in ('store', 'steam'):
            ok = subprocess.run(resolved(h264_command(frames, fps, a.crf, files[f]))).returncode == 0
        elif f == 'gif':
            start, length = cg.gif_window(flog, a.gif_start)
            ok = length > 0 and subprocess.run(resolved(gif_command(frames, fps, start, length,
                                                                    cg.gif_size(*flog['resolution']), cg.GIF_FPS,
                                                                    files[f]))).returncode == 0
        else:
            files[f].mkdir(parents=True, exist_ok=True)
            for i, shot in cg.still_frames(flog):
                shutil.copyfile(frames / f'{i:05d}.png', files[f] / cg.still_name(i, shot))
            ok = True
        if not ok:
            print(f'ffmpeg failed on {f}')
            g.done(1)
        outputs.append((f, files[f]))
    report = out / 'gates.json'
    gcmd = [sys.executable, str(gates), str(out / 'framelog.json'), '--json', str(report), '--gif-start', str(a.gif_start)]
    for f, p in outputs:
        gcmd += ['--output', f'{f}={p}']
    gcode = subprocess.run(resolved(gcmd)).returncode
    print(f'gates: {report} and {out / "blender_gates.json"} (ground, pops)')
    for p in [files[f] for f in fmts] + [out / 'keyart.png', out / 'hero.blend']:
        if p.is_file():
            print(f'output: {p} ({p.stat().st_size / 1e6:.2f} MB)')
        elif p.is_dir():
            print(f'output: {p} ({len(list(p.glob("*.png")))} PNG)')
    g.done(max(gcode, code))


def cmd_cine(a):
    """Captures cinematic <name> (forge-cinematics): the development player with graphics, -cinematic <name>; one PNG a
    frame (Time.captureFramerate) and the frame log; ffmpeg makes each --format; cine_gates.py checks each pass.
    With --blender: the Blender hero shot instead (cmd_cine_blender)."""
    if a.blender:
        return cmd_cine_blender(a)
    g = find_game(a.game)
    exe, folder = player(g)
    if exe is None:
        die(f'no player build in {folder} (run: {PY} Scripts/forge.py build --development)', 2)
    if not has('ffmpeg'):
        die('ffmpeg not found (run machine-setup; macOS: brew install ffmpeg)', 2)
    gates = HERE.parent / 'cine_gates.py'
    if not gates.is_file():
        die(f'no {gates.name} beside {HERE.name} (the kit has tools/cine_gates.py; copy it into Scripts/)', 2)
    if not re.match(r'^[A-Za-z0-9][A-Za-z0-9_-]*$', a.name):
        die(f"cinematic name '{a.name}': letters, digits, - and _ only", 2)
    cg = load_cine_gates()
    if (g.root / 'Cinematics' / a.name / 'BEATS.json').is_file():
        _, path, _ = beats_sheet(g, a.name)
        prefab = g.root / 'Assets' / 'Resources' / 'Cinematics' / f'{a.name}.prefab'
        if not prefab.is_file() or prefab.stat().st_mtime < path.stat().st_mtime:
            die(f'{path.relative_to(g.root)} is newer than its cutscene: run {PY} Scripts/forge.py cine-build {a.name}, '
                f'then build --development', 2)
        if exe.stat().st_mtime < prefab.stat().st_mtime:
            print(f'WARNING the player is older than the {a.name} cutscene: run {PY} Scripts/forge.py build --development')
    fmts = cine_formats(a.format)
    bad = [f for f in fmts if f not in cg.FORMATS]
    if bad:
        die(f'--format {", ".join(bad)}: unknown (known: {", ".join(cg.FORMATS)})', 2)
    g.logs.mkdir(parents=True, exist_ok=True)
    g.t0 = time.time()
    out = g.root / 'Logs' / 'cine' / a.name
    out.mkdir(parents=True, exist_ok=True)
    width, height = (3840, 2160) if a.uhd else (a.width, a.height)
    files = {'store': out / f'{a.name}.mp4', 'steam': out / f'{a.name}_steam.mp4',
             'vertical': out / f'{a.name}_vertical.mp4', 'gif': out / f'{a.name}.gif', 'stills': out / 'stills'}
    for f in fmts:
        if files[f].is_dir():
            shutil.rmtree(files[f])
        elif files[f].exists():
            files[f].unlink()
    made, codes = [], []

    def ffmpeg(cmd, what):
        r = subprocess.run(resolved(cmd))
        if r.returncode != 0:
            print(f'ffmpeg failed on {what} (exit {r.returncode})')
        return r.returncode == 0

    def gate_pass(log_dir, outputs):
        report = log_dir / 'gates.json'
        cmd = [sys.executable, str(gates), str(log_dir / 'framelog.json'), '--json', str(report),
               '--gif-start', str(a.gif_start)]
        for f, p in outputs:
            cmd += ['--output', f'{f}={p}']
        codes.append(subprocess.run(resolved(cmd)).returncode)
        print(f'gates: {report}')

    landscape = [f for f in fmts if f != 'vertical']
    if landscape:
        if not cine_capture(g, exe, folder, a, out, width, height, g.logs / 'cine.log'):
            g.done(1)
        log = cg.load(out / 'framelog.json')
        frames = out / 'frames'
        outputs = []
        for f in landscape:
            if f in ('store', 'steam'):
                other = files['store' if f == 'steam' else 'steam']
                if other.is_file() and ('store' if f == 'steam' else 'steam') in fmts:
                    shutil.copyfile(other, files[f])   # the same encode as store
                elif not ffmpeg(h264_command(frames, a.fps, a.crf, files[f]), f):
                    g.done(1)
                if f == 'steam':
                    lo, hi = cg.STEAM_S
                    sec = cg.log_seconds(log)
                    if not lo <= sec <= hi:
                        print(f'WARNING steam: the shot list is {sec:.2f} s; Steam wants {lo:g}-{hi:g} s (the gate fails)')
            elif f == 'gif':
                start, length = cg.gif_window(log, a.gif_start)
                if length <= 0 or not ffmpeg(gif_command(frames, a.fps, start, length,
                                                         cg.gif_size(width, height), cg.GIF_FPS, files[f]), f):
                    g.done(1)
            elif f == 'stills':
                files[f].mkdir(parents=True, exist_ok=True)
                for i, shot in cg.still_frames(log):
                    shutil.copyfile(frames / f'{i:05d}.png', files[f] / cg.still_name(i, shot))
            outputs.append((f, files[f]))
            made.append(files[f])
        gate_pass(out, outputs)
    if 'vertical' in fmts:
        vw, vh = cg.VERTICAL_RES
        vout = out / 'vertical'
        if not cine_capture(g, exe, folder, a, vout, vw, vh, g.logs / 'cine_vertical.log'):
            g.done(1)
        if not ffmpeg(h264_command(vout / 'frames', a.fps, a.crf, files['vertical']), 'vertical'):
            g.done(1)
        made.append(files['vertical'])
        gate_pass(vout, [('vertical', files['vertical'])])
    for p in made:
        n = len(list(p.glob('*.png'))) if p.is_dir() else 0
        size = sum(x.stat().st_size for x in p.glob('*.png')) if p.is_dir() else p.stat().st_size
        print(f'output: {p} ({f"{n} PNG, " if p.is_dir() else ""}{size / 1e6:.2f} MB)')
    g.done(max(codes) if codes else 0)


def cmd_shot(a):
    g = find_game(a.game)
    g.ready()
    log = g.logs / 'shot.log'
    more = ['-executeMethod', g.method('Shots.Capture'), '-shotWidth', str(a.width), '-shotHeight', str(a.height)]
    if a.scene:
        more += ['-shotScene', a.scene]
    code = g.run(log, more, graphics=True)
    show_errors(log, code)
    print(f'shots: {g.root / "Logs" / "shots"}')
    g.done(code)


# --- new-game -------------------------------------------------------------------------------------------------------

def games_folder():
    return Path(os.environ.get('UNITY_FORGE_GAMES') or Path.home() / 'UnityGames')


def copy_template(src, dst, words):
    def expand(s):
        for k, v in words.items():
            s = s.replace(k, v)
        return s
    for f in sorted(src.rglob('*')):
        if not f.is_file() or f.name == '.DS_Store' or '__pycache__' in f.parts:
            continue
        out = dst / expand(f.relative_to(src).as_posix())
        out.parent.mkdir(parents=True, exist_ok=True)
        data = f.read_bytes()
        try:
            data = expand(data.decode('utf-8')).replace('\r\n', '\n').encode('utf-8')
        except UnicodeDecodeError:
            pass  # a binary file: as it is
        out.write_bytes(data)


def git(path, *args):
    return quiet('git', '-C', str(path), *args)


def commit_all(path, message):
    git(path, 'add', '-A')
    code, out = git(path, 'commit', '-q', '-m', message)
    if code != 0:
        die(f'commit failed (git user.name / user.email set?): {out.strip()}\nset them, delete {path} and run again')
    return git(path, 'rev-parse', '--short', 'HEAD')[1].strip()


# the Blender hero-shot path (cine --blender) a game runs from its own Scripts/blender: cine_shot.py and every module it
# imports (tools/tests/test_cine_hero.py checks the set is import-closed)
HERO_KIT = ('cine_shot.py', 'cine_camera.py', 'cine_common.py', 'cine_motion.py', 'char_measure.py', 'rigmap.py')


def copy_hero_kit(dst):
    """Copies HERO_KIT from the kit's tools/blender into dst (a game's Scripts/blender)."""
    dst.mkdir(parents=True, exist_ok=True)
    for f in HERO_KIT:
        (dst / f).write_bytes((HERE.parent / 'blender' / f).read_bytes().replace(b'\r\n', b'\n'))


def cmd_new_game(a):
    slug = a.slug
    if not re.match(r'^[a-z0-9][a-z0-9-]*[a-z0-9]$', slug) or '--' in slug:
        die(f"slug '{slug}' must be kebab-case (a-z, 0-9, single hyphens)")
    if a.platform == 'mobile' and not a.orientation:
        die('a mobile game is held one way: pass --orientation landscape or --orientation portrait')
    if a.platform != 'mobile' and a.orientation:
        die('--orientation goes with --platform mobile')
    words = slug.split('-')
    project = a.project or ''.join(w[:1].upper() + w[1:] for w in words)
    title = a.title or ' '.join(w[:1].upper() + w[1:] for w in words)
    if not re.match(r'^[A-Z][A-Za-z0-9]{1,30}$', project):
        die(f"project name '{project}' must be PascalCase letters/digits (pass --project)")
    if re.search(r'["\\\r\n]', title):   # the title lands in C# string literals (ProjectSetup.cs)
        die(f"no quotes, backslashes or line breaks in the title: '{title}'")
    path = Path(a.path).expanduser() if a.path else games_folder() / slug
    if path.exists() and any(path.iterdir()):
        die(f'{path} exists and is not empty')
    if not has('git'):
        die('git not found (run machine-setup first)')
    if quiet('git', 'lfs', 'version')[0] != 0:
        die('git-lfs not found (run machine-setup first; macOS: brew install git-lfs)')

    # the editor: --unity, else the newest installed LTS, else the newest installed Unity 6
    eds = installed_editors()
    lines, newest = lts_info()
    version = a.unity
    if version:
        if not version.startswith('6000.'):
            die(f'unity-forge needs Unity 6 (6000.x), not {version}')
        if version not in eds:
            die(f'Unity {version} is not installed (installed: {", ".join(sorted(eds, key=vkey)) or "none"})')
        why = 'asked for with --unity'
    else:
        version, why = default_editor(eds, lines)
        if not version:
            die(f'no Unity 6 editor installed (installed: {", ".join(sorted(eds, key=vkey)) or "none"}). Install Unity 6 '
                f'through Unity Hub (newest LTS recommended: {newest or "see unity.com/releases/editor/archive"}), or pass --unity')
    print(f'Unity {describe(version, lines)}: {why}; newest LTS: {newest or "unknown (offline)"}')
    if line_of(version) not in lines:
        print('  note: not an LTS release. It works; an LTS editor gets longer fixes for a game you will keep working on.')

    words_map = {'__PROJECT__': project, '__SLUG__': slug, '__TITLE__': title, '__DESCRIPTION__': a.description,
                 '__UNITY_VERSION__': version}
    if a.platform == 'mobile':
        w, h = (1080, 1920) if a.orientation == 'portrait' else (1920, 1080)
        words_map.update({'__ORIENTATION__': a.orientation, '__PORTRAIT__': 'true' if a.orientation == 'portrait' else 'false',
                          '__PHONE_WIDTH__': str(w), '__PHONE_HEIGHT__': str(h), '__ANDROID_NAME__': project.lower()})
    templates = HERE.parents[1] / 'templates'
    if not (templates / 'unity-game').is_dir():
        die(f'no templates at {templates}: run new-game from the unity-forge kit (<forge>/tools/forge.py)')
    path.mkdir(parents=True, exist_ok=True)
    path = path.resolve()
    copy_template(templates / 'unity-game', path, words_map)
    if a.platform == 'mobile':
        copy_template(templates / 'unity-game-mobile', path, words_map)
        with open(path / 'Platform.json', 'w', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps({'platform': 'mobile', 'orientation': a.orientation}, separators=(',', ':')) + '\n')
    runner = path / 'Scripts' / 'forge.py'
    runner.parent.mkdir(parents=True, exist_ok=True)
    runner.write_bytes(HERE.read_bytes().replace(b'\r\n', b'\n'))
    for tool in ('cine_gates.py', 'cine_beats.py'):
        (runner.parent / tool).write_bytes((HERE.parent / tool).read_bytes().replace(b'\r\n', b'\n'))
    copy_hero_kit(runner.parent / 'blender')
    if HOST != 'windows':
        runner.chmod(0o755)

    git(path, 'init', '-q', '-b', 'main')
    git(path, 'lfs', 'install', '--local')
    sha = commit_all(path, f'Create the {title} project (Unity {version} skeleton)')

    setup = f'skipped (--no-setup): run {PY} Scripts/forge.py setup, then commit'
    if not a.no_setup:
        print(f'first editor open with Unity {version} (packages, URP, settings; a few minutes)')
        env = dict(os.environ, UNITY_EDITOR=str(eds[version]))
        code = subprocess.run(resolved([sys.executable, runner, 'setup']), env=env).returncode
        if code == 0:
            setup = f"done, commit {commit_all(path, 'Set up packages, URP and the shared player settings')}"
        else:
            setup = (f'FAILED (exit {code}): read Logs/forge/setup_*.log, fix it (licence? network?), '
                     f'run {PY} Scripts/forge.py setup again, then commit')

    remote = 'none (--no-remote)'
    if not a.no_remote:
        if not has('gh'):
            remote = 'none: gh not installed (run machine-setup)'
        elif quiet('gh', 'auth', 'status')[0] != 0:
            remote = f'none: not signed in (gh auth login), then: gh repo create <owner>/{slug} --private --source . --push'
        else:
            owner = a.owner or quiet('gh', 'api', 'user', '--jq', '.login')[1].strip()
            full = f'{owner}/{slug}'
            if quiet('gh', 'repo', 'view', full, '--json', 'name')[0] == 0:
                remote = f'none: {full} already exists (not linked; check it, then git remote add origin)'
            elif subprocess.run(resolved(['gh', 'repo', 'create', full, '--private', '--description', title, '--source', str(path),
                                 '--remote', 'origin', '--push'])).returncode == 0:
                remote = f'https://github.com/{full} (private, pushed)'
            else:
                remote = f'FAILED to create {full}'

    print(f'created {title} ({project}, Unity {version}) at {path}')
    if a.platform == 'mobile':
        print(f'  platform: Android phone, {a.orientation}')
    print(f'  first commit: {sha}')
    print(f'  first open: {setup}')
    print(f'  remote: {remote}')


# --- tracer ---------------------------------------------------------------------------------------------------------

def cmd_tracer(a):
    """From an empty folder to a playable tracer build (forge-game, "Tracer build"): tools/tracer.py, the kit's only."""
    if not (HERE.parent / 'tracer.py').is_file() or not (HERE.parents[1] / 'templates' / 'unity-game-tracer').is_dir():
        die('the tracer runs from the unity-forge kit: python3 <forge>/tools/forge.py tracer ...', 2)
    sys.path.insert(0, str(HERE.parent))
    import tracer
    tracer.run_tracer(a)


# --- Blender --------------------------------------------------------------------------------------------------------

def find_blender():
    """The Blender binary for `blender -b` (built models): $BLENDER, else `blender` on PATH, else the standard install
    (macOS /Applications/Blender.app, Windows the newest C:\\Program Files\\Blender Foundation\\Blender <n>); None if none."""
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
            def number(b):
                return tuple(int(x) for x in re.findall(r'\d+', b.parent.name))
            return max(found, key=number)
    return None


def blender_version(binary):
    code, out = quiet(str(binary), '--version')
    m = re.search(r'Blender (\d+\.\d+(?:\.\d+)?)', out)
    return m[1] if code == 0 and m else None


def cmd_blender(a):
    """Prints the Blender binary's path (only the path on stdout, for other tools), or fails."""
    b = find_blender()
    if b is None:
        die('Blender not found: install it from blender.org (macOS: /Applications/Blender.app), or set BLENDER to its binary')
    print(b)
    if a.version:
        print(f'Blender {blender_version(b) or "(version unknown)"}', file=sys.stderr)


# --- machine-setup --------------------------------------------------------------------------------------------------

def unity_hub():
    if HOST == 'mac':
        return Path('/Applications/Unity Hub.app').is_dir()
    if HOST == 'windows':
        for p in (Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Unity Hub' / 'Unity Hub.exe',
                  Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Unity Hub' / 'Unity Hub.exe'):
            if p.is_file():
                return True
        return 'UnityTechnologies.UnityHub' in quiet('powershell', '-NoProfile', '-Command', 'Get-AppxPackage UnityTechnologies.UnityHub')[1]
    return has('unityhub')


def refresh_path():
    """Windows: PATH again from the registry (Machine + User), so tools winget just installed are found in this run."""
    if HOST != 'windows':
        return
    import winreg
    parts = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'),
                      (winreg.HKEY_CURRENT_USER, 'Environment')):
        try:
            with winreg.OpenKey(root, key) as k:
                parts.append(os.path.expandvars(winreg.QueryValueEx(k, 'Path')[0]))
        except OSError:
            pass
    if parts:
        os.environ['PATH'] = ';'.join(parts)


# name, test, brew command, winget id
TOOLCHAIN = [
    ('Git', lambda: has('git'), ['brew', 'install', 'git'], 'Git.Git'),
    ('Git LFS', lambda: has('git') and quiet('git', 'lfs', 'version')[0] == 0, ['brew', 'install', 'git-lfs'], 'GitHub.GitLFS'),
    ('GitHub CLI', lambda: has('gh'), ['brew', 'install', 'gh'], 'GitHub.cli'),
    ('Unity Hub', unity_hub, ['brew', 'install', '--cask', 'unity-hub'], 'Unity.UnityHub'),
    ('ffmpeg', lambda: has('ffmpeg'), ['brew', 'install', 'ffmpeg'], 'Gyan.FFmpeg'),
]


def install_command(tool):
    name, _, brew, winget = tool
    if HOST == 'mac':
        return brew
    if HOST == 'windows':
        return ['winget', 'install', '-e', '--id', winget, '--accept-package-agreements', '--accept-source-agreements', '--silent']
    return None


def cmd_machine_setup(a):
    todo = []

    def ask(q):
        if a.yes:
            return True
        try:
            return not input(f'{q} [Y/n] ').strip().lower().startswith('n')
        except EOFError:
            return False

    print('1. toolchain')
    print(f'  ok       Python {platform.python_version()}')
    missing = [t for t in TOOLCHAIN if not t[1]()]
    for t in TOOLCHAIN:
        if t not in missing:
            print(f'  ok       {t[0]}')
    if missing:
        print(f'  missing: {", ".join(t[0] for t in missing)}')
        installer = {'mac': 'brew', 'windows': 'winget'}.get(HOST)
        cmds = {t[0]: install_command(t) for t in missing}
        shown = {n: ' '.join(c[:5] if c and c[0] == 'winget' else c) if c else f'your package manager: {n}' for n, c in cmds.items()}
        if a.skip_install or not installer or not has(installer):
            if HOST == 'mac' and not has('brew') and not a.skip_install:
                todo.append('install Homebrew (https://brew.sh), then run machine-setup again')
            for t in missing:
                todo.append(f'install {t[0]}: {shown[t[0]]}')
        elif ask(f'  Install them with {installer}?'):
            for t in missing:
                print(f'  {shown[t[0]]}')
                subprocess.run(resolved(cmds[t[0]]))
            refresh_path()
            for t in missing:
                if not t[1]():
                    todo.append(f'install {t[0]} ({shown[t[0]]}); a new terminal may be needed')
        else:
            for t in missing:
                todo.append(f'install {t[0]}: {shown[t[0]]}')

    print('2. git')
    if has('git'):
        quiet('git', 'lfs', 'install')
        for k in ('user.name', 'user.email'):
            if quiet('git', 'config', '--global', k)[1].strip():
                print(f'  ok       {k}')
            else:
                todo.append(f'set git {k}: git config --global {k} "..."')

    print('3. skills')
    # The skills ship as the unity-forge plugin of the repo's own rbmrs marketplace.
    by_hand = f'install the skills in Claude Code: /plugin marketplace add rbmrs/unity-forge, then /plugin install {PLUGIN}'
    if not has('claude'):
        todo.append(f'install Claude Code, then in it: /plugin marketplace add rbmrs/unity-forge, then /plugin install {PLUGIN}')
    elif PLUGIN in quiet('claude', 'plugin', 'list')[1]:
        print(f'  ok       plugin {PLUGIN}')
    elif a.skip_install or not ask(f'  Add the rbmrs/unity-forge marketplace and install the {PLUGIN} plugin?'):
        todo.append(by_hand)
    else:
        quiet('claude', 'plugin', 'marketplace', 'add', 'rbmrs/unity-forge')
        if quiet('claude', 'plugin', 'install', PLUGIN)[0] == 0:
            print(f'  ok       plugin {PLUGIN} (installed)')
        else:
            todo.append(by_hand)

    print('4. games folder')
    default = Path.home() / 'UnityGames'
    games = Path(a.games).expanduser().resolve() if a.games else games_folder()
    games.mkdir(parents=True, exist_ok=True)
    if games != default and os.environ.get('UNITY_FORGE_GAMES') != str(games):
        if HOST == 'windows':
            quiet('setx', 'UNITY_FORGE_GAMES', str(games))
            print(f'  saved    UNITY_FORGE_GAMES={games}')
        else:
            rc = '~/.zshrc' if os.environ.get('SHELL', '').endswith('zsh') else '~/.bash_profile'
            todo.append(f"keep the games folder for new terminals: echo 'export UNITY_FORGE_GAMES=\"{games}\"' >> {rc}")
    if HOST == 'windows' and len(str(games)) > 40:
        todo.append(f'the games folder path is long ({len(str(games))} chars): Unity fails past 260 under '
                    'Library\\PackageCache; prefer a short one (--games C:\\Games)')
    forge = HERE.parents[1]
    cli = f'{PY} "{forge / "tools" / "forge.py"}"'
    with open(games / 'CLAUDE.md', 'w', encoding='utf-8', newline='\n') as f:
        f.write(f"""# Unity games (unity-forge)

Each folder here is one Unity 6 game made with unity-forge ({forge}).

- Read the **forge-game** skill before any game work; **forge-sound** for any sound; **forge-characters** for any
  character; **forge-models** for any environment model; **forge-mobile** for a game with
  a Platform.json.
- Unity editors: `{cli} editors` (any Unity 6; the newest LTS is recommended).
- New game: `{cli} new-game --slug <slug> --title "<Title>" --description "<one line>"`
- First playable (desktop): `{cli} tracer --slug <slug> --genre <genre> --style <id> --font <font.ttf>`.
- In a game: `{PY} Scripts/forge.py compile|build|shot|play|step|test|setup|apk`.
- Blender for built models: `{cli} blender` prints its path.
- Characters: `{PY} "{forge / 'tools' / 'characters.py'}" sets --genre <genre> --tier m`.
- Models: `{PY} "{forge / 'tools' / 'models.py'}" search "<query>"`.
- Art styles: `{PY} "{forge / 'tools' / 'art-style.py'}" pick --genre <genre>`; sounds: `{PY} "{forge / 'tools' / 'sfx.py'}" search "<query>"`.
- Work inside one game's folder at a time; each game is its own git repo.
""")
    print(f'  ok       {games} (CLAUDE.md written)')

    print('5. checks')
    lines, newest = lts_info()
    eds = installed_editors()
    six = unity6(eds)
    module = {'mac': 'Mac Build Support (Mono is built in)', 'windows': 'Windows Build Support (IL2CPP)',
              'linux': 'Linux Build Support'}[HOST]
    if six:
        for v in sorted(six, key=vkey, reverse=True):
            print(f'  ok       Unity {describe(v, lines)}')
        pick, why = default_editor(eds, lines)
        print(f'  newest LTS: {newest or "unknown (offline)"}; new games take {pick} ({why}; or pass --unity)')
        if newest and newest not in six:
            print(f'  note     the newest LTS ({newest}) is not installed: recommended, never required')
        if not any((playback_engines(b) / 'AndroidPlayer').is_dir() for b in six.values()):
            print('  note     no Android Build Support module (only needed for mobile APKs)')
    else:
        todo.append(f'Unity Hub: sign in, add a licence (Settings > Licenses), install Unity 6 (newest LTS recommended: '
                    f'{newest or "see Unity Hub"}) with {module}')
    if has('gh'):
        if quiet('gh', 'auth', 'status')[0] == 0:
            print('  ok       gh signed in')
        else:
            todo.append('sign in to GitHub (new games get a private repo): gh auth login --web')
    blender = find_blender()
    if blender:
        print(f'  ok       Blender {blender_version(blender) or "(version unknown)"} ({blender})')
    else:
        todo.append('install Blender (built models: blender -b) from https://www.blender.org/download/, '
                    'or set BLENDER to its binary')
    if HOST == 'mac' and not Path('/Applications/Xcode.app').is_dir():
        print('  note     no Xcode: macOS release builds use Mono (IL2CPP needs Xcode and the Mac Build Support (IL2CPP) module)')
    if HOST == 'windows':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\FileSystem') as k:
                long_paths = winreg.QueryValueEx(k, 'LongPathsEnabled')[0] == 1
        except OSError:
            long_paths = False
        if long_paths:
            print('  ok       long paths')
        else:
            todo.append('enable Windows long paths (admin PowerShell): Set-ItemProperty '
                        'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\FileSystem LongPathsEnabled 1')

    print()
    if todo:
        print('TODO:')
        for t in todo:
            print(f'  - {t}')
    else:
        print(f'All set. Start a session in the games folder: cd "{games}" && claude')


# --- command line ---------------------------------------------------------------------------------------------------

def flag(name):
    """--kebab-name plus the old PowerShell spelling -PascalName (-NoQuit, -Scene ...)."""
    pascal = ''.join(w[:1].upper() + w[1:] for w in name.split('-'))
    return [f'--{name}', f'-{pascal}']


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0], allow_abbrev=False,
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split('\n', 2)[2])
    sub = p.add_subparsers(dest='cmd', required=True)

    def command(name, fn, game=True, help=None):
        c = sub.add_parser(name, help=help, allow_abbrev=False)
        c.set_defaults(fn=fn)
        if game:
            c.add_argument(*flag('game'), help='the game folder (default: the game this file is in, else the current folder)')
        return c

    c = command('machine-setup', cmd_machine_setup, game=False, help='set up this machine (toolchain, plugin, games folder)')
    c.add_argument(*flag('games'), help='the games folder (default $UNITY_FORGE_GAMES, else ~/UnityGames)')
    c.add_argument(*flag('skip-install'), action='store_true', help='list missing tools instead of installing them')
    c.add_argument(*flag('yes'), action='store_true', help='answer yes to every question')
    command('editors', cmd_editors, game=False, help='list the installed Unity editors and the newest LTS')
    c = command('blender', cmd_blender, game=False, help="print the Blender binary's path")
    c.add_argument(*flag('version'), action='store_true', help='also print its version (on stderr)')

    c = command('new-game', cmd_new_game, game=False, help='create a game')
    c.add_argument(*flag('slug'), required=True, help='kebab-case name: folder and GitHub repo')
    c.add_argument(*flag('path'), help='default <games>/<slug>')
    c.add_argument(*flag('project'), help='C# namespace, assembly prefix and player name; default from the slug (IslandSurvival)')
    c.add_argument(*flag('title'), help='default from the slug (Island Survival)')
    c.add_argument(*flag('description'), default='')
    c.add_argument('--unity', '--unity-version', '-UnityVersion', dest='unity',
                   help='an installed Unity 6 version; default the newest installed LTS, else the newest Unity 6')
    c.add_argument(*flag('platform'), choices=['desktop', 'mobile'], default='desktop')
    c.add_argument(*flag('orientation'), choices=['landscape', 'portrait'])
    c.add_argument(*flag('owner'), help='GitHub owner of the repo; default the signed-in gh user')
    c.add_argument(*flag('no-setup'), action='store_true', help='skip the first editor open')
    c.add_argument('--no-remote', '--no-github', '-NoGitHub', dest='no_remote', action='store_true',
                   help='no GitHub repo, nothing pushed')

    c = command('tracer', cmd_tracer, game=False, help='from an empty folder to a playable tracer build, timed')
    c.add_argument(*flag('slug'), help='kebab-case name: the folder (and the private GitHub repo unless --no-remote)')
    c.add_argument(*flag('genre'), help='third-person, top-down or platformer (casual and fps are refused, with why)')
    c.add_argument(*flag('style'), help='an art style id (tools/art-style.py pick or list)')
    c.add_argument(*flag('resume'), help='a game folder (or slug) a tracer run left: skip its ok steps, run the rest and every check')
    c.add_argument(*flag('title'))
    c.add_argument(*flag('description'), default='')
    c.add_argument(*flag('path'), help='default <games>/<slug>')
    c.add_argument('--unity', help='an installed Unity 6 version (default as new-game)')
    c.add_argument('--no-remote', action='store_true', help='no GitHub repo (by default it is made and pushed at the end, '
                   'when every check passed)')
    c.add_argument('--sound', action='store_true', help='audio on in the editor, tests and scripted plays (default: silent)')
    c.add_argument('--set', choices=['steampunk','frontier','scifi','medieval','war','urban','nature'], help="the setting: its kit set, targets and props (default from the style's words)")
    c.add_argument(*flag('name'), default='Player', help="the character's name (Assets/Characters/<Name>/)")
    c.add_argument(*flag('font'), help="a local .ttf or .otf instead of the guide's font from google/fonts; needs --font-url "
                   'and --font-licence')
    c.add_argument(*flag('font-url'), dest='font_url', help='where the local font came from (its page)')
    c.add_argument(*flag('font-licence'), dest='font_licence', help='its licence file, named for the font (<Font>-OFL.txt)')
    c.add_argument(*flag('ground'), help='a tiling ground surface to download (acg:<Id> or ph:<slug>); default palette panels')
    c.add_argument(*flag('sky'), help='a sky HDRI (ph:<slug>); default a procedural sky in the palette')
    c.add_argument(*flag('props'), nargs='*', default=[], help='decor props (ph:<slug> ...); default 4 picked from Poly '
                   "Haven by the style's settings")
    c.add_argument(*flag('target-shape'), dest='target_shape', choices=['drum', 'totem', 'crate', 'orb', 'urn'],
                   help="default by the style's settings and the seed")
    c.add_argument(*flag('landmark'), help="a built shape (beacon, obelisk, arch, monolith, tower) or a download "
                   "(ph:<slug>); default by the style's settings and the seed")
    c.add_argument(*flag('layout'), choices=['ring', 'lanes', 'clusters', 'platforms'], help='default by the seed '
                   '(a platformer: platforms)')
    c.add_argument(*flag('sfx'), action='append', default=[], metavar='CUE=fs:ID[,fs:ID]',
                   help='the clips of a cue (footstep, swing, hit, break, win, lose); default: picked automatically')
    c.add_argument(*flag('arena'), type=float, default=0.0, help='arena side in metres (default 26 third person, 18 '
                   'top-down, 24 platformer)')
    c.add_argument(*flag('targets'), type=int, default=6, help='targets to break for a win')
    c.add_argument(*flag('seconds'), type=int, default=90, help='the round time limit')

    command('setup', cmd_setup, help="the game's first open: packages, URP, settings")
    command('compile', cmd_compile, help='open, import, compile, quit')
    c = command('step', cmd_step, help='run one static editor method')
    c.add_argument(*flag('method'), help='Namespace.Class.Method')
    c.add_argument(*flag('render'), action='store_true', help='with graphics: bakes, screenshots, shader warm-up')
    c.add_argument(*flag('no-quit'), action='store_true', help='the method exits the editor itself (package imports)')
    c = command('test', cmd_test, help='Unity Test Framework')
    c.add_argument(*flag('platform'), choices=['EditMode', 'PlayMode'], default='EditMode')
    c.add_argument(*flag('filter'), default='')
    c.add_argument(*flag('render'), action='store_true', help='run with a graphics device (rendered checks)')
    c = command('build', cmd_build, help="this machine's player in Build/<OS>/")
    c.add_argument(*flag('development'), action='store_true')
    c.add_argument(*flag('backend'), choices=['mono', 'il2cpp'])
    c.add_argument(*flag('target'), choices=sorted(TARGETS), help=f'default this machine ({HOST})')
    command('apk', cmd_apk, help='mobile games: the Android APK')
    c = command('play', cmd_play, help='run the built player')
    c.add_argument(*flag('scenario'), type=int, default=0)
    c.add_argument(*flag('render'), action='store_true',
                   help='a 1280x800 window instead of batchmode (offscreen instead while the Mac screen is locked)')
    c.add_argument(*flag('offscreen'), action='store_true',
                   help='batchmode with graphics: no window, the game renders its -shots by hand (Camera.Render)')
    c.add_argument(*flag('seconds'), type=int, default=60, help='stop it after this long (exit 124)')
    c.add_argument(*flag('extra'), default='', help='more player arguments, e.g. "-shots"')
    c.add_argument(*flag('sound'), action='store_true', help='play with sound (default: the player gets -mute)')
    c.add_argument(*flag('no-review-window'), action='store_true',
                   help='--render: leave the window where macOS puts it (default: -review-window, on the built-in screen)')
    c = command('cine-build', cmd_cine_build, help='Cinematics/<name>/BEATS.json -> STORYBOARD.md + a Timeline cutscene (forge-cinematics)')
    c.add_argument('name', help='the cutscene: Cinematics/<name>/BEATS.json')
    c = command('cine', cmd_cine, help='capture a cinematic to PNG frames + an H.264 video, then gate it (forge-cinematics)')
    c.add_argument('name', help='a cutscene (cine-build) or a shot list in Assets/Scripts/Cinematics/CineShots.cs, e.g. test')
    c.add_argument(*flag('scenario'), type=int, default=0, help='the scenario the player starts in (the tracer: 2, the autopilot plays)')
    c.add_argument(*flag('fps'), type=int, default=30)
    c.add_argument(*flag('width'), type=int, default=1920)
    c.add_argument(*flag('height'), type=int, default=1080)
    c.add_argument(*flag('crf'), type=int, default=18, help='x264 quality (lower is better; 18 is visually lossless)')
    c.add_argument(*flag('subject'), help='the object the shots frame (default: tagged Player, else named Player)')
    c.add_argument(*flag('seconds'), type=int, default=900, help='stop the player after this long (exit 124)')
    c.add_argument(*flag('extra'), default='', help='more player arguments')
    c.add_argument(*flag('sound'), action='store_true', help='with sound (default: silent, -mute)')
    c.add_argument(*flag('window'), action='store_true', help='run the player in a window (default: batchmode with '
                   'graphics, offscreen; a windowed player hangs while the screen is locked)')
    c.add_argument(*flag('format'), action='append', nargs='+', metavar='FORMAT', type=str.lower,
                   help='store (default; 1920x1080 H.264), steam (the same, 30-60 s), vertical (1080x1920, its own '
                   'portrait camera pass), gif (720p, <= 8 s), stills (PNG key frames); several allowed')
    c.add_argument('--4k', '-4K', dest='uhd', action='store_true',
                   help='capture the landscape pass at 3840x2160 (store, steam, stills; the gif stays 720p)')
    c.add_argument(*flag('gif-start'), type=float, default=0.0, help='where the gif clip starts in the shot list, s')
    c.add_argument(*flag('blender'), action='store_true',
                   help='the Blender hero shot of Cinematics/<name>/HERO.json instead of a player capture: the game\'s '
                   'own dressed character and clips, a close-up or key art the game camera cannot frame (store, steam, '
                   'gif, stills; plus keyart.png and hero.blend)')
    c.add_argument(*flag('preview'), action='store_true', help='--blender: half size, fewer samples (QA rounds)')
    c = command('whois', cmd_whois, game=False, help='which rendered play a code name on a window came from')
    c.add_argument('code', help='the code name shown on the window, e.g. amber-fox-07')
    c = command('shot', cmd_shot, help='render scenes from their main camera to Logs/shots/')
    c.add_argument(*flag('scene'), help='one scene, e.g. Assets/Scenes/Main.unity')
    c.add_argument(*flag('width'), type=int, default=1920)
    c.add_argument(*flag('height'), type=int, default=1080)

    # --extra "-perf": argparse takes a value that starts with "-" for an option, so join it as --extra=-perf
    argv = sys.argv[1:]
    for i in range(len(argv) - 1, -1, -1):
        if argv[i] in ('--extra', '-Extra') and i + 1 < len(argv):
            argv[i:i + 2] = ['--extra=' + argv[i + 1]]
    a = p.parse_args(argv)
    # our lines stay in order with the editor's and git's output; a console that cannot show a character gets "?"
    sys.stdout.reconfigure(line_buffering=True, errors='replace')
    sys.stderr.reconfigure(errors='replace')
    a.fn(a)


if __name__ == '__main__':
    main()
