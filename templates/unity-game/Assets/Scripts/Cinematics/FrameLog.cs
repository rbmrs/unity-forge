// forge-cinematics: the per-frame log of a captured cinematic, in the format tools/cine_gates.py reads (its docstring is
// the format's reference). One Sample per captured frame, taken after the frame rendered, so the log describes the
// pixels of the PNG with the same index:
//   camera          the rendering Camera's world position, rotation (x, y, z, w) and vertical field of view
//   subject_bounds  the subject's renderers on screen, normalised viewport rect x0, y0, x1, y1 (origin bottom-left;
//                   values outside 0..1 mean the subject crosses the frame edge); null when it is wholly off screen.
//                   Skinned meshes update their bounds every frame during a capture (updateWhenOffscreen), so the box
//                   follows the pose; it is the projected world box, a little larger than the silhouette.
//   feet            LeftFoot / RightFoot: the ball of the foot (the Humanoid Toes bone, else the Foot bone) and its
//                   contact flag. Contact, as blender-animator's metrics.py: the ball is within 1.5 cm of its lowest
//                   height above the ground under it (a raycast that skips the subject's own colliders) over the whole
//                   capture, and under 10 cm. Flags are worked out in Save, once every height is known.
//   near_clip       the camera's near plane touches a collider (a sphere round the camera through the near-plane
//                   corners; triggers ignored)
// Unity units: metres, Y up, left-handed. Numbers are written with the invariant culture.
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;

namespace __PROJECT__.Cinematics
{
    public class FrameLog
    {
        public struct Shot
        {
            public string Name, Type;
            public int First, Last;   // inclusive frame indices
            public bool Subject;
        }

        struct Foot
        {
            public Vector3 Position;
            public float Gap;          // height above the ground under it, NaN when no ground was found
        }

        struct Frame
        {
            public int Index;
            public float Time;
            public Vector3 CamPosition;
            public Quaternion CamRotation;
            public float Fov;
            public bool HasBounds;
            public Rect Bounds;
            public Foot Left, Right;
            public bool HasFeet, NearClip;
        }

        const float ContactBand = 0.015f;   // metres above the foot's lowest height: planted
        const float ContactMax = 0.10f;     // a foot never this low is never planted (airborne all along)

        readonly Camera cam;
        readonly Transform subject;
        readonly Renderer[] renderers;
        readonly Collider[] own;
        readonly Transform leftFoot, rightFoot;
        readonly List<Frame> frames = new List<Frame>();
        readonly RaycastHit[] hits = new RaycastHit[16];
        readonly Collider[] overlaps = new Collider[8];

        public int Count => frames.Count;
        public string FeetSource { get; }

        public FrameLog(Camera cam, Transform subject)
        {
            this.cam = cam;
            this.subject = subject;
            if (subject == null)
            {
                renderers = new Renderer[0];
                own = new Collider[0];
                FeetSource = "none";
                return;
            }
            var list = new List<Renderer>();
            foreach (var r in subject.GetComponentsInChildren<Renderer>())
            {
                if (r is ParticleSystemRenderer || r is TrailRenderer || r is LineRenderer) continue;
                if (r is SkinnedMeshRenderer s) s.updateWhenOffscreen = true;   // bounds from this frame's pose
                list.Add(r);
            }
            renderers = list.ToArray();
            own = subject.GetComponentsInChildren<Collider>();
            var anim = subject.GetComponentInChildren<Animator>();
            if (anim != null && anim.isHuman)
            {
                leftFoot = Bone(anim, HumanBodyBones.LeftToes, HumanBodyBones.LeftFoot);
                rightFoot = Bone(anim, HumanBodyBones.RightToes, HumanBodyBones.RightFoot);
                FeetSource = "humanoid";
            }
            if (leftFoot == null || rightFoot == null)
            {
                leftFoot = FindBone(subject, true);
                rightFoot = FindBone(subject, false);
                FeetSource = leftFoot != null && rightFoot != null ? "bone names" : "none";
            }
        }

