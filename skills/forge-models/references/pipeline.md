# Pipeline

One path for every model, downloaded or built:

```
source (glTF from a library | a build script) -> Blender in the background
   -> FBX (LOD0..n + colliders) + PNG maps + sidecar .json     in Assets/Art/Models/<Kit>/
   -> gates (numbers) -> contact sheet (eyes) -> Unity import (materials, prefab)
```

No `.blend`, `.gltf` or `.bin` goes into `Assets/`. Build scripts live in `<game>/Art/Scripts/`. Downloads stay in
the machine cache (`~/.cache/unity-forge/models`, or `$UNITY_FORGE_CACHE/models`).

## Files of one asset

| File | What |
|---|---|
| `SM_<Kit>_<Name>.fbx` | meshes `..._LOD0`, `_LOD1`, ... and `..._col0`, `_col1`, ... ; Y up, 1 unit = 1 m, no node transforms |
| `SM_<Kit>_<Name>.model.json` | class, mode, LOD screen heights, collider types, material slots, measured size and triangles, style stamp, origin |
| `T_<Kit>_<Mat>_BaseMap.png` | sRGB colour (alpha = cutout when the source has one) |
| `T_<Kit>_<Mat>_Normal.png` | OpenGL (+Y) tangent normals |
| `T_<Kit>_<Mat>_Mask.png` | R metallic, G occlusion, B unused, A smoothness |
| `T_<Kit>_<Mat>_Emission.png` | only when something glows |
| `M_<Kit>_<Mat>.material.json` | the maps, kind (`unique`, `tiling`, `palette`, `sky`), tiling, sizes per platform, shader and overrides |

Kit and asset names are PascalCase letters and digits. A material slot in the FBX is named `<Kit>_<Mat>`; Unity maps
it to `M_<Kit>_<Mat>.mat`. A slot can name another kit's material (a downloaded surface on a built wall).

## The style profile, `Docs/ModelStyle.json`

`models.py style <game>` writes it from `Docs/ArtStyle.md`. Then you edit the numbers.

| Key | Meaning |
|---|---|
| `mode` | `stylised` or `realistic`: which triangle budget applies and how strict the albedo gate is |
| `platform` | `pc` or `mobile`: budgets and texture sizes |
| `texel_density` | px per metre on PC; mobile uses half |
| `palette` | hex colours. Coloured entries are hue families; grey entries tint the neutrals. Give it a wood, a stone and a metal tone (`style` proposes them) |
| `restyle.blur` | albedo low-pass, share of the texture side (0.01 = 10 px at 1k). Removes grime and noise |
| `restyle.detail` | how much of the removed detail is put back (1 = all, 0 = none) |
| `restyle.palette_mix` | 0 keeps source colours; 1 moves each region's hue and chroma fully to its palette colour (stylised default 0.8) |
| `restyle.keep_value` | 1 keeps the source's light and dark, 0 takes the palette colour's lightness; the move is `palette_mix x (1 - keep_value)` (stylised default 0.4) |
| `restyle.saturation`, `brightness`, `contrast` | grade |
| `restyle.gradient` | top-to-bottom lightening by height on the asset |
| `restyle.posterise` | lightness steps, for cel and flat styles |
| `restyle.smoothness_levels` | broad flat smoothness regions (0 = keep the source map) |
| `restyle.metallic_snap` | metallic to 0 or 1 (stylised default on): a scan's in-between metallic (a crate at 0.28) greys the base colour in URP |
| `restyle.normal_strength` | 1 keeps the normal map, 0 flattens it |
| `restyle.ao_in_albedo` | built assets: share of baked AO multiplied into the base colour |
| `material.shader`, `filter`, `floats`, `colors` | the Unity material override table: another shader, `point` filtering, any float or colour property |

From a guide's recipe to numbers:

| The guide says | Set |
|---|---|
| "remove grime and noise", "clean" | `blur` 0.008 to 0.02, `detail` 0.2 to 0.4 |
| "palette remap", "limited palette" | `palette_mix` 0.8 to 1, `keep_value` 0.2 to 0.5; add a wood, a stone and a metal tone in the palette's key (`style --add-tones`) |
| "soft top-to-bottom gradient" | `gradient` 0.08 to 0.15 |
| "broad roughness regions" | `smoothness_levels` 2 or 3 |
| "reduced normal", "bevels only" | `normal_strength` 0.3 to 0.6 |
| "flat colour", "cel", "posterised" | `posterise` 3 to 5, `normal_strength` 0, `detail` 0 |
| "pixel", "PS1", "low-res" | `texel_density` 64 to 128, `material.filter` `point` |
| "photoreal", "keep everything" | mode `realistic`, every restyle value neutral; grade only with `saturation` and `brightness` |
| a custom toon or lit shader | `material.shader` and its properties in `floats` and `colors` |

