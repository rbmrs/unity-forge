# unity-forge

A lean kit for making Unity games with Claude Code, on macOS first and Windows too: a clean project template, one
Python command line for setup, new games and headless Unity runs, 100 art style guides, a Freesound sound picker, and
skills that teach the agent how to build a game that looks and feels finished.

Every command below is the macOS form. On Windows, write `python` (or `py`) where it says `python3`; everything else
is the same.

## Setup (once per machine)

macOS has Python 3 and Git already (`python3`, `git`; the first `git` may ask to install the command line tools).
Windows needs both before the first command:

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Git.Git
```

Then, in a new terminal:

```sh
git clone https://github.com/rbmrs/unity-forge ~/dev/unity-forge
python3 ~/dev/unity-forge/tools/forge.py machine-setup
```

It checks Git, Git LFS, GitHub CLI, Unity Hub and ffmpeg and installs what is missing (Homebrew on macOS, winget on
Windows; it asks first, `--skip-install` only lists them). It installs the skills as the `unity-forge` Claude Code
plugin (`rbmrs` marketplace; it asks first), creates the games folder (`~/UnityGames`, or `--games <dir>`), and reports the Unity editors and Blender it finds. Then do
its TODO list: sign in to Unity Hub and add a licence, install Unity 6 (newest LTS recommended) with the build
support for your desktop (macOS: Mac Build Support is built in; Windows: Windows Build Support (IL2CPP)),
`gh auth login`.

Only the skills, on any machine with Claude Code:

```
/plugin marketplace add rbmrs/unity-forge
/plugin install unity-forge@rbmrs
```

## Unity version

Any Unity 6 (6000.x) works; the newest LTS is recommended. `python3 ~/dev/unity-forge/tools/forge.py editors` lists
the installed editors and the newest LTS. A new game takes the newest installed LTS, else the newest installed
Unity 6; `--unity <version>` picks any installed Unity 6.
After that the game's `ProjectSettings/ProjectVersion.txt` decides which editor runs it.

## Make a game

```sh
cd ~/UnityGames
claude
> Let's make a game: <your idea>
```

The agent reads the `forge-game` skill, agrees the game with you, then runs:

```sh
python3 ~/dev/unity-forge/tools/forge.py new-game --slug my-game --title "My Game" --description "..."
# Android phone game: add --platform mobile --orientation landscape|portrait
# no GitHub repo: add --no-remote
```

Or, for a desktop game, the **tracer**: one timed command from an empty folder to a playable first build (the real
character, an environment kit in the game's art style, a start-to-win-or-loss loop, sound on the main actions, UI in
the style's own font), every check run, the times in `Docs/Timing.md`:

```sh
python3 ~/dev/unity-forge/tools/forge.py tracer --slug my-game --genre third-person --style 030 --ground acg:Concrete048
python3 ~/dev/unity-forge/tools/forge.py tracer --resume my-game     # after a failed step: the rest, and every check
```

A preflight checks the tools, the sites, the font and the repo name first. It runs new-game itself, then the art
style, the character, a Blender-built kit and Poly Haven props picked by the style, the style's font from
google/fonts, sounds, the tracer starters and scene, the PlayMode tests, a shot, a development build with two
scripted plays, and the release build. Blender, font and Freesound work runs beside the Unity runs. The private GitHub
repo is created and pushed at the end, only when every check passed (`--no-remote`: never). See forge-game, "Tracer
build".
A tracer game applies its art style's render pack (shading, outlines, post, lighting) and checks it against the guide.

That creates `~/UnityGames/my-game` (URP, Input System, Cinemachine, TextMeshPro, LFS, private GitHub repo, pushed).
Inside a game, `python3 Scripts/forge.py <command>` runs Unity headless:

| Command | Does |
|---|---|
| `setup` | first open: packages, URP, settings |
| `compile` | import and compile |
| `step --method Ns.Class.Method` | run an editor step that builds content |
| `test` | Unity Test Framework |
| `build` | this machine's player: `Build/macOS/<Game>.app` (Windows: `Build/Windows/<Game>.exe`) |
| `apk` | Android APK (mobile games) |
| `play --scenario n --render` | run the player, straight into scenario n |
| `shot` | render scenes to `Logs/shots/*.png` |

Flags also take the old PowerShell spelling (`-Scene`, `-NoQuit`, `-Render` ...).

## What is here

```
tools/forge.py               the command line: machine-setup, editors, blender, new-game, tracer, and each game's
                             Scripts/forge.py (new-game copies it there)
.claude-plugin/plugin.json   plugin manifest (bump the version on every skill change)
templates/unity-game/        project skeleton: editor tools, .gitattributes (LFS), .gitignore
templates/unity-game-mobile/ laid over it for an Android phone game
templates/unity-game-tracer/ the tracer starters forge.py tracer copies in: motor, input, camera, game-state loop with
                             pause, targets, autopilot, cue bank, HUD (Assets/Scripts/Tracer/), the scene step with its
                             layouts (Assets/Editor/Steps/TracerScene.cs), the PlayMode smoke test, the kit script
skills/forge-game            how to build a game: design doc, art style, editor steps, feel, playtests, commits
skills/forge-sound           finding, measuring and wiring sound effects
skills/forge-models          environment models: download or build in Blender, restyle, gates, import;
                             moving parts (doors, chests, vehicles, buildings with doors) and trees with wind
skills/forge-characters      playable characters: animation slots per genre, CC0 packs, Humanoid import, Animator, checks;
                             standard set (8-way, crouch, turns, upper-body combo, reactions), override controllers
skills/forge-cinematics      cutscenes (BEATS.json -> Timeline), captures, store/Steam/vertical/GIF/stills, gates,
                             Blender hero shots and key art, the trailer edit
skills/forge-mobile          Android phone games: rendering budgets, touch, APK
tools/art-style.py           pick / adopt one of 100 art styles (docs/art-styles/)
tools/sfx.py                 Freesound search, download, measure, credit (no API key)
tools/tracer.py              the tracer build behind forge.py tracer (lanes, staging, preflight, resume, Timing.md)
tools/characters.py          characters: sets, seed, get, adopt, add, build, gate-unity, override, adapt, measure, gate, sheet, check
                             (`characters.py seed mcof "<zip>"`: modelled fantasy outfits for dressed characters)
tools/models.py              models: style, search, get, build, restyle, import, measure, gate, sheet, parts, adopt
tools/cine_beats.py          cinematics: BEATS.json check, STORYBOARD.md, the rows CineBuilder reads (new-game copies it)
tools/cine_gates.py          cinematics: jitter, framing, feet, clipping and output-spec gates on a frame log (copied too)
tools/blender/               Blender-side scripts (run in blender -b): char_*.py for clips, model_*.py for models,
                             cine_*.py for hero shots
```

Environment: `UNITY_FORGE_GAMES` (games folder), `UNITY_FORGE_CACHE` (download cache, default `~/.cache/unity-forge`), `UNITY_HUB_EDITORS` (more editor folders, besides Unity Hub's own and
its secondary install path), `UNITY_EDITOR` (one editor binary, e.g.
`/Applications/Unity/Hub/Editor/6000.3.31f1/Unity.app/Contents/MacOS/Unity`), `BLENDER` (the Blender binary).
