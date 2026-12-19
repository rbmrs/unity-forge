// The flicker and z-fighting check (forge-models, "Decals and gore"), before a build:
//   python3 Scripts/forge.py step --render --method __PROJECT__.EditorTools.Decals.DecalCheck.Run
// Every enabled build scene (FORGE_DECAL_SCENES, comma-separated scene paths, overrides). Without --render only the
// scan runs and the row says so. FAIL rows (exit 1):
//   scan, every URP DecalProjector:
//     thin        box depth under ForgeDecals.MinDepth (2 cm): the box cannot hold the surface, it flickers or vanishes
//     deep        box depth over ForgeDecals.MaxDepth (0.5 m) or over its footprint: it paints through walls and props
//     face        a box face (front or back) within FaceGap (2 mm) of a surface it covers: depth precision moves pixels
//                 in and out of the box from frame to frame (rbmrs/jogos-mortais#7: a decal edge on a wall's back face)
//     overlap     two projectors on one plane (ForgeDecals.CoplanarDegrees, CoplanarDistance) whose footprints overlap
//                 with the same draw order: which one draws on top is not fixed
//     material    no material, not a decal shader, or its base map not mipmapped, not clamped or not sRGB
//     feature     decals in the scene and no active Decal Renderer Feature on the pipeline's renderer (nothing draws)
//   scan, every opaque MeshRenderer (LOD 0 only; skinned meshes skipped), through a 2 m world grid and the triangles'
//   bounds (the row's zfight_ms is its time):
//     zfight      two renderers with facing triangles on one plane (normals within 1.8 degrees, planes within ZFightGap,
//                 1 mm) that overlap by more than 4 cm2 with different materials: they fight for the same depth. Two
//                 faces that both look down (bases on the ground: seen only from below) or share one material (the
//                 same colour wins either way) are warnings, listed in Logs/decal-check/<scene>-zfight.txt
//   render (with graphics), the scene's main camera and a close view of each decal (up to 8), at 1280x720, post-
//   processing and anti-aliasing off so only geometry speaks: frame A, A again (anything that changes by itself, wind
//   or noise, is left out), then A with the camera's near and far planes moved by 2 % (nothing moves on screen; only
//   depth precision changes) and with the camera moved 0.5 mm along its view. A pixel that changes by more than 24 of
//   255 there and not between the two A frames is unstable:
//     unstable    more than UnstableShare (0.01 %) of a view's pixels unstable
//   and the colour, with the pack's post-processing on: the decal's pixels (decals on against off) of each blood decal
//   (a material under Assets/Art/Decals) must keep an OKLab hue in DecalSetup's red band with chroma at least ChromaFloor(L) (MinChroma, less on a dark screen):
//     hue         a blood decal that does not read red on screen
// Output: Logs/decal-check/<scene>-<view>.png (the view as played), -unstable.png (unstable pixels in red over the
// view), one [forge] row per scene.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using __PROJECT__.Decals;
using __PROJECT__.EditorTools.Render;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using UnityEngine.SceneManagement;

namespace __PROJECT__.EditorTools.Decals
{
    public static class DecalCheck
    {
        public const float FaceGap = 0.002f, ZFightGap = 0.001f, ZFightArea = 0.0004f, MinTriangle = 0.0004f;
        public const float UnstableShare = 0.0001f;
        public const int Width = 1280, Height = 720, ChangeLimit = 24, MaxViews = 8;

        public static void Run()
        {
            var env = Environment.GetEnvironmentVariable("FORGE_DECAL_SCENES");
            var scenes = !string.IsNullOrEmpty(env)
                ? env.Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToArray()
                : EditorBuildSettings.scenes.Where(x => x.enabled).Select(x => x.path).ToArray();
            var failed = 0;
            if (scenes.Length == 0)
            {
                ForgeLog.Row("decal.check", "-", new Dictionary<string, object> { ["error"] = "no enabled build scene" }, "failed");
                EditorApplication.Exit(1);
                return;
            }
            foreach (var path in scenes)
            {
                Dictionary<string, object> row;
                bool ok;
                try { ok = CheckScene(path, out row); }
                catch (Exception e) { ok = false; row = new Dictionary<string, object> { ["error"] = e.Message }; }
                ForgeLog.Row("decal.check", path, row, ok ? "ok" : "failed");
                if (!ok) failed++;
            }
            if (failed > 0) EditorApplication.Exit(1);
        }

