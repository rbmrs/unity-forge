# Beat sheets: BEATS.json (Timeline cutscene) and HERO.json (Blender hero shot)

A cinematic is one file in the game, pinned to frames: `Cinematics/<name>/BEATS.json` for a Unity cutscene, or
`Cinematics/<name>/HERO.json` for a Blender hero shot. Both use the same beat fields, so a beat reads the same in both
paths. Fixes are number edits in the sheet and a rerun. Do not edit the Timeline, the prefab, `STORYBOARD.md` or
`hero.blend` by hand: the next build replaces them.

```
python3 Scripts/cine_beats.py check Cinematics/<name>/BEATS.json        # the sheet alone: errors, warnings
python3 Scripts/forge.py cine-build <name>          # check, STORYBOARD.md, build the Timeline + prefab
python3 Scripts/forge.py build --development
python3 Scripts/forge.py play --scenario 1 --offscreen --extra "-cutscene <name> -cutscene-quit"   # runtime check
python3 Scripts/forge.py cine <name> --scenario 1 --format store stills                            # capture + gates
```

## BEATS.json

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
| `name` | Optional. When present it must equal the folder's name. |
| `fps` | Frames per second of the frame numbers, 1-120. Use the capture's `--fps` (30 by default). |
| `subject` | Optional. The object to frame and drive. Default: tag Player, else the object named Player. |
| `note` | Optional, top level or per beat: free text for STORYBOARD.md. |
| `id` | Letters, digits, `_` and `-`; unique. It names the shot in the frame log and the stills. |
| `frames` | `[first, last]`, inclusive, capture-wide. The first beat starts at 0. Each beat starts on the frame after the last one. No gaps, no overlaps. Under 12 frames is a warning. |
| `shot` | `establishing`, `follow`, `over_shoulder`, `action` or `reveal`. Each is a preset (`camera.md`). |
| `action` | `idle`, `walk`, `run`, `attack`, or `{"do": "run", "heading": 30}`, or `{"do": "attack", "at": [310]}`. |
| `heading` | Degrees from the subject's facing at frame 0. Plus is to its right. Walk and run only. |
| `at` | Frames on which an attack starts, rising, inside the beat. Default: the beat's first frame. |
| `camera.angle` | Degrees round the subject from straight behind. Plus is to its right; 180 is in front. |
| `camera.dist` | Metres from the aim point, along the ground, above 0. Follow only: `"auto"` puts the subject at 60 % of the frame height. |
| `camera.height` | Metres above the subject's feet. Follow only: `"auto"` is 10 degrees down. |
| `camera.lens` | Full-frame focal length, 8-300 mm: 24 wide, 35-50 normal, 85 tight. |
| camera numbers | One number holds. `[start, end]` eases over the beat (smoothstep). Omitted: the preset's value. |
| `transition` | Into this beat: `"cut"`, or `{"blend": N}`. A blend takes the first N frames of this beat. The first beat must cut. A blend may not be longer than either beat. |
| `feet_visible` | Optional, default true. `false`: the subject's feet are out of frame (a waist-up shot); the feet gate does not ask this beat for planted feet. |
| `occluded` | Optional. `true`: the beat means to hide the subject (behind a wall, in a crowd); the occlusion gate skips it. A `reveal` beat is skipped anyway. |
| `whip` | `true`: the jitter gate skips the beat. Use it for an action shot's whip pan only (other shots: a warning). |
| `stills` | Frames (capture-wide, inside the beat) kept as store stills. Each one is also a Timeline signal. The beat's middle frame is always a still too. |
| `subject_in_frame` | `false`: no subject to frame. The framing gate skips the beat. |
| `height_pct` | `[low, high]`, 0-100: the subject's height band in % of the frame. Default: follow 55-65, others none. |

Unknown keys are errors, so `"duration"` or `"slowly"` cannot slip in.

## What the build makes

