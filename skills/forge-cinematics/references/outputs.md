# Outputs: formats, sizes, the trailer edit

## Formats

`python3 Scripts/forge.py cine <name> --format store steam vertical gif stills` (several at once, or comma-separated;
default `store`). Everything goes to `Logs/cine/<name>/`. Each output is gated against its format (`qa-loop.md`).

| Format | File | Size | Gated | Notes |
|---|---|---|---|---|
| `store` | `<name>.mp4` | 1920x1080 (`--width`, `--height`; `--4k`: 3840x2160), H.264 yuv420p, CRF 18 (`--crf`) | fps, size, codec, length | the master: store page, press, the trailer's source shots |
| `steam` | `<name>_steam.mp4` | the same encode as store | as store, and 30-60 s | Steam's trailer range. A shorter list fails the gate (a warning prints first) |
| `vertical` | `<name>_vertical.mp4`, frames in `vertical/` | 1080x1920 | as store, and `portrait: true` and `portrait_reframed: true` in its log | a second capture with the cameras reframed for a tall frame, never a crop. Its own `vertical/gates.json` |
| `gif` | `<name>.gif` | 1280 px wide (720p for 16:9), 15 fps, palettegen + paletteuse | codec, width, <= 8 s | the clip starts at `--gif-start` seconds; it runs 8 s or to the end of the list |
| `stills` | `stills/<frame>_<beat>.png` | the capture's size | one PNG per key frame, at the log's size | each beat's middle frame plus the frames it names in `stills`: store screenshots |

- **Frame rate:** `--fps` (30 by default) is game time per captured frame (`Time.captureFramerate`), so the video is
  frame-exact at any render speed. Use 30 for store and Steam; use 60 only when the person asks for it.
- **4K:** `--4k` captures the landscape pass at 3840x2160 (store, steam, stills); the GIF stays 720p and vertical stays
  1080x1920. It has not been run on a real game yet: check the spec rows and the capture time.
- **Vertical of a cutscene:** the portrait pass reframes every beat (`CineRig.Portrait`), as `CineShots.cs` does its
  presets: the subject at 75 % of its landscape size (an `"auto"` follow at 45 %, band 40-50 %; a set `dist` and
  `height` pulled back by 1/0.75 along the same line), a follow nearer straight behind (side angle x 0.4) with a 0.15 s
  aim. The log then says `portrait_reframed: true` and carries the portrait bands; `spec_vertical` fails without it.
- **Sound:** every format is silent. `--sound` captures with the game's audio on only when the person asks; music and
  effects for a trailer come through **forge-sound**.
- **Blender hero shots** (`--blender`): store, steam, gif and stills, at HERO.json's `resolution`; plus `keyart.png`
  at `keyart.resolution` and `hero.blend`. No vertical, no `--4k`.

### The GIF is large

A real 8 s capture at 720p and 15 fps made a 24.8 MB GIF. The gate pins the width, the 15 fps and the 8 s limit, and
reports the size. To make a smaller one, keep the gate and shorten the clip: a dedicated short shot list or cutscene
(3-5 s) for the GIF, with little camera motion and few colours (a moving camera over grass and foliage is the worst
case). Check the target site's upload limit and tell the person the size. Where the site takes video, give it the
`.mp4`: it is far smaller at the same length.

## Trailer edit

The skill makes the full edit: shot order, pacing, title cards, logo. The person reviews the cut. The pieces are
the captures above and ffmpeg; nothing here re-renders the game.

### 1. Plan the cut

Write `Cinematics/<trailer>/CUT.md` before any capture. One row per piece, in order:

| # | Piece | Source | In-out frames | Length s | Into it | Why |
|---|---|---|---|---|---|---|
| 1 | hook | `Logs/cine/fight/fight.mp4` | 210-299 | 3.0 | cut | the best action first |
| 2 | card | title card "<one line>" | - | 2.0 | fade | the premise in one line |
| ... | | | | | | |

Pacing rules for a 30-60 s Steam trailer:

- Gameplay in the first 3-5 s. No logo or studio card first.
- Shots of 1.5-4 s; faster towards the end. One idea per shot.
- At most 3 title cards of 1.5-2.5 s, each one short line. The logo and the call to action ("Wishlist on Steam") last,
  3-4 s together.
- Show the core loop and each system of "Gameplay depth" at least once; the person's one memorable thing early.
- The total sits inside 30-60 s: aim for 45 s.

### 2. Capture the pieces

- Each sequence is its own cutscene (BEATS.json) or shot list, captured with `--format store` at the same `--fps` and
  size. Each one passes its gates alone before it goes into the cut.
- A beat a few frames longer at each end gives the cut room (handles). Cut inside them, not at the beat's edge.