        /// <summary>The whole check of one scene (opened, never saved): true when nothing fails.</summary>
        public static bool CheckScene(string path, out Dictionary<string, object> row)
        {
            var scene = EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
            row = new Dictionary<string, object>();
            var fails = new List<string>();
            var projectors = Components<DecalProjector>(scene).Where(p => p.isActiveAndEnabled).ToList();
            var tris = Triangles(scene);
            row["decals"] = projectors.Count;
            row["triangles"] = tris.Count;

            ScanDecals(projectors, tris, fails);
            var watch = System.Diagnostics.Stopwatch.StartNew();
            var fights = ZFights(tris, out var undersides);
            row["zfight_ms"] = watch.ElapsedMilliseconds;
            foreach (var f in fights.Take(6)) fails.Add($"zfight {f}");
            row["zfight_pairs"] = fights.Count;
            row["zfight_warnings"] = undersides.Count;
            var dir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "decal-check");
            Directory.CreateDirectory(dir);
            File.WriteAllLines(Path.Combine(dir, Path.GetFileNameWithoutExtension(path) + "-zfight.txt"),
                fights.Select(x => "FAIL " + x).Concat(undersides.Select(x => "WARN " + x)));

            if (SystemInfo.graphicsDeviceType == GraphicsDeviceType.Null) row["render"] = "skipped (no graphics: run with --render)";
            else RenderChecks(scene, projectors, row, fails);
            row["fails"] = fails.Count;
            if (fails.Count > 0) row["failed"] = fails.Take(12).ToList();
            return fails.Count == 0;
        }

        // --- the scan: projectors -------------------------------------------------------------------------------------

        static void ScanDecals(List<DecalProjector> projectors, List<Tri> tris, List<string> fails)
        {
            if (projectors.Count == 0) return;
            var pipeline = GraphicsSettings.currentRenderPipeline as UniversalRenderPipelineAsset;
            var renderer = pipeline != null && pipeline.rendererDataList.Length > 0 ? pipeline.rendererDataList[0] as UniversalRendererData : null;
            if (renderer == null || !renderer.rendererFeatures.OfType<DecalRendererFeature>().Any(f => f.isActive))
                fails.Add("feature: no active Decal Renderer Feature (run DecalSetup.Apply or RenderPackSetup.Apply)");
            var seen = new HashSet<Material>();
            foreach (var p in projectors)
            {
                var name = Name(p);
                var depth = p.size.z;
                var foot = Mathf.Max(p.size.x, p.size.y);
                if (depth < ForgeDecals.MinDepth) fails.Add($"thin {name}: depth {depth * 100f:0.0} cm under {ForgeDecals.MinDepth * 100f:0} cm");
                else if (depth > ForgeDecals.MaxDepth || depth > foot) fails.Add($"deep {name}: depth {depth:0.00} m over {Mathf.Min(ForgeDecals.MaxDepth, foot):0.00} m");
                var m = p.material;
                if (m == null) { fails.Add($"material {name}: none"); continue; }
                if (seen.Add(m))
                {
                    if (m.shader == null || !IsDecalShader(m))
                        fails.Add($"material {m.name}: shader {m.shader?.name} is not a decal shader");
                    var tex = m.HasProperty("Base_Map") ? m.GetTexture("Base_Map") : m.HasProperty("_BaseMap") ? m.GetTexture("_BaseMap") : null;
                    var tp = tex != null ? AssetDatabase.GetAssetPath(tex) : null;
                    if (!string.IsNullOrEmpty(tp) && AssetImporter.GetAtPath(tp) is TextureImporter ti)
                    {
                        if (!ti.mipmapEnabled) fails.Add($"material {m.name}: {Path.GetFileName(tp)} has no mipmaps (it shimmers)");
                        if (ti.wrapModeU != TextureWrapMode.Clamp || ti.wrapModeV != TextureWrapMode.Clamp) fails.Add($"material {m.name}: {Path.GetFileName(tp)} repeats (clamp it: the edge texel smears)");
                        if (!ti.sRGBTexture) fails.Add($"material {m.name}: {Path.GetFileName(tp)} is not sRGB (its colour is wrong)");
                    }
                }
                foreach (var t in tris)
                {
                    if (!Covers(p, t, out var gap)) continue;
                    fails.Add($"face {name}: a box face {gap * 1000f:0.0} mm from {t.name}");
                    break;
                }
            }
            for (var i = 0; i < projectors.Count; i++)
            for (var j = i + 1; j < projectors.Count; j++)
            {
                var a = projectors[i]; var b = projectors[j];
                if (Vector3.Angle(a.transform.forward, b.transform.forward) > ForgeDecals.CoplanarDegrees) continue;
                var n = -a.transform.forward;
                if (Mathf.Abs(Vector3.Dot(Centre(b) - Centre(a), n)) > ForgeDecals.CoplanarDistance + 0.5f * (a.size.z + b.size.z)) continue;
                var area = PolyArea(Clip(Footprint(a, n), Footprint(b, n)));
                if (area < 1e-4f) continue;
                if (Order(a.material) == Order(b.material))
                    fails.Add($"overlap {Name(a)} and {Name(b)}: {area * 1e4f:0} cm2 on one plane, the same draw order {Order(a.material):0}");
            }
        }

