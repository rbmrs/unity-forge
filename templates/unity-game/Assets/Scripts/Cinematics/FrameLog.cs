// forge-cinematics: the per-frame log of a captured cinematic, in the format tools/cine_gates.py reads (its docstring is
// the format's reference). One Sample per captured frame, taken after the frame rendered, so the log describes the
// pixels of the PNG with the same index:
//   camera          the rendering Camera's world position, rotation (x, y, z, w) and vertical field of view
//   subject_bounds  the subject on screen, normalised viewport rect x0, y0, x1, y1 (origin bottom-left; values outside
//                   0..1 mean the subject crosses the frame edge); null when it is wholly off screen. Skinned meshes are
//                   baked each frame (BakeMesh) and their vertices projected, so the rect is the silhouette's; rigid
//                   renderers (a held prop) add their world box. A projected world box would read 10-15% taller in
//                   a close follow shot (its near corners), enough to fail the 55-65% height band on its own.
//   feet            LeftFoot / RightFoot: the ball of the foot (the Humanoid Toes bone, else the Foot bone) and its
//                   contact flag. Contact, after blender-animator's metrics.py: the ball is within 1.5 cm of its lowest
//                   height in the 1.4 s round the frame (+-0.7 s), and under 10 cm. A window, not the whole capture:
//                   clips plant the feet at different heights (one character's turn-in-place and attack clips put the
//                   toes 6.5 cm lower than its walk), and a capture-wide minimum then never sees the walk's plants. The height is measured from the subject's root
//                   (a character controller stands on the ground it walks on): a raycast to the ground reads the
//                   collider under the foot, and decor colliders a few cm proud of the floor made planted feet read as
//                   lifted. The raycast's "gap" is logged too, not used. Flags are worked out in Save.
//   near_clip       the camera's near plane touches a collider (a sphere round the camera through the near-plane
//                   corners; triggers ignored)
//   limb_clip       a hand or forearm passes through the body: sample points on each forearm (half and three quarters
//                   down it, the wrist, the palm) inside the torso capsule (Hips to Neck, radius 5% of the subject's
//                   height) or a thigh capsule (UpperLeg to LowerLeg, radius 3%). The radii are a core, smaller than a
//                   real body, so a hand resting on a hip or a forearm across the chest is clear and a hit is a real
//                   pass-through. "limb_clearance_cm" is the smallest distance outside a capsule (negative: inside),
//                   "limb_hit" which point went in. The same capsules as the Blender path (cine_common.limb_test).
//                   Humanoid rigs only: a Generic rig logs no limb test, and the clipping gate fails it.
//   subject_visible the share of the subject's pixels the scene does not hide, from a subject-only ID render at a
//                   quarter size (VisHeight rows), post-processing off: (A) the subject alone on magenta, its pixels the
//                   mask; (B) the scene with the subject hidden; (C) the scene with it. A mask pixel where C differs from
//                   B shows the subject; where they match, something in front hides it. 0 when the subject is wholly
//                   out of the view. Pixels, not colliders: a first version cast rays at colliders, and a landmark's
//                   convex collider (its hull spans the air round a mast) read the subject as hidden while the picture
//                   showed him whole. The occlusion gate wants 80% on every frame but a reveal's or an "occluded" beat's.
// Unity units: metres, Y up, left-handed. Numbers are written with the invariant culture.
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;
#if HAS_URP
using UnityEngine.Rendering.Universal;
#endif

namespace __PROJECT__.Cinematics
{
    public class FrameLog
    {
        public struct Shot
        {
            public string Name, Type;
            public int First, Last;   // inclusive frame indices
            public bool Subject;
            public int[] Stills;      // frames (capture-wide indices) the shot list names as store stills
            public Vector2? HeightBand;   // the subject's height band, % of frame height (null: the shot type's)
            public bool Whip;             // the whole shot is a whip pan (the jitter gate skips it)
            public int Blend;             // frames the shot blends in from the one before (0: a cut)
            public bool FeetHidden;       // the subject's feet are out of frame (feet_visible: false)
            public bool Occluded;         // the shot means to hide the subject (the occlusion gate skips it)
        }

