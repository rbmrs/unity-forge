// Tracer starter (forge-game, "Tracer build"): what the player asks for this frame, read through the Input System.
// Keyboard and mouse, or a gamepad. The motor, the camera and the game read the fields here, never a device, so a
// script (TracerAutopilot, a test) can drive the same character by writing them instead.
// The actions are made in code to keep the starter one file; a game that grows replaces them with an Input Actions
// asset (rebinding, a settings menu).
using UnityEngine;
using UnityEngine.InputSystem;

namespace __PROJECT__.Tracer
{
    [DefaultExecutionOrder(-50)]
    public class TracerInput : MonoBehaviour
    {
        [Tooltip("Degrees of camera turn per pixel of mouse movement.")]
        [SerializeField] float mouseDegreesPerPixel = 0.12f;
        [Tooltip("Degrees per second at full right-stick deflection.")]
        [SerializeField] float stickDegreesPerSecond = 160f;

        /// <summary>Move, x right and y forward, length 0..1.</summary>
        public Vector2 Move;
        /// <summary>Camera turn this frame in degrees: x yaw, y pitch (up positive).</summary>
        public Vector2 Look;
        public bool Jump, Attack, Confirm, Restart, Pause, Quit;

        /// <summary>The control that last asked for the pause (for the log).</summary>
        public string PauseControl { get; private set; } = "script";

        /// <summary>A script drives the fields (TracerAutopilot, a test): the devices are not read.</summary>
        public bool Scripted;

        InputAction move, look, lookStick, jump, attack, confirm, restart, pause, quit;

        void OnEnable()
        {
            move = new InputAction("Move", InputActionType.Value);
            move.AddCompositeBinding("2DVector")
                .With("Up", "<Keyboard>/w").With("Down", "<Keyboard>/s")
                .With("Left", "<Keyboard>/a").With("Right", "<Keyboard>/d");
            move.AddCompositeBinding("2DVector")
                .With("Up", "<Keyboard>/upArrow").With("Down", "<Keyboard>/downArrow")
                .With("Left", "<Keyboard>/leftArrow").With("Right", "<Keyboard>/rightArrow");
            move.AddBinding("<Gamepad>/leftStick");
            look = new InputAction("Look", InputActionType.Value, "<Mouse>/delta");
            lookStick = new InputAction("LookStick", InputActionType.Value, "<Gamepad>/rightStick");
            jump = Button("Jump", "<Keyboard>/space", "<Gamepad>/buttonSouth");
            attack = Button("Attack", "<Mouse>/leftButton", "<Keyboard>/j", "<Gamepad>/buttonWest");
            confirm = Button("Confirm", "<Keyboard>/enter", "<Keyboard>/numpadEnter", "<Gamepad>/start");
            restart = Button("Restart", "<Keyboard>/r", "<Gamepad>/buttonNorth");
            pause = Button("Pause", "<Keyboard>/escape", "<Gamepad>/select");
            quit = Button("Quit", "<Keyboard>/q", "<Gamepad>/buttonEast");
            foreach (var a in All) a.Enable();
        }

        void OnDisable()
        {
            foreach (var a in All)
            {
                a.Disable();
                a.Dispose();
            }
        }

        InputAction[] All => new[] { move, look, lookStick, jump, attack, confirm, restart, pause, quit };

        static InputAction Button(string name, params string[] bindings)
        {
            var a = new InputAction(name, InputActionType.Button);
            foreach (var b in bindings) a.AddBinding(b);
            return a;
        }

        void Update()
        {
            // pause and quit stay the person's even while a script drives the body
            Pause = pause.WasPressedThisFrame();
            if (Pause) PauseControl = pause.activeControl != null ? pause.activeControl.path : "script";
            Quit = quit.WasPressedThisFrame();
            if (Scripted) return;
            Move = Vector2.ClampMagnitude(move.ReadValue<Vector2>(), 1f);
            Look = look.ReadValue<Vector2>() * mouseDegreesPerPixel + lookStick.ReadValue<Vector2>() * (stickDegreesPerSecond * Time.deltaTime);
            Jump = jump.WasPressedThisFrame();
            Attack = attack.WasPressedThisFrame();
            Confirm = confirm.WasPressedThisFrame();
            Restart = restart.WasPressedThisFrame();
        }
    }
}
