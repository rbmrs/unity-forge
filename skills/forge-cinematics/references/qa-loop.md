# QA loop: the gates, what they miss, the contact sheet

The numbers cannot see everything. A clean gate table is needed, not enough: every capture also gets a contact sheet
and a written verdict. Never loosen a limit to pass: the limits are constants in `tools/cine_gates.py` and
`tools/blender/cine_shot.py`, and a change to them is the person's decision.

## The gates

`forge.py cine` runs them on every pass and writes `Logs/cine/<name>/gates.json` (the vertical pass:
`Logs/cine/<name>/vertical/gates.json`). Run them again by hand with
`python3 Scripts/cine_gates.py Logs/cine/<name>/framelog.json --output store=Logs/cine/<name>/<name>.mp4`.

| Gate | Limit | What it catches | What it misses |
|---|---|---|---|
| `jitter` | camera rotation RMS of the 2nd difference <= 0.15 deg | shake, a spring that rings, a Decollider push, a short blend between distant cameras (about 1 px of shake at 1080p fails) | position shake (`ma9_pos_rms_mm` is reported, not gated); frames next to a cut and inside a whip; a single spike that the RMS averages away (read `p95_deg`) |
| `framing` | subject bounds inside the 5 % safe area, and in the height band (follow 55-65 %; a shot's `height_pct`), on 100 % of frames | subject cut by the frame edge, lost in a turn, too small or too large in a follow | rule of thirds; lead room; other characters; the band during a blend-in (skipped) |
| `feet` | drift of a planted foot < 2 cm per contact, plus 0.1 s after it ends while the foot stays on the ground; fails when frames show the feet but the log has no feet or no contact (skipped only when every beat says `feet_visible: false`) | a foot that slides while planted, a foot lock let go into a slide, a body pushed along a collider | a slide the contact flag does not see (a foot that hovers over 10 cm, or skates without ever planting); sinking into the floor; hands and knees |
| `clipping` | 0 frames with `near_clip` or `limb_clip`; fails when a subject frame has no limb test | the camera's near plane inside a collider (a prop, a wall); a hand or forearm inside the torso (hips to neck, radius 5 % of the height) or a thigh capsule (3 %) | geometry with no collider; a limb through a limb, a weapon through the body, hair or cloth through the body; a Generic rig (no limb test: the gate fails, look yourself) |
| `occlusion` | `subject_visible` >= 80 % on every frame of every subject beat but reveal and `occluded` beats; fails when a frame has no measure | a prop or wall between the camera and the subject (Unity: a subject-only ID render at a quarter size, the scene with and without him; Blender: rays from the camera to 256 body points against the set's meshes) | a camera inside a mesh (its back faces are culled, so the subject shows: the clipping gate's `near_clip` catches it); transparent or particle occluders; other characters in Blender |
| `spec`, `spec_<format>` | ffprobe fps, size and codec equal the log; length = frames / fps within 1 frame; steam 30-60 s; vertical 1080x1920 from the portrait pass with its shots reframed (`portrait_reframed`); gif codec gif, 1280 wide, <= 8 s; stills one PNG per key frame at the log's size | a wrong encode, a dropped frame, a trailer out of Steam's range, a cropped or unreframed vertical | how the video looks; file size (reported, not gated) |
| `trailer` (`--trailer <file>`) | H.264 yuv420p, 1080p or 4K, 30 or 60 fps, 30-60 s; no black run >= 0.5 s outside `--hold` spans and the 1 s end fades; no frozen run >= 0.5 s outside the holds (a hold <= 5 s, all <= 25 % of the length); sampled decoded frames all yuv420p at one size, every frame step 1/fps; loudness -18 to -12 LUFS and true peak <= -1 dBTP when it has audio | a broken encode, a gap in the cut, a stalled or duplicated piece, a silent-by-mistake mix that is far too quiet | card readability, cut order, pacing |
| `ground` (Blender only, `blender_gates.json`) | lowest character vertex >= -0.5 cm against the floor | feet through the ground | floating feet (read the feet row of the sheet) |
| `pops` (Blender only) | largest joint acceleration spike < 8x its median | a one-frame snap at a crossfade or in raw mocap | a smooth but wrong pose |

A gate with nothing to measure fails and says why in its `problems` (no feet, no contact frames, no limb test, no
visibility measure; jitter with no frame triple outside cuts and whips). It skips (listed under `skipped`, not passed)
only when the beat sheet says there is nothing to see: every beat `feet_visible: false` for feet, every subject beat a
reveal or `occluded` for occlusion. A shot with no subject (`subject_in_frame: false`) is not framed at all.

## Known gaps: look for these yourself

- **Occlusion under 20 %.** The gate allows a fifth of the body hidden (a crate in front of the legs). Look at the
  frames around each cut, where a new camera often starts behind something.
- **Frames around cuts.** The jitter gate leaves out the frames next to a cut. Look at the last 3 frames of each beat and
  the first 3 of the next: a pop, a jump cut (less than 30 degrees or no clear size change), the subject on the other
  side of the frame (a crossed line).
- **Blends.** Look at the blend centre: the subject must stay readable while two cameras mix.
- **Props through the body**, a weapon through a wall, hair through the collar, a limb through a limb: no gate. The
  limb test covers hands and forearms against the torso and thighs only. Look at the action beats frame by frame.
- **Light and look.** A face in shadow, a blown sky, magenta materials, UI left on screen.

## The contact sheet

Fixed frames, the same in every round. Pick them from `STORYBOARD.md`:

- the middle frame of every beat;
- the 3 frames before and the 3 after every cut;
- the centre frame of every blend;
- every still and every attack frame;
- the worst frame of each failed gate (from `gates.json`: `worst`, `outside_safe`, `near_clip_frames`).

Tile them with ffmpeg from the captured frames (`Logs/cine/<name>/frames/00000.png ...`). The frame number is
burnt in, so a verdict can name it:

```
cd Logs/cine/<name>
ffmpeg -y -framerate 30 -i frames/%05d.png \
  -vf "drawtext=text='%{n}':x=12:y=12:fontsize=48:fontcolor=white:box=1:boxcolor=black@0.6,select='eq(n\,0)+eq(n\,75)+eq(n\,147)+eq(n\,148)+eq(n\,149)+eq(n\,150)+eq(n\,151)+eq(n\,152)',scale=480:-2,tile=4x2" \
  -frames:v 1 -fps_mode passthrough sheet_r1.png
```

`drawtext` comes before `select`, so each tile shows its source frame number. Add a frame with `+eq(n\,K)` and set
`tile=COLSxROWS` to fit the count (16 tiles at 480 px stay readable). Then Read the PNG. For a long shot list, make
one sheet per beat. The same command on a finished `.mp4` (`-i <file>.mp4`, no `-framerate`) checks an encode or the
trailer cut.

## Each round

1. Run the capture; read the gate table.
2. Make the contact sheet; read it.
3. Write the verdict into `Cinematics/<name>/QA.md`.
4. Fix through the numbers in the sheet (`beats.md`, "The fix loop"). Capture again.
5. Make the same sheet again; write what changed.

Do at least one fix pass. Stop when every gate passes and there are no Blockers or Majors.

```
## QA verdict, round N
Result: SHIP | SHIP WITH NOTES | FIX
Gates: jitter 0.07 deg PASS, framing 100 % PASS, feet 0.8 cm PASS, clipping 0 PASS, spec PASS
- Framing: margins, lead room, % of frame height, thirds
- Occlusion: frames where the subject is blocked
- Cuts: frames on each side of every cut; jump cuts, crossed line
- Motion: turn then move, planted feet, no slide into a wall
- Light: face lit, shadow under the feet, no magenta, no UI
Blockers: ...
Majors: ...
Minors: ...
Retest: frames ...
```

Judge it against a shipped trailer of the same genre. Say what is weaker. Never write that it matches when it does not.
