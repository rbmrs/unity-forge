# Gates

`models.py gate <game | kit folder | asset> [--class C] [--mode M] [--platform pc|mobile]` reads each asset back
from its FBX and PNGs, as Unity will get them, in `blender -b`. It prints value, limit and status per gate, and exits
1 when any gate FAILs.

- **FAIL**: a fact about the files. Fix the asset.
- **WARN**: a heuristic, or something a download cannot change without new UVs and a rebake. Read it, look at the
  sheet, keep the asset only with a reason.
- **INFO**: not measured for this asset.
- Never loosen a limit to pass.

| # | Gate | Limit | Built | Download |
|---|---|---|---|---|
| G1 | Transforms applied | every node: location 0, rotation 0, scale 1 | FAIL | FAIL |
| G2 | Pivot | `base`, `top` or `corner` as the sidecar says, within 1 mm | FAIL | FAIL |
| G3 | Real-world size | longest side inside the class range | FAIL | FAIL |
| G3 | Size as specified | built modular 1 mm; built props 0.5% (min 2 mm); downloads 2% of the library's size | FAIL | FAIL |
| G3 | On the grid | modular: two of three sides are multiples of the kit's grid | FAIL | - |
| G4 | Triangles LOD0 | the class budget for the mode and platform | FAIL | FAIL |
| G5 | LOD levels | the class's count, from 300 triangles up | FAIL | FAIL |
| G5 | LOD reduction | each level at most 0.55 of the one before | FAIL | FAIL |
| G6 | Edges with 3+ faces | 0 | FAIL | FAIL |
| G6 | Open borders | 0 (or tagged `open`) | FAIL | WARN |
| G6 | Loose geometry, zero-area faces | 0 | FAIL | FAIL |
| G6 | Doubles in one shell | 0 at 0.1 mm | FAIL | WARN |
| G7 | Flipped faces; closed mesh volume | 0; positive | FAIL | FAIL |
| G7 | Flat faces shade flat | corner normal within 5 degrees of the face normal, on faces over 1% of the area | FAIL | - |
| G8 | Unchamfered edges | convex edges over 60 degrees between faces over 4 cm2: at most 5% of the hard edges | FAIL | - |
| G9 | UV0; lightmap UVs; zero-area UV faces | present; UV1 or generated; 0 | FAIL | FAIL / WARN |
| G10 | UV overlap (unique) | at most 0.5% of covered texels at 1024 px | FAIL | WARN |
| G11 | UVs inside 0..1; island padding (unique) | inside; no two islands closer than 4 px at 1024 px | FAIL | WARN |
| G12 | UV stretch | 95% of the area within 0.5 to 2 times the median density | FAIL | WARN |
| G13 | Texel density | unique 0.7 to 1.42 times the target (hero up to 2); tiling 0.8 to 1.25; spread across islands CV at most 0.15 | FAIL | WARN |
| G14 | Textures | present, power of two, at most the class size; normal map mean near (0.5, 0.5, 1) | FAIL | FAIL |
| G15 | Albedo range | 98% of non-metal texels in 30 to 240 sRGB; metal at least 180 | realistic FAIL, stylised WARN | same |
| G15 | Metallic 0 or 1 | at most 25% of non-metal texels at a metallic of 0.1 to 0.9 | WARN | WARN |
| G16 | Baked light in albedo | up-facing over down-facing luminance at most 1.3, on the source albedo before restyle | - | WARN |
| G17 | Material slots | at most the class's count; a sidecar for every slot | FAIL | FAIL |
| G18 | Collider | one at least; within 5% of the render bounds; convex at most 255 triangles | FAIL | FAIL |
| G19 | FBX round trip | triangles, size (1 mm), UV layers and slots equal what the exporter measured | FAIL | FAIL |
| G20 | Visual | the contact sheet, read by you: Blockers, Majors, Minors, one fix pass | you | you |
| G21 | LOD silhouette | IoU with LOD0 at least 0.92 at the level's switch size, three axis views | FAIL | FAIL |
| G22 | Style stamp | the asset was made under the current `Docs/ModelStyle.json` (mode, platform, density, palette, restyle, material) | FAIL | FAIL |
| G23 | Style measured | median CIEDE2000 of the used albedo texels to their nearest palette colour: stylised WARN over 6, FAIL over 10; realistic WARN over 15 | as left | as left |
| G23 | Grain, contrast | stylised: fine grain (median L* high-pass at 512 px) at most 1.5x the built kit's median (min 0.6), FAIL; L* spread at most 1.25x the built kit's largest, WARN | FAIL / WARN | FAIL / WARN |
| G24 | LOD0 against the source | a download's budget cut: at most 10x fewer triangles; silhouette IoU at least 0.95 (three axes); surface distance p99 at most 1% of the diagonal | - | FAIL |

