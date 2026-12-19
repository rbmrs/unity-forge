// Applies the game's render pack (Docs/RenderPack.json, written by <forge>/tools/art-style.py use) to URP:
//   python3 Scripts/forge.py step --method __PROJECT__.EditorTools.Render.RenderPackSetup.Apply
//   1. the style pass: URP's own Full Screen Pass Renderer Feature ("Forge Style Pass") on the pipeline's renderer, with
//      Assets/Art/Render/Generated/ForgeStylePost.mat (Hidden/Forge/Style Post) holding the guide's values; depth and
//      normals are asked for only when lines are drawn; the feature is switched off when the pack has no style pass
//   2. URP's own Screen Space Ambient Occlusion feature ("Forge SSAO") when the pack asks for it
//   3. the Volume profile (Generated/RenderPackVolume.asset) as the pipeline asset's own profile, so every camera
//      with post-processing on gets it without a Volume in the scene (a scene's own global Volume still wins: see
//      "Scenes with their own Volume" in render-packs.md); HDR, MSAA, render scale, upscaling filter, and the
//      pipeline's soft shadows: on only when the pack's lighting asks for soft shadows
//   4. every URP Lit material under Assets/ swapped to the family's surface (RenderPack.ApplyAll)
//   5. URP's own Decal Renderer Feature ("Forge Decals"), once the game has decals (DecalSetup.Apply made
//      Assets/Art/Decals/Resources/ForgeDecals.asset, or the renderer already has a decal feature): DBuffer when the
//      pack's surface is URP Lit on a desktop (the decal goes into the surface data before lighting, so the surface's
//      own light, shadow and normal map shade it), Screen Space for the Forge style surface (it does not read the
//      DBuffer, so a DBuffer decal would not show on it) and on every phone (no depth-normals prepass, the cheap
//      path on tile GPUs); albedo and normal only, 60 m draw distance. A game without decals pays nothing.
//   6. the lighting preset (ambient, fog, sun colour, intensity and shadows; never the sun's direction) and the
//      cameras (post-processing on, anti-aliasing, background) in every enabled build scene, saved
// A phone game (Platform.json "platform": "mobile", forge-mobile) keeps its budgets whatever the pack says: MSAA 1,
// no soft shadows (hard instead), HDR only for a pack with Bloom, Bloom's high-quality filtering off, Bokeh depth of
// field drawn as Gaussian, no SSAO, and the style pass's Kuwahara on its 3x3 lattice.
// The renderer's rendering path (Forward, Forward+ or Deferred) is the game's choice and is left as it is: the pack
// draws the same in all three (RenderPackCheck renders all three).
// Safe to run again and for another pack: every value is set, nothing is added twice.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using UnityEngine.SceneManagement;
using Settings = __PROJECT__.EditorTools.Render.RenderPack.Settings;

namespace __PROJECT__.EditorTools.Render
{
    public static class RenderPackSetup
    {
        public const string PostShader = "Hidden/Forge/Style Post";
        public const string PostMaterialPath = RenderPack.GeneratedFolder + "/ForgeStylePost.mat";
        public const string VolumePath = RenderPack.GeneratedFolder + "/RenderPackVolume.asset";
        public const string FeatureName = "Forge Style Pass";
        public const string SsaoName = "Forge SSAO";
        public const string DecalName = "Forge Decals";
        public const string DecalSetPath = "Assets/Art/Decals/Resources/ForgeDecals.asset";

        public static void Apply()
        {
            try
            {
                var row = ApplyPack(true);
                ForgeLog.Row("render.pack", RenderPack.JsonPath, row);
            }
            catch (Exception e)
            {
                ForgeLog.Row("render.pack", RenderPack.JsonPath, new Dictionary<string, object> { ["error"] = e.Message }, status: "failed");
                EditorApplication.Exit(1);
            }
        }

