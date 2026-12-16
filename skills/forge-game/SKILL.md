---
name: forge-game
description: 'How to build a Unity game with unity-forge (macOS, Linux or Windows; the person''s default terminal and an agreed LTS editor): creating the project, the design doc, art style, editor steps, headless builds and plays, art, UI, camera, gameplay depth, playtest rounds with the person, and commit discipline. Use at the start of every Unity game session and whenever deciding about art, UI, story, feel, editor work or commits. Mobile games add forge-mobile; every sound goes through forge-sound.'
---

# Build a game (Unity)

You build one small but premium-looking Unity game with the person. `<forge>` = `${CLAUDE_PLUGIN_ROOT}`, the
installed unity-forge plugin (the folder holding `templates/` and `tools/`); quote it if it has spaces. Games live in
`$UNITY_FORGE_GAMES`, else `~/UnityGames` (Windows: `%USERPROFILE%\UnityGames`).
Use **forge-sound** for every sound and **forge-mobile** for an Android phone game (its root has `Platform.json`).

## Start

1. **Agree the game first.** Propose the core loop and the further systems ("Gameplay depth") in plain words, with two
   or three real alternatives where the choice is open, and ask what the person wants to play. Agree desktop or
   mobile (and the orientation) before the project exists.
2. **Agree the terminal and the editor** before the project exists.
   - **Terminal:** use the person's default terminal (`$SHELL` on macOS/Linux, PowerShell on Windows). Name the one
     you found and ask whether to continue on it. zsh or bash use the `.sh` scripts; PowerShell uses the `.ps1` ones.
   - **Unity version:** list the installed editors (Unity Hub's editors folder) and the LTS releases
     (`https://services.api.unity.com/unity/editor/release/v1/releases?stream=LTS&limit=5&order=RELEASE_DATE_DESC`).
     Suggest the newest installed LTS. With no LTS installed, suggest installing the latest LTS. When a newer
     non-LTS editor is installed, still suggest the latest LTS and offer the installed one as the other choice. The
     person chooses; pass it as `--unity-version` / `-UnityVersion`.
3. **Create the project:**
   - zsh / bash: `<forge>/templates/new-game.sh --slug <slug> --title "<Title>" --description "<one line>" --unity-version <v>`
     (add `--platform mobile --orientation landscape|portrait` for a phone game)
   - PowerShell: `powershell -ExecutionPolicy Bypass -File <forge>\templates\new-game.ps1 -Slug <slug> -Title "<Title>" -Description "<one line>" -UnityVersion <v>`
     (add `-Platform mobile -Orientation landscape|portrait`)

   It writes the skeleton (Unity version pin,
   Force Text, visible `.meta` files, LFS for every binary type), commits, runs the first editor open (URP, Input
   System, Cinemachine, TextMeshPro, player settings), commits again and creates a private GitHub repo, pushed. If it
   stops because no LTS editor is installed, tell the person to install the agreed one through Unity Hub with the
   build support module for their desktop OS (Mac Build Support, or Windows Build Support (IL2CPP)). If the first
   open fails (licence, network), fix that and run `Scripts/unity.sh setup` (or `unity.ps1 setup`), then commit.
4. **Write `Docs/Design.md`** before building. Open with a **feel intent** of 3-5 sentences: the genre, two or three
   reference games, and what a player should feel moment to moment (weighty, floaty, tense, calm). Then: systems,
   classes, ScriptableObjects, scenes, scenarios 1..n (start state, win/lose), art and audio direction, an acceptance
   checklist, and a status section you keep current.
5. **Choose the art style** ("Art style" below), then add a short **style plan** to the design doc: palette,
   lighting, type, camera, and the feedback each event gives. Check it against the tells of a generic game: a capsule
   or primitive player, flat default lighting and sky, an event with no feedback, the default UI font, empty levels,
   one sound for every event, a camera that ignores the action. Spend boldness in one place: one thing a player
   remembers.

## Running Unity

Everything runs headless through the game's own runner, from the project folder: `Scripts/unity.sh` (zsh / bash,
flags `--method`, `--render`, ...; the PowerShell spelling `-Method` works too) or `Scripts/unity.ps1` (PowerShell).
The table uses the `.sh` form:

