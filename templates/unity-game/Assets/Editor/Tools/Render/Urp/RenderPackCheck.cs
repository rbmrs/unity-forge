// The render pack's gate: a fixed test scene rendered with the game's pack, and once more plain, and measured.
//   python3 Scripts/forge.py step --render --method __PROJECT__.EditorTools.Render.RenderPackCheck.Run
//   python3 Scripts/forge.py step --render --method __PROJECT__.EditorTools.Render.RenderPackCheck.ApplyAndRun
// (ApplyAndRun applies the pack first, RenderPackSetup.Apply without the build scenes, in the same editor run.)
// The scene, built in memory and never saved: a ground, a character-sized capsule (1.8 m), a box, a ball, a column, a
// crate, a kit cube (white base colour, its colour in a base map, as forge-models writes them), an alpha-clipped
// card (a leaf card), a Forge/TreeWind leaf card and a low kerb in the foreground, coloured from the guide's palette
// as URP Lit materials (the leaf: TreeWind) and passed through RenderPack.Apply,
// under the pack's lighting preset (sun direction included). Frames, at 1920x1080:
//   styled     the pack, drawn by the Forward, the Forward+ and the Deferred renderer (the renderer's own path is put
//              back afterwards); Forward is the frame measured, the other two must match it
//   plain      the same scene in plain URP Lit (the materials before Apply), no style pass, no SSAO, the project's
//              default Volume, render scale 1: a game without the pack. The look gates measure the difference.
//   unlined    the pack without its lines (for the outline gate);  ids  flat object ids
// Shader compilation is synchronous during the check, and every "Shader error in" message the renders log fails it,
// as does magenta (the error shader) on more than 0.2% of any frame.
// Gates (thresholds: docs/art-styles/render-packs.md, "gates"; which apply: Docs/RenderPack.json "gates", derived by
// art-style.py from the settings):
//   palette, exact, outline, pixel, bands, two_value, grey     the guide's colours, lines, grid, light levels, values
//   look: flat       inside forms: share of pixels flat in a 5x5 window, lightness levels per object (toon, ink, flat)
//         print      autocorrelation peak of the high-passed frame at the halftone or hatching pitch (ink)
//         dots       band-pass energy at the dab pitch against the plain frame (pointillist)
//         painterly  interior Laplacian variance and brush-scale structure against the plain frame
//         noir       share of pixels with luma under 0.1 or over 0.9
//         neon       mean luma under 0.2, 2% or more bright saturated pixels, a bloom halo round them
//         grain      band-pass energy at the grain's screen period against the plain frame (craft)
//         stylised   shadow hue moved toward shadow_color on the capsule and ball, and a rim band
//         dof, tilt  far ground or frame top and bottom blurred against the plain frame;  differs  mean OKLab change
//   material: an alpha-clipped material stays in AlphaTest (2450) with its clip; the TreeWind leaf takes the style
//   (_Styled); a second Apply changes nothing;
//   with texture 0 the kit cube keeps its map's colour (not white).
// Output: Logs/render-check/<style>-<family>.png (the styled Forward frame), -plain.png (half size), a .json of every
// number, and one [forge] row; exit 1 when a gate fails.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using Settings = __PROJECT__.EditorTools.Render.RenderPack.Settings;

namespace __PROJECT__.EditorTools.Render
{
    public static class RenderPackCheck
    {
        const int Width = 1920, Height = 1080, N = Width * Height;
        const string CheckFolder = RenderPack.GeneratedFolder + "/Check";
        static readonly RenderingMode[] Modes = { RenderingMode.Forward, RenderingMode.ForwardPlus, RenderingMode.Deferred };
        const int Ground = 1, Hero = 2, Box = 3, Ball = 4, Column = 5, Crate = 6, Kit = 7, Card = 8, Kerb = 9, Leaf = 10;

        public static void Run() => Check(false);

        public static void ApplyAndRun() => Check(true);

        static void Check(bool apply)
        {
            var ok = Evaluate(apply, out var result);
            ForgeLog.Row("render.check", result.TryGetValue("file", out var f) ? f.ToString() : RenderPack.JsonPath, result, status: ok ? "ok" : "failed");
            if (!ok) EditorApplication.Exit(1);
        }

        /// <summary>The whole check without the log row or the exit (a step that checks several packs in one editor run
        /// calls this): true when every gate passes; `result` holds the numbers, or "error".</summary>
        public static bool Evaluate(bool apply, out Dictionary<string, object> result)
        {
            Settings s = null;
            var shaderErrors = new List<string>();
            void Hook(string message, string stack, LogType type)
            {
                if (message.Contains("Shader error in")) lock (shaderErrors) shaderErrors.Add(message.Split('\n')[0]);
            }
            var async = ShaderUtil.allowAsyncCompilation;
            Application.logMessageReceivedThreaded += Hook;
            try
            {
                ShaderUtil.allowAsyncCompilation = false;      // every variant compiled before it draws: no placeholder frames
                if (apply) RenderPackSetup.ApplyPack(false);
                s = RenderPack.Load() ?? throw new Exception($"no {RenderPack.JsonPath}: run art-style.py use <id> <game> first");
                foreach (var name in new[] { RenderPack.ForgeShader, RenderPackSetup.PostShader, RenderPack.TreeShader })
                {
                    var shader = Shader.Find(name);
                    if (shader == null && name == RenderPack.TreeShader) continue;
                    if (shader == null) throw new Exception($"no shader {name}");
                    if (ShaderUtil.ShaderHasError(shader))
                        throw new Exception($"shader {name} has errors: " + string.Join(" | ", ShaderUtil.GetShaderMessages(shader)
                            .Where(m => m.severity == UnityEditor.Rendering.ShaderCompilerMessageSeverity.Error)
                            .Select(m => $"{m.message} ({m.file}:{m.line})").Distinct().Take(4)));
                }
                result = Measure(s, shaderErrors, out var failed);
                return failed.Count == 0;
            }
            catch (Exception e)
            {
                result = new Dictionary<string, object> { ["error"] = e.Message, ["style"] = s?.style ?? "-" };
                return false;
            }
            finally
            {
                Application.logMessageReceivedThreaded -= Hook;
                ShaderUtil.allowAsyncCompilation = async;
            }
        }

        // --- the scene -----------------------------------------------------------------------------------------------

        class Scene
        {
            public Camera cam;
            public readonly List<(GameObject go, Material styled, Material plain)> objects = new List<(GameObject, Material, Material)>();
            public Material kit, card, hero, leaf;
            public Texture cardMask;
        }

