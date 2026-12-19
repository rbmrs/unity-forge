// forge-cinematics: shot presets as Cinemachine 3 rigs, and the named shot lists a capture plays. Every rig follows and
// aims at a CineTarget (the subject's root smoothed, mid-body, 0.5 m ahead), never at the raw body.
// No CinemachineDecollider: its push out of an obstacle is instant (only the return is damped), so every hit reads as a
// 1.5-3 degree spike in the jitter gate; a shot whose path clips is caught by the clipping gate and moved instead.
//   follow        3/4 behind, CinemachineFollow bound to the target's smoothed heading + RotationComposer; the distance
//                 puts the subject at heightPct of the frame height (55-65% band in cine_gates.py)
//   establishing  CinemachineOrbitalFollow (sphere) round the target, a wide lens, swept at a constant rate
// Portrait (the vertical format, 1080x1920) is a separate camera pass, not a crop: Build(portrait: true) reframes each
// preset for the tall, narrow frame (Portrait*). At 60% of the height a body fills over half of a frame 9/16 as wide and
// leaves it in a turn, so the follow frames it at 45% (band 40-50%, written to the log), nearer straight behind, with a
// wider lens and a quicker aim; the orbit closes in and drops lower, so the subject still reads.
// A shot may name store stills (Stills: local frames); forge.py cine --format stills also takes each shot's middle frame.
// A shot list in code ("test": a follow shot, then an establishing orbit) is the quick way to try a framing; a cutscene
// from Cinematics/<name>/BEATS.json (forge.py cine-build, CineBuilder -> CineCutscene) is the way to ship one.
using System;
using System.Collections.Generic;
using Unity.Cinemachine;
using Unity.Cinemachine.TargetTracking;
using UnityEngine;

namespace __PROJECT__.Cinematics
{
    public class CineShot
    {
        public string Name, Type;
        public int Frames;
        public bool Subject = true;
        public GameObject Rig;
        /// <summary>Local frames (0..Frames-1) to keep as PNG store stills, besides the shot's middle frame.</summary>
        public int[] Stills;
        /// <summary>The subject's height band, % of frame height, for cine_gates (null: the shot type's band).</summary>
        public Vector2? HeightBand;
        /// <summary>Called once per frame of the shot (local frame 0..Frames-1), before Cinemachine updates.</summary>
        public Action<int> Tick;
    }

    public static class CineShots
    {
        /// <summary>The names Build knows.</summary>
        public static readonly string[] Names = { "test" };

        // portrait reframing of the presets (the vertical pass)
        const float PortraitFollowFov = 45f, PortraitFollowSide = 12f, PortraitFollowPitch = 12f, PortraitFollowPct = 45f,
                    PortraitFollowAimDamping = 0.15f;
        const float PortraitOrbitFov = 55f, PortraitOrbitRadius = 3f, PortraitOrbitPitch = 22f;

        /// <summary>The shot list `name`, its rigs made and inactive, framed for a portrait frame when portrait;
        /// null for an unknown name.</summary>
        public static List<CineShot> Build(string name, CineTarget target, Camera main, bool portrait = false)
        {
            switch (name)
            {
                case "test":
                    var follow = portrait
                        ? Follow("s01_follow", 150, target, main, PortraitFollowFov, PortraitFollowSide, PortraitFollowPitch,
                                 PortraitFollowPct, PortraitFollowAimDamping)
                        : Follow("s01_follow", 150, target, main);
                    follow.Stills = new[] { 30 };
                    return new List<CineShot>
                    {
                        follow,
                        portrait
                            ? Establishing("s02_orbit", 150, target, main, PortraitOrbitFov, PortraitOrbitRadius, PortraitOrbitPitch)
                            : Establishing("s02_orbit", 150, target, main),
                    };
                default:
                    return null;
            }
        }

