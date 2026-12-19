# Gates for characters and clips: Blender (C1 to C12), Unity (C13 to C31)

`blender -b --factory-startup -P tools/blender/char_gates.py -- <file> --class hero|npc|crowd --platform pc|mobile`
prints this table as PASS / FAIL / SKIP. Exit code 1 = a gate failed, 2 = bad input or a crash (one line, or a
traceback). `char_measure.py` gives the numbers behind it; `char_sheet.py` gives the picture. Never loosen a gate to
pass: fix the asset, or change the number here for every game.

**Status:** **BA** = validated on the blender-animator benchmark (Mixamo mocap, cinematic shots). **P** = a proposal,
not tuned yet.

| ID | Checks | Threshold | How it is computed | Status |
|---|---|---|---|---|
| C1a | Object transforms | `.blend`: scale 1, rotation 0 on armature and meshes. Imported file: uniform scale | world matrix of each object | P |
| C1b | Height | 1.5 to 2.0 m (`--height-range low,high`) | rest pose, lowest to highest vertex | P |
| C1c | Rest pose on the ground | lowest vertex within 0.5 cm of the origin plane | rest vertices against the armature origin | P |
| C1d | Origin under the body | hips within 10 cm of the origin, top view | rest pose hips (unknown rig: box centre) | P |
| C1e | Facing | −Y within 10° (Unity +Z). FBX: skipped, its front axis depends on the exporter | up × (left to right hips and shoulders) | P |
| C1f | Clips keep the rest transform | a clip that keys the armature object starts at its rest transform | armature world matrix at clip frame 0 against rest | P |
| C2 | Triangles | pc 60k / 25k / 8k, mobile 15k / 5k / 1.5k (hero / npc / crowd) | bound meshes; `_LODn` and hidden meshes left out | P |
| C3 | Bones | pc 150 / 150 / 60, mobile 50 / 30 / 15 | bones that hold a vertex weight | P |
| C4a | Influences | the 4 largest weights (2 for a mobile crowd) hold ≥ 90 % of every vertex. Also prints how far the cut moves a vertex | sorted vertex weights, normalised; the cut skinned on up to 30 frames per clip | P |
| C4b | Unweighted vertices | 0 | vertices with no bone weight | P |
| C5 | Humanoid bones | the 15 bones Unity Humanoid needs, each limb an unbroken chain | `rigmap.py` | fixed |
| C6 | Rest pose | T-pose: upper arms and thighs within 5°. `--a-pose`: arms 20° to 60° down | joint to joint vectors | P |
| C7 | Deformation | limb keeps ≥ 0.85 of its volume at elbow 120°, knee 120°, shoulder 90°, hip 90° | linear blend skin in numpy, volume of the triangles the turning bones pull | P |
| C8a | Loop seam, rotation | ≤ 2° | largest joint rotation, first frame against last | P |
| C8b | Loop seam, position | ≤ 1 cm | largest joint distance, root travel taken out | P |
| C8c | Loop seam, pop | < 8 × the joint's median | acceleration of hips, head, hands, feet on the two wrap frames | P |
| C9 | Foot slide | loops and root-motion one-shots: < 2 cm per contact (`--slide-cm`) | planted ball of the foot against the ground model (below) | BA |
| C10a | Ground | lowest vertex ≥ −0.5 cm while a foot is planted | skinned vertices against the origin plane | BA |
| C10b | Planted foot height, loops | ≤ 1 cm above the ground | lowest vertex of the planted foot | P |
| C11 | Pops, loops | < 8 × the joint's median | largest frame-to-frame acceleration inside the clip | BA |
| C12a | Frame rate | every clip at `--fps` (30) | FBX: the file's rate. glTF: the rate its keys fit | P |
| C12c | Whole gait cycles | moving loops: left contacts = right contacts ≥ 1 | contact runs per foot | P |