        static Transform Bone(Animator anim, HumanBodyBones first, HumanBodyBones second)
        {
            var t = anim.GetBoneTransform(first);
            return t != null ? t : anim.GetBoneTransform(second);
        }

        /// <summary>A Generic rig's ball of the foot by name: a toe bone, else a foot bone, on that side.</summary>
        static Transform FindBone(Transform root, bool left)
        {
            Transform foot = null;
            foreach (var t in root.GetComponentsInChildren<Transform>())
            {
                var n = t.name.ToLowerInvariant();
                var side = left ? n.Contains("left") || n.EndsWith("_l") || n.EndsWith(".l") || n.StartsWith("l_")
                                : n.Contains("right") || n.EndsWith("_r") || n.EndsWith(".r") || n.StartsWith("r_");
                if (!side) continue;
                if (n.Contains("toe") || n.Contains("ball")) return t;
                if (foot == null && n.Contains("foot")) foot = t;
            }
            return foot;
        }

        /// <summary>Records the frame just rendered as frame `index` at game time `time`.</summary>
        public void Sample(int index, float time)
        {
            var t = cam.transform;
            var f = new Frame
            {
                Index = index, Time = time, CamPosition = t.position, CamRotation = t.rotation, Fov = cam.fieldOfView,
                NearClip = NearClip(),
            };
            var b = ScreenBounds();
            if (b.HasValue)
            {
                f.HasBounds = true;
                f.Bounds = b.Value;
            }
            if (leftFoot != null && rightFoot != null)
            {
                f.HasFeet = true;
                f.Left = FootOf(leftFoot);
                f.Right = FootOf(rightFoot);
            }
            frames.Add(f);
        }

        Foot FootOf(Transform bone)
        {
            var p = bone.position;
            var n = Physics.RaycastNonAlloc(p + Vector3.up * 0.5f, Vector3.down, hits, 3f, ~0, QueryTriggerInteraction.Ignore);
            var best = float.MaxValue;
            for (var i = 0; i < n; i++)
            {
                if (System.Array.IndexOf(own, hits[i].collider) >= 0) continue;
                if (hits[i].distance < best) best = hits[i].distance;
            }
            return new Foot { Position = p, Gap = best == float.MaxValue ? float.NaN : 0.5f - best };
        }

        bool NearClip()
        {
            var tan = Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad);
            var r = cam.nearClipPlane * Mathf.Sqrt(1f + tan * tan * (1f + cam.aspect * cam.aspect));
            return Physics.OverlapSphereNonAlloc(cam.transform.position, r, overlaps, ~0, QueryTriggerInteraction.Ignore) > 0;
        }

        Rect? ScreenBounds()
        {
            var any = false;
            var b = new Bounds();
            foreach (var r in renderers)
            {
                if (r == null || !r.enabled || !r.gameObject.activeInHierarchy) continue;
                if (!any) { b = r.bounds; any = true; } else b.Encapsulate(r.bounds);
            }
            if (!any) return null;
            float x0 = float.MaxValue, y0 = float.MaxValue, x1 = float.MinValue, y1 = float.MinValue;
            var front = 0;
            for (var i = 0; i < 8; i++)
            {
                var c = b.center + Vector3.Scale(b.extents, new Vector3((i & 1) == 0 ? -1 : 1, (i & 2) == 0 ? -1 : 1, (i & 4) == 0 ? -1 : 1));
                var v = cam.WorldToViewportPoint(c);
                if (v.z <= 0f) continue;
                front++;
                x0 = Mathf.Min(x0, v.x); x1 = Mathf.Max(x1, v.x);
                y0 = Mathf.Min(y0, v.y); y1 = Mathf.Max(y1, v.y);
            }
            if (front == 0 || x1 < 0f || y1 < 0f || x0 > 1f || y0 > 1f) return null;
            return Rect.MinMaxRect(x0, y0, x1, y1);
        }