| Command | Does |
|---|---|
| `unity.sh compile` | open, import, compile, quit; read `error CS` lines first |
| `unity.sh step --method <Ns.Class.Method> [--render] [--no-quit]` | run one editor step |
| `unity.sh test [--platform EditMode\|PlayMode] [--filter x]` | Unity Test Framework |
| `unity.sh build [--development] [--backend mono\|il2cpp] [--target mac\|windows\|linux]` | player for this machine in `Build/macOS/` (`.app`), `Build/Linux/`; `.ps1`: Windows x64 in `Build/Windows/` |
| `unity.sh play [--scenario n] [--render] [--seconds 60]` | run the built player; exit 124 = the timeout, not a crash |
| `unity.sh shot [--scene Assets/Scenes/X.unity]` | render scenes from their main camera to `Logs/shots/*.png` |
| `unity.sh apk` | Android APK (mobile games) |

Prefix each with `Scripts/` (PowerShell: `powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 <mode> -Flag`). Look at the PNGs from `shot` (and from in-play
captures, below) before calling a look done.

- **One Unity process per project.** Unity locks the project. A batchmode run fails while the GUI editor has it open:
  ask the person to close it, or wait.
- **Licence:** the editor needs an activated licence (Unity Hub) even in batchmode, or every run exits with a licence
  error. IL2CPP builds need the IL2CPP module and a native toolchain (Windows: Visual Studio 2022's C++ workload; macOS:
  Xcode); `--backend mono` needs neither.
- `-nographics` (every run without `-Render`) cannot render: no screenshots, no shader warm-up, no lightmap bake (a
  bake there "succeeds" with garbage). Use `-Render` for those.
- `-runTests` never with `-quit`. A run with compile errors aborts before your method runs.
- The first player build changes tracked URP and project settings files: expected, commit them.
- Keep the games folder path short: Unity fails past 260 characters under `Library/PackageCache/`.
- A player can take 15-20 s to load its first scene: give `-Seconds` room.
- **In-play captures:** give the game a flag (e.g. `-shots`) that saves frames as JPG with
  `ScreenCapture.CaptureScreenshotAsTexture` after `WaitForEndOfFrame`, then `EncodeToJPG`, under its working folder
  (`Build/<OS>/`, which the next build deletes: copy keepers to `Docs/screenshots/`). A macOS player's working folder
  is inside its `.app`: write to `Path.Combine(Application.dataPath, "..", "..")` there. Run it with
  `unity.sh play --render --scenario n --extra "-shots"`.

## Engine and code

- **The agreed Unity version** pinned in `ProjectSettings/ProjectVersion.txt`; never upgrade without the person. **URP**, Linear
  colour, **Input System** only, **Cinemachine 3**.
- **C# gameplay** in `Assets/Scripts/` with its own assembly definition (test assemblies cannot reference
  Assembly-CSharp). ScriptableObjects for tuning data, prefabs for anything placed more than once.
- **Content through editor steps.** Scenes, prefabs, materials and imports are built by committed C# editor steps in
  `Assets/Editor/Steps/`, run with `unity.sh step` / `unity.ps1 step`. Never hand-edit the YAML of scenes, prefabs, materials or
  `.asset` files: one wrong `fileID` or GUID silently breaks references. Use `EditorSceneManager`, `PrefabUtility`,
  `AssetDatabase`, `SerializedObject` for private fields. Relative paths only (`"Assets/..."`).
- **Scenarios:** fill in `Assets/Scripts/Scenarios.cs`. `-scenario <n>` jumps straight into scenario n's start state
  (past menus), so any situation can be tested in a short play. A boss phase, an ending or anything that takes more
  than a minute to reach gets a scenario. Add scenarios early.
- Every action is reachable by input (hotkeys for what is otherwise UI-only). Read all input through the Input System.
- **Screen shape:** a desktop game is **16:9**; a phone game is portrait or landscape at its phone's shape
  (`Platform.json`). The template's `AspectLock` (Assets/Scripts) letterboxes every camera to that shape on any window
  or display, with black bars. Build all UI under an `AspectFrame` child of each Screen Space - Overlay canvas, with a
  CanvasScaler on ScaleWithScreenSize, reference 1920x1080 (phone: its size) and screenMatchMode **Expand** (Shrink
  scales the UI too large on other shapes). The settings menu lists 16:9 resolutions only. Check another shape with
  in-play shots in a non-16:9 window: give the shots flag a size option that calls `Screen.SetResolution` (command-line
  `-screen-width` loses to the saved window size).

