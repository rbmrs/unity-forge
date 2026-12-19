// Tracer starter (forge-game, "Tracer build"): a third-person or top-down motor for a forge-characters character.
// It moves a CharacterController at the clips' own measured speeds (CharacterAnimator.SpeedOf), so the feet hold the
// ground, and talks to the character only through the CharacterAnimator bridge (forge-characters,
// references/unity-wiring.md). Damage is dealt on the attack clip's measured "Contact" event, never on a timer.
// Third person: moves relative to the camera and faces where it goes. Top-down: moves on the world axes.
// Animation drives movement (the kit's standard): while an action plays (attack, hit, death, interact, pick-up: any
// action layer of the bridge) the body does not translate (a lunge the clip's root motion carries is the clip's own);
// after it, the body first turns to face the new way (in place, capped turn rate), then walks or runs; while it moves,
// facing and direction agree within moveAlignDegrees (no gliding sideways or backward without strafe clips). A person's
// input and the autopilot obey it alike. In the action's recovery window (the bridge's CanCancel) a move cancels it
// into locomotion; input given while the action holds is buffered and played once it recovers; the speed ramps up
// from 0 over travelRamp with the locomotion blend, and on the ground the body travels only while the base layer plays
// Locomotion. A game opts out with actionLocksMovement = false (the old free motor).
// The game replaces this with its own motor (feel, abilities, a lock-on); keep the bridge calls.
using System;
using __PROJECT__.Characters;
using UnityEngine;

namespace __PROJECT__.Tracer
{
    [RequireComponent(typeof(CharacterController))]
    public class TracerMotor : MonoBehaviour
    {
        public enum ViewKind { ThirdPerson, TopDown }

        [SerializeField] ViewKind view = ViewKind.ThirdPerson;
        [SerializeField] CharacterAnimator character;
        [SerializeField] TracerInput input;
        [SerializeField] TracerAudio sound;
        [Tooltip("The camera whose facing turns the input (third person). Empty: the world axes.")]
        [SerializeField] Transform viewTransform;
        [SerializeField] float jumpHeight = 1.1f;
        [SerializeField] float gravity = -25f;
        [Tooltip("Degrees a second the body turns while it moves (a turn-while-moving at a capped rate).")]
        [SerializeField] float turnDegreesPerSecond = 360f;
        [Tooltip("Degrees a second the body turns in place, before it moves off in a new direction.")]
        [SerializeField] float turnInPlaceDegreesPerSecond = 300f;
        [Tooltip("The body moves only when it faces within this many degrees of where it goes (without strafe clips).")]
        [SerializeField] float moveAlignDegrees = 40f;
        [Tooltip("Animation drives movement: no translation while an action plays, turn before moving. False: the free motor.")]
        [SerializeField] bool actionLocksMovement = true;
        [Tooltip("Seconds the travel speed takes to come up from 0 after an action or a turn (the locomotion blend). Unused with a bridge that travels with the pose (CharacterAnimator.travelWithThePose): its Move ramps the speed by what the legs show.")]
        [SerializeField] float travelRamp = 0.15f;
        [Tooltip("How far in front of the body an attack reaches, in metres.")]
        [SerializeField] float reach = 1.4f;
        [SerializeField] int damage = 1;

        CharacterController body;
        float vertical;
        Vector3? faceTarget;
        float actionHold;       // an action asked but not yet taken by the Animator: hold still meanwhile
        float travel = 1f;      // 0 to 1 over travelRamp after a hold or a turn
        Vector2 buffered;       // the move asked during an action, played once it recovers
        float releasedAt;
        const float bufferSeconds = 0.3f;
        System.Reflection.PropertyInfo isActing, canCancel;
        Action cancelAction;                            // the bridge's CancelAction, when its version has it
        Func<Vector3, float, Vector3> moveReturning;     // the bridge's Move that returns the velocity to travel by
        Func<Vector3, float, Vector3> slideAlong;        // the bridge's SlideAlong: the slide a collider leaves of a velocity
        System.Reflection.FieldInfo travelWithThePose;   // the bridge's own ramp: Move returns the speed the legs show
        int locomotionHash;
        bool hasLocomotion;
        string phase = "idle";
        readonly Collider[] hits = new Collider[16];

