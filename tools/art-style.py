#!/usr/bin/env python3
"""A game's art style from the style library docs/art-styles/ (forge-game skill, "Art style").

  python art-style.py list [--genre <slug> ...]
  python art-style.py pick [--genre <slug> ...] [--games <dir>]
  python art-style.py use <id> <game repo> [--no-install]
  python art-style.py pack <game repo>
  python art-style.py render <id>
  python art-style.py families

list prints the styles (all, or those that fit every genre given) with their genres and moods.
pick prints one style chosen at random: among the styles that fit the genres when any are given, among all of them
otherwise. Styles that fewer games under --games (default $UNITY_FORGE_GAMES, else ~/UnityGames) already use come first, so a run of games does
not repeat a look.
use writes the style's guide to <game repo>/Docs/ArtStyle.md, the game's art bible: the references, the visual
definition, the engine recipe and the do / do not list, with the other styles it names written by name. It also writes
the style's render pack settings to <game repo>/Docs/RenderPack.json (its render family's defaults from
templates/render-packs/<family>.json, then the guide's own "render" block from styles.json, then the gates the check
measures) and installs the pack's Unity files (pack, below) unless --no-install. The Unity side applies them:
  python3 Scripts/forge.py step --method <Project>.EditorTools.Render.RenderPackSetup.Apply
  python3 Scripts/forge.py step --render --method <Project>.EditorTools.Render.RenderPackCheck.Run
pack copies the render pack's Unity files from templates/unity-game into the game (Assets/Art/Render/Shaders,
Assets/Editor/Tools/Render, and Assets/Art/Shaders/ForgeTreeWind.shader, which shares the pack's lighting), writing only
the files that differ, so a game made before the packs gets them and a new
game (which has them from the template) gets no write at all.
render prints one style's merged settings; families prints the render families and the guides in each.
The settings and every key: docs/art-styles/render-packs.md. Python standard library only.
"""
import argparse, json, os, random, re, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
STYLES = REPO / 'docs' / 'art-styles'
BIBLE = 'Docs/ArtStyle.md'
RENDER = 'Docs/RenderPack.json'
PACKS = REPO / 'templates' / 'render-packs'
TEMPLATE = REPO / 'templates' / 'unity-game'
PACK_FILES = ('Assets/Art/Render/Shaders', 'Assets/Editor/Tools/Render', 'Assets/Art/Shaders/ForgeTreeWind.shader')
FAMILIES = ('realistic', 'stylised', 'toon', 'ink', 'flat', 'retro', 'noir', 'painterly', 'neon', 'craft')
HEAD = re.compile(r'^# Art style (\d{3}):')
DROP = ('## Fits', '## Nearest styles')  # for choosing a style, of no use to the game that has one



def load():
    return json.loads((STYLES / 'styles.json').read_text(encoding='utf-8'))


def genres(styles):
    return sorted({g for s in styles for g in s['genres']})


def fitting(styles, wanted):
    known = genres(styles)
    bad = [g for g in wanted if g not in known]
    if bad:
        sys.exit(f'unknown genre {", ".join(bad)}; the genres are: {", ".join(known)}')
    return [s for s in styles if all(g in s['genres'] for g in wanted)]


def used(games):
    """{style id: number of games under `games` whose art bible names it}."""
    n = {}
    for bible in Path(games).glob(f'*/{BIBLE}'):
        with open(bible, encoding='utf-8') as f:
            m = HEAD.match(f.readline())
        if m:
            n[m[1]] = n.get(m[1], 0) + 1
    return n


def row(s):
    return (f'{s["id"]}  {s["name"]}  [{s["family"]}; renders {s.get("render_family", "-")}]  {", ".join(s["genres"])}  '
            f'({", ".join(s["moods"])})')


def cmd_list(a):
    for s in fitting(load(), a.genre):
        print(row(s))


