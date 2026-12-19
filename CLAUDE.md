# unity-forge

This repo is the kit, not a game. Games are created elsewhere (`$UNITY_FORGE_GAMES`, else `~/UnityGames`).

- The repo is both the `unity-forge` plugin and its own `rbmrs` marketplace (`.claude-plugin/marketplace.json`,
  source `./`). Skills live in `skills/` and
  reach bundled files through `${CLAUDE_PLUGIN_ROOT}`. After editing anything the plugin ships, bump the version in
  `.claude-plugin/plugin.json` and push; installs pick it up with `/plugin marketplace update rbmrs`.
- **One command line, `tools/forge.py`,** for macOS first and Windows second (Linux where it costs nothing): machine
  setup, editors, Blender, new games, and the headless Unity runs. new-game copies it unchanged into each game as
  `Scripts/forge.py`; there it finds its game from its own folder, the project name from
  `Assets/Editor/Tools/<Project>.EditorTools.asmdef`, and a mobile game from `Platform.json`. No shell scripts.
- Python 3.9 compatible (macOS's system Python) and standard library only: no `match`, no `X | Y` types, no
  `Path.write_text(newline=)`. Docs show `python3`; on Windows it is `python`. Exception: `tools/blender/*.py` run in
  Blender's own Python (numpy allowed); only `tools/blender/rigmap.py` keeps the 3.9 standard-library rule.
- `tools/models.py` (stdlib) drives `tools/blender/model_*.py` in `blender -b`; the budget table lives in both
  `models.py` (BUDGETS) and `model_kit.py`: change both.
- `tools/blender/model_sets.py` builds the setting kits (signature sets) the tracer's kit script uses.
- `tools/blender/char_dress.py` dresses a character's body in its outfit (garments, the seeded `mcof` modelled parts).
- Test games are silent: `m_DisableAudio: 1` in `ProjectSettings/AudioManager.asset`, and the PlayMode tests mute the
  AudioListener.
- `tools/blender/char_lite.py` builds a mobile game's lighter body (fingers merged, decimated to the budget).
- `tools/blender/char_adapt.py` builds clips a pack lacks; the recipes for the default pack live in `tools/characters.py`
  (`PACKS['ual1']['build']`), built files are cached in `<cache>/characters/<key>-built/`.
- The template's `Assets/Scripts/Parts/` and `Assets/Tests/PlayMode/Parts/` have their own asmdef; the template manifest
  lists `com.unity.modules.vehicles` (WheelCollider). `Assets/Art/Shaders/ForgeTreeWind.shader` is the tree wind shader.
- The template's `Assets/Editor/Tools/Characters/`, `Assets/Scripts/Characters/` and
  `Assets/Tests/PlayMode/Characters/` each have their own asmdef.
- The template's `Assets/Scripts/Decals/` (ForgeDecals: blood decals with safe defaults), `Assets/Editor/Tools/Decals/`
  (DecalSetup, DecalCheck: the flicker and z-fighting check the tracer runs as `check-flicker`) and
  `Assets/Tests/PlayMode/Decals/` each have their own asmdef, all under `HAS_URP`.
- The template's `Assets/Scripts/Cinematics/` (forge-cinematics: CinePlayer, FrameLog, CineShots, CineTarget, and the
  BEATS.json cutscene runtime CineCutscene, CineRig, the CineRig/CineActor tracks, ICineActor) has its own asmdef
  (Cinemachine, Timeline; both pinned in the template manifest); `Assets/Editor/Tools/Cinematics/` (CineBuilder) has
  its own editor asmdef. Timeline clip and track classes are ScriptableObjects: one class per file, named as the file.
  `forge.py cine` reads the player's frame log with `tools/cine_gates.py`, `forge.py cine-build` checks BEATS.json with
  `tools/cine_beats.py`: new-game copies both into `Scripts/` beside `forge.py`, so keep them standalone (stdlib).
- `skills/forge-cinematics/` documents `cine-build`, `cine` and `cine --blender`: when a flag, gate limit, preset or
  sheet field changes in `forge.py`, `cine_beats.py`, `cine_gates.py` or `tools/blender/cine_*.py`, change its references
  too. A game's `Scripts/` has no `blender/`, so the skill runs `--blender` from the kit's `forge.py` with `--game`.
- `forge.py cine <name> --blender` is the hero-shot path: `tools/blender/cine_shot.py` (with `cine_motion.py`,
  `cine_camera.py`, vendored from the blender-animator skill onto `rigmap.py`) renders `Cinematics/<name>/HERO.json`
  and writes the same frame log as Unity, so `cine_gates.py` gates both. `cine_common.py` is stdlib (tests import it).
- `templates/unity-game/` is copied by new-game with `__PROJECT__`, `__SLUG__`, `__TITLE__`, `__DESCRIPTION__`,
  `__UNITY_VERSION__` replaced (mobile adds `__ORIENTATION__`, `__PORTRAIT__`, `__PHONE_WIDTH__`, `__PHONE_HEIGHT__`,
  `__ANDROID_NAME__`).
- Unity version: any Unity 6 (6000.x), newest LTS recommended, never required. A new game takes the newest installed
  LTS, else the newest installed Unity 6 (or `--unity`); then the game's `ProjectSettings/ProjectVersion.txt` decides.
- `forge.py tracer` runs `tools/tracer.py` (imported lazily; kit side only, so a game's `Scripts/forge.py` refuses it). It
  drives `art-style.py`, `models.py`, `characters.py` and `sfx.py` as subprocesses in three lanes (unity, art/blender,
  sound). The non-Unity lanes write into staging folders under `<game>/Logs/tracer/stage-*` (kept for `--resume`) and
  the good ones merge before the one model import, so nothing writes into `Assets/` or the manifest while the editor
  has the project. Step ids in `Docs/Timing.md` drive `--resume`; its last lines hold the run's args. new-game runs
  with `--no-remote`; the repo is made at the end. It copies `templates/unity-game-tracer/Assets/` after the first open
  (the starters reference package assemblies) and writes `Art/Scripts/tracer_kit.py` from the template with SPEC
  lines replaced: keep `'surface': None`, `'shape': 'drum'`, `'shape': 'beacon'` and `'platform': None` as written.
- The tracer starters stay off `FindObjectsByType` with a sort mode (deprecated in 6000.5, the only overload before
  it): `TracerTarget.All` is their registry.
