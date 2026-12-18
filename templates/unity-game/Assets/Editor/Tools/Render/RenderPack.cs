// The render pack's material hook: Docs/RenderPack.json (written by <forge>/tools/art-style.py use) read once, and
// every opaque URP Lit material brought to the game's art-style family (docs/art-styles/render-packs.md).
//   RenderPack.Apply(material)        one material: forge-models (ModelImport) and forge-characters (CharacterImport)
//                                     call it on every material they make, after setting its own colours and maps
//   RenderPack.Apply(material, kind)  the same with the material's kind from its sidecar ("unique", "tiling",
//                                     "palette", "trim"); without it, the kind is read from the M_<name>.material.json
//                                     next to the material, else the material's "ForgeKind" tag
//   RenderPack.ApplyAll()             every URP Lit / Simple Lit / Forge Style Lit / Forge TreeWind material under Assets/
// This file has no URP dependency (it lives in the base EditorTools assembly, which every editor assembly references),
// so a call compiles in any game. No Docs/RenderPack.json: nothing changes. The swap is in place: URP Lit's property
// names (_BaseMap, _BaseColor, _BumpMap, the mask map, emission) mean the same in Forge/Style Lit, so textures and
// colours stay. Forge/TreeWind keeps its shader (its wind) and takes the same style values (_Styled on).
// Idempotent: the colour the material had before the first Apply is kept (_ForgeSourceColor) and every Apply works
// from it, so running it again, or for another pack, gives the same result as running it once. The render queue is
// kept (an alpha-clipped material stays in AlphaTest, 2450). Transparent materials keep their shader.
// With a pack's "texture": 0 the base map is dropped but its look is not: _BaseColor becomes the map's mean colour
// (times the source colour, snapped to the palette when the pack snaps), so a kit material (white base colour, the
// colour in its map) keeps its colour. Palette atlases ("palette" kind: many colours in one map) keep their map.
// RenderPackSetup.Apply (Urp/) sets the pipeline, renderer, Volume and lighting.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

namespace __PROJECT__.EditorTools.Render
{
    public static class RenderPack
    {
        public const string JsonPath = "Docs/RenderPack.json";
        public const string ForgeShader = "Forge/Style Lit";
        public const string UrpLit = "Universal Render Pipeline/Lit";
        public const string TreeShader = "Forge/TreeWind";
        public const string GeneratedFolder = "Assets/Art/Render/Generated";
        public const string SourceColor = "_ForgeSourceColor";
        public const string KindTag = "ForgeKind";
        static readonly string[] Swappable = { UrpLit, "Universal Render Pipeline/Simple Lit", ForgeShader };

        static Settings cached;
        static DateTime cachedStamp;

        /// <summary>Docs/RenderPack.json, or null when the game has no render pack.</summary>
        public static Settings Load()
        {
            var path = Path.Combine(ForgeLog.ProjectRoot, JsonPath);
            if (!File.Exists(path)) return null;
            var stamp = File.GetLastWriteTimeUtc(path);
            if (cached != null && stamp == cachedStamp) return cached;
            var s = JsonUtility.FromJson<Settings>(File.ReadAllText(path));
            if (s == null || s.surface == null || s.post == null || s.volume == null || s.lighting == null)
                throw new Exception($"{JsonPath} is not a render pack (run art-style.py use <id> <game> again)");
            cached = s;
            cachedStamp = stamp;
            return s;
        }

        /// <summary>One material to the pack's surface. True when it is now styled by the pack (false: no pack, or a
        /// material the pack leaves alone: transparent, sky, particles, UI, any shader that is not URP Lit-like).</summary>
        public static bool Apply(Material m) => Apply(m, Load(), null);

        /// <summary>As Apply(m), with the material's sidecar kind ("unique", "tiling", "palette", "trim").</summary>
        public static bool Apply(Material m, string kind) => Apply(m, Load(), kind);

        public static bool Apply(Material m, Settings s) => Apply(m, s, null);

