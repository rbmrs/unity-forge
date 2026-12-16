# unity-forge

A lean kit for making Unity games with Claude Code on Windows, macOS or Linux: a clean project template, one-line headless
Unity commands, 100 art style guides, a Freesound sound picker, and skills that teach the agent how to build a game
that looks and feels finished.

## Setup (once per PC)

```powershell
git clone https://github.com/rbmrs/unity-forge.git C:\dev\unity-forge
powershell -ExecutionPolicy Bypass -File C:\dev\unity-forge\setup.ps1
```

It installs Git, Git LFS, GitHub CLI, Python, Unity Hub and ffmpeg (winget, asks first), installs the skills as the
`unity-forge` Claude Code plugin (`rbmrs` marketplace), creates the games folder (`%USERPROFILE%\UnityGames`)
Then do its TODO list: sign in to Unity Hub and add a licence, install the newest 6000.3 LTS
editor with Windows Build Support (IL2CPP), `gh auth login`.

Only the skills, on any PC with Claude Code:

```
/plugin marketplace add rbmrs/unity-forge
/plugin install unity-forge@rbmrs
```

## macOS / Linux

No PowerShell needed: `templates/new-game.sh` and each game's `Scripts/unity.sh` run from zsh or bash. Needs git,
git-lfs, gh, python3 and Unity Hub (`brew install git-lfs gh`). The editor defaults to the newest installed LTS;
the agent asks which one to pin first.

```sh
~/dev/unity-forge/templates/new-game.sh --slug my-game --title "My Game" --description "..." --unity-version 6000.7.0f1
```

## Make a game

```powershell
cd $env:USERPROFILE\UnityGames
claude
> Let's make a game: <your idea>
```

The agent reads the `forge-game` skill, agrees the game with you, then runs:

```powershell
powershell -ExecutionPolicy Bypass -File C:\dev\unity-forge\templates\new-game.ps1 -Slug my-game -Title "My Game" -Description "..."
# Android phone game: add -Platform mobile -Orientation landscape|portrait
```

That creates `UnityGames\my-game` (URP, Input System, Cinemachine, TextMeshPro, LFS, private GitHub repo, pushed).
Inside a game, `Scripts/unity.ps1` runs Unity headless:

| Command | Does |
|---|---|
| `setup` | first open: packages, URP, settings |
| `compile` | import and compile |
| `step -Method Ns.Class.Method` | run an editor step that builds content |
| `test` | Unity Test Framework |
| `build` | Windows player in `Build/Windows/` |
| `apk` | Android APK (mobile games) |
| `play -Scenario n -Render` | run the player, straight into scenario n |
| `shot` | render scenes to `Logs/shots/*.png` |

## What is here

```
setup.ps1                  PC setup: toolchain, plugin, games folder
.claude-plugin/plugin.json plugin manifest (bump the version on every skill change)
templates/new-game.ps1     creates a game from templates/unity-game (+ unity-game-mobile for phones)
templates/unity-game/      project skeleton: editor tools, Scripts/unity.ps1, .gitattributes (LFS), .gitignore
skills/forge-game          how to build a game: design doc, art style, editor steps, feel, playtests, commits
skills/forge-sound         finding, measuring and wiring sound effects
skills/forge-mobile        Android phone games: rendering budgets, touch, APK
tools/art-style.py         pick / adopt one of 100 art styles (docs/art-styles/)
tools/sfx.py               Freesound search, download, measure, credit (no API key)
```

Environment: `UNITY_FORGE_GAMES` (games folder), `UNITY_HUB_EDITORS` (editors folder, default
`C:\Program Files\Unity\Hub\Editor`), `UNITY_EDITOR` (a specific Unity.exe).
