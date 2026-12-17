# __TITLE__

__DESCRIPTION__

## Play

- Engine: Unity __UNITY_VERSION__ (Unity 6), Universal Render Pipeline. An Android phone game (arm64), held in
  __ORIENTATION__ and played by touch.
- On the computer: `python3 Scripts/forge.py build`, then open `Build/macOS/__PROJECT__.app` (Windows:
  `python Scripts/forge.py build`, then `Build/Windows/__PROJECT__.exe`): a window of the phone's size,
  __PHONE_WIDTH__x__PHONE_HEIGHT__; the mouse is the finger.
- On a phone: `python3 Scripts/forge.py apk`, then install `Build/Android/__PROJECT__.apk` (Android 8.0 or later;
  needs the editor's Android Build Support module).
- Controls (touch): _fill in_.

## Scenarios

Start any scenario directly with `python3 Scripts/forge.py play --render --scenario <n>` (or the player with
`-scenario <n>`).

| # | Name | Start state | Win / lose |
|---|---|---|---|
| 1 | _fill in_ | | |

## Project layout

| Path | What |
|---|---|
| `Assets/Scripts/` | gameplay C#, with `Scenarios.cs` (scenario list) and `Phone.cs` (the phone's window size) |
| `Assets/Editor/Steps/` | editor steps that build the content from code |
| `Assets/Editor/Tools/` | first-open setup (with the mobile setup), desktop and Android builds, scene screenshots |
| `Docs/Design.md` | design doc: feel intent, systems, scenarios, art and audio direction |
| `Docs/ArtStyle.md` | the art style guide the game follows |
| `Platform.json` | what the game is made for: an Android phone, held in __ORIENTATION__ |
| `Scripts/forge.py` | headless Unity: setup, compile, steps, tests, build, apk, play, screenshots (`--help` lists them) |
| `assets.manifest.json`, `Docs/ThirdPartyNotices.md` | third-party assets: source, licence, files, changes |
