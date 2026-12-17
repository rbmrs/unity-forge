// Tracer starter (forge-game, "Tracer build"): turns a Cinemachine 3 orbital camera from TracerInput.Look (mouse or
// right stick, through the Input System). On the CinemachineCamera that has a CinemachineOrbitalFollow; a top-down
// camera (CinemachineFollow) needs none. Gentle by design: no snaps, the pitch held between low and high limits.
using Unity.Cinemachine;
using UnityEngine;

namespace __PROJECT__.Tracer
{
    [RequireComponent(typeof(CinemachineOrbitalFollow))]
    public class TracerOrbit : MonoBehaviour
    {
        [SerializeField] TracerInput input;
        [SerializeField] float minPitch = -5f;
        [SerializeField] float maxPitch = 55f;
        [SerializeField] bool invertY;

        CinemachineOrbitalFollow orbit;

        /// <summary>No turning (title and result screens).</summary>
        public bool Frozen { get; set; }

        void Awake() => orbit = GetComponent<CinemachineOrbitalFollow>();

        void Update()
        {
            if (Frozen || input == null) return;
            var look = input.Look;
            var h = orbit.HorizontalAxis;
            h.Value = Mathf.Repeat(h.Value + look.x + 180f, 360f) - 180f;
            orbit.HorizontalAxis = h;
            var v = orbit.VerticalAxis;
            v.Value = Mathf.Clamp(v.Value + (invertY ? look.y : -look.y), minPitch, maxPitch);
            orbit.VerticalAxis = v;
        }
    }
}