        /// <summary>Everything but the log row; `scenes` false leaves the build scenes alone (the check uses its own).</summary>
        public static Dictionary<string, object> ApplyPack(bool scenes)
        {
            var s = RenderPack.Load() ?? throw new Exception($"no {RenderPack.JsonPath}: run art-style.py use <id> <game> first");
            var pipeline = GraphicsSettings.defaultRenderPipeline as UniversalRenderPipelineAsset
                ?? throw new Exception("the default render pipeline is not URP (Scripts/forge.py setup makes it)");
            if (pipeline.rendererDataList.Length == 0 || !(pipeline.rendererDataList[0] is UniversalRendererData renderer))
                throw new Exception("the URP asset has no Universal Renderer");
            Directory.CreateDirectory(RenderPack.GeneratedFolder);

            var mobile = IsMobile();
            var post = PostMaterial(s, mobile);
            var feature = StylePass(renderer, s, post);
            Ssao(renderer, mobile ? 0f : s.volume.ssao);
            var decals = Decals(renderer, s, mobile, false);
            var profile = VolumeProfileFor(s, mobile);
            UseProfile(pipeline, profile);
            PipelineSettings(pipeline, s, mobile);
            EditorUtility.SetDirty(renderer);
            EditorUtility.SetDirty(pipeline);
            AssetDatabase.SaveAssets();

            var materials = RenderPack.ApplyAll();
            var sceneCount = 0;
            if (scenes)
            {
                var paths = EditorBuildSettings.scenes.Where(x => x.enabled).Select(x => x.path).ToArray();
                foreach (var path in paths)
                {
                    var scene = EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
                    ApplyLighting(scene, s, false);
                    foreach (var cam in Components<Camera>(scene)) ApplyCamera(cam, s);
                    if (!EditorSceneManager.SaveScene(scene)) throw new Exception($"could not save {path}");
                    sceneCount++;
                }
            }
            return new Dictionary<string, object>
            {
                ["style"] = $"{s.style} {s.name}", ["family"] = s.family,
                ["style_pass"] = s.post.enabled ? $"{(s.post.stage == "before_post" ? "before" : "after")} post-processing" : "off",
                ["lines"] = s.post.enabled && (s.post.outline > 0 || s.post.edges_only > 0),
                ["volume"] = VolumePath, ["components"] = profile.components.Count,
                ["materials"] = materials, ["scenes"] = sceneCount, ["feature"] = feature.name,
                ["platform"] = mobile ? "mobile" : "desktop", ["rendering_path"] = renderer.renderingMode.ToString(),
                ["msaa"] = pipeline.msaaSampleCount, ["hdr"] = pipeline.supportsHDR,
                ["decals"] = decals == null ? "off" : DecalTechnique(s, mobile),
            };
        }

        // --- the style pass -------------------------------------------------------------------------------------------

        /// <summary>A phone game: Platform.json at the repo root says "platform": "mobile" (forge.py new-game --platform mobile).</summary>
        public static bool IsMobile()
        {
            var path = Path.Combine(ForgeLog.ProjectRoot, "Platform.json");
            if (!File.Exists(path)) return false;
            var p = JsonUtility.FromJson<PlatformFile>(File.ReadAllText(path));
            return p != null && p.platform == "mobile";
        }

        [Serializable] class PlatformFile { public string platform; }

        public static Material PostMaterial(Settings s) => PostMaterial(s, IsMobile());

