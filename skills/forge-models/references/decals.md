# Decals and gore

Blood, gore and other marks are URP decals: a `DecalProjector` box that paints what lies inside it. Hand-rolled
projectors go wrong in four ways, all seen in games: a box face on a surface (the edge blinks), two projectors on one
spot with the same draw order (which one wins changes from frame to frame), a box far deeper than the mark (it paints
through the wall and onto the floor below), and a colour the grade turns into something else (blood that reads navy).
The helper and the check below stop all four.

## Set up (once, and after every art-style change)

```
python3 Scripts/forge.py step --method <Project>.EditorTools.Render.RenderPackSetup.Apply
python3 Scripts/forge.py step --render --method <Project>.EditorTools.Decals.DecalSetup.Apply
```

`DecalSetup.Apply` (needs `--render`: it measures):

- puts URP's Decal Renderer Feature on the renderer (`RenderPackSetup.Decals`). **DBuffer** when the pack's surface is
  URP Lit on a desktop: the decal joins the surface data before lighting, so the surface's own light, shadows and
  normal map shade it. **Screen Space** for the Forge style surface (`Forge/Style Lit` does not read the DBuffer, so a
  DBuffer decal would not show on it) and on every phone (no depth-normals prepass; the cheap path on tile GPUs).
  Albedo and normal only, 60 m draw distance. A game without decals gets no feature and pays nothing;
  `RenderPackSetup.Apply` keeps it configured once the set exists.
- measures the blood colour on screen through the pack: a 1 m test decal on a floor in the palette's middle tone,
  under the pack's sun, ambient, camera fill, Volume and style pass. The start is the guide's palette red (else
  `#6b0f0c`). The mean on-screen OKLab hue must lie between 5 and 50 degrees (red is 29; navy is 264), chroma at least
  0.035 (less on a darker screen), lightness at least 0.12. When it does not, the albedo turns against the drift, gains chroma and lightness, and
  is measured again (8 renders at most); the step fails when no sRGB albedo gets there. Art style 029: `#7D1F1A`
  passes as it is (hue 22.3, chroma 0.063, L 0.181). The chroma floor is lower on a darker screen (0.035 from L 0.18
  up, scaled down below it, never under 0.012): a correctly red decal in a dark corner cannot carry more.
- generates the textures (procedural, so CC0 by construction) baked in that colour, 512 px, into
  `Assets/Art/Decals/Textures/Blood_<kind>.png`: sRGB, mipmaps with a transparent border mip, clamped, trilinear,
  anisotropic 4, a transparent border of 1/32 of the side.
- writes one material per kind (`Shader Graphs/Decal`, no normal change) with its own draw order, and the set
  `Assets/Art/Decals/Resources/ForgeDecals.asset`.

| Kind | Size | Draw order | Use |
| --- | --- | --- | --- |
| `pool` | 0.9 m | 0 | a puddle on a floor |
| `smear` | 0.7 m | 1 | a dragged streak (not turned at random) |
| `splat` | 0.5 m | 2 | a hit on a floor, wall or prop |
| `spatter` | 0.6 m | 3 | a spray of drops |
| `drip` | 0.5 m | 4 | runs down a wall (not turned: its top stays up) |
| `gore` | 0.45 m | 5 | a splat with dark clots |

## Place (editor step or play)

```csharp
using <Project>.Decals;                                // the __PROJECT__.Decals assembly (auto-referenced)
ForgeDecals.Place(point, normal, "splat", size: 0.6f, surface: wall.transform);
ForgeDecals.PlaceOnHit(hit, "spatter");                 // a RaycastHit: on the collider it hit
ForgeDecals.Place(point, normal, "pool", relief: 0.08f); // rubble: the bumps stand 8 cm out
```

What it does for you:

- the box reaches `FrontFor` (the relief plus 1.37 cm, at least 3.37 cm) in front of the surface and `BackFor` (a fifth
  of the footprint, 3 to 25 cm, plus the relief and 0.71 cm) behind it. The odd millimetres keep a box face off
  geometry built on a 1 cm or 10 cm grid (a kerb, a ground patch). Scale invariant, so a scaled parent changes nothing.