        static CinemachineCamera Rig(string name, CineTarget target, Camera main, float fov)
        {
            var go = new GameObject("Cine " + name);
            go.SetActive(false);   // components first, then OnEnable builds the pipeline
            var cam = go.AddComponent<CinemachineCamera>();
            cam.Follow = target.transform;
            cam.LookAt = target.transform;
            var lens = cam.Lens;
            lens.FieldOfView = fov;
            lens.NearClipPlane = main.nearClipPlane;
            lens.FarClipPlane = main.farClipPlane;
            cam.Lens = lens;
            return cam;
        }

        static CinemachineRotationComposer Aim(CinemachineCamera cam, float damping, float down = 0f)
        {
            var c = cam.gameObject.AddComponent<CinemachineRotationComposer>();
            c.Damping = new Vector2(damping, damping);
            c.TargetOffset = Vector3.down * down;
            return c;
        }

        /// <summary>3/4 behind at the distance that makes the subject heightPct of the frame height.</summary>
        public static CineShot Follow(string name, int frames, CineTarget target, Camera main, float fov = 40f,
                                      float sideDegrees = 30f, float pitchDegrees = 10f, float heightPct = 60f,
                                      float aimDamping = 0.3f)
        {
            var cam = Rig(name, target, main, fov);
            var distance = target.Height / (heightPct / 100f * 2f * Mathf.Tan(fov * 0.5f * Mathf.Deg2Rad));
            var f = cam.gameObject.AddComponent<CinemachineFollow>();
            f.FollowOffset = Quaternion.Euler(pitchDegrees, sideDegrees, 0f) * new Vector3(0f, 0f, -distance);
            var t = f.TrackerSettings;
            t.BindingMode = BindingMode.LockToTargetWithWorldUp;
            t.PositionDamping = new Vector3(0.3f, 0.3f, 0.3f);
            t.RotationDamping = new Vector3(0f, 0.3f, 0f);
            f.TrackerSettings = t;
            // the aim point is 0.5 m ahead, away from a camera behind: looking down past it sets the body low in the
            // frame, so the aim drops 15% of the height to centre the body
            Aim(cam, aimDamping, 0.15f * target.Height);
            // the follow band is 55-65% round 60%; another target gets the same +-5% round itself
            var band = Mathf.Approximately(heightPct, 60f) ? (Vector2?)null : new Vector2(heightPct - 5f, heightPct + 5f);
            return new CineShot { Name = name, Type = "follow", Frames = frames, Rig = cam.gameObject, HeightBand = band };
        }

        /// <summary>A constant-rate orbit of sweepDegrees round the target, starting behind it.</summary>
        public static CineShot Establishing(string name, int frames, CineTarget target, Camera main, float fov = 50f,
                                            float radiusHeights = 4f, float pitchDegrees = 30f, float sweepDegrees = 90f)
        {
            var cam = Rig(name, target, main, fov);
            var o = cam.gameObject.AddComponent<CinemachineOrbitalFollow>();
            o.OrbitStyle = CinemachineOrbitalFollow.OrbitStyles.Sphere;
            o.Radius = target.Height * radiusHeights;
            var t = o.TrackerSettings;
            t.BindingMode = BindingMode.WorldSpace;
            t.PositionDamping = new Vector3(0.2f, 0.2f, 0.2f);
            o.TrackerSettings = t;
            var v = o.VerticalAxis;
            v.Range = new Vector2(-10f, 80f);
            v.Value = pitchDegrees;
            o.VerticalAxis = v;
            var h = o.HorizontalAxis;
            h.Range = new Vector2(-180f, 180f);
            h.Wrap = true;
            o.HorizontalAxis = h;
            Aim(cam, 0.2f);
            var start = 0f;
            var shot = new CineShot { Name = name, Type = "establishing", Frames = frames, Rig = cam.gameObject };
            shot.Tick = k =>
            {
                if (k == 0) start = target.transform.eulerAngles.y;
                var axis = o.HorizontalAxis;
                var a = start + sweepDegrees * k / Mathf.Max(1, frames - 1);
                axis.Value = Mathf.Repeat(a + 180f, 360f) - 180f;
                o.HorizontalAxis = axis;
            };
            return shot;
        }
    }
}