        /// <summary>No move, jump or attack (title and result screens, death).</summary>
        public bool Frozen { get; set; }
        public CharacterAnimator Character => character;
        public ViewKind View => view;
        public float Reach => reach;
        public bool Grounded => body != null && body.isGrounded;
        /// <summary>A target took a hit from this body.</summary>
        public event Action<TracerTarget> Struck;
        /// <summary>An attack began (its HitStart event).</summary>
        public event Action Swung;
        /// <summary>An action plays (or was just asked): the body holds its place.</summary>
        public bool Acting { get; private set; }
        /// <summary>The body turns in place to face where the input asks before it moves.</summary>
        public bool Turning { get; private set; }
        /// <summary>The ground speed the body moves at this frame (m/s): 0, or a locomotion clip's measured speed.</summary>
        public float GroundSpeed { get; private set; }
        /// <summary>Animation drives movement (see the header). Set false to opt out.</summary>
        public bool ActionLocksMovement { get => actionLocksMovement; set => actionLocksMovement = value; }
        /// <summary>Log each change of hold / turn / move to the player log (a scripted play sets it).</summary>
        public static bool LogPhases;

        void Awake()
        {
            body = GetComponent<CharacterController>();
            // an uncapped frame rate (a batchmode play, the perf audit) moves under a millimetre a frame: the default
            // minimum move would drop every step and the body would stand still
            body.minMoveDistance = 0f;
            if (character == null) character = GetComponentInChildren<CharacterAnimator>();
            if (input == null) input = GetComponent<TracerInput>();
            // events must fire with the body off screen too (a batchmode play, a test)
            character.Animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
            character.AnimEvent += OnAnimEvent;
            character.Footstep += OnFootstep;
            // the bridge's IsActing / CanCancel when its version has them (read by name: older bridges lack them)
            var t = character.GetType();
            isActing = t.GetProperty("IsActing");
            canCancel = t.GetProperty("CanCancel");
            var cancelInfo = t.GetMethod("CancelAction", Type.EmptyTypes);
            if (cancelInfo != null && cancelInfo.ReturnType == typeof(void))
                cancelAction = (Action)Delegate.CreateDelegate(typeof(Action), character, cancelInfo);
            var moveInfo = t.GetMethod("Move", new[] { typeof(Vector3), typeof(float) });
            if (moveInfo != null && moveInfo.ReturnType == typeof(Vector3))
                moveReturning = (Func<Vector3, float, Vector3>)Delegate.CreateDelegate(typeof(Func<Vector3, float, Vector3>), character, moveInfo);
            var slideInfo = t.GetMethod("SlideAlong", new[] { typeof(Vector3), typeof(float) });
            if (slideInfo != null && slideInfo.ReturnType == typeof(Vector3))
                slideAlong = (Func<Vector3, float, Vector3>)Delegate.CreateDelegate(typeof(Func<Vector3, float, Vector3>), character, slideInfo);
            travelWithThePose = t.GetField("travelWithThePose");
            locomotionHash = Animator.StringToHash("Locomotion");
        }

        /// <summary>The bridge's Move returns the velocity the locomotion pose shows (its travelWithThePose): the body
        /// speeds up with the legs, so the motor does not ramp the speed it asks for as well.</summary>
        bool PoseRamps => moveReturning != null && travelWithThePose != null && (bool)travelWithThePose.GetValue(character);

        /// <summary>An action plays: the bridge's IsActing (when its version has it), an action layer, or, for a set
        /// whose actions play on the base layer, the base layer away from Locomotion while the body stands on the ground.</summary>
        bool BridgeActing() =>
            (isActing != null && (bool)isActing.GetValue(character)) || character.ActionPlaying()
            || (body.isGrounded && !BaseOnLocomotion());

        bool BridgeCanCancel() => canCancel != null && (bool)canCancel.GetValue(character);

        /// <summary>The base layer plays (or blends into) its Locomotion state; true when the controller has none.</summary>
        public bool BaseOnLocomotion()
        {
            var a = character.Animator;
            if (a.runtimeAnimatorController == null || !a.isInitialized) return true;
            if (!hasLocomotion) hasLocomotion = a.HasState(0, locomotionHash);
            if (!hasLocomotion) return true;
            if (a.IsInTransition(0)) return a.GetNextAnimatorStateInfo(0).shortNameHash == locomotionHash;
            return a.GetCurrentAnimatorStateInfo(0).shortNameHash == locomotionHash;
        }

        void OnDestroy()
        {
            if (character == null) return;
            character.AnimEvent -= OnAnimEvent;
            character.Footstep -= OnFootstep;
        }

        /// <summary>Turn to face a point without moving (an autopilot or a lock-on); null lets the move direction decide.</summary>
        public void Face(Vector3? point) => faceTarget = point;

        /// <summary>The world direction the input asks for: camera-relative in third person, world axes top-down.</summary>
        public Vector3 WorldDirection(Vector2 move)
        {
            var forward = Forward();
            var right = Vector3.Cross(Vector3.up, forward);
            return forward * move.y + right * move.x;
        }