- angle fade from 55 to 80 degrees: no streak down a perpendicular wall, nothing on a back face.
- no overlap of one draw order on one plane (normals within 10 degrees, 3 cm apart): a decal whose centre falls inside
  another's footprint grows that one (merge); one that only touches the edge moves off it, by no more than its own
  radius, else it merges. A grown decal takes in every neighbour of its order it then meets; when that would pass 3 m it
  does not grow at all. So the helper never makes an overlap the check fails. Kinds with different draw orders (gore on
  a pool) may overlap: the order between them is fixed. Footprints are circles round the square's corners, so a turned
  square never overlaps.
- the box is never deeper than the footprint; the smallest decal is 8 cm, so its box still holds the front reach and
  2 cm behind the surface.
- the turn about the normal comes from `seed` (else the point): the same placement looks the same every run.
- a `ForgeDecal` component on each projector records the surface, kind, size and box; `ForgeDecal.All` lists them.

Your own decal material (a scorch, a footprint): `ForgeDecals.Place(point, normal, material, size, kind, spin,
surface, seed, relief)`. Give it a draw order of its own (`_DrawOrder`) when it may sit under blood.

## Check (before every build)

```
python3 Scripts/forge.py step --render --method <Project>.EditorTools.Decals.DecalCheck.Run
FORGE_DECAL_SCENES=Assets/Scenes/A.unity,Assets/Scenes/B.unity python3 Scripts/forge.py step --render --method ...
```

Every enabled build scene (or the listed ones). The tracer runs it after the shot (`check-flicker`). FAIL (exit 1):

| Row | Fails when |
| --- | --- |
| `thin` | a box under 2 cm deep |
| `deep` | a box over 0.5 m deep, or deeper than its footprint |
| `face` | a box face within 2 mm of a surface it covers (the rbmrs/jogos-mortais#7 flicker) |
| `overlap` | two projectors on one plane overlap with the same draw order |
| `material` | no material, not a decal shader, or a base map without mipmaps, not clamped, or not sRGB |
| `feature` | decals in the scene and no active Decal Renderer Feature |
| `zfight` | two renderers with facing triangles within 1 mm on one plane overlapping more than 4 cm2, different materials |
| `unstable` | over 0.01 % of a view's pixels change when the near and far planes move 2 % or the camera moves 0.5 mm |
| `hue` | a blood decal (material under `Assets/Art/Decals`) whose on-screen OKLab hue leaves 5 to 50 degrees, or chroma under the floor for its lightness |

The z-fight scan puts every triangle in a 2 m world grid and tests pairs in a cell by their bounds, plane and normal before it measures the overlap (no normal buckets: near-equal normals are never split); the row's `zfight_ms` is its time. Two faces that both look down (bases on the ground) or that share a material are warnings, listed in
`Logs/decal-check/<scene>-zfight.txt`. The render views: the scene's main camera and a close view of each decal (8 at
most), post-processing and anti-aliasing off for the stability frames, the pack's post on for the hue. Moving the near
and far planes moves nothing on screen; only depth precision changes, so any pixel that changes is a fight. Pixels that
change between two identical frames (wind, noise) are left out, and so are lines one or two pixels wide (where a wall
meets the ground). Look at `Logs/decal-check/<scene>-<view>.png` and `-unstable.png` (unstable pixels in red).

What each part catches, measured in a tracer game (style 029): the scan finds overlaps, thin boxes and 0.5 mm quads
that render steadily at a 2 m view (float depth hides them there, not at 50 m); the render finds a zero-depth box
blinking over 4.9 % of its view. A clean scene with seven decals: no FAIL row, 0 unstable pixels in every view, hue 22.9
to 26.4.

## Do not

- Place a `DecalProjector` by hand with its box face on the surface, or two on one spot with one material.
- Use a decal texture that repeats or has no mipmaps (the edge texel smears along the box; far marks shimmer).
- Tint blood by eye under the grade: run `DecalSetup.Apply` again after any art-style change.
- Leave the player standing in a deep box: a floor decal paints feet that stand inside its front reach (3 to 5 cm).
