# Render packs

A render pack turns a guide's "Unity recipe" into a running URP look: surface shading, a full-screen style pass, a
Volume profile and a lighting preset. Every guide belongs to one **render family**; the family gives the defaults
(`templates/render-packs/<family>.json`) and the guide's own `render` block in `styles.json` overrides any key.

    python3 tools/art-style.py use <id> <game>      Docs/ArtStyle.md + Docs/RenderPack.json, and the pack's files
    python3 tools/art-style.py pack <game>          the pack's files only (Assets/Art/Render, Assets/Editor/Tools/Render)
    python3 tools/art-style.py render <id>          prints the merged settings of one guide (family + guide)
    python3 Scripts/forge.py step --method <Project>.EditorTools.Render.RenderPackSetup.Apply
    python3 Scripts/forge.py step --render --method <Project>.EditorTools.Render.RenderPackCheck.Run

## Families

| Family | Look | Unity parts |
| --- | --- | --- |
| `realistic` | URP Lit, the grade does the work | URP Lit, Volume (ACES, grade, grain, vignette, DoF) |
| `stylised` | stylised PBR and hand-painted | `Forge/Style Lit` (wrap, shadow tint, soft highlight, rim), Volume |
| `toon` | toon and cel with outlines | `Forge/Style Lit` (bands), style pass (outline), Volume |
| `ink` | ink, comic, halftone, hatching, print | `Forge/Style Lit` (bands), style pass (outline, halftone, hatch, posterise, threshold, paper) |
| `flat` | flat-shaded, low-poly, flat graphic | `Forge/Style Lit` (facets, tri-tone, unlit, palette snap) |
| `retro` | pixel, dither, palette-limited | `Forge/Style Lit` (vertex snap, affine), style pass (pixel grid, palette, dither, scanlines, glyphs) |
| `noir` | noir, monochrome, selective colour | `Forge/Style Lit` (mono, key colour), style pass (threshold, keylines), Volume (B/W grade, grain) |
| `painterly` | painterly and watercolour | `Forge/Style Lit` (soft broken bands), style pass (Kuwahara, brush strokes, dabs, paper, edge darkening) |
| `neon` | neon and emissive | `Forge/Style Lit` (edge glow), Volume (bloom, chromatic aberration), style pass (scanlines, edges only) |
| `craft` | clay, paper, felt, toy, porcelain | `Forge/Style Lit` (wrap, grain, sheen), Volume (bokeh DoF), style pass (tilt-shift) |

## Docs/RenderPack.json (the interface)

Written by `art-style.py use`; read by the Unity side (`RenderPack.Apply(Material)` and `RenderPackSetup.Apply`).
Every key below is optional in a guide's `render` block; the family file sets the defaults. Colours are `#rrggbb`.

```
{ "schema": 1, "style": "069", "name": "...", "family": "noir", "palette": ["#000000", ...],
  "surface": {...}, "post": {...}, "volume": {...}, "lighting": {...}, "gates": {...} }
```

### surface: how every opaque material is shaded