        static Dictionary<string, object> Measure(Settings s, List<string> shaderErrors, out List<string> failed)
        {
            LabCache.Clear();
            var sc = BuildScene(s);
            var pipeline = (UniversalRenderPipelineAsset)GraphicsSettings.defaultRenderPipeline;
            var renderer = (UniversalRendererData)pipeline.rendererDataList[0];
            var feature = renderer.rendererFeatures.FirstOrDefault(f => f != null && f.name == RenderPackSetup.FeatureName);
            var ssao = renderer.rendererFeatures.FirstOrDefault(f => f != null && f.name == RenderPackSetup.SsaoName);
            var postMat = AssetDatabase.LoadAssetAtPath<Material>(RenderPackSetup.PostMaterialPath);
            var lines = s.post.enabled && s.post.outline > 0 && postMat != null;

            // --- the frames -------------------------------------------------------------------------------------------
            var path = renderer.renderingMode;
            var modeFrames = new Dictionary<RenderingMode, Color32[]>();
            var drawnBy = new Dictionary<RenderingMode, string>();
            Color32[] unlined = null;
            try
            {
                foreach (var mode in Modes)
                {
                    renderer.renderingMode = mode;
                    modeFrames[mode] = Render(sc.cam, mode != RenderingMode.Deferred);
                    drawnBy[mode] = ActualPath(pipeline);
                }
                renderer.renderingMode = RenderingMode.Forward;
                if (lines)
                {
                    var width = postMat.GetFloat("_Outline");
                    postMat.SetFloat("_Outline", 0f);
                    try { unlined = Render(sc.cam, true); }
                    finally { postMat.SetFloat("_Outline", width); }
                }
            }
            finally { renderer.renderingMode = path; }
            var styled = modeFrames[RenderingMode.Forward];

            // plain: URP Lit as the materials were made, no style pass, no SSAO, the project's default Volume
            Color32[] plain;
            var profile = pipeline.volumeProfile;
            var scale = pipeline.renderScale;
            var featureOn = feature != null && feature.isActive;
            var ssaoOn = ssao != null && ssao.isActive;
            var empty = ScriptableObject.CreateInstance<VolumeProfile>();
            try
            {
                if (feature != null) feature.SetActive(false);
                if (ssao != null) ssao.SetActive(false);
                RenderPackSetup.UseProfile(pipeline, empty);
                pipeline.renderScale = 1f;
                foreach (var o in sc.objects) o.go.GetComponent<Renderer>().sharedMaterial = o.plain;
                plain = Render(sc.cam, true);
            }
            finally
            {
                if (feature != null) feature.SetActive(featureOn);
                if (ssao != null) ssao.SetActive(ssaoOn);
                RenderPackSetup.UseProfile(pipeline, profile);
                pipeline.renderScale = scale;
                foreach (var o in sc.objects) o.go.GetComponent<Renderer>().sharedMaterial = o.styled;
                UnityEngine.Object.DestroyImmediate(empty);
            }
            var id = Ids(sc, feature);

            // --- per-pixel values ---------------------------------------------------------------------------------------
            var lab = Labs(styled);
            var plainLab = Labs(plain);
            var L = lab.Select(p => p.x).ToArray();
            var plainL = plainLab.Select(p => p.x).ToArray();
            var luma = Luma(styled);
            var plainLuma = Luma(plain);
            var interior = Interior(id, 6);

            var g = s.gates ?? new RenderPack.Gates();
            var fails = new List<string>();
            failed = fails;
            var report = new List<string>();
            var numbers = new Dictionary<string, object>();
            void Gate(string name, bool on, bool ok, string text)
            {
                if (!on) return;
                report.Add($"{name} {text} {(ok ? "ok" : "FAIL")}");
                if (!ok) fails.Add(name);
            }
            void Num(string key, double v) => numbers[key] = Math.Round(v, 4);

            // --- the frame is drawn at all -------------------------------------------------------------------------------
            var palette = (s.palette ?? new string[0]).Select(RenderPack.Hex).ToList();
            var magentaInGuide = palette.Concat(RenderPackSetup.PaletteOf(s)).Concat(new[] { RenderPack.Hex(s.surface.edge_glow_color) })
                .Any(c => c.r > 0.55f && c.b > 0.55f && c.g < 0.25f && Mathf.Abs(c.r - c.b) < 0.2f);
            var magenta = Modes.Max(m => Magenta(modeFrames[m]));
            Num("magenta", magenta);
            Gate("magenta", !magentaInGuide, magenta <= 0.002f, $"{magenta:0.0000}<=0.002 of any path's frame");
            var errors = shaderErrors.Distinct().ToList();
            foreach (var shader in new[] { RenderPack.ForgeShader, RenderPackSetup.PostShader, RenderPack.TreeShader }.Select(Shader.Find).Where(x => x != null))
                errors.AddRange(ShaderUtil.GetShaderMessages(shader).Where(m => m.severity == UnityEditor.Rendering.ShaderCompilerMessageSeverity.Error)
                    .Select(m => $"Shader error in '{shader.name}': {m.message} ({m.platform})"));
            errors = errors.Distinct().ToList();
            numbers["shader_errors"] = errors.Count;
            var paths = string.Join(" ", Modes.Select(m => drawnBy[m]));
            numbers["paths"] = paths;
            Gate("paths", true, Modes.All(m => drawnBy[m] == m.ToString()), $"drawn by {paths}");
            Gate("shader_errors", true, errors.Count == 0, errors.Count == 0 ? "0" : $"{errors.Count}: {errors[0]}");
            foreach (var mode in new[] { RenderingMode.ForwardPlus, RenderingMode.Deferred })
            {
                var other = Labs(modeFrames[mode]);
                double sum = 0;
                var far = 0;
                for (var i = 0; i < N; i++)
                {
                    var d = (other[i] - lab[i]).magnitude;
                    sum += d;
                    if (d > 0.15f) far++;
                }
                var mean = sum / N;
                var share = far / (double)N;
                var key = mode == RenderingMode.ForwardPlus ? "forward_plus" : "deferred";
                Num(key + "_de", mean);
                Num(key + "_far", share);
                Gate(key, true, mean <= 0.02 && share <= 0.03, $"mean dE {mean:0.000}<=0.02, {share:0.000}<=0.03 far from Forward");
                Save(modeFrames[mode], s, "-" + key, 2);
            }

            // --- materials ----------------------------------------------------------------------------------------------
            var cardOk = sc.card.renderQueue == 2450 && sc.card.IsKeywordEnabled("_ALPHATEST_ON");
            if (sc.leaf != null)
            {
                var want = s.surface.shader == "forge" ? 1f : 0f;
                Gate("tree", true, Mathf.Approximately(sc.leaf.GetFloat("_Styled"), want) && sc.leaf.renderQueue == 2450,
                    $"Forge/TreeWind leaf: _Styled {sc.leaf.GetFloat("_Styled")} for {want}, queue {sc.leaf.renderQueue}");
            }
            Gate("alpha_clip", true, cardOk, $"card queue {sc.card.renderQueue}, clip {sc.card.IsKeywordEnabled("_ALPHATEST_ON")}");
            var before = sc.hero.GetColor("_BaseColor");
            var kitBefore = sc.kit.GetColor("_BaseColor");
            RenderPack.Apply(sc.hero, s);
            RenderPack.Apply(sc.kit, s);
            var again = (sc.hero.GetColor("_BaseColor") - before).maxColorComponent + (sc.kit.GetColor("_BaseColor") - kitBefore).maxColorComponent;
            Gate("idempotent", true, Mathf.Abs(again) < 1e-4f, $"second Apply moved the base colour by {again:0.0000}");
            if (s.surface.shader == "forge" && s.surface.texture < 0.5f)
            {
                // texture 0: the kit cube (white base colour, its colour in the map) takes the map's mean colour, snapped
                // when the pack snaps; never the white it was made with
                var mean = RenderPack.MeanColour(sc.kit.GetTexture("_BaseMap")) ?? Color.white;
                var expected = s.surface.palette_snap > 0.5f && palette.Count > 0 ? RenderPack.Nearest(mean, s.palette) : mean;
                var off = (RenderPack.OkLab(kitBefore) - RenderPack.OkLab(expected)).magnitude;
                Num("kit_colour_error", off);
                Gate("kit_colour", true, off < 0.02f, $"texture 0: the kit cube is {off:0.000}<0.02 from its map's mean colour");
            }

            // --- the guide's colours, lines, grid, levels, values ---------------------------------------------------------
            var guide = new List<Color>(palette.Count > 0 ? palette : new List<Color> { Color.grey, Color.white, Color.black });
            if (s.post.enabled && (s.post.outline > 0 || s.post.edges_only > 0)) guide.Add(RenderPack.Hex(s.post.outline_color));
            if (s.post.enabled && (s.post.paper > 0 || s.post.edges_only > 0 || s.post.hatch > 0)) guide.Add(RenderPack.Hex(s.post.paper_color));
            if (s.post.enabled && s.post.halftone > 0) guide.Add(RenderPack.Hex(s.post.halftone_color));
            if (s.post.enabled && s.post.hatch > 0) guide.Add(RenderPack.Hex(s.post.hatch_color));
            if (s.post.enabled && s.post.palette != "off") guide.AddRange(RenderPackSetup.PaletteOf(s));
            if (s.post.enabled && s.post.glyphs > 0) guide.Add(RenderPack.Hex(s.post.glyph_color));
            if (s.lighting.background == "color") guide.Add(RenderPack.Hex(s.lighting.background_color));
            var guideLab = guide.Select(RenderPack.OkLab).ToList();
            if (s.post.enabled && s.post.scanlines > 0)                      // a darkened row of a palette colour is that colour too
                guideLab.AddRange(guide.Select(c => RenderPack.OkLab((c.linear * (1f - s.post.scanlines)).gamma)));
            var nearest = new Dictionary<int, float>();
            double dsum = 0;
            var exact = 0;
            for (var i = 0; i < N; i++)
            {
                var key = (styled[i].r << 16) | (styled[i].g << 8) | styled[i].b;
                if (!nearest.TryGetValue(key, out var d)) { var p = lab[i]; d = guideLab.Min(q => (q - p).magnitude); nearest[key] = d; }
                dsum += d;
                if (d < 0.02f) exact++;
            }
            var paletteDistance = (float)(dsum / N * 100.0);
            var exactShare = exact / (float)N;
            var gp = g.pixel;
            var block = gp > 1 ? gp : s.post.enabled && s.post.pixel > 0 ? Mathf.Max(1, Mathf.RoundToInt(Height / s.post.pixel)) : 1;
            var pixelShare = BlockUniformity(styled, block, s.post.enabled && s.post.scanlines > 0, out var grid);
            var inside = 0f;
            var outline = lines ? OutlineShare(styled, unlined, id, s, out inside) : 0f;
            var bands = Bands(L, id, Hero);
            var keyLabs = (s.surface.key_colors ?? new string[0]).Select(k => RenderPack.OkLab(RenderPack.Hex(k))).ToArray();
            bool IsKey(Vector3 p) => keyLabs.Any(k => Chroma(p) > 0.06f && Vector2.Dot(new Vector2(p.y, p.z).normalized, new Vector2(k.y, k.z).normalized) > 0.85f);
            var twoValue = lab.Count(p => (Chroma(p) < 0.03f && (p.x < 0.12f || p.x > 0.95f)) || IsKey(p)) / (float)N;
            var nonKey = lab.Where(p => !IsKey(p)).ToArray();
            var grey = nonKey.Length == 0 ? 0f : nonKey.Average(p => Chroma(p)) * 100f;
            Gate("palette", g.palette_max >= 0, paletteDistance <= g.palette_max, $"{paletteDistance:0.0}<={g.palette_max:0.#}");
            Gate("exact", g.palette_exact >= 0, exactShare >= g.palette_exact, $"{exactShare:0.000}>={g.palette_exact:0.00}");
            Gate("outline", g.outline_min >= 0, outline - inside >= g.outline_min, $"{outline:0.00}-{inside:0.00}>={g.outline_min:0.00}");
            Gate("pixel", g.pixel > 0, pixelShare >= 0.97f, $"block {g.pixel}: {pixelShare:0.000} uniform");
            Gate("bands", g.bands > 0, bands >= g.bands && bands <= g.bands + 1, $"{bands} for {g.bands}");
            Gate("two_value", g.two_value >= 0, twoValue >= g.two_value, $"{twoValue:0.000}>={g.two_value:0.00}");
            Gate("grey", g.grey_max >= 0, grey <= g.grey_max, $"{grey:0.0}<={g.grey_max:0.#}");

            // --- the family's look against the plain frame -------------------------------------------------------------
            var look = new HashSet<string>(g.look ?? new string[0]);
            var textured = s.surface.shader == "urp-lit" || s.surface.texture > 0.5f;
            var forms = new HashSet<int> { Hero, Box, Ball, Column, Crate };
            if (!textured) forms.Add(Kit);
            bool InForm(int i) => interior[i] && forms.Contains(id[i]);
            var meanDe = 0.0;
            for (var i = 0; i < N; i++) meanDe += (lab[i] - plainLab[i]).magnitude;
            meanDe /= N;
            Num("plain_de", meanDe);

            if (look.Contains("flat"))
            {
                var flat = FlatShare(L, InForm);
                var flatPlain = FlatShare(plainL, InForm);
                Num("flat", flat);
                Num("flat_plain", flatPlain);
                var grad = Gradient(L, InForm);
                var gradPlain = Gradient(plainL, InForm);
                numbers["gradient"] = Math.Round(grad, 6);
                numbers["gradient_plain"] = Math.Round(gradPlain, 6);
                // flat tones inside forms, and flatter than the plain frame: more flat windows, or half its soft gradients
                var flatter = flat >= flatPlain + 0.12 || (gradPlain >= 5e-5 && grad <= 0.6 * gradPlain);
                Gate("look_flat", true, flat >= 0.55 && flatter,
                    $"flat share {flat:0.00}>=0.55, and >= plain {flatPlain:0.00}+0.12 or soft gradient {grad:0.000000}<=0.6 x plain {gradPlain:0.000000}");
                if (g.flat_levels > 0)
                {
                    var levels = LevelShare(L, id, InForm, forms, g.flat_levels);
                    Num("levels", levels);
                    Gate("look_levels", true, levels >= 0.8, $"{levels:0.00}>=0.80 of each form in {g.flat_levels} lightness levels");
                }
            }
            if (look.Contains("print") && g.print_pitch > 0)
            {
                var pitch = g.print_pitch * Height / 1080f;
                var peak = PrintPeak(L, plainL, id, pitch, out var window, out var peakPlain);
                Num("print_peak", peak);
                Num("print_peak_plain", peakPlain);
                numbers["print_window"] = window;
                Gate("look_print", true, peak >= 0.4 && peak >= peakPlain + 0.3, $"repeat {peak:0.00}>=0.40 and >= plain {peakPlain:0.00}+0.30 at {pitch:0.#} px");
            }
            if (look.Contains("dots") && g.dots_pitch > 0)
            {
                var p = g.dots_pitch * Height / 1080f;
                var all = Mask(id, i => id[i] != 0 && interior[i]);
                var e = BandEnergy(L, all, Mathf.Max(1, Mathf.RoundToInt(p / 4f)), Mathf.RoundToInt(p));
                var ePlain = BandEnergy(plainL, all, Mathf.Max(1, Mathf.RoundToInt(p / 4f)), Mathf.RoundToInt(p));
                var ratio = e / Math.Max(ePlain, 1e-7);
                Num("dots_energy", e);
                Num("dots_ratio", ratio);
                Gate("look_dots", true, ratio >= 3 && e >= 2e-4, $"band energy at {p:0.#} px {e:0.00000}>=0.0002, {ratio:0.0}x>=3x plain");
            }
            if (look.Contains("painterly"))
            {
                var all = Mask(id, i => id[i] != 0 && interior[i]);
                var lap = Laplacian(L, all);
                var lapPlain = Laplacian(plainL, all);
                var brush = BandEnergy(L, all, 2, 10);
                var brushPlain = BandEnergy(plainL, all, 2, 10);
                Num("laplacian", lap);
                Num("laplacian_ratio", lap / Math.Max(lapPlain, 1e-7));
                Num("brush", brush);
                Num("brush_ratio", brush / Math.Max(brushPlain, 1e-7));
                Gate("look_painterly", true, lap >= 2 * lapPlain && brush >= 1.2 * brushPlain && meanDe >= 0.02,
                    $"Laplacian {lap / Math.Max(lapPlain, 1e-7):0.0}x>=2x, brush-scale structure {brush / Math.Max(brushPlain, 1e-7):0.0}x>=1.2x plain, mean dE {meanDe:0.000}>=0.02");
            }
            if (look.Contains("noir"))
            {
                var ext = luma.Count(v => v < 0.1f || v > 0.9f) / (double)N;
                var extPlain = plainLuma.Count(v => v < 0.1f || v > 0.9f) / (double)N;
                Num("noir_extremes", ext);
                Num("noir_extremes_plain", extPlain);
                // more of the frame at the extremes than plain: 0.1 more, or half its mid tones gone
                var chroma = nonKey.Length == 0 ? 0 : nonKey.Average(p => Chroma(p));
                var chromaPlain = plainLab.Average(p => Chroma(p));
                Num("noir_chroma_ratio", chroma / Math.Max(chromaPlain, 1e-4));
                // the noir frame: hard values (a share of the frame at the extremes) and the colour gone that plain has
                Gate("look_noir", true, ext >= 0.33 && chroma <= 0.5 * chromaPlain,
                    $"{ext:0.00}>=0.33 of pixels under 0.1 or over 0.9 luma (plain {extPlain:0.00}), chroma {chroma / Math.Max(chromaPlain, 1e-4):0.00}<=0.5 x plain outside key colours");
            }
            if (look.Contains("neon"))
            {
                var meanL = luma.Average();
                var bright = BrightSaturated(luma, lab);
                var brightShare = bright.Count(b => b) / (double)N;
                var halo = Halo(luma, plainLuma, bright, id);
                Num("neon_mean_luma", meanL);
                Num("neon_bright", brightShare);
                Num("neon_halo", halo);
                Gate("look_neon", true, meanL < 0.2 && brightShare >= 0.02 && halo >= 0.02,
                    $"mean luma {meanL:0.00}<0.20, bright saturated {brightShare:0.000}>=0.02, halo {halo:0.000}>=0.02 over plain");
            }
            if (look.Contains("grain") && g.grain_period > 0)
            {
                var p = g.grain_period * Height / 1080f;
                // where the plain frame is flat (no crease, shadow edge or outline): there any band-pass energy is the grain
                var flatPlain = LocalFlat(plainL, 0.01f);
                var objs = Mask(id, i => interior[i] && flatPlain[i] && (id[i] == Box || id[i] == Hero));
                var e = BandEnergy(L, objs, Mathf.Max(1, Mathf.RoundToInt(p / 4f)), Mathf.Max(2, Mathf.RoundToInt(p)));
                var ePlain = BandEnergy(plainL, objs, Mathf.Max(1, Mathf.RoundToInt(p / 4f)), Mathf.Max(2, Mathf.RoundToInt(p)));
                var ratio = e / Math.Max(ePlain, 1e-7);
                Num("grain_energy", e);
                Num("grain_ratio", ratio);
                Gate("look_grain", true, ratio >= 2 && e >= 1e-6, $"band energy at {p:0.#} px on the box and capsule {e:0.0000000}, {ratio:0.0}x>=2x plain");
            }
            if (look.Contains("stylised"))
            {
                var tint = RenderPack.OkLab(RenderPack.Hex(s.surface.shadow_color));
                var dir = new Vector2(tint.y, tint.z);
                var shift = ShadowTint(lab, plainLab, plainL, id, interior, dir);
                Num("shadow_tint", shift);
                Gate("look_shadow_hue", dir.magnitude > 0.02f, shift >= 0.015,
                    $"the shadow side moved {shift:0.000}>=0.015 toward shadow_color against plain (a, b per lightness)");
                if (s.surface.rim > 0)
                {
                    var rim = Rim(L, id, Hero);
                    var rimPlain = Rim(plainL, id, Hero);
                    Num("rim", rim);
                    Num("rim_plain", rimPlain);
                    // a rim on a capsule already near white has no headroom to show: reported, not gated
                    var heroL = Mask(id, i => id[i] == Hero && interior[i]);
                    var heroMean = L.Where((v, i) => heroL[i]).DefaultIfEmpty(0f).Average();
                    if (heroMean > 0.85f) report.Add($"look_rim n/a: the capsule is too light ({heroMean:0.00}) for a rim to show");
                    else Gate("look_rim", true, rim >= rimPlain + 0.02, $"rim band {rim:0.000}>= plain {rimPlain:0.000}+0.02");
                }
            }
            if (look.Contains("dof"))
            {
                var plainSharp = Horizon(plainL, id, out var plainEdge);
                var ratio = Horizon(L, id, out _) / Math.Max(plainSharp, 1e-5);
                Num("dof_sharpness", ratio);
                // the scene's horizon is the one far edge: with the ground and the background the same dark tone there
                // is nothing for the blur to show, and the gate says so instead of passing or failing
                if (plainEdge < 0.03) report.Add($"look_dof n/a: no horizon contrast in the plain frame ({plainEdge:0.000})");
                else Gate("look_dof", true, ratio <= 0.7, $"horizon sharpness {ratio:0.00}<=0.70 of plain");
            }
            if (look.Contains("tilt"))
            {
                var band = Mask(id, i => i / Width < Height * 0.18f);          // the bottom of the frame (rows are bottom-up), the kerb in it
                var ratio = Laplacian(L, band) / Math.Max(Laplacian(plainL, band), 1e-7);
                Num("tilt_sharpness", ratio);
                Gate("look_tilt", true, ratio <= 0.6, $"frame bottom sharpness {ratio:0.00}<=0.60 of plain");
            }
            if (look.Contains("differs"))
                Gate("look_differs", true, meanDe >= 0.02, $"mean dE {meanDe:0.000}>=0.02 from plain");

            // --- output -------------------------------------------------------------------------------------------------
            var file = $"{s.style}-{s.family}";
            Save(styled, s, "", 1);
            Save(plain, s, "-plain", 2);
            var result = new Dictionary<string, object>
            {
                ["style"] = $"{s.style} {s.name}", ["family"] = s.family, ["file"] = $"Logs/render-check/{file}.png",
                ["palette"] = Math.Round(paletteDistance, 1), ["exact"] = Math.Round(exactShare, 3),
                ["outline"] = Math.Round(outline, 2), ["outline_inside"] = Math.Round(inside, 2),
                ["block"] = block, ["block_uniform"] = Math.Round(pixelShare, 3), ["grid_cells"] = grid, ["bands"] = bands,
                ["two_value"] = Math.Round(twoValue, 3), ["grey"] = Math.Round(grey, 1),
                ["look"] = string.Join(" ", look),
            };
            foreach (var kv in numbers) result[kv.Key] = kv.Value;
            result["gates"] = report.Count == 0 ? "none" : string.Join("; ", report);
            var dir2 = Path.Combine(ForgeLog.ProjectRoot, "Logs", "render-check");
            File.WriteAllText(Path.Combine(dir2, file + ".json"),
                "{" + string.Join(", ", result.Select(kv => $"\"{kv.Key}\": " + (kv.Value is string str ? $"\"{str.Replace("\"", "'")}\"" : Convert.ToString(kv.Value, System.Globalization.CultureInfo.InvariantCulture).ToLowerInvariant()))) + "}\n");
            return result;
        }

        static Scene BuildScene(Settings s)
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var sc = new Scene();
            var palette = (s.palette ?? new string[0]).Select(RenderPack.Hex).ToArray();
            if (palette.Length == 0) palette = new[] { Color.grey, Color.white, Color.black };

            var sun = new GameObject("Sun").AddComponent<Light>();
            sun.type = LightType.Directional;
            var camGo = new GameObject("Camera");
            camGo.tag = "MainCamera";
            var cam = camGo.AddComponent<Camera>();
            cam.transform.position = new Vector3(0f, 1.7f, -6.5f);
            cam.transform.LookAt(new Vector3(0f, 0.95f, 0.6f));
            cam.fieldOfView = 38f;
            cam.nearClipPlane = 0.1f;
            cam.farClipPlane = 200f;
            sc.cam = cam;
            if (s.lighting.background != "color")
            {
                // Unity's procedural sky tinted toward the preset's sky and ground colours (a game brings its own sky)
                var sky = new Material(Shader.Find("Skybox/Procedural"));
                sky.SetColor("_SkyTint", Color.Lerp(new Color(0.5f, 0.5f, 0.5f), RenderPack.Hex(s.lighting.ambient_sky), 0.6f));
                sky.SetColor("_GroundColor", RenderPack.Hex(s.lighting.ambient_ground));
                RenderSettings.skybox = sky;
                cam.clearFlags = CameraClearFlags.Skybox;
            }
            RenderPackSetup.ApplyLighting(scene, s, true);
            RenderPackSetup.ApplyCamera(cam, s);

            // palette roles: key colours (selective colour) only on the ball; the ground the most middling and least
            // colourful of the rest, the capsule the most colourful (else the lightest), the props the others from light to dark
            var keys = s.surface.key_colors ?? new string[0];
            var keyLabs = keys.Select(k => RenderPack.OkLab(RenderPack.Hex(k))).ToArray();
            float ChromaOf(Color c) { var l = RenderPack.OkLab(c); return new Vector2(l.y, l.z).magnitude; }
            var backLab = s.lighting.background == "color" ? RenderPack.OkLab(RenderPack.Hex(s.lighting.background_color)) : new Vector3(9f, 9f, 9f);
            var plain = palette.Where(c => !keyLabs.Any(k => (k - RenderPack.OkLab(c)).magnitude < 0.08f)).ToList();
            if (plain.Count == 0) plain = palette.ToList();
            var seen = plain.Where(c => (RenderPack.OkLab(c) - backLab).magnitude >= 0.08f).ToList();   // not the background colour
            if (seen.Count >= 2) plain = seen;
            // neon: the palette's bright colours are light, not paint: dark ground and bodies, the column glows
            var neon = s.surface.edge_glow > 0 || s.family == "neon";
            var ground = neon ? plain.OrderBy(c => RenderPack.OkLab(c).x).First()
                : plain.OrderBy(c => Mathf.Abs(RenderPack.OkLab(c).x - 0.62f) + ChromaOf(c) * 1.5f).First();
            var others = plain.Where(c => c != ground).ToList();
            if (others.Count == 0) others.Add(ground);
            var hero = others.OrderByDescending(c => ChromaOf(c) > 0.05f ? ChromaOf(c) : 0f).ThenByDescending(c => RenderPack.OkLab(c).x).First();
            if (neon) hero = others.OrderBy(c => RenderPack.OkLab(c).x).First();
            var rest = others.Where(c => c != hero).OrderBy(c => neon ? RenderPack.OkLab(c).x : -RenderPack.OkLab(c).x).ToList();
            if (rest.Count == 0) rest.Add(hero);

            Material Lit(Color c, bool glow = false, Texture map = null, bool clip = false)
            {
                var m = new Material(Shader.Find(RenderPack.UrpLit));
                m.SetColor("_BaseColor", c);
                m.SetFloat("_Smoothness", 0.4f);
                if (map != null) m.SetTexture("_BaseMap", map);
                if (glow)
                {
                    m.SetColor("_EmissionColor", c * 1.6f);       // a glow that keeps its colour on screen
                    m.EnableKeyword("_EMISSION");
                }
                if (clip)
                {
                    m.SetFloat("_AlphaClip", 1f);
                    m.SetFloat("_Cutoff", 0.5f);
                    m.SetFloat("_Cull", 0f);
                    m.EnableKeyword("_ALPHATEST_ON");
                    m.SetOverrideTag("RenderType", "TransparentCutout");
                    m.renderQueue = (int)RenderQueue.AlphaTest;
                }
                return m;
            }
            void Put(PrimitiveType type, string name, Vector3 pos, Vector3 scale, Vector3 euler, Material m)
            {
                var go = GameObject.CreatePrimitive(type);
                go.name = name;
                go.transform.SetPositionAndRotation(pos, Quaternion.Euler(euler));
                go.transform.localScale = scale;
                UnityEngine.Object.DestroyImmediate(go.GetComponent<Collider>());
                var plainMat = new Material(m);                 // what a game without the pack draws
                RenderPack.Apply(m, s);
                go.GetComponent<Renderer>().sharedMaterial = m;
                sc.objects.Add((go, m, plainMat));
            }
            var glowColour = neon ? palette.OrderByDescending(ChromaOf).First() : rest[2 % rest.Count];
            var kitColour = rest[4 % rest.Count];
            var cardColour = rest[1 % rest.Count];
            var kitMap = CheckTexture("T_Check_Kit_BaseMap.png", kitColour, false);
            var cardMap = CheckTexture("T_Check_Card_BaseMap.png", cardColour, true);
            Put(PrimitiveType.Plane, "Ground", new Vector3(0f, 0f, 60f), new Vector3(30f, 1f, 16f), Vector3.zero, Lit(ground));
            var heroMat = Lit(hero);
            Put(PrimitiveType.Capsule, "Character", new Vector3(0f, 0.9f, 0f), new Vector3(0.7f, 0.9f, 0.7f), Vector3.zero, heroMat);
            Put(PrimitiveType.Cube, "Box", new Vector3(-1.9f, 0.45f, 0.6f), Vector3.one * 0.9f, new Vector3(0f, 28f, 0f), Lit(rest[0 % rest.Count]));
            Put(PrimitiveType.Sphere, "Ball", new Vector3(1.75f, 0.55f, 0.3f), Vector3.one * 1.1f, Vector3.zero,
                Lit(keys.Length > 0 ? RenderPack.Hex(keys[0]) : rest[3 % rest.Count]));
            Put(PrimitiveType.Cylinder, "Column", new Vector3(-1.0f, 1.2f, 3.2f), new Vector3(0.6f, 1.2f, 0.6f), Vector3.zero, Lit(glowColour, neon));
            Put(PrimitiveType.Cube, "Crate", new Vector3(2.6f, 0.9f, 3.8f), new Vector3(1.6f, 1.8f, 1.2f), new Vector3(0f, -20f, 0f), Lit(rest[1 % rest.Count]));
            // a forge-models kit material: white base colour, the colour in the base map
            var kitMat = Lit(Color.white, map: kitMap);
            Put(PrimitiveType.Cube, "Kit", new Vector3(-4.6f, 0.55f, 3.6f), Vector3.one * 1.1f, new Vector3(0f, 15f, 0f), kitMat);
            // an alpha-clipped card (a leaf card), double-sided, in AlphaTest
            var cardMat = Lit(Color.white, map: cardMap, clip: true);
            Put(PrimitiveType.Quad, "Card", new Vector3(3.7f, 1.1f, 1.4f), new Vector3(1.5f, 1.5f, 1f), new Vector3(0f, 10f, 0f), cardMat);
            // a Forge/TreeWind leaf card (forge-models trees): keeps its shader, takes the pack's lighting (_Styled)
            var treeShader = Shader.Find(RenderPack.TreeShader);
            if (treeShader != null)
            {
                var leafMat = new Material(treeShader);
                leafMat.SetTexture("_BaseMap", cardMap);
                leafMat.SetColor("_BaseColor", Color.white);
                leafMat.SetFloat("_AlphaClip", 1f);
                leafMat.SetFloat("_Cull", 0f);
                leafMat.EnableKeyword("_ALPHATEST_ON");
                leafMat.renderQueue = (int)RenderQueue.AlphaTest;
                Put(PrimitiveType.Quad, "Leaf", new Vector3(4.9f, 1.3f, 4.6f), new Vector3(1.6f, 1.6f, 1f), new Vector3(0f, -15f, 0f), leafMat);
                sc.leaf = leafMat;
            }
            // a low kerb across the foreground: hard edges at the bottom of the frame (what a tilt-shift blurs)
            Put(PrimitiveType.Cube, "Kerb", new Vector3(0f, 0.06f, -2.0f), new Vector3(6f, 0.12f, 0.25f), Vector3.zero, Lit(rest[0 % rest.Count]));
            sc.hero = heroMat;
            sc.kit = kitMat;
            sc.card = cardMat;
            sc.cardMask = CheckTexture("T_Check_Card_Mask.png", Color.white, true);
            return sc;
        }

        /// <summary>The check's own base maps, written once into Generated/Check: a kit map (one colour, painted
        /// blotches a little lighter and darker) and a card map (a cut-out leaf shape in one colour).</summary>
        static Texture2D CheckTexture(string name, Color colour, bool cutout)
        {
            Directory.CreateDirectory(CheckFolder);
            var hex = ColorUtility.ToHtmlStringRGB(colour);
            var path = $"{CheckFolder}/{Path.GetFileNameWithoutExtension(name)}_{hex}.png";
            var existing = AssetDatabase.LoadAssetAtPath<Texture2D>(path);
            if (existing != null) return existing;
            const int size = 64;
            var t = new Texture2D(size, size, TextureFormat.RGBA32, false);
            var rnd = new System.Random(7);
            for (var y = 0; y < size; y++)
            for (var x = 0; x < size; x++)
            {
                var c = colour;
                var k = 1f + ((x / 8 + y / 8) % 3 - 1) * 0.06f + (float)(rnd.NextDouble() - 0.5) * 0.04f;
                c = new Color(Mathf.Clamp01(c.r * k), Mathf.Clamp01(c.g * k), Mathf.Clamp01(c.b * k), 1f);
                if (cutout)
                {
                    // a leaf: an ellipse with a notch, the rest cut out
                    var u = (x + 0.5f) / size * 2f - 1f;
                    var v = (y + 0.5f) / size * 2f - 1f;
                    var inLeaf = u * u / 0.45f + v * v / 0.95f < 1f && !(Mathf.Abs(u) < 0.12f && v > 0.55f);
                    var hole = (u - 0.2f) * (u - 0.2f) + (v + 0.1f) * (v + 0.1f) < 0.04f;
                    c.a = inLeaf && !hole ? 1f : 0f;
                }
                t.SetPixel(x, y, c);
            }
            File.WriteAllBytes(path, t.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(t);
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceSynchronousImport);
            if (AssetImporter.GetAtPath(path) is TextureImporter ti && cutout && !ti.alphaIsTransparency)
            {
                ti.alphaIsTransparency = true;
                ti.SaveAndReimport();
            }
            return AssetDatabase.LoadAssetAtPath<Texture2D>(path);
        }

        /// <summary>The rendering path the pipeline's renderer really drew with (URP falls back from Deferred where the
        /// platform cannot do it): UniversalRenderer.renderingModeActual, read by reflection (it is internal).</summary>
        static string ActualPath(UniversalRenderPipelineAsset pipeline)
        {
            var r = pipeline.GetRenderer(0);
            var p = r?.GetType().GetProperty("renderingModeActual", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public);
            return p == null ? "unknown" : p.GetValue(r).ToString();
        }

        static Color32[] Render(Camera cam, bool msaa)
        {
            var rt = new RenderTexture(Width, Height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { antiAliasing = msaa ? 4 : 1 };
            var active = RenderTexture.active;
            try
            {
                cam.targetTexture = rt;
                cam.Render();               // the first render after a scene opens or a renderer changes can be wrong (Shots.cs)
                cam.Render();
                RenderTexture.active = rt;
                var tex = new Texture2D(Width, Height, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, Width, Height), 0, 0);
                tex.Apply();
                var px = tex.GetPixels32();
                UnityEngine.Object.DestroyImmediate(tex);
                return px;
            }
            finally
            {
                cam.targetTexture = null;
                RenderTexture.active = active;
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
            }
        }

        /// <summary>Object index per pixel (0 = background), from a render of flat unlit id colours (the card clipped
        /// by its own map).</summary>
        static int[] Ids(Scene sc, ScriptableRendererFeature feature)
        {
            var cam = sc.cam;
            var wasActive = feature != null && feature.isActive;
            var idColours = new Color32[sc.objects.Count + 1];
            var unlit = Shader.Find("Universal Render Pipeline/Unlit");
            var fog = RenderSettings.fog;
            var flags = cam.clearFlags;
            var back = cam.backgroundColor;
            var post = cam.GetUniversalAdditionalCameraData().renderPostProcessing;
            Color32[] px;
            try
            {
                if (feature != null) feature.SetActive(false);
                RenderSettings.fog = false;
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = Color.black;
                cam.GetUniversalAdditionalCameraData().renderPostProcessing = false;
                for (var i = 0; i < sc.objects.Count; i++)
                {
                    idColours[i + 1] = new Color32((byte)(30 * (i + 1)), (byte)(255 - 28 * i), (byte)(i % 2 == 0 ? 60 : 200), 255);
                    var m = new Material(unlit);
                    m.SetColor("_BaseColor", idColours[i + 1]);
                    if (sc.objects[i].styled == sc.card || sc.objects[i].styled == sc.leaf)
                    {
                        m.SetTexture("_BaseMap", sc.cardMask);             // white with the card's alpha
                        m.SetFloat("_AlphaClip", 1f);
                        m.SetFloat("_Cutoff", 0.5f);
                        m.EnableKeyword("_ALPHATEST_ON");
                        m.renderQueue = (int)RenderQueue.AlphaTest;
                    }
                    sc.objects[i].go.GetComponent<Renderer>().sharedMaterial = m;
                }
                px = Render(cam, false);
            }
            finally
            {
                if (feature != null) feature.SetActive(wasActive);
                RenderSettings.fog = fog;
                cam.clearFlags = flags;
                cam.backgroundColor = back;
                cam.GetUniversalAdditionalCameraData().renderPostProcessing = post;
                foreach (var o in sc.objects) o.go.GetComponent<Renderer>().sharedMaterial = o.styled;
            }
            var o2 = new int[N];
            for (var i = 0; i < N; i++)
            {
                var best = 0;
                var bestD = int.MaxValue;
                for (var k = 0; k < idColours.Length; k++)
                {
                    int dr = px[i].r - idColours[k].r, dg = px[i].g - idColours[k].g, db = px[i].b - idColours[k].b;
                    var d = dr * dr + dg * dg + db * db;
                    if (d < bestD) { bestD = d; best = k; }
                }
                o2[i] = best;
            }
            return o2;
        }

        static void Save(Color32[] px, Settings s, string suffix, int down)
        {
            var dir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "render-check");
            Directory.CreateDirectory(dir);
            int w = Width / down, h = Height / down;
            var tex = new Texture2D(w, h, TextureFormat.RGB24, false);
            if (down == 1) tex.SetPixels32(px);
            else
            {
                var small = new Color32[w * h];
                for (var y = 0; y < h; y++)
                for (var x = 0; x < w; x++)
                    small[y * w + x] = px[y * down * Width + x * down];
                tex.SetPixels32(small);
            }
            File.WriteAllBytes(Path.Combine(dir, $"{s.style}-{s.family}{suffix}.png"), tex.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(tex);
        }

        // --- pixel maths ----------------------------------------------------------------------------------------------

        static readonly Dictionary<int, Vector3> LabCache = new Dictionary<int, Vector3>();

        /// <summary>OKLab of 8-bit sRGB pixels, exact (cached per colour).</summary>
        static Vector3[] Labs(Color32[] px)
        {
            var o = new Vector3[px.Length];
            for (var i = 0; i < px.Length; i++)
            {
                var c = px[i];
                var key = (c.r << 16) | (c.g << 8) | c.b;
                if (!LabCache.TryGetValue(key, out var lab))
                {
                    lab = RenderPack.OkLab(new Color(c.r / 255f, c.g / 255f, c.b / 255f));
                    LabCache[key] = lab;
                }
                o[i] = lab;
            }
            return o;
        }

        /// <summary>Rec. 709 luma of the sRGB values, 0..1.</summary>
        static float[] Luma(Color32[] px) => px.Select(c => (0.2126f * c.r + 0.7152f * c.g + 0.0722f * c.b) / 255f).ToArray();

        static float Chroma(Vector3 lab) => new Vector2(lab.y, lab.z).magnitude;

        /// <summary>Share of the error shader's magenta: red and blue high and equal, no green (after the grade and the
        /// style pass, pure magenta lands near (210, 0, 210)).</summary>
        static float Magenta(Color32[] px) => px.Count(c => c.r > 150 && c.b > 150 && c.g < 40 && Math.Abs(c.r - c.b) < 40) / (float)px.Length;

        static bool[] Mask(int[] id, Func<int, bool> f)
        {
            var m = new bool[N];
            for (var i = 0; i < N; i++) m[i] = f(i);
            return m;
        }

        /// <summary>Pixels at least r from another object's pixel (8 directions).</summary>
        static bool[] Interior(int[] id, int r)
        {
            var o = new bool[N];
            for (var y = r; y < Height - r; y++)
            for (var x = r; x < Width - r; x++)
            {
                var i = y * Width + x;
                var h = id[i];
                o[i] = id[i + r] == h && id[i - r] == h && id[i + r * Width] == h && id[i - r * Width] == h
                       && id[i + r + r * Width] == h && id[i - r - r * Width] == h && id[i + r - r * Width] == h && id[i - r + r * Width] == h;
            }
            return o;
        }

        /// <summary>Share of the masked pixels whose 17x17 window spans 0.015 OKLab lightness or less: a flat tone. A
        /// smooth shading ramp moves more than that over 16 px on a body of the test scene's size; a band does not.</summary>
        static double FlatShare(float[] L, Func<int, bool> mask)
        {
            int n = 0, flat = 0;
            for (var y = 8; y < Height - 8; y += 3)
            for (var x = 8; x < Width - 8; x += 3)
            {
                var i = y * Width + x;
                if (!mask(i)) continue;
                n++;
                float lo = 9f, hi = -9f;
                for (var dy = -8; dy <= 8; dy += 4)
                for (var dx = -8; dx <= 8; dx += 4)
                {
                    var v = L[i + dy * Width + dx];
                    lo = Mathf.Min(lo, v);
                    hi = Mathf.Max(hi, v);
                }
                if (hi - lo <= 0.015f) flat++;
            }
            return n == 0 ? 0 : flat / (double)n;
        }

        /// <summary>Gradient energy of the soft shading inside forms: the mean lightness gradient over 4 px (OKLab L per
        /// pixel) of the masked pixels, hard steps (band edges, lines, facet edges: over 0.006 per pixel) left out. A
        /// smooth ramp scores its slope everywhere; flat tones score near 0 between their steps.</summary>
        static double Gradient(float[] L, Func<int, bool> mask)
        {
            double sum = 0;
            var n = 0;
            for (var y = 2; y < Height - 2; y += 2)
            for (var x = 2; x < Width - 2; x += 2)
            {
                var i = y * Width + x;
                if (!mask(i)) continue;
                var gx = Mathf.Abs(L[i + 2] - L[i - 2]) * 0.25f;
                var gy = Mathf.Abs(L[i + 2 * Width] - L[i - 2 * Width]) * 0.25f;
                n++;
                if (gx > 0.006f || gy > 0.006f) continue;
                sum += (gx + gy) * 0.5f;
            }
            return n == 0 ? 0 : sum / n;
        }

        /// <summary>The worst form's share of pixels inside `levels` lightness levels (3/128-wide windows on a 128-bin
        /// histogram, the fullest taken first).</summary>
        static double LevelShare(float[] L, int[] id, Func<int, bool> mask, HashSet<int> forms, int levels)
        {
            var worst = 1.0;
            foreach (var f in forms)
            {
                var bins = new int[128];
                var n = 0;
                for (var i = 0; i < N; i++)
                {
                    if (id[i] != f || !mask(i)) continue;
                    bins[Mathf.Clamp((int)(L[i] * 128f), 0, 127)]++;
                    n++;
                }
                if (n < 400) continue;
                var used = new bool[128];
                var taken = 0;
                for (var k = 0; k < levels; k++)
                {
                    int best = -1, bestMass = 0;
                    for (var b = 1; b < 127; b++)
                    {
                        if (used[b - 1] || used[b] || used[b + 1]) continue;
                        var m = bins[b - 1] + bins[b] + bins[b + 1];
                        if (m > bestMass) { bestMass = m; best = b; }
                    }
                    if (best < 0) break;
                    used[best - 1] = used[best] = used[best + 1] = true;
                    taken += bestMass;
                }
                worst = Math.Min(worst, taken / (double)n);
            }
            return worst;
        }

        /// <summary>Pixels whose 9x9 neighbourhood spans `range` lightness or less.</summary>
        static bool[] LocalFlat(float[] L, float range)
        {
            var o = new bool[N];
            for (var y = 4; y < Height - 4; y++)
            for (var x = 4; x < Width - 4; x++)
            {
                var i = y * Width + x;
                float lo = 9f, hi = -9f;
                for (var dy = -4; dy <= 4; dy += 2)
                for (var dx = -4; dx <= 4; dx += 2)
                {
                    var v = L[i + dy * Width + dx];
                    lo = Mathf.Min(lo, v);
                    hi = Mathf.Max(hi, v);
                }
                o[i] = hi - lo <= range;
            }
            return o;
        }

        /// <summary>Summed-area table of L.</summary>
        static double[] Integral(float[] L)
        {
            var s = new double[(Width + 1) * (Height + 1)];
            for (var y = 0; y < Height; y++)
            {
                double row = 0;
                for (var x = 0; x < Width; x++)
                {
                    row += L[y * Width + x];
                    s[(y + 1) * (Width + 1) + x + 1] = s[y * (Width + 1) + x + 1] + row;
                }
            }
            return s;
        }

        static double BoxMean(double[] s, int x, int y, int r)
        {
            int x0 = Math.Max(0, x - r), y0 = Math.Max(0, y - r), x1 = Math.Min(Width, x + r + 1), y1 = Math.Min(Height, y + r + 1);
            var sum = s[y1 * (Width + 1) + x1] - s[y0 * (Width + 1) + x1] - s[y1 * (Width + 1) + x0] + s[y0 * (Width + 1) + x0];
            return sum / ((x1 - x0) * (y1 - y0));
        }

        /// <summary>Variance of the band-pass image (box mean of radius r1 minus box mean of radius r2) over the mask.</summary>
        static double BandEnergy(float[] L, bool[] mask, int r1, int r2)
        {
            var s = Integral(L);
            double sum = 0, sum2 = 0;
            var n = 0;
            for (var y = 0; y < Height; y += 2)
            for (var x = 0; x < Width; x += 2)
            {
                var i = y * Width + x;
                if (!mask[i]) continue;
                var v = BoxMean(s, x, y, r1) - BoxMean(s, x, y, r2);
                sum += v;
                sum2 += v * v;
                n++;
            }
            if (n == 0) return 0;
            var mean = sum / n;
            return Math.Max(0, sum2 / n - mean * mean);
        }

        /// <summary>Variance of the 4-neighbour Laplacian of L over the mask.</summary>
        static double Laplacian(float[] L, bool[] mask)
        {
            double sum = 0, sum2 = 0;
            var n = 0;
            for (var y = 1; y < Height - 1; y++)
            for (var x = 1; x < Width - 1; x++)
            {
                var i = y * Width + x;
                if (!mask[i]) continue;
                double v = 4 * L[i] - L[i - 1] - L[i + 1] - L[i - Width] - L[i + Width];
                sum += v;
                sum2 += v * v;
                n++;
            }
            if (n == 0) return 0;
            var mean = sum / n;
            return Math.Max(0, sum2 / n - mean * mean);
        }

        /// <summary>The print pattern: over 256x256 windows on objects or ground (no background), the high-passed
        /// lightness's normalised autocorrelation at offsets 0.7 to 1.6 times the pitch (a halftone or hatching repeats
        /// there; a smooth frame does not). The window where the styled frame repeats most is taken, and the plain frame
        /// measured in that same window. The score is the correlation at the offset minus that at half the offset: a
        /// halftone or hatching scores near 1 or more, an edge or a ramp below 0. A window with almost no high-frequency signal (lightness deviation under 0.005)
        /// scores 0: the staircase of 8-bit gradients correlates without being a print.</summary>
        static double PrintPeak(float[] L, float[] plainL, int[] id, float pitch, out string window, out double plainPeak)
        {
            const int W = 256;
            var sStyled = Integral(L);
            var sPlain = Integral(plainL);
            var best = 0.0;
            plainPeak = 0;
            window = "-";
            for (var y0 = 32; y0 + W <= Height - 32; y0 += 128)
            for (var x0 = 32; x0 + W <= Width - 32; x0 += 128)
            {
                var bg = 0;
                for (var y = y0; y < y0 + W; y += 8)
                for (var x = x0; x < x0 + W; x += 8)
                    if (id[y * Width + x] == 0) bg++;
                if (bg > 32 * 32 * 0.1) continue;
                var p = WindowPeak(L, sStyled, x0, y0, W, pitch);
                if (p > best)
                {
                    best = p;
                    window = $"{x0},{y0}";
                    plainPeak = WindowPeak(plainL, sPlain, x0, y0, W, pitch);
                }
            }
            return best;
        }

        static double WindowPeak(float[] L, double[] s, int x0, int y0, int W, float pitch)
        {
            var hr = Mathf.Max(2, Mathf.RoundToInt(pitch * 1.5f));
            var r = new float[W * W];
            double mean = 0;
            for (var y = 0; y < W; y++)
            for (var x = 0; x < W; x++)
            {
                var v = (float)(L[(y0 + y) * Width + x0 + x] - BoxMean(s, x0 + x, y0 + y, hr));
                r[y * W + x] = v;
                mean += v;
            }
            mean /= W * W;
            double var0 = 0;
            for (var k = 0; k < r.Length; k++) { r[k] -= (float)mean; var0 += r[k] * r[k]; }
            var0 /= r.Length;
            if (var0 < 0.005 * 0.005) return 0;
            double Ac(int dx, int dy)
            {
                double acc = 0;
                var n = 0;
                for (var y = 0; y < W - dy; y += 3)
                for (var x = Math.Max(0, -dx); x < Math.Min(W, W - dx); x += 3)
                {
                    acc += r[y * W + x] * r[(y + dy) * W + x + dx];
                    n++;
                }
                return n == 0 ? 0 : acc / n / var0;
            }
            // a repeat: correlated at the pitch, anti-correlated at half of it (an edge or a ramp falls off instead)
            var lo = pitch * 0.7f;
            var hi = pitch * 1.6f;
            var R = Mathf.CeilToInt(hi);
            var best = -1.0;
            for (var dy = 0; dy <= R; dy++)
            for (var dx = -R; dx <= R; dx++)
            {
                var d = Mathf.Sqrt(dx * dx + dy * dy);
                if (d < lo || d > hi) continue;
                best = Math.Max(best, Ac(dx, dy) - Ac(Mathf.RoundToInt(dx * 0.5f), Mathf.RoundToInt(dy * 0.5f)));
            }
            return best;
        }

        /// <summary>Bright saturated pixels: OKLab lightness over 0.6 and chroma over 0.1 (a neon tube, a lit pane).</summary>
        static bool[] BrightSaturated(float[] luma, Vector3[] lab)
        {
            var b = new bool[N];
            for (var i = 0; i < N; i++) b[i] = lab[i].x > 0.6f && Chroma(lab[i]) > 0.1f;
            return b;
        }

        /// <summary>Bloom halo: on the background 4 to 16 px from a bright saturated pixel of the styled
        /// frame (none nearer), the mean luma the styled frame has over the plain frame (light the glow spills).</summary>
        static double Halo(float[] luma, float[] plainLuma, bool[] bright, int[] id)
        {
            var f = bright.Select(b => b ? 1f : 0f).ToArray();
            var s = Integral(f);
            double sum = 0;
            var n = 0;
            for (var y = 0; y < Height; y += 2)
            for (var x = 0; x < Width; x += 2)
            {
                var i = y * Width + x;
                if (bright[i] || id[i] != 0) continue;
                if (BoxMean(s, x, y, 3) > 0 || BoxMean(s, x, y, 16) <= 0) continue;
                sum += luma[i] - plainLuma[i];
                n++;
            }
            return n == 0 ? 0 : sum / n;
        }

        /// <summary>The shadow tint: on the capsule and the ball, over the third of their pixels darkest in the plain
        /// frame, the mean of (a, b) per unit lightness (a hue and saturation that does not shrink in the dark) in the
        /// styled frame minus the same in the plain frame, along the shadow tint's direction.</summary>
        static double ShadowTint(Vector3[] lab, Vector3[] plainLab, float[] plainL, int[] id, bool[] interior, Vector2 dir)
        {
            if (dir.magnitude < 1e-4f) return 0;
            dir.Normalize();
            double total = 0;
            var n = 0;
            foreach (var f in new[] { Hero, Ball })
            {
                var px = new List<int>();
                for (var i = 0; i < N; i += 3) if (id[i] == f && interior[i]) px.Add(i);
                if (px.Count < 300) continue;
                px.Sort((a, b) => plainL[a].CompareTo(plainL[b]));
                var third = px.Count / 3;
                var sum = Vector2.zero;
                for (var k = 0; k < third; k++)
                {
                    var st = lab[px[k]];
                    var pl = plainLab[px[k]];
                    sum += new Vector2(st.y, st.z) / Mathf.Max(st.x, 0.15f) - new Vector2(pl.y, pl.z) / Mathf.Max(pl.x, 0.15f);
                }
                total += Vector2.Dot(sum / third, dir);
                n++;
            }
            return n == 0 ? 0 : total / n;
        }

        /// <summary>Rim band on object f: mean lightness of its pixels 2 to 5 px inside its outline minus that of its
        /// pixels 10 to 20 px inside, on its left and right edges (scanning rows).</summary>
        static double Rim(float[] L, int[] id, int f)
        {
            double rim = 0, inner = 0;
            int nr = 0, ni = 0;
            for (var y = 0; y < Height; y += 2)
            {
                int first = -1, last = -1;
                for (var x = 0; x < Width; x++)
                {
                    if (id[y * Width + x] != f) continue;
                    if (first < 0) first = x;
                    last = x;
                }
                if (first < 0 || last - first < 60) continue;
                for (var k = 2; k <= 5; k++) { rim += L[y * Width + first + k] + L[y * Width + last - k]; nr += 2; }
                for (var k = 10; k <= 20; k++) { inner += L[y * Width + first + k] + L[y * Width + last - k]; ni += 2; }
            }
            return nr == 0 || ni == 0 ? 0 : rim / nr - inner / ni;
        }

        /// <summary>Horizon sharpness: over the columns where nothing stands in front of the horizon and the sky and the
        /// ground differ there (0.03 or more), the largest lightness step between neighbouring rows within 24 rows of the
        /// ground's top edge, divided by the whole step across those rows (so a grade that adds contrast does not count).
        /// Depth of field blurs the far horizon; surface grain does not reach it. Out: the mean contrast found.</summary>
        static double Horizon(float[] L, int[] id, out double contrast)
        {
            double sum = 0, csum = 0;
            var n = 0;
            for (var x = 8; x < Width - 8; x += 4)
            {
                var top = -1;
                for (var y = Height - 1; y >= 0; y--) if (id[y * Width + x] == Ground) { top = y; break; }
                if (top < 30 || top > Height - 30) continue;
                var clear = true;
                for (var y = top - 24; y <= top + 24 && clear; y++) clear = id[y * Width + x] == Ground || id[y * Width + x] == 0;
                if (!clear) continue;
                var step = Mathf.Abs(L[(top + 24) * Width + x] - L[(top - 24) * Width + x]);
                if (step < 0.03f) continue;
                var best = 0f;
                for (var y = top - 24; y < top + 24; y++) best = Mathf.Max(best, Mathf.Abs(L[(y + 1) * Width + x] - L[y * Width + x]));
                sum += best / step;
                csum += step;
                n++;
            }
            contrast = n == 0 ? 0 : csum / n;
            return n == 0 ? 0 : sum / n;
        }

        /// <summary>The pixel grid: among the block x block cells that hold an edge when the grid is shifted by half a
        /// block, the share that is one flat colour on the grid the style pass uses (from the bottom-left corner). A
        /// frame drawn in blocks scores 1; a full-resolution frame scores near 0 (its edges cross every grid). With
        /// scanlines the darkened first row of each block is left out.</summary>
        static float BlockUniformity(Color32[] px, int block, bool scanlines, out string grid)
        {
            grid = "";
            if (block <= 1) return 1f;
            var first = scanlines && block >= 2 ? 1 : 0;
            bool Uniform(int ox, int oy)
            {
                var c = px[(oy + first) * Width + ox];
                for (var y = first; y < block; y++)
                for (var x = 0; x < block; x++)
                {
                    var p = px[(oy + y) * Width + ox + x];
                    if (Mathf.Abs(p.r - c.r) + Mathf.Abs(p.g - c.g) + Mathf.Abs(p.b - c.b) > 6) return false;
                }
                return true;
            }
            int edges = 0, aligned = 0;
            var half = block / 2;
            for (var by = 0; by + 2 * block <= Height; by += block)
            for (var bx = 0; bx + 2 * block <= Width; bx += block)
            {
                if (Uniform(bx + half, by + half)) continue;
                edges++;
                if (Uniform(bx, by) && Uniform(bx + block, by) && Uniform(bx, by + block) && Uniform(bx + block, by + block)) aligned++;   // the four it overlaps
            }
            grid = $"{aligned}/{edges}";
            return edges == 0 ? 0f : aligned / (float)edges;
        }

        /// <summary>Share of silhouette pixels (where the object id changes) with a pixel the lines changed within the
        /// line width, and the share of pixels well inside forms that the lines changed (creases count there too).</summary>
        static float OutlineShare(Color32[] styled, Color32[] unlined, int[] id, Settings s, out float inside)
        {
            bool Changed(int i) => Mathf.Abs(styled[i].r - unlined[i].r) + Mathf.Abs(styled[i].g - unlined[i].g) + Mathf.Abs(styled[i].b - unlined[i].b) > 30;
            var r = Mathf.Clamp(Mathf.CeilToInt(Mathf.Max(s.post.outline, 1f) * Height / 1080f) + 1, 2, 10);
            if (s.post.pixel > 0) r = Mathf.Max(r, Mathf.RoundToInt(Height / s.post.pixel) + 1);
            int edges = 0, hit = 0, interior = 0, interiorHit = 0;
            for (var y = 12; y < Height - 12; y += 2)
            for (var x = 12; x < Width - 12; x += 2)
            {
                var i = y * Width + x;
                var here = id[i];
                var edge = id[i + 1] != here || id[i - 1] != here || id[i + Width] != here || id[i - Width] != here;
                if (edge)
                {
                    edges++;
                    var found = false;
                    for (var dy = -r; dy <= r && !found; dy++)
                    for (var dx = -r; dx <= r && !found; dx++)
                        found = Changed((y + dy) * Width + x + dx);
                    if (found) hit++;
                }
                else if (here != 0 && id[i + 10] == here && id[i - 10] == here && id[i + 10 * Width] == here && id[i - 10 * Width] == here)
                {
                    interior++;
                    if (Changed(i)) interiorHit++;
                }
            }
            inside = interior == 0 ? 0f : interiorHit / (float)interior;
            return edges == 0 ? 0f : hit / (float)edges;
        }

        /// <summary>Light levels on object `index` (the capsule): its pixels away from its outline, OKLab lightness in
        /// 256 bins, bins of 0.4% or more joined when at most two bins apart, groups of 4% or more counted.</summary>
        static int Bands(float[] L, int[] id, int index)
        {
            var bins = new int[256];
            var n = 0;
            for (var y = 6; y < Height - 6; y++)
            for (var x = 6; x < Width - 6; x++)
            {
                var i = y * Width + x;
                if (id[i] != index || id[i + 6] != index || id[i - 6] != index || id[i + 6 * Width] != index || id[i - 6 * Width] != index) continue;
                bins[Mathf.Clamp((int)(L[i] * 256f), 0, 255)]++;
                n++;
            }
            if (n == 0) return 0;
            int groups = 0, run = 0, gap = 9;
            for (var b = 0; b <= 256; b++)
            {
                var on = b < 256 && bins[b] >= n * 0.004f;
                if (on) { run += bins[b]; gap = 0; continue; }
                gap++;
                if (gap == 3 || b == 256)
                {
                    if (run >= n * 0.04f) groups++;
                    run = 0;
                }
            }
            return groups;
        }
    }
}
