---
name: forge-cinematics
description: 'Cutscenes, trailers, store and Steam videos, gameplay GIFs, store stills, key art and hero shots for a unity-forge Unity 6 game, made from the game''s own scenes, characters and clips: a frame-pinned beat sheet (BEATS.json) built into a Timeline cutscene with Cinemachine 3 shot presets that plays at runtime and is captured frame-exact, silent and offscreen (forge.py cine-build, forge.py cine: store, steam, vertical, gif, stills); a Blender hero shot or key art of the dressed character (HERO.json, cine --blender); numeric gates (jitter, framing, planted feet, clipping of the camera and of limbs, occlusion, video spec, the assembled trailer) and a contact-sheet review; and the full trailer edit (shot order, pacing, title cards in the game''s font, logo) for the person to review. Use whenever a game needs a cutscene, an intro shot, a trailer, a store or Steam video, a GIF, store screenshots, key art or a hero shot, and for the store and marketing pass of the quality bar.'
---

# Cinematics (Unity, Blender for hero shots)

Every cutscene and every video of a game comes from the game itself: its scene, its character, its clips, its motor.
What a player sees in the cutscene is what the trailer shows. You cannot watch a video: lean on the gates and on
contact sheets of fixed frames, then let the person judge the cut. Commit as the **forge-game** skill says.

```
python3 Scripts/forge.py cine-build <name>          # Cinematics/<name>/BEATS.json: check, STORYBOARD.md, Timeline + prefab
python3 Scripts/forge.py build --development        # cine captures the development player
python3 Scripts/forge.py cine <name> [--scenario <n>] [--format store steam vertical gif stills] [--4k] [--gif-start S]
        [--fps 30] [--width 1920] [--height 1080] [--crf 18] [--subject <object>] [--seconds S] [--extra "..."]
        [--window] [--sound]
python3 Scripts/cine_beats.py check Cinematics/<name>/BEATS.json   # the sheet alone, no Unity
python3 Scripts/cine_gates.py Logs/cine/<name>/framelog.json [--video <mp4>] [--output <format>=<path>]   # gates again
python3 Scripts/cine_gates.py --trailer Logs/cine/<trailer>/<trailer>.mp4 [--hold S-E ...]               # the assembled cut
python3 Scripts/forge.py cine <name> --blender [--preview] [--format store steam gif stills]   # HERO.json in Blender
```

On Windows write `python` for `python3`. `<name>` is a cutscene (a folder under `Cinematics/` with a BEATS.json) or
a shot list in code (`Assets/Scripts/Cinematics/CineShots.cs`; `test` is the built-in one, for trying a framing).
Unity must not have the game open. `new-game` copies the Blender hero-shot scripts into `Scripts/blender/`; a game made
before that copies the kit's `tools/blender/{cine_shot,cine_camera,cine_common,cine_motion,char_measure,rigmap}.py`
there (`cine --blender` names what is missing). Exit 1 is a failed gate; exit 2 is bad input (a sheet error, no
player, no ffmpeg).

## Rules

- **Captures are silent.** The player gets `-mute` and the listener is at 0. Add `--sound` only when the person asks
  for sound; music and effects then come through **forge-sound**.
- **Animation drives movement.** The subject moves through the game's own motor (`ICineActor`), never an animation
  track. The body does not move while an action plays. A new heading turns the body in place, then it walks or runs.
- **Never loosen a gate to pass.** A FAIL is a fact about the shot: fix the numbers in the sheet and capture again.
  When a limit itself looks wrong, say so to the person with the measurement; do not edit `cine_gates.py`.
- **Frames, not words.** Every beat is pinned to frames. No "slowly", no seconds. A fix is a number edit and a rerun.
- **One source of truth.** Do not edit the Timeline, the prefab or `STORYBOARD.md` by hand: `cine-build` rewrites them.
- **Handheld noise is off.** Whips are allowed in action shots only, and each one is marked `whip: true`.

## 1. Plan the shots

Write the shot list in the design doc first: what each shot shows, why the viewer needs it, and its length in frames.
For a trailer, plan the whole cut first (section 5). A cutscene is one BEATS.json; a trailer is several captures.

- Choose the scene and the scenario the shot starts in. The tracer's scenario 2 plays itself; a cutscene needs a
  scenario where the subject stands free with room to run.
- Measure the route. A run of N frames covers about `(N / fps - 0.2) x run speed` metres. A body that runs into a
  collider slides its feet and fails the feet gate.
- Shot types and their presets: `references/camera.md`. Field by field: `references/beats.md`.

## 2. Write the beat sheet