- `Assets/Cinematics/<name>/<name>.playable`, a Timeline with five tracks:
  - **Rigs**: an activation track, so the beat cameras are on only while the cutscene plays.
  - **Cameras**: a Cinemachine track with one shot per beat. A blend is an overlap of the two shots.
  - **Camera moves**: eases each beat's numbers from start to end.
  - **Subject**: tells the subject what to do through the game's `ICineActor`.
  - **Stills**: a signal on each still frame.
- `Assets/Resources/Cinematics/<name>.prefab`: the PlayableDirector, the beat cameras and `CineCutscene`.
- `Cinematics/<name>/STORYBOARD.md`: the beats as a table. It is generated, so do not edit it.
- `Logs/cine/<name>/beats.build.json`: the normalised rows CineBuilder read (preset defaults filled in).

In game code: `CineCutscene.Play("<name>", player, c => { /* the game has the camera back */ });`.
The prefab binds itself to the scene at runtime: the main camera's brain, the subject and a CineTarget.
Screen-space UI hides while the cutscene plays. A development player plays one alone with
`-cutscene <name>` (`-cutscene-warmup N` frames first, 15 by default; `-cutscene-quit` quits with 0 at the end).

## The subject moves through the game's own motor

The Subject track never plays animation clips. A Timeline animation track would override the Animator Controller
and bypass the CharacterAnimator bridge. The track calls `ICineActor.CineAct(action, direction, attack)` each frame.
The game's motor obeys its usual rules:

- The body does not move while an action plays.
- A new heading turns the body in place first. Then it walks or runs at the clips' measured speeds.

The tracer's actor is `TracerCineActor`. It writes the same `TracerInput` that a player or the autopilot writes. A
game with no `ICineActor` keeps its subject standing, and the log shows a warning. A new game implements
`ICineActor` on its player once, next to its input.