**Unity gotchas that cost hours:**
- `new Color(255, 0, 0)` is a blinding HDR value, not red: `Color` takes 0..1 floats; use `Color32` for bytes.
- A Humanoid clip needs a Humanoid avatar on the model; a Generic clip the same skeleton. Otherwise T-pose or
  crumpling: check `ModelImporter.animationType` and the avatar before blaming the controller.
- Built-in pipeline materials from a store pack render magenta under URP (and invisible in release builds): convert
  them (Render Pipeline Converter, or a step that swaps to `Universal Render Pipeline/Lit` and maps the textures).
  Check every material of a pack after import.
- `EditorSceneManager.OpenScene` / `NewScene` in Single mode unloads assets loaded before it: an asset assigned
  afterwards through `SerializedObject` saves as `{fileID: 0}` with no warning. Open the scene first, then load what
  you assign, and read each reference back before saving.
- `AssetDatabase.ImportPackage` imports nothing inside the calling method. Run that step with `-NoQuit`, subscribe to
  `importPackageCompleted` / `importPackageFailed`, and call `EditorApplication.Exit` from there (pattern:
  `ProjectSetup.ImportTextEssentials`).
- `EditorSceneManager.SaveScene` makes no folder: into a missing one it saves nothing and returns false. Create the
  folder first and check the return value.
- One MonoBehaviour per file, named after its class: extra ones in a file get no script asset and can crash a player
  ("scene is corrupted").

## Look and feel