        public static bool Apply(Material m, Settings s, string kind)
        {
            if (m == null || s == null || m.shader == null) return false;
            var tree = m.shader.name == TreeShader;
            if (!tree && !Swappable.Contains(m.shader.name)) return false;
            if (tree && s.surface.shader == "urp-lit") { Unstyle(m); return true; }
            if (m.HasProperty("_Surface") && m.GetFloat("_Surface") > 0.5f) return false;
            var u = s.surface;
            var queue = m.rawRenderQueue;
            var clip = (m.HasProperty("_AlphaClip") && m.GetFloat("_AlphaClip") > 0.5f) || m.IsKeywordEnabled("_ALPHATEST_ON");

            // the colour before any Apply: recorded once (alpha of the record 1), restored and worked from every time
            var source = SourceOf(m);

            if (u.shader == "urp-lit" && !tree)
            {
                var lit = Shader.Find(UrpLit);
                if (lit != null && m.shader != lit) m.shader = lit;
                SetBase(m, source);
                if (u.smoothness >= 0f) SetFloat(m, "_Smoothness", u.smoothness);
                if (u.normal_scale >= 0f) SetFloat(m, "_BumpScale", u.normal_scale);
                if (u.palette_snap > 0.5f && s.palette != null && s.palette.Length > 0) SetBase(m, Snap(source, s.palette));
                Restore(m, queue, clip);
                EditorUtility.SetDirty(m);
                return true;
            }

            if (!tree)
            {
                var forge = Shader.Find(ForgeShader);
                if (forge == null) throw new Exception($"no shader \"{ForgeShader}\": Assets/Art/Render/Shaders is missing (art-style.py pack <game>)");
                if (m.shader != forge) m.shader = forge;
            }
            m.SetVector(SourceColor, new Vector4(source.r, source.g, source.b, 1f + source.a));      // w = 1 + alpha: recorded

            // the base colour: the source, or with texture 0 the base map's mean colour times it; then the palette
            var baseColour = source;
            var useTexture = u.texture;
            if (u.texture < 0.5f)
            {
                kind = kind ?? KindOf(m);
                var mean = kind == "palette" ? (Color?)null : MeanColour(m.HasProperty("_BaseMap") ? m.GetTexture("_BaseMap") : null);
                if (kind == "palette") useTexture = 1f;              // an atlas of colours: the map is the colours
                else if (mean.HasValue) baseColour = new Color(mean.Value.r * source.r, mean.Value.g * source.g, mean.Value.b * source.b, source.a);
            }
            if (u.palette_snap > 0.5f && s.palette != null && s.palette.Length > 0)
                baseColour = Snap(baseColour, s.palette);
            SetBase(m, baseColour);

            if (u.smoothness >= 0f) SetFloat(m, "_Smoothness", u.smoothness);
            if (u.normal_scale >= 0f) SetFloat(m, "_BumpScale", u.normal_scale);
            m.SetFloat("_Styled", 1f);
            m.SetFloat("_UseTexture", useTexture);
            m.SetFloat("_Bands", u.bands);
            m.SetFloat("_BandSoft", u.band_soft);
            m.SetFloat("_BandNoise", u.band_noise);
            m.SetFloat("_Wrap", u.wrap);
            m.SetColor("_ShadowColor", Hex(u.shadow_color));
            m.SetFloat("_ShadowFloor", u.shadow_floor);
            m.SetFloat("_Ambient", u.ambient_mix);
            m.SetFloat("_Spec", u.spec);
            m.SetFloat("_SpecSize", u.spec_size);
            m.SetFloat("_Rim", u.rim);
            m.SetFloat("_RimWidth", u.rim_width);
            m.SetColor("_RimColor", Hex(u.rim_color));
            m.SetFloat("_RimHard", u.rim_hard);
            m.SetFloat("_Facet", tree ? 0f : u.facet);                  // leaf cards have no faces worth showing
            m.SetFloat("_Unlit", u.unlit);
            m.SetFloat("_TriTone", u.tri_tone);
            m.SetFloat("_Mono", u.mono);
            m.SetFloat("_Key", IsKey(source, u) ? 1f : 0f);
            m.SetFloat("_Snap", u.snap);
            m.SetFloat("_Affine", u.affine);
            m.SetFloat("_Noise", u.noise);
            m.SetFloat("_NoiseScale", u.noise_scale);
            m.SetFloat("_Sheen", u.sheen);
            m.SetFloat("_EdgeGlow", u.edge_glow);
            m.SetColor("_EdgeGlowColor", Hex(u.edge_glow_color).linear);         // an HDR property: takes linear values
            m.SetFloat("_EmissionBoost", u.emission_boost);
            if (u.point_filter) PointFilter(m);
            Restore(m, queue, clip);
            EditorUtility.SetDirty(m);
            return true;
        }

