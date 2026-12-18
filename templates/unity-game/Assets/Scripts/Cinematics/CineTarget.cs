// forge-cinematics: what a cinematic camera follows and aims at instead of the character itself: the subject's root
// (a character controller's root carries no step bob, unlike the hips) through a critically damped spring, at
// mid-body, 0.5 m ahead along the body's smoothed heading, turning with that heading. A camera reading the raw body
// would carry every turn in place and speed ramp into the frame (blender-animator camera.md: smooth the target, aim
// 0.5 m ahead). The position spring stays short: a long one trails a running body by metres (0.5 s at 5 m/s lost the
// subject off the frame edge in a follow shot); the heading spring is the long one.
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
        [Tooltip("Seconds the position spring takes to catch up.")]
        public float PositionSmooth = 0.15f;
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
