// The bridge between a game's movement code and a character built by the character tools
// (python3 <forge>/tools/characters.py add ...). It sits on the character's prefab, beside the Animator.
// The game's motor moves the body; this only tells the Animator what the body is doing, through one parameter
// contract that is the same for every genre:
//   Speed, MoveX, MoveZ (floats, m/s over the ground; MoveX and MoveZ in the body's own axes)   MotionSpeed (float)
//   Grounded (bool)   VerticalSpeed (float, m/s, up is positive)   Jump (trigger)   Crouch (bool)
//   TurnLeft, TurnRight (triggers)   Attack, Hit, HitBack, HitLeft, HitRight, Stagger ... (triggers)
//   Dead (bool), DeathIndex (int)   plus one trigger or bool per extra slot of the spec (Roll, Shoot, Victory, ...)
// A controller holds only the parameters its animation set needs; a call for one it lacks does nothing.
// The clips' own events arrive here: Footstep (0 = first foot, 1 = second, ...) and AnimEvent (the name: HitStart,
// Contact, HitEnd, ComboOpen, ComboClose, measured by the build, or one the spec gave).
// Animation drives movement: while a full-body action plays (attack, shot, hit, death, interaction, pick-up: the
// states the tools tag Use or Action, on the base layer or on a layer's full-body copy while the body stands),
// IsActing is true and Move returns the velocity scaled to 0: the motor stops the body and the feet stay planted (a
// clip's own root-motion lunge, if it has one, comes through TakeLunge). IsActing stays true until the Animator has
// left the action: its exit blend over, locomotion the current state. Input during the action is held, not travelled;
// once the action is in its recovery (after its HitEnd or ComboClose event, or past cancelAt of a clip without them)
// CanCancel is true and a Move with a velocity cancels it: a cancelBlend into locomotion, then the body travels with its
// legs walking. An action on the upper-body layer fired while the body moves never roots it: the legs keep walking.
// ActionRecovered fires when IsActing turns false. TurnThenMove turns the body to the new direction before it travels.
// moveWhileActing turns all of this off (the body travels whatever plays).
//   var v = character.TurnThenMove(wanted, dt, out var yaw);   body.Rotate(0, yaw, 0);   controller.Move(v * dt);
// Triggers never wait for later: a trigger the Animator does not take on its next update is dropped (in the air, during
// an attack, outside a combo window), a trigger fired while Dead is ignored, and Dead = true clears every trigger. A
// game that wants an input buffer keeps it in its motor, where it can time it out.
// This assembly (__PROJECT__.Characters) is referenced automatically by Assembly-CSharp; a gameplay assembly
// definition adds it to its references.
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace __PROJECT__.Characters
{
    [DisallowMultipleComponent]
    [RequireComponent(typeof(Animator))]
    [DefaultExecutionOrder(-10000)]   // its LateUpdate runs first: every trigger it sees there went through an Animator update
    public class CharacterAnimator : MonoBehaviour
    {
        public static readonly int SpeedId = Animator.StringToHash("Speed");
        public static readonly int MoveXId = Animator.StringToHash("MoveX");
        public static readonly int MoveZId = Animator.StringToHash("MoveZ");
        public static readonly int MotionSpeedId = Animator.StringToHash("MotionSpeed");
        public static readonly int GroundedId = Animator.StringToHash("Grounded");
        public static readonly int VerticalSpeedId = Animator.StringToHash("VerticalSpeed");
        public static readonly int JumpId = Animator.StringToHash("Jump");
        public static readonly int CrouchId = Animator.StringToHash("Crouch");
        public static readonly int AttackId = Animator.StringToHash("Attack");
        public static readonly int HitId = Animator.StringToHash("Hit");
        public static readonly int HitBackId = Animator.StringToHash("HitBack");
        public static readonly int HitLeftId = Animator.StringToHash("HitLeft");
        public static readonly int HitRightId = Animator.StringToHash("HitRight");
        public static readonly int TurnLeftId = Animator.StringToHash("TurnLeft");
        public static readonly int TurnRightId = Animator.StringToHash("TurnRight");
        public static readonly int DeadId = Animator.StringToHash("Dead");
        public static readonly int DeathIndexId = Animator.StringToHash("DeathIndex");
        public const string EmptyState = "Empty";
        /// <summary>The state tag of a one-shot that roots the body (a hit, a death, an interaction, a pick-up). With
        /// the Use tag (attacks, shots, reloads) it makes IsActing true.</summary>
        public const string ActionTag = "Action";
        public static readonly string[] ActingTags = { ActionTag, CharacterGear.UseTag };

        [Tooltip("The moving slots (locomotion, strafes, crouch), slowest first. Written by the character tools.")]
        [SerializeField] string[] locomotionSlots = Array.Empty<string>();
        [Tooltip("Each slot's measured ground speed in m/s at scale 1. Written by the character tools.")]
        [SerializeField] float[] locomotionSpeeds = Array.Empty<float>();
        [Tooltip("The fastest forward clip's speed in m/s at scale 1: above it the clips play faster. Written by the character tools.")]
        [SerializeField] float topSpeed;
        [Tooltip("How many death clips the set has: Dead = true picks one at random. Written by the character tools.")]
        [SerializeField] int deaths = 1;
        [Tooltip("The layers that play actions (upper body): a reaction or a death sends them back to Empty. Written by the character tools.")]
        [SerializeField] string[] actionLayers = Array.Empty<string>();
        [Tooltip("Full-body layers synced to the action layers: weight 1 while the body stands, 0 while it moves. Written by the character tools.")]
        [SerializeField] string[] stillLayers = Array.Empty<string>();
        [Tooltip("Degrees one turn clip turns (its measured root rotation). Written by the character tools.")]
        [SerializeField] float turnDegrees = 90f;
        [Tooltip("The set has diagonals but no side strafe: a side move turns the body up to 45 degrees onto a diagonal, the spine turns back so the chest keeps facing ahead. Written by the character tools.")]
        [SerializeField] bool sideByTurning;
        [Tooltip("Seconds the still layers take to fade in or out when the body stops or starts.")]
        [SerializeField] float stillFade = 0.15f;
        [Tooltip("Seconds the Speed and Move parameters take to follow the body.")]
        [SerializeField] float speedDamping = 0.1f;
        [Tooltip("Seconds the Speed and Move parameters take to fall when a turn is asked while the legs still run (BrakeForTurn): the body coasts this much shorter before it turns.")]
        [SerializeField] float brakeDamping = 0.04f;
        [Tooltip("Above the fastest clip's speed the clip plays faster, up to this rate, so the feet do not slide.")]
        [SerializeField] float maxMotionSpeed = 1.4f;
        [Tooltip("TurnInPlace starts a turn clip past this many degrees between the body and where it should face.")]
        [SerializeField] float turnThreshold = 45f;
        [Tooltip("Off (the default): while an action plays, Move and TurnThenMove return the velocity scaled to 0, so the body stays where the action roots it. On: the body keeps travelling under an action (an upper-body attack while running); the Speed parameter follows it.")]
        public bool moveWhileActing;
        [Tooltip("Animation drives movement: on the ground Move returns the velocity the locomotion pose shows (the damped Speed, or MoveX and MoveZ, through the blend), not the one asked, so a start from idle speeds up with the legs and a stop slows down with them: a 0.15 s ramp reached run speed while the pose still stood and the planted foot skated 29 cm. Off: Move returns the velocity asked.")]
        public bool travelWithThePose = true;
        [Tooltip("Seconds the travel takes to come back after an action has recovered (it stops at once when one starts).")]
        [SerializeField] float travelReturn = 0.12f;
        [Tooltip("An action without HitEnd or ComboClose events may be cancelled into movement past this share of its clip.")]
        [SerializeField] float cancelAt = 0.7f;
        [Tooltip("Seconds of the blend from a cancelled action into locomotion.")]
        [SerializeField] float cancelBlend = 0.12f;
        [Tooltip("The triggers whose states play on a masked action layer: fired while the body moves, the legs keep walking. Written by the character tools.")]
        [SerializeField] string[] layerTriggers = Array.Empty<string>();
        [Tooltip("While a full-body action plays standing, and while the legs slow down to a stop (travelWithThePose), a foot the clip keeps on the ground holds its place there (foot IK): a standing jab's shuffle slid the feet 5.7 cm, a stop glided them 18 cm into the idle stance. A foot the clip lifts steps freely; once the body stands the held feet step under the pose.")]
        public bool lockFeetWhileActing = true;
        [Tooltip("On a start from standing each planted foot holds (foot IK) where it was seen until the stride lifts it, so the stance does not snap into a stride (a run start at 30 fps jumped both feet 20 to 45 cm). Needs travelWithThePose.")]
        public bool holdFeetOnStart = true;
        [Tooltip("While the body travels on the ground, a foot the stride sets down holds where it landed (foot IK) until the stride lifts it: the ball of the foot stays and the heel rolls about it with the pose, so a stance foot neither creeps (a run's stance slid 5 cm as it sped up) nor swings out in a turn (a 360°/s running turn swung it 12 cm). Every hold (a start, a stop, an action) keeps the ball of the foot, and lets go once it lifts. Needs travelWithThePose and a Humanoid with toes.")]
        public bool holdStanceFeet = true;
        [Tooltip("Metres (at scale 1) the pose may pull a held stance foot (holdStanceFeet) from where it holds before it lets go: past it the leg would stretch.")]
        public float strideHoldReach = 0.25f;
        [Tooltip("TurnThenMove: past this many degrees between facing and the wanted direction the body turns before it travels.")]
        public float moveAngle = 40f;
        [Tooltip("TurnThenMove: degrees per second the body turns while it travels.")]
        public float turnRate = 360f;
        [Tooltip("TurnThenMove: degrees per second the body turns in place when the set has no turn clip (or the angle is under the clip's threshold).")]
        public float turnInPlaceRate = 540f;
        [Tooltip("A body turned while it stands with no turn clip playing (a set without Turn clips, a lock-on): each foot stays planted where it stands (foot IK) and steps, one foot at a time, when the pose has turned it away by stepDistance. Off: the feet orbit the body (a 300°/s pivot slid them 57 cm).")]
        public bool stepFeetWhileTurning = true;
        [Tooltip("Degrees per second the body may turn standing without a turn clip while the feet step (StandingTurnRate): faster and the planted foot twists the leg.")]
        public float stepTurnRate = 160f;
        [Tooltip("Metres (at scale 1) the pose pulls a planted foot away from where it stands before it steps.")]
        public float stepDistance = 0.1f;
        [Tooltip("Seconds of one step of a standing turn.")]
        public float stepTime = 0.22f;
        [Tooltip("Metres (at scale 1) a stepping foot lifts at the middle of its step.")]
        public float stepLift = 0.07f;
        [Tooltip("On the ground, a velocity asked into a collider in the way (a wall, a prop) becomes the slide along it that the body's CharacterController (or capsule) makes, before the legs are told (SlideAlong), and so does the velocity Move returns (a coast, a 2D tree's lag): the legs slow down to the slide, and TurnThenMove turns the body along it, then travels. Nearly head-on (the slide under HeadOnShare of the speed) and in a corner closed to the way asked the body stands. Off, the collider deflects the body under legs that still run the way asked: a run 45 degrees into a wall skidded the stance feet 28 cm, a landing foot deflected off a prop 8.4 cm. Needs a CharacterController or an upright CapsuleCollider on the body or a parent; a body a NavMeshAgent moves is left alone.")]
        public bool slideAlongColliders = true;

        /// <summary>A foot touched the ground in a locomotion clip: 0 for the first foot, 1 for the second, ...</summary>
        public event Action<int> Footstep;
        /// <summary>An event on a clip, by its name: HitStart, Contact, HitEnd, ComboOpen, ComboClose, or the spec's own.</summary>
        public event Action<string> AnimEvent;

        /// <summary>Between an attack's HitStart and HitEnd: deal damage now (or on Contact, once).</summary>
        public bool HitActive { get; private set; }
        /// <summary>Between an attack's ComboOpen and ComboClose: Attack() now plays the next hit of the combo.</summary>
        public bool ComboOpen { get; private set; }
        /// <summary>From the moment an action is asked (attack, shot, hit, death, interaction, pick-up) until its
        /// recovery has blended out: the body does not travel (Move returns 0) unless moveWhileActing.</summary>
        public bool IsActing => acting || asked;
        // the feet an action held step back under the pose before the body travels (a 0.1 s release into a run slid a
        // held foot 39 cm over the ground): the held weight of a lock not yet released, then the steps (StepTurn)
        // (the hold of a stop waits only for the steps: the body still coasts with the legs while it holds)
        bool FeetSettling => Animator != null && Animator.isHuman && lockFeetWhileActing && stepFeetWhileTurning && !Dead
            && ((settling && !settleFromStop) || (actionHeld && !stopHeld && !acting && (lockWeight[0] > 0f || lockWeight[1] > 0f)));

        /// <summary>An action has recovered: the body may turn and travel again.</summary>
        public event Action ActionRecovered;
        /// <summary>The action is in its recovery (after its HitEnd or ComboClose event, or past cancelAt): a Move with
        /// a velocity now cancels it into locomotion. False while dead.</summary>
        public bool CanCancel => IsActing && !Dead && !cancelling && (recovering || ActionTime() >= cancelAt);

        Animator animator;
        HashSet<int> parameters;
        readonly List<int> triggers = new List<int>();
        readonly HashSet<int> fired = new HashSet<int>();   // set since the Animator's last update
        int[] layers;
        int fixedSteps;       // AnimatePhysics: fixed steps seen since a trigger was fired
        float turned;         // degrees of root rotation the turn clips gave since TakeTurn
        float turnLeft;       // degrees TurnInPlace still has to turn (0: none asked)
        float turnScale = 1f; // the turn clip's rotation, scaled to the angle asked
        int[] still;
        float bodyYaw;        // degrees the body is turned onto a diagonal (sideByTurning)
        Transform[] spine;
        bool asked;           // an action's trigger fired, not yet seen by the Animator
        bool acting;          // the Animator plays an action that roots the body (UpdateActing)
        bool recovering;      // the playing action's HitEnd or ComboClose has passed
        bool cancelling;      // Cancel blends into locomotion
        HashSet<int> layerIds;
        float travel = 1f;    // 0 while acting, back to 1 over travelReturn
        Vector3 lunge;        // root motion of an action clip, for TakeLunge
        readonly Vector3[] lockAt = new Vector3[2];         // where each planted foot holds (OnAnimatorIK)
        readonly Quaternion[] lockRot = new Quaternion[2];
        readonly float[] lockWeight = new float[2], groundY = new float[2];
        readonly bool[] locked = new bool[2];
        bool locking;
        bool actionHeld;      // lockWeight is the action lock's (not the step mode's hand-over): its end steps the feet
        bool settling;        // the step mode steps the feet back under the pose after an action (the body waits)
        bool stopAsked;       // Move returned no travel asked (travelWithThePose: the body coasts to a stop, or an action holds it)
        bool stopHeld;        // lockWeight holds the feet of a start, a slowdown or a stop, not an action's
        bool settleFromStop;  // the settle steps follow a stop's hold: a new move does not wait for them
        bool braking;         // BrakeForTurn: this frame's Move brakes the legs fast (a turn asked while they still run)
        bool warnedTop;
        float askedSpeed, shownSpeed;   // what Move was asked and what the legs show (m/s at scale 1)
        float startedAt = -1f;          // a start from standing: the planted feet hold until the stride lifts them
        readonly Vector3[] shownAt = new Vector3[2];    // where each foot's IK goal was last frame (the pose, or held)
        // a standing turn without a turn clip: the feet stay planted and step (OnAnimatorIK, StepTurn)
        bool stepping;                                      // the step mode is on
        float lastYaw = float.NaN, turnedAt = -1f;
        Vector3 lastAt;
        int stepFoot = -1;                                  // the foot that steps now (-1: both planted)
        float stepT;
        Vector3 stepFrom;
        Quaternion stepFromRot;
        readonly Vector3[] goalPos = new Vector3[2];        // the IK goals worked out on the base layer's pass
        readonly Quaternion[] goalRot = new Quaternion[2];
        // the ball of the foot (the Humanoid Toes bone): its place in the foot's IK goal frame, measured on a frame the
        // foot had no IK, and its height over the root as the body stands; a hold keeps it where it landed
        Transform[] toeBones;
        readonly Vector3[] toeOff = new Vector3[2];
        readonly bool[] toeKnown = new bool[2];
        readonly float[] toeRest = { float.MaxValue, float.MaxValue };
        readonly Vector3[] toeAt = new Vector3[2];          // where a held foot's ball stays (world)
        readonly float[] toeLow = new float[2];             // the pose's lowest ball height since the foot was held
        readonly bool[] toeHeld = new bool[2];
        readonly Vector3[] lastToe = new Vector3[2];        // the pose's ball last frame, for its speed
        readonly float[] toeSpeed = new float[2];           // m/s over the ground, the pose's ball (world)
        readonly bool[] footFree = new bool[2];             // no IK on the foot this frame: the pose shows it as it is
        readonly Vector3[] posePos = new Vector3[2];
        readonly Quaternion[] posePose = new Quaternion[2];
        bool poseSeen, toeSeen;
        Collider capsule;                                   // the body's CharacterController or capsule (SlideAlong)
        int capsuleLook = int.MinValue;                     // the frame it was looked for (looked for again while none)
        bool agentMoves;                                    // a NavMeshAgent moves the body: no slide
        readonly RaycastHit[] slideHits = new RaycastHit[8];
        readonly Vector3[] wallNormal = new Vector3[2];     // this frame's walls in the way (flat, out of the wall)
        int walls, wallFrame = -1;
        Vector3 wallAt, castWay, slideIn, slideOut;
        bool headOn;                                        // the last slide asked counted as head-on (hysteresis)

        public Animator Animator => animator != null ? animator : animator = GetComponent<Animator>();

        /// <summary>The measured ground speed (m/s, world units at this scale) of a moving slot such as "walk", "run",
        /// "walk_left" or "crouch_walk"; 0 when the set has no such slot. Move the body at these speeds and the feet
        /// hold the ground.</summary>
        public float SpeedOf(string slot)
        {
            var i = Array.IndexOf(locomotionSlots, slot);
            return i >= 0 && i < locomotionSpeeds.Length ? locomotionSpeeds[i] * Scale : 0f;
        }

        /// <summary>The fastest forward clip's ground speed (m/s, world units at this scale).</summary>
        public float TopSpeed => Top * Scale;

        float Top => topSpeed > 0f ? topSpeed : locomotionSpeeds.Length > 0 ? locomotionSpeeds[locomotionSpeeds.Length - 1] : 0f;
        float Scale => Mathf.Max(0.0001f, transform.lossyScale.y);

        /// <summary>Tells the Animator how fast the body moves over the ground (m/s, world units), facing where it goes.
        /// Call every frame. Returns the speed the motor should move the body at: 0 while an action plays (IsActing).</summary>
        public float Move(float metresPerSecond, float deltaTime) => Move(transform.forward * Mathf.Max(0f, metresPerSecond), deltaTime).magnitude;

        /// <summary>Tells the Animator the body's velocity (m/s, world units and axes). A body that faces one way and
        /// moves another strafes: the 2D tree plays the clips for that direction. Call every frame. Returns the velocity
        /// the motor should move the body with: on the ground the velocity the locomotion pose shows (travelWithThePose:
        /// the legs' damped speed, so a start speeds up and a stop slows down with them), scaled to 0 while an action plays
        /// (IsActing), back over travelReturn after it has recovered; the velocity as given with moveWhileActing.</summary>
        public Vector3 Move(Vector3 velocity, float deltaTime) => Move(velocity, deltaTime, false);

        /// <summary>Move, with exact: the velocity asked comes back as given (the parameters still follow it), for a
        /// dash, a knockback or any impulse the motor drives itself: the pose's speed does not damp it.</summary>
        public Vector3 Move(Vector3 velocity, float deltaTime, bool exact)
        {
            // a velocity into a collider: the legs are told the slide the collider leaves of it (slideAlongColliders)
            if (!exact) velocity = SlideAlong(velocity, deltaTime);
            if (!moveWhileActing && IsActing && CanCancel && new Vector2(velocity.x, velocity.z).sqrMagnitude > 1e-4f) CancelAction();
            var acting = !moveWhileActing && (IsActing || asked || Dead || FeetSettling);
            travel = acting ? 0f : Mathf.MoveTowards(travel, 1f, deltaTime / Mathf.Max(0.01f, travelReturn));
            var flat = new Vector3(velocity.x, 0f, velocity.z) * travel;
            if (sideByTurning) TurnOntoDiagonal(flat, deltaTime);
            // the body's own axes (InverseTransformDirection ignores scale); the thresholds are at prefab scale 1
            var local = transform.InverseTransformDirection(flat) / Scale;
            var speed = new Vector2(local.x, local.z).magnitude;
            // a start from standing (the legs still stand): the feet hold until the stride takes them (OnAnimatorIK)
            if (!acting && speed > 0.1f && Has(SpeedId) && Animator.GetFloat(SpeedId) < 0.1f && startedAt < 0f) startedAt = Time.time;
            if (acting || speed <= 0.1f) startedAt = -1f;
            // a turn asked while the legs still run brakes them fast (BrakeForTurn): the body coasts straight, not yawed
            var damping = braking && speed < 1e-3f ? Mathf.Min(speedDamping, brakeDamping) : speedDamping;
            braking = false;
            if (Has(SpeedId)) Animator.SetFloat(SpeedId, speed, damping, deltaTime);
            if (Has(MoveXId)) Animator.SetFloat(MoveXId, local.x, damping, deltaTime);
            if (Has(MoveZId)) Animator.SetFloat(MoveZId, local.z, damping, deltaTime);
            // the speed the legs show now (the damped parameter): above the fastest clip that clip plays faster
            var shown = Has(SpeedId) ? Animator.GetFloat(SpeedId) : speed;
            var top = Top;
            if (Has(MotionSpeedId)) Animator.SetFloat(MotionSpeedId, top > 0f && shown > top ? Mathf.Min(shown / top, maxMotionSpeed) : 1f);
            stopAsked = flat.sqrMagnitude < 1e-6f;
            askedSpeed = speed;
            shownSpeed = shown;
            if (!warnedTop && top > 0f && speed > top * maxMotionSpeed)
            {
                warnedTop = true;   // the bridge travels as asked; the clips can not keep up: the feet slide
                Debug.LogWarning($"[characters] {name}: Move asked {speed:0.0} m/s, above what the clips show ({top * maxMotionSpeed:0.0} m/s: the fastest clip at maxMotionSpeed); the feet slide");
            }
            if (acting || exact || !travelWithThePose || moveWhileActing) return flat;
            if (Has(GroundedId) && !Animator.GetBool(GroundedId)) return flat;   // in the air: the motor's own
            // the pose's velocity slides too: a stop or a brake coasts ahead, and a 2D tree's damped MoveX and MoveZ lag
            // the slide (a brake for a turn along the wall coasted 0.23 m into it)
            return Slide(PoseVelocity(flat), deltaTime, false);
        }

        /// <summary>The velocity (world) the locomotion pose shows: with MoveX and MoveZ (a 2D tree) their damped values in
        /// the body's axes; else the damped Speed along the way asked (or, as the body stops, the way it faces). Under
        /// 0.1 m/s with nothing asked it is 0, as the bridge counts a body that stands.</summary>
        Vector3 PoseVelocity(Vector3 asked)
        {
            if (Has(MoveXId) && Has(MoveZId))
            {
                var local = new Vector3(Animator.GetFloat(MoveXId), 0f, Animator.GetFloat(MoveZId));
                if (asked.sqrMagnitude < 1e-6f && local.magnitude < 0.1f) return Vector3.zero;
                return transform.TransformDirection(local) * Scale;
            }
            if (!Has(SpeedId)) return asked;
            var shown = Animator.GetFloat(SpeedId);
            // a stop coasts where the legs run: ahead of the body (a 1D tree shows only forward strides)
            var way = asked.sqrMagnitude > 1e-6f ? asked.normalized : transform.forward;
            if (asked.sqrMagnitude < 1e-6f && shown < 0.1f) return Vector3.zero;
            return way * shown * Scale;
        }

        /// <summary>Steers the body toward a wanted velocity (m/s, world): turns it first, then travels. Past moveAngle
        /// it turns in place (a turn clip when the set has one and the angle is past its threshold, else turnInPlaceRate)
        /// and returns 0; within it, it turns at turnRate and returns the velocity, so facing and travel stay within
        /// moveAngle of each other. With strafe (a set with side clips) the body keeps facing and travels any way. While
        /// an action plays it neither turns nor travels. yaw: the degrees to turn the body by this frame (Unity yaw,
        /// positive right), the turn clips' rotation included (do not call TakeTurn as well). Call every frame.</summary>
        public Vector3 TurnThenMove(Vector3 wanted, float deltaTime, out float yaw, bool strafe = false)
        {
            // a way into a collider: the body turns along the slide it leaves (slideAlongColliders), then travels
            var flat = SlideAlong(wanted, deltaTime);
            yaw = TakeTurn();
            if ((!moveWhileActing && (IsActing || asked)) || Dead || flat.sqrMagnitude < 1e-6f || turnLeft != 0f
                || (strafe && Has(MoveXId)))
                return Move(turnLeft != 0f || Dead || (IsActing && !moveWhileActing) ? Vector3.zero : flat, deltaTime);
            var angle = Vector3.SignedAngle(transform.forward, flat, Vector3.up);
            if (Mathf.Abs(angle) > moveAngle)
            {
                var standing = !Has(SpeedId) || Animator.GetFloat(SpeedId) < 0.1f;
                if (!standing && Coasting)
                {
                    // the legs still run: they brake, the body coasts straight and turns once it stands (a turn while
                    // it coasted twisted the held feet and slid the body 0.3 m sideways)
                    BrakeForTurn();
                    return Move(Vector3.zero, deltaTime);
                }
                if (standing && Mathf.Abs(angle) >= turnThreshold && Has(angle > 0f ? TurnRightId : TurnLeftId))
                    TurnInPlace(angle);           // its rotation comes back through yaw on the next frames
                else
                    yaw += Mathf.Clamp(angle, -StandingTurnRate * deltaTime, StandingTurnRate * deltaTime);
                return Move(Vector3.zero, deltaTime);
            }
            yaw += Mathf.Clamp(angle, -turnRate * deltaTime, turnRate * deltaTime);
            return Move(flat, deltaTime);
        }

        /// <summary>The ground velocity (m/s, world) a collider in the way leaves of the velocity asked: what the body's
        /// CharacterController (or upright CapsuleCollider, on the body or a parent) would slide it along this frame,
        /// against a wall, a prop or an open corner of two. 0 head-on (the slide under headOnShare of the speed asked;
        /// once head-on, until it is over headOnShare + 0.1) and in a corner closed to the way asked. Move and
        /// TurnThenMove call it themselves (slideAlongColliders); a motor that turns the body itself turns toward it,
        /// then moves. The velocity as asked (flattened) with nothing in the way, in the air, with no capsule, or on a
        /// body a NavMeshAgent moves. One cast a frame: a second call that frame with the velocity asked or the slide
        /// returned gets the same answer.</summary>
        public Vector3 SlideAlong(Vector3 velocity, float deltaTime) => Slide(velocity, deltaTime, true);

        /// <summary>The share of the speed asked under which a slide counts as head-on: the body stands (stick noise
        /// 5 degrees off a wall's normal turned the body 85 degrees one way and the other).</summary>
        public const float HeadOnShare = 0.35f;

        Vector3 Slide(Vector3 velocity, float deltaTime, bool asked)
        {
            var flat = new Vector3(velocity.x, 0f, velocity.z);
            if (!slideAlongColliders || flat.sqrMagnitude < 1e-6f || deltaTime <= 0f) return flat;
            if (Has(GroundedId) && !Animator.GetBool(GroundedId)) return flat;   // in the air: the motor's own
            if (!FindCapsule()) return flat;
            var body = capsule.transform;
            var frame = Time.frameCount;
            var at = body.position;
            // the same frame, the same place: the walls already found (TurnThenMove then Move, a motor then Move)
            var fresh = frame != wallFrame || at != wallAt;
            if (!fresh && asked && (flat == slideIn || flat == slideOut)) return slideOut;
            // (a way 20 degrees or more off this frame's cast with nothing found: a coast ahead while the way asked
            // was clear may still meet a wall)
            if (fresh || (walls == 0 && Vector3.Angle(flat, castWay) > 20f))
            {
                wallFrame = frame;
                wallAt = at;
                castWay = flat;
                FindWalls(flat, deltaTime);
            }
            var slid = Project(flat);
            if (walls == 0) { if (asked) headOn = false; slid = flat; }
            else
            {
                // head-on: a slide that would turn the body most of the way round for a small share of the speed
                var share = slid.magnitude / flat.magnitude;
                var stand = share < (asked && headOn ? HeadOnShare + 0.1f : HeadOnShare);
                if (asked) headOn = stand;
                if (stand) slid = Vector3.zero;
            }
            if (asked) { slideIn = flat; slideOut = slid; }
            return slid;
        }

        // the velocity left by this frame's walls: one wall, its tangent; two, the slide along the second unless it
        // turns back into the first (a corner closed to the way asked: 0)
        Vector3 Project(Vector3 flat)
        {
            for (var w = 0; w < walls; w++)
            {
                var into = Vector3.Dot(flat, wallNormal[w]);
                if (into < 0f) flat -= wallNormal[w] * into;
            }
            if (walls == 2 && Vector3.Dot(flat, wallNormal[0]) < -1e-3f) return Vector3.zero;
            return flat;
        }

        bool FindCapsule()
        {
            if (capsule == null && Time.frameCount - capsuleLook >= 30) capsuleLook = int.MinValue;   // look again
            if (capsuleLook == int.MinValue)
            {
                capsuleLook = Time.frameCount;
                capsule = GetComponentInParent<CharacterController>();
                if (capsule == null)
                {
                    var c = GetComponentInParent<CapsuleCollider>();
                    capsule = c != null && !c.isTrigger && c.direction == 1 ? c : null;
                }
                // a NavMeshAgent that moves the body travels its own path round the obstacles: left alone
                var agent = GetComponentInParent<UnityEngine.AI.NavMeshAgent>();
                agentMoves = agent != null && agent.updatePosition;
            }
            return capsule != null && capsule.enabled && !capsule.isTrigger && capsule.gameObject.activeInHierarchy && !agentMoves;
        }

        // the walls in the way of this frame's travel (up to two passes: a corner), by a cast of the body's capsule
        void FindWalls(Vector3 flat, float deltaTime)
        {
            walls = 0;
            var body = capsule.transform;
            var s = body.lossyScale;
            var side = Mathf.Max(Mathf.Abs(s.x), Mathf.Abs(s.z));
            Vector3 centre;
            float height, radius, skin, step, walkable;
            if (capsule is CharacterController cc)
            {
                centre = cc.center; height = cc.height; radius = cc.radius;
                skin = cc.skinWidth * side; step = cc.stepOffset * Mathf.Abs(s.y);
                walkable = Mathf.Cos(cc.slopeLimit * Mathf.Deg2Rad);
            }
            else
            {
                var c = (CapsuleCollider)capsule;
                centre = c.center; height = c.height; radius = c.radius;
                skin = c.contactOffset;
                step = c.radius * side;                          // (no step height: the bottom sphere's own rounding)
                walkable = Mathf.Cos(45f * Mathf.Deg2Rad);       // (a Rigidbody has no slope limit: the default CharacterController's)
            }
            radius *= side;
            var half = Mathf.Max(height * Mathf.Abs(s.y) * 0.5f, radius);
            var mid = body.TransformPoint(centre);
            var top = mid + Vector3.up * (half - radius);
            // the bottom sphere raised by the step height: the floor and a step are not in the way
            var bottom = Vector3.MoveTowards(mid - Vector3.up * (half - radius), top, step);
            // the layers the body collides with (the layer matrix, and the collider's own include and exclude)
            var layer = capsule.gameObject.layer;
            var mask = 0;
            for (var l = 0; l < 32; l++) if (!Physics.GetIgnoreLayerCollision(layer, l)) mask |= 1 << l;
            mask = (mask | capsule.includeLayers.value) & ~capsule.excludeLayers.value;
            var dir = flat;
            for (var pass = 0; pass < 2; pass++)
            {
                var speed = dir.magnitude;
                if (speed < 1e-4f) return;
                var way = dir / speed;
                var n = Physics.CapsuleCastNonAlloc(bottom, top, radius, way, slideHits, speed * deltaTime + skin + 0.02f * Scale, mask, QueryTriggerInteraction.Ignore);
                var best = float.MaxValue;
                var normal = Vector3.zero;
                for (var i = 0; i < n; i++)
                {
                    var h = slideHits[i];
                    if (h.collider == null || h.collider == capsule || h.collider.transform.IsChildOf(body)) continue;
                    var nrm = h.normal;
                    if (h.distance <= 0f)
                    {
                        // the capsule starts inside it: its normal is the way out (the cast reports the way back)
                        if (!Physics.ComputePenetration(capsule, body.position, body.rotation, h.collider, h.collider.transform.position, h.collider.transform.rotation, out var outWay, out _)) continue;
                        nrm = outWay;
                    }
                    if (nrm.y > walkable) continue;              // a slope the body walks up
                    var wall = Vector3.ProjectOnPlane(nrm, Vector3.up);
                    if (wall.sqrMagnitude < 1e-6f || Vector3.Dot(way, wall) >= -1e-3f) continue;
                    if (h.distance < best) { best = h.distance; normal = wall.normalized; }
                }
                if (best == float.MaxValue) return;
                wallNormal[walls++] = normal;
                dir = Project(flat);
            }
        }

        /// <summary>The legs still carry the body (travelWithThePose: the pose shows 0.1 m/s or more): a motor that
        /// wants to turn the body in place waits for it to stand, asks for no travel, and calls BrakeForTurn so it
        /// stands sooner.</summary>
        public bool Coasting => travelWithThePose && !moveWhileActing && !IsActing && shownSpeed >= 0.1f;

        /// <summary>The next Move brakes the legs over brakeDamping, not speedDamping: a turn asked while the body
        /// still coasts (TurnThenMove calls it itself).</summary>
        public void BrakeForTurn() => braking = true;

        /// <summary>The root motion an action's clip moved the body by since the last call (world units): a lunge.
        /// Zero for the kit's in-place clips. Add it to the body's position while IsActing.</summary>
        public Vector3 TakeLunge()
        {
            var l = lunge;
            lunge = Vector3.zero;
            return l;
        }

        /// <summary>A set without side strafes: a move to the side turns the body up to 45 degrees toward (or away from)
        /// it, so the 2D tree plays a diagonal; LateUpdate turns the spine back so the chest keeps its aim.</summary>
        void TurnOntoDiagonal(Vector3 flat, float deltaTime)
        {
            var facing = transform.rotation * Quaternion.Euler(0f, -bodyYaw, 0f);   // where the motor faces the body
            var target = 0f;
            if (flat.sqrMagnitude > 1e-4f)
            {
                var local = Quaternion.Inverse(facing) * flat;
                var a = Mathf.Atan2(local.x, local.z) * Mathf.Rad2Deg;   // 0 ahead, 90 right
                var abs = Mathf.Abs(a);
                if (abs > 45f && abs < 135f) target = Mathf.Sign(a) * (abs <= 90f ? abs - 45f : abs - 135f);
            }
            bodyYaw = Mathf.MoveTowards(bodyYaw, target, 360f * deltaTime);
            transform.rotation = facing * Quaternion.Euler(0f, bodyYaw, 0f);
        }

        /// <summary>On the ground or in the air, and how fast the body rises (positive) or falls (m/s).</summary>
        public void SetGrounded(bool grounded, float verticalSpeed = 0f)
        {
            if (Has(GroundedId)) Animator.SetBool(GroundedId, grounded);
            if (Has(VerticalSpeedId)) Animator.SetFloat(VerticalSpeedId, verticalSpeed / Scale);
        }

        /// <summary>Crouched: the Crouch tree (crouch idle and walk on Speed) instead of Locomotion.</summary>
        public bool Crouch
        {
            get => Has(CrouchId) && Animator.GetBool(CrouchId);
            set { if (Has(CrouchId)) Animator.SetBool(CrouchId, value); }
        }

        /// <summary>Starts a jump. Taken on the Animator's next update (from locomotion or a landing), else dropped:
        /// a jump pressed in the air or during an attack never fires later.</summary>
        public void Jump() => Fire(JumpId);

        /// <summary>An attack. With a combo on an action layer: the first hit when no action plays, the next hit inside
        /// the combo window (ComboOpen), else nothing.</summary>
        public void Attack()
        {
            if (!Has(AttackId) || Dead) return;
            if (ActionPlaying() && !ComboOpen) return;
            ComboOpen = false;
            Fire(AttackId);
        }

        /// <summary>The hit from the front (or the only hit of the set).</summary>
        public void Hit() => Trigger(HitId);

        /// <summary>A hit from where the attacker stands: HitBack, HitLeft or HitRight when the set has them, else Hit.</summary>
        public void HitFrom(Vector3 attackerPosition)
        {
            var local = transform.InverseTransformPoint(attackerPosition);
            var angle = Mathf.Atan2(local.x, local.z) * Mathf.Rad2Deg;   // 0 in front, 90 on the right
            var id = Mathf.Abs(angle) <= 45f ? HitId : Mathf.Abs(angle) >= 135f ? HitBackId : angle < 0f ? HitLeftId : HitRightId;
            Trigger(Has(id) ? id : HitId);
        }

        /// <summary>Turns in place when the body is far enough from where it should face: degrees as Unity measures yaw
        /// (positive turns right: Vector3.SignedAngle(transform.forward, wanted, Vector3.up)). The clip's root rotation
        /// comes back through TakeTurn: the motor turns the body by it. Returns whether a turn is under way (this one,
        /// or one already turning: IsTurning); a motor calls it every frame it wants to face elsewhere and turns the body
        /// by TakeTurn, never by hand, while it returns true.</summary>
        public bool TurnInPlace(float degrees) => IsTurning || StartTurn(degrees);

        bool StartTurn(float degrees)
        {
            if (Mathf.Abs(degrees) < turnThreshold) return false;
            var id = degrees > 0f ? TurnRightId : TurnLeftId;
            if (!Has(id) || Dead) return false;
            // the clip turns turnDegrees: up to one and a half of it is one clip, scaled; more chains clips (a 180)
            turnLeft = degrees;
            turnScale = Mathf.Abs(degrees) <= 1.5f * turnDegrees ? Mathf.Clamp(Mathf.Abs(degrees) / Mathf.Max(1f, turnDegrees), 0.5f, 1.5f) : 1f;
            Trigger(id);
            return true;
        }

        /// <summary>Degrees per second a motor turns the body standing when no turn clip turns it (TurnInPlace returned
        /// false): turnInPlaceRate, capped at stepTurnRate while the feet step (stepFeetWhileTurning on a Humanoid).</summary>
        public float StandingTurnRate => stepFeetWhileTurning && Animator.isHuman ? Mathf.Min(turnInPlaceRate, stepTurnRate) : turnInPlaceRate;

        /// <summary>A turn clip turns the body now, or one asked by TurnInPlace still has degrees to give (TakeTurn).</summary>
        public bool IsTurning
        {
            get
            {
                if (turnLeft != 0f) return true;
                if (Animator.runtimeAnimatorController == null || !Animator.isInitialized) return false;
                var cur = Animator.GetCurrentAnimatorStateInfo(0);
                return cur.IsName("TurnLeft") || cur.IsName("TurnRight")
                       || (Animator.IsInTransition(0) && (Animator.GetNextAnimatorStateInfo(0).IsName("TurnLeft") || Animator.GetNextAnimatorStateInfo(0).IsName("TurnRight")));
            }
        }

        /// <summary>The degrees (Unity yaw, positive = right) a turn clip turned the body since the last call: rotate the
        /// body by it every frame (body.Rotate(0, character.TakeTurn(), 0)), or the turn snaps back when it ends. With
        /// TurnInPlace the sum is the angle asked: one clip scaled, or several in a row (a 180).</summary>
        public float TakeTurn()
        {
            var t = turned;
            turned = 0f;
            return t;
        }

        /// <summary>True plays a death (one at random when the set has several) and holds its last pose, clears every
        /// trigger and stops the actions; false stands the character up again. Triggers fired while dead are ignored,
        /// so nothing plays on revive that was pressed before it.</summary>
        public bool Dead
        {
            get => Has(DeadId) && Animator.GetBool(DeadId);
            set
            {
                if (!Has(DeadId)) return;
                if (value && !Animator.GetBool(DeadId))
                {
                    ResetTriggers();
                    Interrupt();
                    turnLeft = 0f;
                    if (Has(DeathIndexId)) Animator.SetInteger(DeathIndexId, UnityEngine.Random.Range(0, Mathf.Max(1, deaths)));
                }
                Animator.SetBool(DeadId, value);
            }
        }

        /// <summary>Fires a trigger of an extra slot by its parameter name ("Roll", "Interact", "Shoot", ...). Ignored
        /// while dead; dropped when the Animator does not take it on its next update. A reaction (Hit..., Stagger)
        /// sends the action layers back to Empty.</summary>
        public void Trigger(string parameter) => Trigger(Animator.StringToHash(parameter), parameter);

        public void Trigger(int id) => Trigger(id, null);

        void Trigger(int id, string name)
        {
            if (id == AttackId) { Attack(); return; }
            if (!Has(id) || Dead) return;
            if (IsReaction(id, name)) Interrupt();
            Fire(id);
        }

        void Fire(int id)
        {
            if (!Has(id) || Dead) return;
            Animator.SetTrigger(id);
            fired.Add(id);
            fixedSteps = 0;
            // the body stops now, not one Animator update later: the motor's Move this frame already returns 0 (an
            // upper-body action fired while the body moves leaves the legs walking: no stop)
            if (id == JumpId || id == TurnLeftId || id == TurnRightId || id == RollId) return;
            if (LayerTrigger(id) && Has(SpeedId) && Animator.GetFloat(SpeedId) >= 0.1f) return;
            asked = true;
            recovering = cancelling = false;
        }

        bool LayerTrigger(int id)
        {
            if (layerIds == null) layerIds = new HashSet<int>(layerTriggers.Select(Animator.StringToHash));
            return layerIds.Contains(id);
        }

        /// <summary>Ends the action now with a cancelBlend into locomotion (or the crouch), the action layers to Empty:
        /// Move calls it when the motor asks to travel while CanCancel; a motor may call it itself.</summary>
        public void CancelAction()
        {
            if (!IsActing || Dead) return;
            cancelling = true;
            ComboOpen = HitActive = false;
            if (Tagged(Animator.GetCurrentAnimatorStateInfo(0)) || (Animator.IsInTransition(0) && Tagged(Animator.GetNextAnimatorStateInfo(0))))
                Animator.CrossFadeInFixedTime(Crouch ? "Crouch" : "Locomotion", cancelBlend, 0);
            foreach (var l in Layers())
                if (!Animator.GetCurrentAnimatorStateInfo(l).IsName(EmptyState) || Animator.IsInTransition(l))
                    Animator.CrossFadeInFixedTime(EmptyState, cancelBlend, l);
        }

        static bool Tagged(AnimatorStateInfo info)
        {
            foreach (var tag in ActingTags) if (info.IsTag(tag)) return true;
            return false;
        }

        /// <summary>How far the playing action is through its clip (0..1; the furthest layer that roots the body).</summary>
        float ActionTime()
        {
            if (Animator.runtimeAnimatorController == null || !Animator.isInitialized) return 0f;
            var t = 0f;
            var cur = Animator.GetCurrentAnimatorStateInfo(0);
            if (Tagged(cur)) t = Mathf.Max(t, cur.normalizedTime);
            foreach (var l in StillLayers())
            {
                var c = Animator.GetCurrentAnimatorStateInfo(l);
                if (Tagged(c)) t = Mathf.Max(t, c.normalizedTime);
            }
            return t;
        }

        static readonly int RollId = Animator.StringToHash("Roll");

        /// <summary>Whether the legs play an action, not locomotion: on the base layer a tagged state plays, is being
        /// entered or left (its exit blend not over); on a full-body copy of an action layer (weighted while the body
        /// stands) a state other than Empty plays or blends. A masked layer alone leaves the legs walking.</summary>
        bool StateActing()
        {
            if (Animator.runtimeAnimatorController == null || !Animator.isInitialized) return false;
            if (Tagged(Animator.GetCurrentAnimatorStateInfo(0)) || (Animator.IsInTransition(0) && Tagged(Animator.GetNextAnimatorStateInfo(0))))
                return true;
            foreach (var l in StillLayers())
                if (Animator.GetLayerWeight(l) > 0.01f && (!Animator.GetCurrentAnimatorStateInfo(l).IsName(EmptyState) || Animator.IsInTransition(l)))
                    return true;
            return false;
        }

        // after each Animator update: acting while the legs play an action (or one was just asked)
        void UpdateActing()
        {
            var now = StateActing();
            var was = acting;     // an asked action the Animator dropped never played: no ActionRecovered for it
            asked = false;
            acting = now;
            if (was && !now)
            {
                recovering = cancelling = false;
                ActionRecovered?.Invoke();
            }
        }

        static bool IsReaction(int id, string name) =>
            id == HitId || id == HitBackId || id == HitLeftId || id == HitRightId
            || (name != null && (name.StartsWith("Hit", StringComparison.Ordinal) || name == "Stagger"));

        /// <summary>Sends every action layer back to its Empty state at once (a reaction, a death).</summary>
        public void Interrupt()
        {
            ComboOpen = false;
            HitActive = false;
            foreach (var l in Layers())
                if (!Animator.GetCurrentAnimatorStateInfo(l).IsName(EmptyState) || Animator.IsInTransition(l))
                    Animator.CrossFadeInFixedTime(EmptyState, 0.1f, l);
        }

        /// <summary>Whether an action layer plays an action now.</summary>
        public bool ActionPlaying()
        {
            foreach (var l in Layers())
                if (!Animator.GetCurrentAnimatorStateInfo(l).IsName(EmptyState) || Animator.IsInTransition(l)) return true;
            return false;
        }

        int[] Layers()
        {
            if (layers != null) return layers;
            if (Animator.runtimeAnimatorController == null || !Animator.isInitialized) return Array.Empty<int>();
            var found = new List<int>();
            foreach (var n in actionLayers)
            {
                var i = Animator.GetLayerIndex(n);
                if (i > 0) found.Add(i);
            }
            return layers = found.ToArray();
        }

        /// <summary>Clears every trigger of the controller.</summary>
        public void ResetTriggers()
        {
            fired.Clear();
            Has(SpeedId);   // reads the controller's parameters once
            foreach (var id in triggers) Animator.ResetTrigger(id);
        }

        // The Animator updates after Update (and after coroutines) and before LateUpdate: a trigger still set here was
        // not taken by that update. A trigger fired after this LateUpdate waits for the next frame's update, then this.
        void LateUpdate()
        {
            if (Animator.updateMode != AnimatorUpdateMode.Fixed) { DropUntaken(); UpdateActing(); }
            Late();
            MeasureToes();
        }

        /// <summary>What the bridge does after each Animator update (LateUpdate in play). An edit-mode tool that steps
        /// the Animator itself calls BeforeAnimator(dt), Animator.Update(dt), then this.</summary>
        public void AfterAnimator()
        {
            DropUntaken();
            UpdateActing();
            Late();
            MeasureToes();
        }

        // After the Animator wrote the pose: where the ball of each foot sits in its IK goal's frame (rigid bones: one
        // value), read on a frame the foot had no IK, and the ball's height over the root as the body stands.
        void MeasureToes()
        {
            if (!poseSeen || !Animator.isHuman) return;
            if (!toeSeen)
            {
                toeSeen = true;
                toeBones = new[] { Animator.GetBoneTransform(HumanBodyBones.LeftToes), Animator.GetBoneTransform(HumanBodyBones.RightToes) };
            }
            if (acting || asked || Dead || ActionPlaying()) return;
            var stands = (!Has(SpeedId) || Animator.GetFloat(SpeedId) < 0.1f) && (!Has(GroundedId) || Animator.GetBool(GroundedId));
            for (var i = 0; i < 2; i++)
            {
                if (!footFree[i] || toeBones[i] == null) continue;
                var off = Quaternion.Inverse(posePose[i]) * (toeBones[i].position - posePos[i]);
                toeOff[i] = toeKnown[i] ? Vector3.Lerp(toeOff[i], off, 0.2f) : off;
                toeKnown[i] = true;
                if (stands) toeRest[i] = Mathf.Min(toeRest[i], (toeBones[i].position.y - transform.position.y) / Scale);
            }
        }

        void Late()
        {
            if (Layers().Length > 0 && !ActionPlaying()) ComboOpen = HitActive = false;
            // a turn asked past what one clip turns: the next clip once the body stands in Locomotion again
            if (turnLeft != 0f && !Animator.IsInTransition(0) && Animator.GetCurrentAnimatorStateInfo(0).IsName("Locomotion") && !fired.Contains(TurnLeftId) && !fired.Contains(TurnRightId))
            {
                if (Mathf.Abs(turnLeft) >= turnThreshold) StartTurn(turnLeft);
                else turnLeft = 0f;
            }
            if (sideByTurning && Mathf.Abs(bodyYaw) > 0.01f) KeepTheAim();
        }

        // The full-body copies of the action layers play while the body stands: a standing attack keeps its step and
        // its pelvis turn; while the body moves, the masked layer keeps the legs walking. Before the Animator updates.
        void Update() => BeforeAnimator(Time.deltaTime);

        /// <summary>What the bridge does before each Animator update (Update in play): the full-body copies of the action
        /// layers fade in while the body stands and out while it moves (or while a cancel blends into locomotion).</summary>
        public void BeforeAnimator(float deltaTime)
        {
            footFree[0] = footFree[1] = true;
            poseSeen = false;
            var layers = StillLayers();
            if (layers.Length == 0 || !Has(SpeedId)) return;
            var target = Animator.GetFloat(SpeedId) < 0.1f && !cancelling ? 1f : 0f;
            foreach (var l in layers)
                Animator.SetLayerWeight(l, Mathf.MoveTowards(Animator.GetLayerWeight(l), target, deltaTime / Mathf.Max(0.01f, stillFade)));
        }

        int[] StillLayers()
        {
            if (still != null) return still;
            if (Animator.runtimeAnimatorController == null || !Animator.isInitialized) return Array.Empty<int>();
            var found = new List<int>();
            foreach (var n in stillLayers)
            {
                var i = Animator.GetLayerIndex(n);
                if (i > 0) found.Add(i);
            }
            return still = found.ToArray();
        }

        // the spine turned back by the body's turn onto a diagonal, so the chest (and an aim) keeps facing ahead
        void KeepTheAim()
        {
            if (spine == null)
            {
                spine = Animator.isHuman ? new[] { HumanBodyBones.Spine, HumanBodyBones.Chest, HumanBodyBones.UpperChest }
                    .Select(Animator.GetBoneTransform).Where(t => t != null).ToArray() : Array.Empty<Transform>();
            }
            if (spine.Length == 0) return;
            float[] share = spine.Length == 3 ? new[] { 0.44f, 0.39f, 0.17f } : spine.Length == 2 ? new[] { 0.55f, 0.45f } : new[] { 1f };
            for (var i = 0; i < spine.Length; i++)
                spine[i].rotation = Quaternion.AngleAxis(-bodyYaw * share[i], Vector3.up) * spine[i].rotation;
        }

        // AnimatePhysics: the Animator updates after the scripts' FixedUpdate, so a trigger is judged at the fixed step after.
        void FixedUpdate()
        {
            if (Animator.updateMode != AnimatorUpdateMode.Fixed) return;
            if (fired.Count > 0 && fixedSteps++ > 0) DropUntaken();
            if (fixedSteps > 0 || fired.Count == 0) UpdateActing();
        }

        void DropUntaken()
        {
            if (fired.Count == 0) return;
            foreach (var id in fired)
            {
                if (!Animator.GetBool(id)) continue;
                Animator.ResetTrigger(id);
                if (id == TurnLeftId || id == TurnRightId) turnLeft = 0f;   // not taken (moving): the turn is off
            }
            fired.Clear();
        }

        // The root motion of the clips: only a turn keeps any (its rotation); every other clip is in place. With this
        // method Unity never moves the body by itself: the motor does, with TakeTurn for a turn.
        void OnAnimatorMove()
        {
            var y = Animator.deltaRotation.eulerAngles.y;
            if (y > 180f) y -= 360f;
            if (turnLeft != 0f)
            {
                // scaled to the angle asked, and never past it
                y *= turnScale;
                if (Mathf.Sign(y) != Mathf.Sign(turnLeft)) y = 0f;
                else if (Mathf.Abs(y) > Mathf.Abs(turnLeft)) y = turnLeft;
                turnLeft -= y;
            }
            turned += y;
            if (IsActing) lunge += Animator.deltaPosition;
        }

        // Planted feet hold during a standing action: on the first frame of the action each foot's height is the
        // ground; while the clip keeps a foot within 3 cm of it the foot stays where it was planted (its height and
        // tilt the clip's, its heading held; never under the ground), lifted it steps freely, set down it plants anew. A foot is held at
        // once; when the action has blended out, each held foot steps to where the pose puts it, one foot at a time
        // (StepTurn), while Move holds the body (FeetSettling). The base layer and the
        // full-body copies of the action layers have an IK pass.
        void OnAnimatorIK(int layer)
        {
            if (!Animator.isHuman) return;
            if (StepTurn(layer)) return;
            var actionOn = lockFeetWhileActing && !moveWhileActing && acting && travel <= 0.001f && !Dead;
            // a stop: while the legs slow down to idle (travelWithThePose) a planted foot holds too, so the walk's
            // stance does not glide into the idle stance (an 18 cm slide); once the body stands the feet step there
            // (held on into an action asked as the body stops, until the action's own lock takes the feet: a frame
            // between the two let a held foot go toward the pose)
            var stopOn = lockFeetWhileActing && travelWithThePose && !moveWhileActing && stopAsked && !Dead && Has(SpeedId)
                && (Animator.GetFloat(SpeedId) >= 0.1f || asked || acting || ActionPlaying()) && (!Has(GroundedId) || Animator.GetBool(GroundedId));
            // a slowdown (asked under what the legs show, not 0) glided the stance 6 cm: it holds the same way
            var ground = !Has(GroundedId) || Animator.GetBool(GroundedId);
            var locomotion = lockFeetWhileActing && travelWithThePose && !moveWhileActing && !Dead && !acting && !asked && ground;
            stopOn |= locomotion && !stopAsked && askedSpeed < shownSpeed - 0.3f;
            // a start from standing: the damped Speed crosses idle to walk in a frame or two and snapped the stance into
            // a stride (both feet jumped 20 to 45 cm); each planted foot holds until the pose lifts it. The hold ends
            // once both feet are free (a run's flight), at the latest 1 s in
            var startOn = holdFeetOnStart && locomotion && startedAt >= 0f && !stopAsked;
            if (startOn && Time.time - startedAt > 0.3f && ((!locked[0] && !locked[1]) || Time.time - startedAt > 1f)) startOn = false;
            if (!startOn && startedAt >= 0f && Time.time - startedAt > 0.3f) startedAt = -1f;
            stopOn |= startOn;
            // the stride (holdStanceFeet): on the ground the legs carry the body, a foot the stride sets down holds
            var balls = toeKnown[0] && toeKnown[1] && toeRest[0] < float.MaxValue && toeRest[1] < float.MaxValue;
            var strideOn = holdStanceFeet && locomotion && balls && !stopOn && !stopAsked && Has(SpeedId) && Animator.GetFloat(SpeedId) >= 0.1f;
            var on = actionOn || stopOn || strideOn;
            var dt = Time.deltaTime > 0f ? Time.deltaTime : 1f / 60f;
            for (var i = 0; i < 2; i++)
            {
                var goal = i == 0 ? AvatarIKGoal.LeftFoot : AvatarIKGoal.RightFoot;
                var p = Animator.GetIKPosition(goal);
                var r = Animator.GetIKRotation(goal);
                // the pose's ball of the foot, and how fast it moves over the ground (a stance foot barely moves)
                var ball = toeKnown[i];
                var pt = ball ? p + r * toeOff[i] : p;
                if (layer == 0)
                {
                    posePos[i] = p;
                    posePose[i] = r;
                    poseSeen = true;
                    toeSpeed[i] = Vector3.ProjectOnPlane(pt - lastToe[i], Vector3.up).magnitude / dt;
                    lastToe[i] = pt;
                }
                if (on)
                {
                    // the ground is where the foot is on the first frame, never above the floor the body stands on
                    // (the ankle a sole's height over the root, a heel up to 3 cm): a foot in the air there was held
                    // 7 cm up for the whole action. The stride's ground follows the body (a slope, a step)
                    var floor = transform.position.y + (i == 0 ? Animator.leftFeetBottomHeight : Animator.rightFeetBottomHeight) * Scale + 0.03f * Scale;
                    if (!locking) groundY[i] = Mathf.Min(p.y, floor);
                    else if (strideOn) groundY[i] = floor;
                    bool planted;
                    if (strideOn)
                    {
                        // the stride sets the ball down low and slow (a swing moves it at up to twice the body's speed);
                        // held, it lets go once the pose lifts it 3 cm over the lowest it was held at
                        planted = locked[i] && toeHeld[i] ? pt.y < toeLow[i] + 0.03f * Scale
                            : pt.y < transform.position.y + (toeRest[i] + 0.03f) * Scale && toeSpeed[i] < (0.5f * shownSpeed + 0.3f) * Scale;
                    }
                    else
                    {
                        // (a start lets a foot go only once the stride clearly lifts it: the snapped stride raised a heel
                        // past 3 cm and the release slid the foot)
                        planted = p.y < groundY[i] + (startOn ? 0.06f : 0.03f) * Scale;
                        // the heel rolls up while the ball stays down: still planted (a release there glided the ball 5 cm)
                        if (!planted && locked[i] && toeHeld[i]) planted = pt.y < toeLow[i] + 0.015f * Scale;
                    }
                    // a foot plants where it is seen: a foot the step mode or the last lock still holds (an attack asked
                    // while the feet step back) stays there, it does not snap to the pose
                    // a start plants each foot where it was seen last frame, not part way to the stride the pose snapped to
                    // (a turn's hand-over still fading put a foot a third of the way there: 7 cm in a frame)
                    if (startOn && !locking && layer == 0) { lockAt[i] = shownAt[i]; lockWeight[i] = 1f; }
                    if (planted && !locked[i])
                    {
                        var w = Mathf.Clamp01(lockWeight[i]);
                        lockAt[i] = Vector3.Lerp(p, lockAt[i], w);
                        lockRot[i] = Quaternion.Slerp(r, lockRot[i], w);
                        // the ball of the foot holds from here: the heel rolls about it with the pose's tilt
                        toeHeld[i] = ball;
                        if (ball) toeAt[i] = lockAt[i] + Heading(lockRot[i], r) * toeOff[i];
                        toeLow[i] = pt.y;
                    }
                    else if (planted && toeHeld[i])
                    {
                        // a stride's foot turns with the body on its ball (a running turn); other holds keep its heading
                        if (strideOn) lockRot[i] = r;
                        toeLow[i] = Mathf.Min(toeLow[i], pt.y);
                        var at = toeAt[i] - Heading(lockRot[i], r) * toeOff[i];
                        lockAt[i] = new Vector3(at.x, lockAt[i].y, at.z);
                    }
                    // the pose pulls a stance foot further than a leg reaches: it goes
                    if (planted && strideOn && Vector3.ProjectOnPlane(p - lockAt[i], Vector3.up).magnitude > strideHoldReach * Scale) planted = false;
                    locked[i] = planted;
                    if (!planted) toeHeld[i] = false;
                }
                else locked[i] = toeHeld[i] = false;
                if (layer == 0)     // held at once; let go over 0.1 s
                    lockWeight[i] = locked[i] ? 1f : Mathf.MoveTowards(lockWeight[i], 0f, dt / 0.1f);
                if (layer == 0) shownAt[i] = Vector3.Lerp(p, new Vector3(lockAt[i].x, p.y, lockAt[i].z), Mathf.Clamp01(lockWeight[i]));
                if (lockWeight[i] <= 0f) continue;
                footFree[i] = false;
                Animator.SetIKPositionWeight(goal, lockWeight[i]);
                Animator.SetIKRotationWeight(goal, lockWeight[i]);
                var rot = Heading(lockRot[i], Animator.GetIKRotation(goal));
                Animator.SetIKPosition(goal, OnGround(i, new Vector3(lockAt[i].x, p.y, lockAt[i].z), rot));
                Animator.SetIKRotation(goal, rot);
            }
            if (layer == 0)
            {
                // (a locomotion hold right after an action's is a locomotion hold: as the action's, Move held the body
                // while its feet stayed planted, and the autopilot stood stuck)
                if (actionOn) stopHeld = false;
                else if (stopOn || strideOn) stopHeld = true;
                locking = on;
                if (on) actionHeld = true;
                else if (lockWeight[0] <= 0f && lockWeight[1] <= 0f) actionHeld = stopHeld = false;
            }
        }

        // A standing turn with no turn clip (the set has none, or a motor turns the body by hand while it stands): each
        // foot stays where it was planted while the body turns over it; when the pose has pulled a foot stepDistance
        // away, that foot steps (lifted stepLift, over stepTime) to where the pose puts it, one foot at a time. The turn
        // is seen from the body's yaw; the mode stays on after the turn until both feet are back under the pose, so
        // the end of the turn neither snaps nor slides a foot. The end of a standing action's foot lock starts the mode
        // too: the held feet step back under the pose (a 0.1 s release popped them 45 cm into the idle stance). True
        // while it holds the feet (the action lock waits).
        bool StepTurn(int layer)
        {
            if (layer != 0)
            {
                if (!stepping) return false;
                for (var i = 0; i < 2; i++) SetFoot(i, goalPos[i], goalRot[i]);
                return true;
            }
            var yaw = transform.eulerAngles.y;
            var now = Time.time;
            if (!float.IsNaN(lastYaw) && Mathf.Abs(Mathf.DeltaAngle(lastYaw, yaw)) > 0.05f) turnedAt = now;
            lastYaw = yaw;
            var dt = Time.deltaTime > 0f ? Time.deltaTime : 1f / 60f;
            // the body travels (a move has begun before Speed rose): the feet walk with the pose, not planted
            var travelling = Vector3.ProjectOnPlane(transform.position - lastAt, Vector3.up).magnitude > 0.05f * Scale * dt;
            lastAt = transform.position;
            var standing = (!Has(SpeedId) || Animator.GetFloat(SpeedId) < 0.1f) && (!Has(GroundedId) || Animator.GetBool(GroundedId));
            var can = stepFeetWhileTurning && standing && !travelling && !Dead && !acting && !asked && !IsTurning && !Animator.IsInTransition(0);
            var turning = can && now - turnedAt < 0.1f;
            var p = new Vector3[2];
            var r = new Quaternion[2];
            for (var i = 0; i < 2; i++)
            {
                var goal = i == 0 ? AvatarIKGoal.LeftFoot : AvatarIKGoal.RightFoot;
                p[i] = Animator.GetIKPosition(goal);
                r[i] = Animator.GetIKRotation(goal);
            }
            if (!stepping)
            {
                // the action's foot lock has ended (its weight still holds a foot) and the body stands
                var released = can && actionHeld && (lockWeight[0] > 0f || lockWeight[1] > 0f);
                if (!turning && !released) return false;
                settling = released;
                settleFromStop = released && stopHeld;
                actionHeld = locking = stopHeld = false;
                // the turn starts: both feet plant where they stand now (where the action lock still holds them, else
                // where the pose has them): a turn out of an action's recovery must not snap a held foot
                stepping = true;
                stepFoot = -1;
                for (var i = 0; i < 2; i++)
                {
                    var w = Mathf.Clamp01(lockWeight[i]);
                    goalPos[i] = Vector3.Lerp(p[i], new Vector3(lockAt[i].x, p[i].y, lockAt[i].z), w);
                    goalRot[i] = Quaternion.Slerp(r[i], lockRot[i], w);
                    locked[i] = false;
                    lockWeight[i] = 0f;
                }
            }
            else if (!can && (stepFoot < 0 || travelling || !standing))
            {
                // a move, an action or a turn clip takes over: the feet follow the pose again, let go over 0.1 s. A
                // move ends a step under way too: the planted foot goes straight to the start's hold, the lifted one
                // to the stride (a step that went on chasing the pose of a body already running dragged it 15 cm)
                stepping = settling = false;
                HandOver();
                return false;
            }
            // how far the pose pulls each foot from where it is held (after the mode starts: a release starts it with
            // the feet apart and no turn, so the step must see the pull on its first frame)
            var off = new float[2];
            for (var i = 0; i < 2; i++) off[i] = Vector3.ProjectOnPlane(p[i] - goalPos[i], Vector3.up).magnitude;
            var settle = 0.005f * Scale;
            if (stepFoot < 0)
            {
                // the foot the pose pulls the furthest steps: past stepDistance while turning, past settle after it
                var far = off[0] >= off[1] ? 0 : 1;
                if (off[far] > (turning ? stepDistance * Scale : settle))
                {
                    stepFoot = far;
                    stepT = 0f;
                    stepFrom = goalPos[far];
                    stepFromRot = goalRot[far];
                }
                else if (!turning)
                {
                    stepping = settling = false;      // both feet are back under the pose: it holds them again
                    HandOver();
                    return false;
                }
            }
            if (stepFoot >= 0)
            {
                var i = stepFoot;
                // a short settle step is quicker and lower than a turn's step
                var length = Vector3.ProjectOnPlane(p[i] - stepFrom, Vector3.up).magnitude;
                var share = Mathf.Clamp01(length / Mathf.Max(0.01f, stepDistance * Scale));
                stepT = Mathf.Min(1f, stepT + dt / Mathf.Max(0.05f, stepTime * Mathf.Lerp(0.6f, 1f, share)));
                var e = Mathf.SmoothStep(0f, 1f, stepT);
                var at = Vector3.Lerp(stepFrom, p[i], e);
                at.y = Mathf.Lerp(stepFrom.y, p[i].y, e) + Mathf.Sin(stepT * Mathf.PI) * Mathf.Max(0.03f, stepLift * share) * Scale;
                goalPos[i] = at;
                goalRot[i] = Quaternion.Slerp(stepFromRot, r[i], e);
                if (stepT >= 1f) { goalPos[i] = p[i]; goalRot[i] = r[i]; stepFoot = -1; }
            }
            for (var i = 0; i < 2; i++)
            {
                // a planted foot keeps its place; its height follows the pose
                if (i != stepFoot) goalPos[i] = new Vector3(goalPos[i].x, p[i].y, goalPos[i].z);
                SetFoot(i, goalPos[i], goalRot[i]);
            }
            return true;
        }

        // the feet where the step mode left them, let go over 0.1 s by the action lock's blend (no snap)
        void HandOver()
        {
            for (var i = 0; i < 2; i++) { lockAt[i] = goalPos[i]; lockRot[i] = goalRot[i]; lockWeight[i] = 1f; locked[i] = false; }
            stepFoot = -1;
        }

        void SetFoot(int i, Vector3 position, Quaternion rotation)
        {
            var goal = i == 0 ? AvatarIKGoal.LeftFoot : AvatarIKGoal.RightFoot;
            rotation = Heading(rotation, Animator.GetIKRotation(goal));
            shownAt[i] = position;
            footFree[i] = false;
            Animator.SetIKPositionWeight(goal, 1f);
            Animator.SetIKRotationWeight(goal, 1f);
            Animator.SetIKPosition(goal, OnGround(i, position, rotation));
            Animator.SetIKRotation(goal, rotation);
        }

        // a held foot keeps the way it points (its heading) and takes its tilt from the pose: the tilt held from the
        // run's last stride (heel up, toes down) with the foot set on the ground sank the toes 9 cm into the floor
        static Quaternion Heading(Quaternion held, Quaternion pose)
        {
            var a = Vector3.ProjectOnPlane(held * Vector3.forward, Vector3.up);
            var b = Vector3.ProjectOnPlane(pose * Vector3.forward, Vector3.up);
            if (a.sqrMagnitude < 1e-4f || b.sqrMagnitude < 1e-4f) return held;
            return Quaternion.AngleAxis(Vector3.SignedAngle(b, a, Vector3.up), Vector3.up) * pose;
        }

        // a held foot's goal raised so its sole is not under the ground the body stands on (its root): an attack clip
        // that sets the feet 6.5 cm lower than the walk sank a held foot into the floor
        Vector3 OnGround(int i, Vector3 position, Quaternion rotation)
        {
            // (feetBottomHeight is the avatar's, at scale 1: a body at scale 2 has its ankle twice as high)
            var bottom = (i == 0 ? Animator.leftFeetBottomHeight : Animator.rightFeetBottomHeight) * Scale;
            var sole = position.y + (rotation * new Vector3(0f, -bottom, 0f)).y;
            var ground = transform.position.y;
            if (sole < ground) position.y += ground - sole;
            return position;
        }

        /// <summary>Sets the bool of a held slot by its parameter name ("Victory", "Sit", ...).</summary>
        public void Hold(string parameter, bool on)
        {
            var id = Animator.StringToHash(parameter);
            if (Has(id)) Animator.SetBool(id, on);
        }

        /// <summary>Whether this character's controller has a parameter (its animation set has that slot).</summary>
        public bool Has(string parameter) => Has(Animator.StringToHash(parameter));

        bool Has(int id)
        {
            if (parameters == null)
            {
                if (Animator.runtimeAnimatorController == null || !Animator.isInitialized) return false;
                parameters = new HashSet<int>();
                foreach (var p in Animator.parameters)
                {
                    parameters.Add(p.nameHash);
                    if (p.type == AnimatorControllerParameterType.Trigger) triggers.Add(p.nameHash);
                }
            }
            return parameters.Contains(id);
        }

        /// <summary>Another controller for the same body: an AnimatorOverrideController made by `characters.py override`
        /// (a weapon's or a character's own clips). Parameters and states stay the base controller's.</summary>
        public void UseController(RuntimeAnimatorController controller)
        {
            if (controller == null || Animator.runtimeAnimatorController == controller) return;
            Animator.runtimeAnimatorController = controller;
            parameters = null;
            triggers.Clear();
            fired.Clear();
            layers = null;
            still = null;
            ComboOpen = HitActive = false;
        }

        // Animation events, set on the clips at import. A clip that is blending out (weight under half) stays silent,
        // so two blended gaits do not double every step.
        void OnFootstep(AnimationEvent e)
        {
            if (e.animatorClipInfo.weight > 0.5f) Footstep?.Invoke(e.intParameter);
        }

        void OnAnimEvent(AnimationEvent e)
        {
            if (e.animatorClipInfo.weight <= 0.5f) return;
            switch (e.stringParameter)
            {
                case "HitStart": HitActive = true; break;
                case "HitEnd": HitActive = false; recovering = true; break;
                case "ComboOpen": ComboOpen = true; break;
                case "ComboClose": ComboOpen = false; recovering = true; break;
            }
            AnimEvent?.Invoke(e.stringParameter);
        }
    }
}
