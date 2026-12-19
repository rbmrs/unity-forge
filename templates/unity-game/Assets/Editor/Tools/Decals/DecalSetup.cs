// The game's blood and gore decals (forge-models, "Decals and gore"):
//   python3 Scripts/forge.py step --render --method __PROJECT__.EditorTools.Decals.DecalSetup.Apply
// Run it after RenderPackSetup.Apply, and again after every art-style change.
//   1. the renderer's Decal feature for the pack (RenderPackSetup.Decals: DBuffer on URP Lit, else Screen Space)
//   2. the colour: blood starts from the guide's palette red (else #6b0f0c) and is measured on screen through the
//      pack: a 1 m test decal on a floor in the palette's middle tone, under the pack's lighting (sun, ambient and the
//      camera fill a forge scene has), Volume and style pass, rendered at 960x540. Its mean on-screen OKLab hue must lie in the red band (RedLow to RedHigh degrees,
//      red is 29), its chroma at least MinChroma (ChromaFloor: less on a darker screen), its lightness at least MinLightness. When it does not, the albedo
//      is turned against the hue drift, saturated and lifted, and measured again (at most 8 renders); the step fails
//      when no albedo in sRGB gets there. A grade cannot turn the blood navy without this step failing.
//   3. the textures (DecalTextures, generated: CC0 by construction), baked with that colour, 512 px, into
//      Assets/Art/Decals/Textures/Blood_<kind>.png: sRGB, mipmaps with a transparent border mip, clamped, trilinear,
//      anisotropic 4
//   4. one material per kind (URP's Shader Graphs/Decal) with its own draw order (pool 0, smear 1, splat 2, spatter 3,
//      drip 4, gore 5) and no normal change, and the set (Assets/Art/Decals/Resources/ForgeDecals.asset) that
//      ForgeDecals.Place reads
// Output: one [forge] row (albedo, measured hue, chroma, lightness per render), Logs/decal-check/calibration.png.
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

namespace __PROJECT__.EditorTools.Decals
{
    public static class DecalSetup
    {
        public const string Folder = "Assets/Art/Decals";
        public const string TextureFolder = Folder + "/Textures";
        public const string MaterialFolder = Folder + "/Materials";
        public const string DecalShader = "Shader Graphs/Decal";
        public const float RedLow = 5f, RedHigh = 50f, RedTarget = 27f, MinChroma = 0.035f, MinLightness = 0.12f;
        public const int TexturePx = 512;
        const int CalW = 960, CalH = 540;

        /// <summary>Kind, default size (m), turn at random, draw order.</summary>
        public static readonly (string kind, float size, bool spin, int order)[] Kinds =
        {
            ("pool", 0.9f, true, 0), ("smear", 0.7f, false, 1), ("splat", 0.5f, true, 2),
            ("spatter", 0.6f, true, 3), ("drip", 0.5f, false, 4), ("gore", 0.45f, true, 5),
        };

        public static void Apply()
        {
            try
            {
                var ok = Make(out var row);
                ForgeLog.Row("decal.setup", RenderPackSetup.DecalSetPath, row, ok ? "ok" : "failed");
                if (!ok) EditorApplication.Exit(1);
            }
            catch (Exception e)
            {
                ForgeLog.Row("decal.setup", RenderPackSetup.DecalSetPath, new Dictionary<string, object> { ["error"] = e.Message }, "failed");
                EditorApplication.Exit(1);
            }
        }

        public static bool Make(out Dictionary<string, object> row)
        {
            row = new Dictionary<string, object>();
            var s = RenderPack.Load();
            var pipeline = GraphicsSettings.defaultRenderPipeline as UniversalRenderPipelineAsset
                ?? throw new Exception("the default render pipeline is not URP (Scripts/forge.py setup makes it)");
            if (!(pipeline.rendererDataList[0] is UniversalRendererData renderer)) throw new Exception("the URP asset has no Universal Renderer");
            var shader = Shader.Find(DecalShader) ?? throw new Exception($"no shader \"{DecalShader}\" (URP's decal graph)");
            var mobile = RenderPackSetup.IsMobile();
            RenderPackSetup.Decals(renderer, s, mobile, true);
            AssetDatabase.SaveAssets();
            row["technique"] = RenderPackSetup.DecalTechnique(s, mobile);
            row["style"] = s != null ? s.style : "none";

            var start = StartColour(s);
            Color albedo;
            var renders = new List<string>();
            var ok = SystemInfo.graphicsDeviceType == GraphicsDeviceType.Null
                ? Uncalibrated(start, out albedo, renders)
                : Calibrate(s, shader, start, out albedo, renders);
            row["start"] = "#" + ColorUtility.ToHtmlStringRGB(start);
            row["albedo"] = "#" + ColorUtility.ToHtmlStringRGB(albedo);
            row["renders"] = renders;
            row["kinds"] = Write(shader, albedo, s);
            row["calibration"] = "Logs/decal-check/calibration.png";
            return ok;
        }

