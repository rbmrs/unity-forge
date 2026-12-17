# Blender gates for characters and clips (C1 to C12)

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