        struct Foot
        {
            public Vector3 Position;
            public float Height;       // above the subject's root
            public float Gap;          // above the ground collider under it, NaN when no ground was found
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
            public bool HasLimbs, LimbClip;
            public float LimbClearance;   // metres outside the nearest body capsule (negative: inside)
            public string LimbHit;
            public float Visible;          // 0..1, NaN: no sample point in the view
            public int VisibleSamples;
        }

        const float ContactBand = 0.015f;   // metres above the foot's lowest height: planted
        const float ContactMax = 0.10f;     // a foot never this low is never planted (airborne all along)
        const float ContactWindow = 0.7f;   // seconds each side of a frame for the foot's lowest height
        // limb test (cine_common.py LIMB_*): body capsule radii as a share of the subject's height, points on a forearm
        const float TorsoRadius = 0.05f, ThighRadius = 0.03f;
        static readonly float[] ForearmPoints = { 0.5f, 0.75f, 1.0f, 1.3f };   // lower arm (0) to hand (1); 1.3: palm
        const int VisHeight = 270;          // rows of the visibility render (a quarter of 1080)
        const int VisDiff = 9;              // summed RGB difference that counts as a different pixel

        readonly Camera cam;
        readonly Transform subject;
        readonly Renderer[] renderers;
        readonly Mesh baked;
        readonly List<Vector3> verts = new List<Vector3>();
        public string BoundsSource { get; private set; } = "mesh";
        readonly Collider[] own;
        readonly Transform leftFoot, rightFoot;
        readonly Transform hips, neck, upperLegL, lowerLegL, upperLegR, lowerLegR, lowerArmL, handL, lowerArmR, handR;
        readonly float height;
        public string LimbSource { get; } = "none";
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
                if (r is SkinnedMeshRenderer s) s.updateWhenOffscreen = true;   // the box fallback follows the pose
                list.Add(r);
            }
            renderers = list.ToArray();
            baked = new Mesh { name = "FrameLog bake" };
            own = subject.GetComponentsInChildren<Collider>();
            var anim = subject.GetComponentInChildren<Animator>();
            if (anim != null && anim.isHuman)
            {
                leftFoot = Bone(anim, HumanBodyBones.LeftToes, HumanBodyBones.LeftFoot);
                rightFoot = Bone(anim, HumanBodyBones.RightToes, HumanBodyBones.RightFoot);
                FeetSource = "humanoid";
                hips = anim.GetBoneTransform(HumanBodyBones.Hips);
                neck = Bone(anim, HumanBodyBones.Neck, HumanBodyBones.UpperChest);
                if (neck == null) neck = anim.GetBoneTransform(HumanBodyBones.Chest);
                upperLegL = anim.GetBoneTransform(HumanBodyBones.LeftUpperLeg);
                lowerLegL = anim.GetBoneTransform(HumanBodyBones.LeftLowerLeg);
                upperLegR = anim.GetBoneTransform(HumanBodyBones.RightUpperLeg);
                lowerLegR = anim.GetBoneTransform(HumanBodyBones.RightLowerLeg);
                lowerArmL = anim.GetBoneTransform(HumanBodyBones.LeftLowerArm);
                handL = anim.GetBoneTransform(HumanBodyBones.LeftHand);
                lowerArmR = anim.GetBoneTransform(HumanBodyBones.RightLowerArm);
                handR = anim.GetBoneTransform(HumanBodyBones.RightHand);
                if (hips && neck && upperLegL && lowerLegL && upperLegR && lowerLegR && lowerArmL && handL && lowerArmR && handR)
                    LimbSource = "humanoid";
            }
            height = CineCutscene.HeightOf(subject);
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
            f.Visible = Visibility(out f.VisibleSamples);
            if (LimbSource != "none")
            {
                f.HasLimbs = true;
                Limbs(out f.LimbClip, out f.LimbClearance, out f.LimbHit);
            }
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
            return new Foot { Position = p, Height = p.y - subject.position.y, Gap = best == float.MaxValue ? float.NaN : best - 0.5f };
        }

        static float SegmentDistance(Vector3 p, Vector3 a, Vector3 b)
        {
            var ab = b - a;
            var t = Mathf.Clamp01(Vector3.Dot(p - a, ab) / Mathf.Max(1e-9f, ab.sqrMagnitude));
            return Vector3.Distance(p, a + t * ab);
        }

        /// <summary>Hands and forearms against the torso and thigh capsules (cine_common.limb_test).</summary>
        static readonly string[] CapsuleNames = { "torso", "left thigh", "right thigh" };
        static readonly string[] SideNames = { "Left", "Right" };
        readonly Vector3[] capA = new Vector3[3], capB = new Vector3[3];
        readonly float[] capR = new float[3];
        readonly Vector3[] armE = new Vector3[2], armW = new Vector3[2];

        static string PointName(float u) => u > 1f ? "palm" : u == 1f ? "wrist" : "forearm";

        void Limbs(out bool clip, out float clearance, out string hit)
        {
            clip = false;
            clearance = float.MaxValue;
            hit = null;
            // filled in place: no allocation per frame
            capA[0] = hips.position; capB[0] = neck.position; capR[0] = TorsoRadius * height;
            capA[1] = upperLegL.position; capB[1] = lowerLegL.position; capR[1] = ThighRadius * height;
            capA[2] = upperLegR.position; capB[2] = lowerLegR.position; capR[2] = ThighRadius * height;
            armE[0] = lowerArmL.position; armW[0] = handL.position;
            armE[1] = lowerArmR.position; armW[1] = handR.position;
            int bestSide = 0, bestCap = 0;
            var bestU = 0f;
            for (var s = 0; s < 2; s++)
                foreach (var u in ForearmPoints)
                {
                    var p = armE[s] + (armW[s] - armE[s]) * u;
                    for (var k = 0; k < 3; k++)
                    {
                        var c = SegmentDistance(p, capA[k], capB[k]) - capR[k];
                        if (c < clearance) { clearance = c; bestSide = s; bestCap = k; bestU = u; }
                        if (c < 0f) clip = true;
                    }
                }
            if (clip) hit = $"{SideNames[bestSide]} {PointName(bestU)} in {CapsuleNames[bestCap]}";   // once, on a hit
        }

        RenderTexture visRt;
        Texture2D visTex;
        Color32[] pxA, pxB, pxC;
        int visLayer = -2;
        int[] layers;   // the subject renderers' own layers, kept while the subject-alone pass runs

        /// <summary>A layer no object uses, for the subject-alone pass (-1: none free).</summary>
        static int FreeLayer()
        {
            var used = new bool[32];
            foreach (var t in Object.FindObjectsByType<Transform>(FindObjectsInactive.Include, FindObjectsSortMode.None))
                used[t.gameObject.layer] = true;
            for (var i = 31; i >= 8; i--)
                if (!used[i] && string.IsNullOrEmpty(LayerMask.LayerToName(i))) return i;
            return -1;
        }

        Color32[] Pass(int mask, bool subjectOn, bool magenta, Color32[] buf)
        {
            foreach (var r in renderers) if (r != null) r.forceRenderingOff = !subjectOn;
            var flags = cam.clearFlags;
            var bg = cam.backgroundColor;
            var oldMask = cam.cullingMask;
            if (magenta)
            {
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = Color.magenta;
            }
            cam.cullingMask = mask;
            cam.Render();
            cam.cullingMask = oldMask;
            cam.clearFlags = flags;
            cam.backgroundColor = bg;
            var was = RenderTexture.active;
            RenderTexture.active = visRt;
            visTex.ReadPixels(new Rect(0, 0, visRt.width, visRt.height), 0, 0, false);
            RenderTexture.active = was;
            var px = visTex.GetPixelData<Color32>(0);   // a view of the texture's memory: no managed array per call
            if (buf == null || buf.Length != px.Length) buf = new Color32[px.Length];
            px.CopyTo(buf);
            return buf;
        }

        static int Diff(Color32 a, Color32 b) => Mathf.Abs(a.r - b.r) + Mathf.Abs(a.g - b.g) + Mathf.Abs(a.b - b.b);

        /// <summary>The share of the subject's pixels the scene does not hide (subject-only ID render, see the header);
        /// n: the subject's pixels in the view. NaN when it cannot be measured (no renderers, no free layer).</summary>
        float Visibility(out int n)
        {
            n = 0;
            if (renderers.Length == 0) return float.NaN;
            if (visLayer == -2) visLayer = FreeLayer();
            if (visLayer < 0)
            {
                if (VisibilitySource == "render") Debug.LogWarning("[cine] no free layer for the visibility render: subject_visible not logged");
                VisibilitySource = "none (no free layer)";
                return float.NaN;
            }
            if (visRt == null)
            {
                var h = VisHeight;
                var w = Mathf.Max(2, Mathf.RoundToInt(h * cam.aspect));
                visRt = new RenderTexture(w, h, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { name = "CineVisibility" };
                visRt.Create();
                visTex = new Texture2D(w, h, TextureFormat.RGBA32, false);
            }
            var target = cam.targetTexture;
#if HAS_URP
            // (the first open compiles this before setup adds URP: without it the passes keep the camera's settings)
            var data = cam.GetUniversalAdditionalCameraData();
            var post = data.renderPostProcessing;
            var aa = data.antialiasing;
            data.renderPostProcessing = false;
            data.antialiasing = AntialiasingMode.None;
#endif
            cam.targetTexture = visRt;
            if (layers == null || layers.Length != renderers.Length) layers = new int[renderers.Length];
            for (var i = 0; i < renderers.Length; i++)
                if (renderers[i] != null) { layers[i] = renderers[i].gameObject.layer; renderers[i].gameObject.layer = visLayer; }
            try
            {
                pxA = Pass(1 << visLayer, true, true, pxA);
                for (var i = 0; i < renderers.Length; i++) if (renderers[i] != null) renderers[i].gameObject.layer = layers[i];
                pxB = Pass(cam.cullingMask, false, false, pxB);
                pxC = Pass(cam.cullingMask, true, false, pxC);
            }
            finally
            {
                for (var i = 0; i < renderers.Length; i++)
                    if (renderers[i] != null) { renderers[i].gameObject.layer = layers[i]; renderers[i].forceRenderingOff = false; }
                cam.targetTexture = target;
#if HAS_URP
                data.renderPostProcessing = post;
                data.antialiasing = aa;
#endif
            }
            var magenta = (Color32)Color.magenta;
            var seen = 0;
            for (var i = 0; i < pxA.Length; i++)
            {
                if (Diff(pxA[i], magenta) <= VisDiff) continue;
                n++;
                if (Diff(pxB[i], pxC[i]) > VisDiff) seen++;
            }
            return n > 0 ? seen / (float)n : 0f;   // no subject pixel in the view: nothing of him is seen
        }

        /// <summary>How subject_visible is measured ("render"), or why it is not.</summary>
        public string VisibilitySource { get; private set; } = "render";

        /// <summary>Frees the visibility render's textures.</summary>
        public void Release()
        {
            if (visRt != null) { visRt.Release(); Object.Destroy(visRt); visRt = null; }
            if (visTex != null) { Object.Destroy(visTex); visTex = null; }
        }

        bool NearClip()
        {
            var tan = Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad);
            var r = cam.nearClipPlane * Mathf.Sqrt(1f + tan * tan * (1f + cam.aspect * cam.aspect));
            return Physics.OverlapSphereNonAlloc(cam.transform.position, r, overlaps, ~0, QueryTriggerInteraction.Ignore) > 0;
        }

        float bx0, by0, bx1, by1;
        int front;

        void Point(Vector3 world)
        {
            var v = cam.WorldToViewportPoint(world);
            if (v.z <= 0f) return;
            front++;
            bx0 = Mathf.Min(bx0, v.x); bx1 = Mathf.Max(bx1, v.x);
            by0 = Mathf.Min(by0, v.y); by1 = Mathf.Max(by1, v.y);
        }

        Rect? ScreenBounds()
        {
            bx0 = by0 = float.MaxValue;
            bx1 = by1 = float.MinValue;
            front = 0;
            foreach (var r in renderers)
            {
                if (r == null || !r.enabled || !r.gameObject.activeInHierarchy) continue;
                if (r is SkinnedMeshRenderer s && BoundsSource == "mesh")
                {
                    try
                    {
                        s.BakeMesh(baked, true);   // in the renderer's space with its scale: place it without scale
                        baked.GetVertices(verts);
                    }
                    catch (System.Exception e)
                    {
                        Debug.LogWarning($"[cine] BakeMesh failed on {s.name} ({e.Message}): subject bounds from world boxes");
                        BoundsSource = "box";
                        verts.Clear();
                    }
                    if (verts.Count == 0 && BoundsSource == "mesh")
                    {
                        Debug.LogWarning($"[cine] BakeMesh gave no vertices on {s.name}: subject bounds from world boxes");
                        BoundsSource = "box";
                    }
                    if (verts.Count > 0)
                    {
                        var m = Matrix4x4.TRS(s.transform.position, s.transform.rotation, Vector3.one);
                        var step = Mathf.Max(1, verts.Count / 6000);
                        for (var i = 0; i < verts.Count; i += step) Point(m.MultiplyPoint3x4(verts[i]));
                        continue;
                    }
                }
                var b = r.bounds;
                for (var i = 0; i < 8; i++)
                    Point(b.center + Vector3.Scale(b.extents, new Vector3((i & 1) == 0 ? -1 : 1, (i & 2) == 0 ? -1 : 1, (i & 4) == 0 ? -1 : 1)));
            }
            if (front == 0 || bx1 < 0f || by1 < 0f || bx0 > 1f || by0 > 1f) return null;
            return Rect.MinMaxRect(bx0, by0, bx1, by1);
        }

        /// <summary>Writes the log (cine_gates.py format), contact flags included.</summary>
        public void Save(string path, int fps, int width, int height, IList<Shot> shots, string name, string extraJson = null)
        {
            // each foot's lowest height in a window round each frame, slid inwards at the capture's edges so it
            // always spans 2 half + 1 frames: clipped there, a capture that starts in a toe-off has no stance before
            // it and measures the band from the toe-off itself (cine_common.contact_window, issue #32)
            var half = Mathf.Max(1, Mathf.RoundToInt(ContactWindow * fps));
            var span = Mathf.Min(frames.Count, 2 * half + 1);
            var lowL = new float[frames.Count];
            var lowR = new float[frames.Count];
            for (var i = 0; i < frames.Count; i++)
            {
                lowL[i] = lowR[i] = float.MaxValue;
                var lo = Mathf.Min(Mathf.Max(0, i - half), frames.Count - span);
                for (var k = lo; k < lo + span; k++)
                {
                    if (!frames[k].HasFeet) continue;
                    lowL[i] = Mathf.Min(lowL[i], frames[k].Left.Height);
                    lowR[i] = Mathf.Min(lowR[i], frames[k].Right.Height);
                }
            }
            var s = new StringBuilder(frames.Count * 400 + 1024);
            s.Append("{\n");
            s.Append("  \"name\": ").Append(Str(name)).Append(",\n");
            s.Append("  \"fps\": ").Append(fps).Append(",\n");
            s.Append("  \"resolution\": [").Append(width).Append(", ").Append(height).Append("],\n");
            s.Append("  \"codec\": \"h264\",\n");
            s.Append("  \"subject\": ").Append(subject != null ? Str(subject.name) : "null").Append(",\n");
            s.Append("  \"feet_source\": ").Append(Str(FeetSource)).Append(",\n");
            s.Append("  \"bounds_source\": ").Append(Str(BoundsSource)).Append(",\n");
            s.Append("  \"limb_source\": ").Append(Str(LimbSource)).Append(",\n");
            s.Append("  \"occlusion_source\": ").Append(Str(VisibilitySource == "render" ? "render (subject alone; scene with and without it)" : VisibilitySource)).Append(",\n");
            if (!string.IsNullOrEmpty(extraJson)) s.Append(extraJson).Append(",\n");
            s.Append("  \"shots\": [\n");
            for (var i = 0; i < shots.Count; i++)
            {
                var sh = shots[i];
                s.Append("    {\"name\": ").Append(Str(sh.Name)).Append(", \"frames\": [").Append(sh.First).Append(", ")
                 .Append(sh.Last).Append("], \"type\": ").Append(Str(sh.Type)).Append(", \"subject\": ")
                 .Append(sh.Subject ? "true" : "false");
                if (sh.Stills != null && sh.Stills.Length > 0)
                    s.Append(", \"stills\": [").Append(string.Join(", ", sh.Stills)).Append(']');
                if (sh.Whip) s.Append(", \"whip\": true");
                if (sh.Blend > 0) s.Append(", \"blend_in\": ").Append(sh.Blend);
                if (sh.FeetHidden) s.Append(", \"feet_visible\": false");
                if (sh.Occluded) s.Append(", \"occluded\": true");
                if (sh.HeightBand.HasValue)
                    s.Append(", \"height_pct\": [").Append(N(sh.HeightBand.Value.x, 2)).Append(", ")
                     .Append(N(sh.HeightBand.Value.y, 2)).Append(']');
                s.Append('}').Append(i + 1 < shots.Count ? ",\n" : "\n");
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
                    FootJson(s, "LeftFoot", f.Left, lowL[i]);
                    s.Append(", ");
                    FootJson(s, "RightFoot", f.Right, lowR[i]);
                    s.Append('}');
                }
                s.Append(", \"near_clip\": ").Append(f.NearClip ? "true" : "false");
                if (f.HasLimbs)
                {
                    s.Append(", \"limb_clip\": ").Append(f.LimbClip ? "true" : "false");
                    s.Append(", \"limb_clearance_cm\": ").Append(N(f.LimbClearance * 100f, 2));
                    if (f.LimbHit != null) s.Append(", \"limb_hit\": ").Append(Str(f.LimbHit));
                }
                if (!float.IsNaN(f.Visible))
                {
                    s.Append(", \"subject_visible\": ").Append(N(f.Visible, 4)).Append(", \"visibility_pixels\": ").Append(f.VisibleSamples);
                }
                s.Append('}').Append(i + 1 < frames.Count ? ",\n" : "\n");
            }
            s.Append("  ]\n}\n");
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.WriteAllText(path, s.ToString());
        }

        static void FootJson(StringBuilder s, string name, Foot f, float low)
        {
            var contact = low < float.MaxValue && f.Height < low + ContactBand && f.Height < ContactMax;
            s.Append(Str(name)).Append(": {\"position\": ").Append(V(f.Position)).Append(", \"contact\": ")
             .Append(contact ? "true" : "false").Append(", \"height\": ").Append(N(f.Height, 4)).Append(", \"gap\": ").Append(float.IsNaN(f.Gap) ? "null" : N(f.Gap, 4)).Append('}');
        }

        static string V(Vector3 v) => $"[{N(v.x, 5)}, {N(v.y, 5)}, {N(v.z, 5)}]";

        static string N(float x, int decimals) => x.ToString("F" + decimals, CultureInfo.InvariantCulture);

        static string Str(string x) => "\"" + (x ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";
    }
}
