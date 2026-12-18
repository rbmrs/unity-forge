// The Unity side of forge-models: turns what tools/models.py wrote under Assets/Art/Models/<Kit>/ into game assets.
//   python3 Scripts/forge.py step --method __PROJECT__.EditorTools.Models.ModelImport.Run
// (models.py get / build / restyle / import run it for you.) Safe to run again: it rebuilds every material and
// prefab from the sidecars, keeping their GUIDs, so scenes keep their references.
//   M_*.material.json  -> M_*.mat: the sidecar's shader (URP Lit by default) with the PNG set and its keywords.
//                         Mask map = R metallic, G occlusion, A smoothness, in both the metallic and the occlusion slot.
//   Sky_*.material.json -> Sky_*.mat with the sidecar's sky shader: Skybox/Cubemap (default) from the HDRI's cubemap,
//                         or Skybox/Panoramic from the 2D image. Assigning it to RenderSettings.skybox is a scene step.
//   SM_*.model.json    -> the FBX's material slots remapped to those materials, and <Name>.prefab: one renderer per
//                         LOD under a LOD Group (the sidecar's screen heights), colliders from the _col meshes
//                         (box, capsule, convex or mesh), static flags.
// Every asset logs one [forge] row; a size that differs from the sidecar, a missing texture or a material without
// its shader fails the run (exit 1).
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

namespace __PROJECT__.EditorTools.Models
{
    public static class ModelImport
    {
        const string LitShader = "Universal Render Pipeline/Lit";

        public static void Run()
        {
            if (!Directory.Exists(ModelSidecars.Root))
            {
                ForgeLog.Row("model.import", ModelSidecars.Root, new Dictionary<string, object> { ["skipped"] = "no such folder: get or build an asset first" });
                return;
            }
            AssetDatabase.Refresh();
            var failed = 0;
            var materialFiles = Directory.GetFiles(ModelSidecars.Root, "*.material.json", SearchOption.AllDirectories).Select(Unix).OrderBy(p => p).ToArray();
            var materials = new Dictionary<string, Material>();
            foreach (var path in materialFiles)
            {
                var mat = BuildMaterial(path, out var ok);
                if (mat != null) materials[mat.name] = mat;
                if (!ok) failed++;
            }
            AssetDatabase.SaveAssets();

            var modelFiles = Directory.GetFiles(ModelSidecars.Root, "*.model.json", SearchOption.AllDirectories).Select(Unix).OrderBy(p => p).ToArray();
            foreach (var path in modelFiles)
                if (!BuildModel(path, materials)) failed++;
            AssetDatabase.SaveAssets();
            AssetDatabase.Refresh();

            ForgeLog.Row("model.import", ModelSidecars.Root, new Dictionary<string, object>
            {
                ["materials"] = materialFiles.Length, ["models"] = modelFiles.Length, ["failed"] = failed,
            }, status: failed == 0 ? "ok" : "failed");
            if (failed > 0) EditorApplication.Exit(1);
        }

        // --- materials ----------------------------------------------------------------------------------------------