| Key | Default | Meaning |
| --- | --- | --- |
| `shader` | `forge` | `forge` = `Forge/Style Lit`; `urp-lit` = keep `Universal Render Pipeline/Lit` |
| `bands` | 0 | 0 smooth light; n = the light cut into n flat steps |
| `band_soft` | 0.02 | width of a band edge (0 razor .. 0.5 soft) |
| `band_noise` | 0 | band edges moved by a low-frequency noise (0..0.3): brush-like, wobbly terminators |
| `wrap` | 0 | 0 Lambert .. 1 half-Lambert (light wraps round the form) |
| `shadow_color` | `#ffffff` | the shadow side is the base colour times this tint (white = plain darkening) |
| `shadow_floor` | 0.2 | the darkest the shadow side gets (0 black .. 1 no shading) |
| `ambient_mix` | 1 | how much of the scene's ambient light the surface takes (0: lit side = base colour exactly) |
| `spec` | 0 | highlight strength; `spec_size` 0 tight .. 1 broad; hard-edged when `bands` > 0 |
| `rim` | 0 | rim light strength; `rim_width` 0..1, `rim_color`, `rim_hard` 0 soft / 1 hard edge |
| `facet` | 0 | 1 = one normal per triangle (flat-shaded polygons) |
| `unlit` | 0 | 0 lit .. 1 flat base colour (light ignored) |
| `tri_tone` | 0 | 1 = shade by the face's axis (top light, sides mid and dark), not by the light |
| `mono` | 0 | 1 = grey output; a material whose colour is the guide's key colour stays in colour |
| `key_colors` | `[]` | the selective colours that stay in colour (noir); also kept by the style pass threshold |
| `snap` | 0 | vertex snap to a grid of this many rows (PS1: 240); 0 off |
| `affine` | 0 | 0..1 affine (unperspective) texture warp |
| `noise` | 0 | surface value grain (clay fingerprints, paper fibre, brush): strength; `noise_scale` per metre |
| `sheen` | 0 | grazing-angle fuzz (felt, velvet, dust) |
| `edge_glow` | 0 | fresnel emission strength; `edge_glow_color` |
| `emission_boost` | 1 | multiplies the material's own emission (HDR for bloom) |
| `texture` | 1 | 0 = flat colours: the base map's colour becomes `_BaseColor` (its mean colour, alpha-weighted, times the material's own colour, then snapped when `palette_snap` is on) and the map is no longer drawn; its alpha still clips. A forge-models kit material (white base colour, the colour in its map) keeps its colour. Palette atlases (sidecar kind `palette`: many colours in one map) keep their map |
| `palette_snap` | 0 | 1 = each base colour becomes the nearest palette colour (always from the colour the material had before the first Apply) |
| `smoothness` | -1 | -1 keep, else the smoothness every material gets (with a mask map: its scale) |
| `normal_scale` | -1 | -1 keep, else the normal-map strength (`_BumpScale`) every material gets, set (not multiplied) |
| `point_filter` | false | base maps point-filtered without mipmaps (pixel textures) |

### post: the style pass (one full-screen pass, `Forge/Style Post`)

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | false | the pass runs at all |
| `stage` | `after_post` | `before_post` (Bloom and the grade see its result) or `after_post` (exact colours on screen) |
| `pixel` | 0 | virtual rows (240 = PS1, 144 = Game Boy); integer square pixels; 0 off |
| `outline` | 0 | line width in pixels at 1080p; 0 off |
| `outline_color` | `#000000` | line colour |
| `outline_depth`, `outline_normal` | 1, 1 | sensitivity to depth steps and normal creases (0 = that edge kind off) |
| `outline_fade` | 0 | 0..1 lines thin and fade with distance |
| `outline_mode` | `ink` | `ink` lines in `outline_color`; `invert` white on dark and black on light (keylines) |
| `wobble` | 0 | pixels of noise displacement for lines and colour (hand-drawn, bleeding) |
| `edges_only` | 0 | 1 = surfaces become `paper_color`, only the lines remain (blueprint, vector display) |
| `posterise` | 0 | levels per channel; 0 off |
| `threshold` | 0 | 1 = two values (black, white) at `threshold_level` (0.5); colours of the hue of `key_colors` survive |
| `halftone` | 0 | strength of dots in the darks; `halftone_pitch` px, `halftone_color`, `halftone_angle` degrees |
| `hatch` | 0 | strength of line hatching in the darks; `hatch_pitch` px, `hatch_color` |
| `kuwahara` | 0 | brush filter radius in px at 1080p (0..8); a fixed 5x5 tap lattice spread over the radius (3x3 on phones) |
| `strokes` | 0 | brush strokes over the frame (0..1): elongated strokes in a slowly turning direction, one colour each with bristle streaks; `stroke_pitch` px (width at 1080p), `stroke_length` 1..1.8 |
| `dots` | 0 | pointillist dabs: strength; `dots_pitch` px, `dots_stretch` (1 round, 3 long dabs), `dots_hue` 0..1 broken colour (each dab turned a little in hue and lightness) |
| `paper` | 0 | paper grain over the frame: strength; `paper_color` (also the edges-only ground), `paper_scale` |
| `edge_darken` | 0 | pigment pooling at colour edges (watercolour) |
| `palette` | `off` | `nearest` = every pixel snaps to the nearest colour of `palette_colors` (default: the guide palette); `ramp` = by brightness through it |
| `palette_colors` | guide | up to 16 colours |
| `dither` | 0 | ordered (Bayer) dither strength before the palette snap |
| `scanlines` | 0 | darkening of alternate rows (0..1) |
| `glyphs` | 0 | ASCII cells across the screen (80..160) in `glyph_color` on black; 0 off |
| `tilt_shift` | 0 | blur of the top and bottom of the frame (0..1) |