        public static Material PostMaterial(Settings s, bool mobile)
        {
            var shader = Shader.Find(PostShader) ?? throw new Exception($"no shader \"{PostShader}\": Assets/Art/Render/Shaders is missing");
            var m = AssetDatabase.LoadAssetAtPath<Material>(PostMaterialPath);
            if (m == null)
            {
                m = new Material(shader) { name = "ForgeStylePost" };
                AssetDatabase.CreateAsset(m, PostMaterialPath);
            }
            else if (m.shader != shader) m.shader = shader;

            var p = s.post;
            var on = p.enabled;
            m.SetFloat("_Pixel", on ? p.pixel : 0f);
            m.SetFloat("_TiltShift", on ? p.tilt_shift : 0f);
            m.SetFloat("_Kuwahara", on ? Mathf.Min(p.kuwahara, 8f) : 0f);
            m.SetFloat("_KuwaharaLattice", mobile ? 3f : 5f);
            m.SetFloat("_Strokes", on ? p.strokes : 0f);
            m.SetFloat("_StrokePitch", p.stroke_pitch);
            m.SetFloat("_StrokeLength", Mathf.Clamp(p.stroke_length, 1f, 1.8f));
            m.SetFloat("_Dots", on ? p.dots : 0f);
            m.SetFloat("_DotsPitch", p.dots_pitch);
            m.SetFloat("_DotsStretch", p.dots_stretch);
            m.SetFloat("_DotsHue", p.dots_hue);
            m.SetFloat("_Posterise", on ? p.posterise : 0f);
            m.SetFloat("_Threshold", on ? p.threshold : 0f);
            m.SetFloat("_ThresholdLevel", p.threshold_level);
            var keys = s.surface.key_colors ?? new string[0];
            m.SetFloat("_KeyCount", Mathf.Min(keys.Length, 4));
            for (var i = 0; i < 4; i++)
            {
                var key = i < keys.Length ? RenderPack.Hex(keys[i]) : Color.black;
                m.SetColor("_Key" + i, key);
                m.SetVector("_KeyLab" + i, LabOfLinear(key));
            }
            m.SetFloat("_Halftone", on ? p.halftone : 0f);
            m.SetFloat("_HalftonePitch", p.halftone_pitch);
            m.SetFloat("_HalftoneAngle", p.halftone_angle);
            m.SetColor("_HalftoneColor", RenderPack.Hex(p.halftone_color));
            m.SetFloat("_Hatch", on ? p.hatch : 0f);
            m.SetFloat("_HatchPitch", p.hatch_pitch);
            m.SetColor("_HatchColor", RenderPack.Hex(p.hatch_color));
            m.SetFloat("_Outline", on ? p.outline : 0f);
            m.SetColor("_OutlineColor", RenderPack.Hex(p.outline_color));
            m.SetFloat("_OutlineDepth", p.outline_depth);
            m.SetFloat("_OutlineNormal", p.outline_normal);
            m.SetFloat("_OutlineFade", p.outline_fade);
            m.SetFloat("_OutlineInvert", p.outline_mode == "invert" ? 1f : 0f);
            m.SetFloat("_Wobble", on ? p.wobble : 0f);
            m.SetFloat("_EdgesOnly", on ? p.edges_only : 0f);
            m.SetFloat("_EdgeDarken", on ? p.edge_darken : 0f);
            m.SetFloat("_Paper", on ? p.paper : 0f);
            m.SetColor("_PaperColor", RenderPack.Hex(p.paper_color));
            m.SetFloat("_PaperScale", p.paper_scale);
            var palette = PaletteOf(s);
            var mode = !on || palette.Length == 0 ? 0f : p.palette == "nearest" ? 1f : p.palette == "ramp" ? 2f : 0f;
            m.SetFloat("_PaletteMode", mode);
            if (mode > 1.5f) palette = palette.OrderBy(c => RenderPack.OkLab(c).x).ToArray();     // ramp: darkest first
            m.SetFloat("_PaletteCount", palette.Length);
            // the OKLab of every palette colour and the lightness range, so the pass converts one colour per pixel
            var lo = 1f;
            var hi = 0f;
            for (var i = 0; i < 16; i++)
            {
                var c = i < palette.Length ? palette[i] : Color.black;
                m.SetColor("_P" + i, c);
                var lab = LabOfLinear(c);
                m.SetVector("_L" + i, lab);
                if (i < palette.Length) { lo = Mathf.Min(lo, lab.x); hi = Mathf.Max(hi, lab.x); }
            }
            m.SetVector("_PaletteLoHi", new Vector4(palette.Length > 0 ? lo : 0f, palette.Length > 0 ? hi : 1f, 0f, 0f));
            m.SetFloat("_Dither", on ? p.dither : 0f);
            m.SetFloat("_Glyphs", on ? p.glyphs : 0f);
            m.SetColor("_GlyphColor", RenderPack.Hex(p.glyph_color));
            m.SetFloat("_Scanlines", on ? p.scanlines : 0f);
            EditorUtility.SetDirty(m);
            return m;
        }

