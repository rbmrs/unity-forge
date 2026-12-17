// A minimal drivable controller for a vehicle built by forge-models (a prefab with VehicleRig on its root). A sample,
// not a template file: copy it into the game's own gameplay assembly (Assets/Scripts/<Game>/), rename the namespace,
// and give its assembly definition references to <Project>.Parts and Unity.InputSystem.
// Keyboard and gamepad through the Input System: W/S or the triggers for throttle and brake, A/D or the left stick
// to steer, Space or the south button for the hand brake. E (or the north button) toggles the doors.
using __PROJECT__.Parts;
using UnityEngine;
using UnityEngine.InputSystem;

namespace __PROJECT__.Gameplay
{
    [RequireComponent(typeof(VehicleRig))]
    public class VehicleDriveSample : MonoBehaviour
    {
        [Tooltip("Above this forward speed (m/s) a reverse input brakes first.")]
        public float reverseBelow = 1f;

        VehicleRig rig;
        HingedPart[] doors;
        InputAction throttle, steer, brake, doorsAction;

        void Awake()
        {
            rig = GetComponent<VehicleRig>();
            doors = GetComponentsInChildren<HingedPart>();
            throttle = new InputAction("Throttle");
            throttle.AddCompositeBinding("1DAxis").With("Negative", "<Keyboard>/s").With("Positive", "<Keyboard>/w");
            throttle.AddBinding("<Gamepad>/rightTrigger");
            steer = new InputAction("Steer");
            steer.AddCompositeBinding("1DAxis").With("Negative", "<Keyboard>/a").With("Positive", "<Keyboard>/d");
            steer.AddBinding("<Gamepad>/leftStick/x");
            brake = new InputAction("Brake", binding: "<Keyboard>/space");
            brake.AddBinding("<Gamepad>/buttonSouth");
            brake.AddBinding("<Gamepad>/leftTrigger");
            doorsAction = new InputAction("Doors", binding: "<Keyboard>/e");
            doorsAction.AddBinding("<Gamepad>/buttonNorth");
            doorsAction.performed += _ => { foreach (var d in doors) d.Toggle(); };
        }

        void OnEnable() { throttle.Enable(); steer.Enable(); brake.Enable(); doorsAction.Enable(); }
        void OnDisable() { throttle.Disable(); steer.Disable(); brake.Disable(); doorsAction.Disable(); rig.Drive(0f, 0f, 1f); }

        void Update()
        {
            var t = throttle.ReadValue<float>();
            var b = brake.ReadValue<float>();
            // pressing back while still rolling forward brakes; reverse starts once nearly stopped
            if (t < 0f && rig.ForwardSpeed > reverseBelow) { b = Mathf.Max(b, -t); t = 0f; }
            rig.Drive(t, steer.ReadValue<float>(), b);
        }
    }
}