        /// <summary>A shader with URP's decal projector passes: a Shader Graph with the Decal target, or a shader file that
        /// names a decal projector pass (the shader's pass list is not loaded before it first draws in batch mode).</summary>
        static bool IsDecalShader(Material m)
        {
            if (m.FindPass("DBufferProjector") >= 0 || m.FindPass("DecalScreenSpaceProjector") >= 0) return true;
            var path = AssetDatabase.GetAssetPath(m.shader);
            if (string.IsNullOrEmpty(path)) return false;
            var full = path.StartsWith("Packages/", StringComparison.Ordinal) ? Path.GetFullPath(path) : Path.Combine(ForgeLog.ProjectRoot, path);
            if (!File.Exists(full)) return false;
            var text = File.ReadAllText(full);
            return text.Contains("UniversalDecalSubTarget") || text.Contains("DBufferProjector") || text.Contains("DecalScreenSpaceProjector");
        }

        static float Order(Material m) => m != null && m.HasProperty("_DrawOrder") ? m.GetFloat("_DrawOrder") : 0f;

        /// <summary>The object's name with its parent's, and the prefab root's when that is further up.</summary>
        static string Name(Component c)
        {
            var t = c.transform;
            var root = PrefabUtility.GetOutermostPrefabInstanceRoot(c.gameObject);
            var n = t.parent != null ? $"{t.parent.name}/{t.name}" : t.name;
            return root != null && root.transform != t && root.transform != t.parent ? $"{root.name}/{n}" : n;
        }

        /// <summary>The box's centre in the world.</summary>
        static Vector3 Centre(DecalProjector p) => p.transform.TransformPoint(p.pivot);

        /// <summary>The projector's footprint corners in the world, on the plane through its centre.</summary>
        static Vector3[] Footprint(DecalProjector p, Vector3 n)
        {
            var c = Centre(p);
            var r = p.transform.right * p.size.x * 0.5f;
            var u = p.transform.up * p.size.y * 0.5f;
            return new[] { c - r - u, c + r - u, c + r + u, c - r + u };
        }

        /// <summary>True when a face of p's box lies within FaceGap of triangle t (parallel) and the two overlap.</summary>
        static bool Covers(DecalProjector p, Tri t, out float gap)
        {
            gap = 0f;
            var f = p.transform.forward;
            if (Mathf.Abs(Vector3.Dot(f, t.n)) < 0.9995f) return false;
            var c = Centre(p);
            foreach (var face in new[] { c - f * (p.size.z * 0.5f), c + f * (p.size.z * 0.5f) })
            {
                gap = Mathf.Abs(Vector3.Dot(face - t.a, t.n));
                if (gap > FaceGap) continue;
                var foot = Footprint(p, t.n);
                var area = PolyArea(Clip(new[] { t.a, t.b, t.c }, foot, t.n));
                if (area > ZFightArea) return true;
            }
            return false;
        }

        // --- the scan: coplanar meshes ------------------------------------------------------------------------------

        public struct Tri
        {
            public Vector3 a, b, c, n, min, max;
            public float d;
            public int owner, lodGroup;
            public bool twoSided;
            public string name;
            public Material material;
        }

