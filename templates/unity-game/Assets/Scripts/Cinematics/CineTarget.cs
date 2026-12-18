// forge-cinematics: what a cinematic camera follows and aims at instead of the character itself. It trails the
// subject's root with a critically damped spring (about one gait cycle), at mid-body, a little ahead in the direction the
// body faces, and turns with the body's smoothed heading. A camera reading the raw body would carry every step, turn in
// place and speed ramp into the frame (blender-animator camera.md: smooth the target over a gait cycle, aim 0.5 m ahead).
using UnityEngine;

namespace __PROJECT__.Cinematics
{
    [DefaultExecutionOrder(10000)]   // after the game's motors move the body, before Cinemachine's LateUpdate reads it
    public class CineTarget : MonoBehaviour
    {
        public Transform Subject;
        [Tooltip("The subject's height in metres: the aim point sits at heightFraction of it.")]
        public float Height = 1.8f;
        public float HeightFraction = 0.55f;
        [Tooltip("Metres ahead of the body, along its smoothed heading.")]
        public float Lead = 0.5f;
        [Tooltip("Seconds the position spring takes to catch up (about one gait cycle).")]
        public float PositionSmooth = 0.5f;
        [Tooltip("Seconds the heading spring takes to catch up.")]
        public float HeadingSmooth = 0.8f;

        Vector3 velocity;
        float yaw, yawVelocity;

        /// <summary>Jumps onto the subject with no lag (the capture's first frame).</summary>
        public void Snap()
        {
            if (Subject == null) return;
            yaw = BodyYaw();
            yawVelocity = 0f;
            velocity = Vector3.zero;
            transform.SetPositionAndRotation(Goal(), Quaternion.Euler(0f, yaw, 0f));
        }

        float BodyYaw()
        {
            var f = Vector3.ProjectOnPlane(Subject.forward, Vector3.up);
            return f.sqrMagnitude < 1e-6f ? yaw : Mathf.Atan2(f.x, f.z) * Mathf.Rad2Deg;
        }

        Vector3 Goal() => Subject.position + Vector3.up * (Height * HeightFraction) + Quaternion.Euler(0f, yaw, 0f) * Vector3.forward * Lead;

        void Update()
        {
            if (Subject == null) return;
            var dt = Time.deltaTime;
            if (dt <= 0f) return;
            yaw = Mathf.SmoothDampAngle(yaw, BodyYaw(), ref yawVelocity, HeadingSmooth, Mathf.Infinity, dt);
            var p = Vector3.SmoothDamp(transform.position, Goal(), ref velocity, PositionSmooth, Mathf.Infinity, dt);
            transform.SetPositionAndRotation(p, Quaternion.Euler(0f, yaw, 0f));
        }
    }
}
