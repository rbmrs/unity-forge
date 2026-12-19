# Outfits, hair and held props

`characters.py add` dresses a pack's base body (the default `ubc`) unless `--outfit none`. Nothing to ask the person
first: the outfit comes from the art style the game already chose.

```
python3 "$C" dress <game> [--name Player] [--genre <g>] [--outfit <theme>] [--weapon <kind>] [--style <id>]   # look first
python3 "$C" add <game> --genre <g> --tier m [--outfit auto|<theme>|none] [--weapon auto|<kind>|none] [--style <id>]
```

## How the outfit is chosen

- **Theme.** Words call a theme, weighed by where they stand: the game's own `Docs/Design.md` (its feel intent and
  its setting, art and story sections) x4, the style's name x3, its settings x1, its moods x0.5
  (`docs/art-styles/styles.json`). Themes: `soldier` (war, military, trench ...), `frontier` (frontier, western,
  countryside ...), `steampunk` (steam, Victorian, clockwork ...), `knight` (medieval, castle, gothic ...), `mage`
  (magic, mystic, temple ...), `hero` (near-future, space, sci-fi, alien ...), `noir`, `street` (urban, rooftops,
  housing estate ...), `survivor` (horror, derelict, fog ...), `martial` (kung fu, dojo, monk ...), `explorer`,
  `casual`. Under 2 points the style's family decides (toon, painterly, retro, fine art: explorer; anime and sci-fi:
  hero; craft and graphic: casual; noir: noir; architecture: street). `--outfit <theme>` overrules it. Over the 100
  styles: explorer 39, casual 14, knight 11, hero 10, street 9, noir 5, survivor 4, mage 3, soldier 2, frontier 1,
  steampunk 1, martial 1.
- **Variant.** The game's seed picks the body (male or female; every character of a game shares it, because the
  characters share clip files and a clip's footstep events are measured on one body). A seed from the game's and the
  character's names picks the parts (a coat
  or a vest, a helmet, hat or hood, gloves, a bag, pockets), their cut (sleeve length, bagginess, boot height, coat
  length), which palette colour goes where, the skin tone (a tint over the pack's skin texture), the hairstyle and its
  colour, a beard. Layers that touch are kept apart in lightness; cloth near the chosen skin's colour moves away from
  it (a skin-coloured shirt read as a bare chest).
- **Large parts muted.** In every style, trousers, a tunic, a coat, a robe, sleeves, a hood and a hat keep at most
  0.2 of saturation (HLS), and all but a shirt or sleeves at most 0.62 of lightness: the palette's saturated accents go
  to trim and small parts (magenta breeches under mustard sleeves made a knight garish; a pale hat read unfinished).
- **Mood.** A noir hero, or a style whose moods are sombre (brooding, melancholic, tense, grim, oppressive ...), wears
  the palette's colours with most of their saturation gone (noir keeps 22 %, a sombre mood 45 %; small parts keep
  more), coats, trousers and hats darker: a tech-noir palette's neon orange made a detective's coat a safety vest.
