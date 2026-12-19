// forge-cinematics: one beat's camera in a BEATS.json cutscene (CineBuilder makes one per beat). A Cinemachine 3 camera
// with a CinemachineOrbitalFollow (sphere) round the CineTarget and a CinemachineRotationComposer aiming at it; this
// component turns the beat's camera numbers into the orbit's axes every frame the Timeline plays the beat:
//   angle   degrees round the subject from straight behind, + to its right
//   dist    metres from the aim point, along the ground (-1: follow "auto", the subject at FollowPct of the frame)
//   height  metres above the subject's feet (-1: follow "auto", 10 degrees down)
//   lens    full-frame focal length, mm (the vertical field of view from a 24 mm sensor height)
// Each eases from its start to its end value over the beat (smoothstep); frames past the beat's last (the outgoing side
// of a blend) hold the end value. A "target" binding turns with the subject's smoothed heading (a follow stays behind a
// turning body); a "world" binding holds the world direction the subject faced on the beat's first frame (an orbit,
// a crane, a reveal). The CineRigTrack clip of the beat calls Apply; the cutscene calls Bind.
// Portrait (the vertical pass, Bind(portrait: true)) reframes the beat for the tall, narrow frame, as CineShots does for
// its presets: the subject at 75% of its landscape size (an "auto" follow at 45% instead of 60%; a set distance and
// height pulled back by 1/0.75 along the same line, so the angle down holds), a follow nearer straight behind (its side
// angle x 0.4) with a quicker aim (0.15 s); PortraitBand is the height band the frame log gets for it.
using Unity.Cinemachine;
using Unity.Cinemachine.TargetTracking;
using UnityEngine;

namespace __PROJECT__.Cinematics
{
    public class CineRig : MonoBehaviour
    {
        public string BeatId, Shot;
        public int First, Last, Fps = 30;
        public float Angle0, Angle1, Dist0, Dist1, Height0, Height1, Lens0 = 35f, Lens1 = 35f;
        public bool WorldBinding, Whip;
        public float Damping = 0.2f, AimDamping = 0.2f;
        public Vector2 Screen;
        public float FollowPct = 60f, SensorMm = 24f;

        public CinemachineCamera Cam;
        public CinemachineOrbitalFollow Orbit;
        public CinemachineRotationComposer Composer;

        // the portrait reframing (CineShots: follow 45% band 40-50, side 30 -> 12 degrees, aim damping 0.15 s)
        public const float PortraitScale = 0.75f, PortraitSideScale = 0.4f, PortraitAimDamping = 0.15f;
        /// <summary>The vertical pass: the beat is reframed for a portrait frame (set by Bind).</summary>
        [System.NonSerialized] public bool Portrait;

        CineTarget target;
        float subjectHeight = 1.8f;
        float baseYaw;
        bool started;

        /// <summary>The camera follows and aims at target (the cutscene's smoothed subject) of height metres, with the main
        /// camera's clip planes.</summary>
        public void Bind(CineTarget t, float height, Camera main = null, bool portrait = false)
        {
            Portrait = portrait;
            if (Shot == "follow" && Composer != null)
            {
                var ad = Whip ? 0f : portrait ? Mathf.Min(AimDamping, PortraitAimDamping) : AimDamping;
                Composer.Damping = new Vector2(ad, ad);
            }
            if (main != null)
            {
                var lens = Cam.Lens;
                lens.NearClipPlane = main.nearClipPlane;
                lens.FarClipPlane = main.farClipPlane;
                Cam.Lens = lens;
            }
            target = t;
            subjectHeight = Mathf.Max(0.3f, height);
            Cam.Follow = t.transform;
            Cam.LookAt = t.transform;
            // a follow sets the body lower than the 0.5 m lead would (CineShots.Follow): its aim drops 15% of the height
            Composer.TargetOffset = Shot == "follow" ? Vector3.down * (0.15f * subjectHeight) : Vector3.zero;
            started = false;
        }

        /// <summary>The lens's vertical field of view, degrees.</summary>
        public float FovOf(float mm) => 2f * Mathf.Atan(SensorMm * 0.5f / Mathf.Max(1f, mm)) * Mathf.Rad2Deg;