        /// <summary>OKLab of a colour as the pass sees it: the shader receives a Color property as linear values in a
        /// Linear-colour-space project, and converts the frame's linear colours; the same maths as RenderPack.OkLab.</summary>
        static Vector4 LabOfLinear(Color srgb)
        {
            var lab = RenderPack.OkLab(srgb);
            return new Vector4(lab.x, lab.y, lab.z, 0f);
        }

        /// <summary>The colours the palette snap uses: the pack's own list, else the guide's palette (16 at most).</summary>
        public static Color[] PaletteOf(Settings s)
        {
            var hex = s.post.palette_colors != null && s.post.palette_colors.Length > 0 ? s.post.palette_colors : s.palette ?? new string[0];
            return hex.Take(16).Select(RenderPack.Hex).ToArray();
        }

        static FullScreenPassRendererFeature StylePass(UniversalRendererData renderer, Settings s, Material post)
        {
            var f = renderer.rendererFeatures.OfType<FullScreenPassRendererFeature>().FirstOrDefault(x => x.name == FeatureName)
                    ?? AddFeature<FullScreenPassRendererFeature>(renderer, FeatureName);
            f.passMaterial = post;
            f.passIndex = 0;
            f.fetchColorBuffer = true;
            f.bindDepthStencilAttachment = false;
            f.injectionPoint = s.post.stage == "before_post"
                ? FullScreenPassRendererFeature.InjectionPoint.BeforeRenderingPostProcessing
                : FullScreenPassRendererFeature.InjectionPoint.AfterRenderingPostProcessing;
            var lines = s.post.enabled && (s.post.outline > 0 || s.post.edges_only > 0);
            var marks = s.post.enabled && (s.post.halftone > 0 || s.post.hatch > 0);         // kept off the sky by depth
            f.requirements = lines ? ScriptableRenderPassInput.Depth | ScriptableRenderPassInput.Normal
                : marks ? ScriptableRenderPassInput.Depth : ScriptableRenderPassInput.None;
            f.SetActive(s.post.enabled);
            EditorUtility.SetDirty(f);
            return f;
        }

        static void Ssao(UniversalRendererData renderer, float intensity)
        {
            var f = renderer.rendererFeatures.OfType<ScreenSpaceAmbientOcclusion>().FirstOrDefault(x => x.name == SsaoName);
            if (f == null && intensity <= 0f) return;
            if (f == null) f = AddFeature<ScreenSpaceAmbientOcclusion>(renderer, SsaoName);
            var so = new SerializedObject(f);
            var settings = so.FindProperty("m_Settings");
            if (settings != null && intensity > 0f)
            {
                settings.FindPropertyRelative("Intensity").floatValue = intensity;
                so.ApplyModifiedPropertiesWithoutUndo();
            }
            f.SetActive(intensity > 0f);
            EditorUtility.SetDirty(f);
        }

        /// <summary>The decal technique for the pack: "DBuffer" (URP Lit surface, desktop) or "ScreenSpace".</summary>
        public static string DecalTechnique(Settings s, bool mobile) =>
            !mobile && s != null && s.surface != null && s.surface.shader == "urp-lit" ? "DBuffer" : "ScreenSpace";

