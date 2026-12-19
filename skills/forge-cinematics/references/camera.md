# Camera: shot presets, framing, the spring, whips

Every in-game shot is a Cinemachine 3 camera: `CinemachineOrbitalFollow` (sphere) round a `CineTarget`, and a
`CinemachineRotationComposer` aiming at it. `CineBuilder` makes one per beat (`CineRig`); a shot list in code
(`CineShots.cs`) builds its own rigs the same way. No scripted camera keys, except a fixed dolly the shot list owns.

## Shot presets

A beat gets the preset's value for each camera number it leaves out (`tools/cine_beats.py`, `PRESETS`).

| Shot | angle deg | dist m | height m | lens mm | Binding | Damping s | Use it for |
|---|---|---|---|---|---|---|---|
| establishing | 0 -> 60 | 8 | 3.5 | 24 | world | 0.2 | the place first: a slow orbit or dolly, wide lens |
| follow | 30 | auto | auto | 33 | target | 0.3 | travel: 3/4 behind, the subject at 60 % of the frame |
| over_shoulder | 20 | 1.8 | 1.7 | 40 | target | 0.2 | what the subject sees; the aim sits left of centre |
| action | 60 | 3.2 | 0.6 | 28 | target | 0.1 | a hit, an attack: low, tight, quick; whips allowed |
| reveal | 160 | 1.6 -> 6 | 1.2 -> 4 | 35 | world | 0.2 | start tight on the subject, pull out and crane up |

- **angle**: degrees round the subject from straight behind. Plus is to its right. 180 is in front.
- **dist**: metres from the aim point, along the ground. **height**: metres above the subject's feet.
- **lens**: full-frame focal length (vertical field of view from a 24 mm sensor height). 24 wide, 35-50 normal, 85 tight.
- **auto** (follow only): `dist` puts the subject at 60 % of the frame height; `height` looks 10 degrees down.
- **target** binding turns with the subject's smoothed heading, so a follow stays behind a turning body.
  **world** binding holds the direction the subject faced on the beat's first frame (an orbit, a crane).
- `[start, end]` eases over the beat with a smoothstep. The outgoing side of a blend holds the end value.

## Framing bands

| Shot | Subject height in frame | Checked by |
|---|---|---|
| follow | 55-65 % | the framing gate |
| follow, portrait pass (a code shot list or a cutscene) | 40-50 % (`CineShots` and `CinePlayer` write the band to the log; a beat's own `height_pct` keeps its width round 0.75 x its centre) | the framing gate |
| any shot with `height_pct: [lo, hi]` | that band | the framing gate |
| establishing, over_shoulder, action, reveal | no band | the safe area only (5 % action safe) |

- Rule of thirds and lead room (space in the direction of travel) are not gated. Check them on the contact sheet.
- A running figure's height swings with its stride (53-64 % was measured in a follow run). Keep the band; move the
  camera so the swing sits inside it.
- During a blend-in the band is skipped (the picture still blends from the shot before); the safe area is still checked.
- Avoid long rear views: they hide the face. Use a front 3/4 at eye level (1.0-1.6 m) for a walk.
- A lens change needs a dolly to keep the subject size, unless a zoom look is the intent.

## The spring: smooth the target, not the camera

The camera never reads the raw body. A raw body carries every step bob, turn in place and speed ramp into the frame.

- **Unity:** `CineTarget` follows the subject's root (a character controller's root has no step bob) through a short
  critically damped spring (`PositionSmooth` 0.15 s), turns with a long heading spring (`HeadingSmooth` 0.8 s), and
  sits at mid-body (`HeightFraction` 0.55 of the height), 0.5 m ahead (`Lead`). A long position spring trails a
  running body by metres and loses it off the frame edge: keep the position spring short.
- **Blender:** the subject path is averaged over one full gait cycle first (a centred moving average of exactly one
  cycle removes the hip sway). The camera position follows a damped spring (omega 4 rad/s, zeta 0.85) with velocity
  feed-forward; the aim follows a faster one (omega 7, zeta 1), so the subject never leaves the frame
  (`tools/blender/cine_common.py`, `SPRING_POS`, `SPRING_AIM`, `AHEAD_M`).
- The Cinemachine damping on each rig is the preset's (table above). A whip beat has no damping.

## Whips

- A whip is a fast, intentional pan. Use it in an action beat only (`cine_beats.py` warns on a whip in other shots).
- Mark the beat `"whip": true`. The jitter gate skips the whole beat; every other gate still runs.
- One whip per beat. Make the whip its own short beat, so the frames around it stay gated.

## No handheld noise

- No `CinemachineBasicMultiChannelPerlin`, no shake, no noise profile. The jitter limit (0.15 deg) fails about 1 px
  of shake at 1080p and 30 fps.
- If the person asks for a handheld look, ask first, then keep it inside the jitter limit. Never loosen the limit.

## Collisions and blends

- No `CinemachineDecollider` on a cinematic rig: its push out of an obstacle is instant, and each hit reads as a
  1.5-3 degree spike in the jitter gate. A shot whose path clips fails the clipping gate: move the shot instead.
- The jitter gate measures blends as normal frames. A short blend between two distant cameras fails it: make the blend
  longer (20-30 frames), or cut.
- Cuts: change the angle by at least 30 degrees or the size by a clear step, or the cut reads as a jump.
