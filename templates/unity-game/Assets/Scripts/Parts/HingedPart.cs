// A door, lid or hatch built by forge-models (tools/models.py build with model_parts.Assembly). The import puts it on
// the part's own GameObject, whose origin sits on the hinge line, and writes every field from the asset's sidecar:
// the hinge axis in the parent's space, the closed and open angles, the duration and the moment of the event.
// The sign of openAngle was measured by the import (the part's centre moved toward the side the build script named),
// never assumed from the axis conversion.
//   Open(), Close(), Toggle(), SetOpen(t) (no tween: 0 closed, 1 open; in edit mode too, and saved with the scene)
//   Openness (0..1), IsOpen, IsMoving, IsBlocked; events Opening, Reached (at eventAt of the way, for loot and sound),
//   Opened, Closed, Blocked (something stands in the way)
// With a kinematic Rigidbody on the part (doors and lids in the world) it turns through Rigidbody.MoveRotation in
// FixedUpdate. A kinematic body pushes through anything, so before each step the part's colliders are tested, in the
// pose they would take, against CharacterControllers and non-kinematic Rigidbodies: when one is in the way the part
// stops there (or turns back, onBlocked = Reverse) and raises Blocked once. Without a Rigidbody (doors on a vehicle,
// part of the vehicle's compound collider) it turns the transform.
// This assembly (__PROJECT__.Parts) is referenced automatically by Assembly-CSharp; a gameplay assembly definition
// adds it to its references.
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Events;

namespace __PROJECT__.Parts
{
    [DisallowMultipleComponent]
    public class HingedPart : MonoBehaviour
    {
        public enum WhenBlocked { Stop, Reverse }

        [Tooltip("Hinge axis in the parent's space (the part's local rotation at rest is identity).")]
        public Vector3 axis = Vector3.up;
        [Tooltip("Degrees about the axis when closed (the rest pose: 0).")]
        public float closedAngle;
        [Tooltip("Degrees about the axis when open. The sign was measured at import.")]
        public float openAngle = 90f;
        [Min(0.01f)] public float duration = 0.6f;
        public AnimationCurve curve = AnimationCurve.EaseInOut(0f, 0f, 1f, 1f);
        [Tooltip("Share of the way (0..1) at which Reached fires, opening or closing.")]
        [Range(0f, 1f)] public float eventAt = 0.6f;
        [Tooltip("Rotation of the part at rest, in its parent's space.")]
        public Quaternion restRotation = Quaternion.identity;
        [Tooltip("0 closed .. 1 open: the pose the scene saved (SetOpen in a scene step). Play starts from it.")]
        [Range(0f, 1f)] [SerializeField] float openness;
        [Tooltip("What the part does when a character or a dynamic body is in its way.")]
        public WhenBlocked onBlocked = WhenBlocked.Stop;
        [Tooltip("Metres of overlap tolerated before the part counts as blocked.")]
        public float blockTolerance = 0.002f;

        public UnityEvent Opening = new UnityEvent();
        public UnityEvent Reached = new UnityEvent();
        public UnityEvent Opened = new UnityEvent();
        public UnityEvent Closed = new UnityEvent();
        public UnityEvent Blocked = new UnityEvent();

        float t;            // 0 closed .. 1 open, along the timeline (before the curve)
        float target;
        bool reachedFired, blocked;
        Rigidbody body;
        Collider[] mine;
        readonly Collider[] near = new Collider[32];

        public float Openness => t;
        public bool IsOpen => t >= 1f;
        public bool IsMoving => t != target;
        public bool IsBlocked => blocked;
        /// <summary>The angle about the axis right now, in degrees.</summary>
        public float Angle => AngleAt(t);

        float AngleAt(float x) => Mathf.LerpUnclamped(closedAngle, openAngle, curve.Evaluate(x));

        void Awake()
        {
            body = GetComponent<Rigidbody>();
            mine = GetComponentsInChildren<Collider>();
            t = target = Mathf.Clamp01(openness);
            Apply(t, true);
        }

        public void Open() => Go(1f);
        public void Close() => Go(0f);
        public void Toggle() => Go(target > 0.5f ? 0f : 1f);

        /// <summary>Jumps to a pose without the tween or events: 0 closed, 1 open. Safe in edit mode; the scene keeps it.</summary>
        public void SetOpen(float value)
        {
            t = target = openness = Mathf.Clamp01(value);
            Apply(t, true);
        }

        void Go(float to)
        {
            if (to == target) return;
            target = to;
            reachedFired = false;
            if (to > 0.5f) Opening.Invoke();
        }

        void FixedUpdate()
        {
            if (!IsMoving) return;
            var before = t;
            var next = Mathf.MoveTowards(t, target, Time.fixedDeltaTime / duration);
            if (Mathf.Abs(next - target) < 1e-4f) next = target;      // arrive exactly: no 0.99999 left by the sum
            if (InTheWay(next))
            {
                if (!blocked) Blocked.Invoke();
                blocked = true;
                if (onBlocked == WhenBlocked.Reverse) { target = 1f - target; reachedFired = false; }
                return;                                                // Stop: hold here, try again next step
            }
            blocked = false;
            t = next;
            openness = t;
            var mark = target > 0.5f ? eventAt : 1f - eventAt;
            if (!reachedFired && (target > 0.5f ? before < mark && t >= mark : before > mark && t <= mark))
            {
                reachedFired = true;
                Reached.Invoke();
            }
            Apply(t, false);
            if (!IsMoving) (target > 0.5f ? Opened : Closed).Invoke();
        }

        /// <summary>Would the part's colliders, turned to `next`, overlap a CharacterController or a dynamic body?</summary>
        bool InTheWay(float next)
        {
            if (mine == null || mine.Length == 0) return false;
            var parent = transform.parent;
            var turn = (parent != null ? parent.rotation : Quaternion.identity) * restRotation * Quaternion.AngleAxis(AngleAt(next), axis);
            var delta = turn * Quaternion.Inverse(transform.rotation);
            var pivot = transform.position;
            foreach (var c in mine)
            {
                if (c == null || !c.enabled || c.isTrigger) continue;
                var pos = pivot + delta * (c.transform.position - pivot);
                var rot = delta * c.transform.rotation;
                var b = c.bounds;
                var n = Physics.OverlapSphereNonAlloc(pos + delta * (b.center - c.transform.position), b.extents.magnitude + 0.05f, near,
                                                      Physics.AllLayers, QueryTriggerInteraction.Ignore);
                for (var i = 0; i < n; i++)
                {
                    var o = near[i];
                    if (o == c || o.transform.IsChildOf(transform.root) && !(o is CharacterController)) continue;
                    var moves = o is CharacterController || (o.attachedRigidbody != null && !o.attachedRigidbody.isKinematic);
                    if (!moves) continue;
                    if (Physics.ComputePenetration(c, pos, rot, o, o.transform.position, o.transform.rotation, out _, out var depth) && depth > blockTolerance)
                        return true;
                }
            }
            return false;
        }

        void Apply(float at, bool teleport)
        {
            var local = restRotation * Quaternion.AngleAxis(AngleAt(at), axis);
            var parent = transform.parent;
            if (!teleport && Application.isPlaying && body != null && body.isKinematic)
                body.MoveRotation(parent != null ? parent.rotation * local : local);
            else
                transform.localRotation = local;
        }
    }
}