        static bool Uncalibrated(Color start, out Color albedo, List<string> renders)
        {
            albedo = start;
            renders.Add("no graphics (run with --render): the colour is not measured");
            return false;
        }

        /// <summary>The guide's reddest palette colour when it is a red, else a dark arterial red.</summary>
        public static Color StartColour(RenderPack.Settings s)
        {
            var fallback = new Color(0x6b / 255f, 0x0f / 255f, 0x0c / 255f);
            if (s?.palette == null) return fallback;
            Color best = fallback;
            var bestC = 0f;
            foreach (var hex in s.palette)
            {
                var c = RenderPack.Hex(hex);
                var lab = RenderPack.OkLab(c);
                var h = Hue(lab);
                var ch = new Vector2(lab.y, lab.z).magnitude;
                if (h >= RedLow && h <= RedHigh && ch > 0.06f && lab.x < 0.6f && ch > bestC) { best = c; bestC = ch; }
            }
            return best;
        }

        // --- the colour, measured through the pack ---------------------------------------------------------------

        static bool Calibrate(RenderPack.Settings s, Shader shader, Color start, out Color albedo, List<string> renders)
        {
            albedo = start;
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var patch = new Texture2D(64, 64, TextureFormat.RGBA32, true) { wrapMode = TextureWrapMode.Clamp };
            var mat = new Material(shader);
            try
            {
                var floorColour = s?.palette != null && s.palette.Length > 0
                    ? s.palette.Select(RenderPack.Hex).OrderBy(c => RenderPack.OkLab(c).x).ElementAt(s.palette.Length / 2)
                    : new Color(0.45f, 0.42f, 0.38f);
                var floor = GameObject.CreatePrimitive(PrimitiveType.Plane);
                floor.transform.localScale = Vector3.one * 0.6f;
                var lit = new Material(Shader.Find("Universal Render Pipeline/Lit"));
                lit.SetColor("_BaseColor", floorColour);
                lit.SetFloat("_Smoothness", 0.3f);
                if (s != null) RenderPack.Apply(lit, s);
                floor.GetComponent<Renderer>().sharedMaterial = lit;
                var sun = new GameObject("Sun").AddComponent<Light>();
                sun.type = LightType.Directional;
                var camGo = new GameObject("Camera");
                var cam = camGo.AddComponent<Camera>();
                camGo.AddComponent<UniversalAdditionalCameraData>();
                camGo.transform.position = new Vector3(0f, 1.5f, -1.9f);
                camGo.transform.LookAt(Vector3.zero);
                cam.fieldOfView = 40f;
                cam.nearClipPlane = 0.1f;
                // the forge camera fill (a directional light under the camera: ApplyLighting gives it lighting.fill)
                var fill = new GameObject("Fill").AddComponent<Light>();
                fill.type = LightType.Directional;
                fill.transform.SetParent(camGo.transform, false);
                if (s != null) { RenderPackSetup.ApplyLighting(scene, s, true); RenderPackSetup.ApplyCamera(cam, s); }
                else cam.GetUniversalAdditionalCameraData().renderPostProcessing = true;
                var dGo = new GameObject("Decal");
                dGo.transform.SetPositionAndRotation(new Vector3(0f, 0.05f, 0f), Quaternion.LookRotation(Vector3.down, Vector3.forward));
                var dp = dGo.AddComponent<DecalProjector>();
                dp.size = new Vector3(1f, 1f, 0.2f);
                dp.pivot = new Vector3(0f, 0f, 0.1f);
                dp.material = mat;
                mat.SetTexture("Base_Map", patch);
                if (mat.HasProperty("Normal_Blend")) mat.SetFloat("Normal_Blend", 0f);

                dp.enabled = false;
                var off = DecalCheck.Render(cam, CalW, CalH);
                dp.enabled = true;
                var c = start;
                Color32[] on = null;
                for (var i = 0; i < 8; i++)
                {
                    Fill(patch, c);
                    on = DecalCheck.Render(cam, CalW, CalH);
                    var lab = DecalCheck.MeanLab(on, off, CalW, CalH, Centre(cam), 20);
                    var hue = Hue(lab);
                    var chroma = new Vector2(lab.y, lab.z).magnitude;
                    var pass = InRed(hue) && chroma >= ChromaFloor(lab.x) && lab.x >= MinLightness;
                    renders.Add($"#{ColorUtility.ToHtmlStringRGB(c)} -> hue {hue:0.0} chroma {chroma:0.000} L {lab.x:0.000}{(pass ? " pass" : "")}");
                    if (pass) { albedo = c; Save(on); return true; }
                    c = Adjust(c, hue, chroma, lab.x);
                }
                albedo = c;
                if (on != null) Save(on);
                return false;
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(patch);
                UnityEngine.Object.DestroyImmediate(mat);
            }
        }