        /// <summary>The renderer's decal feature configured for the pack; added when `add` or when the game has a decal
        /// set, else left out (null). An existing decal feature of any name is the one configured: never two.</summary>
        public static DecalRendererFeature Decals(UniversalRendererData renderer, Settings s, bool mobile, bool add)
        {
            var f = renderer.rendererFeatures.OfType<DecalRendererFeature>().FirstOrDefault();
            if (f == null && !add && !File.Exists(Path.Combine(ForgeLog.ProjectRoot, DecalSetPath))) return null;
            if (f == null) f = AddFeature<DecalRendererFeature>(renderer, DecalName);
            var so = new SerializedObject(f);
            var settings = so.FindProperty("m_Settings");
            var dbuffer = DecalTechnique(s, mobile) == "DBuffer";
            settings.FindPropertyRelative("technique").intValue = dbuffer ? 1 : 2;               // DecalTechniqueOption
            settings.FindPropertyRelative("maxDrawDistance").floatValue = 60f;
            settings.FindPropertyRelative("dBufferSettings.surfaceData").intValue = 1;            // AlbedoNormal
            settings.FindPropertyRelative("screenSpaceSettings.normalBlend").intValue = mobile ? 0 : 1;   // Low, Medium
            so.ApplyModifiedPropertiesWithoutUndo();
            f.SetActive(true);
            EditorUtility.SetDirty(f);
            EditorUtility.SetDirty(renderer);
            return f;
        }

        /// <summary>A renderer feature as a sub-asset of the renderer, in its list and its map, the way URP's own
        /// renderer inspector adds one (ScriptableRendererDataEditor.AddComponent).</summary>
        static T AddFeature<T>(ScriptableRendererData renderer, string name) where T : ScriptableRendererFeature
        {
            var f = ScriptableObject.CreateInstance<T>();
            f.name = name;
            f.hideFlags |= HideFlags.HideInHierarchy;
            AssetDatabase.AddObjectToAsset(f, renderer);
            AssetDatabase.TryGetGUIDAndLocalFileIdentifier(f, out _, out long localId);
            var so = new SerializedObject(renderer);
            var list = so.FindProperty("m_RendererFeatures");
            var map = so.FindProperty("m_RendererFeatureMap");
            list.arraySize++;
            list.GetArrayElementAtIndex(list.arraySize - 1).objectReferenceValue = f;
            map.arraySize++;
            map.GetArrayElementAtIndex(map.arraySize - 1).longValue = localId;
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(renderer);
            return f;
        }

        // --- Volume profile and pipeline ------------------------------------------------------------------------------

        /// <summary>The pipeline asset's own Volume profile, and URP's VolumeManager told at once: setting the asset's
        /// field alone (or changing its components) reaches the frame only when the pipeline is next created (a new
        /// editor session, a player), so an Apply and a check in one editor run would see the old profile.</summary>
        public static void UseProfile(UniversalRenderPipelineAsset pipeline, VolumeProfile profile)
        {
            pipeline.volumeProfile = profile;
            if (VolumeManager.instance.isInitialized)
            {
                VolumeManager.instance.SetQualityDefaultProfile(profile);
                if (profile != null) VolumeManager.instance.OnVolumeProfileChanged(profile);
            }
        }

