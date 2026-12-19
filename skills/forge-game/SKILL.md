---
name: forge-game
description: 'How to build a Unity 6 game with unity-forge (macOS first, Windows too; one Python command line, tools/forge.py): creating the project, the design doc, art style, editor steps, headless builds and plays, art, UI, camera, gameplay depth, playtest rounds with the person, and commit discipline. Use at the start of every Unity game session and whenever deciding about art, UI, story, feel, editor work or commits. Mobile games add forge-mobile; every sound goes through forge-sound; every character that moves goes through forge-characters; every environment model (props, buildings with doors, vehicles, trees) goes through forge-models; every cutscene, trailer, store video, GIF or key art goes through forge-cinematics.'
---

# Build a game (Unity)

You build one small but premium-looking Unity game with the person. `<forge>` = `${CLAUDE_PLUGIN_ROOT}`, the
installed unity-forge plugin (the folder holding `templates/` and `tools/`); quote it if it has spaces. Games live in
`$UNITY_FORGE_GAMES`, else `~/UnityGames`.
Use **forge-sound** for every sound, **forge-characters** for every character that moves, **forge-models** for every environment model, **forge-cinematics** for every cutscene, trailer, store video, GIF and key art, and **forge-mobile** for an Android phone game (its root has `Platform.json`).

Every command here is the macOS form and runs from any terminal (zsh, bash). On Windows write `python` (or `py`) for
`python3`; nothing else changes.

## Start

1. **Agree the game first.** Propose the core loop and the further systems ("Gameplay depth") in plain words, with two
   or three real alternatives where the choice is open, and ask what the person wants to play. Agree desktop or
   mobile (and the orientation) before the project exists.
2. **Agree the Unity version** before the project exists. `python3 "<forge>/tools/forge.py" editors` lists the
   installed editors and the newest LTS. Any Unity 6 (6000.x) works; the newest LTS is recommended. A new game takes
   the newest installed LTS, else the newest installed Unity 6, unless you pass `--unity <version>` (any installed
   Unity 6). When the editor it would take is not an LTS, or a newer one is installed, say so and offer the newest LTS as the other choice (installed through Unity Hub); the person chooses. Never refuse
   a Unity 6 editor for not being LTS.
3. **Create the project.** A desktop game starts with the **tracer** ("Tracer build" below): one command that runs
   new-game and builds the first playable. By hand, or for a phone game:
   `python3 "<forge>/tools/forge.py" new-game --slug <slug> --title "<Title>" --description "<one line>" [--unity <v>]`
   (add `--platform mobile --orientation landscape|portrait` for a phone game; `--no-remote` for no GitHub repo).

   It writes the skeleton (Unity version pin, Force Text, visible `.meta` files, LFS for every binary type) and the
   game's runner `Scripts/forge.py`, commits, runs the first editor open (URP, Input System, Cinemachine,
   TextMeshPro, player settings), commits again and creates a private GitHub repo, pushed. If it stops because no
   Unity 6 editor is installed, tell the person to install one through Unity Hub (newest LTS recommended) with the
   build support for their desktop (macOS: built in; Windows: Windows Build Support (IL2CPP)). If the first open
   fails (licence, network), fix that and run `python3 Scripts/forge.py setup`, then commit.
4. **Write `Docs/Design.md`** before building. Open with a **feel intent** of 3-5 sentences: the genre, two or three
   reference games, and what a player should feel moment to moment (weighty, floaty, tense, calm). Then: systems,
   classes, ScriptableObjects, scenes, scenarios 1..n (start state, win/lose), art and audio direction, an asset list (forge-models),, an acceptance
   checklist, and a status section you keep current.
5. **Choose the art style** ("Art style" below), then add a short **style plan** to the design doc: palette,
   lighting, type, camera, and the feedback each event gives. Check it against the tells of a generic game: a capsule
   or primitive player, flat default lighting and sky, an event with no feedback, the default UI font, empty levels,
   one sound for every event, a camera that ignores the action. Spend boldness in one place: one thing a player
   remembers.

## Tracer build

The first playable build of a new game, reached fast and with nothing skipped: the real game's character, a real
environment in the game's art style, the core loop from start to a win or a loss, and sound on the main actions.
Everything after it (menus, settings, depth, levels, the shippable game) grows from it.