def cmd_pick(a):
    pool = fitting(load(), a.genre)
    if not pool:
        sys.exit(f'no style fits all of: {", ".join(a.genre)}; pick with fewer genres')
    games = a.games
    if not games:
        games = os.environ.get('UNITY_FORGE_GAMES') or os.path.join(os.path.expanduser('~'), 'UnityGames')
    n = used(games) if os.path.isdir(games) else {}
    least = min(n.get(s['id'], 0) for s in pool)
    s = random.SystemRandom().choice([s for s in pool if n.get(s['id'], 0) == least])
    print(row(s))
    print(STYLES / f'{s["id"]}-{s["slug"]}.md')


def cmd_use(a):
    styles = {s['id']: s for s in load()}
    s = styles.get(a.id.zfill(3)) or sys.exit(f'no style {a.id}')
    game = Path(a.game)
    if not game.is_dir():
        sys.exit(f'no game repo at {game}')
    out, keep = [], True
    for line in (STYLES / f'{s["id"]}-{s["slug"]}.md').read_text(encoding='utf-8').splitlines():
        if line.startswith('# '):
            line = f'# Art style {s["id"]}: {s["name"]}'
        elif line.startswith('## '):
            keep = line.strip() not in DROP
        if keep:
            out.append(re.sub(r'`(\d{3})`', lambda m: f'"{styles[m[1]]["name"]}"' if m[1] in styles else m[0], line))
    bible = game / BIBLE
    bible.parent.mkdir(parents=True, exist_ok=True)
    with bible.open('w', encoding='utf-8', newline='\n') as f:  # Path.write_text has no newline= before Python 3.10
        f.write('\n'.join(out).rstrip() + '\n')
    print(bible)
    print(write_render(game, s), f'(render family {s.get("render_family")})')
    if not a.no_install:
        files, written = install(game)
        print(f'render pack files: {files} ({written} written); apply in Unity: python3 Scripts/forge.py step --method '
              f'{project_of(game)}.EditorTools.Render.RenderPackSetup.Apply')


# --- render packs (docs/art-styles/render-packs.md) ---------------------------------------------------------------------