        static Material BuildMaterial(string sidecarPath, out bool ok)
        {
            ok = false;
            var side = ModelSidecars.Load<MaterialSidecar>(sidecarPath);
            var folder = Unix(Path.GetDirectoryName(sidecarPath));
            if (side == null || string.IsNullOrEmpty(side.name)) return null;
            var matPath = $"{folder}/{side.name}.mat";
            var sky = side.kind == "sky";
            var panoramic = sky && side.shader == "Skybox/Panoramic";
            var shaderName = sky ? (panoramic ? "Skybox/Panoramic" : "Skybox/Cubemap") : string.IsNullOrEmpty(side.shader) ? LitShader : side.shader;
            var shader = Shader.Find(shaderName);
            if (shader == null)
            {
                ForgeLog.Row("model.material", matPath, new Dictionary<string, object> { ["error"] = $"shader not found: {shaderName}" }, status: "failed");
                return null;
            }
            var mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
            if (mat == null)
            {
                mat = new Material(shader) { name = side.name };
                AssetDatabase.CreateAsset(mat, matPath);
            }
            else if (mat.shader != shader) mat.shader = shader;

            var missing = new List<string>();
            var styled = false;
            Texture Tex(string file)
            {
                if (string.IsNullOrEmpty(file)) return null;
                var tex = AssetDatabase.LoadAssetAtPath<Texture>($"{folder}/{file}");
                if (tex == null) missing.Add(file);
                return tex;
            }

            if (sky)
            {
                var image = Tex(side.base_map);
                if (panoramic)
                {
                    mat.SetTexture("_MainTex", image);
                    SetFloat(mat, "_Mapping", 1f);                           // latitude-longitude layout
                    SetFloat(mat, "_ImageType", 0f);                         // 360 degrees
                }
                else mat.SetTexture("_Tex", image);
                mat.SetFloat("_Exposure", side.exposure <= 0f ? 1f : side.exposure);
                mat.SetFloat("_Rotation", side.rotation);
            }
            else
            {
                var baseMap = Tex(side.base_map);
                var normal = Tex(side.normal_map);
                var mask = Tex(side.mask_map);
                var emission = Tex(side.emission_map);
                var tiling = side.tiling != null && side.tiling.Length == 2 ? new Vector2(side.tiling[0], side.tiling[1]) : Vector2.one;
                var tint = side.base_color != null && side.base_color.Length == 4
                    ? new Color(side.base_color[0], side.base_color[1], side.base_color[2], side.base_color[3]) : Color.white;

                Set(mat, "_BaseMap", baseMap, tiling);
                Set(mat, "_MainTex", baseMap, tiling);
                SetColor(mat, "_BaseColor", tint);
                SetColor(mat, "_Color", tint);
                SetFloat(mat, "_WorkflowMode", 1f);                     // metallic
                Set(mat, "_BumpMap", normal, tiling);
                SetFloat(mat, "_BumpScale", side.bump_scale);
                Keyword(mat, "_NORMALMAP", normal != null);
                Set(mat, "_MetallicGlossMap", mask, tiling);
                Keyword(mat, "_METALLICSPECGLOSSMAP", mask != null);
                SetFloat(mat, "_SmoothnessTextureChannel", 0f);          // the metallic map's alpha
                SetFloat(mat, "_Metallic", side.metallic);
                SetFloat(mat, "_Smoothness", mask != null ? 1f : side.smoothness);   // with a map this is its scale
                Set(mat, "_OcclusionMap", mask, tiling);
                SetFloat(mat, "_OcclusionStrength", side.occlusion);
                Keyword(mat, "_OCCLUSIONMAP", mask != null);
                Set(mat, "_EmissionMap", emission, tiling);
                var glow = emission != null;
                var e = side.emission_color != null && side.emission_color.Length >= 3
                    ? new Color(side.emission_color[0], side.emission_color[1], side.emission_color[2]) : Color.black;
                SetColor(mat, "_EmissionColor", glow ? e * Mathf.Max(side.emission_intensity, 0f) : Color.black);
                Keyword(mat, "_EMISSION", glow);
                mat.globalIlluminationFlags = glow ? MaterialGlobalIlluminationFlags.BakedEmissive : MaterialGlobalIlluminationFlags.EmissiveIsBlack;
                SetFloat(mat, "_AlphaClip", side.alpha_clip ? 1f : 0f);
                SetFloat(mat, "_Cutoff", side.cutoff);
                Keyword(mat, "_ALPHATEST_ON", side.alpha_clip);
                mat.renderQueue = side.alpha_clip ? (int)RenderQueue.AlphaTest : -1;
                SetFloat(mat, "_Cull", side.double_sided ? (float)CullMode.Off : (float)CullMode.Back);
                Transparent(mat, side.surface == "transparent");
                mat.doubleSidedGI = side.double_sided;
                mat.enableInstancing = true;

                // the style profile's override table: only properties the shader has
                for (var i = 0; side.float_names != null && i < side.float_names.Length && i < (side.float_values?.Length ?? 0); i++)
                    SetFloat(mat, side.float_names[i], side.float_values[i]);
                for (var i = 0; side.color_names != null && i < side.color_names.Length && i < (side.color_values?.Length ?? 0); i++)
                {
                    var v = side.color_values[i].Split(' ').Select(x => float.Parse(x, System.Globalization.CultureInfo.InvariantCulture)).ToArray();
                    if (v.Length >= 3) SetColor(mat, side.color_names[i], new Color(v[0], v[1], v[2], v.Length > 3 ? v[3] : 1f));
                }

                // the art style's render pack (docs/art-styles/render-packs.md, "Integration contract"); trees too
                if (!string.IsNullOrEmpty(side.kind)) mat.SetOverrideTag("ForgeKind", side.kind);
                if (side.surface != "transparent") styled = Render.RenderPack.Apply(mat, side.kind);
            }
            EditorUtility.SetDirty(mat);

            ok = missing.Count == 0;
            var p = new Dictionary<string, object> { ["shader"] = shaderName, ["kind"] = side.kind };
            if (!sky) p["maps"] = new[] { side.base_map, side.normal_map, side.mask_map, side.emission_map }.Where(x => !string.IsNullOrEmpty(x)).Count();
            if (!sky) p["styled"] = styled;
            if (!ok) p["error"] = "texture not imported: " + string.Join(", ", missing);
            ForgeLog.Row("model.material", matPath, p, status: ok ? "ok" : "failed");
            return mat;
        }

