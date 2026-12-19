# Beat sheets: BEATS.json -> a Timeline cutscene

Draft for the forge-cinematics skill (issue #15, step 2). The full SKILL.md comes in step 6.

A cutscene is one file, `Cinematics/<name>/BEATS.json` in the game. Every row is pinned to frames.
Fixes are number edits in BEATS.json and a rerun. Do not edit the Timeline by hand: the next build replaces it.

```
python3 Scripts/forge.py cine-build <name>          # check, STORYBOARD.md, build the Timeline + prefab
python3 Scripts/forge.py build --development
python3 Scripts/forge.py play --scenario 1 --offscreen --extra "-cutscene <name> -cutscene-quit"   # runtime check
python3 Scripts/forge.py cine <name> --scenario 1 --format store stills                            # capture + gates
```

## Format

```json
{
  "name": "intro",
  "fps": 30,
  "subject": "Player",
  "beats": [
    {"id": "b01_establish", "frames": [0, 149], "shot": "establishing", "action": "idle",
     "camera": {"angle": [-40, 50], "dist": 6.5, "height": 3.0, "lens": 24}, "stills": [100]},
    {"id": "b02_follow_run", "frames": [150, 209], "shot": "follow",
     "action": {"do": "run", "heading": -30}, "camera": {"angle": -30, "dist": 3.3},
     "transition": {"blend": 30}},
    {"id": "b03_attack", "frames": [210, 419], "shot": "action",
     "action": {"do": "attack", "at": [222, 262, 302]},
     "camera": {"angle": [-150, -170], "dist": 3.6, "height": 0.6, "lens": 28}},
    {"id": "b04_reveal", "frames": [420, 599], "shot": "reveal", "action": "idle",
     "camera": {"angle": [150, 180], "dist": [3.2, 7.0], "height": [1.3, 4.5], "lens": 35}}
  ]
}
```

| Field | Meaning |
|---|---|
| `fps` | Frames per second of the frame numbers. Use the capture's `--fps`. |
| `subject` | Optional. The object to frame and drive. Default: tag Player, else the object named Player. |
| `frames` | `[first, last]`, inclusive, capture-wide. The first beat starts at 0. Each beat starts on the frame after the last one. No gaps, no overlaps. |
| `shot` | `establishing`, `follow`, `over_shoulder`, `action` or `reveal`. Each is a preset (table below). |
| `action` | `idle`, `walk`, `run`, `attack`, or `{"do": "run", "heading": 30}`, or `{"do": "attack", "at": [310]}`. |
| `heading` | Degrees from the subject's facing at frame 0. Plus is to its right. |
| `at` | Frames on which an attack starts. Default: the beat's first frame. |
| `camera.angle` | Degrees round the subject from straight behind. Plus is to its right; 180 is in front. |
| `camera.dist` | Metres from the aim point, along the ground. Follow only: `"auto"` puts the subject at 60% of the frame height. |
| `camera.height` | Metres above the subject's feet. Follow only: `"auto"` is 10 degrees down. |
| `camera.lens` | Full-frame focal length in mm: 24 wide, 35–50 normal, 85 tight. |
| camera numbers | One number holds. `[start, end]` eases over the beat (smoothstep). Omitted: the preset's value. |
| `transition` | Into this beat: `"cut"`, or `{"blend": N}`. A blend takes the first N frames of this beat. The first beat must cut. |
| `whip` | `true`: the jitter gate skips the beat. Use it for an action shot's whip pan only. |
| `stills` | Frames (capture-wide, inside the beat) kept as store stills. Each one is also a Timeline signal. |
| `subject_in_frame` | `false`: no subject to frame. The framing gate skips the beat. |
| `height_pct` | `[low, high]`: the subject's height band in % of the frame. Default: follow 55–65, others none. |
| `note` | Free text for STORYBOARD.md. |

Unknown keys are errors, so `"duration"` or `"slowly"` cannot slip in. Check a sheet alone with
`python3 Scripts/cine_beats.py check Cinematics/<name>/BEATS.json`.

## Presets

| Shot | angle | dist m | height m | lens mm | Rig |
|---|---|---|---|---|---|
| establishing | 0 → 60 | 8 | 3.5 | 24 | world: holds the direction the subject faced on the beat's first frame |
| follow | 30 | auto | auto | 33 | target: turns with the subject's smoothed heading |
| over_shoulder | 20 | 1.8 | 1.7 | 40 | target; the aim sits left of centre |
| action | 60 | 3.2 | 0.6 | 28 | target; quick damping (0.1 s) |
| reveal | 160 | 1.6 → 6 | 1.2 → 4 | 35 | world: pulls out and cranes up |

Every rig is a Cinemachine 3 camera: CinemachineOrbitalFollow (sphere) and CinemachineRotationComposer.
Each rig aims at a CineTarget: the subject's root, smoothed, at mid-body, 0.5 m ahead. A `whip` beat has no damping.

## What the build makes

- `Assets/Cinematics/<name>/<name>.playable`, a Timeline with five tracks:
  - **Rigs**: an activation track, so the beat cameras are on only while the cutscene plays.
  - **Cameras**: a Cinemachine track with one shot per beat. A blend is an overlap of the two shots.
  - **Camera moves**: eases each beat's numbers from start to end.
  - **Subject**: tells the subject what to do through the game's `ICineActor`.
  - **Stills**: a signal on each still frame.
- `Assets/Resources/Cinematics/<name>.prefab`: the PlayableDirector, the beat cameras and `CineCutscene`.
- `Cinematics/<name>/STORYBOARD.md`: the beats as a table. It is generated, so do not edit it.

In game code: `CineCutscene.Play("<name>", player, c => { /* the game has the camera back */ });`.
The prefab binds itself to the scene at runtime: the main camera's brain, the subject and a CineTarget.
Screen-space UI hides while the cutscene plays.

## The subject moves through the game's own motor

The Subject track never plays animation clips. A Timeline animation track would override the Animator
Controller and bypass the CharacterAnimator bridge. The track calls `ICineActor.CineAct(action, direction,
attack)` each frame. The game's motor obeys its usual rules:

- The body does not move while an action plays.
- A new heading turns the body in place first. Then it walks or runs at the clips' measured speeds.

The tracer's actor is `TracerCineActor`. It writes the same `TracerInput` that a player or the autopilot
writes. A game with no `ICineActor` keeps its subject standing, and the log shows a warning.

A run is distance: a run of N frames covers about `(N / fps − 0.2) × run speed` metres. Measure the
route against the scene before you choose `heading` and the frame span. A body that runs into a collider
slides its feet.

## Capture

`forge.py cine <name>` steps the Timeline by hand (frame k at k / fps). The log reports
"Timeline frame drift: at most 0.000 frames". Each beat becomes a shot in the frame log. The log carries
the beat's type, its height band, `whip` and `blend_in`. The framing gate skips the height band during a
blend-in, but still checks the safe area there. The jitter gate measures blends as normal frames. A
short blend between distant cameras fails it, so make the blend longer, or use a cut.

`cine` refuses a BEATS.json newer than its built prefab. Run `cine-build` and `build --development` first.