        /// <summary>Writes the log (cine_gates.py format), contact flags included.</summary>
        public void Save(string path, int fps, int width, int height, IList<Shot> shots, string name, string extraJson = null)
        {
            float lowL = float.MaxValue, lowR = float.MaxValue;
            foreach (var f in frames)
            {
                if (!f.HasFeet) continue;
                if (!float.IsNaN(f.Left.Gap)) lowL = Mathf.Min(lowL, f.Left.Gap);
                if (!float.IsNaN(f.Right.Gap)) lowR = Mathf.Min(lowR, f.Right.Gap);
            }
            var s = new StringBuilder(frames.Count * 400 + 1024);
            s.Append("{\n");
            s.Append("  \"name\": ").Append(Str(name)).Append(",\n");
            s.Append("  \"fps\": ").Append(fps).Append(",\n");
            s.Append("  \"resolution\": [").Append(width).Append(", ").Append(height).Append("],\n");
            s.Append("  \"codec\": \"h264\",\n");
            s.Append("  \"subject\": ").Append(subject != null ? Str(subject.name) : "null").Append(",\n");
            s.Append("  \"feet_source\": ").Append(Str(FeetSource)).Append(",\n");
            if (!string.IsNullOrEmpty(extraJson)) s.Append(extraJson).Append(",\n");
            s.Append("  \"shots\": [\n");
            for (var i = 0; i < shots.Count; i++)
            {
                var sh = shots[i];
                s.Append("    {\"name\": ").Append(Str(sh.Name)).Append(", \"frames\": [").Append(sh.First).Append(", ")
                 .Append(sh.Last).Append("], \"type\": ").Append(Str(sh.Type)).Append(", \"subject\": ")
                 .Append(sh.Subject ? "true" : "false").Append('}').Append(i + 1 < shots.Count ? ",\n" : "\n");
            }
            s.Append("  ],\n  \"frames\": [\n");
            for (var i = 0; i < frames.Count; i++)
            {
                var f = frames[i];
                s.Append("    {\"index\": ").Append(f.Index).Append(", \"time\": ").Append(N(f.Time, 5));
                s.Append(", \"camera\": {\"position\": ").Append(V(f.CamPosition)).Append(", \"rotation\": [")
                 .Append(N(f.CamRotation.x, 8)).Append(", ").Append(N(f.CamRotation.y, 8)).Append(", ")
                 .Append(N(f.CamRotation.z, 8)).Append(", ").Append(N(f.CamRotation.w, 8)).Append("], \"fov\": ")
                 .Append(N(f.Fov, 4)).Append('}');
                s.Append(", \"subject_bounds\": ");
                if (f.HasBounds)
                    s.Append('[').Append(N(f.Bounds.xMin, 5)).Append(", ").Append(N(f.Bounds.yMin, 5)).Append(", ")
                     .Append(N(f.Bounds.xMax, 5)).Append(", ").Append(N(f.Bounds.yMax, 5)).Append(']');
                else s.Append("null");
                if (f.HasFeet)
                {
                    s.Append(", \"feet\": {");
                    FootJson(s, "LeftFoot", f.Left, lowL);
                    s.Append(", ");
                    FootJson(s, "RightFoot", f.Right, lowR);
                    s.Append('}');
                }
                s.Append(", \"near_clip\": ").Append(f.NearClip ? "true" : "false");
                s.Append('}').Append(i + 1 < frames.Count ? ",\n" : "\n");
            }
            s.Append("  ]\n}\n");
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.WriteAllText(path, s.ToString());
        }

        static void FootJson(StringBuilder s, string name, Foot f, float low)
        {
            var contact = !float.IsNaN(f.Gap) && low < float.MaxValue && f.Gap < low + ContactBand && f.Gap < ContactMax;
            s.Append(Str(name)).Append(": {\"position\": ").Append(V(f.Position)).Append(", \"contact\": ")
             .Append(contact ? "true" : "false").Append(", \"gap\": ").Append(float.IsNaN(f.Gap) ? "null" : N(f.Gap, 4)).Append('}');
        }

        static string V(Vector3 v) => $"[{N(v.x, 5)}, {N(v.y, 5)}, {N(v.z, 5)}]";

        static string N(float x, int decimals) => x.ToString("F" + decimals, CultureInfo.InvariantCulture);

        static string Str(string x) => "\"" + (x ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";
    }
}
