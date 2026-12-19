// Tracer starter (forge-game, "Tracer build"): the player's side of a BEATS.json cutscene (forge-cinematics,
// ICineActor). The cutscene's "Subject" track says what to do each frame (idle, walk, run, attack, a world direction);
// this writes it into the same TracerInput a person or the autopilot uses, so TracerMotor moves the body by its own
// rules: no travel while the attack plays, a new heading turns the body in place first, then it walks or runs at the
// clips' measured speeds. The direction is turned into input here, in Update just before the motor's, against the camera
// the motor reads this frame (a cut between two beat cameras would otherwise send the body off for one frame).
// While a cutscene holds the player the autopilot is off and the motor is not frozen; both come back after it.
using __PROJECT__.Cinematics;
using UnityEngine;

namespace __PROJECT__.Tracer
{
    [DefaultExecutionOrder(-45)]   // after TracerInput (-50) and the autopilot (-40 is later: it is off meanwhile)
    public class TracerCineActor : MonoBehaviour, ICineActor
    {
        [SerializeField] TracerMotor motor;
        [SerializeField] TracerInput input;
        [SerializeField] TracerAutopilot autopilot;
        [Tooltip("Input length for a walk (the motor walks under 0.6 and runs above it).")]
        [SerializeField] float walkInput = 0.45f;

        bool active, autopilotWas, frozenWas, scriptedWas, attack;
        string action = "idle";
        Vector3 direction;

        /// <summary>A cutscene holds the player.</summary>
        public bool Active => active;

        void Awake()
        {
            if (motor == null) motor = GetComponent<TracerMotor>();
            if (input == null) input = GetComponent<TracerInput>();
            if (autopilot == null) autopilot = GetComponent<TracerAutopilot>();
        }

        public void CineBegin()
        {
            if (active) return;
            active = true;
            autopilotWas = autopilot != null && autopilot.enabled;
            if (autopilot != null) autopilot.enabled = false;   // its OnDisable clears the input
            scriptedWas = input.Scripted;
            input.Scripted = true;
            frozenWas = motor.Frozen;
            motor.Frozen = false;
            action = "idle";
            direction = Vector3.zero;
        }

        public void CineAct(string what, Vector3 worldDirection, bool attackNow)
        {
            action = what;
            direction = worldDirection;
            attack |= attackNow;
        }

        public void CineEnd()
        {
            if (!active) return;
            active = false;
            input.Move = Vector2.zero;
            input.Attack = false;
            input.Scripted = scriptedWas;
            motor.Frozen = frozenWas;
            if (autopilot != null) autopilot.enabled = autopilotWas;
        }

        void Update()
        {
            if (!active) return;
            input.Look = Vector2.zero;
            input.Jump = input.Confirm = input.Restart = false;
            var moving = (action == "walk" || action == "run") && direction.sqrMagnitude > 1e-4f;
            input.Move = moving ? motor.InputFor(direction.normalized).normalized * (action == "walk" ? walkInput : 1f) : Vector2.zero;
            input.Attack = attack;
            attack = false;
        }
    }
}