`Cinematics/<name>/BEATS.json` in the game: `fps`, an optional `subject`, and the beats in frame order from 0, with
no gaps. Each beat names a `shot` preset, an `action`, camera numbers (one number holds, `[start, end]` eases), a
`transition` (`"cut"` or `{"blend": N}`) and its `stills`; `feet_visible: false` on a beat with the feet out of frame,
`occluded: true` on one meant to hide the subject. Unknown keys are errors.

Run `cine-build <name>`. It checks the sheet (errors stop it, warnings print), writes `STORYBOARD.md`, and builds
`Assets/Cinematics/<name>/<name>.playable` and `Assets/Resources/Cinematics/<name>.prefab`. Then
`build --development`. `cine` refuses a BEATS.json newer than its prefab.

In game code the cutscene plays at runtime: `CineCutscene.Play("<name>", player, c => { ... })`. A development
player runs it alone with `play --extra "-cutscene <name> -cutscene-quit"`.

## 3. Capture and gate

`cine <name>` runs the development player offscreen (batchmode with graphics; it works with the screen locked),
steps the Timeline frame by frame at `--fps`, writes one PNG a frame and `framelog.json` to `Logs/cine/<name>/`, makes
each `--format` with ffmpeg, and runs the gates into `gates.json`. Read the table it prints:

| Gate | Pass |
|---|---|
| jitter: camera rotation, RMS of the 2nd difference (cuts and whips left out) | <= 0.15 deg |
| framing: subject inside the 5 % safe area, and in its height band (follow 55-65 %) | 100 % of frames |
| feet: drift of a planted foot, per contact; fails when the feet show but never plant | < 2 cm |
| clipping: camera near plane inside a collider, or a hand / forearm inside the torso or a thigh | 0 frames |
| occlusion: share of the subject's pixels nothing hides (reveal and `occluded` beats skipped) | >= 80 % on 100 % of frames |
| spec / spec_<format>: fps, size, codec, length (steam 30-60 s, gif <= 8 s, vertical reframed) | as asked |

A gate with nothing to measure fails (no feet logged, no limb test, no visibility): it never passes empty.

What each gate misses, and the review that covers it: `references/qa-loop.md`. Formats and sizes:
`references/outputs.md`.

## 4. Look, fix, look again

The gates cannot see a bad pose, a prop through a wall, light or taste. After every capture:

1. Make the contact sheet of the fixed frames (`references/qa-loop.md`): each beat's middle, the 3 frames each side
   of every cut, the centre of every blend, every still. Keep the same frames in every round.
2. Read it. Write the verdict into `Cinematics/<name>/QA.md`: Blockers, Majors, Minors, with frame numbers.
3. Fix through the numbers in BEATS.json (or HERO.json), `cine-build`, `build --development`, `cine` again.
4. Do at least one fix pass. Stop when all gates pass and there are no Blockers or Majors.

## 5. Trailer: the skill makes the cut, the person reviews it

The skill plans and makes the full edit: shot order, pacing, title cards, logo. The person reviews the cut and asks
for changes. The steps, the ffmpeg commands and what is not automated yet: `references/outputs.md` ("Trailer edit").

- Each sequence is its own cutscene and capture, all at the same `--fps` and size. Gate each one alone.
- Title cards are rendered in the game's own font (`Assets/Art/Fonts/`), never a system font.
- Write the cut list in `Cinematics/<trailer>/CUT.md`: order, source file, in and out frames, transitions, cards.
  Rebuild the trailer from it after every change.
- Gate the assembled file: `cine_gates.py --trailer <file> --hold S-E` for each title card and the logo (spec, 30-60 s,
  no black or frozen run outside the holds, loudness only when it has audio).
- Give the person the trailer, its contact sheet and the cut list. Name the shots you are least sure of.

## 6. Hero shots and key art (Blender)

For a close-up or key art the game camera cannot frame: `Cinematics/<name>/HERO.json` (the BEATS.json beat fields plus
`resolution`, `character`, `clips`, `facing`, `keyart`, `look`; `references/beats.md`), then
`cine <name> --blender --preview` for QA rounds and without `--preview` for the final. It renders the game's own
dressed character and clips, plants the feet, smooths the camera over the gait, writes the same frame log (the same
gates run) plus `blender_gates.json` (ground, pops), `keyart.png` and `hero.blend`. No vertical pass and no `--4k`:
the sheet sets its own resolution. Beats are one continuous take (a change of clip crossfades 12 frames, or
`{"blend": N}`); `"transition": "cut"` is a real cut of pose and camera. Unknown keys are errors, as in BEATS.json.

## 7. Ask

- The person judges the cut, the pacing and the music. Show the video, the contact sheet and `gates.json`.
- Say what is not automated (section 5) and what the gates miss (`references/qa-loop.md`). Never say it is
  store-ready while a gate fails or a Blocker is open.