        /// <summary>World triangles of every opaque, enabled MeshRenderer (LOD 0 only) bigger than MinTriangle.</summary>
        public static List<Tri> Triangles(Scene scene)
        {
            var list = new List<Tri>();
            var skip = new HashSet<Renderer>();
            foreach (var g in Components<LODGroup>(scene))
            {
                var lods = g.GetLODs();
                for (var i = 1; i < lods.Length; i++) foreach (var r in lods[i].renderers) if (r != null) skip.Add(r);
            }
            var owner = 0;
            var groups = new Dictionary<LODGroup, int>();
            foreach (var mr in Components<MeshRenderer>(scene))
            {
                owner++;
                if (!mr.enabled || !mr.gameObject.activeInHierarchy || skip.Contains(mr)) continue;
                var mf = mr.GetComponent<MeshFilter>();
                var mesh = mf != null ? mf.sharedMesh : null;
                if (mesh == null) continue;
                var mats = mr.sharedMaterials;
                var lg = mr.GetComponentInParent<LODGroup>();
                Vector3[] v;
                try { v = mesh.vertices; } catch { continue; }
                if (v == null || v.Length == 0) continue;
                var m = mr.transform.localToWorldMatrix;
                var flip = m.determinant < 0f ? -1f : 1f;     // a mirrored object (negative scale) is drawn with its winding turned
                for (var s = 0; s < mesh.subMeshCount; s++)
                {
                    var mat = s < mats.Length ? mats[s] : null;
                    if (mat == null || mat.renderQueue >= 2500) continue;          // transparent: no depth write
                    if (mesh.GetTopology(s) != MeshTopology.Triangles) continue;
                    var two = mat.HasProperty("_Cull") && mat.GetFloat("_Cull") < 0.5f;
                    var idx = mesh.GetTriangles(s);
                    for (var i = 0; i + 2 < idx.Length; i += 3)
                    {
                        var a = m.MultiplyPoint3x4(v[idx[i]]); var b = m.MultiplyPoint3x4(v[idx[i + 1]]); var c = m.MultiplyPoint3x4(v[idx[i + 2]]);
                        var cr = Vector3.Cross(b - a, c - a);
                        var area = cr.magnitude * 0.5f;
                        if (area < MinTriangle) continue;
                        var n = flip * cr / (2f * area);
                        list.Add(new Tri { a = a, b = b, c = c, n = n, d = Vector3.Dot(n, a), owner = owner,
                                           min = Vector3.Min(a, Vector3.Min(b, c)), max = Vector3.Max(a, Vector3.Max(b, c)),
                                           lodGroup = lg == null ? 0 : groups.TryGetValue(lg, out var gi) ? gi : (groups[lg] = groups.Count + 1), twoSided = two, name = Name(mr), material = mat });
                    }
                }
            }
            return list;
        }

        /// <summary>The broad phase's cell, metres: a triangle goes into every cell its bounds touch (CellCap at most;
        /// a bigger one goes into its bounds' centre cell and is tested against everything near through its bounds).</summary>
        const float Cell = 2f;
        const int CellCap = 64;