**Exit checks.** A tracer is done when all of these pass; `forge.py tracer` runs every one and writes them to
`Docs/Timing.md`:

1. It plays from the start to a win and to a loss, and restarts: scenario 2 (an autopilot plays to a win) and
   scenario 3 (the clock runs out) both end with `done: pass` in the built (development) player.
2. The character comes from forge-characters with every check ok, and the PlayMode character gate passes.
3. Every environment model comes from forge-models and passes its gates (no FAIL), made under `Docs/ModelStyle.json`.
4. The style is applied: `Docs/ArtStyle.md` adopted, the models restyled, every material of the character matched by
   a restyle row (the count comes from its build report), and the scene's light, shadows, sky, fog and post grade
   taken from the guide.
5. Sound on the main actions: footsteps, attack swing, hit, break, win, lose.
6. The UI uses the style's own font (a TextMeshPro asset made from it), never the default.
7. No console errors: compile, the scene step, the tests and both plays.
8. A PlayMode smoke test of the core loop passes (`Assets/Tests/PlayMode/Tracer/`).

**Order, and what runs side by side.** The person's time is the scarce one: they are needed twice.

1. **The person: agree the game** (Start, steps 1 and 2): the core loop in a sentence, the genre, the Unity version.
2. **Choose the art style** (`art-style.py pick`; the person's own choice wins). The tracer downloads the display font
   the guide's UI line names (the first it finds on google/fonts, OFL, with its `OFL.txt`).
3. **Run the tracer** (below). While it runs, write `Docs/Design.md` (Start, step 4) with the tracer's loop as
   scenarios 1 to 3. Inside the command:

   ```
   preflight: git, git-lfs, ffmpeg, Blender, Unity; Freesound, Poly Haven, google/fonts answer; the font; the repo name
   new-game skeleton (3 s, no remote yet)
     unity lane:  first open -> tracer starters -> character add (waits for the style)              \
     art lane:    art style -> model style -> kit build (Blender) | props, sky, landmark downloads    -> merge the good
     sound lane:  font -> cue searches -> downloads (Freesound, one search at a time)                /  stages, Tracer.json
   -> model import -> scene step -> commit
   -> compile -> PlayMode tests -> shot -> development build -> play scenario 2 (rendered, shots) -> play scenario 3
   -> release build -> commit -> characters.py check -> private GitHub repo, pushed (only when every check passed)
   ```

   Unity opens one project once at a time, so the Unity steps queue; Blender, font and Freesound work runs beside
   them in staging folders under `Logs/tracer/` (nothing writes into `Assets/` or the manifest while the editor has
   the project), then the good stages merge.
4. **Look.** Read `Docs/Timing.md`, the character strip (`Logs/characters/<Name>_strip.png`), the contact sheets
   (`Logs/models/`), `Logs/shots/Tracer.png` and the in-play shots `Docs/screenshots/tracer_s2_*.jpg`; judge them
   against the guide and fix what is weak. A FAIL row names its log.
5. **The person: play a round** on `Build/macOS/<Project>.app` (Windows: `Build/Windows/<Project>.exe`), title to
   result, then the play-round questions ("Working with the person").

```
python3 "<forge>/tools/forge.py" tracer --slug <slug> --genre third-person|top-down|platformer --style <id> \
    [--title "<Title>"] [--no-remote] [--ground acg:<Id>] [--sky ph:<slug>] [--props ph:<slug> ...] \
    [--set steampunk|frontier|scifi|medieval|war|urban|nature] \
    [--landmark beacon|obelisk|arch|monolith|tower|ph:<slug>] [--target-shape drum|totem|crate|orb|urn] \
    [--layout ring|lanes|clusters|platforms] [--sfx <cue>=fs:<id>[,fs:<id>] ...] [--targets 6] [--seconds 90] \
    [--font <file.ttf> --font-url <its page> --font-licence <Font-OFL.txt>]
python3 "<forge>/tools/forge.py" tracer --resume <game folder or slug>
```

- `--genre` is the forge-characters set (tier m) and the starter: third person (an orbit camera, a brawl loop), top-down
  (a high follow camera), platformer (each target on a platform, reached by a jump). Casual and fps are refused with
  the reason: a casual game is a touch phone game (forge-mobile), an fps needs its own motor and arms rig. Desktop only.
- **The setting.** The style's name, settings and moods choose one of seven settings (`steampunk`, `frontier`,
  `scifi`, `medieval`, `war`, `urban`, `nature`; `--set` overrides; the run prints why). Words match whole words only
  ("court" never in "courtyard"); a few styles whose words mislead are set by hand (`SETTING_OVERRIDES` in
  `tools/tracer.py`). The setting decides the
  kit's signature set, the target shapes, the footstep surface and the props. The seed (the slug and the style) picks
  the target shape and the layout (ring, lanes, clusters; platforms for a platformer). Every flag overrides its pick.
