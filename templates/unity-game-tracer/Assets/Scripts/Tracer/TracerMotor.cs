// Tracer starter (forge-game, "Tracer build"): a third-person or top-down motor for a forge-characters character.
// It moves a CharacterController at the clips' own measured speeds (CharacterAnimator.SpeedOf), so the feet hold the
// ground, and talks to the character only through the CharacterAnimator bridge (forge-characters,
// references/unity-wiring.md). Damage is dealt on the attack clip's measured "Contact" event, never on a timer.
// Third person: moves relative to the camera and faces where it goes. Top-down: moves on the world axes.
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
        [SerializeField] float turnDegreesPerSecond = 720f;
        [Tooltip("How far in front of the body an attack reaches, in metres.")]
        [SerializeField] float reach = 1.4f;
        [SerializeField] int damage = 1;

        CharacterController body;
        float vertical;
        Vector3? faceTarget;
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

            var look = faceTarget.HasValue ? Vector3.ProjectOnPlane(faceTarget.Value - transform.position, Vector3.up) : wish;
            if (look.sqrMagnitude > 1e-4f)
                transform.rotation = Quaternion.RotateTowards(transform.rotation, Quaternion.LookRotation(look.normalized),
                    turnDegreesPerSecond * dt);

            if (body.isGrounded && vertical < 0f) vertical = -2f;
            if (!Frozen && input.Jump && body.isGrounded && character.Has("Jump"))
            {
                vertical = Mathf.Sqrt(-2f * gravity * jumpHeight);
                character.Jump();
            }
            vertical += gravity * dt;
            var flat = wish.sqrMagnitude > 1e-4f ? wish.normalized * speed : Vector3.zero;
            body.Move((flat + Vector3.up * vertical) * dt);

            var v = body.velocity;
            character.Move(new Vector3(v.x, 0f, v.z), dt);
            character.SetGrounded(body.isGrounded, vertical);
            if (!Frozen && input.Attack) character.Attack();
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