        /// <summary>A Forge/TreeWind material back to URP's PBR (no pack, or a urp-lit pack): _Styled off, the source
        /// colour back.</summary>
        public static void Unstyle(Material m)
        {
            if (m == null || m.shader == null || !m.HasProperty("_Styled")) return;
            SetBase(m, SourceOf(m));
            m.SetFloat("_Styled", 0f);
            m.SetFloat("_UseTexture", 1f);
            EditorUtility.SetDirty(m);
        }

        /// <summary>The material's colour before any Apply: the record when there is one, else its _BaseColor now.</summary>
        public static Color SourceOf(Material m)
        {
            if (m.HasProperty(SourceColor))
            {
                var v = m.GetVector(SourceColor);
                if (v.w >= 1f) return new Color(v.x, v.y, v.z, v.w - 1f);
            }
            return m.HasProperty("_BaseColor") ? m.GetColor("_BaseColor") : Color.white;
        }

        static void SetBase(Material m, Color c)
        {
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", c);
        }

        static Color Snap(Color c, string[] palette)
        {
            var p = Nearest(c, palette);
            return new Color(p.r, p.g, p.b, c.a);
        }

        /// <summary>The render queue and the alpha clip as they were: a shader swap resets the queue to the shader's
        /// (Geometry, 2000), and an alpha-clipped material belongs in AlphaTest (2450) for the depth prepass.</summary>
        static void Restore(Material m, int queue, bool clip)
        {
            if (clip)
            {
                if (m.HasProperty("_AlphaClip")) m.SetFloat("_AlphaClip", 1f);
                m.EnableKeyword("_ALPHATEST_ON");
                m.SetOverrideTag("RenderType", "TransparentCutout");
            }
            m.renderQueue = clip ? (queue >= 2450 && queue < 2500 ? queue : 2450) : queue;       // -1: the shader's own
        }

        /// <summary>The sidecar kind of a forge-models material: the "ForgeKind" tag, else M_<name>.material.json next
        /// to the material asset; null when neither says.</summary>
        public static string KindOf(Material m)
        {
            var tag = m.GetTag(KindTag, false, "");
            if (!string.IsNullOrEmpty(tag)) return tag;
            var path = AssetDatabase.GetAssetPath(m);
            if (string.IsNullOrEmpty(path)) return null;
            var side = Path.Combine(Path.GetDirectoryName(path) ?? "", Path.GetFileNameWithoutExtension(path) + ".material.json");
            if (!File.Exists(side)) return null;
            try { return JsonUtility.FromJson<KindOnly>(File.ReadAllText(side))?.kind; }
            catch (Exception) { return null; }
        }

        [Serializable] class KindOnly { public string kind; }

        static readonly Dictionary<string, (DateTime stamp, Color mean)> MeanCache = new Dictionary<string, (DateTime, Color)>();

        /// <summary>The mean colour of a base map (sRGB, alpha-weighted: cut-out texels do not count), from the image
        /// file (PNG or JPG; a texture need not be readable), else from a readable texture; null when neither works.</summary>
        public static Color? MeanColour(Texture tex)
        {
            if (tex == null) return null;
            var path = AssetDatabase.GetAssetPath(tex);
            Color32[] px = null;
            if (!string.IsNullOrEmpty(path) && File.Exists(path))
            {
                var stamp = File.GetLastWriteTimeUtc(path);
                if (MeanCache.TryGetValue(path, out var hit) && hit.stamp == stamp) return hit.mean;
                var ext = Path.GetExtension(path).ToLowerInvariant();
                if (ext == ".png" || ext == ".jpg" || ext == ".jpeg")
                {
                    var t = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                    if (t.LoadImage(File.ReadAllBytes(path))) px = t.GetPixels32();
                    UnityEngine.Object.DestroyImmediate(t);
                }
                if (px == null && tex is Texture2D t2 && t2.isReadable) px = t2.GetPixels32();
                if (px == null) return null;
                var mean = Mean(px);
                MeanCache[path] = (stamp, mean);
                return mean;
            }
            if (tex is Texture2D mem && mem.isReadable) return Mean(mem.GetPixels32());
            return null;
        }