### volume: the Volume profile (Unity's own overrides)

`tonemapping` (`None`, `Neutral`, `ACES`), `exposure`, `contrast`, `saturation`, `hue_shift`, `color_filter`,
`temperature`, `tint`; `split_shadows`, `split_highlights`, `split_balance`; `bloom` (intensity), `bloom_threshold`,
`bloom_scatter`, `bloom_tint`; `vignette`, `vignette_color`, `vignette_smoothness`, `vignette_rounded`; `grain`;
`chromatic`; `lens_distortion`; `dof` (`off`, `gaussian`, `bokeh`), `dof_focus`, `dof_aperture`, `dof_focal`; `ssao`
(intensity of URP's Screen Space Ambient Occlusion feature, 0 off); the pipeline asset's `hdr`, `msaa` (0, 2, 4, 8),
`render_scale` and `upscale` (`auto`, `point`, `linear`); and the cameras' `aa` (`none`, `fxaa`, `smaa`, `taa`).
The pipeline's soft shadows are on only when `lighting.shadows` is `soft`.

**Phone games** (`Platform.json` says `"platform": "mobile"`, forge-mobile) keep their budgets whatever the pack says:
MSAA 1, no soft shadows (soft lights draw hard), HDR only for a pack with Bloom, Bloom's high-quality filtering off,
Bokeh depth of field drawn as Gaussian, no SSAO, and Kuwahara on its 3x3 lattice.

### lighting: the scene preset

`sun_color`, `sun_intensity`, `sun_pitch`, `sun_yaw` (degrees; the direction is set in the check scene only, never in
a game's own scenes), `shadows` (`soft`, `hard`, `none`), `shadow_strength`; `ambient` (`flat`, `trilight`, `skybox`),
`ambient_sky` (the flat colour), `ambient_equator`, `ambient_ground`, `ambient_intensity`; `fog` (exp2 density, 0 off),
`fog_mode` (`exp2`, `linear` with `fog_start` and `fog_end` in metres), `fog_color`; `background` (`sky` keeps the scene's sky, `color` clears to `background_color`).

### gates: what the check measures in the rendered test frame

`art-style.py` derives them from the settings; a guide's `render.gates` may set any of them. -1 = not checked.

The check (`RenderPackCheck`) draws a fixed test scene (ground, a 1.8 m capsule, box, ball, column, crate, a kit cube
whose colour is in its base map, an alpha-clipped leaf card, a `Forge/TreeWind` leaf card, a low kerb in the foreground) with the pack, through the
**Forward, Forward+ and Deferred** renderers, and once more **plain**: the materials as made (URP Lit), no style pass,
no SSAO, the project's default Volume, render scale 1 (a game without the pack). Shaders compile synchronously during
the check. Every gate below must pass; exit 1 otherwise.

Always:

| Gate | Limit |
| --- | --- |
| `magenta` | at most 0.2% of any path's frame is the error shader's magenta (skipped when the guide's colours hold magenta) |
| `shader_errors` | no `Shader error in` message while the frames render, no error in the shaders' compile messages |
| `paths` | the renderer really drew Forward, Forward+ and Deferred (URP falls back where a platform cannot) |
| `forward_plus`, `deferred` | mean OKLab difference from the Forward frame 0.02 or less, and 3% or fewer pixels more than 0.15 away |
| `alpha_clip` | the card's material is in AlphaTest (2450) with its clip after Apply |
| `tree` | the `Forge/TreeWind` leaf keeps its shader, takes the pack's lighting (`_Styled` 1; 0 for a `urp-lit` pack) and stays in AlphaTest |
| `idempotent` | a second `RenderPack.Apply` leaves the base colours as they are |
| `kit_colour` | with `texture` 0: the kit cube's colour is its map's mean colour (snapped with `palette_snap`), within 0.02 |

From the settings:

| Gate | When | Limit |
| --- | --- | --- |
| `palette_max` | always | mean OKLab distance x100 from each pixel to the nearest guide colour (palette, line, ink, paper, background): 4 with a palette snap, else by family (retro and flat 12, toon 14, ink and noir 16, painterly and stylised 18, craft 20, neon and realistic 24), +6 with Bloom of 0.5 or more |
| `palette_exact` | palette snap after post-processing | 0.97 of the pixels on a guide colour |
| `outline_min` | `outline` or `edges_only` | 0.35: share of silhouette pixels the lines change (against the frame drawn without lines) minus that share inside forms |
| `pixel` | `pixel` | the block size; 0.97 of the edge-bearing cells flat on the grid |
| `bands` | 2..8 hard bands (`band_soft` under 0.1) lit by the sun, no facets, unlit, tri-tone, noise or print marks | bands to bands+1 light levels on the capsule |
| `two_value` | `threshold` | 0.95 of the pixels black, white or a key colour |
| `grey_max` | `mono` or saturation -90 and below, no palette snap | mean OKLab chroma x100 outside key colours: 3 |

The family's look (`gates.look`), measured against the plain frame, so a pack that draws plain URP Lit fails:

| Look | Which guides | Limit |
| --- | --- | --- |
| `flat` | toon, ink and flat without print marks, dabs, brush texture, edges-only or film grain 0.3+ | inside forms (6 px from any outline): 0.55 or more of the pixels flat (a 17x17 window spans 0.015 OKLab lightness or less), and 0.12 more than plain or the soft gradient energy (mean lightness slope, hard steps left out) 0.6 of plain or less; with `flat_levels` (hard bands, unlit 2, tri-tone 4; no facets, noise, vignette, Bloom or grain) every form 0.8 or more inside that many lightness levels |
| `print` | `halftone` or `hatch` | in the 256 px window where it is strongest (no background), the high-passed lightness's autocorrelation at 0.7 to 1.6 times `print_pitch` minus that at half the offset: 0.40 or more, and 0.30 more than plain in that window |
| `dots` | `dots` | band-pass energy (box means of pitch/4 and pitch) inside forms: 3x plain and 0.0002 or more |
| `painterly` | painterly; ink with brush texture | interior Laplacian variance 2x plain, brush-scale (2 to 10 px) band energy 1.2x plain, mean OKLab change 0.02 or more (a Kuwahara blur alone lowers the Laplacian and fails) |
| `noir` | noir | 0.33 or more of the frame under 0.1 or over 0.9 luma, and the chroma outside key colours half of plain or less |
| `neon` | neon | mean luma under 0.2, 2% or more bright saturated pixels (OKLab lightness over 0.6, chroma over 0.1), and a halo: the background 4 to 16 px from them 0.02 luma brighter than plain |
| `grain` | craft with `noise` | band-pass energy at the grain's screen period (`grain_period` px) on the box and capsule where the plain frame is flat: 2x plain |
| `stylised` | stylised | the shadow third of the capsule and ball moved 0.015 or more toward `shadow_color` against plain (OKLab a, b per unit lightness); with `rim`, a rim band 0.02 lighter than plain (n/a when the capsule is lighter than 0.85: no headroom) |
| `dof` | craft and realistic with Gaussian, or Bokeh at f/4 or wider, focused within 30 m | horizon sharpness (its largest step over its whole step) 0.7 of plain or less; "n/a" when the horizon has no contrast |
| `tilt` | craft and realistic with `tilt_shift` | sharpness (Laplacian variance) of the frame's bottom 18%, with the kerb, 0.6 of plain or less |
| `differs` | retro; edges-only; flat looks under strong film grain | mean OKLab change from plain 0.02 or more |

Realistic guides have no look gate beyond `dof` and `tilt`: their look is URP Lit, the grade, the light and the lens.

## Unity side

The files come from `templates/unity-game` (a new game has them; `art-style.py use` or `pack` adds them to an older
game, writing only files that differ):

| File | Assembly | Job |
| --- | --- | --- |
| `Assets/Art/Render/Shaders/ForgeStyleLit.shader` (+ `ForgeStyleInput.hlsl`, `ForgeStyleDepthNormals.hlsl`) | runtime | `Forge/Style Lit`: every family's surface, by material values (no family keywords) |
| `Assets/Art/Render/Shaders/ForgeStyleFields.hlsl`, `ForgeStyleCommon.hlsl`, `ForgeStyleLighting.hlsl` | runtime | the style values, their helpers and the lighting, shared by `Forge/Style Lit` and `Forge/TreeWind` |
| `Assets/Art/Shaders/ForgeTreeWind.shader` | runtime | the forge-models tree shader: wind, and the pack's lighting when `RenderPack.Apply` turns `_Styled` on |
| `Assets/Art/Render/Shaders/ForgeStylePost.shader` | runtime | `Hidden/Forge/Style Post`: the style pass, drawn by URP's own Full Screen Pass Renderer Feature |
| `Assets/Editor/Tools/Render/RenderPack.cs` | `<Project>.EditorTools` (no URP types) | reads `Docs/RenderPack.json`; `RenderPack.Apply(Material)`, `RenderPack.ApplyAll()` |
| `Assets/Editor/Tools/Render/Urp/RenderPackSetup.cs` | `<Project>.EditorTools.Render` | renderer features, Volume profile, pipeline asset, lighting and cameras of the build scenes |
| `Assets/Editor/Tools/Render/Urp/RenderPackCheck.cs` | `<Project>.EditorTools.Render` | the test scene, the measures and the gates |
| `Assets/Editor/Tools/Decals/DecalSetup.cs`, `DecalCheck.cs`, `DecalTextures.cs` | `<Project>.EditorTools.Decals` | blood decals measured through the pack; the flicker and z-fighting check (forge-models `references/decals.md`) |
| `Assets/Scripts/Decals/ForgeDecals.cs`, `ForgeDecal.cs`, `ForgeDecalSet.cs` | `<Project>.Decals` (runtime) | placing decals with safe defaults |

Generated per game (rewritten by every apply): `Assets/Art/Render/Generated/ForgeStylePost.mat` and
`RenderPackVolume.asset` (the pipeline asset's own Volume profile, so no scene needs a Volume); the check's own base
maps in `Generated/Check/`.

### Decals

Once a game has decals (`DecalSetup.Apply` made `Assets/Art/Decals/Resources/ForgeDecals.asset`, or the renderer
already has a decal feature), `RenderPackSetup.Apply` configures URP's Decal Renderer Feature for the pack: DBuffer
when `surface.shader` is `urp-lit` on a desktop (lit with the surface), Screen Space for `forge` (`Forge/Style Lit`
does not sample the DBuffer) and on phones. Its row says `decals=DBuffer|ScreenSpace|off`. After an art-style change
run `DecalSetup.Apply` again: the blood colour is measured through the new grade.

### Rendering paths

`Forge/Style Lit` and `Forge/TreeWind` draw the same under the Forward, Forward+ and Deferred renderers. Their colour
pass is `UniversalForwardOnly` (Deferred draws them forward), with a `DepthNormalsOnly` pass that writes their normals
into Deferred's G-buffer (octahedral when the renderer keeps accurate G-buffer normals); the style pass decodes those
normals (`_GBUFFER_NORMALS_OCT`). The additional lights use URP's own light loop, Forward+ cluster loop included. LOD
cross-fade in every pass. `RenderPackSetup` leaves the renderer's path as the game set it; the check draws all three.

### Cost

The style pass costs the same per pixel at any resolution: Kuwahara reads a fixed lattice (25 taps, 9 on phones), the
strokes and dabs test 18 cells and read the scene once, and the palette's and key colours' OKLab values are
precomputed by `RenderPackSetup` (`_L0`..`_L15`, `_PaletteLoHi`, `_KeyLab0`..`_KeyLab3`), so a pixel converts one
colour to OKLab and compares it with at most 16.

### The material hook

```csharp
// in any editor assembly that references <Project>.EditorTools (Models and Characters do):
using <Project>.EditorTools.Render;
bool styled = RenderPack.Apply(material);          // no Docs/RenderPack.json, or not a URP Lit-like opaque material: false, untouched
bool styled = RenderPack.Apply(material, "palette"); // with the forge-models sidecar's kind ("unique", "tiling", "palette", "trim")
```

Call it on every material a pipeline makes, after the pipeline has set its own colours, maps, alpha clip and render
queue, and before `AssetDatabase.SaveAssets()`. It swaps URP Lit (and Simple Lit) to `Forge/Style Lit` in place,
keeping URP Lit's property names (`_BaseMap`, `_BaseColor`, `_BumpMap`, `_MetallicGlossMap` with
`_METALLICSPECGLOSSMAP`, `_OcclusionMap`, `_EmissionMap`, `_Cutoff` with `_ALPHATEST_ON`, `_Cull`), sets every style
value, and marks the guide's key colours. `Forge/TreeWind` materials keep their shader and take the same style values
(`_Styled` on). `urp-lit` packs keep (or put back) URP Lit, and turn `_Styled` off on trees. Transparent materials are
left alone.

It is **safe to call again**, and for another pack: the colour the material had before the first Apply is recorded
in the hidden `_ForgeSourceColor` and every Apply starts from it (the palette snap, the `texture` 0 mean colour), so
running it twice gives what running it once gives; the render queue is kept, and an alpha-clipped material stays in
AlphaTest (2450) with its clip. A pipeline that rebuilds a material from its sidecar sets the colour again, and Apply
records that as the new source.

The kind decides `texture` 0: a `palette` atlas keeps its map. Without the argument, Apply reads the material's
`ForgeKind` tag, else the `<material name>.material.json` sidecar next to the material asset.

`RenderPackSetup.Apply` runs `RenderPack.ApplyAll()` over every material under `Assets/`, so a material made before
the pack (or by hand) is styled at the next apply too.

### Integration contract (forge-models, forge-characters, the tracer)

- **`ModelImport.BuildMaterial`** (forge-models): after the material's maps, colours, `_AlphaClip`/`_Cutoff`/
  `_ALPHATEST_ON`, `renderQueue`, `_Cull` and the sidecar's override table are set, and before `EditorUtility.SetDirty`,
  call `RenderPack.Apply(mat, side.kind)` for every non-sky material (sky materials: never). Do not call it for
  `surface: transparent` sidecars (Apply leaves them alone anyway). Return value: true when styled; log it in the
  `model.material` row as `"styled"`. Optionally `mat.SetOverrideTag("ForgeKind", side.kind)` so a later `ApplyAll`
  knows the kind without the sidecar. Trees (`Forge/TreeWind`) go through the same call.
- **`CharacterImport.Convert`** (forge-characters): after the converted material's maps and colours (and a rule's
  colour) are set, call `RenderPack.Apply(mat)` (kind `unique`: a character's maps are its own). Characters keep
  their textures unless the pack says `texture` 0, where the map's mean colour becomes the base colour.
- **`tracer.py`**: `art-style.py use <id> <game>` already writes `Docs/RenderPack.json` and installs the pack files.
  After the scene step (`TracerScene.Build`) and before the shot, the plays and the builds, run
  `python3 Scripts/forge.py step --method <Project>.EditorTools.Render.RenderPackSetup.Apply` (it re-applies every
  material and the lighting preset in the build scenes), then
  `python3 Scripts/forge.py step --render --method <Project>.EditorTools.Render.RenderPackCheck.Run` as a check
  (exit 1 = a failed check, with `Logs/render-check/<id>-<family>.png` to look at).
- **`TracerScene.Build`**: a scene's own global Volume overrides the pipeline's profile for every component it
  holds (Tonemapping, Bloom, Color Adjustments, Vignette, Film Grain), so the tracer's "Post" Volume replaces the
  pack's grade. When `Docs/RenderPack.json` exists, make no "Post" Volume (or give it
  `AssetDatabase.LoadAssetAtPath<VolumeProfile>("Assets/Art/Render/Generated/RenderPackVolume.asset")` as its
  profile). Lighting: `RenderPackSetup.Apply` sets ambient, fog, sun colour, intensity and shadows in the build scenes
  (never the sun's direction), so the scene's own values for those are replaced at the apply; the scene keeps its sky
  unless the pack's `background` is `color`.
- **Scenes with their own Volume** (any game): the same rule. A global Volume with the pack's components overrides
  the pack; a local or a weighted Volume blends over it. Keep scene Volumes for effects the pack does not set.

## Guides per family

Every guide has a family (`render_family` in `styles.json`); none is left without one. "Full": the pack draws the
guide's signature. "Partial": the signature is there, and the guide's `render_missing` list names what the pack does
not draw (most of it is per-material or per-object work the game's assets and scenes do).
`python3 tools/art-style.py families` prints this from `styles.json`.

| Family | Guides | Full | Partial |
| --- | --- | --- | --- |
| `realistic` | 22 | 030 032 033 034 047 055 099 100 | 016 026 029 031 035 085 089 091 092 093 094 095 096 097 |
| `stylised` | 6 | 023 | 002 005 006 013 061 |
| `toon` | 10 | 004 011 012 019 | 003 007 014 015 018 084 |
| `ink` | 12 | 008 | 001 009 010 020 022 062 072 073 081 082 083 |
| `flat` | 18 | 043 054 058 059 064 066 067 079 086 | 044 060 063 065 074 078 080 087 098 |
| `retro` | 8 | 038 042 | 036 037 039 041 045 046 |
| `noir` | 4 | 068 069 | 070 071 |
| `painterly` | 7 | 021 025 | 024 028 075 076 077 |
| `neon` | 5 | - | 017 027 040 088 090 |
| `craft` | 8 | 048 049 050 051 052 053 056 057 | - |

What the packs do not do, by kind (each guide's own list is in `styles.json`):

- **Per-material looks:** one pack shades every material the same way. A shader only on characters, a second line
  weight, a matcap, a glaze only on some surfaces, cut-edge rims on paper: the game's own materials.
- **Frame history:** phosphor persistence (040), LCD ghosting (038), line boil re-seeded per frame (073).
- **Line hierarchy:** one width for every line; no heavy silhouette with fine inner lines, no taper, no line colour
  from the local hue, no material-id edges.
- **Lens and grade:** no Channel Mixer, Curves, Lift Gamma Gain, Shadows Midtones Highlights, LUT, lens flare, motion
  blur or sharpening; non-square pixels (039, 046) and palettes larger than 16 colours (046).
- **Lighting beyond the sun:** spot keys, cookies, uplights, baked GI and colour bleeding (035) are scene work.
