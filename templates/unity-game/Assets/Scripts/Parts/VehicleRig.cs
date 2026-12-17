// The wheels of a vehicle built by forge-models (model_parts.Assembly kind "vehicle"). The import puts it on the
// prefab root beside the one Rigidbody, and fills it: one WheelCollider per wheel on its own GameObject (never a child
// of the visual wheel), placed from the wheel's socket and raised by half the suspension travel; the visual wheel it
// drives; which wheels steer and which drive; the centre of mass from SOCKET_COM (fixed, so a door that swings does
// not move it).
//   Drive(throttle -1..1, steer -1..1, brake 0..1)   the whole control surface; a game's controller calls it
//   SpeedKmh, ForwardSpeed (m/s)
// The visual wheels follow WheelCollider.GetWorldPose every frame: they turn, steer and ride the suspension.
// A sample controller that reads the Input System lives in the forge-models skill (references/VehicleDriveSample.cs).
using System;
using UnityEngine;

namespace __PROJECT__.Parts
{
    [DisallowMultipleComponent]
    [RequireComponent(typeof(Rigidbody))]
    public class VehicleRig : MonoBehaviour
    {
        [Serializable]
        public class Wheel
        {
            public WheelCollider collider;
            public Transform visual;
            public bool steer;
            public bool drive = true;
            [Tooltip("The visual wheel's rotation against the collider's at rest (identity for a wheel built round its X axis).")]
            public Quaternion offset = Quaternion.identity;
        }

        public Wheel[] wheels = Array.Empty<Wheel>();
        [Tooltip("SOCKET_COM: the centre of mass, between the axles and a little below the wheel centres.")]
        public Transform centreOfMass;
        [Tooltip("Newton metres per driven wheel at full throttle.")]
        public float motorTorque = 450f;
        public float brakeTorque = 1500f;
        [Tooltip("Degrees at full steer.")]
        public float maxSteer = 30f;
        [Tooltip("Top speed: the motor torque falls linearly to 0 here (and pushes no further in reverse past a third of it).")]
        public float maxSpeedKmh = 70f;
        [Tooltip("Share of the full torque left at half the top speed: 1 keeps it flat, lower makes the curve fall early.")]
        [Range(0f, 1f)] public float torqueAtHalfSpeed = 0.8f;

        Rigidbody body;
        float throttle, steer, brake;

        public float ForwardSpeed => body ? Vector3.Dot(body.linearVelocity, transform.forward) : 0f;
        public float SpeedKmh => Mathf.Abs(ForwardSpeed) * 3.6f;

        void Awake()
        {
            body = GetComponent<Rigidbody>();
            // more wheel sub-steps under the speed threshold, fewer above it: stable at speed without the cost at rest
            var first = wheels.Length > 0 ? wheels[0].collider : null;
            if (first != null) first.ConfigureVehicleSubsteps(5f, 12, 15);
            if (centreOfMass != null)
            {
                body.automaticCenterOfMass = false;
                body.centerOfMass = transform.InverseTransformPoint(centreOfMass.position);
            }
        }

        public void Drive(float throttle, float steer, float brake)
        {
            this.throttle = Mathf.Clamp(throttle, -1f, 1f);
            this.steer = Mathf.Clamp(steer, -1f, 1f);
            this.brake = Mathf.Clamp01(brake);
        }

        /// <summary>The share of motorTorque the motor gives at a speed: 1 at rest, torqueAtHalfSpeed at half the top
        /// speed, 0 at the top speed and beyond.</summary>
        public float TorqueShare(float kmh)
        {
            var x = Mathf.Clamp01(Mathf.Abs(kmh) / Mathf.Max(1f, maxSpeedKmh));
            return x < 0.5f ? Mathf.Lerp(1f, torqueAtHalfSpeed, x * 2f) : Mathf.Lerp(torqueAtHalfSpeed, 0f, (x - 0.5f) * 2f);
        }

        void FixedUpdate()
        {
            var kmh = ForwardSpeed * 3.6f;
            var reverse = throttle < 0f;
            var share = reverse ? TorqueShare(kmh * 3f) : TorqueShare(kmh);
            foreach (var w in wheels)
            {
                if (w.collider == null) continue;
                if (w.steer) w.collider.steerAngle = steer * maxSteer;
                w.collider.motorTorque = w.drive ? throttle * motorTorque * share : 0f;
                w.collider.brakeTorque = brake * brakeTorque;
            }
        }

        void LateUpdate()
        {
            foreach (var w in wheels)
            {
                if (w.collider == null || w.visual == null) continue;
                w.collider.GetWorldPose(out var p, out var q);
                w.visual.SetPositionAndRotation(p, q * w.offset);
            }
        }
    }
}