        /// <summary>URP Lit's transparent surface (glass): alpha blend, no depth write, the transparent queue.</summary>
        static void Transparent(Material m, bool on)
        {
            SetFloat(m, "_Surface", on ? 1f : 0f);
            SetFloat(m, "_Blend", 0f);
            SetFloat(m, "_SrcBlend", on ? (float)BlendMode.SrcAlpha : (float)BlendMode.One);
            SetFloat(m, "_DstBlend", on ? (float)BlendMode.OneMinusSrcAlpha : (float)BlendMode.Zero);
            SetFloat(m, "_SrcBlendAlpha", (float)BlendMode.One);
            SetFloat(m, "_DstBlendAlpha", on ? (float)BlendMode.OneMinusSrcAlpha : (float)BlendMode.Zero);
            SetFloat(m, "_ZWrite", on ? 0f : 1f);
            Keyword(m, "_SURFACE_TYPE_TRANSPARENT", on);
            m.SetOverrideTag("RenderType", on ? "Transparent" : "");
            if (on) m.renderQueue = (int)RenderQueue.Transparent;
            m.SetShaderPassEnabled("DepthOnly", !on);
            m.SetShaderPassEnabled("SHADOWCASTER", !on);
        }

        static void Set(Material m, string name, Texture t, Vector2 tiling)
        {
            if (!m.HasProperty(name)) return;
            m.SetTexture(name, t);
            m.SetTextureScale(name, tiling);
        }

        static void SetFloat(Material m, string name, float v) { if (m.HasProperty(name)) m.SetFloat(name, v); }
        static void SetColor(Material m, string name, Color c) { if (m.HasProperty(name)) m.SetColor(name, c); }
        static void Keyword(Material m, string name, bool on) { if (on) m.EnableKeyword(name); else m.DisableKeyword(name); }

        // --- models -------------------------------------------------------------------------------------------------

