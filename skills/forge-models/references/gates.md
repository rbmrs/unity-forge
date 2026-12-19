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
| G18 | Collider | one at least; within 5% of the render bounds (a tree: inside the mesh, on the trunk's base, at most 1.5x the trunk's width); convex at most 255 triangles | FAIL | FAIL |
| G19 | FBX round trip | triangles, size (1 mm), UV layers and slots equal what the exporter measured | FAIL | FAIL |
| G20 | Visual | the contact sheet, read by you: Blockers, Majors, Minors, one fix pass | you | you |
| G21 | LOD silhouette | IoU with LOD0 at least 0.92 at the level's switch size, three axis views; cutout materials by their alpha, box-filtered to the size each triangle has on screen. Foliage's farthest level, shown at most 0.1 of the screen: band IoU (a 1-px edge shift is no mismatch) at least 0.92, plain IoU reported | FAIL | FAIL |
| G22 | Style stamp | the asset was made under the current `Docs/ModelStyle.json` (mode, platform, density, palette, restyle, material) | FAIL | FAIL |
| G23 | Style measured | median CIEDE2000 of the used albedo texels to their nearest palette colour: stylised WARN over 6, FAIL over 10; realistic WARN over 15 | as left | as left |
| G23 | Grain, contrast | stylised: fine grain (median L* high-pass at 512 px) at most 1.5x the built kit's median (min 0.6), FAIL; L* spread at most 1.25x the built kit's largest, WARN | FAIL / WARN | FAIL / WARN |
| G24 | LOD0 against the source | a download's budget cut: at most 10x fewer triangles; silhouette IoU at least 0.95 (three axes); surface distance p99 at most 1% of the diagonal | - | FAIL |

Palette-mapped assets skip G10 to G13: their UV corners sit on colour swatches on purpose.

## Assets with moving parts (M1 to M6)

An assembly (`model_parts.Assembly`, `references/moving-parts.md`) is read back from its FBX with its hierarchy. The
G gates run on its parts: topology, normals and chamfers on each part's LOD0; UVs, textures and style on LOD0 as one
mesh (one atlas); budget, LODs, silhouettes and round trip on the level totals.

| # | Gate | Limit | Status |
|---|---|---|---|
| M1 | Rest pose | every node below the root: rotation 0 (0.01 degree), scale 1; meshes and colliders at their part's origin; each part's origin where the sidecar says (1 mm) | FAIL |
| M2 | Pivot | a hinge's origin on a corner of the part's hinge end (its thickness measured within 5 cm of that end), or `knuckle` metres out from it; a wheel's origin on its axle: 1 mm | FAIL |
| M3 | Wheel run-out | the spread of the largest radius in 16 sectors round the axle, on every LOD: 1 mm | FAIL |
| M4 | Colliders | one at least per shell and hinge; convex at most 255 triangles, a box 12; not past the render bounds by more than 5% (FAIL); short of them by more than 5% (WARN: handles and trim need no collision) | FAIL / WARN |
| M5 | Materials | at LOD0 at most 3 of the asset's own (atlas, glass, lights) and 2 shared kit materials (tiling, trim); one slot per part; glass transparent; lights emissive; interior and glass gone by the last LOD | FAIL |
| M6 | Opens clear | each hinge (with what moves with it) turned from closed to open in steps that move its farthest point at most 5 mm, and at the end, a BVH overlap test against every other part at each step: 0 overlaps; and it moves toward `towards` | FAIL |

The Unity import checks M1 and the Blender to Unity mapping again, measures each hinge's open sign, and fails a prefab
with more materials than the budget. The PlayMode gate (`Assets/Tests/PlayMode/Parts`) opens and closes every hinge
with `Physics.ComputePenetration` against the rest of the asset at every physics step; starts a part saved open, open;
stops a door at a CharacterController standing in its way (Blocked, the character not moved); drives every vehicle (at
least 4 m in 4 s on flat ground, upright, wheels turning), holds it under its top speed and turns it at full steer
without rolling; puts every tree on a terrain (with a control: the same meshes without a LOD Group must be refused).
Two editor steps finish the proof, because a batch test run has no graphics device and does not see the scene:
`PartsCheck.Lod --render` renders every prefab whose interior or glass drops out, near and far, with a forced-LOD0
control; `PartsCheck.Sweep` turns every hinge placed in the game's scenes against every other collider there (a door
that opens into a wall or a crate), at most 5 mm a step.