# Every key of Docs/RenderPack.json with its default: the family file and the guide's "render" block override these.
DEFAULTS = {
    'surface': {
        'shader': 'forge', 'bands': 0, 'band_soft': 0.02, 'band_noise': 0, 'wrap': 0, 'shadow_color': '#ffffff',
        'shadow_floor': 0.2, 'ambient_mix': 1, 'spec': 0, 'spec_size': 0.3, 'rim': 0, 'rim_width': 0.3,
        'rim_color': '#ffffff', 'rim_hard': 0, 'facet': 0, 'unlit': 0, 'tri_tone': 0, 'mono': 0, 'key_colors': [],
        'snap': 0, 'affine': 0, 'noise': 0, 'noise_scale': 8, 'sheen': 0, 'edge_glow': 0, 'edge_glow_color': '#00e5ff',
        'emission_boost': 1, 'texture': 1, 'palette_snap': 0, 'smoothness': -1, 'normal_scale': -1, 'point_filter': False},
    'post': {
        'enabled': False, 'stage': 'after_post', 'pixel': 0, 'outline': 0, 'outline_color': '#000000',
        'outline_depth': 1, 'outline_normal': 1, 'outline_fade': 0, 'outline_mode': 'ink', 'wobble': 0, 'edges_only': 0,
        'posterise': 0, 'threshold': 0, 'threshold_level': 0.5, 'halftone': 0, 'halftone_pitch': 7,
        'halftone_color': '#111111', 'halftone_angle': 45, 'hatch': 0, 'hatch_pitch': 6, 'hatch_color': '#1a1a1a',
        'kuwahara': 0, 'strokes': 0, 'stroke_pitch': 12, 'stroke_length': 1.8, 'dots': 0, 'dots_pitch': 8,
        'dots_stretch': 1, 'dots_hue': 0, 'paper': 0, 'paper_color': '#f3ead7',
        'paper_scale': 1, 'edge_darken': 0, 'palette': 'off', 'palette_colors': [], 'dither': 0, 'scanlines': 0,
        'glyphs': 0, 'glyph_color': '#33ff33', 'tilt_shift': 0},
    'volume': {
        'tonemapping': 'Neutral', 'exposure': 0, 'contrast': 0, 'saturation': 0, 'hue_shift': 0,
        'color_filter': '#ffffff', 'temperature': 0, 'tint': 0, 'split_shadows': '#808080',
        'split_highlights': '#808080', 'split_balance': 0, 'bloom': 0, 'bloom_threshold': 1, 'bloom_scatter': 0.7,
        'bloom_tint': '#ffffff', 'vignette': 0, 'vignette_color': '#000000', 'vignette_smoothness': 0.4,
        'vignette_rounded': False, 'grain': 0, 'chromatic': 0, 'lens_distortion': 0, 'dof': 'off', 'dof_focus': 10,
        'dof_aperture': 5.6, 'dof_focal': 50, 'ssao': 0, 'hdr': True, 'msaa': 4, 'aa': 'none', 'render_scale': 1,
        'upscale': 'auto'},
    'lighting': {
        'sun_color': '#ffffff', 'sun_intensity': 1.2, 'sun_pitch': 45, 'sun_yaw': -35, 'fill': 0.6, 'fill_min': 0.9, 'shadows': 'soft',
        'shadow_strength': 1, 'ambient': 'trilight', 'ambient_sky': '#a9b8cc', 'ambient_equator': '#9a978c',
        'ambient_ground': '#4e463e', 'ambient_intensity': 1, 'fog': 0, 'fog_mode': 'exp2', 'fog_start': 10,
        'fog_end': 80, 'fog_color': '#b9c3c9', 'background': 'sky', 'background_color': '#202020'},
    'gates': {
        'palette_max': -1, 'palette_exact': -1, 'outline_min': -1, 'pixel': -1, 'bands': -1, 'two_value': -1,
        'grey_max': -1, 'look': [], 'flat_levels': -1, 'print_pitch': -1, 'dots_pitch': -1, 'grain_period': -1},
}
CHOICES = {
    ('surface', 'shader'): ('forge', 'urp-lit'), ('post', 'stage'): ('before_post', 'after_post'),
    ('post', 'outline_mode'): ('ink', 'invert'), ('post', 'palette'): ('off', 'nearest', 'ramp'),
    ('volume', 'tonemapping'): ('None', 'Neutral', 'ACES'), ('volume', 'dof'): ('off', 'gaussian', 'bokeh'),
    ('volume', 'aa'): ('none', 'fxaa', 'smaa', 'taa'), ('volume', 'upscale'): ('auto', 'point', 'linear'),
    ('volume', 'msaa'): (0, 1, 2, 4, 8), ('lighting', 'shadows'): ('soft', 'hard', 'none'),
    ('lighting', 'ambient'): ('flat', 'trilight', 'skybox'), ('lighting', 'fog_mode'): ('exp2', 'linear'),
    ('lighting', 'background'): ('sky', 'color'),
}
RANGES = {('surface', 'bands'): (0, 16), ('post', 'pixel'): (0, 1080), ('post', 'kuwahara'): (0, 8),
          ('post', 'stroke_length'): (1, 1.8), ('post', 'strokes'): (0, 1), ('post', 'dots_hue'): (0, 1),
          ('post', 'glyphs'): (0, 400), ('volume', 'render_scale'): (0.1, 2), ('lighting', 'fog'): (0, 1),
          ('lighting', 'fill'): (0, 2), ('lighting', 'fill_min'): (0, 3)}
# the largest mean palette distance (OKLab x100) the check allows, by family, when no palette snap is on
PALETTE_MAX = {'retro': 12, 'flat': 12, 'toon': 14, 'ink': 16, 'noir': 16, 'painterly': 18, 'stylised': 18,
               'craft': 20, 'neon': 24, 'realistic': 24}