        /// <summary>Pairs of renderers with overlapping triangles on one plane (within ZFightGap), facing the same way (or
        /// either two-sided): "a and b: N cm2 at (x, y, z)". Broad phase: a world grid of Cell-metre cells and the
        /// triangles' bounds (no normal buckets, so near-equal normals on a bucket edge are never missed); narrow phase:
        /// parallel normals, plane distance, then the overlap area (an allocation-free 2D clip).</summary>
        public static List<string> ZFights(List<Tri> tris, out List<string> undersides)
        {
            var found = new Dictionary<(int, int), string>();
            var under = new Dictionary<(int, int), string>();
            var grid = new Dictionary<(int, int, int), List<int>>();
            var big = new List<int>();
            for (var i = 0; i < tris.Count; i++)
            {
                var t = tris[i];
                int x0 = Mathf.FloorToInt(t.min.x / Cell), x1 = Mathf.FloorToInt(t.max.x / Cell);
                int y0 = Mathf.FloorToInt(t.min.y / Cell), y1 = Mathf.FloorToInt(t.max.y / Cell);
                int z0 = Mathf.FloorToInt(t.min.z / Cell), z1 = Mathf.FloorToInt(t.max.z / Cell);
                if ((x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1) > CellCap) { big.Add(i); continue; }
                for (var x = x0; x <= x1; x++)
                for (var y = y0; y <= y1; y++)
                for (var z = z0; z <= z1; z++)
                {
                    if (!grid.TryGetValue((x, y, z), out var l)) grid[(x, y, z)] = l = new List<int>();
                    l.Add(i);
                }
            }
            var tested = new HashSet<long>();
            void Test(int ia, int ib)
            {
                if (ia == ib) return;
                var A = tris[ia]; var B = tris[ib];
                if (A.owner == B.owner || (A.lodGroup != 0 && A.lodGroup == B.lodGroup)) return;
                var dot = Vector3.Dot(A.n, B.n);
                if (dot > -0.9995f && dot < 0.9995f) return;
                if (dot < 0f && !A.twoSided && !B.twoSided) return;              // back to back, both culled: no fight
                const float e = ZFightGap;
                if (A.max.x + e < B.min.x || B.max.x + e < A.min.x || A.max.y + e < B.min.y || B.max.y + e < A.min.y ||
                    A.max.z + e < B.min.z || B.max.z + e < A.min.z) return;
                if (Mathf.Abs(Vector3.Dot(A.n, B.a) - A.d) > e || Mathf.Abs(Vector3.Dot(A.n, B.b) - A.d) > e ||
                    Mathf.Abs(Vector3.Dot(A.n, B.c) - A.d) > e) return;
                var pair = ia < ib ? ((long)ia << 32) | (uint)ib : ((long)ib << 32) | (uint)ia;
                if (!tested.Add(pair)) return;
                var key = A.owner < B.owner ? (A.owner, B.owner) : (B.owner, A.owner);
                // two faces that both look down (a slab's and a building's bases on the ground) are seen only from
                // below; one material on both (a kit's walls meeting at a corner, their caps overlapping) draws the same
                // colour either way: both listed as warnings, not failed (a ceiling that fights shows in the render test)
                var down = A.n.y < -0.5f && (dot > 0f || B.n.y < -0.5f) || A.material == B.material;
                if (found.ContainsKey(key) || down && under.ContainsKey(key)) return;
                var area = TriangleOverlap(A, B);
                if (area < ZFightArea) return;
                var at = (A.a + A.b + A.c) / 3f;
                (down ? under : found)[key] = $"{A.name} and {B.name}: {area * 1e4f:0} cm2 at ({at.x:0.0}, {at.y:0.00}, {at.z:0.0}) " +
                    $"normal ({A.n.x:0.00}, {A.n.y:0.00}, {A.n.z:0.00}) {(dot < 0f ? "back to back, two-sided" : "facing")}";
            }
            foreach (var l in grid.Values)
                for (var i = 0; i < l.Count; i++)
                for (var j = i + 1; j < l.Count; j++)
                    Test(l[i], l[j]);
            foreach (var b in big)                                                // huge triangles: against all, bounds first
                for (var j = 0; j < tris.Count; j++)
                    Test(b, j);
            undersides = under.Values.ToList();
            return found.Values.ToList();
        }

        static readonly Vector2[] bufA = new Vector2[16], bufB = new Vector2[16];

        /// <summary>The area two triangles share on A's plane: Sutherland-Hodgman in fixed buffers (no allocation).</summary>
        static float TriangleOverlap(Tri A, Tri B)
        {
            var n = A.n;
            var t = Vector3.Cross(n, Mathf.Abs(n.y) < 0.9f ? Vector3.up : Vector3.right).normalized;
            var bt = Vector3.Cross(n, t);
            Vector2 P(Vector3 v) => new Vector2(Vector3.Dot(v, t), Vector3.Dot(v, bt));
            Vector2 c0 = P(B.a), c1 = P(B.b), c2 = P(B.c);
            if (Cross2(c1 - c0, c2 - c0) < 0f) { var tmp = c1; c1 = c2; c2 = tmp; }   // counter-clockwise
            var src = bufA; var dst = bufB;
            src[0] = P(A.a); src[1] = P(A.b); src[2] = P(A.c);
            var count = 3;
            for (var e = 0; e < 3 && count > 0; e++)
            {
                var e0 = e == 0 ? c0 : e == 1 ? c1 : c2;
                var e1 = e == 0 ? c1 : e == 1 ? c2 : c0;
                var outN = 0;
                for (var k = 0; k < count; k++)
                {
                    var cur = src[k]; var prev = src[(k + count - 1) % count];
                    var inCur = Cross2(e1 - e0, cur - e0) >= 0f;
                    var inPrev = Cross2(e1 - e0, prev - e0) >= 0f;
                    if (inCur)
                    {
                        if (!inPrev && outN < 16) dst[outN++] = Intersect(prev, cur, e0, e1);
                        if (outN < 16) dst[outN++] = cur;
                    }
                    else if (inPrev && outN < 16) dst[outN++] = Intersect(prev, cur, e0, e1);
                }
                var sw = src; src = dst; dst = sw;
                count = outN;
            }
            var area = 0f;
            for (var k = 0; k < count; k++) area += Cross2(src[k], src[(k + 1) % count]);
            return Mathf.Abs(area) * 0.5f;
        }