| Fails | Look at |
|---|---|
| M1 part origins | a part's pivot changed after a script edit: rebuild; never move nodes by hand |
| M2 | the pivot is inside the part, not on its edge; for a wheel, the mesh is not centred on `centre` |
| M3 | a wheel built off its centre, or a hub part that is not round |
| M5 | a part painted with two materials, or a fourth material: glass and lights take their own roles |
| M6 at 0 degrees | no gap at rest: leave 2 to 4 mm |
| M6 at 1 to 3 degrees, latch side | an offset hinge (`knuckle`) swings the latch edge out first by (knuckle + thickness)^2 / (2 x width): widen the latch-side gap |
| M6 past 90 | a door hinged on its face swings back into the jamb past 90: open 90, or move the axis out past the frame (`knuckle`) |
| M6 mid-way | a handle or trim in the sweep; the hinge on the wrong face (the part turns through its frame) |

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
| G17 on a download | `get` merges extra slots into one atlas; it refuses a slot whose faces repeat a texture across UV tiles |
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
  clamped to 30 to 240 anyway; in realistic mode `get` fits a scan's albedo into the range by a smooth curve (darks
  lifted, brights compressed, order and detail kept) only when at most 5 % of the used texels are outside; further
  outside it is left as it came and G15 fails it. The row shows the source share. Texels a cutout's alpha hides do
  not count.
- **G18** shows a WARN row when a download's hull stayed over 255 triangles and `get` used boxes by height band.
- **G3, G4, G5** for a `backdrop` sidecar (`model_sets.backdrop`): no grid, a hero prop's budget, no LODs; it is only
  ever seen far past the walls.
- **G21** is measured by rasterising outlines on the three axes, not by rendering.
- **G22** is new: the style stamp. **G23** measures what the stamp only promises: a stamped download can still read
  as photo-sourced. Limits were set on the proof game: built kit assets measure 3 to 4 dE00 from the palette, a
  photo wooden crate 24.
- **G24** is new: G21 compares LODs with LOD0, which says nothing when LOD0 itself was cut from a dense scan.
- Hero self-intersection (part of G6) is not measured: kit-bashed shells intersect on purpose.
- **G18** for trees: the collider is the trunk only (things pass through branches and leaves), so it is held inside
  the mesh and on the trunk's base instead of to the render bounds.
- **G21** draws a cutout material by its alpha: a leaf card's quad is not what a player sees. Without it a card tree
  fails on geometry that never renders.
- **G21** on the farthest level of foliage (cutout materials at least half of LOD0's surface) that the LOD Group shows
  only at 0.1 of the screen height or less (108 px): a pixel in one outline only is no mismatch when the other outline
  is within 1 px of it (4 neighbours, at the gate's own size for that level). At that size a leaf is a few pixels wide,
  so a 1-px edge shift costs plain IoU 0.85 to 0.90 on a level a player cannot tell from LOD0 (#20). The limit stays
  0.92; the plain IoU is an INFO row next to it. Missing or moved leaves still count in full: on fern_02 the band
  fails a far level with half its leaves deleted (0.71) or shifted 2 px (0.88). Nearer levels and everything else keep
  the plain rule.
- **G7, G8** with the kit's `bevel_wn`: concave edges sharper than 60 degrees stay hard (weighted normals no longer blend
  a wall into the floor it meets), and faces are wound outward again after its sliver clean-up.
- **M1 to M6** are new (the moving-parts research, section 6). M4 "short of the render bounds" is WARN, not FAIL: a
  door's handles and trims carry no collider on purpose.