HEX = re.compile(r'^#[0-9a-fA-F]{6}$')
LOOKS = ('flat', 'print', 'dots', 'painterly', 'noir', 'neon', 'grain', 'stylised', 'dof', 'tilt', 'differs')
# the check scene's capsule stands 6.5 m from a 38 degree camera: pixels per metre there at 1080 rows
PX_PER_M = 1080 / (2 * 6.5 * 0.3443)


def problems(block, where):
    """What is wrong with a render block (a family file or a guide's "render"): unknown keys, wrong types."""
    out = []
    for sec, vals in block.items():
        if sec not in DEFAULTS:
            out.append(f'{where}: unknown section {sec}')
            continue
        if not isinstance(vals, dict):
            out.append(f'{where}: {sec} is not an object')
            continue
        for k, v in vals.items():
            if k not in DEFAULTS[sec]:
                out.append(f'{where}: unknown key {sec}.{k}')
                continue
            d = DEFAULTS[sec][k]
            if (sec, k) in CHOICES and v not in CHOICES[(sec, k)]:
                out.append(f'{where}: {sec}.{k} = {v!r}, not one of {CHOICES[(sec, k)]}')
            elif isinstance(d, bool) and not isinstance(v, bool):
                out.append(f'{where}: {sec}.{k} must be true or false')
            elif isinstance(d, (int, float)) and not isinstance(d, bool) and (isinstance(v, bool) or not isinstance(v, (int, float))):
                out.append(f'{where}: {sec}.{k} must be a number')
            elif (sec, k) in RANGES and not RANGES[(sec, k)][0] <= v <= RANGES[(sec, k)][1]:
                out.append(f'{where}: {sec}.{k} = {v} is outside {RANGES[(sec, k)]}')
            elif isinstance(d, str) and d.startswith('#') and not (isinstance(v, str) and HEX.match(v)):
                out.append(f'{where}: {sec}.{k} must be a #rrggbb colour')
            elif (sec, k) == ('gates', 'look'):
                if not (isinstance(v, list) and all(x in LOOKS for x in v)):
                    out.append(f'{where}: gates.look must be a list of {LOOKS}')
            elif isinstance(d, list) and not (isinstance(v, list) and all(isinstance(x, str) and HEX.match(x) for x in v)):
                out.append(f'{where}: {sec}.{k} must be a list of #rrggbb colours')
    return out


def family_pack(name):
    path = PACKS / f'{name}.json'
    if not path.is_file():
        sys.exit(f'no render family {name} ({path})')
    return json.loads(path.read_text(encoding='utf-8'))


def compose(s):
    """The style's full render settings: defaults, then its family, then the guide's own block, then the gates."""
    fam = s.get('render_family') or sys.exit(f'style {s["id"]} has no render_family in styles.json')
    pack = family_pack(fam)
    bad = problems({k: v for k, v in pack.items() if k in DEFAULTS}, f'{fam}.json') + problems(s.get('render', {}), f'style {s["id"]}')
    if bad:
        sys.exit('\n'.join(bad))
    out = {'schema': 1, 'style': s['id'], 'name': s['name'], 'family': fam, 'palette': list(s.get('palette', []))}
    for sec, d in DEFAULTS.items():
        out[sec] = dict(d)
        out[sec].update(pack.get(sec, {}))
        out[sec].update(s.get('render', {}).get(sec, {}))
    out['gates'] = gates(out, s.get('render', {}).get('gates', {}))
    out['coverage'] = s.get('render_coverage', 'full')
    out['missing'] = list(s.get('render_missing', []))
    return out