The three restyle levers: **texture remap** (the `restyle` block, applied in Blender), **texture-set swap** (a slot
that names another material, `K.material_ref`), **material override table** (the `material` block, applied in Unity).

## Build scripts: `model_kit`

`models.py build` puts `<forge>/tools/blender` on Blender's path. A script is `SPEC`, `K = kit.begin(SPEC)`, the
assets, `K.end()`. Units are metres, Z is up, a front faces -Y. Start from `example_kit.py`.

| Helper | Does |
|---|---|
| `kit.snap(v, grid)` | a number or vector to the grid |
| `kit.box`, `cylinder`, `lathe`, `prism` | parts, with real sizes |
| `K.palette({...})`, `pal.paint(part, name)` | named paints: hex, metallic, smoothness, emission |
| `kit.union(parts, name)` | one closed shell: no hidden faces, no two faces in one plane |
| `kit.join(parts, name)` | shells left separate (only when parts do not touch) |
| `kit.cut(obj, cutter)` | boolean difference |
| `kit.bevel_wn(obj, width, segments, angle, flat)` | chamfer convex hard edges, triangulate, weighted normals; `flat=True` for faceted styles |
| `pal.map_uvs(obj)` | palette UVs: one tiny texture for the kit, a height gradient per colour, lighter chamfers |
| `pal.bake(obj, name, size)` | unique UVs; base colour, AO, chamfer light, metallic, smoothness, emission baked with Cycles |
| `K.unique_px(obj, cap)` | the texture side that lands on the scene's texel density |
| `kit.uv_box(obj, metres)` | tiling UVs in metres, for a tiling material |
| `kit.uv_trim(obj, strips)` | faces onto the bands of a trim sheet |
| `kit.uv_unwrap(obj)` | Smart UV Project, one density, packed |
| `K.material_ref(kit, name)` | another kit's material for a slot |
| `kit.make_lods(obj, levels)` | edge-collapse levels; stops and says so when the collapse stalls |
| `kit.collider_box`, `collider_boxes`, `collider_hull` | one box, several boxes, a reduced convex hull |
| `K.export(name, obj, cls, material, lods, lod_objects, collider, pivot, static, uv, size_m, extra, shading)` | LODs, collider (`'box'`, `'hull'`, `'capsule'`, `('capsule', obj)`, a list), FBX, sidecars |
| `K.palette(paints, name, gradient, edge, props)` | `props`: extra material sidecar keys, e.g. `{'shader': 'Forge/TreeWind'}` |

Assets with moving parts and trees: `model_parts` (`import model_parts as parts`), in `references/moving-parts.md`.

Rules that the gates check:

- Pivot `base` (centre of the bottom) for props and walls, `top` for floors (the walked surface at height 0).
- `size_m` is the size you designed. A modular piece must match it to 1 mm, with two sides on the grid.
- Chamfer every convex hard edge of a non-flat style. An unchamfered slab fails G8.
- Under 300 triangles an asset needs no LOD. Over it, the class decides how many.
- A hidden object still occludes a bake: `K.export` removes what it exported.

## Visual QA loop

1. `sheet` after every build or get. Fixed cameras, so two rounds compare. `get` also prints each download's style
   numbers (median dE00 to the palette, grain, contrast); gate G23 holds them to the mode's limits.
2. Read the PNG. Write the verdict in the commit body or the design doc:
   ```
   QA verdict, round N: SHIP | SHIP WITH NOTES | FIX
   - Silhouette at eye level: ...
   - Shading (clay): chamfers read / razor edges / dents
   - Texture (final, checker): density even? seams? stretched squares?
   - LODs: pop or hold shape at their size? Collider (green) fits?
   Blockers: ...   Majors: ...   Minors: ...
   ```
3. Fix through `SPEC` or the profile. Run the same command again. Compare the same tiles.
4. The scene check is separate: `Scripts/forge.py shot`, then read `Logs/shots/<scene>.png`.
