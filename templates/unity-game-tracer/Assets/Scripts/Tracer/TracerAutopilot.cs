// Tracer starter (forge-game, "Tracer build"): plays the tracer loop by itself through the same TracerInput a person
// uses: walk to the nearest standing target, face it, attack until it breaks, next. Scenario 2 and the PlayMode smoke
// test use it to prove the loop runs from start to a win in the real scene, with the real character and its events.
// It plans around the motor's rule that animation drives movement: after a swing it waits for the action to end, the
// body turns to the next target in place, then walks; none of that counts as "no headway".
// When it makes no headway for a moment it steps aside, then tries again. A target standing higher than the body (on a
// platform) is reached by running at it and jumping a couple of metres out. A game keeps it as its -autoplay for the
// performance audit, or replaces it.
using UnityEngine;

namespace __PROJECT__.Tracer
{
    [DefaultExecutionOrder(-40)]
    public class TracerAutopilot : MonoBehaviour
    {
        [SerializeField] TracerMotor motor;
        [SerializeField] TracerInput input;
        [SerializeField] float attackEvery = 0.15f;
        [Tooltip("How far from a raised target's centre the body jumps, in metres.")]
        [SerializeField] float jumpFrom = 2.6f;

        TracerTarget current;
        Collider currentCollider;
        float nextAttack, checkAt, sidestepUntil, bestDistance;
        Vector3 sidestep;

        void Awake()
        {
            if (motor == null) motor = GetComponent<TracerMotor>();
            if (input == null) input = GetComponent<TracerInput>();
        }

        void OnEnable() => input.Scripted = true;

        void OnDisable()
        {
            input.Scripted = false;
            input.Move = Vector2.zero;
            input.Attack = false;
            motor.Face(null);
        }

        void Update()
        {
            input.Look = Vector2.zero;
            input.Jump = input.Confirm = input.Restart = false;
            input.Attack = false;
            input.Move = Vector2.zero;
            var game = TracerGame.Instance;
            if (game == null || game.State != TracerGame.Phase.Playing) return;
            if (current == null || current.Broken || !current.isActiveAndEnabled) Pick();
            if (current == null) return;

            var here = motor.transform.position;
            var up = Vector3.ProjectOnPlane(current.transform.position - here, Vector3.up);
            if (current.transform.position.y - here.y > 0.4f)
            {
                // on a platform: run at it, jump when close
                motor.Face(null);
                input.Move = motor.InputFor(up.normalized);
                input.Jump = up.magnitude < jumpFrom && motor.Grounded;
                return;
            }
            var near = currentCollider != null ? currentCollider.ClosestPoint(here) : current.transform.position;
            var to = Vector3.ProjectOnPlane(near - here, Vector3.up);
            var distance = to.magnitude;
            if (distance > motor.Reach * 0.7f)
            {
                motor.Face(null);
                if (Time.time < sidestepUntil)
                {
                    input.Move = motor.InputFor(sidestep);
                    return;
                }
                if (motor.Acting || motor.Turning)
                {
                    // held by an action or turning before it moves: not stuck, so the headway clock waits too
                    checkAt = Time.time + 1f;
                    bestDistance = distance;
                }
                else if (Time.time >= checkAt)
                {
                    // no headway in the last second: step aside (left or right of the line) for a moment
                    if (distance > bestDistance - 0.2f)
                    {
                        sidestep = Vector3.Cross(Vector3.up, to.normalized) * (Random.value < 0.5f ? -1f : 1f);
                        sidestepUntil = Time.time + 0.7f;
                    }
                    bestDistance = distance;
                    checkAt = Time.time + 1f;
                }
                input.Move = motor.InputFor(to.normalized);
                return;
            }
            motor.Face(current.transform.position);
            var facing = Vector3.Angle(motor.transform.forward, Vector3.ProjectOnPlane(current.transform.position - here, Vector3.up));
            if (facing < 25f && Time.time >= nextAttack)
            {
                input.Attack = true;
                nextAttack = Time.time + attackEvery;
            }
        }

        void Pick()
        {
            current = null;
            currentCollider = null;
            var best = float.MaxValue;
            foreach (var t in TracerTarget.All)
            {
                if (t.Broken) continue;
                var d = (t.transform.position - motor.transform.position).sqrMagnitude;
                if (d < best)
                {
                    best = d;
                    current = t;
                }
            }
            if (current == null) return;
            currentCollider = current.GetComponentInChildren<Collider>();
            bestDistance = float.MaxValue;
            checkAt = Time.time + 1f;
        }
    }
}