        /// <summary>Screen pixels of the test decal's middle (a box half its size round the screen centre of the origin).</summary>
        static RectInt Centre(Camera cam)
        {
            var c = cam.WorldToViewportPoint(Vector3.zero);
            var e = cam.WorldToViewportPoint(new Vector3(0.25f, 0f, 0f));
            var hw = Mathf.Abs(e.x - c.x) * CalW;
            return new RectInt(Mathf.RoundToInt(c.x * CalW - hw), Mathf.RoundToInt(c.y * CalH - hw * 0.6f), Mathf.RoundToInt(2 * hw), Mathf.RoundToInt(1.2f * hw));
        }

        static void Fill(Texture2D t, Color c)
        {
            var px = new Color32[t.width * t.height];
            for (var y = 0; y < t.height; y++)
            for (var x = 0; x < t.width; x++)
            {
                var inside = x >= 2 && y >= 2 && x < t.width - 2 && y < t.height - 2;
                px[y * t.width + x] = new Color(c.r, c.g, c.b, inside ? 0.97f : 0f);
            }
            t.SetPixels32(px);
            t.Apply(true);
        }

        public static bool InRed(float hue) => hue >= RedLow && hue <= RedHigh;

        /// <summary>The chroma a red needs on screen at lightness L: MinChroma from L 0.18 up, less below it (a dark red
        /// cannot carry more chroma: sRGB red at L 0.1 reaches about 0.04), never under a third of MinChroma.</summary>
        public static float ChromaFloor(float L) => MinChroma * Mathf.Clamp(L / 0.18f, 0.35f, 1f);

        /// <summary>OKLab hue in degrees, -180..180 (red about 29, navy about -96 = 264).</summary>
        public static float Hue(Vector3 lab) => Mathf.Atan2(lab.z, lab.y) * Mathf.Rad2Deg;

        /// <summary>The next albedo: turned against the hue's drift, more chroma, more lightness where short.</summary>
        static Color Adjust(Color c, float hue, float chroma, float L)
        {
            var lab = RenderPack.OkLab(c);
            var h = Mathf.Atan2(lab.z, lab.y) * Mathf.Rad2Deg;
            var ch = new Vector2(lab.y, lab.z).magnitude;
            var l = lab.x;
            h -= Mathf.Clamp(Mathf.DeltaAngle(RedTarget, hue), -60f, 60f) * 0.8f;
            if (chroma < ChromaFloor(L) * 1.3f) ch *= 1.3f;
            if (L < MinLightness * 1.15f) l = Mathf.Min(l + 0.06f, 0.8f);
            return FromLch(l, ch, h);
        }

        /// <summary>sRGB from OKLCh, chroma cut until the colour fits in sRGB.</summary>
        public static Color FromLch(float L, float C, float hDeg)
        {
            for (var i = 0; i < 40; i++)
            {
                var a = C * Mathf.Cos(hDeg * Mathf.Deg2Rad);
                var b = C * Mathf.Sin(hDeg * Mathf.Deg2Rad);
                var lin = FromOkLab(L, a, b);
                if (lin.x >= -1e-4f && lin.y >= -1e-4f && lin.z >= -1e-4f && lin.x <= 1f && lin.y <= 1f && lin.z <= 1f)
                    return new Color(Mathf.Clamp01(lin.x), Mathf.Clamp01(lin.y), Mathf.Clamp01(lin.z)).gamma;
                C *= 0.93f;
            }
            return new Color(L, L, L).gamma;
        }

