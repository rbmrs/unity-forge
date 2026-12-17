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
        [Tooltip("Above the fastest clip's speed the clip plays faster, up to this rate, so the feet do not slide.")]
        [SerializeField] float maxMotionSpeed = 1.4f;
        [Tooltip("TurnInPlace starts a turn clip past this many degrees between the body and where it should face.")]
        [SerializeField] float turnThreshold = 45f;

        /// <summary>A foot touched the ground in a locomotion clip: 0 for the first foot, 1 for the second, ...</summary>
        public event Action<int> Footstep;
        /// <summary>An event on a clip, by its name: HitStart, Contact, HitEnd, ComboOpen, ComboClose, or the spec's own.</summary>
        public event Action<string> AnimEvent;

        /// <summary>Between an attack's HitStart and HitEnd: deal damage now (or on Contact, once).</summary>
        public bool HitActive { get; private set; }
        /// <summary>Between an attack's ComboOpen and ComboClose: Attack() now plays the next hit of the combo.</summary>
        public bool ComboOpen { get; private set; }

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
        /// Call every frame.</summary>
        public void Move(float metresPerSecond, float deltaTime) => Move(transform.forward * Mathf.Max(0f, metresPerSecond), deltaTime);

        /// <summary>Tells the Animator the body's velocity (m/s, world units and axes). A body that faces one way and
        /// moves another strafes: the 2D tree plays the clips for that direction. Call every frame.</summary>
        public void Move(Vector3 velocity, float deltaTime)
        {
            var flat = new Vector3(velocity.x, 0f, velocity.z);
            if (sideByTurning) TurnOntoDiagonal(flat, deltaTime);
            // the body's own axes (InverseTransformDirection ignores scale); the thresholds are at prefab scale 1
            var local = transform.InverseTransformDirection(flat) / Scale;
            var speed = new Vector2(local.x, local.z).magnitude;
            if (Has(SpeedId)) Animator.SetFloat(SpeedId, speed, speedDamping, deltaTime);
            if (Has(MoveXId)) Animator.SetFloat(MoveXId, local.x, speedDamping, deltaTime);
            if (Has(MoveZId)) Animator.SetFloat(MoveZId, local.z, speedDamping, deltaTime);
            if (!Has(MotionSpeedId)) return;
            var top = Top;
            Animator.SetFloat(MotionSpeedId, top > 0f && speed > top ? Mathf.Min(speed / top, maxMotionSpeed) : 1f);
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
        /// comes back through TakeTurn: the motor turns the body by it.</summary>
        public void TurnInPlace(float degrees)
        {
            if (Mathf.Abs(degrees) < turnThreshold) return;
            var id = degrees > 0f ? TurnRightId : TurnLeftId;
            if (!Has(id) || Dead) return;
            // the clip turns turnDegrees: up to one and a half of it is one clip, scaled; more chains clips (a 180)
            turnLeft = degrees;
            turnScale = Mathf.Abs(degrees) <= 1.5f * turnDegrees ? Mathf.Clamp(Mathf.Abs(degrees) / Mathf.Max(1f, turnDegrees), 0.5f, 1.5f) : 1f;
            Trigger(id);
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
            if (Animator.updateMode != AnimatorUpdateMode.Fixed) DropUntaken();
            if (Layers().Length > 0 && !ActionPlaying()) ComboOpen = HitActive = false;
            // a turn asked past what one clip turns: the next clip once the body stands in Locomotion again
            if (turnLeft != 0f && !Animator.IsInTransition(0) && Animator.GetCurrentAnimatorStateInfo(0).IsName("Locomotion") && !fired.Contains(TurnLeftId) && !fired.Contains(TurnRightId))
            {
                if (Mathf.Abs(turnLeft) >= turnThreshold) TurnInPlace(turnLeft);
                else turnLeft = 0f;
            }
            if (sideByTurning && Mathf.Abs(bodyYaw) > 0.01f) KeepTheAim();
        }

        // The full-body copies of the action layers play while the body stands: a standing attack keeps its step and
        // its pelvis turn; while the body moves, the masked layer keeps the legs walking. Before the Animator updates.
        void Update()
        {
            var layers = StillLayers();
            if (layers.Length == 0 || !Has(SpeedId)) return;
            var target = Animator.GetFloat(SpeedId) < 0.1f ? 1f : 0f;
            foreach (var l in layers)
                Animator.SetLayerWeight(l, Mathf.MoveTowards(Animator.GetLayerWeight(l), target, Time.deltaTime / Mathf.Max(0.01f, stillFade)));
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
            if (Animator.updateMode != AnimatorUpdateMode.Fixed || fired.Count == 0) return;
            if (fixedSteps++ > 0) DropUntaken();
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
                case "HitEnd": HitActive = false; break;
                case "ComboOpen": ComboOpen = true; break;
                case "ComboClose": ComboOpen = false; break;
            }
            AnimEvent?.Invoke(e.stringParameter);
        }
    }
}