        // --- 2D polygon maths on a plane --------------------------------------------------------------------------------

        static Vector3[] Clip(Vector3[] subject, Vector3[] clip) => Clip(subject, clip, Vector3.Cross(clip[1] - clip[0], clip[2] - clip[0]).normalized);

        /// <summary>Sutherland-Hodgman: `subject` cut by the convex polygon `clip`, both projected on the plane of normal n.</summary>
        static Vector3[] Clip(Vector3[] subject, Vector3[] clip, Vector3 n)
        {
            var t = Vector3.Cross(n, Mathf.Abs(n.y) < 0.9f ? Vector3.up : Vector3.right).normalized;
            var b = Vector3.Cross(n, t);
            Vector2 P(Vector3 v) => new Vector2(Vector3.Dot(v, t), Vector3.Dot(v, b));
            var output = subject.Select(P).ToList();
            var c = clip.Select(P).ToList();
            if (Cross2(c[1] - c[0], c[2] - c[0]) < 0f) c.Reverse();          // counter-clockwise
            for (var i = 0; i < c.Count && output.Count > 0; i++)
            {
                var e0 = c[i]; var e1 = c[(i + 1) % c.Count];
                var input = output;
                output = new List<Vector2>();
                for (var k = 0; k < input.Count; k++)
                {
                    var cur = input[k]; var prev = input[(k + input.Count - 1) % input.Count];
                    var inCur = Cross2(e1 - e0, cur - e0) >= 0f;
                    var inPrev = Cross2(e1 - e0, prev - e0) >= 0f;
                    if (inCur)
                    {
                        if (!inPrev) output.Add(Intersect(prev, cur, e0, e1));
                        output.Add(cur);
                    }
                    else if (inPrev) output.Add(Intersect(prev, cur, e0, e1));
                }
            }
            return output.Select(p => t * p.x + b * p.y).ToArray();
        }

        static float Cross2(Vector2 a, Vector2 b) => a.x * b.y - a.y * b.x;

        static Vector2 Intersect(Vector2 p, Vector2 q, Vector2 a, Vector2 b)
        {
            var r = q - p; var s = b - a;
            var den = Cross2(r, s);
            if (Mathf.Abs(den) < 1e-12f) return q;
            return p + r * (Cross2(a - p, s) / den);
        }

        static float PolyArea(Vector3[] poly)
        {
            if (poly.Length < 3) return 0f;
            var sum = Vector3.zero;
            for (var i = 0; i < poly.Length; i++) sum += Vector3.Cross(poly[i], poly[(i + 1) % poly.Length]);
            return sum.magnitude * 0.5f;
        }

        // --- the render tests --------------------------------------------------------------------------------------------