- **Art style:** every game has one style from `<forge>\docs\art-styles\` (100 guides: references, visual
  definition, Unity recipe, do / do not). Everything on screen follows it: models, materials, lighting,
  post-processing, effects, UI. A style the person names is the style. Otherwise pick at random among styles fitting
  the genre: `python <forge>\tools\art-style.py pick --genre <slug>` (`list` shows genres; styles other games already
  use are picked last). Take what it picks unless the style cannot carry the game's story or setting. Adopt it with
  `python <forge>\tools\art-style.py use <id> <game folder>`, which writes `Docs/ArtStyle.md`. Read the whole guide
  before building assets or scenes; bring every asset to the style with the guide's Unity recipe. An asset left as it
  came beside restyled ones breaks the style.
- **Where art comes from:** whatever serves the game best. Store packs (Unity Asset Store), free libraries (Poly
  Haven, ambientCG, Kenney, Quaternius, OpenGameArt, Sketchfab downloads), or built by script: Blender in background
  mode (`blender -b -P Scripts/<name>.py`, exporting FBX) or the `Mesh` / ProBuilder API from an editor step. Hold
  built models to store quality: clear silhouette, clean shading, UVs, styled materials, collision. Prefer a rigged
  library character for anything skinned. **Licences:** only CC0, CC BY, or a store licence that covers a shipped
  commercial game. Never non-commercial, no-derivatives, personal-use, unstated, or ripped from another game. Record
  each outside asset in `assets.manifest.json` (URL, licence, version, files, changes) and credit it in
  `Docs/ThirdPartyNotices.md`.
- **Art bar:** premium and coherent; never placeholder primitives or unfinished flat colour (unless the style asks
  for it, done on purpose). Characters and creatures are animated.
- **UI:** matches the style guide's UI and typography line: kit frames, icons, display fonts, styled numbers. uGUI with
  TextMeshPro or UI Toolkit. Never the default `LiberationSans SDF` or `LegacyRuntime` font: make a font asset from the
  game's own display font. **No default dense blue UI** (navy panels, cyan glowing text, the screen packed with boxes)
  unless the style asks for blue. Show only what the player needs and keep the play view open. Check a screenshot
  before calling a screen done.
- **Story:** told in play, never a wall of text: environmental storytelling, at most one short line per area,
  optional discoverable details, a late payoff that recolours earlier play.
- **Camera:** gentle; no sudden snaps or heavy shake. Third person: character in the lower third, never filling the
  screen or at hip height; use Cinemachine's Deoccluder or Decollider in narrow spaces.

## Gameplay depth and quality bar

- **Never only the genre's bare loop.** On top of the core loop, add several systems the player uses, each changing
  how a session goes: a technique to master, things to pick up or use, progression or customising between runs,
  opponents or hazards that behave differently, choices with a trade-off. Each works, shows in play with its own
  feedback, and is reachable by a scenario. (A racing game with only laps is too thin; drifting, item pick-ups and car
  modification is the depth meant. Choose what fits your game.)
- **Desktop quality bar:** main menu, settings (volume, resolution, mouse sensitivity), pause with back navigation on
  Escape, save/load where it fits, HUD, sound on every event, clear win/lose, a release build for the person's desktop OS
  (IL2CPP where the toolchain has it, else Mono). Mobile: see forge-mobile.
- **Performance audit** before each playtest build: `unity.sh build --development`, then
  `unity.sh play --render --seconds 50 --extra "-perf"`. The template's `PerfProbe` turns vSync off, measures 30 s and
  writes `perf.txt` beside the player. Give the game an `-autoplay` flag so the audit plays itself through events.
  Targets: almost no frames allocating in steady play, GC runs in single digits, a Mesh count that levels off, CPU main
  thread well under 16 ms. Usual causes: a method group or lambda passed every frame (cache the delegate), a new list
  per AI decision, TMP text set every frame, meshes made at run time and never destroyed. Measure again after fixing.
- What makes a game feel alive: mechanisms with their own physical behaviour (cargo that spills, ropes, water that
  floats things, doors and lifts with weight, stacks that topple), levels whose layout, framing and light are worked
  over in play (every goal reachable, bounds that hold, nothing floating), states that show only in play (a supply
  that runs out, a pursuer that gives up), tuned numbers a player feels, and feedback for every gameplay event.

## Working with the person

The person judges how the game looks and feels. Ask; never answer a taste question yourself. Name the feel intent
when you ask. You prompt each step when it is due; the person never has to remember them.

1. **Play rounds.** Once the game plays start to end, the person plays a full round on the built player (title to
   win or loss). Ask about controls and response, movement and camera, feedback on each event, difficulty and pacing,
   HUD readability, what is fun or boring, and what felt great. Then ask for the **three issues to fix first**, in
   order, and fix in that order.
2. **One fix, one commit,** with a message saying what the player saw. After each, ask: better, same or worse, and did
   anything else get worse? Same or worse means another round.
3. **Two versions** when a look or feel choice has more than one good answer (camera distance, jump weight, colour
   grade, hit effect): build A, then B on top, show the same moment in each, keep the one they pick (revert B if A).
4. **Keep and avoid.** Grow a "Keep and avoid" section in the design doc from their judgments: keep what delighted
   them and fixes judged better; avoid versions not picked and fixes judged worse. Check every later change against it.
5. Ask about play, not engine detail. A session where the person only says "continue" is a weak one.

**Feel words: where to look first**

| the person says | look first at |
|---|---|
| floaty | gravity, time to the top of a jump, fall speed, air control |
| stiff, heavy | acceleration and stopping, turn rate, animation blend times |
| laggy, mushy | delay from press to response, input buffering, animation start-up |
| slippery | stopping distance, friction, turn-around |
| hits feel weak | hit pause, screen shake, hit sound, knockback, a flash on the target |
| camera feels off | camera lag and smoothing, distance, field of view, framing during action |
| boring, too easy, unfair | spacing of threats and rewards, telegraphs, difficulty ramp |

Starting points only: a press shows a response within ~0.1 s; hit pause ~0.03 s (light) to ~0.12 s (heavy); screen
shake 0.1-0.3 s, decaying; time to jump apex ~0.3-0.5 s; coyote time and input buffer ~0.1 s.

## Commits

- **Commit after every meaningful step** (a system compiles and runs, a step changed content, an import, a verified
  fix) and before anything risky. Never end a turn with uncommitted work. Subject: imperative and specific, under ~72
  characters; body: why and how it was verified.
- **Push** (`git push`) after each playable round and at the end of a session. Never force-push.
- **Every asset with its `.meta`.** The `.meta` holds the GUID every reference uses; without it references break
  (pink materials, missing scripts). Move or rename assets only through Unity (`AssetDatabase.MoveAsset`) or `git mv`
  of both files. After a batch import, check `git status` for orphans.
- **Binaries through Git LFS.** The template's `.gitattributes` covers common types; add a pattern before committing
  the first file of a new binary type (`git check-attr filter -- <file>` must say `lfs`).
- **Store packs are committed** (under `Assets/`, with `.meta` files, binaries in LFS) so a clone builds. Their
  licences allow that only in a private repo: keep game repos private.
- **Never commit:** `Library/ Temp/ Obj/ Logs/ UserSettings/ Build/`, generated `*.csproj` / `*.sln`, secrets, `.env`,
  Unity licence files (`*.ulf`), credentials.
