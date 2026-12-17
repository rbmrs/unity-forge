# __TITLE__

__DESCRIPTION__

## Play

- Engine: Unity __UNITY_VERSION__ (Unity 6), Universal Render Pipeline.
- Build: `python3 Scripts/forge.py build`, then open `Build/macOS/__PROJECT__.app`.
  Windows: `python Scripts/forge.py build`, then run `Build/Windows/__PROJECT__.exe`.
- Controls: _fill in_.

## Scenarios

Start any scenario directly with `python3 Scripts/forge.py play --render --scenario <n>` (or the player with
`-scenario <n>`).

| # | Name | Start state | Win / lose |
|---|---|---|---|
| 1 | _fill in_ | | |

## Project layout

| Path | What |
|---|---|
| `Assets/Scripts/` | gameplay C#, with `Scenarios.cs` (scenario n's scene and name) |
| `Assets/Editor/Steps/` | editor steps that build the content from code |
| `Assets/Editor/Tools/` | first-open setup, player build, scene screenshots |
| `Docs/Design.md` | design doc: feel intent, systems, scenarios, art and audio direction |
| `Docs/ArtStyle.md` | the art style guide the game follows |
| `Scripts/forge.py` | headless Unity: setup, compile, steps, tests, build, play, screenshots (`--help` lists them) |
| `assets.manifest.json`, `Docs/ThirdPartyNotices.md` | third-party assets: source, licence, files, changes |