### 3. Title cards and logo, in the game's font

The font is the game's own display font in `Assets/Art/Fonts/` (the tracer brings it). Never a system font. Use the
style's colours from `Docs/ArtStyle.md`. A 2 s card at 1920x1080, 30 fps, faded in and out:

```
FONT="Assets/Art/Fonts/<Font>.ttf"
ffmpeg -y -f lavfi -i color=c=0x101014:s=1920x1080:r=30:d=2 \
  -vf "drawtext=fontfile='$FONT':text='<ONE LINE>':fontsize=120:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2:alpha='if(lt(t,0.4),t/0.4,if(gt(t,1.6),(2-t)/0.4,1))'" \
  -c:v libx264 -pix_fmt yuv420p -r 30 Logs/cine/<trailer>/card_01.mp4
```

A logo is a PNG the person gives, or the game's title set in its font. Over a black or styled card:

```
ffmpeg -y -f lavfi -i color=c=black:s=1920x1080:r=30:d=3 -loop 1 -i <logo.png> \
  -filter_complex "[1:v]format=rgba,fade=in:st=0:d=0.5:alpha=1[l];[0:v][l]overlay=(W-w)/2:(H-h)/2:shortest=1,format=yuv420p" \
  -c:v libx264 -pix_fmt yuv420p -r 30 -t 3 Logs/cine/<trailer>/logo.mp4
```

Cut a piece from a capture by frames (`in` / 30 = seconds at 30 fps), re-encoded so it starts on its exact frame:

```
ffmpeg -y -ss <in/fps> -i Logs/cine/<name>/<name>.mp4 -frames:v <out-in+1> -c:v libx264 -crf 18 -pix_fmt yuv420p -r 30 Logs/cine/<trailer>/p01.mp4
```

### 4. Assemble

Hard cuts: the concat demuxer. Every piece has the same size, fps, codec and pixel format, so no re-encode:

```
printf "file 'p01.mp4'\nfile 'card_01.mp4'\nfile 'p02.mp4'\n" > Logs/cine/<trailer>/list.txt
ffmpeg -y -f concat -safe 0 -i Logs/cine/<trailer>/list.txt -c copy Logs/cine/<trailer>/<trailer>.mp4
```

A cross-fade between two pieces: `xfade` (it re-encodes). `offset` is the first piece's length minus the fade:

```
ffmpeg -y -i p01.mp4 -i card_01.mp4 -filter_complex "[0:v][1:v]xfade=transition=fade:duration=0.5:offset=2.5,format=yuv420p[v]" \
  -map "[v]" -c:v libx264 -crf 18 -r 30 p01_card.mp4
```

Use fades sparingly: into and out of cards, and once before the logo. Game shot to game shot is a hard cut.

### 5. Check and hand over

- Gate: `python3 Scripts/cine_gates.py --trailer Logs/cine/<trailer>/<trailer>.mp4 --hold 0-2.5 --hold 27-30 --json
  Logs/cine/<trailer>/trailer_gates.json`, one `--hold start-end` (seconds) per title card and logo from CUT.md. It
  fails on: not H.264 yuv420p; not 1920x1080 or 3840x2160; not 30 or 60 fps; outside 30-60 s; a black run of 0.5 s
  or more outside the holds and the 1 s fade at each end; a frozen run of 0.5 s or more outside the holds (a stalled
  capture, a held frame); and, only when the file has audio, integrated loudness outside -18 to -12 LUFS or a true
  peak over -1 dBTP. It also decodes frames at 12 points across the file (each must be yuv420p at the header's size)
  and checks every frame's time step is 1/fps, so a piece encoded differently inside a `-c copy` concat fails. A hold
  is at most 5 s, and all holds together at most 25 % of the length; the result reports `held_s`. Each piece was
  gated before the cut; this gates the assembly.
- Contact sheet of the cut: one tile a second (`qa-loop.md`, the same command on the `.mp4` with
  `select='not(mod(n\,30))'`). Read it: card text readable, no black frames, cut order as in CUT.md.
- Give the person the trailer, its contact sheet and CUT.md. Name the shots you are least sure of. Their notes become
  edits in CUT.md and the BEATS.json files, and the cut is rebuilt from them.

### Not automated yet

- No `forge.py` command builds the trailer: the cut is CUT.md plus the ffmpeg commands above, run by hand.
- No gate on card text size or readability (the trailer gate checks spec, length, black, frozen and loudness).
- No music or sound design: captures are silent. A trailer with music needs the person's ask and forge-sound; mixing
  it in is not scripted.
- No logo is made: the person gives one, or the game's title in its font stands in.
- No vertical cut of a trailer is scripted: capture each sequence with `--format vertical` and cut those the same way.