        static Color Mean(Color32[] px)
        {
            double r = 0, g = 0, b = 0, w = 0;
            var step = Math.Max(1, px.Length / 65536);              // a 256x256 sample is plenty for a mean
            for (var i = 0; i < px.Length; i += step)
            {
                var a = px[i].a / 255.0;
                if (a < 0.5) continue;
                var c = new Color(px[i].r / 255f, px[i].g / 255f, px[i].b / 255f).linear;   // averaged as light, in linear
                r += c.r * a; g += c.g * a; b += c.b * a; w += a;
            }
            if (w <= 0) return Color.white;
            return new Color((float)(r / w), (float)(g / w), (float)(b / w)).gamma;
        }

        /// <summary>Every swappable material under Assets/ (not the pack's own generated folder). Returns how many
        /// are styled now.</summary>
        public static int ApplyAll()
        {
            var s = Load();
            if (s == null) return 0;
            var n = 0;
            foreach (var guid in AssetDatabase.FindAssets("t:Material", new[] { "Assets" }))
            {
                var path = AssetDatabase.GUIDToAssetPath(guid);
                if (path.StartsWith(GeneratedFolder + "/", StringComparison.Ordinal)) continue;
                var m = AssetDatabase.LoadAssetAtPath<Material>(path);
                if (Apply(m, s)) n++;
            }
            AssetDatabase.SaveAssets();
            return n;
        }

        /// <summary>A material whose base colour is one of the guide's key colours (selective-colour noir): it stays
        /// in colour while the rest goes grey.</summary>
        static bool IsKey(Color colour, Surface u)
        {
            if (u.key_colors == null || u.key_colors.Length == 0) return false;
            var c = OkLab(colour);
            return u.key_colors.Any(k => (OkLab(Hex(k)) - c).magnitude < 0.08f);
        }

        static void PointFilter(Material m)
        {
            var tex = m.HasProperty("_BaseMap") ? m.GetTexture("_BaseMap") : null;
            var path = tex != null ? AssetDatabase.GetAssetPath(tex) : null;
            if (string.IsNullOrEmpty(path) || !(AssetImporter.GetAtPath(path) is TextureImporter ti)) return;
            if (ti.filterMode == FilterMode.Point && !ti.mipmapEnabled) return;
            ti.filterMode = FilterMode.Point;
            ti.mipmapEnabled = false;
            ti.SaveAndReimport();
        }

        static void SetFloat(Material m, string name, float v) { if (m.HasProperty(name)) m.SetFloat(name, v); }

        // --- colour ---------------------------------------------------------------------------------------------------

        /// <summary>"#rrggbb" as a colour (sRGB, as the guides write them).</summary>
        public static Color Hex(string hex)
        {
            if (string.IsNullOrEmpty(hex) || !ColorUtility.TryParseHtmlString(hex, out var c))
                throw new Exception($"{JsonPath}: \"{hex}\" is not a colour (#rrggbb)");
            return c;
        }

        /// <summary>The palette colour nearest to c in OKLab.</summary>
        public static Color Nearest(Color c, string[] palette)
        {
            var lab = OkLab(c);
            var best = c;
            var bestD = float.MaxValue;
            foreach (var h in palette)
            {
                var p = Hex(h);
                var d = (OkLab(p) - lab).sqrMagnitude;
                if (d < bestD) { bestD = d; best = p; }
            }
            return best;
        }

        /// <summary>OKLab of an sRGB colour (Unity Color in gamma space, as colour pickers and hex give it).</summary>
        public static Vector3 OkLab(Color srgb)
        {
            var c = srgb.linear;
            float l = 0.4122214708f * c.r + 0.5363325363f * c.g + 0.0514459929f * c.b;
            float m = 0.2119034982f * c.r + 0.6806995451f * c.g + 0.1073969566f * c.b;
            float s = 0.0883024619f * c.r + 0.2817188376f * c.g + 0.6299787005f * c.b;
            l = Mathf.Pow(Mathf.Max(l, 0f), 1f / 3f); m = Mathf.Pow(Mathf.Max(m, 0f), 1f / 3f); s = Mathf.Pow(Mathf.Max(s, 0f), 1f / 3f);
            return new Vector3(0.2104542553f * l + 0.7936177850f * m - 0.0040720468f * s,
                               1.9779984951f * l - 2.4285922050f * m + 0.4505937099f * s,
                               0.0259040371f * l + 0.7827717662f * m - 0.8086757660f * s);
        }

