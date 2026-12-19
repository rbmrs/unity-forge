# Unity wiring: spec, import, Animator, bridge

The editor tools live in `Assets/Editor/Tools/Characters/` (assembly `<Project>.EditorTools.Characters`), the runtime
bridge in `Assets/Scripts/Characters/` (assembly `<Project>.Characters`). A game made before the kit had them gets
them on its first `add`; `--update-tools` copies the kit's newer ones.

```
python3 "<forge>/tools/characters.py" build <game> [--character <Name>] [--no-strip]
python3 Scripts/forge.py test --platform PlayMode            # the PlayMode gate: every character through the bridge
```

`build` (and `add`) makes two editor runs through the game's runner, `Scripts/forge.py`: `compile` in the
environment as it is, so Burst compiles what it needs, then the character step with
`UNITY_BURST_DISABLE_COMPILATION=1` (the step imports models and builds a controller, which use no Burst code, and on
Unity 6000.5.1f1 the Burst compiler's thread crashed the editor in runs that had just compiled scripts). An editor
crash (a negative exit code, or 134 or 139, on macOS and Linux; `0xC0000005` on Windows) runs once more. To run the
step yourself, make the same two runs:

```
python3 Scripts/forge.py compile
UNITY_BURST_DISABLE_COMPILATION=1 FORGE_CHARACTER=<Name> python3 Scripts/forge.py step --method <Project>.EditorTools.Characters.CharacterPipeline.Run --render
```

Windows (PowerShell): `$env:UNITY_BURST_DISABLE_COMPILATION=1; $env:FORGE_CHARACTER="<Name>"; python Scripts\forge.py step ...`.
Leave `FORGE_CHARACTER` out (or empty) to build every spec; `FORGE_CHARACTER_STRIP=0` skips the strip.

A game made before the kit had `Scripts/forge.py` (it has `Scripts/*.ps1`), or with an older one that has no
`step`, is stopped with the two commands that update it: copy `<forge>/tools/forge.py` to `Scripts/forge.py`, commit.

| Made by a build | What |
|---|---|
| `Assets/Characters/<Name>/<Name>.character.json` | the spec: written by `add`, edited by you, read by everything |
| `Assets/Characters/<Name>/<Name>.controller` | the Animator Controller, built again in the same asset (its GUID stays); each layer's AvatarMask is a sub-asset |
| `Assets/Characters/<Name>/Overrides/<O>.override.json`, `<O>.overrideController`, `<Name><O>.prefab` | an override (`characters.py override`): its file, the AnimatorOverrideController, the prefab variant when asked |
| `Assets/Characters/<Name>/<Name>.prefab` | the model (a prefab variant of it) + Animator + `CharacterAnimator` + restyled materials |
| `Assets/Characters/<Name>/Materials/*.mat` | one material per material of the model |
| `Logs/characters/<Name>.report.json`, `<Name>_strip*.png` | the report and the strips: base layer, `_move` (2D directions), `_<layer>` (not committed) |
| `Logs/characters/<Name>_turnaround.png`, `<Name>_dress.png` | the idle pose from 8 sides in Unity; the dressed body in Blender (not committed) |
| `Assets/Characters/<Name>/Outfit/` | the dressed body, its atlas and metallic map, the props, the recipe (references/outfits.md) |
| `HandSocket_R`, `HandSocket_L` under the hand bones, `HolsterSocket_R` (right thigh) or `HolsterSocket_C` (chest, hidden), `CharacterGear` on the prefab | the held props, their rest and their grip pose; attack, shoot, reload and melee states carry the tag `Use` (references/outfits.md) |

Commit the spec, controller, prefab, materials, the pack files and every `.meta` together.

## The spec

| Field | Meaning |
|---|---|
| `rig` | `humanoid`: each file gets its own Humanoid avatar and Unity retargets the clips. `generic`: clips play on the bones they were made for |
| `model`, `clipSources` | files inside the project. The model may be its own clip source |
| `scale` | multiplies the model file's own scale (a file in the wrong unit). One value per file |
| `height` | this character's height in metres: set as the **prefab's** scale, so characters can share a file |
| `generic.root`, `.hips`, `.feet` | a Generic rig's root motion bone, body bone and ground-contact bones; empty = found by name |
| `profile` | transition times in seconds and exit times as a share of the clip; `layerIn`, `layerOut`: an action entering and leaving its layer (default: `actionIn`, `actionOut`) |
| `slots[]` | `id`, `wire`, `clip`, `source`, `parameter`, `loop`, `speed` (-1 = measure), `orientation` (`body`; `original` for strafes and turns: Unity's body orientation turns a strafe), `mirror` (play the clip mirrored: a right side), `footsteps`, `events[] {name, time 0..1}` (win over measured events of the same name) |
| `restyle` | `shader` and the `materials[]` override table |
| `layers[]` | `name`, `blending` (`override` or `additive`), `weight`, `mask` (AvatarMaskBodyPart names it plays on), `slots` (its `action` slots). Humanoid only |

## What the import step sets (`CharacterImport.cs`)

| Setting | Value | Why |
|---|---|---|
| `animationType`, `avatarSetup` | `Human` or `Generic`, `CreateFromThisModel` on every file | a Humanoid clip plays on any Humanoid body |
| `clipAnimations` | only the takes the slots use, from `defaultClipAnimations` | `clipAnimations` is empty on a first import |
| `loopTime` | the slot's `loop` | |
| `lockRootRotation`, `lockRootPositionXZ` + `keepOriginalPositionXZ` | true (a `turn`: rotation false) | in place: the motor moves the body; a turn's rotation goes to the motor |
| `keepOriginalOrientation` | false (`body`) | packs face different ways in their files |
| `lockRootHeightY` + `keepOriginalPositionY` | true; false with `heightFromFeet` for `jump_air` | the air loop keeps its lowest foot at the body's origin |
| `heightOffset` | measured, moving loops | Humanoid retargeting can lift or sink a loop's planted soles (1.6 cm on built backward walks); the build measures them through the Animator and puts them at the rest pose's sole height |
| `rotationOffset` | measured, forward gaits only | the Animator can turn a "body"-oriented gait off its facing (UAL's jog ran 28.5° right); the build measures the travel through the Animator and turns it straight, then measures again |
| `events` | `OnFootstep` (int: which foot) at each measured landing; `OnAnimEvent` (string): the measured `HitStart`, `Contact`, `HitEnd`, `ComboOpen`, `ComboClose`, and each spec event | times are 0..1 on the importer, seconds on the clip; a clip two slots share carries both slots' events |
| `materialImportMode` | `None` on files that only give clips | |
| `motionNodeName` | the Generic rig's `generic.root`, when given | |

**Import settings belong to a file, and characters share files.** A file's clip list and events come from every spec
that uses it, in the specs' name order, so building one character never removes another's clips. Two specs that
disagree about a file's rig, root or scale stop the build. A file that already matches is not imported again.

## Measured, on this body (`CharacterMeasure.cs`)

- **Ground speed.** Each locomotion clip is sampled on the model at its own frames. A foot is down while it is within
  1.5 cm (on a 1.80 m body) of its lowest height. The speed is the median step of a foot between two frames at which
  it is down: the ground an in-place gait implies. Humanoid rigs are measured at the ball of the foot (the toes
  bone), else at the foot bone. `tools/blender/char_measure.py` uses the same rule on its own reading of the
  skeleton: on one body the two differed by up to 1.3 %, and Blender found no contact in one gait Unity measured
  (animation-sets.md has the numbers). The blend tree takes this one. A longer-legged body measures faster with the
  same clip: that is why it is measured after import.
- **Velocity**: the same planted-foot rule gives a direction too: the body's velocity in its own axes, a strafe's
  place in the 2D tree. Every moving clip is measured **through the Animator** (a state of its own on this body: the
  importer's orientation, rotation offset and mirror, foot IK): that velocity places it in the tree. A forward gait
  that travels more than 1° off straight gets a rotation offset and is measured again. (`SampleAnimation` plays a
  clip as its file faces and does not mirror: without an avatar's Animator the measurement falls back to it, in the
  frame of the body's mean facing.) Gate C14 fails a clip that goes another way than its slot's name.
- **Footsteps**: where each foot comes down, per foot.
- **Action events** (Humanoid): an attack's fastest hand or foot gives `HitStart` and `HitEnd` (where it passes half
  its top speed) and `Contact` (its farthest reach); an attack that another attack follows on the same parameter gets
  `ComboOpen` at `HitEnd` and `ComboClose` at the profile's `actionExit`. An interact's `Contact` is the hand's
  farthest reach, a pick-up's its lowest point.
- **Jump timing**, from the hips: the start state begins halfway up from the clip's crouch (the wind-up is skipped)
  and takes `profile.jumpStart` seconds; the landing begins just before its deepest squash and leaves when the hips
  are back near standing height.
- **In place** (hips travel) and **loop seam**, as checks; a trigger slot (roll, dash, attack) whose hips travel more
  than 10 cm (on a 1.80 m body) gets a root-motion warning.
- A rig with no feet cannot be measured: give `"speed"` on each locomotion slot (`add --speed walk=2.5`).

## The parameter contract

The same in every genre. A controller holds only the parameters its set needs.

| Parameter | Type | Meaning | Set by |
|---|---|---|---|
| `Speed` | float | speed over the ground, m/s at prefab scale 1 | motor, through `Move` |
| `MoveX`, `MoveZ` | float | velocity in the body's own axes (x right, z forward), with strafes | `Move(velocity, dt)`; `Move(speed)` sets z |
| `Crouch` | bool | the Crouch tree | `Crouch = true` |
| `TurnLeft`, `TurnRight` | trigger | turn in place from a standing Locomotion | `TurnInPlace(degrees)`, `TurnThenMove` |
| `MotionSpeed` | float, default 1 | playback rate of the locomotion state | `Move` (above the fastest clip) |
| `Grounded` | bool, default true | on the ground | motor, through `SetGrounded` |
| `VerticalSpeed` | float | m/s, up is positive | motor, through `SetGrounded` |
| `Jump` | trigger | start a jump | motor, `Jump()` |
| `Attack`, `Hit`, one per `trigger` slot | trigger | play the one-shot (`HitBack`, `HitLeft`, `HitRight`, `Stagger` are reactions) | game, `HitFrom(attacker)` |
| one per `action` parameter | trigger | play the action on its layer; `Attack` chains a combo | `Attack()`, `Trigger("Shoot")` |
| one per `hold` slot (`Victory`, `Sit`) | bool | play while true | game |
| `Dead` | bool | play a death, hold its end; false stands up | game |
| `DeathIndex` | int | which death, with several | the bridge, at random |

Base layer, one state per slot (`jump_start` is `JumpStart`), every transition with a fixed duration:

- `Locomotion`: a 1D blend tree on `Speed`, idle at 0, each other clip at its measured speed; with `strafe` slots a
  Freeform Directional 2D tree on `MoveX`, `MoveZ`, idle at the centre, each clip at its measured velocity, a right
  side the left one mirrored. Each child's cycle offset lands its left foot with the walk's. Foot IK on (Humanoid).
- `Crouch`: a 1D tree on `Speed` while `Crouch` is true; a one-shot played while crouched goes back to `Crouch`.
  `TurnLeft`, `TurnRight`: from `Locomotion` when `Speed` is under 0.1, back by exit time.
- A mirrored slot (a right side) has its own imported clip, `<clip>_Mirror` (`mirror` on the importer), so its
  footsteps name the right foot.
- Every base-layer state has foot IK (Humanoid), the air loop too: a blend between a state with it and one without
  snaps the feet when it ends.
- `Locomotion → JumpStart` on `Jump`; `→ JumpAir` at the end of the start, or from `Locomotion` when `Grounded`
  turns false (a ledge); `JumpAir → JumpLand` when `Grounded` turns true; `JumpLand → Locomotion` at once when
  `Speed` is above 0.1, else at its exit time.
- Any State → each one-shot on its trigger, never while `Dead`; back to `Locomotion` at `actionExit`. A hit may
  restart itself; an attack may not.
- Any State → `Death` (`Death2` ... by `DeathIndex`) while `Dead`; back to `Locomotion` when `Dead` turns false.

Each spec layer (`UpperBody`): its AvatarMask (body, head, arms, fingers, hand IK; not the root, the legs or the feet
IK), weight 1, Override; an `Empty` default state that lets the base layer show; each action from `Empty` on its
trigger, back to `Empty` at `actionExit`. Actions on one parameter chain: `Attack → Attack2 → Attack3`, each on
`Attack` and taken at once, because the bridge fires it only inside the combo window. Any State → `Empty` while
`Dead`. Each such layer is followed by `<Layer>Still`: synced to it, no mask, its states on the same clips; the bridge
gives it weight 1 while `Speed` is under 0.1 and 0 above (fading in `stillFade` seconds). A standing attack then keeps
its step and pelvis turn; a moving one keeps the legs walking.

## The bridge (`CharacterAnimator.cs`)

```csharp
character.Move(metresPerSecond, Time.deltaTime);       // every frame: sets Speed (damped) and MotionSpeed
character.SetGrounded(grounded, verticalSpeed);
character.Jump(); character.Attack(); character.Hit(); character.Dead = true;
character.Trigger("Roll"); character.Hold("Victory", true); character.Has("Roll");
character.Move(body.velocity, Time.deltaTime);        // strafes: the 2D tree picks the direction in the body's axes
character.Crouch = true;
character.TurnInPlace(Vector3.SignedAngle(transform.forward, wanted, Vector3.up));   // past 45 degrees: a turn clip
transform.Rotate(0f, character.TakeTurn(), 0f);       // every frame: the turn clip's rotation, else it snaps back
character.HitFrom(attacker.position);                 // HitBack, HitLeft, HitRight or Hit
if (character.HitActive) ...;                          // between HitStart and HitEnd of the attack playing
character.UseController(swordOverride);                // an AnimatorOverrideController of this character
float run = character.SpeedOf("run");                  // the clip's measured speed at this object's scale
character.Footstep += foot => ...;                     // 0 = first foot of the rig, 1 = second ...
character.AnimEvent += name => ...;                    // "HitStart", "Contact", "HitEnd", "ComboOpen", "ComboClose"
```

- It holds the measured speeds, so the motor can move at exactly the speed a clip walks. Speeds and thresholds are
  at prefab scale 1; `SpeedOf` and `Move` convert by the object's scale.
- A call for a parameter the controller lacks does nothing (no warning spam).
- It receives the clips' events. An event with no receiver is an error in play: keep the bridge on the object with
  the Animator.
- **Triggers never fire late.** Any trigger the Animator does not take on its next update is dropped (a jump in the
  air, an attack outside its combo window, a turn while moving, a roll during a roll): else it would fire when the
  state allows it. A trigger fired while `Dead` is ignored, `Dead = true` clears every trigger. An input buffer
  belongs in the motor, with its own time-out. Fire triggers from `Update` or `FixedUpdate`.
- **Combos.** `Attack()` starts the first hit when no action plays, the next one while `ComboOpen`, and does nothing
  otherwise. A reaction (`Hit...`, `Stagger`) or a death sends the action layers back to `Empty` and closes the
  windows.
- **Side moves without side strafes.** With diagonals and no side clip, `Move(velocity)` turns the prefab's own
  transform up to 45° so the tree plays a diagonal, and turns the spine back in `LateUpdate` so the chest (an aim)
  keeps facing where the motor faces. The motor's object is never turned.
- **Turns.** `TurnInPlace(degrees)` keeps the angle asked: one clip's root rotation scaled (up to 1.5 times what the
  clip turns), or clips in a row; `TakeTurn` never hands the motor more than asked. A turn not taken (moving) is off.
- **Root motion.** The bridge implements `OnAnimatorMove`: Unity never moves the body by itself. Only a turn clip
  keeps root motion (its rotation), handed to the motor by `TakeTurn`; an action clip's lunge, if it has one, by
  `TakeLunge` (the kit's clips are in place: zero).
- A gameplay assembly definition adds `<Project>.Characters` to its references.

### Animation drives movement (actions, recovery, cancel, turning)

The default: **while an action plays, the body does not travel**; it travels again on legs that walk. The motor
moves the body by what `Move` (or `TurnThenMove`) returns, never by its own wish while `IsActing`.

```csharp
var v = character.Move(wish * speed, Time.deltaTime);          // returns the velocity to move by (0 while acting)
controller.Move(v * Time.deltaTime);
// or: turn first, then travel (turn clips when the angle is large and the body stands)
var v = character.TurnThenMove(wish * speed, Time.deltaTime, out var yaw);
transform.Rotate(0f, yaw, 0f);                                  // yaw includes the turn clips' rotation (no TakeTurn)
controller.Move(v * Time.deltaTime);
```

| Member | What it is |
|---|---|
| `bool IsActing` (property; read it with `GetProperty`) | true from the frame an action is asked (attack, shot, reload, hit, death, interaction, pick-up) until the Animator has **left** it: the base layer's exit blend over and `Locomotion` (or `Crouch`) current, and a full-body copy of an action layer (`<Layer>Still`) back on `Empty`. An action on the masked upper-body layer fired while the body moves does not set it: the legs keep walking at the real speed. |
| `bool CanCancel` (property) | true in the action's recovery: after its `HitEnd` or `ComboClose` event, or past `cancelAt` (0.7) of a clip without them. False while dead. |
| `void CancelAction()` | ends the action with a `cancelBlend` (0.12 s) into `Locomotion` (or `Crouch`) and the action layers to `Empty`. `Move` calls it itself when a velocity is asked while `CanCancel`; before the recovery the input is held (Move returns 0), not travelled. |
| `event Action ActionRecovered` | fires when `IsActing` turns false. |
| `Vector3 Move(Vector3 velocity, float dt)`, `float Move(float speed, float dt)` | set Speed, MoveX, MoveZ, MotionSpeed from the velocity and **return the velocity to move the body by**: 0 while acting (or dead), back to the full value over `travelReturn` (0.12 s) after the action has recovered. |
| `Vector3 TurnThenMove(Vector3 wanted, float dt, out float yaw, bool strafe = false)` | past `moveAngle` (40°) between facing and `wanted` it turns first and returns 0: with a turn clip (`TurnInPlace`) when the body stands and the angle is past the clip's threshold, else at `StandingTurnRate` (`turnInPlaceRate`, capped at `stepTurnRate` 160°/s on a Humanoid while the feet step); within it, it turns at `turnRate` (360°/s) while travelling, so facing and travel stay within 40°. `strafe` (a set with side clips): the body keeps facing and travels any way. Neither turns nor travels while acting. |
| `bool TurnInPlace(float degrees)` | starts a turn clip (past `turnThreshold`, 45°, standing in Locomotion); returns true while a turn is under way. Call it every frame the motor wants to face elsewhere and turn the body by `TakeTurn` only. |
| `bool IsTurning` (property) | a turn clip plays, or a turn asked still has degrees to give. |
| `float StandingTurnRate` (property) | degrees a second a motor turns the body standing when `TurnInPlace` returns false (no turn clip). With `stepFeetWhileTurning` (on) a Humanoid's feet stay planted under a standing turn and step one at a time (foot IK, `stepDistance` 10 cm, `stepTime` 0.22 s, `stepLift` 7 cm): never a free pivot on the idle pose. |
| `Vector3 TakeLunge()` | the action clip's own root motion since the last call (zero for in-place clips). |
| `bool lockFeetWhileActing` (field, default true) | while a full-body action plays standing, a foot the clip keeps within 3 cm of the ground holds where it was planted (foot IK on the base layer and the full-body copies), never under the ground; a lifted foot steps freely. When the action has blended out, each held foot steps to the idle stance one at a time (the standing turn's step; a 0.1 s release slid them 45 cm), and `Move` holds the body (returns 0) until both have stepped, about 0.2 to 0.45 s. A standing jab's shuffle slid the feet 5.7 cm. |
| `bool travelWithThePose` (field, default true) | on the ground `Move` returns the velocity the locomotion pose shows (the damped Speed, or MoveX and MoveZ), not the one asked: a start speeds up with the legs (95 % of a 5.8 m/s run in 0.33 s) and a stop coasts with them (about 0.6 m from that run). **A game's own motor:** ask the speed you want at once and move by what comes back; do not ramp it yourself as well (two ramps lag; the tracer's motor skips its `travelRamp` when the bridge has this field). A dash, a knockback or any impulse goes through `Move(velocity, dt, exact: true)`: the parameters follow it, the velocity comes back as given. Asked above what the clips show (the fastest clip at `maxMotionSpeed`), it travels as asked and logs one warning: the feet slide there. In the air the velocity comes back as given. |
| `bool slideAlongColliders` (field, default true), `Vector3 SlideAlong(Vector3 velocity, float dt)` | on the ground a velocity asked into a collider (a wall, a prop, an open corner of two) becomes the slide the body's `CharacterController` (or upright, non-trigger `CapsuleCollider`, on the body or a parent) makes along it, before the legs are told; the velocity `Move` returns slides too (a stop's or a brake's coast, a 2D tree's damped MoveX and MoveZ). One capsule cast a frame, on the layers the body collides with (the layer matrix, `includeLayers`, `excludeLayers`); the floor, steps (`stepOffset`) and slopes under `slopeLimit` left out. It returns 0 head-on (the slide under `HeadOnShare`, 35 %, of the speed asked; once head-on, until it is over 45 %) and in a corner that closes to the way asked (the slide along the second wall turns back into the first). `Move` and `TurnThenMove` call it themselves: the legs slow down to the slide and `TurnThenMove` turns the body along it (a running turn within `moveAngle`, else brake, turn, then run). A motor that turns the body itself (the tracer's) calls `SlideAlong` on its wish and faces the result. A body a `NavMeshAgent` moves (`updatePosition`) is left alone: the agent paths round obstacles. Off, the controller deflects the body under legs that still run the way asked: a run 45° into a wall skidded the stance feet 28 cm, a foot that landed deflected off a prop 8.4 cm. A prefab built before the field existed: `characters.py build` or reimport. |
| `bool Coasting` (property), `void BrakeForTurn()` | the legs still carry the body (the pose shows 0.1 m/s or more). A motor that turns the body in place waits while it coasts (no yaw: the held feet would twist), asks for no travel and calls `BrakeForTurn` so the legs stop over `brakeDamping` (0.04 s): a 180 asked at a run coasts 0.23 m, then turns. `TurnThenMove` does this itself. |
| `bool holdFeetOnStart` (field, default true) | on a start from standing each planted foot holds where it was seen until the stride lifts it 6 cm (a run start at 30 fps snapped the stance into a stride: both feet jumped 20 to 45 cm). While the legs slow down (a stop, or a speed asked 0.3 m/s under the pose's) planted feet hold too; once the body stands they step under the pose, and a new move does not wait for those steps. |
| `bool holdStanceFeet` (field, default true), `float strideHoldReach` (0.25) | while the body travels on the ground, a foot the stride sets down (low and slow) holds where it landed until the pose lifts it 3 cm: a run's stance foot no longer creeps as it speeds up, and in a running turn the body turns over the ball of the foot (a 360°/s turn swung it 12 cm). Every hold (start, stop, action, stride) keeps the ball of the foot (the Toes bone) and lets the heel roll with the pose; it lets go once the ball lifts. A pose that pulls a held stance foot past `strideHoldReach` lets it go. A move begun while a standing turn steps a foot ends the step at once: the planted foot goes to the start's hold. Needs `travelWithThePose`, a Humanoid with toes; a prefab built before the field existed: `characters.py build` or reimport. |
| `bool moveWhileActing` (field, default false) | the opt-out: the body travels whatever plays (an upper-body attack while running) and `Move` returns the velocity as given. |
| `void BeforeAnimator(float dt)`, `void AfterAnimator()` | what `Update` and `LateUpdate` do; an edit-mode tool that steps the Animator calls them around `Animator.Update(dt)` (the gates do). |

The state tags behind it (the builder writes them): `Use` (attack, shoot, reload, melee: a holstered prop comes to
the hand), `Action` (hit, stagger, death, interact, pick-up, draw, holster). Gate C30 and the PlayMode tests
`Action_roots_the_body` and `No_moonwalk` hold the contract: the body never travels faster than 0.2 m/s on legs that
take less than 90 % of their pose from locomotion. `Standing_turn_keeps_planted_feet` (a 180 and a 90 turned by hand
at `StandingTurnRate`) and `Action_end_steps_the_feet` (1.5 s after a standing action) hold each planted contact of
the feet to <= 2 cm of drift; `Run_start_and_stop_keep_planted_feet`, `Stop_then_go_does_not_wait` and
`Turn_asked_while_coasting_brakes_then_turns` hold starts, stops and turns asked at a run (<= 3 cm, full speed within
0.6 s, a new move within 0.2 s of a stop, no yaw while coasting).

## A sample motor (third person; the game writes its own)

```csharp
using UnityEngine;
using UnityEngine.InputSystem;
using MyGame.Characters;                               // <Project>.Characters

[RequireComponent(typeof(CharacterController))]
public class SampleMotor : MonoBehaviour               // on the player object; the character prefab is a child
{
    [SerializeField] CharacterAnimator character;
    [SerializeField] Transform view;                   // the camera; none = world axes (top-down)
    [SerializeField] float jumpHeight = 1.2f, gravity = -25f, turnSpeed = 720f;
    CharacterController body;
    float vertical;

    void Awake() => body = GetComponent<CharacterController>();

    void Update()
    {
        var keys = Keyboard.current;
        var input = Vector2.ClampMagnitude(new Vector2(
            (keys.dKey.isPressed ? 1 : 0) - (keys.aKey.isPressed ? 1 : 0),
            (keys.wKey.isPressed ? 1 : 0) - (keys.sKey.isPressed ? 1 : 0)), 1f);
        var forward = view != null ? Vector3.ProjectOnPlane(view.forward, Vector3.up).normalized : Vector3.forward;
        var wish = forward * input.y + Vector3.Cross(Vector3.up, forward) * input.x;

        // Move at the clips' own speeds: then the feet hold the ground.
        var speed = wish.sqrMagnitude < 0.01f ? 0f : character.SpeedOf(keys.leftShiftKey.isPressed ? "walk" : "run");
        if (wish.sqrMagnitude > 0.01f)
            transform.rotation = Quaternion.RotateTowards(transform.rotation, Quaternion.LookRotation(wish), turnSpeed * Time.deltaTime);

        if (body.isGrounded && vertical < 0f) vertical = -2f;
        if (body.isGrounded && keys.spaceKey.wasPressedThisFrame)
        {
            vertical = Mathf.Sqrt(-2f * gravity * jumpHeight);
            character.Jump();
        }
        vertical += gravity * Time.deltaTime;
        body.Move((wish.normalized * speed + Vector3.up * vertical) * Time.deltaTime);

        var v = body.velocity;
        character.Move(new Vector2(v.x, v.z).magnitude, Time.deltaTime);   // a real motor moves by what Move returns (above)
        character.SetGrounded(body.isGrounded, vertical);
        if (Mouse.current.leftButton.wasPressedThisFrame) character.Attack();
    }
}
```

Other genres change the motor, not the contract. Top-down: leave `view` empty, or turn the body to the aim point
instead of the move direction. Platformer: lock one axis, add coyote time and an input buffer (forge-game), a higher
gravity on the way down. First person: the arms are a second character (Generic) under the camera; its `Speed` is the
body's. A real game reads input through Input Actions, not `Keyboard.current`.

## Override controllers

One base controller per character; an `AnimatorOverrideController` per weapon or per character on the same rig:

```
python3 "<forge>/tools/characters.py" override <game> --character Player --name Sword --slot attack=Sword_Attack --prefab
```

It writes `Overrides/Sword.override.json` and builds the character with it: the clips are imported, measured
(events too) and swapped into `Overrides/Sword.overrideController`; `--prefab` adds `PlayerSword.prefab`, a variant on
it, which the PlayMode gate drives like any character. An override works per clip: a clip two slots share is
replaced in both. The tree keeps the base's thresholds: a replaced locomotion clip that measures more than 5 % off
fails the check "override Sword". Swap at run time with `UseController`.

## Root motion

The prefab applies no root motion: every clip is in place and the motor moves the body. A one-shot that carries the
hips away (a roll or a lunge from a root-motion pack) moves the mesh off its collider and snaps back when it ends;
the build warns with the distance and the clip's length. Take the pack's in-place copy, or keep the clip and move the
body by the same distance over the same time in the motor.

## The restyle hook

`CharacterImport.Restyle` runs in every build. For each material of the model it makes
`Materials/<Name>_<Material>.mat` with the spec's shader, carries over what the imported material had (base map and
colour, normal map, metallic, smoothness, from built-in or URP property names), then applies the first row of
`restyle.materials` whose `match` fits the material's name:

```json
"restyle": {
  "shader": "Universal Render Pipeline/Lit",
  "materials": [
    {"match": "MI_Body*", "color": "#f2f2f2", "smoothness": 0.6, "metallic": 0.2},
    {"match": "MI_Eyes", "color": "#2d9cdb", "emission": "#2d9cdb"},
    {"match": "*", "shader": "MyGame/Toon", "floats": [{"name": "_OutlineWidth", "value": 0.02}]}
  ]
}
```

A wrong property name stops the build with the shader's name. A row that matches nothing is reported. The materials
belong to the character, not to the model file: two characters on one body get two looks. `add` warns while the
table is empty. Textures the model's materials use as normal maps are imported as normal maps first.

## Checks a build runs

every slot has its clip · ground speed found · every transition fixed-duration · every state has a motion · clips
are Humanoid motion, or bind to this model's bones (Generic) · footstep events on the clips · the saved prefab has
Animator, controller, avatar, bridge · no error shader · the strip: every state reached and its picture differs from
the rest pose · no errors in the console; then the Unity gates (`CharacterGates.cs`, references/gates.md): avatar
and its sides, import log, import settings, **thresholds within 5 % of the measured speeds**, strafe directions,
root drift, cycle sync, footstep feet and event receivers, controller lint, transition pops and foot slide with the
Animator stepped, budgets. The run exits 1 on a failed check or gate. `characters.py gate-unity <game>` runs the same
checks and gates without building (`CharacterGates.Run`, report `Logs/characters/<Name>.gates.json`).

## Traps

- **A T-pose in a batchmode picture is not always a broken Animator.** In edit mode a camera render does not skin a
  mesh again after its bones moved. The strip bakes each frame with `SkinnedMeshRenderer.BakeMesh`. `forge.py shot`
  shows a saved scene, where no Animator has run: characters stand in their rest pose there. Judge poses from the
  strip or from an in-play capture.
- `AnimatorController.layers`, `BlendTree.children` and `Animator.parameters` return copies: change, then set back.
- A transition without `hasFixedDuration` measures its duration in clips, not seconds.
- `EditorSceneManager.NewScene` unloads assets loaded before it: the strip opens its scene first.
- A Humanoid clip on a model without a valid Humanoid avatar gives a T-pose; the "avatar" check says so. Fewer than
  15 human bones (small toy characters, animals): use `generic`.
- A Generic rig faces the way its file says. Model it facing −Y in Blender; it then faces +Z in Unity.
- The step runs with `UNITY_BURST_DISABLE_COMPILATION=1` after a normal compile (above). The tool runs a crashed
  editor once more; a second crash ends with the two log paths to read.

## The PlayMode gate

`Assets/Tests/PlayMode/Characters/` (assembly `<Project>.Characters.Tests`, compiled only when the Unity Test
Framework is installed, as `forge.py setup` does) takes every prefab in `Assets/Characters` with a bridge and drives
it through the bridge only: every state reached, Speed follows, footsteps arrive; Attack and Hit fired on the frame
of the death and while dead do not play on revive; a Jump in the air and a Jump during an attack never fire later.
Any error logged fails it. With no character yet it is ignored, not failed. For the standard set it also checks:
each of 8 directions moves the body the way it is moved (the planted feet in world space, within 20° and 12 % of the
speed) and each footstep names the lower foot; two bodies walking in step, one playing an upper-body action, keep the
same legs in world space (within 2°) while the arms differ; a standing action moves the hips or legs (the full-body
layer) and that layer drops to 0 when the body moves; TurnInPlace(-60) and (180) turn the body that far (within 3°); a combo chains only inside
its window and gives `HitStart`; a turn hands the motor about 90°; a turn asked while moving, an action fired again
during itself, never plays later. Animation drives movement: an action asked while standing, with movement held all
through it, does not move the root (under 1 cm) nor slide a planted foot (under 3 cm) before its recovery, then the
held movement cancels it and the body walks away, `ActionRecovered` once (`Action_roots_the_body`); standing and
moving, the body never travels faster than 0.2 m/s on legs under 90 % locomotion (`No_moonwalk`); `TurnThenMove`
keeps facing and travel within `moveAngle`; a run asked 30° and 45° into a wall, at 60 and 30 fps, turns along it (facing within 20° of the wall)
and slides on with no planted foot drifting over 3 cm (`Run_deflected_along_a_wall_keeps_planted_feet`; with
`slideAlongColliders` off a foot skids 28 cm, `..._skids_without_the_slide`); a run 5° off a wall's normal, its side
flipping, stands without turning along the wall (`Run_nearly_head_on_into_a_wall_stands`); a run along a wall into a
60° corner stops there, its legs standing (`Run_into_an_acute_corner_stands`). Every test sets `AudioListener.volume = 0`. A test that does not apply
to a set (no strafes, no layer) is ignored.

## Not built yet

Additive layers (lean, flinch, aim offsets), starts, stops and pivots, sub-state machines (knockdown and get-up,
ladders), clips with root motion other than a turn, masks for Generic rigs, avatar repair for skeletons Unity cannot
map, hairstyles as separate models on a body. Build that part with the game's own editor step, from the clips the
spec imported. A footstep event on a mirrored clip names the source clip's foot.