A run is distance: a run of N frames covers about `(N / fps - 0.2) x run speed` metres. Measure the route against
the scene before you choose `heading` and the frame span. A body that runs into a collider turns along it and
runs on at the slide's speed (the bridge's `SlideAlong`); nearly head-on (within about 20° of the wall's normal) or in
a corner that closes to the run, it stands. The feet hold, but the route and the framing are not the ones planned.

## Capture

`forge.py cine <name>` steps the Timeline by hand (frame k at k / fps). The log reports
"Timeline frame drift: at most 0.000 frames". Each beat becomes a shot in the frame log, with its type, its height
band, `whip`, `blend_in`, `feet_visible` and `occluded`. `cine` refuses a BEATS.json newer than its built prefab, and warns when the player is
older than the prefab: run `cine-build` and `build --development` first.

## HERO.json (Blender hero shot)

The beat fields above (`id`, `frames`, `shot`, `action`, `camera`, `transition`, `whip`, `stills`, `height_pct`,
`subject_in_frame`, `note`), plus the keys only a Blender render needs:

```json
{
  "name": "hero",
  "fps": 30,
  "resolution": [1920, 1080],
  "character": "Assets/Characters/Player/Player.character.json",
  "clips": {"walk": "Walk_Loop"},
  "facing": 0,
  "keyart": {"frame": 120, "resolution": [3840, 2160]},
  "look": {"ground": [0.32, 0.30, 0.27], "sun_elevation": 28, "sun_azimuth": 140},
  "beats": [
    {"id": "b01_walk", "frames": [0, 74], "shot": "follow", "action": "walk",
     "camera": {"angle": [160, 165], "dist": [3.2, 2.6], "height": 1.5, "lens": [40, 45], "aim_height": 1.2}},
    {"id": "b02_stop", "frames": [75, 134], "shot": "follow", "action": "idle", "transition": {"blend": 16},
     "camera": {"angle": [165, 170], "dist": [2.6, 1.8], "height": 1.55, "lens": [45, 55], "aim_height": 1.35}}
  ]
}
```

| Field | Meaning |
|---|---|
| `resolution` | `[width, height]` of the frames. There is no `--4k` and no vertical pass on this path. |
| `character` | A forge `<Name>.character.json` (its model and slot clips), or an FBX with `"sources"` (clip files) beside it. Relative to the game root. Default: the Player's character.json. |
| `clips` | Optional: action -> clip name. Overrides the character's slots. |
| `facing` | Degrees: the character walks along Blender +Y, turned this much to its right. |
| `keyart` | Optional: `frame` (default: the last beat's middle), `resolution`, and `camera` (a still camera with its own angle, dist, height, lens, aim_height; no spring). |
| `look` | Optional: `ground`, `sky` (RGB 0-1), `sun_elevation`, `sun_azimuth`, `sun_strength`, `sky_strength`, `samples`. |
| `action` | `idle`, `walk`, `run`, or the name of any clip in the character's sources. No `heading`, no `at`. |
| `camera.height` | Metres above the ground (the feet). |
| `camera.aim_height` | Metres above the ground the camera aims at. Default: half the character's height. |
| `transition` | Left out: one take; a change of clip crossfades 12 frames centred on the beat's first frame. `{"blend": N}`: the same over N frames. `"cut"`: a real cut: the pose switches clip on the frame and the camera cuts (its spring starts again on the new beat). |
| `feet_visible`, `occluded`, `subject_in_frame` | As in BEATS.json: the feet gate skips beats with the feet out of frame; the occlusion gate skips `occluded` and reveal beats. |

The frame log marks each beat `continuous: true` unless a cut starts it, so the jitter gate measures across a beat
boundary in one take (it is no camera cut), and logs a crossfade as `clip_blend` (reported only: the framing band
skip of `blend_in` is for a camera blend between two rigs). Unknown keys are errors, as in BEATS.json, and so is `whip` (the spring camera cannot whip; a whip would only hide
frames from the jitter gate); `action` is a
name or `{"do": name}` (no `heading`, no `at`). The format's reference is the docstring of
`tools/blender/cine_common.py`.

## The fix loop: number edits only

1. Read the failed gate's row in `gates.json` and the contact sheet (`qa-loop.md`). Find the beat by its frame.
2. Change one or two numbers in that beat. Write the change and its reason in `Cinematics/<name>/QA.md`.
3. Rerun: `cine-build`, `build --development`, `cine` (Blender: `cine --blender --preview`).
4. Compare the same rows and the same frames. Keep the change only when the failed row got better and no other got worse.

| Failure | Number to change |
|---|---|
| framing: subject too small or too large in a follow | `dist` (or `"auto"`), then `lens` |
| framing: subject leaves the safe area in a turn | a longer beat for the turn, a wider `lens`, or `angle` nearer the heading |
| jitter: spike at a blend | `blend` 20-30 frames, or `"cut"` |
| jitter: an intended whip | `whip: true` on its own short action beat |
| feet: slide in a run | a bridge older than `SlideAlong` (copy the kit's `CharacterAnimator.cs` and `TracerMotor.cs`, then `characters.py build` or reimport the prefab), `slideAlongColliders` off, a body with no `CharacterController` or upright capsule, or one a `NavMeshAgent` moves; else shorten the run's frames or change `heading` so it ends before a collider |
| feet: slide in a turn in place | give the turn more frames before the run starts |
| clipping: camera inside a prop | `angle`, `dist` or `height` away from the prop |
| clipping: limb (`limb_hit` names it) | a different clip or `action` for the beat; if the pose is meant (a hand on the chest), check the frame: the capsules are a core, a hit is a real pass-through |
| occlusion: subject hidden by a prop | `angle` or `height` so the line of sight clears it; if the beat means to hide him, `occluded: true` |
| feet: "no contact frames" on a waist-up shot | `feet_visible: false` on that beat |
| steam: too short or too long | add or cut frames (30-60 s) |
