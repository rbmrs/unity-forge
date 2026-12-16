# __TITLE__

__DESCRIPTION__

## Play

- Engine: Unity __UNITY_VERSION__ (Unity 6.3 LTS), Universal Render Pipeline.
- Build: `powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 build`, then run `Build/Windows/__PROJECT__.exe`.
- Controls: _fill in_.

## Scenarios

Start any scenario directly with `__PROJECT__.exe -scenario <n>`.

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
| `Scripts/unity.ps1` | headless Unity: setup, compile, steps, tests, build, play, screenshots |
| `assets.manifest.json`, `Docs/ThirdPartyNotices.md` | third-party assets: source, licence, files, changes |