        // --- Docs/RenderPack.json --------------------------------------------------------------------------------------

        [Serializable] public class Settings
        {
            public int schema;
            public string style, name, family;
            public string[] palette;
            public Surface surface;
            public Post post;
            public Volume volume;
            public Lighting lighting;
            public Gates gates;
        }

        [Serializable] public class Surface
        {
            public string shader = "forge";
            public float bands, band_soft = 0.02f, band_noise, wrap, shadow_floor = 0.2f, ambient_mix = 1f;
            public string shadow_color = "#ffffff";
            public float spec, spec_size = 0.3f, rim, rim_width = 0.3f, rim_hard;
            public string rim_color = "#ffffff";
            public float facet, unlit, tri_tone, mono;
            public string[] key_colors;
            public float snap, affine, noise, noise_scale = 8f, sheen, edge_glow, emission_boost = 1f, texture = 1f, palette_snap;
            public string edge_glow_color = "#00e5ff";
            public float smoothness = -1f, normal_scale = -1f;
            public bool point_filter;
        }

        [Serializable] public class Post
        {
            public bool enabled;
            public string stage = "after_post";
            public float pixel, outline, outline_depth = 1f, outline_normal = 1f, outline_fade, wobble, edges_only;
            public string outline_color = "#000000", outline_mode = "ink";
            public float posterise, threshold, threshold_level = 0.5f;
            public float halftone, halftone_pitch = 7f, halftone_angle = 45f;
            public string halftone_color = "#111111";
            public float hatch, hatch_pitch = 6f;
            public string hatch_color = "#1a1a1a";
            public float kuwahara, dots, dots_pitch = 8f, dots_stretch = 1f, dots_hue;
            public float strokes, stroke_pitch = 12f, stroke_length = 1.8f;
            public float paper, paper_scale = 1f, edge_darken;
            public string paper_color = "#f3ead7";
            public string palette = "off";
            public string[] palette_colors;
            public float dither, scanlines, glyphs, tilt_shift;
            public string glyph_color = "#33ff33";
        }

        [Serializable] public class Volume
        {
            public string tonemapping = "Neutral";
            public float exposure, contrast, saturation, hue_shift, temperature, tint;
            public string color_filter = "#ffffff", split_shadows = "#808080", split_highlights = "#808080";
            public float split_balance;
            public float bloom, bloom_threshold = 1f, bloom_scatter = 0.7f;
            public string bloom_tint = "#ffffff";
            public float vignette, vignette_smoothness = 0.4f;
            public string vignette_color = "#000000";
            public bool vignette_rounded;
            public float grain, chromatic, lens_distortion;
            public string dof = "off";
            public float dof_focus = 10f, dof_aperture = 5.6f, dof_focal = 50f;
            public float ssao;
            public bool hdr = true;
            public int msaa = 4;
            public string aa = "none", upscale = "auto";
            public float render_scale = 1f;
        }

        [Serializable] public class Lighting
        {
            public string sun_color = "#ffffff";
            public float sun_intensity = 1.2f, sun_pitch = 45f, sun_yaw = -35f, shadow_strength = 1f;
            // a directional light under the camera (a game's "Fill"): sun_intensity x fill, no shadows, so the side of
            // a character the camera sees is never the sun's dark side (issue #17)
            public float fill = 0.6f, fill_min = 0.9f;   // fill_min: a dim style's fill never drops below it
            public string shadows = "soft", ambient = "trilight";
            public string ambient_sky = "#a9b8cc", ambient_equator = "#9a978c", ambient_ground = "#4e463e";
            public float ambient_intensity = 1f;
            public float fog, fog_start = 10f, fog_end = 80f;
            public string fog_mode = "exp2", fog_color = "#b9c3c9";
            public string background = "sky", background_color = "#202020";
        }

        [Serializable] public class Gates
        {
            public float palette_max = -1f, palette_exact = -1f, outline_min = -1f, two_value = -1f, grey_max = -1f;
            public int pixel = -1, bands = -1;
            /// <summary>The family's look, measured against the same scene drawn plain (URP Lit, no style pass, the
            /// project's default Volume): flat, print, dots, painterly, noir, neon, grain, stylised, dof, tilt, differs.</summary>
            public string[] look;
            public int flat_levels = -1;
            public float print_pitch = -1f, grain_period = -1f, dots_pitch = -1f;
        }
    }
}