        static VolumeProfile VolumeProfileFor(Settings s, bool mobile)
        {
            var profile = AssetDatabase.LoadAssetAtPath<VolumeProfile>(VolumePath);
            if (profile == null)
            {
                profile = ScriptableObject.CreateInstance<VolumeProfile>();
                AssetDatabase.CreateAsset(profile, VolumePath);
            }
            foreach (var c in profile.components.ToList())
            {
                profile.components.Remove(c);
                UnityEngine.Object.DestroyImmediate(c, true);
            }
            var v = s.volume;
            T Add<T>() where T : VolumeComponent
            {
                var c = ScriptableObject.CreateInstance<T>();
                c.name = typeof(T).Name;
                c.hideFlags = HideFlags.HideInInspector | HideFlags.HideInHierarchy;
                profile.components.Add(c);
                AssetDatabase.AddObjectToAsset(c, profile);
                return c;
            }

            // every effect is written, also when off, so nothing comes through from URP's default profile
            var tone = Add<Tonemapping>();
            tone.mode.Override(v.tonemapping == "ACES" ? TonemappingMode.ACES : v.tonemapping == "None" ? TonemappingMode.None : TonemappingMode.Neutral);
            var grade = Add<ColorAdjustments>();
            grade.postExposure.Override(v.exposure);
            grade.contrast.Override(v.contrast);
            grade.saturation.Override(v.saturation);
            grade.hueShift.Override(v.hue_shift);
            grade.colorFilter.Override(RenderPack.Hex(v.color_filter));
            var white = Add<WhiteBalance>();
            white.temperature.Override(v.temperature);
            white.tint.Override(v.tint);
            var split = Add<SplitToning>();
            split.shadows.Override(RenderPack.Hex(v.split_shadows));
            split.highlights.Override(RenderPack.Hex(v.split_highlights));
            split.balance.Override(v.split_balance);
            var bloom = Add<Bloom>();
            bloom.intensity.Override(v.bloom);
            bloom.threshold.Override(v.bloom_threshold);
            bloom.scatter.Override(v.bloom_scatter);
            bloom.tint.Override(RenderPack.Hex(v.bloom_tint));
            bloom.highQualityFiltering.Override(!mobile);
            var vignette = Add<Vignette>();
            vignette.intensity.Override(v.vignette);
            vignette.color.Override(RenderPack.Hex(v.vignette_color));
            vignette.smoothness.Override(Mathf.Clamp(v.vignette_smoothness, 0.01f, 1f));
            vignette.rounded.Override(v.vignette_rounded);
            var grain = Add<FilmGrain>();
            grain.type.Override(FilmGrainLookup.Medium2);
            grain.intensity.Override(Mathf.Clamp01(v.grain));
            var ca = Add<ChromaticAberration>();
            ca.intensity.Override(Mathf.Clamp01(v.chromatic));
            var lens = Add<LensDistortion>();
            lens.intensity.Override(Mathf.Clamp(v.lens_distortion, -1f, 1f));
            var dof = Add<DepthOfField>();
            // phones: Gaussian depth of field, never Bokeh (forge-mobile: no desktop post stacks)
            dof.mode.Override(v.dof == "bokeh" && !mobile ? DepthOfFieldMode.Bokeh : v.dof != "off" ? DepthOfFieldMode.Gaussian : DepthOfFieldMode.Off);
            dof.focusDistance.Override(Mathf.Max(v.dof_focus, 0.1f));
            dof.aperture.Override(Mathf.Clamp(v.dof_aperture, 1f, 32f));
            dof.focalLength.Override(Mathf.Clamp(v.dof_focal, 1f, 300f));
            dof.gaussianStart.Override(Mathf.Max(v.dof_focus, 0.1f));
            dof.gaussianEnd.Override(Mathf.Max(v.dof_focus * 3f, 1f));
            EditorUtility.SetDirty(profile);
            return profile;
        }

        static void PipelineSettings(UniversalRenderPipelineAsset pipeline, Settings s, bool mobile)
        {
            var v = s.volume;
            // phones (forge-mobile budgets): one sample, HDR only where Bloom needs the range
            pipeline.supportsHDR = mobile ? v.hdr && v.bloom > 0f : v.hdr;
            var msaa = mobile ? 1 : v.msaa >= 8 ? 8 : v.msaa >= 4 ? 4 : v.msaa >= 2 ? 2 : 1;
            pipeline.msaaSampleCount = msaa;
            pipeline.renderScale = Mathf.Clamp(v.render_scale, 0.1f, 2f);
            pipeline.upscalingFilter = v.upscale == "point" ? UpscalingFilterSelection.Point
                : v.upscale == "linear" ? UpscalingFilterSelection.Linear : UpscalingFilterSelection.Auto;
            // soft shadows have no public setter: on only for a pack whose lighting asks for soft shadows, never on a phone
            var so = new SerializedObject(pipeline);
            var soft = so.FindProperty("m_SoftShadowsSupported");
            if (soft != null) { soft.boolValue = !mobile && s.lighting.shadows == "soft"; so.ApplyModifiedPropertiesWithoutUndo(); }
            var current = QualitySettings.GetQualityLevel();
            for (var i = 0; i < QualitySettings.names.Length; i++)
            {
                QualitySettings.SetQualityLevel(i, false);
                if (QualitySettings.renderPipeline == pipeline || QualitySettings.renderPipeline == null)
                    QualitySettings.antiAliasing = msaa > 1 ? msaa : 0;
            }
            QualitySettings.SetQualityLevel(current, false);
        }