def gates(r, given):
    """The check's limits, derived from the settings (docs/art-styles/render-packs.md, "gates"); the guide may set any."""
    u, p, v = r['surface'], r['post'], r['volume']
    on = p['enabled']
    snap = on and p['palette'] != 'off' and not p['glyphs']
    g = dict(DEFAULTS['gates'])
    g['palette_max'] = 4 if snap else PALETTE_MAX[r['family']] + (6 if v['bloom'] >= 0.5 else 0)   # bloom adds light
    if snap and p['stage'] == 'after_post':      # before post-processing, the grade still moves the snapped colours
        g['palette_exact'] = 0.97
    if on and (p['outline'] > 0 or p['edges_only'] > 0):
        g['outline_min'] = 0.35
    if on and p['pixel'] > 0:
        g['pixel'] = max(1, round(1080 / p['pixel']))
    noisy = on and any(p[k] for k in ('kuwahara', 'dots', 'halftone', 'hatch', 'paper', 'threshold', 'posterise', 'glyphs',
                                        'dither', 'edges_only', 'wobble', 'edge_darken', 'tilt_shift')) or snap
    # the bands gate needs a capsule lit by the sun across its terminator, in at most eight hard-edged flat steps
    if (u['shader'] == 'forge' and 2 <= u['bands'] <= 8 and u['band_soft'] < 0.1 and not u['facet'] and r['lighting']['sun_intensity'] > 0
            and not u['unlit'] and not u['tri_tone'] and not u['band_noise']
            and not u['noise'] and not noisy and not v['grain'] and v['dof'] == 'off' and v['bloom'] < 0.5):
        g['bands'] = int(round(u['bands']))
    if on and p['threshold'] > 0:
        g['two_value'] = 0.95
    if (u['mono'] > 0 or v['saturation'] <= -90) and not snap:      # a snapped palette may be tinted (1-bit olive)
        g['grey_max'] = 3
    g.update(look(r))
    g.update(given)
    return g


def look(r):
    """The family's look the check measures against the same scene drawn plain (URP Lit, no style pass, the default
    Volume), and its parameters: docs/art-styles/render-packs.md, "gates"."""
    fam, u, p, v = r['family'], r['surface'], r['post'], r['volume']
    on = p['enabled']
    forge = u['shader'] == 'forge'
    out, g = [], {}
    marks = on and (p['halftone'] > 0 or p['hatch'] > 0)
    brushy = u['noise'] >= 0.1 or (on and (p['paper'] >= 0.2 or p['edge_darken'] > 0 or p['wobble'] > 0 or p['kuwahara'] > 0
                                           or p['strokes'] > 0))
    if fam in ('toon', 'flat', 'ink'):
        if marks:
            out.append('print')
            g['print_pitch'] = p['halftone_pitch'] if p['halftone'] > 0 else p['hatch_pitch']
        elif on and p['dots'] > 0:
            out.append('dots')
        elif fam == 'ink' and brushy:
            out.append('painterly')
        elif on and p['edges_only'] > 0 or v['grain'] >= 0.3:       # strong film grain: no tone is flat any more
            out.append('differs')
        else:
            out.append('flat')
            # levels per form: hard steps only, and no vignette, bloom or grain moving the tones across a form
            if (forge and not u['facet'] and u['noise'] < 0.1 and v['vignette'] < 0.2 and v['bloom'] < 0.5 and not v['grain']
                    and not (on and (p['paper'] or p['wobble']))):
                if u['unlit'] >= 1:
                    g['flat_levels'] = 2
                elif u['tri_tone']:
                    g['flat_levels'] = 4
                elif 2 <= u['bands'] <= 8 and u['band_soft'] <= 0.1 and not u['band_noise']:
                    g['flat_levels'] = int(round(u['bands'])) + (1 if u['spec'] > 0 or u['rim'] > 0 else 0) + 1
    elif fam == 'painterly':
        out.append('painterly')
    elif fam in ('noir', 'neon', 'stylised'):
        out.append(fam)
    elif fam == 'retro':
        out.append('differs')
    if on and p['dots'] > 0 and 'dots' not in out:
        out.append('dots')
    if 'dots' in out:
        g['dots_pitch'] = p['dots_pitch']
    if fam == 'craft' and forge and u['noise'] > 0:
        out.append('grain')
        g['grain_period'] = round(PX_PER_M / max(u['noise_scale'], 1), 1)
    # depth of field that blurs the far horizon of the check scene: Gaussian, or Bokeh at f/4 or wider
    if fam in ('craft', 'realistic') and v['dof_focus'] <= 30 and (v['dof'] == 'gaussian' or v['dof'] == 'bokeh' and v['dof_aperture'] <= 4):
        out.append('dof')
    if fam in ('craft', 'realistic') and on and p['tilt_shift'] > 0:
        out.append('tilt')
    g['look'] = out
    return g