        /// <summary>Sets the camera for capture-wide frame (fractional): the beat's numbers eased between start and end.</summary>
        public void Apply(float frame)
        {
            if (target == null || Orbit == null) return;
            var span = Mathf.Max(1, Last - First);
            var t = Mathf.Clamp01((frame - First) / span);
            var e = t * t * (3f - 2f * t);
            if (!started)
            {
                started = true;
                var s = target.Subject != null ? target.Subject : target.transform;
                baseYaw = s.eulerAngles.y;
            }
            var fov = FovOf(Mathf.Lerp(Lens0, Lens1, e));
            var lens = Cam.Lens;
            lens.FieldOfView = fov;
            Cam.Lens = lens;

            var aimY = target.Height * target.HeightFraction;
            float radius, pitch;
            var k = Portrait ? 1f / PortraitScale : 1f;   // portrait: pulled back along the same line
            var d = Mathf.Lerp(Dist0, Dist1, e) * k;
            var h = Mathf.Lerp(Height0, Height1, e);
            var pct = Portrait ? FollowPct * PortraitScale : FollowPct;
            if (Dist0 < 0f)
                radius = subjectHeight / (pct / 100f * 2f * Mathf.Tan(fov * 0.5f * Mathf.Deg2Rad));
            else
                radius = -1f;
            if (Height0 < 0f)
            {
                pitch = 10f;
                if (radius < 0f) radius = d / Mathf.Cos(pitch * Mathf.Deg2Rad);
            }
            else
            {
                var ground = radius > 0f ? radius : d;   // "auto" distance with a set height: the auto radius on the ground
                var dy = (h - aimY) * (Dist0 < 0f ? 1f : k);
                pitch = Mathf.Atan2(dy, ground) * Mathf.Rad2Deg;
                radius = Mathf.Sqrt(ground * ground + dy * dy);
            }
            Orbit.Radius = Mathf.Max(0.2f, radius);
            var v = Orbit.VerticalAxis;
            v.Value = Mathf.Clamp(pitch, v.Range.x, v.Range.y);
            Orbit.VerticalAxis = v;
            var a = Mathf.Lerp(Angle0, Angle1, e);
            if (Portrait && Shot == "follow") a *= PortraitSideScale;
            // the orbit's horizontal axis puts + to the subject's left: the beat's + is to its right
            var x = WorldBinding ? baseYaw - a : -a;
            var hz = Orbit.HorizontalAxis;
            hz.Value = Mathf.Repeat(x + 180f, 360f) - 180f;
            Orbit.HorizontalAxis = hz;
        }

        /// <summary>The subject's height band (% of the frame height) a portrait pass logs for a beat: a set band's
        /// centre scaled by PortraitScale, its width kept; a follow without one: followPct scaled, +-5. Null: no band
        /// (the shot type has none).</summary>
        public static Vector2? PortraitBand(string shot, float lo, float hi, float followPct = 60f)
        {
            if (hi > 0f)
            {
                var c = (lo + hi) * 0.5f * PortraitScale;
                return new Vector2(c - (hi - lo) * 0.5f, c + (hi - lo) * 0.5f);
            }
            if (shot == "follow") return new Vector2(followPct * PortraitScale - 5f, followPct * PortraitScale + 5f);
            return null;
        }

        /// <summary>The next play of the beat captures the subject's heading again.</summary>
        public void Restart() => started = false;

        T Get<T>() where T : Component
        {
            var c = GetComponent<T>();
            return c != null ? c : gameObject.AddComponent<T>();   // no ??: a missing component is a fake null in the editor
        }

        /// <summary>Sets up the Cinemachine components for this beat (CineBuilder, in the editor).</summary>
        public void Configure(Camera main)
        {
            if (Cam == null) Cam = Get<CinemachineCamera>();
            if (Orbit == null) Orbit = Get<CinemachineOrbitalFollow>();
            if (Composer == null) Composer = Get<CinemachineRotationComposer>();
            var lens = Cam.Lens;
            lens.FieldOfView = FovOf(Lens0);
            if (main != null)
            {
                lens.NearClipPlane = main.nearClipPlane;
                lens.FarClipPlane = main.farClipPlane;
            }
            Cam.Lens = lens;
            Orbit.OrbitStyle = CinemachineOrbitalFollow.OrbitStyles.Sphere;
            var tr = Orbit.TrackerSettings;
            tr.BindingMode = WorldBinding ? BindingMode.WorldSpace : BindingMode.LockToTargetWithWorldUp;
            var pd = Whip ? 0f : Damping;
            tr.PositionDamping = new Vector3(pd, pd, pd);
            tr.RotationDamping = WorldBinding ? Vector3.zero : new Vector3(0f, pd, 0f);
            Orbit.TrackerSettings = tr;
            var hz = Orbit.HorizontalAxis;
            hz.Range = new Vector2(-180f, 180f);
            hz.Wrap = true;
            hz.Recentering.Enabled = false;
            Orbit.HorizontalAxis = hz;
            var v = Orbit.VerticalAxis;
            v.Range = new Vector2(-60f, 89f);
            v.Wrap = false;
            v.Recentering.Enabled = false;
            Orbit.VerticalAxis = v;
            var r = Orbit.RadialAxis;
            r.Recentering.Enabled = false;
            Orbit.RadialAxis = r;
            var ad = Whip ? 0f : AimDamping;
            Composer.Damping = new Vector2(ad, ad);
            var c = Composer.Composition;
            c.ScreenPosition = Screen;
            Composer.Composition = c;
        }
    }
}