        static void RenderChecks(Scene scene, List<DecalProjector> projectors, Dictionary<string, object> row, List<string> fails)
        {
            var main = Camera.main ?? Components<Camera>(scene).FirstOrDefault(c => c.enabled && c.gameObject.activeInHierarchy);
            if (main == null) { fails.Add("render: no camera in the scene"); return; }
            var views = new List<(string name, Vector3 pos, Quaternion rot, DecalProjector decal)>
            {
                ("main", main.transform.position, main.transform.rotation, null),
            };
            var step = Mathf.Max(1, Mathf.CeilToInt(projectors.Count / (float)MaxViews));
            for (var i = 0; i < projectors.Count && views.Count <= MaxViews; i += step)
            {
                var p = projectors[i];
                var n = -p.transform.forward;
                var point = Centre(p);
                var side = Vector3.Cross(n, Mathf.Abs(n.y) > 0.9f ? Vector3.forward : Vector3.up).normalized;
                var dist = Mathf.Clamp(Mathf.Max(p.size.x, p.size.y) * 2.2f, 1.2f, 4f);
                var pos = point + (n * 0.75f + side * 0.45f + Vector3.up * 0.2f).normalized * dist;
                views.Add(($"decal{i}", pos, Quaternion.LookRotation(point - pos, Vector3.up), p));
            }

            var go = new GameObject("DecalCheckCamera");
            var cam = go.AddComponent<Camera>();
            cam.CopyFrom(main);
            var data = go.AddComponent<UniversalAdditionalCameraData>();
            var mainData = main.GetUniversalAdditionalCameraData();
            var stem = Path.GetFileNameWithoutExtension(scene.path);
            var dir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "decal-check");
            Directory.CreateDirectory(dir);
            var unstableRows = new List<string>();
            var hueRows = new List<string>();
            main.enabled = false;
            try
            {
                foreach (var (name, pos, rot, decal) in views)
                {
                    go.transform.SetPositionAndRotation(pos, rot);
                    cam.nearClipPlane = main.nearClipPlane;
                    cam.farClipPlane = main.farClipPlane;
                    // geometry only: no post, no anti-aliasing
                    data.renderPostProcessing = false;
                    data.antialiasing = AntialiasingMode.None;
                    var a = Render(cam, Width, Height);
                    var a2 = Render(cam, Width, Height);
                    cam.nearClipPlane = main.nearClipPlane * 1.02f;
                    cam.farClipPlane = main.farClipPlane * 0.98f;
                    var b = Render(cam, Width, Height);
                    cam.nearClipPlane = main.nearClipPlane;
                    cam.farClipPlane = main.farClipPlane;
                    go.transform.position = pos + rot * Vector3.forward * 0.0005f;
                    var c = Render(cam, Width, Height);
                    go.transform.position = pos;
                    var unstable = Unstable(a, a2, b, c);
                    var count = unstable.Count(x => x);
                    var share = count / (float)(Width * Height);
                    unstableRows.Add($"{name} {count} px");
                    if (share > UnstableShare)
                        fails.Add($"unstable {name}: {count} px ({share * 100f:0.000} %) change with a 2 % near/far or a 0.5 mm move (limit {UnstableShare * 100f:0.00} %)");

                    // as played: the camera's own post-processing and anti-aliasing
                    data.renderPostProcessing = mainData.renderPostProcessing;
                    data.antialiasing = mainData.antialiasing;
                    var played = Render(cam, Width, Height);
                    Png(played, Width, Height, Path.Combine(dir, $"{stem}-{name}.png"));
                    Png(Overlay(played, unstable), Width, Height, Path.Combine(dir, $"{stem}-{name}-unstable.png"));
                    if (decal != null && IsBlood(decal.material))
                    {
                        foreach (var p in projectors) p.enabled = false;
                        data.renderPostProcessing = false;
                        var bare = Render(cam, Width, Height);
                        foreach (var p in projectors) p.enabled = true;
                        var mask = new bool[a.Length];
                        var covered = 0;
                        for (var i = 0; i < a.Length; i++) if (Diff(a[i], bare[i]) > 30) { mask[i] = true; covered++; }
                        if (covered < 50) { hueRows.Add($"{name} not seen"); fails.Add($"hue {name}: the decal covers {covered} px of its own view"); continue; }
                        var lab = MeanLab(played, mask);
                        var hue = DecalSetup.Hue(lab);
                        var chroma = new Vector2(lab.y, lab.z).magnitude;
                        hueRows.Add($"{name} hue {hue:0.0} chroma {chroma:0.000} L {lab.x:0.000}");
                        var floor = DecalSetup.ChromaFloor(lab.x);
                        if (!DecalSetup.InRed(hue) || chroma < floor)
                            fails.Add($"hue {name}: on screen hue {hue:0.0} (red band {DecalSetup.RedLow:0} to {DecalSetup.RedHigh:0}), chroma {chroma:0.000} (at least {floor:0.000} at L {lab.x:0.000})");
                    }
                }
            }
            finally
            {
                main.enabled = true;
                UnityEngine.Object.DestroyImmediate(go);
            }
            row["unstable"] = unstableRows;
            if (hueRows.Count > 0) row["hue"] = hueRows;
            row["shots"] = $"Logs/decal-check/{stem}-*.png";
        }

        static bool IsBlood(Material m) => m != null && AssetDatabase.GetAssetPath(m).StartsWith(DecalSetup.Folder + "/", StringComparison.Ordinal);

        /// <summary>Pixels that change between A and B (near and far moved: nothing moves on screen) by more than
        /// ChangeLimit, or between A and C (0.5 mm closer) away from A's edges, and not between A and A2, in an area (5 of
        /// the 9 pixels round it unstable too).</summary>
        static bool[] Unstable(Color32[] a, Color32[] a2, Color32[] b, Color32[] c)
        {
            var o = new bool[a.Length];
            for (var y = 1; y < Height - 1; y++)
            for (var x = 1; x < Width - 1; x++)
            {
                var i = y * Width + x;
                if (Diff(a[i], a2[i]) > 8) continue;
                if (Diff(a[i], b[i]) > ChangeLimit) { o[i] = true; continue; }
                if (Diff(a[i], c[i]) <= ChangeLimit) continue;
                var edge = false;
                for (var dy = -1; dy <= 1 && !edge; dy++)
                for (var dx = -1; dx <= 1 && !edge; dx++)
                    edge = Diff(a[i], a[i + dy * Width + dx]) > ChangeLimit;
                o[i] = !edge;
            }
            // flicker covers an area; a line one or two pixels wide (where a wall meets the ground: the meeting line
            // moves by a pixel when depth precision changes) does not: keep pixels with 5 or more of 9 unstable
            var k = new bool[a.Length];
            for (var y = 1; y < Height - 1; y++)
            for (var x = 1; x < Width - 1; x++)
            {
                var i = y * Width + x;
                if (!o[i]) continue;
                var n = 0;
                for (var dy = -1; dy <= 1; dy++)
                for (var dx = -1; dx <= 1; dx++)
                    if (o[i + dy * Width + dx]) n++;
                k[i] = n >= 5;
            }
            return k;
        }

        static int Diff(Color32 p, Color32 q) => Math.Max(Math.Abs(p.r - q.r), Math.Max(Math.Abs(p.g - q.g), Math.Abs(p.b - q.b)));

        static Color32[] Overlay(Color32[] px, bool[] mask)
        {
            var o = new Color32[px.Length];
            for (var i = 0; i < px.Length; i++) o[i] = mask[i] ? new Color32(255, 0, 0, 255) : new Color32((byte)(px[i].r / 2), (byte)(px[i].g / 2), (byte)(px[i].b / 2), 255);
            return o;
        }

        // --- shared with DecalSetup -------------------------------------------------------------------------------------

        public static Color32[] Render(Camera cam, int w, int h)
        {
            var rt = new RenderTexture(w, h, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { antiAliasing = 1 };
            var active = RenderTexture.active;
            var before = cam.targetTexture;
            try
            {
                cam.targetTexture = rt;
                cam.Render();               // the first render after a scene opens or a renderer changes can be wrong (Shots.cs)
                cam.Render();
                RenderTexture.active = rt;
                var tex = new Texture2D(w, h, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, w, h), 0, 0);
                tex.Apply();
                var px = tex.GetPixels32();
                UnityEngine.Object.DestroyImmediate(tex);
                return px;
            }
            finally
            {
                cam.targetTexture = before;
                RenderTexture.active = active;
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
            }
        }

        public static void Png(Color32[] px, int w, int h, string file)
        {
            var tex = new Texture2D(w, h, TextureFormat.RGB24, false);
            tex.SetPixels32(px);
            File.WriteAllBytes(file, tex.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(tex);
        }

        /// <summary>Mean OKLab of the pixels in `mask`.</summary>
        public static Vector3 MeanLab(Color32[] px, bool[] mask)
        {
            var sum = Vector3.zero;
            var n = 0;
            for (var i = 0; i < px.Length; i++)
            {
                if (!mask[i]) continue;
                sum += RenderPack.OkLab(px[i]);
                n++;
            }
            return n > 0 ? sum / n : Vector3.zero;
        }

        /// <summary>Mean OKLab of `on` inside `rect` where it differs from `off` by more than `limit` (all of the rect when
        /// fewer than 50 pixels do).</summary>
        public static Vector3 MeanLab(Color32[] on, Color32[] off, int w, int h, RectInt rect, int limit)
        {
            var mask = new bool[on.Length];
            var all = new bool[on.Length];
            var n = 0;
            for (var y = Mathf.Max(0, rect.yMin); y < Mathf.Min(h, rect.yMax); y++)
            for (var x = Mathf.Max(0, rect.xMin); x < Mathf.Min(w, rect.xMax); x++)
            {
                var i = y * w + x;
                all[i] = true;
                if (Diff(on[i], off[i]) > limit) { mask[i] = true; n++; }
            }
            return MeanLab(on, n >= 50 ? mask : all);
        }

        public static IEnumerable<T> Components<T>(Scene scene) where T : Component =>
            scene.GetRootGameObjects().SelectMany(g => g.GetComponentsInChildren<T>(true));
    }
}