def project_of(game):
    tools = sorted((game / 'Assets' / 'Editor' / 'Tools').glob('*.EditorTools.asmdef'))
    if not tools:
        sys.exit(f'no Assets/Editor/Tools/<Project>.EditorTools.asmdef in {game}: not a unity-forge game')
    return tools[0].name[:-len('.EditorTools.asmdef')]


def install(game):
    """The pack's Unity files from the template into the game, __PROJECT__ replaced; only files that differ are written.
    Returns (files, written)."""
    project = project_of(game)
    files = written = 0
    for rel in PACK_FILES:
        src = TEMPLATE / rel
        for f in [src, src.with_name(src.name + '.meta')] if src.is_file() else sorted(src.rglob('*')):
            if not f.is_file() or f.name == '.DS_Store':
                continue
            out = game / f.relative_to(TEMPLATE).as_posix().replace('__PROJECT__', project)
            data = f.read_bytes().decode('utf-8').replace('__PROJECT__', project).replace('\r\n', '\n').encode('utf-8')
            files += 1
            if out.is_file() and out.read_bytes() == data:
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            written += 1
    return files, written


def write_render(game, s):
    path = game / RENDER
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(compose(s), indent=1) + '\n')
    return path


def cmd_pack(a):
    game = Path(a.game)
    if not game.is_dir():
        sys.exit(f'no game repo at {game}')
    files, written = install(game)
    print(f'render pack files: {files} in {", ".join(PACK_FILES)} ({written} written)')


def cmd_render(a):
    styles = {s['id']: s for s in load()}
    s = styles.get(a.id.zfill(3)) or sys.exit(f'no style {a.id}')
    print(json.dumps(compose(s), indent=1))


def cmd_families(a):
    styles = load()
    for fam in FAMILIES:
        pack = family_pack(fam)
        ids = [s['id'] for s in styles if s.get('render_family') == fam]
        print(f'{fam:10} {len(ids):3}  {pack.get("title", "")}: {" ".join(ids)}')
    none = [s['id'] for s in styles if s.get('render_family') not in FAMILIES]
    if none:
        print(f'no family: {" ".join(none)}')
    bad = []
    for s in styles:
        bad += problems(s.get('render', {}), f'style {s["id"]}')
    for fam in FAMILIES:
        bad += problems({k: v for k, v in family_pack(fam).items() if k in DEFAULTS}, f'{fam}.json')
    if bad:
        sys.exit('\n'.join(bad))


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    for name, fn in (('list', cmd_list), ('pick', cmd_pick)):
        c = sub.add_parser(name)
        c.add_argument('--genre', action='append', default=[], help='a genre the style must fit (repeatable)')
        c.set_defaults(fn=fn)
    c.add_argument('--games', help='the folder of game repos whose styles count as used (default $UNITY_FORGE_GAMES, else ~/UnityGames)')
    c = sub.add_parser('use')
    c.add_argument('id')
    c.add_argument('game')
    c.add_argument('--no-install', action='store_true', help='write Docs/ only, no Unity files (while an editor has the project)')
    c.set_defaults(fn=cmd_use)
    c = sub.add_parser('pack')
    c.add_argument('game')
    c.set_defaults(fn=cmd_pack)
    c = sub.add_parser('render')
    c.add_argument('id')
    c.set_defaults(fn=cmd_render)
    c = sub.add_parser('families')
    c.set_defaults(fn=cmd_families)
    a = p.parse_args()
    a.fn(a)


if __name__ == '__main__':
    main()