Palette-mapped assets skip G10 to G13: their UV corners sit on colour swatches on purpose.

The Unity import adds its own proof (`references/unity-import.md`): the size Unity reads, node transforms, every slot
on a kit material.

## Usual causes

| Fails | Look at |
|---|---|
| G3 size as specified | a part stands outside the designed box; `size_m` not updated after a `SPEC` change |
| G4 | chamfer segments; small parts that could be paint; for a download, a lower-poly asset |
| G5 "LOD stalled" in the build output | many shells: build the far level from two or three parts, palette-mapped |
| G6 zero-area faces, doubles | parts joined instead of unioned; a cut that left slivers |
| G7 flat faces | a face with a hole in it next to tiny faces: union first, bevel after |
| G8 | `bevel_wn` width 0, or a part added after the bevel |
| G13 low | texture side under `K.unique_px`; hidden faces eating UV space (use `union`) |
| G13 high | a small prop with a large texture: let `get` or `unique_px` choose |
| G15 | a paint brighter than 240 or darker than 30; AO multiplied into a metal |
| G16 | a scan with sun on its top: pick another, or raise `blur` and `palette_mix` |
| G23 palette distance | `palette_mix` too low or `keep_value` too high; the palette lacks a tone for the material (`style --add-tones`) |
| G23 grain | `blur` too small or `detail` too high for a download |
| G24 | a scan far over the class budget: pick a lighter asset (`search` marks those over 10x) |
| G18 fit | a hull reduced too far; a box collider on an L-shaped piece: use `collider_boxes` |
| G22 | the profile changed: `models.py restyle <game>` |

## Limits changed from the research

- **G5**: "last LOD at most 15% of LOD0" dropped. With the 0.55 step it is implied at three levels and contradicts
  the two-level classes. LODs are required only from 300 triangles.
- **G6, G10 to G13, G16** are WARN for downloads: a scan's shells, UV layout and padding cannot be fixed without a
  rebake. Doubles count only inside one shell: separate shells may touch.
- **G8** counts convex edges only: a crease takes no highlight and needs no chamfer.
- **G13** band for unique textures widened from 0.8 to 1.25 to 0.7 to 1.42: texture sides are powers of two, so a
  narrower band has gaps no size can hit. An asset at its class texture cap passes below the band.
- **G15** is WARN in stylised mode: a style palette may sit outside the physical range on purpose. Built assets are
  clamped to 30 to 240 anyway.
- **G21** is measured by rasterising outlines on the three axes, not by rendering.
- **G22** is new: the style stamp. **G23** measures what the stamp only promises: a stamped download can still read
  as photo-sourced. Limits were set on the proof game: built kit assets measure 3 to 4 dE00 from the palette, a
  photo wooden crate 24.
- **G24** is new: G21 compares LODs with LOD0, which says nothing when LOD0 itself was cut from a dense scan.
- Hero self-intersection (part of G6) is not measured: kit-bashed shells intersect on purpose.