        // --- lighting and cameras -------------------------------------------------------------------------------------

        /// <summary>The lighting preset in `scene`: ambient, fog and every directional light's colour, intensity and
        /// shadows (a directional light under a camera is a fill: lighting.fill of the sun, no shadows). `direction` also turns the sun (the check scene only: a game's own scenes keep their sun angle).</summary>
        public static void ApplyLighting(Scene scene, Settings s, bool direction)
        {
            var mobile = IsMobile();
            var l = s.lighting;
            var k = Mathf.Max(l.ambient_intensity, 0f);
            RenderSettings.ambientMode = l.ambient == "flat" ? AmbientMode.Flat : l.ambient == "skybox" ? AmbientMode.Skybox : AmbientMode.Trilight;
            RenderSettings.ambientSkyColor = RenderPack.Hex(l.ambient_sky) * k;
            RenderSettings.ambientEquatorColor = RenderPack.Hex(l.ambient_equator) * k;
            RenderSettings.ambientGroundColor = RenderPack.Hex(l.ambient_ground) * k;
            RenderSettings.ambientLight = RenderPack.Hex(l.ambient_sky) * k;
            RenderSettings.ambientIntensity = k;
            var linear = l.fog_mode == "linear";
            RenderSettings.fog = linear ? l.fog_end > l.fog_start : l.fog > 0f;
            RenderSettings.fogMode = linear ? FogMode.Linear : FogMode.ExponentialSquared;
            RenderSettings.fogDensity = Mathf.Max(l.fog, 0f);
            RenderSettings.fogStartDistance = l.fog_start;
            RenderSettings.fogEndDistance = l.fog_end;
            RenderSettings.fogColor = RenderPack.Hex(l.fog_color);
            foreach (var light in Components<Light>(scene).Where(x => x.type == LightType.Directional))
            {
                if (light.GetComponentInParent<Camera>(true) != null)
                {
                    // a camera fill turns with the view: the sun's colour, a share of its intensity, no shadows
                    // half white: a strong sun tint (an orange dusk) would sink a dark outfit into the scene
                    light.color = Color.Lerp(RenderPack.Hex(l.sun_color), Color.white, 0.5f);
                    light.intensity = Mathf.Max(l.sun_intensity * l.fill, l.fill_min, 0f);
                    light.shadows = LightShadows.None;
                    continue;
                }
                light.color = RenderPack.Hex(l.sun_color);
                light.intensity = Mathf.Max(l.sun_intensity, 0f);
                light.shadows = l.shadows == "none" ? LightShadows.None : l.shadows == "hard" || mobile ? LightShadows.Hard : LightShadows.Soft;
                light.shadowStrength = Mathf.Clamp01(l.shadow_strength);
                if (direction) light.transform.rotation = Quaternion.Euler(l.sun_pitch, l.sun_yaw, 0f);
                if (RenderSettings.sun == null) RenderSettings.sun = light;
            }
        }

        public static void ApplyCamera(Camera cam, Settings s)
        {
            var data = cam.GetUniversalAdditionalCameraData();
            data.renderPostProcessing = true;
            data.antialiasing = s.volume.aa == "fxaa" ? AntialiasingMode.FastApproximateAntialiasing
                : s.volume.aa == "smaa" ? AntialiasingMode.SubpixelMorphologicalAntiAliasing
                : s.volume.aa == "taa" ? AntialiasingMode.TemporalAntiAliasing : AntialiasingMode.None;
            if (s.lighting.background == "color")
            {
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = RenderPack.Hex(s.lighting.background_color);
            }
            EditorUtility.SetDirty(cam);
            EditorUtility.SetDirty(data);
        }

        public static IEnumerable<T> Components<T>(Scene scene) where T : Component =>
            scene.GetRootGameObjects().SelectMany(g => g.GetComponentsInChildren<T>(true));
    }
}
