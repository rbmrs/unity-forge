// The bridge between a game's movement code and a character built by the character tools
// (python3 <forge>/tools/characters.py add ...). It sits on the character's prefab, beside the Animator.
// The game's motor moves the body; this only tells the Animator what the body is doing, through one parameter
// contract that is the same for every genre:
//   Speed (float, m/s over the ground)   MotionSpeed (float, playback rate of the locomotion clips)
//   Grounded (bool)   VerticalSpeed (float, m/s, up is positive)   Jump (trigger)
//   Attack, Hit (triggers)   Dead (bool)   plus one trigger or bool per extra slot of the spec (Roll, Victory, ...)
// A controller holds only the parameters its animation set needs; a call for one it lacks does nothing.
// The clips' own events arrive here: Footstep (0 = first foot, 1 = second, ...) and AnimEvent (the name the spec gave).
// Triggers never wait for later: a trigger fired while Dead is ignored, Dead = true clears every trigger, and a Jump
// the Animator does not take on its next update (in the air, during an attack or a hit) is dropped. A game that wants
// an input buffer keeps it in its motor, where it can time it out.
// This assembly (__PROJECT__.Characters) is referenced automatically by Assembly-CSharp; a gameplay assembly
// definition adds it to its references.
using System;
using System.Collections.Generic;
using UnityEngine;

namespace __PROJECT__.Characters
{
    [DisallowMultipleComponent]
    [RequireComponent(typeof(Animator))]
    [DefaultExecutionOrder(-10000)]   // its LateUpdate runs first: every Jump it sees there went through an Animator update
    public class CharacterAnimator : MonoBehaviour
    {
        public static readonly int SpeedId = Animator.StringToHash("Speed");
        public static readonly int MotionSpeedId = Animator.StringToHash("MotionSpeed");
        public static readonly int GroundedId = Animator.StringToHash("Grounded");
        public static readonly int VerticalSpeedId = Animator.StringToHash("VerticalSpeed");
        public static readonly int JumpId = Animator.StringToHash("Jump");
        public static readonly int AttackId = Animator.StringToHash("Attack");
        public static readonly int HitId = Animator.StringToHash("Hit");
        public static readonly int DeadId = Animator.StringToHash("Dead");

        [Tooltip("The locomotion slots of the blend tree, slowest first. Written by the character tools.")]
        [SerializeField] string[] locomotionSlots = Array.Empty<string>();
        [Tooltip("Each slot's measured ground speed in m/s at scale 1: the blend tree's thresholds. Written by the character tools.")]
        [SerializeField] float[] locomotionSpeeds = Array.Empty<float>();
        [Tooltip("Seconds the Speed parameter takes to follow the body's speed.")]
        [SerializeField] float speedDamping = 0.1f;
        [Tooltip("Above the fastest clip's speed the clip plays faster, up to this rate, so the feet do not slide.")]
        [SerializeField] float maxMotionSpeed = 1.4f;

        /// <summary>A foot touched the ground in a locomotion clip: 0 for the first foot, 1 for the second, ...</summary>
        public event Action<int> Footstep;
        /// <summary>An event the spec put on a clip, by its name (for example "Hit" at an attack's contact frame).</summary>
        public event Action<string> AnimEvent;

        Animator animator;
        HashSet<int> parameters;
        readonly List<int> triggers = new List<int>();
        bool jumpPending;     // Jump was fired and the Animator has not had its update since
        int jumpSteps;        // AnimatePhysics: fixed steps seen since Jump was fired

        public Animator Animator => animator != null ? animator : animator = GetComponent<Animator>();

        /// <summary>The measured ground speed (m/s, world units at this scale) of a locomotion slot such as "walk" or
        /// "run"; 0 when the set has no such slot. Move the body at these speeds and the feet hold the ground.</summary>
        public float SpeedOf(string slot)
        {
            var i = Array.IndexOf(locomotionSlots, slot);
            return i >= 0 && i < locomotionSpeeds.Length ? locomotionSpeeds[i] * Scale : 0f;
        }

        /// <summary>The fastest locomotion clip's ground speed (m/s, world units at this scale).</summary>
        public float TopSpeed => locomotionSpeeds.Length > 0 ? locomotionSpeeds[locomotionSpeeds.Length - 1] * Scale : 0f;

