# Budgets

Starting points from published guides, not laws. `tools/blender/model_kit.py` holds the same numbers (`BUDGETS`,
`TEXTURE_PX`, `LOD_LEVELS`, `MATERIAL_SLOTS`, `SIZE_M`); the gates read them.

## Per asset

| Class (`--class`) | Examples | LOD0 tris: PC stylised | PC realistic | Mobile | Largest texture PC / mobile | Reduced LODs | Material slots | Longest side |
|---|---|---|---|---|---|---|---|---|
| `small_prop` | bottle, can, book | 500 | 800 | 300 | 1024 / 512 | 1 | 1 | 0.03 to 0.6 m |
| `medium_prop` | crate, barrel, chair | 2,000 | 3,000 | 1,000 | 2048 / 1024 | 2 | 1 | 0.3 to 1.6 m |
| `large_prop` | shelf, car wreck, machine | 5,000 | 15,000 | 3,000 | 2048 / 1024 | 3 | 2 | 1 to 6 m |
| `hero_prop` | the focal object, seen close | 8,000 | 25,000 | 5,000 | 4096 / 2048 | 3 | 2 | 0.1 to 8 m |
| `modular` | wall, floor, door frame, 2 to 4 m | 500 | 2,000 | 300 | 2048 / 1024 | 1 | 2 | 0.5 to 8 m |
| `rock` | boulder, cliff piece | 3,000 | 10,000 | 800 | 2048 / 1024 | 2 | 1 | 0.2 to 12 m |
| `tree` | trunk and canopy | 3,000 | 30,000 | 3,000 | 2048 / 1024 | 3 | 2 | 1 to 40 m |
| `bush` | bush, grass clump | 300 | 2,000 | 200 | 1024 / 512 | 1 | 1 | 0.15 to 3 m |

- Reduced LODs are needed only from 300 triangles in LOD0. Each level has at most 0.55 of the one before.
- LOD Group screen heights: 1 reduced level 0.35 then culled at 0.02; 2 levels 0.5, 0.15, 0.02; 3 levels 0.5,
  0.25, 0.1, 0.02.
- `get` reduces a download's LOD0 to the budget by edge collapse and says so. Look at the sheet afterwards.
- A scan at twice the budget usually survives the cut. At ten times it does not: pick another asset. `search`
  marks such assets TOO DENSE, and gate G24 fails a LOD0 cut more than 10x or one that lost its silhouette.

## Texel density

| Camera | px per metre (PC) |
|---|---|
| First person | 1024 |
| Third person | 512 |
| Top down, strategy | 128 to 256 |
| Phone | half of the PC value |

- One density per scene. A hero prop may reach twice it.
- A unique texture's side is a power of two, so density moves in steps of two: the gate accepts 0.7 to 1.42 times
  the target. A tiling surface is continuous: 0.8 to 1.25.
- Side for a uniquely unwrapped asset: `density x sqrt(surface m2 / UV fill)`, to the nearest power of two.
  A 0.9 m crate, 5.6 m2, at 512 px/m needs 2048. `K.unique_px` and `get` do this sum.
- Tiling: `side = density x metres covered`. A 2 m concrete tile at 512 px/m is 1024 px.
- The repo holds the PC size. Android imports at half through a platform override, so a phone build needs no
  second file.
- Memory: 2048 BC7 with mips is about 5.3 MB; 2048 ASTC 6x6 about 2.5 MB. A palette texture is 32 KB.

## Per view

| | Phone (forge-mobile) | PC (proposed) |
|---|---|---|
| Triangles | 500,000 | 3,000,000 |
| Draw calls | 700 | 2,500 batches |
| Texture memory | 1 GB | fit the target GPU |

- One material per kit where the style allows (the palette). The SRP Batcher then batches the whole kit.
- At most one transparent layer. On a phone, overdraw from alpha cards costs more than triangles.
- Measure in a development build: `ProfilerRecorder` for "Triangles Count", "Draw Calls Count", "SetPass Calls Count".

## Real-world sizes

Door opening 0.9 to 1.0 m wide, 2.0 to 2.1 m high. Storey 2.7 to 3.5 m. Step riser 0.15 to 0.19 m. Table 0.70 to
0.78 m. Chair seat 0.40 to 0.50 m. Counter 0.9 m. Oil drum 0.6 m across, 0.9 m high. Player capsule 1.8 m.