- **Modelled parts.** With the outfit pack seeded (`characters.py seed mcof "<Modular Character Outfits - Fantasy
  zip>"`), a knight, a mage and an explorer whose setting is a fantasy wild (wilderness, forest, ruins, mountains,
  castle, myth ...; not a jungle, a desert, a city) wear Quaternius' modelled parts: the ranger's (or, for 40 % of
  knights, the peasant's) breeches, boots, sleeves, tunic, belts, and by seed bracers, a pauldron, a hood; generated
  pauldrons and greaves over them (a knight), a hat or a bag (an explorer). One texture set per hero.
- **Kitted themes.** Frontier, survivor, steampunk and a non-fantasy explorer also wear the pack's breeches, boots,
  sleeves and tunic (belts and bracers with the ranger kit), recoloured from the style's palette as above:
  frontier and explorer the ranger's 60 % of the time, else the peasant's; steampunk and survivor always the ranger's.
  Generated parts sit over them: a hat, goggles, a bag or kneepads. Their generated shells scored 22 to 35 % of a
  pack outfit on detail and 59 to 60 % on relief (gate C31); the pack parts score 83 to 128 %. Other themes
  (street, noir, hero, casual, soldier, martial) still wear generated shells only.
- **Painted detail on shells (#18).** Each shell paints the texels its own cut faces cover, inner layers first, so a
  colour edge follows the smooth cut line, not the body's faces. On top, from the body point under each texel:
  ribbed or turned bands at the open edges (wider than the tape), seams with top-stitching, twill, knit or leather
  grain and folds (elbows, backs of knees, a stacked hem, a loose hem) in the normal map (less grain in toon, flat
  and retro styles); jeans (side seam, front and back pockets, fly, fade) or track pants (two stripes); a jacket's
  zip, slanted welt pockets and, on street and casual heroes, a yoke and upper sleeves in a colour apart, a band under
  it, ribbing in that colour; a tee's chest print; a tucked shirt's placket, buttons and breast pocket. Trainers
  (plastic boots) get a 2.6 cm sole apart from the upper and laces across the instep; ankle and mid boots get laces.
  Street heroes: 72 to 139 % of the pack outfit on detail, 83 to 98 % on relief (were 23 to 66 % and 49 to 52 %).
  A beard on dark skin takes a dark hair colour. Still skin-tight: a drape over the hollows of the chest and seat
  moved the cloth-through-cloth check up to 2.1 cm, so it is not in.
- **No two heroes alike.** Each hero is a set of features: body, skin tint, hair, held prop, each part with its cut,
  each part's colour quantised to 4 levels a channel. While another spec under the games folder shares 80 % of them,
  the seed is drawn again (the report says how many times).
- **Held prop.** The theme's prop for the genre (`--weapon` overrules): soldier, frontier, hero and noir a pistol
  (a revolver for frontier, steampunk, noir), knight a sword, mage a staff, steampunk and explorer a tool (a wrench or a
  pick), survivor a lantern, street, martial and casual empty hands; a platformer or a casual game holds nothing unless
  the theme says so. A prop rests where it is carried and comes to the hand only while an attack, shoot or reload
  state (tag `Use`) plays: a pistol in a holster on the right hip (out of sight inside a coat), a sword or a staff
  across the back (`BackSocket`, 11 cm off the clothes: a blade's grip over the right shoulder, a staff across
  the shoulder blades, 22 degrees off level: lower and steeper, a jog brought the left buttock 2.6 cm into it), a tool hanging on the left thigh (`BeltSocket_L`). The
  default hit and death clips are unarmed: with a sword in the hand, Hit_Chest swung its hilt 4.2 cm into the chest
  and Death01 4.8 cm. A lantern stays in the hand.
- **Not dressable.** `--outfit <theme>` or `--weapon <kind>` on a model under `Assets/` (or a rig with no outfit set)
  stops with a clear error. Without Blender the body stays bare (`preset: none`, so C27 fails it) with empty hands, and
  a phone game still gets the lighter body.

## What the attack plays

| Held | attack | combo (tier s) | grip pose from | slots taken away |
|---|---|---|---|---|
| none, lantern | Punch_Jab | jab, cross, jab | Idle_Torch_Loop (lantern) | shoot, reload, draw, holster |
| sword, tool | Sword_Attack | none (one sword clip) | Sword_Idle | attack_2, attack_3, shoot, reload ... |
| staff | Spell_Simple_Shoot | none | Sword_Idle | attack_2, attack_3, shoot, reload ... |
| pistol | Pistol_Shoot | none | Sword_Idle (Pistol_Idle_Loop's little finger stays open: C29 failed it) | attack_2, attack_3 |
| rifle | Pistol_Shoot | none | Pistol_Idle_Loop | attack_2, attack_3 |

An empty hand never swings a sword. `--slot attack=<clip>` still wins. A rifle in the theme goes on the back (a
soldier's), not in the hand: the default pack has no two-handed clips.

## How a part is made (tools/blender/char_dress.py)

- **Shells** (shirt, trousers, boots, gloves, vest, jacket, coat, hood, plates): the body faces of a region, **cut
  along smooth surfaces** (planes for hems and collars, the arm's length for sleeves and cuffs, a sphere for armholes, a
  V for openings, an ellipse for a hood's face: every edge is clean, never the stair of the body's faces), pushed out
  along the body's normals, smoothed until the anatomy is gone, pushed out again to keep a gap over every layer under
  them. Each shell vertex keeps the **weights of the body point it grew from** (interpolated along a cut), so layers
  keep their order in every pose. Each open edge gets a hem back to the surface under it and a trim tape over it in a
  darker colour; the tape widens into lapels at a jacket's opening, cuffs at sleeves, a band at a boot's top. A coat
  ends at the hip, as a jacket does (a skirt below it failed C28 whatever its weights: on the pelvis the thighs
  swung through it, on the thighs the calves did in a squat, at the sides the arms); a belt under a coat is left out.
  The skirt code stays for a `length` of `thigh` or `knee`. A boot's foot is lofted from the heel to the toe. Collars stop at a plane under the skin the head carries.
  An inner layer stays 3.5 cm in under a front opening, so what shows there is its own smooth region. The outfit's
  materials draw both faces (`_Cull` 0 in the restyle rows): an open or inward hem shows the cloth's inside. Gate C32
  renders the dressed body two-sided over a key colour and fails a hole straight through it over about 1 cm
  (`Logs/characters/<Name>_seethrough.png`). It still fails today's outfits (#26): smoothing pulls an open edge (a
  hood's yoke, a collar) in by a few cm along its loop, and the body and inner layers under that strip are deleted
  with nothing over them. The file is written in triangles (C32a).
- **Bands** (belt, straps, sash, scarf, goggle strap): rays onto the outer surface around an axis, weights from the
  body faces of their own zones. **Solids** (buckles, pouches, pockets, bags, hats, helmets, goggles, a gun on the
  back): small meshes, rigid on one bone or one blend of weights.
- **Hiding.** Body faces under a shell, and a shell's faces under an outer shell, are deleted except the ring under
  each edge: nothing under a layer can come through it.
- **Two materials, two meshes.** `Body` keeps the skin material; `Outfit` holds clothes, hair (the pack's hair texture
  tinted), eyes, eyebrows and swatches for solids and props in one 2048 atlas with a metallic and smoothness map. The
  restyle rows for both are written into the spec ahead of any `--restyle` rows (`--color` still comes first). Cloth
  and leather stay rough (roughness 0.8 or more); only plastic, metal and glass shine. A normal map from a height
  field adds folds, weave and seams (the edges of the body's UV islands) on cloth, grain on leather and wood, strands
  on hair.
- **Hair.** The pack's eight hairstyles, rigged to the head bone (`seed ubc` keeps them in the cache `ubc-parts/`).
  None under a hood, only a buzz cut under a helmet or a hat (nothing comes through a crown).
- **Headgear.** A helmet is a dome cut by a plane that rises to the front, with a rim and a chin strap; a hood has
  volume at the back and over the top and a smooth face opening.
- **Props.** One FBX each, origin at the grip, its mesh axes the socket's: +Y along the grip out of the thumb side of
  the fist, +Z where the knuckles point (a barrel). The builder sets the prop's own rotation to identity on its
  socket and leaves the importer's axis conversion off.

The build is cached per recipe (`<cache>/characters/ubc-dressed/<hash>/`, with `preview.png`, the Blender picture
copied to `Logs/characters/<Name>_dress.png`, and `seethrough.png`, gate C32's sheet), about 8 s the first time. A phone game gets the dressed body through
`char_lite.py` (fingers merged, decimated to 80 % of the class budget).

## Modelled parts (an outfit pack: `mcof`)

`garment()` in char_dress.py takes one FBX of the pack (made for the Universal Base Characters' rig, on the slimmer
"Regular" body, which the Standard zips do not ship):

1. **Moved to this body.** Each bone's rest on the pack's body, then on this one (`M = this rest . pack rest^-1`),
   through the part's own weights (linear blend skinning): a sleeve follows a longer arm, a boot a bigger calf.
2. **Pushed out** of the body and of each layer under it, one at a time (against their union, a point between the body
   and the breeches found the body nearest and stayed under the breeches), 4 mm off; the push is spread over the part
   (smoothed as a field) so its modelled folds, seams and buckles stay.
3. **Weights from the body under it**, with the three body points the check carries it with (barycentric), so C28's
   follow test holds; over another part of the pack it takes that part's weights and points (breeches and a tunic's
   flaps move as one). A generated layer over a part (a pauldron over a tunic) does the same.
4. **Hiding.** Body faces under it go (a ray out along each face's normal meets it within 6 cm), all but the ring
   under its edges; a part's faces under an outer layer go when every corner is covered and they lie more than 4 cm
   from that layer's open edges.
5. **A tunic opens at the front** below the belt (`open_front`: a V cut along a smooth line by the clip the generated
   layers use): the two edges of its slit, each carried by its own thigh, crossed over the crotch in a walk (2.4 cm).
6. **Restyled.** The second material, `Garment` (`Dressed_Garment.png`, `_N`, `_MS` from the pack's ORM), 2048 square:
   in each part's own UV islands (an island one tile over counts; texels two parts share keep the first's colours)
   the texture's colours are grouped into materials (one hue at several shades is one material: a dark green is
   still green); the biggest takes the part's colour, the next its trim, the rest its detail colour, the texture's
   light and shade kept; metal (the ORM's metallic) takes the metal colour; a little of the occlusion goes into it.

C27, C28 and C29 judge it as any outfit. The manifest entry names each part, its file and the pack (CC0 1.0).

## In the game

- `Assets/Characters/<Name>/Outfit/`: `<Name>.fbx` (the dressed body), `Dressed_Outfit.png`, `Dressed_Outfit_MS.png`
  (with modelled parts also `Dressed_Garment.png`, `_N`, `_MS`),
  `<Name>_<Prop>.fbx`, `<Name>.dress.json` (the recipe). Manifest: one entry `... dressed: <Name>` with `parts` (each
  part, its source and licence); the spec's `outfit` holds the same, the skin materials and the check's numbers.
- The prefab: sockets `HandSocket_R` and `HandSocket_L` under the hand bones, placed in the hollow of the fist the
  grip clip makes on this body (halfway from the middle and ring knuckles to their curled tips), `HolsterSocket_R` on
  the right thigh or `HolsterSocket_C` (hidden) on the chest for a holstered pistol, each prop on its socket, and
  `CharacterGear`: `Hold(prefab, socket)`, `Drop(socket)`, `Socket(name)`, `Held(socket)`, `Draw()`, `gripWeight`,
  `holsterDelay`. While a hand holds something its fingers take the grip pose after the Animator; a holstered prop
  comes to the hand while a state tagged `Use` plays (the builder tags attack, shoot, reload, melee). Swap the
  controller with the prop (`characters.py override --slot attack=Sword_Attack`).

## Gates

C27 (dressed), C28 (the outfit deforms cleanly), C29 (the prop stays in the hand): references/gates.md.

## Known limits

- No cloth simulation, so no long skirt or coat tail (C28 fails one in a jog, a squat or a fall); a deep crouch or a roll still folds cloth into
  cloth near the hips (C28 gates it at 2 cm).
- One hand holds; the other hand is free. No two-handed grip (a rifle in the hands) until a pack brings those clips.
- A phone body has no finger bones: the prop rides on the socket without a grip pose (C29 skips the finger test).
- A generated outfit is smoothed body geometry: no modelled folds (its normal map paints some). The modelled parts
  cover the fantasy themes only (the Standard zip holds a ranger and a peasant); other themes stay generated.
