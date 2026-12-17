// Checks for assets with moving parts that need the editor (forge-models):
//   python3 Scripts/forge.py step --method __PROJECT__.EditorTools.Models.PartsCheck.Sweep
//       every HingedPart placed in the game's scenes (the build list, else every scene under Assets/Scenes) is turned
//       through its range, so its farthest collider point moves at most 5 mm a step, and tested with
//       Physics.ComputePenetration against every other collider in the scene: a door that opens into a wall, a crate,
//       a fence. Gate M6 only sees the asset itself; this sees where it was put.
//   python3 Scripts/forge.py step --method __PROJECT__.EditorTools.Models.PartsCheck.Lod --render
//       every prefab under Assets/Art/Models whose LOD0 has parts the last level drops (interiors, glass) is rendered
//       near and far with only those parts switched on: they must draw pixels near and none far, and draw far when
//       LOD0 is forced (the control). Needs --render: without a graphics device nothing is drawn or culled.
// One [forge] row per hinge and per prefab; exit 1 when any fails.
using System.Collections.Generic;
using System.IO;
using System.Linq;
using __PROJECT__.Parts;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace __PROJECT__.EditorTools.Models
{
    public static class PartsCheck
    {
        public const float StepMetres = 0.005f;

        public static void Sweep()
        {
            var scenes = EditorBuildSettings.scenes.Where(s => s.enabled).Select(s => s.path).ToArray();
            if (scenes.Length == 0)
                scenes = AssetDatabase.FindAssets("t:Scene", new[] { "Assets/Scenes" }).Select(AssetDatabase.GUIDToAssetPath).OrderBy(p => p).ToArray();
            var failed = 0;
            var hinges = 0;
            foreach (var path in scenes)
            {
                EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
                foreach (var h in Object.FindObjectsByType<HingedPart>())
                {
                    hinges++;
                    var hit = SweepHinge(h, Object.FindObjectsByType<Collider>(), out var steps);
                    if (hit != null) failed++;
                    ForgeLog.Row("parts.sweep", $"{path}:{Path(h.transform)}", new Dictionary<string, object>
                    {
                        ["steps"] = steps, ["range"] = $"{h.closedAngle:0} to {h.openAngle:0} deg", ["hit"] = hit ?? "none",
                    }, hit == null ? "ok" : "failed");
                }
            }
            ForgeLog.Row("parts.sweep", "scenes", new Dictionary<string, object> { ["scenes"] = scenes.Length, ["hinges"] = hinges, ["failed"] = failed },
                         failed == 0 ? "ok" : "failed");
            EditorApplication.Exit(failed == 0 ? 0 : 1);
        }

        /// <summary>Turns a hinge through its range in steps of at most StepMetres at its farthest collider point and
        /// tests its colliders against `others` (its own asset's colliders and wheel colliders left out). Returns
        /// "&lt;collider&gt; into &lt;collider&gt; at N deg (d mm)" for the first overlap, or null. The pose is restored.</summary>
        public static string SweepHinge(HingedPart h, IEnumerable<Collider> others, out int steps)
        {
            steps = 0;
            var mine = h.GetComponentsInChildren<Collider>().Where(c => c.enabled && !c.isTrigger && !(c is WheelCollider)).ToArray();
            var root = h.transform.root;
            var rest = others.Where(c => c != null && c.enabled && !c.isTrigger && !(c is WheelCollider) && !(c is TerrainCollider)
                                         && !c.transform.IsChildOf(root)).ToArray();
            if (mine.Length == 0) return null;
            var reach = mine.Max(c => { var b = c.bounds; return (b.center - h.transform.position).magnitude + b.extents.magnitude; });
            var range = Mathf.Abs(h.openAngle - h.closedAngle);
            var n = Mathf.Max(2, Mathf.CeilToInt(range * Mathf.Deg2Rad * reach / StepMetres));
            var start = h.Openness;
            string hit = null;
            try
            {
                for (var i = 0; i <= n && hit == null; i++)
                {
                    // even steps in angle: the curve maps openness to angle, so step the openness that gives each angle
                    var want = Mathf.Lerp(h.closedAngle, h.openAngle, i / (float)n);
                    h.SetOpen(OpennessFor(h, want));
                    Physics.SyncTransforms();
                    steps++;
                    foreach (var a in mine)
                    foreach (var b in rest)
                    {
                        if (!a.bounds.Intersects(b.bounds)) continue;
                        if (Physics.ComputePenetration(a, a.transform.position, a.transform.rotation, b, b.transform.position, b.transform.rotation, out _, out var d) && d > 0.001f)
                        {
                            hit = $"{a.name} into {Path(b.transform)} at {h.Angle:0.0} deg ({d * 1000:0.0} mm)";
                            break;
                        }
                    }
                }
            }
            finally
            {
                h.SetOpen(start);
                Physics.SyncTransforms();
            }
            return hit;
        }

        static float OpennessFor(HingedPart h, float angle)
        {
            float lo = 0f, hi = 1f;
            var up = h.openAngle >= h.closedAngle;
            for (var k = 0; k < 24; k++)
            {
                var mid = (lo + hi) * 0.5f;
                var a = Mathf.LerpUnclamped(h.closedAngle, h.openAngle, h.curve.Evaluate(mid));
                if (up ? a < angle : a > angle) lo = mid; else hi = mid;
            }
            return (lo + hi) * 0.5f;
        }

        public static void Lod()
        {
            var failed = 0;
            var checkedCount = 0;
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var sun = new GameObject("Sun").AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.transform.rotation = Quaternion.Euler(45f, 30f, 0f);
            var cam = new GameObject("LodCam").AddComponent<Camera>();
            cam.fieldOfView = 50f;
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = Color.black;
            cam.farClipPlane = 2000f;
            var rt = new RenderTexture(512, 512, 24);
            cam.targetTexture = rt;
            foreach (var path in AssetDatabase.FindAssets("t:Prefab", new[] { ModelSidecars.Root }).Select(AssetDatabase.GUIDToAssetPath).OrderBy(p => p))
            {
                var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(path);
                var group0 = prefab.GetComponent<LODGroup>();
                if (group0 == null || group0.lodCount < 2) continue;
                var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
                var group = go.GetComponent<LODGroup>();
                var drop = Dropping(group);
                if (drop.Length == 0) { Object.DestroyImmediate(go); continue; }
                checkedCount++;
                foreach (var r in go.GetComponentsInChildren<Renderer>()) r.enabled = drop.Contains(r);
                var centre = go.transform.TransformPoint(group.localReferencePoint);
                var size = group.size;
                var lods = group.GetLODs();
                // near: twice LOD0's switch height on screen; far: half the last level's
                float At(float screen) => size * QualitySettings.lodBias / (2f * screen * Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad));
                var rows = new List<string>();
                var bad = false;
                foreach (var (label, d) in new[] { ("near", At(Mathf.Min(1f, lods[0].screenRelativeTransitionHeight * 2f))),
                                                   ("far", At(lods[lods.Length - 2].screenRelativeTransitionHeight * 0.5f)) })
                {
                    cam.transform.position = centre + new Vector3(0.3f, 0.35f, -1f).normalized * d;
                    cam.transform.LookAt(centre);
                    group.ForceLOD(0);
                    cam.Render();
                    var forced = Drawn(rt);
                    group.ForceLOD(-1);
                    cam.Render();
                    var px = Drawn(rt);
                    rows.Add($"{label} {d:0.0} m: {px} px ({forced} px with LOD0 forced)");
                    if (forced == 0 || (label == "near" ? px == 0 : px > 0)) bad = true;
                }
                if (bad) failed++;
                ForgeLog.Row("parts.lod", path, new Dictionary<string, object> { ["dropping"] = drop.Length, ["drawn"] = rows }, bad ? "failed" : "ok");
                Object.DestroyImmediate(go);
            }
            cam.targetTexture = null;
            Object.DestroyImmediate(rt);
            if (SystemInfo.graphicsDeviceType == UnityEngine.Rendering.GraphicsDeviceType.Null)
            {
                ForgeLog.Row("parts.lod", "-", new Dictionary<string, object> { ["error"] = "no graphics device: run with --render" }, "failed");
                failed++;
            }
            ForgeLog.Row("parts.lod", ModelSidecars.Root, new Dictionary<string, object> { ["prefabs"] = checkedCount, ["failed"] = failed }, failed == 0 ? "ok" : "failed");
            EditorApplication.Exit(failed == 0 ? 0 : 1);
        }

        /// <summary>Renderers of LOD0 whose part (the mesh's parent) draws nothing in the last LOD: interiors, glass.</summary>
        public static Renderer[] Dropping(LODGroup group)
        {
            var lods = group.GetLODs();
            var last = new HashSet<Transform>(lods[lods.Length - 1].renderers.Where(r => r != null).Select(r => r.transform.parent));
            return lods[0].renderers.Where(r => r != null && r.transform.parent != group.transform && !last.Contains(r.transform.parent)).ToArray();
        }

        static int Drawn(RenderTexture rt)
        {
            var prev = RenderTexture.active;
            RenderTexture.active = rt;
            var tex = new Texture2D(rt.width, rt.height, TextureFormat.RGBA32, false);
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0);
            RenderTexture.active = prev;
            var n = tex.GetPixels32().Count(c => c.r + c.g + c.b > 12);
            Object.DestroyImmediate(tex);
            return n;
        }

        static string Path(Transform t) => t.parent == null ? t.name : Path(t.parent) + "/" + t.name;
    }
}