        float Scale => Mathf.Max(0.0001f, transform.lossyScale.y);

        /// <summary>Tells the Animator how fast the body moves over the ground (m/s, world units). Call every frame.</summary>
        public void Move(float metresPerSecond, float deltaTime)
        {
            var speed = Mathf.Max(0f, metresPerSecond) / Scale;   // the thresholds are in the model's own units
            if (Has(SpeedId)) Animator.SetFloat(SpeedId, speed, speedDamping, deltaTime);
            if (!Has(MotionSpeedId)) return;
            var top = locomotionSpeeds.Length > 0 ? locomotionSpeeds[locomotionSpeeds.Length - 1] : 0f;
            Animator.SetFloat(MotionSpeedId, top > 0f && speed > top ? Mathf.Min(speed / top, maxMotionSpeed) : 1f);
        }

        /// <summary>On the ground or in the air, and how fast the body rises (positive) or falls (m/s).</summary>
        public void SetGrounded(bool grounded, float verticalSpeed = 0f)
        {
            if (Has(GroundedId)) Animator.SetBool(GroundedId, grounded);
            if (Has(VerticalSpeedId)) Animator.SetFloat(VerticalSpeedId, verticalSpeed / Scale);
        }

        /// <summary>Starts a jump. Taken on the Animator's next update (from locomotion or a landing), else dropped:
        /// a jump pressed in the air or during an attack never fires later.</summary>
        public void Jump()
        {
            if (!Has(JumpId) || Dead) return;
            Animator.SetTrigger(JumpId);
            jumpPending = true;
            jumpSteps = 0;
        }

        public void Attack() => Trigger(AttackId);
        public void Hit() => Trigger(HitId);

        /// <summary>True plays the death and holds its last pose, and clears every trigger; false stands the character up
        /// again. Triggers fired while dead are ignored, so nothing plays on revive that was pressed before it.</summary>
        public bool Dead
        {
            get => Has(DeadId) && Animator.GetBool(DeadId);
            set
            {
                if (!Has(DeadId)) return;
                if (value) ResetTriggers();
                Animator.SetBool(DeadId, value);
            }
        }

        /// <summary>Fires a trigger of an extra slot by its parameter name ("Roll", "Interact", ...). Ignored while dead.</summary>
        public void Trigger(string parameter) => Trigger(Animator.StringToHash(parameter));

        public void Trigger(int id)
        {
            if (id == JumpId) { Jump(); return; }
            if (Has(id) && !Dead) Animator.SetTrigger(id);
        }

        /// <summary>Clears every trigger of the controller.</summary>
        public void ResetTriggers()
        {
            jumpPending = false;
            Has(SpeedId);   // reads the controller's parameters once
            foreach (var id in triggers) Animator.ResetTrigger(id);
        }

        // The Animator updates after Update (and after coroutines) and before LateUpdate: a Jump still set here was not
        // taken by that update. A Jump fired after this LateUpdate waits for the next frame's update, then for this.
        void LateUpdate()
        {
            if (Animator.updateMode != AnimatorUpdateMode.Fixed) DropJump();
        }

        // AnimatePhysics: the Animator updates after the scripts' FixedUpdate, so a Jump is judged at the fixed step after.
        void FixedUpdate()
        {
            if (Animator.updateMode != AnimatorUpdateMode.Fixed || !jumpPending) return;
            if (jumpSteps++ > 0) DropJump();
        }

        void DropJump()
        {
            if (!jumpPending) return;
            jumpPending = false;
            if (Has(JumpId) && Animator.GetBool(JumpId)) Animator.ResetTrigger(JumpId);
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

        // Animation events, set on the clips at import. A clip that is blending out (weight under half) stays silent,
        // so two blended gaits do not double every step.
        void OnFootstep(AnimationEvent e)
        {
            if (e.animatorClipInfo.weight > 0.5f) Footstep?.Invoke(e.intParameter);
        }

        void OnAnimEvent(AnimationEvent e)
        {
            if (e.animatorClipInfo.weight > 0.5f) AnimEvent?.Invoke(e.stringParameter);
        }
    }
}