        /// <summary>The input that moves the body along a world direction (the inverse of WorldDirection).</summary>
        public Vector2 InputFor(Vector3 worldDirection)
        {
            var forward = Forward();
            var right = Vector3.Cross(Vector3.up, forward);
            var d = Vector3.ProjectOnPlane(worldDirection, Vector3.up);
            return Vector2.ClampMagnitude(new Vector2(Vector3.Dot(d, right), Vector3.Dot(d, forward)), 1f);
        }

        Vector3 Forward()
        {
            if (view == ViewKind.TopDown || viewTransform == null) return Vector3.forward;
            var f = Vector3.ProjectOnPlane(viewTransform.forward, Vector3.up);
            return f.sqrMagnitude > 1e-4f ? f.normalized : Vector3.forward;
        }

        void Update()
        {
            var dt = Time.deltaTime;
            var move = Frozen || character.Dead ? Vector2.zero : input.Move;
            var wish = WorldDirection(move);
            var amount = Mathf.Clamp01(move.magnitude);
            // the clips' own speeds: walk for a light push, run above it
            var speed = amount < 0.1f ? 0f : character.SpeedOf(amount < 0.6f ? "walk" : "run");
            if (speed <= 0f && amount >= 0.1f) speed = character.TopSpeed;

            // an action (attack, hit, death ...) holds the body where it stands until it recovers. The bridge's IsActing
            // (true until the action has blended out) and CanCancel (its recovery window, after HitEnd) when it has
            // them, else its action layers
            var acting = BridgeActing();
            if (acting || character.Dead) actionHold = 0f;
            else actionHold = Mathf.Max(0f, actionHold - dt);
            var cancel = acting && BridgeCanCancel() && amount >= 0.1f && !character.Dead;
            if (cancel)
            {
                // movement asked in the recovery window: the action blends out into locomotion; travel ramps up with it
                if (cancelAction != null) cancelAction();         // the bridge's cancel blend into locomotion
                else character.Interrupt();
                travel = 0f;
                if (LogPhases) Debug.Log("[tracer] motor cancel: the action's recovery blends into locomotion");
            }
            Acting = actionLocksMovement && !cancel && (acting || character.Dead || actionHold > 0f);
            if (Acting && amount >= 0.1f) buffered = move;                    // what the input asked under the action
            else if (!Acting && !Frozen && amount < 0.1f && buffered.sqrMagnitude > 0f && Time.time - releasedAt < bufferSeconds)
            {
                // a tap during the action plays out once it has recovered
                move = buffered;
                wish = WorldDirection(move);
                amount = Mathf.Clamp01(move.magnitude);
                speed = character.SpeedOf(amount < 0.6f ? "walk" : "run");
                if (speed <= 0f) speed = character.TopSpeed;
            }
            if (Acting) releasedAt = Time.time;
            else if (Time.time - releasedAt >= bufferSeconds) buffered = Vector2.zero;
            // a way into a collider (a wall, a prop): the body turns along the slide it leaves, then runs along it at
            // the slide's speed; head-on it stands (the bridge's SlideAlong). The controller deflecting a run under
            // legs that still ran the way asked skidded a landing foot 8.4 cm
            if (slideAlong != null && actionLocksMovement && speed > 0f && wish.sqrMagnitude > 1e-4f)
            {
                var slid = slideAlong(wish.normalized * speed, dt);
                if (slid.sqrMagnitude < 0.01f) speed = 0f;
                else
                {
                    wish = slid.normalized * wish.magnitude;
                    speed = slid.magnitude;
                }
            }
            // on the ground the body travels only while the base layer plays locomotion: never under an action's pose
            var onLocomotion = !actionLocksMovement || !body.isGrounded || BaseOnLocomotion();

            var strafe = faceTarget.HasValue && character.SpeedOf("walk_left") > 0f && character.SpeedOf("walk_right") > 0f;
            var look = faceTarget.HasValue ? Vector3.ProjectOnPlane(faceTarget.Value - transform.position, Vector3.up) : wish;
            var moving = wish.sqrMagnitude > 1e-4f && speed > 0f;
            // the angle between where the body faces and where it is asked to go
            var off = moving ? Vector3.Angle(transform.forward, wish) : 0f;
            Turning = actionLocksMovement && !Acting && moving && !strafe && (off > moveAlignDegrees || character.IsTurning);
            if (Acting || Turning || !onLocomotion) speed = 0f;
            if (!actionLocksMovement) Turning = false;
            // after a hold or a turn the speed ramps up from 0 with the locomotion blend (no full speed on a still pose):
            // a bridge that travels with the pose ramps it itself, by the speed the legs show (a 0.15 s ramp here
            // reached run speed while the pose still stood: the planted foot skated 29 cm)
            travel = speed > 0f ? Mathf.MoveTowards(travel, 1f, dt / Mathf.Max(0.01f, travelRamp)) : 0f;
            if (actionLocksMovement && !PoseRamps) speed *= travel;

            // a turn clip's root rotation since the last frame: the body turns by it (every frame, or it snaps back)
            var clipYaw = character.TakeTurn();
            // a turn asked while the body still coasts with its legs (the bridge's travelWithThePose): the legs brake and
            // the body turns once it stands (a turn while it coasted twisted the held feet and slid it sideways)
            var coasting = actionLocksMovement && Turning && character.Coasting;
            if (coasting) character.BrakeForTurn();
            if (!Acting && !coasting && look.sqrMagnitude > 1e-4f)
            {
                // turning before a move: face the move, not a face target
                var want = Turning ? wish : look;
                var signed = Vector3.SignedAngle(transform.forward, want, Vector3.up);
                // standing, the bridge turns the body: its turn clip when the set has one (TurnInPlace), else a turn at
                // its standing rate while it steps the feet (StandingTurnRate): never a free pivot on the idle pose
                // (a stop that still coasts with the legs, travelWithThePose, does not stand yet)
                var standing = actionLocksMovement && speed <= 0f && GroundSpeed < 0.1f;
                if (standing && (character.IsTurning || (Turning && character.TurnInPlace(signed))))
                    transform.Rotate(0f, clipYaw, 0f);
                else
                {
                    var rate = !actionLocksMovement ? 720f : speed > 0f ? turnDegreesPerSecond
                        : Mathf.Min(turnInPlaceDegreesPerSecond, character.StandingTurnRate);
                    transform.rotation = Quaternion.RotateTowards(transform.rotation, Quaternion.LookRotation(want.normalized), rate * dt);
                }
            }
            else if (character.IsTurning) transform.Rotate(0f, clipYaw, 0f);

            if (body.isGrounded && vertical < 0f) vertical = -2f;
            if (!Frozen && !Acting && input.Jump && body.isGrounded && character.Has("Jump"))
            {
                vertical = Mathf.Sqrt(-2f * gravity * jumpHeight);
                character.Jump();
            }
            vertical += gravity * dt;
            var flat = wish.sqrMagnitude > 1e-4f ? wish.normalized * speed : Vector3.zero;
            if (moveReturning != null)
            {
                // the bridge says how far the body may travel (0 while an action plays, ramped after it): move by that
                flat = moveReturning(flat, dt);
                body.Move((flat + Vector3.up * vertical) * dt);
                GroundSpeed = new Vector3(flat.x, 0f, flat.z).magnitude;
            }
            else
            {
                body.Move((flat + Vector3.up * vertical) * dt);
                GroundSpeed = speed;
                var v = body.velocity;
                character.Move(new Vector3(v.x, 0f, v.z), dt);
            }
            character.SetGrounded(body.isGrounded, vertical);
            if (!Frozen && !Turning && input.Attack)
            {
                character.Attack();
                // the Animator takes the trigger on its next update: hold still until then
                if (actionLocksMovement && character.Has("Attack")) actionHold = Mathf.Max(actionHold, 0.12f);
            }
            if (LogPhases)
            {
                var now = Acting ? "hold" : Turning ? "turn" : speed > 0f ? (amount < 0.6f ? "walk" : "run") : "idle";
                if (now != phase)
                {
                    Debug.Log($"[tracer] motor {phase}->{now} facing_off={off:0} speed={speed:0.00}");
                    phase = now;
                }
            }
        }

        void OnAnimEvent(string name)
        {
            if (name == "HitStart")
            {
                if (sound != null) sound.Play("swing", transform.position);
                Swung?.Invoke();
            }
            else if (name == "Contact") Strike();
        }

        /// <summary>Every target within reach in front of the body takes one hit.</summary>
        void Strike()
        {
            var centre = transform.position + transform.forward * (reach * 0.6f) + Vector3.up * 0.9f;
            var n = Physics.OverlapSphereNonAlloc(centre, reach * 0.6f, hits, ~0, QueryTriggerInteraction.Ignore);
            for (var i = 0; i < n; i++)
            {
                var target = hits[i].GetComponentInParent<TracerTarget>();
                if (target == null || target.Broken) continue;
                target.Damage(damage, transform.position);
                Struck?.Invoke(target);
                return;   // one target per swing
            }
        }

        void OnFootstep(int foot)
        {
            if (sound != null && body.isGrounded) sound.Play("footstep", transform.position);
        }
    }
}