        static bool BuildModel(string sidecarPath, Dictionary<string, Material> materials)
        {
            var side = ModelSidecars.Load<ModelSidecar>(sidecarPath);
            var folder = Unix(Path.GetDirectoryName(sidecarPath));
            if (side == null || string.IsNullOrEmpty(side.fbx)) return false;
            var fbxPath = $"{folder}/{side.fbx}";
            var prefabPath = $"{folder}/{side.prefab}";
            var errors = new List<string>();
            var importer = AssetImporter.GetAtPath(fbxPath) as ModelImporter;
            if (importer == null)
            {
                ForgeLog.Row("model.import", fbxPath, new Dictionary<string, object> { ["error"] = "the FBX is not imported" }, status: "failed");
                return false;
            }

            // the FBX's material slots point at the kit's materials (by slot name), so the model asset itself is right
            var slots = (side.materials ?? new ModelSlot[0]).Select(s => s.slot).Concat(side.lod_materials ?? new string[0]).Distinct().ToArray();
            var map = importer.GetExternalObjectMap();
            var changed = false;
            foreach (var slot in slots)
            {
                if (!materials.TryGetValue("M_" + slot, out var mat)) { errors.Add($"no material M_{slot}"); continue; }
                var id = new AssetImporter.SourceAssetIdentifier(typeof(Material), slot);
                if (map.TryGetValue(id, out var now) && now == mat) continue;
                importer.AddRemap(id, mat);
                changed = true;
            }
            if (changed) importer.SaveAndReimport();

            var model = AssetDatabase.LoadAssetAtPath<GameObject>(fbxPath);
            if (model == null)
            {
                ForgeLog.Row("model.import", fbxPath, new Dictionary<string, object> { ["error"] = "no model in the FBX" }, status: "failed");
                return false;
            }
            if (!string.IsNullOrEmpty(side.assembly)) return ModelAssembly.Build(side, fbxPath, prefabPath, model, materials, slots, errors);
            var source = UnityEngine.Object.Instantiate(model);
            var root = new GameObject(side.name);
            try
            {
                var filters = source.GetComponentsInChildren<MeshFilter>(true);
                MeshFilter Find(string name) =>
                    filters.FirstOrDefault(f => f.sharedMesh != null && (f.sharedMesh.name == name || f.name == name))
                    ?? (filters.Length == 1 && side.lods.Length == 1 && (side.colliders == null || side.colliders.Length == 0) ? filters[0] : null);

                var flags = side.@static
                    ? StaticEditorFlags.ContributeGI | StaticEditorFlags.OccluderStatic | StaticEditorFlags.OccludeeStatic |
                      StaticEditorFlags.BatchingStatic | StaticEditorFlags.ReflectionProbeStatic
                    : 0;
                GameObjectUtility.SetStaticEditorFlags(root, flags);

                var lods = new List<LOD>();
                Bounds? size = null;
                var worstTransform = 0f;
                for (var i = 0; i < side.lods.Length; i++)
                {
                    var f = Find(side.lods[i].@object);
                    if (f == null) { errors.Add($"no mesh {side.lods[i].@object} in the FBX"); continue; }
                    worstTransform = Mathf.Max(worstTransform, Deviation(f.transform, source.transform));
                    var go = new GameObject($"LOD{i}");
                    go.transform.SetParent(root.transform, false);
                    go.AddComponent<MeshFilter>().sharedMesh = f.sharedMesh;
                    var r = go.AddComponent<MeshRenderer>();
                    r.sharedMaterials = f.GetComponent<MeshRenderer>().sharedMaterials;
                    r.receiveGI = i == 0 ? ReceiveGI.Lightmaps : ReceiveGI.LightProbes;
                    GameObjectUtility.SetStaticEditorFlags(go, flags);
                    foreach (var m in r.sharedMaterials)
                        if (m == null || m.shader == null || m.shader.name == "Hidden/InternalErrorShader" || !materials.ContainsValue(m))
                            errors.Add($"LOD{i} slot without a kit material ({(m == null ? "none" : m.name)})");
                    lods.Add(new LOD(Mathf.Clamp01(side.lods[i].screen), new Renderer[] { r }));
                    if (i == 0) size = f.sharedMesh.bounds;
                }
                if (lods.Count > 1 || side.@class == "tree")        // a terrain tree needs a LOD Group even with LOD0 only
                {
                    var group = root.AddComponent<LODGroup>();
                    group.SetLODs(lods.ToArray());
                    group.RecalculateBounds();
                }

                var colliders = 0;
                foreach (var c in side.colliders ?? new ModelCollider[0])
                {
                    var f = Find(c.@object);
                    if (f == null) { errors.Add($"no collider mesh {c.@object} in the FBX"); continue; }
                    worstTransform = Mathf.Max(worstTransform, Deviation(f.transform, source.transform));
                    var b = f.sharedMesh.bounds;
                    switch (c.type)
                    {
                        case "box":
                            var box = root.AddComponent<BoxCollider>();
                            box.center = b.center;
                            box.size = b.size;
                            break;
                        case "capsule":
                            var cap = root.AddComponent<CapsuleCollider>();
                            var axis = b.size.x >= b.size.y && b.size.x >= b.size.z ? 0 : b.size.y >= b.size.z ? 1 : 2;
                            cap.direction = axis;
                            cap.center = b.center;
                            cap.height = b.size[axis];
                            cap.radius = Mathf.Max(b.size[(axis + 1) % 3], b.size[(axis + 2) % 3]) * 0.5f;
                            break;
                        default:
                            var mc = root.AddComponent<MeshCollider>();
                            mc.sharedMesh = f.sharedMesh;
                            mc.convex = c.type == "convex";
                            break;
                    }
                    colliders++;
                }

                // what Unity read against what the exporter measured: 1 m is 1 m, nothing rotated or scaled
                var sizeText = "";
                if (size.HasValue && side.dims_m != null && side.dims_m.Length == 3)
                {
                    var s = size.Value.size;
                    var off = Mathf.Max(Mathf.Abs(s.x - side.dims_m[0]), Mathf.Abs(s.y - side.dims_m[2]), Mathf.Abs(s.z - side.dims_m[1]));
                    sizeText = $"{s.x:0.###}x{s.y:0.###}x{s.z:0.###}";
                    if (off > 0.002f) errors.Add($"size {sizeText} m in Unity, {side.dims_m[0]:0.###}x{side.dims_m[2]:0.###}x{side.dims_m[1]:0.###} expected");
                }
                if (worstTransform > 0.0001f) errors.Add($"a node in the FBX carries a transform ({worstTransform:0.####})");

                PrefabUtility.SaveAsPrefabAsset(root, prefabPath, out var saved);
                if (!saved) errors.Add("the prefab was not saved");
                var p = new Dictionary<string, object>
                {
                    ["class"] = side.@class, ["lods"] = lods.Count, ["tris"] = side.tris_lod0, ["colliders"] = colliders,
                    ["materials"] = slots, ["size_m"] = sizeText, ["static"] = side.@static,
                };
                if (errors.Count > 0) p["error"] = string.Join("; ", errors);
                ForgeLog.Row("model.prefab", prefabPath, p, status: errors.Count == 0 ? "ok" : "failed");
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(root);
                UnityEngine.Object.DestroyImmediate(source);
            }
            return errors.Count == 0;
        }

        /// <summary>How far a node is from "no transform" relative to the model's root: position, rotation, scale.</summary>
        static float Deviation(Transform t, Transform root)
        {
            if (t == root) return 0f;
            var p = root.InverseTransformPoint(t.position).magnitude;
            var r = Quaternion.Angle(root.rotation, t.rotation) / 180f;
            var s = (t.lossyScale - Vector3.one).magnitude;
            return Mathf.Max(p, r, s);
        }

        static string Unix(string path) => path.Replace('\\', '/');
    }
}