- **Props by fit, not by keyword hits.** CC0 Poly Haven models are ranked by the setting's weighted tags and
  categories, their size against the arena (about arena / 18 reads best), how hard the class budget would cut them,
  and the gate record (`<cache>/models/gates/`: a model that passed here comes first, one that failed in this mode is
  out; a record from other gate scripts, another palette or a fail over 30 days old counts as unknown). A model must
  carry a strong tag of the setting or one of its categories. Out before ranking: a word of the setting's deny list
  (no plastic, safety or office items in a period setting, no chairs, tables or animal figures in an open arena),
  lamps that hang from a ceiling or wall, models too small to read, and any cut over 10x (gate G24). No Poly Haven
  list (offline, none cached): the run goes on without props and fails that row; the list is refreshed weekly. A kind already picked counts less, so four props are not four barrels. The props lane
  takes the first 4 that pass their gates. `Docs/Tracer.json` `why` records the setting, why each prop was chosen and
  examples refused; the run prints the top 8.
- The environment: `Art/Scripts/tracer_kit.py` builds the ground (in the set's tones), a target with a glowing rim so
  it reads apart from the decor, a platformer's platform, and the setting's signature set from
  `tools/blender/model_sets.py`: a boundary wall or fence, a landmark, three set pieces, a ground patch and a backdrop
  (steampunk: a riveted wall with brass pipes, a boiler tower, a boiler, meshed gears, a valve riser; frontier: a
  split-rail fence, a water tower, a covered wagon, hay bales, a trough). Every colour is the palette colour nearest
  the material it stands for (brass, timber, stone); every piece passes the gates, LODs chosen by measured outline.
  The target's body and bands are the set's materials (copper and brass, wood and iron), never a palette accent.
  Open ground (frontier, war, nature, medieval) is one seamless slab; a factory or station floor keeps thin seams.
  The scene step puts the set pieces beside the play path (the autopilot's route, never on it), irregular patches
  (flagstones, grass, dirt, wagon ruts) over the arena and past the walls, more decor clusters in a bigger arena, and
  two rings of backdrop silhouettes (near and far, varied heights, no shadows, dim windows) with linear fog past the
  walls when the style has none, so the arena never ends in a void. Top-down has no ring: a fixed-pitch camera keeps
  the far end in view and the patches reach further past the walls. A scripted play that hangs after its result
  (exit 124) is run once more; a "state=Won" line and the result shot then pass it (the player also ends itself 5 s
  after Application.Quit). Plus the
  downloads: props, a ground surface (`--ground`, tiled on the built slab; take one whose tile is about 2 m, as
  `models.py search --type texture` shows: a 1k map then lands on the third-person texel density, gate G13; without
  it, palette panels), a sky (`--sky`;
  without it, a procedural sky in the palette), a downloaded landmark (`--landmark ph:<slug>`).
- Sounds: `--sfx` names a cue's clips (forge-sound's way: read the signals first). Other cues are picked: queries from
  the style's mood, the genre, the target's material and the ground's surface first, plain words after; the clips
  that fit the cue's length, most downloaded first, rotated by the seed, never the set another game in the games
  folder uses for that cue when others fit. A query that finds too little falls back and warns; it never stops the
  run. Review the picks in `Docs/ThirdPartyNotices.md` before the shippable game.
- A local font (`--font`) needs `--font-url` (where it came from) and `--font-licence` (a licence file named for the
  font: the SIL OFL 1.1 or Apache 2.0 text). The manifest records the font's page.
- It never skips a check: a failed gate, a missing cue or a failed play fails the command (exit 1) with its row in
  `Docs/Timing.md`, which is written whatever happens. When a lane fails, the good stages still merge and
  `Docs/Tracer.json` is written. Fix the cause, then `tracer --resume <game>`: it skips the steps recorded ok, runs the
  rest, and runs every check again. The GitHub repo is made and pushed only when every check passed (`--no-remote`:
  never); a resumed run that passes makes it.
- **Silent by default.** The tracer sets `m_DisableAudio: 1` in `ProjectSettings/AudioManager.asset` (no audio in the
  editor, the PlayMode tests or the players) and every scripted play gets `-mute` (`AudioListener.volume` 0; a
  scenario or the autopilot mutes too). `forge.py tracer --sound` and `forge.py play --sound` opt in. The release
  build is silent too: before the person plays it, set `m_DisableAudio: 0` and build again (or run with `--sound`).
- **Review windows.** A rendered play (`forge.py play --render`, the tracer's scenario plays) opens windowed, about
  1280x800 points, centred on the laptop's built-in screen (`-review-window`; `--no-review-window` leaves it where
  macOS puts it). A development build draws the run's code name at the top left (`amber-fox-07 · gear-works`); each
  rendered play appends a line to `~/.cache/unity-forge/review-runs.jsonl` (game, slug, genre, style, kit checkout,
  `FORGE_AGENT`, scenario, log). `forge.py whois <code>` prints it: when the person names a window, look it up.
- The scripted plays use a development build: the player takes `-scenario 2` (autopilot) and `3` and `-shots` only
  there, so a release build cannot be won by a flag. The release build comes last; it is the one the person plays.
- The art style's render pack (shader, outlines, full-screen pass, post, lighting) is applied after the scene step and
  checked against the guide (`Logs/render-check/`); the scene then has no Volume of its own.

**The starters** (copied into the game; small, commented, replaced as the game grows):

| File | Is | The game grows it into |
|---|---|---|
| `Assets/Scripts/Tracer/TracerMotor.cs` | CharacterController motor, third person (camera-relative) or top-down; clip speeds, jump, attack, damage on the `Contact` event; animation drives movement (no translation while an action plays, turn in place before moving off, facing within 40 degrees of the move; `actionLocksMovement = false` opts out); it moves the body by what the bridge's `Move`/`TurnThenMove` return and respects `IsActing` | its own motor and feel; keep the bridge calls and the rule |
| `TracerInput.cs` | Input System actions made in code (keyboard, mouse, gamepad); `Scripted` lets a script drive | an Input Actions asset, rebinding |
| `TracerOrbit.cs` | turns the Cinemachine 3 orbital camera from the look input | the game's camera rig |
| `TracerGame.cs` | Title -> Playing -> Won / Lost -> restart; Escape pause (Q quits); scenarios 1 to 3; `-shots` in-play captures | its state machine, menus, settings, save |
| `TracerTarget.cs`, `TracerAutopilot.cs` | breakable objectives with feedback; an autopilot through the same input (it jumps onto platforms) | enemies, pick-ups; the `-autoplay` of the performance audit |
| `TracerAudio.cs`, `TracerHud.cs` | a cue bank (takes, pitch, level); title, HUD and result cards in TextMeshPro | ScriptableObject cue banks and an AudioMixer; the menus and HUD |
| `Assets/Editor/Steps/TracerScene.cs` | the scene step: reads `Docs/Tracer.json`, places ground, walls, landmark, targets, decor, set pieces, patches, backdrop, player, cameras, light, post, UI, sound | the game's level steps |
| `Assets/Tests/PlayMode/Tracer/TracerLoopTests.cs` | the smoke test: autopilot win, clock loss, restart, pause; the saved scene has the autopilot off | the game's own loop tests |

Edit `Docs/Tracer.json` (layout, palette roles, look, cues) and run
`python3 Scripts/forge.py step --method <Project>.EditorSteps.TracerScene.Build` to rebuild the scene.

## Running Unity

Everything runs headless through the game's own runner, `python3 Scripts/forge.py <command>`, from the game folder
(flags `--method`, `--render`, ...; the old PowerShell spelling `-Method` works too). Logs go to `Logs/forge/`.

| `python3 Scripts/forge.py ...` | Does |
|---|---|
| `compile` | open, import, compile, quit; read `error CS` lines first |
| `step --method <Ns.Class.Method> [--render] [--no-quit]` | run one editor step |
| `test [--platform EditMode\|PlayMode] [--filter x]` | Unity Test Framework |
| `build [--development] [--backend mono\|il2cpp]` | this machine's player: `Build/macOS/<Project>.app` (Windows: `Build/Windows/<Project>.exe`); `--target mac\|windows\|linux` for another (Mono only) |
| `play [--scenario n] [--render] [--seconds 60] [--extra "..."]` | run the built player; exit 124 = the timeout, not a crash |
| `shot [--scene Assets/Scenes/X.unity]` | render scenes from their main camera to `Logs/shots/*.png` |
| `apk` | Android APK (mobile games) |
| `setup` | the first open again (new-game runs it) |

Look at the PNGs from `shot` (and from in-play captures, below) before calling a look done.

- **One Unity process per project.** Unity locks the project. A batchmode run fails while the GUI editor has it open:
  ask the person to close it, or wait.
- **Licence:** the editor needs an activated licence (Unity Hub) even in batchmode, or every run exits with a licence
  error. A release build uses IL2CPP only where it can: the IL2CPP module for this OS plus a native toolchain
  (macOS: Mac Build Support (IL2CPP) and Xcode; Windows: Visual Studio 2022's C++ workload). Otherwise it builds with
  Mono; `--backend` forces one.
- `-nographics` (every run without `--render`) cannot render: no screenshots, no shader warm-up, no lightmap bake (a
  bake there "succeeds" with garbage). Use `--render` for those.
- `-runTests` never with `-quit`. A run with compile errors aborts before your method runs.
- The first player build changes tracked URP and project settings files: expected, commit them.
- Windows: keep the games folder path short: Unity fails past 260 characters under `Library/PackageCache/`.
- A player can take 15-20 s to load its first scene: give `--seconds` room.
- **In-play captures:** give the game a flag (e.g. `-shots`) that saves frames as JPG with
  `ScreenCapture.CaptureScreenshotAsTexture` after `WaitForEndOfFrame`, then `EncodeToJPG`, under its working folder
  (`Build/<OS>/`, which the next build deletes: copy keepers to `Docs/screenshots/`). A macOS player's working folder
  is inside its `.app`: write to `Path.Combine(Application.dataPath, "..", "..")` there. Run it with
  `python3 Scripts/forge.py play --render --scenario n --extra "-shots"`.

## Engine and code

- **The agreed Unity version** pinned in `ProjectSettings/ProjectVersion.txt`; never upgrade without the person. **URP**, Linear
  colour, **Input System** only, **Cinemachine 3**.
- **C# gameplay** in `Assets/Scripts/` with its own assembly definition (test assemblies cannot reference
  Assembly-CSharp). ScriptableObjects for tuning data, prefabs for anything placed more than once.
- **Content through editor steps.** Scenes, prefabs, materials and imports are built by committed C# editor steps in
  `Assets/Editor/Steps/`, run with `python3 Scripts/forge.py step`. Never hand-edit the YAML of scenes, prefabs, materials or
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
- `AssetDatabase.ImportPackage` imports nothing inside the calling method. Run that step with `--no-quit`, subscribe to
  `importPackageCompleted` / `importPackageFailed`, and call `EditorApplication.Exit` from there (pattern:
  `ProjectSetup.ImportTextEssentials`).
- `EditorSceneManager.SaveScene` makes no folder: into a missing one it saves nothing and returns false. Create the
  folder first and check the return value.
- One MonoBehaviour per file, named after its class: extra ones in a file get no script asset and can crash a player
  ("scene is corrupted").

## Look and feel

- **Art style:** every game has one style from `<forge>/docs/art-styles/` (100 guides: references, visual
  definition, Unity recipe, do / do not). Everything on screen follows it: models, materials, lighting,
  post-processing, effects, UI. A style the person names is the style. Otherwise pick at random among styles fitting
  the genre: `python3 "<forge>/tools/art-style.py" pick --genre <slug>` (`list` shows genres; styles other games already
  use are picked last). Take what it picks unless the style cannot carry the game's story or setting. Adopt it with
  `python3 "<forge>/tools/art-style.py" use <id> <game folder>`, which writes `Docs/ArtStyle.md` and the style's
  **render pack** settings, `Docs/RenderPack.json` (one of ten render families: realistic, stylised, toon, ink, flat,
  retro, noir, painterly, neon, craft; `<forge>/docs/art-styles/render-packs.md`). Apply the pack with
  `python3 Scripts/forge.py step --method <Project>.EditorTools.Render.RenderPackSetup.Apply` after models,
  characters and scenes exist, and again after any of them change: it sets the style pass (outlines, pixel grid and
  palette, halftone, hatching, Kuwahara, paper), the Volume, the lighting preset in the build scenes, and swaps every
  URP Lit material to the family's `Forge/Style Lit`. Then gate it:
  `python3 Scripts/forge.py step --render --method <Project>.EditorTools.Render.RenderPackCheck.Run` (exit 1 when the
  test frame misses the guide's palette, lines, pixel grid or bands, does not differ from plain URP Lit the way the
  family should, shows the error shader, or draws differently under Forward, Forward+ and Deferred; look at
  `Logs/render-check/<id>-<family>.png` beside `-plain.png`). A scene's own global Volume overrides the pack's grade:
  keep scene Volumes for effects the pack does not set.
  Read the whole guide before building assets or scenes; what the pack cannot do (the `missing` list in
  `Docs/RenderPack.json`) is asset or scene work from the guide's recipe. An asset left as it came beside restyled
  ones breaks the style.
- **Where art comes from:** every environment model, surface and sky goes through **forge-models**: download from
  CC0 libraries (Poly Haven, ambientCG) or build by script in Blender (`python3 "<forge>/tools/forge.py" blender`
  prints the binary), then gates, a contact sheet, the restyle to the game's art style, and the Unity import. Doors, chests, vehicles,
  buildings with doors and trees too (moving parts, colliders, LODs); after a scene step places them, run
  `python3 Scripts/forge.py step --method <Project>.EditorTools.Models.PartsCheck.Sweep` (no door swings into a wall). Store
  packs and other libraries are allowed under the licence rule below; bring them to the style the same way. Every skinned
  character and its clips go through **forge-characters**. **Licences:** only CC0, CC BY, or a store licence that covers a shipped
  commercial game. Never non-commercial, no-derivatives, personal-use, unstated, or ripped from another game. Record
  each outside asset in `assets.manifest.json` (URL, licence, version, files, changes) and credit it in
  `Docs/ThirdPartyNotices.md`.
- **Art bar:** premium and coherent; never placeholder primitives or unfinished flat colour (unless the style asks
  for it, done on purpose). Characters and creatures are animated, through forge-characters, and its checks pass. Models pass the forge-models
  gates.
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
- **Store and marketing pass** (when the person asks for a store page, a trailer or cutscenes): **forge-cinematics**
  makes the cutscenes, the trailer edit, the Steam video, a GIF, store stills and key art from the game itself, gated.
- **Performance audit** before each playtest build: `python3 Scripts/forge.py build --development`, then
  `python3 Scripts/forge.py play --render --seconds 50 --extra "-perf"`. The template's `PerfProbe` turns vSync off, measures 30 s and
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
- **Push** (`git push`) after each playable round and at the end of a session. Never force-push. Before every push of
  a game with characters, run `python3 "<forge>/tools/characters.py" check <game>` (no store pack in a public repo).
- **Every asset with its `.meta`.** The `.meta` holds the GUID every reference uses; without it references break
  (pink materials, missing scripts). Move or rename assets only through Unity (`AssetDatabase.MoveAsset`) or `git mv`
  of both files. After a batch import, check `git status` for orphans.
- **Binaries through Git LFS.** The template's `.gitattributes` covers common types; add a pattern before committing
  the first file of a new binary type (`git check-attr filter -- <file>` must say `lfs`).
- **Store packs are committed** (under `Assets/`, with `.meta` files, binaries in LFS) so a clone builds. Their
  licences allow that only in a private repo: keep game repos private.
- **Never commit:** `Library/ Temp/ Obj/ Logs/ UserSettings/ Build/`, generated `*.csproj` / `*.sln`, secrets, `.env`,
  Unity licence files (`*.ulf`), credentials.