Not built here: C7 self-intersection, C12 clip names and length classes (they need the game's slot table).

## How a clip is read

- **Class.** Loop or one-shot from the name: `loop` / `cycle` first, then a one-shot word (`attack`, `hit`, `death`,
  `jump`, `start` ...) or `A_To_B`, then a gait word (`idle`, `walk`, `run` ...), then a weak one-shot word (`to`,
  `use`, `open`, `end`, `fire`, `draw`, `turn`, `block`): `Block_Idle` is a loop. No word: the seam decides. A clip
  that does not move is a `pose`. `--loop` and `--oneshot` overrule it. In place or root motion from the travel of
  the root bone (the hips when no root bone moves).
- **Slot.** A Blender 5 action can hold several slots. The clip is the slot that keys the most bones of this
  skeleton (at least half of the bones it keys); its length is that slot's keys. A note names a dropped second rig
  slot, and an action that keys only object channels.
- **Object transform.** A clip that keys the armature object (UAL does) and starts away from the rest transform is
  measured as if it started at rest; a note and C1f say so.
- **Contact.** The ball of the foot (toe bone head) is within 1.5 cm of its lowest height for 2 frames or more, and
  the foot is near the ground. In an in-place loop, a frame the ball reaches by stepping against the ground's
  direction is swing: a low swing (a crouch walk) is not a contact.
- **Ground model.** Root motion and one-shots: the ground is still, the planted ball must not move. In-place loop:
  the ground runs backward at one constant speed, the median speed of the planted balls. That speed is the clip's
  `root_speed_mps`: use it as the blend threshold. Slide is the distance from that track, per contact.
- **One-shots** get no loop gate and no pop gate (a hit reads as a pop). Foot slide is gated on root-motion one-shots
  only; an in-place stance change reads as a slide. Look at the sheet.
- **Pops.** The joint's median has a floor: 0.10 cm per frame² for hips and head, 0.25 for hands and feet. A planted
  foot is judged against its swing. Without both, every gesture after a hold is a pop.
- **Size.** The centimetre rules are for an adult. Outside 1.5 to 2.0 m, lengths are scaled to a 1.80 m body.
- **Unknown rig.** Size, triangles, bones, weights, clip length, loop seam and pops still run. C1b, C1e, C5 to C7,
  C9, C10 and C12c are skipped, and the report says so.
- **Notes** flag a loop with no contact (its speed 0 is not measured), and an in-place one-shot whose hips end far
  from the start (Unity Humanoid takes root motion from the body: bake Root Transform Position XZ into the pose).

## Known limits

- C9 to C11 come from mocap. A far or top-down camera may use `--slide-cm 4`. The reference CC0 pack (Quaternius
  UAL) really slides: its `Walk_Loop` drags the toe 4.6 cm at toe-off and dips it 2.6 cm into the floor. The fix is
  foot IK in Unity or a foot-lock pass in Blender, not a looser gate.
- Budgets (C2 to C4) and C7 are proposals from published ranges and three test characters. C7 at 0.85 fails the
  Mixamo Remy knee (0.84).

## Gating built clips

`characters.py adapt` (and `add`, for what it builds) compares every clip `char_adapt.py` makes with the clip it came
from, in one `char_gates.py` run (its clip rows and gates):

- **Gates C8 to C12.** A gate both fail is **inherited** (the UAL Walk_Loop's C10a reaches every walk built from it);
  a gate only the output fails makes it **worse**.
- **Numbers, with a margin** (worse = beyond the source by more than max(absolute, share of the source)). Loops: foot
  slide (0.25 cm or 5 %), seam (0.2 cm, 0.5°), pops (1.0x or 10 %), planted foot height (0.25 cm or 5 %). Every clip:
  the lowest vertex while a foot is planted (0.25 cm deeper). One-shots, whose gates C8 to C11 do not apply: the pops of
  the hips and head (`pop_body`, 1.0x or 10 %). A pop ratio under 4x (half of C11's 8x) is not compared: two calm
  clips differ in noise.
- **The op's own numbers.** Feet that miss their IK targets by more than 3 cm, or hips the floor pass lifted more than
  10 cm (on a 1.80 m body): the motion could not be kept.

Worse in any of these: `adapt` exits 1, and `add` leaves the clip out with a note. The character gates (C1 to C7) are
the body's, not the clip's: they run but are not judged here. Built in-place loops get a foot lock (each planted ball
held on the ground's line by leg IK), so they slide less than their source.

# Unity gates (C13 to C31, with the budgets C2 to C4 on the prefab)

`python3 "<forge>/tools/characters.py" gate-unity <game> [--character <Name>] [--class hero|npc|crowd] [--platform pc|mobile]`
runs them on a game's characters as they are, building nothing: the model, clips, controller and prefab after a hand
edit, a merge or an upgrade. It may update the kit-owned tool files (`Assets/Editor/Tools/Characters`,
`Assets/Scripts/Characters`, `Assets/Tests/PlayMode/Characters`) to the kit's, as `build` does, so the gates run the
kit's code; it skips the Burst compile pass when no script, assembly definition or package changed since the last good
one. `add` and `build` run the same code (`Assets/Editor/Tools/Characters/CharacterGates.cs`) after they build, so
the three print the same rows: PASS, FAIL, SKIP, or WARN, with the value found and the limit. The rows go to
`Logs/characters/<Name>.gates.json` (gate-unity) or `<Name>.report.json` (a build), with every transition stepped
(`pops`) and every velocity driven (`slides`).

**Exit codes.** A gate marked **[P]** has a proposed threshold, not a tuned one. A failed [P] gate is a WARN row in
`add` and `build`, which go on; `--strict` makes them stop. A gate with a fixed rule (an unmapped bone, an import
setting the spec does not ask, a footstep on the wrong foot, a missing receiver, a private-only pack) stops them.
`gate-unity` exits 1 on any FAIL, [P] or not, and 2 when Unity gave no report.

**Class and platform.** The budget class is the spec's `"class"` (`add --class hero|npc|crowd`, hero when empty);
`gate-unity --class` overrides it for one run. The platform is mobile when the game has `Platform.json`.

The Animator is stepped in edit mode at 60 frames a second on an instance of the prefab. On the default character this
matched Play Mode: walk 7 degrees off, sprint 21 degrees, run back 0 degrees, measured both ways (before the heading
fix below).

| ID | Checks | Threshold | How it is computed | Status |
|---|---|---|---|---|
| C2 | Triangles on the prefab | the Blender budget (C2) for the class and platform | skinned meshes, `_LODn` left out | P |
| C3 | Bones that hold weight | the Blender budget (C3) | bone weights above 0 of every skinned mesh | P |
| C4 | Influences | <= 4 per vertex (2 for a mobile crowd), 0 unweighted | `Mesh.GetBonesPerVertex`, `GetAllBoneWeights`; prints the quality's skin weights | P |
| C13 | Speed against threshold | each child within 5 % of its measured speed (2D: velocity); forward clips rise in speed | the threshold read back from the saved controller, against the planted-foot velocity measured **through the Animator** on this body | P |
| C14 | Direction | every moving clip within 10 degrees of its slot's direction (a gait and a crouch walk: straight ahead) | the angle of the velocity measured through the Animator | P |
| C15 | Root drift in place | <= 1 cm per loop, idle <= 0.01 m/s (1.80 m body) | the hips from the first to the last frame of each moving loop | P |
| C16 | Cycle sync | neighbouring children: longer cycle <= 2x the shorter; every child's left foot lands within 0.1 of a cycle of the reference gait's (the same foot leads at time 0) | 1D: consecutive speeds; 2D: the same direction at consecutive speeds, or the same gait at consecutive angles; the landing minus the child's cycle offset | P |
| C17a | Avatar | valid Humanoid, all 15 required human bones mapped; every Humanoid clip file valid too | `HumanTrait.RequiredBone`, `Animator.GetBoneTransform` | fixed |
| C17b | Left and right | every Left bone (leg, foot, arm, hand) on the character's left | the front from the toes ahead of the ankles; without toe bones, from the way the knees bend | fixed |
| C17c | Import log | 0 errors, 0 animation import warnings on the clips played; other warnings listed in Unity's words | `AssetImporter.GetImportLog`, the importer's `m_AnimationImportWarnings` per clip | fixed |
| C18 | Import settings | each clip's loop, mirror, root and range as the spec asks; each slot's loop as its class | the importers compared with what a build sets, read only | fixed |
| C19a | Footstep feet | each `OnFootstep` names the foot that came down (the lower one, or the one that fell most in the 0.1 s before) | each clip in a state of its own, played through the Animator: its mirror applies | fixed |
| C19b | Event receivers | a method for every event of every clip, on the Animator's object | reflection on the components of the prefab's Animator object | fixed |
| C19c | Action event order | HitStart < HitEnd, Contact between them | the measured events | fixed |
| C19d | Footstep timing | each `OnFootstep` within one frame of the landing measured on this body | the events on the imported clips | fixed |
| C20 | Compression error | - | not built: it needs a second import without compression | SKIP |
| C21 | Controller lint | every transition fixed, <= 0.3 s, and >= its two poses' largest gap / 6 m/s (0.03 s at least, 1.80 m body); every state reachable | the saved controller; the pose gaps from C22's stepping | P |
| C22 | Transition pops | no frame in which a blend moves a bone both > 10 cm further than either state alone (1.80 m body; 6 m/s at 60 fps) and > 8x its median step (floor 0.2 cm hips and head, 0.5 cm hands and feet). An action entering its layer (`Empty -> Attack`): the cap is the action's own fastest step (its fastest bone, over the whole clip) or 30 % of the bone's gap, when either is more: Unity front-loads a blend out of `Empty` (about 22 % of the gap in the first frame of a 0.15 s entry; 70 % or more for a 0 to 0.03 s snap) | every transition the controller defines is taken from its source the way a game takes it (its conditions set, its exit time reached); each frame's step is compared with each state played alone at the same moment, so a clip's own jerk is not the blend's | P |
| C23 | Foot slide in Unity | the planted feet carry the body within 20 degrees and 15 % of the velocity at each child's place, 25 degrees and 40 % between neighbours (and idle to the first gait); at a child, drift per contact <= the clip's own + 0.5 cm, and a planted foot's lowest vertex <= 1 cm above its rest height | `CharacterAnimator.Move` drives the trees (the crouch tree too) while the body moves at that velocity. Low frames slower than the body give the velocity the feet carry; planted frames (low, slower than 0.2 of the body's speed) make the contacts. The clip's own drift is Blender's C9 rule on the clip alone through the Animator, read the same way | P |
| C24 | Renderers | 1 to 3 skinned meshes, <= 3 materials (the research says 1, 2 with a separate head: the default body has 3) | the prefab | P |
| C25 | Licences | no private-only pack in a public repo | `characters.py check` | fixed |
| C26 | Visual review | - | a person or an agent looks at the strips and `<Name>_turnaround.png` | SKIP |
| C27 | Dressed | <= 35 % of the body seen from 8 sides is bare skin, and a pack's base body wears an outfit (`--outfit none` fails) | the prefab in its idle pose, baked; 64 x 128 rays from each of 8 sides (12 degrees above); a hit on a material the spec's `outfit.skinMaterials` names is skin. SKIP without an outfit record (the game's own model) | P |
| C28 | Outfit deforms | in every clip the slots play: a kept body edge comes through the cloth by <= 1 cm; every layer vertex stays within 1.5 cm of where the body under it would carry it; <= 3 % of layer vertices go inside the body; no layer is thinner than 1 mm at rest; cloth comes through cloth by <= 2 cm (1.80 m body); every clip played was checked | `char_dress.py` at dress time, the **whole body** (before its covered faces go) posed beside the outfit, every clip sampled at 10 moments, linear blend skinning as Unity does. **Body edge**: each kept body vertex under a cloth face at rest (within 3.5 cm, behind it, facing the same way, inside its footprint) must stay behind the nearest cloth face of that part over it; one that slipped out from under every face is scored against the face it is nearest beside (it fails when it stands in front of it); the share that slipped is printed. **Follow**: each layer vertex against its place skinned with the weights of the body point it grew from (a rigid or blurred layer leaves it). **Inside**: signed distance to the posed whole body, deeper than 0.5 cm and deeper than at rest; a share, because creases (a knee, a squat) fold the body into itself too. **Thickness**: the 1st percentile of each layer vertex's distance to the body at rest. **Cloth through cloth**: an inner layer's kept vertices against the faces of the layers over it, as the body edge; a coat's skirt must stay 1 cm off the legs. Hair, eyes and rigid items (hats, pouches, bags) are not cloth. Limits in `CharacterGates.cs` | P |
| C29a | Prop on its socket | each held prop under its socket under its bone: a hand, or where it rests (HolsterSocket_R on the right thigh, HolsterSocket_C on the chest, BackSocket on the chest, BeltSocket_L on the left thigh) | the prefab | fixed |
| C29 | Prop gripped | each finger tip within 4.5 cm of the grip axis (11 cm hand, scaled; a gun's index may instead lie along the frame, 6 cm above the grip) in 5 moments of every clip the prop is in the hand for (a prop put away: attack, shoot, reload), the socket fixed on the hand, the prop <= 2 cm into the body; a prop put away (holster, back, belt) <= 2 cm into the body in every other clip, the arms left out (an arm brushes a holster as it swings, or a tool on the belt in a crouch), and a hip holster's own leather (the outfit within 8 cm of the socket: it wraps the gun); HolsterSocket_C is out of sight and not judged. A body with finger bones and no grip pose fails. No finger bones (a phone body): the finger test is left out | the clip sampled, `CharacterGear.Draw` and `ApplyGrip`, the tips 0.6 of a distal bone past its head; each prop vertex against the nearest vertex of the body and outfit (the holding hand left out) and its normal; then the prop on its rest socket, 5 moments of each other clip, each prop vertex within 3 cm of a body or outfit vertex judged against its normal (5 cm off a curved surface, its tangent plane put an outside point 4 cm in); the row names the clip, the mesh and the bone of the worst point | P |
| C30 | No moonwalk | the body travels faster than 0.2 m/s only on legs that take >= 90 % of their pose from locomotion; a planted foot's contact slides <= 3 cm, in the action and in a run started from idle (a contact there: the foot within 2 cm of its lowest, not rising or falling faster than 0.3 m/s, no speed rule, so a skating foot counts); the body walks away within 6 s | the bridge drives the attack (else the first one-shot that roots the body) standing and while walking, movement asked through it (from 0.25 s, standing), the motor moving by what `Move` returns (the bridge's `BeforeAnimator`/`AfterAnimator` around each step): the legs' share is the base layer's weight on Locomotion or Crouch less what a weighted `<Layer>Still` copy overrides. Then the run is asked at once from idle for 1.5 s and nothing for 1.2 s (the time to 95 % of the run speed and the stop's slide without IK are reported); PlayMode `Run_start_and_stop_keep_planted_feet` judges the start and the stop with IK on (each <= 3 cm) and full speed within 0.6 s | P |
| C30b | Standing feet | each planted contact (the ball within 2 cm of its lowest height) drifts <= 2 cm: through a standing turn turned by hand at `StandingTurnRate` (180 then 90 back), and in the 1.5 s after a standing action (the held feet step to the idle stance, they do not slide there) | PlayMode `Standing_turn_keeps_planted_feet`, `Action_end_steps_the_feet` (IK runs only in Play Mode) | P |
| C31 | Outfit look against a pack outfit | each of three look scores of the dressed outfit is >= 70 % (`LOOK_SHARE`) of a reference outfit's: **outline** (how far the dressed outline stands out from the bare body's, cm), **detail** (share of outfit pixels on an edge, a luma step over 0.10) and **relief** (mean tilt of the outfit's normal map, degrees); no outfit: skipped | `char_dress.py --reference` at dress time: the same Workbench turnaround as the preview, below the neck, for the bare body, the dressed body and the outfit alone; relief from the normal map box-filtered to 512 px, weighted by face area. The reference is the pack's Ranger parts (`reference_recipe`) on the same body, skin, hair and art style, no hood, hat or prop. `compare.png` (generated hero on top, red line; reference below, green line) goes to the dress folder and `Logs/characters/<Name>_compare.png`; the scores go to the spec's `outfit.look`, and `characters.py` adds the row to Unity's report. Measured: the reference 1.42 to 1.48 cm, 1.6 to 3.4 % (by palette), 6.5 to 7.0 deg; pack-part themes (frontier, explorer, survivor, steampunk) 83 to 128 % of it; generated street shells 70 to 139 % on detail and 83 to 98 % on relief with the painted detail (#18 step 4; 23 to 66 % and 49 to 52 % before) | P |
| C32 | No see-through | the largest hole a camera sees straight through the dressed body is <= 12 px in each of 13 views (about 1 cm: 2.9 mm a pixel on a 1.80 m body), and the outfit's materials draw both faces (`_Cull` 0); C32a (fixed): Unity discards no polygon of the model on import | `char_dress.py` at dress time, the dressed body at rest over a key colour, ortho, no anti-aliasing: 8 level views and 4 from 50 degrees above plus one straight down. The outfit is two-sided in Unity (`characters.py` restyles `Outfit` and `Garment` with `_Cull` 0; Forge/Style Lit turns a back face's normal), so an open or inward hem shows the cloth's inside: a hole is the key colour, back faces drawn, where the whole body (before its covered faces went) stands. The same views with back faces culled give what a one-sided outfit would show (`seeThroughOneSidedPx`, printed, not judged). Lines one pixel thin are the raster's own outline and are left out; hair cards are left out. The sheet, holes in magenta: `Logs/characters/<Name>_seethrough.png`. C32a reads `AssetImporter.GetImportLog` of the model. Measured (#26): two-sided 23 to 363 px straight through (the strip under a hood's yoke, the ankles), one-sided 441 to 1900 px | P |

The build's own checks (ground speed found, every state has a motion, layers and masks, humanoid clips, action events
on the clips, the prefab's Animator and bridge, materials, the strip, no console error) run in the same pass and print
as ok / FAIL rows above the gates. Every failed row names its fix.

## The heading of a forward gait

The Animator turns a clip imported with "body" orientation so that Unity's estimate of the body faces forward. For
some clips that estimate is not where the clip travels: through the Animator, UAL's `Jog_Fwd_Loop` ran 28.5 degrees,
`Sprint_Loop` 20.3, `Walk_Loop` 6.6 to the right on the UBC female body, and the planted feet slid about 30 cm
sideways per contact (Play Mode agreed). The clip measurement now plays every moving clip through the Animator
(`CharacterMeasure.ThroughTheAnimator`), and the build gives each forward gait (a locomotion or crouch slot) a
rotation offset on its importer (`rotationOffset`, +10 turns the travel about 10 degrees left) that turns it straight,
then measures again. Every child then runs within 0.2 degrees of its slot's way. `add --rebuild-gaits` instead
rebuilds the run and sprint in Blender (a double `reverse`, facing +Z, foot-locked): not needed by default.

## Where a loop's feet stand

Unity's Humanoid retargeting can also lift or sink a loop: the Blender-built backward walks stood 1.4 to 1.7 cm above
the rest pose's sole on the UBC bodies, the built diagonals 0.7 below, although in Blender every one stands where its
source does (char_adapt's `reverse` ground pass measures 0.0 cm there). The clip measurement reads each moving loop's
planted soles through the Animator (the lowest vertex each foot carries, against the rest pose's), and the build sets
the importer's `heightOffset` (+0.05 lowers the body 5.07 cm) to put them on the ground, with the heading in the same
pass. Every child then stands within 0.3 cm (the crouch walk 0.8).

## The mobile body

A mobile game (with `Platform.json`) gets a lighter copy of a pack's body: `tools/blender/char_lite.py` merges the
finger bones into the hands and decimates the meshes to 80 % of the class's triangle budget (the UBC female: 15060 to
11996 triangles, 62 to 22 weighted bones), once per machine (cache `<pack>-lite/`). `--full-body` keeps the pack's.
Without Blender and cache the full body stays and C2 and C3 warn, naming this fix.

## Known limits

- **Upper-body layers blend unevenly.** Unity's blend from an `Empty` state into an action moves the hand most in the
  first frame (23.6 cm of a 56 cm gap at 0.1 s), and an action back to `Empty` most in the last (12.7 cm at 0.2 s).
  Hence the entry rule of C22 and the profile's own `layerIn` and `layerOut` times.
- **Blend times.** C21's minimum is the linear one (gap / 6 m/s); Unity's blends peak about 1.2 times the linear rate,
  so the default profiles take about 1.2 times C21's minimum for the gaps of the default clips (references/unity-wiring.md).
- C23 does not judge the drift between two children (two strides blended drift by themselves, up to 13 cm on the
  default run and its diagonal): it is printed.
- The edit-mode Animator gets no `Update` from the bridge: the gates fade the full-body layer's weight from Speed as
  the bridge does (`stillFade`). Without the bridge (C19b fails), the parameters are set directly, without its damping
  and without its turn onto a diagonal.
- Not built: C20, C22's "hips never below half height".
- C32 is measured in the rest pose only. Its straight-through holes come from smoothing: it pulls a layer's open
  edge in by a few cm along its loop, and hide() deletes the body and inner layers under that strip. Closing it
  trades against C28 (#26): landing each hem on the nearest kept face closed most of them (10 to 69 px) and helped
  C28 on four outfits, but put the tracer outfit's trousers 2.1 cm through its jacket (1.6 before), because C28
  passed only while the trousers' kept ring lay below the receded jacket hem. Not shipped.
- C28 is measured in Blender on the full dressed body; a phone game plays the decimated copy (`char_lite.py`). Its
  pairing (one face of one part, within its footprint) misses a vertex that slides under another part.
- C28's regression cases (`FORGE_DRESS_FAULT=rigid|blur|thin` on `char_dress.py` breaks the shirt that way: a shirt made rigid on the chest, its weights blurred 15 rings, made 1.2 mm thin): each
  fails (follow 65 cm and cloth through cloth 7.5 cm; follow 4.6 cm and 3.1 cm; 0 mm thick), the same outfit as built
  passes (follow 0.66 cm, 1.1 % inside, 1.4 mm, 1.4 cm). The inside share alone does not tell them apart (1.1 to 2.5
  %): it catches gross failures only.