        static Vector3 FromOkLab(float L, float a, float b)
        {
            var l = L + 0.3963377774f * a + 0.2158037573f * b;
            var m = L - 0.1055613458f * a - 0.0638541728f * b;
            var s = L - 0.0894841775f * a - 1.2914855480f * b;
            l = l * l * l; m = m * m * m; s = s * s * s;
            return new Vector3(4.0767416621f * l - 3.3077115913f * m + 0.2309699292f * s,
                              -1.2684380046f * l + 2.6097574011f * m - 0.3413193965f * s,
                              -0.0041960863f * l - 0.7034186147f * m + 1.7076147010f * s);
        }

        static void Save(Color32[] px)
        {
            var dir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "decal-check");
            Directory.CreateDirectory(dir);
            DecalCheck.Png(px, CalW, CalH, Path.Combine(dir, "calibration.png"));
        }

        // --- textures, materials, the set ---------------------------------------------------------------------------

        static List<string> Write(Shader shader, Color albedo, RenderPack.Settings s)
        {
            Directory.CreateDirectory(Path.Combine(ForgeLog.ProjectRoot, TextureFolder));
            Directory.CreateDirectory(Path.Combine(ForgeLog.ProjectRoot, MaterialFolder));
            Directory.CreateDirectory(Path.Combine(ForgeLog.ProjectRoot, Folder, "Resources"));
            var done = new List<string>();
            var kinds = new List<ForgeDecalSet.Kind>();
            for (var i = 0; i < Kinds.Length; i++)
            {
                var (kind, size, spin, order) = Kinds[i];
                var texPath = $"{TextureFolder}/Blood_{kind}.png";
                var tex = new Texture2D(TexturePx, TexturePx, TextureFormat.RGBA32, false);
                tex.SetPixels32(DecalTextures.Make(kind, albedo, TexturePx, 1009 + 31 * i));
                File.WriteAllBytes(Path.Combine(ForgeLog.ProjectRoot, texPath), tex.EncodeToPNG());
                UnityEngine.Object.DestroyImmediate(tex);
                AssetDatabase.ImportAsset(texPath, ImportAssetOptions.ForceUpdate);
                Import(texPath);
                var matPath = $"{MaterialFolder}/M_Decal_Blood_{kind}.mat";
                var m = AssetDatabase.LoadAssetAtPath<Material>(matPath);
                if (m == null) { m = new Material(shader); AssetDatabase.CreateAsset(m, matPath); }
                m.shader = shader;
                m.SetTexture("Base_Map", AssetDatabase.LoadAssetAtPath<Texture2D>(texPath));
                if (m.HasProperty("Normal_Blend")) m.SetFloat("Normal_Blend", 0f);
                if (m.HasProperty("_DrawOrder")) m.SetFloat("_DrawOrder", order);
                if (m.HasProperty("_DecalAngleFadeSupported")) m.SetFloat("_DecalAngleFadeSupported", 1f);
                m.enableInstancing = true;
                EditorUtility.SetDirty(m);
                kinds.Add(new ForgeDecalSet.Kind { name = kind, material = m, size = size, spin = spin });
                done.Add($"{kind}:{order}");
            }
            var set = AssetDatabase.LoadAssetAtPath<ForgeDecalSet>(RenderPackSetup.DecalSetPath);
            if (set == null) { set = ScriptableObject.CreateInstance<ForgeDecalSet>(); AssetDatabase.CreateAsset(set, RenderPackSetup.DecalSetPath); }
            set.kinds = kinds.ToArray();
            set.albedo = albedo;
            set.style = s != null ? s.style : "";
            EditorUtility.SetDirty(set);
            AssetDatabase.SaveAssets();
            ForgeDecals.Set = set;
            return done;
        }

        /// <summary>A decal texture's import: sRGB, mipmaps with a border mip (the edge stays transparent at every
        /// level), clamped, trilinear, anisotropic 4, at most 512 px.</summary>
        public static void Import(string path)
        {
            var ti = (TextureImporter)AssetImporter.GetAtPath(path);
            ti.textureType = TextureImporterType.Default;
            ti.sRGBTexture = true;
            ti.alphaSource = TextureImporterAlphaSource.FromInput;
            ti.alphaIsTransparency = true;
            ti.mipmapEnabled = true;
            ti.borderMipmap = true;
            ti.mipmapFilter = TextureImporterMipFilter.KaiserFilter;
            ti.wrapMode = TextureWrapMode.Clamp;
            ti.filterMode = FilterMode.Trilinear;
            ti.anisoLevel = 4;
            ti.maxTextureSize = TexturePx;
            ti.textureCompression = TextureImporterCompression.CompressedHQ;
            ti.SaveAndReimport();
        }
    }
}
