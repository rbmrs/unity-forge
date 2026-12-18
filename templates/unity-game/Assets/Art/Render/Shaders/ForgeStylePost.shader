// Forge/Style Post: the style pass of the render packs (docs/art-styles/render-packs.md), drawn by URP's own Full Screen
// Pass Renderer Feature (colour fetched, depth and normals required). One pass, stages switched by material values so
// a player build compiles every family's code once. In order:
//   pixel grid -> tilt-shift -> Kuwahara -> brush strokes -> dabs -> posterise -> threshold with key colours
//   -> halftone -> hatching -> outlines (depth and normals) -> edges only -> watercolour edge darkening -> paper
//   -> dither and palette snap -> ASCII glyphs -> scanlines.
// With a pixel grid, every stage works on the grid's cells, so the frame is made of square blocks.
// Cost is fixed per pixel whatever the screen size: Kuwahara reads a 5x5 lattice (3x3 on phones, _KuwaharaLattice)
// spread over its radius, strokes and dabs test 18 cells and read the scene once, and the palette's and key colours'
// OKLab values come precomputed from RenderPackSetup (_L0.._L15, _PaletteLoHi, _KeyLab0.._KeyLab3), so a pixel takes
// one OKLab conversion. Deferred: the normals texture is the G-buffer's, octahedral with accurate G-buffer normals
// (_GBUFFER_NORMALS_OCT, set by URP for the frame).
Shader "Hidden/Forge/Style Post"
{
    Properties
    {
        _Pixel ("Virtual Rows (0 off)", Float) = 0
        _TiltShift ("Tilt Shift", Range(0, 1)) = 0
        _Kuwahara ("Kuwahara Radius px", Range(0, 8)) = 0
        _KuwaharaLattice ("Kuwahara Lattice (5 or 3)", Float) = 5
        _Strokes ("Brush Strokes", Range(0, 1)) = 0
        _StrokePitch ("Stroke Width px", Float) = 12
        _StrokeLength ("Stroke Length", Range(1, 1.8)) = 1.8
        _Dots ("Dabs", Range(0, 1)) = 0
        _DotsPitch ("Dab Pitch px", Float) = 8
        _DotsStretch ("Dab Stretch", Float) = 1
        _DotsHue ("Dab Broken Colour", Range(0, 1)) = 0
        _Posterise ("Posterise Levels (0 off)", Float) = 0
        _Threshold ("Threshold", Range(0, 1)) = 0
        _ThresholdLevel ("Threshold Level", Range(0, 1)) = 0.5
        _KeyCount ("Key Colours", Float) = 0
        _Key0 ("Key 0", Color) = (1, 0, 0, 1)
        _Key1 ("Key 1", Color) = (1, 1, 0, 1)
        _Key2 ("Key 2", Color) = (0, 0, 1, 1)
        _Key3 ("Key 3", Color) = (0, 1, 0, 1)
        _KeyLab0 ("Key 0 OKLab", Vector) = (0, 0, 0, 0)
        _KeyLab1 ("Key 1 OKLab", Vector) = (0, 0, 0, 0)
        _KeyLab2 ("Key 2 OKLab", Vector) = (0, 0, 0, 0)
        _KeyLab3 ("Key 3 OKLab", Vector) = (0, 0, 0, 0)
        _Halftone ("Halftone", Range(0, 1)) = 0
        _HalftonePitch ("Halftone Pitch px", Float) = 7
        _HalftoneAngle ("Halftone Angle", Float) = 45
        _HalftoneColor ("Halftone Ink", Color) = (0.07, 0.07, 0.07, 1)
        _Hatch ("Hatching", Range(0, 1)) = 0
        _HatchPitch ("Hatch Pitch px", Float) = 6
        _HatchColor ("Hatch Ink", Color) = (0.1, 0.1, 0.1, 1)
        _Outline ("Outline Width px at 1080p", Float) = 0
        _OutlineColor ("Outline Color", Color) = (0, 0, 0, 1)
        _OutlineDepth ("Depth Edges", Float) = 1
        _OutlineNormal ("Normal Edges", Float) = 1
        _OutlineFade ("Distance Fade", Range(0, 1)) = 0
        _OutlineInvert ("Keylines (invert)", Range(0, 1)) = 0
        _Wobble ("Wobble px", Float) = 0
        _EdgesOnly ("Edges Only", Range(0, 1)) = 0
        _EdgeDarken ("Edge Darkening", Range(0, 1)) = 0
        _Paper ("Paper", Range(0, 1)) = 0
        _PaperColor ("Paper Color", Color) = (0.95, 0.92, 0.85, 1)
        _PaperScale ("Paper Scale", Float) = 1
        _PaletteMode ("Palette (0 off, 1 nearest, 2 ramp)", Float) = 0
        _PaletteCount ("Palette Size", Float) = 0
        _P0 ("P0", Color) = (0, 0, 0, 1)
        _P1 ("P1", Color) = (0, 0, 0, 1)
        _P2 ("P2", Color) = (0, 0, 0, 1)
        _P3 ("P3", Color) = (0, 0, 0, 1)
        _P4 ("P4", Color) = (0, 0, 0, 1)
        _P5 ("P5", Color) = (0, 0, 0, 1)
        _P6 ("P6", Color) = (0, 0, 0, 1)
        _P7 ("P7", Color) = (0, 0, 0, 1)
        _P8 ("P8", Color) = (0, 0, 0, 1)
        _P9 ("P9", Color) = (0, 0, 0, 1)
        _P10 ("P10", Color) = (0, 0, 0, 1)
        _P11 ("P11", Color) = (0, 0, 0, 1)
        _P12 ("P12", Color) = (0, 0, 0, 1)
        _P13 ("P13", Color) = (0, 0, 0, 1)
        _P14 ("P14", Color) = (0, 0, 0, 1)
        _P15 ("P15", Color) = (0, 0, 0, 1)
        _L0 ("P0 OKLab", Vector) = (0, 0, 0, 0)
        _L1 ("P1 OKLab", Vector) = (0, 0, 0, 0)
        _L2 ("P2 OKLab", Vector) = (0, 0, 0, 0)
        _L3 ("P3 OKLab", Vector) = (0, 0, 0, 0)
        _L4 ("P4 OKLab", Vector) = (0, 0, 0, 0)
        _L5 ("P5 OKLab", Vector) = (0, 0, 0, 0)
        _L6 ("P6 OKLab", Vector) = (0, 0, 0, 0)
        _L7 ("P7 OKLab", Vector) = (0, 0, 0, 0)
        _L8 ("P8 OKLab", Vector) = (0, 0, 0, 0)
        _L9 ("P9 OKLab", Vector) = (0, 0, 0, 0)
        _L10 ("P10 OKLab", Vector) = (0, 0, 0, 0)
        _L11 ("P11 OKLab", Vector) = (0, 0, 0, 0)
        _L12 ("P12 OKLab", Vector) = (0, 0, 0, 0)
        _L13 ("P13 OKLab", Vector) = (0, 0, 0, 0)
        _L14 ("P14 OKLab", Vector) = (0, 0, 0, 0)
        _L15 ("P15 OKLab", Vector) = (0, 0, 0, 0)
        _PaletteLoHi ("Palette Lightness Range", Vector) = (0, 1, 0, 0)
        _Dither ("Dither", Range(0, 1)) = 0
        _Glyphs ("Glyph Columns (0 off)", Float) = 0
        _GlyphColor ("Glyph Color", Color) = (0.2, 1, 0.3, 1)
        _Scanlines ("Scanlines", Range(0, 1)) = 0
    }

    SubShader
    {
        Tags { "RenderType" = "Opaque" "RenderPipeline" = "UniversalPipeline" }
        ZWrite Off ZTest Always Blend Off Cull Off

        Pass
        {
            Name "ForgeStylePost"

            HLSLPROGRAM
            #pragma target 3.5
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma multi_compile_fragment _ _GBUFFER_NORMALS_OCT
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            #include "Packages/com.unity.render-pipelines.core/Runtime/Utilities/Blit.hlsl"
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/DeclareDepthTexture.hlsl"
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/DeclareNormalsTexture.hlsl"

            float _Pixel, _TiltShift, _Kuwahara, _KuwaharaLattice, _Strokes, _StrokePitch, _StrokeLength;
            float _Dots, _DotsPitch, _DotsStretch, _DotsHue, _Posterise;
            float _Threshold, _ThresholdLevel, _KeyCount;
            float4 _Key0, _Key1, _Key2, _Key3, _KeyLab0, _KeyLab1, _KeyLab2, _KeyLab3;
            float _Halftone, _HalftonePitch, _HalftoneAngle;
            float4 _HalftoneColor;
            float _Hatch, _HatchPitch;
            float4 _HatchColor;
            float _Outline, _OutlineDepth, _OutlineNormal, _OutlineFade, _OutlineInvert, _Wobble, _EdgesOnly, _EdgeDarken;
            float4 _OutlineColor;
            float _Paper, _PaperScale;
            float4 _PaperColor;
            float _PaletteMode, _PaletteCount, _Dither;
            float4 _P0, _P1, _P2, _P3, _P4, _P5, _P6, _P7, _P8, _P9, _P10, _P11, _P12, _P13, _P14, _P15;
            float4 _L0, _L1, _L2, _L3, _L4, _L5, _L6, _L7, _L8, _L9, _L10, _L11, _L12, _L13, _L14, _L15;
            float4 _PaletteLoHi;
            float _Glyphs, _Scanlines;
            float4 _GlyphColor;

            // --- helpers ------------------------------------------------------------------------------------------------

            float Hash21(float2 p)
            {
                float3 p3 = frac(float3(p.xyx) * 0.1031);
                p3 += dot(p3, p3.yzx + 33.33);
                return frac((p3.x + p3.y) * p3.z);
            }

            float2 Hash22(float2 p)
            {
                float3 p3 = frac(float3(p.xyx) * float3(0.1031, 0.1030, 0.0973));
                p3 += dot(p3, p3.yzx + 33.33);
                return frac((p3.xx + p3.yz) * p3.zy);
            }

            float Noise2(float2 p)
            {
                float2 i = floor(p), f = frac(p);
                float2 u = f * f * (3.0 - 2.0 * f);
                return lerp(lerp(Hash21(i), Hash21(i + float2(1, 0)), u.x), lerp(Hash21(i + float2(0, 1)), Hash21(i + float2(1, 1)), u.x), u.y);
            }

            float Fbm(float2 p)
            {
                return Noise2(p) * 0.5 + Noise2(p * 2.03 + 7.1) * 0.3 + Noise2(p * 4.11 + 3.7) * 0.2;
            }

            float3 Source(float2 uv)
            {
                return SAMPLE_TEXTURE2D_X_LOD(_BlitTexture, sampler_LinearClamp, uv, 0).rgb;
            }

            float3 SourcePoint(float2 uv)
            {
                return SAMPLE_TEXTURE2D_X_LOD(_BlitTexture, sampler_PointClamp, uv, 0).rgb;
            }

            float EyeDepth(float2 uv)
            {
                float raw = SampleSceneDepth(uv);
                if (unity_OrthoParams.w > 0.5)
                {
                    #if UNITY_REVERSED_Z
                        raw = 1.0 - raw;
                    #endif
                    return lerp(_ProjectionParams.y, _ProjectionParams.z, raw);
                }
                return LinearEyeDepth(raw, _ZBufferParams);
            }

            // OKLab from linear sRGB: palette distances that match what the eye sees
            float3 OkLab(float3 c)
            {
                c = max(c, 0);
                float l = 0.4122214708 * c.r + 0.5363325363 * c.g + 0.0514459929 * c.b;
                float m = 0.2119034982 * c.r + 0.6806995451 * c.g + 0.1073969566 * c.b;
                float s = 0.0883024619 * c.r + 0.2817188376 * c.g + 0.6299787005 * c.b;
                l = pow(l, 1.0 / 3.0); m = pow(m, 1.0 / 3.0); s = pow(s, 1.0 / 3.0);
                return float3(0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
                              1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
                              0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s);
            }

            // linear sRGB from OKLab
            float3 FromOkLab(float3 lab)
            {
                float l = lab.x + 0.3963377774 * lab.y + 0.2158037573 * lab.z;
                float m = lab.x - 0.1055613458 * lab.y - 0.0638541728 * lab.z;
                float s = lab.x - 0.0894841775 * lab.y - 1.2914855480 * lab.z;
                l = l * l * l; m = m * m * m; s = s * s * s;
                return max(float3(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
                                  -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
                                  -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s), 0);
            }

            float Bayer4(float2 p)
            {
                uint2 q = (uint2)p & 3u;
                const float m[16] = { 0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5 };
                return (m[q.y * 4 + q.x] + 0.5) / 16.0;
            }

            // the palette, unrolled: no array is built per pixel
            #define FORGE_NEAREST(i) if (i < count) { float3 dd = _L##i.xyz - lab; float d2 = dot(dd, dd); if (d2 < bestD) { bestD = d2; best = _P##i.rgb; } }
            #define FORGE_PICK(i) if (index == i) best = _P##i.rgb;

            // 5x7 glyphs for " .:-=+*#%@", one row of 5 bits per nibble pair, top row first
            static const uint GlyphRows[70] = {
                0,0,0,0,0,0,0,
                0,0,0,0,0,12,12,
                0,12,12,0,12,12,0,
                0,0,0,31,0,0,0,
                0,0,31,0,31,0,0,
                0,4,4,31,4,4,0,
                0,21,14,31,14,21,0,
                10,10,31,10,31,10,10,
                25,26,2,4,8,11,19,
                14,17,23,21,23,16,14 };

            float Glyph(int g, float2 f)            // f in 0..1 inside the glyph box
            {
                int col = (int)floor(f.x * 5.0), row = (int)floor((1.0 - f.y) * 7.0);
                if (col < 0 || col > 4 || row < 0 || row > 6) return 0;
                return (GlyphRows[g * 7 + row] >> (4 - col)) & 1u;
            }

            // --- stages -------------------------------------------------------------------------------------------------

            // Kuwahara on a fixed lattice: n x n taps (5 or 3) spread over the radius, the four overlapping quadrants of
            // (n+1)/2 squared taps each; the mean of the quadrant with the least variance wins. A fixed tap count at any
            // screen size (the radius in pixels only spreads the lattice), so 4K costs what 1080p costs.
            void KuwaharaTap(float2 uv, int i, int j, inout float3 m[4], inout float3 s[4])
            {
                float3 c = Source(uv);
                float3 c2 = c * c;
                if (i <= 0 && j <= 0) { m[0] += c; s[0] += c2; }
                if (i >= 0 && j <= 0) { m[1] += c; s[1] += c2; }
                if (i <= 0 && j >= 0) { m[2] += c; s[2] += c2; }
                if (i >= 0 && j >= 0) { m[3] += c; s[3] += c2; }
            }

            float3 Kuwahara(float2 uv, float2 radiusUv)
            {
                float3 m[4] = { (float3)0, (float3)0, (float3)0, (float3)0 };
                float3 s[4] = { (float3)0, (float3)0, (float3)0, (float3)0 };
                float n;
                if (_KuwaharaLattice > 4)
                {
                    float2 stepUv = radiusUv * 0.5;
                    [unroll] for (int j = -2; j <= 2; j++)
                    [unroll] for (int i = -2; i <= 2; i++)
                        KuwaharaTap(uv + float2(i, j) * stepUv, i, j, m, s);
                    n = 9;
                }
                else
                {
                    [unroll] for (int j = -1; j <= 1; j++)
                    [unroll] for (int i = -1; i <= 1; i++)
                        KuwaharaTap(uv + float2(i, j) * radiusUv, i, j, m, s);
                    n = 4;
                }
                float best = 1e9;
                float3 result = 0;
                [unroll] for (int k = 0; k < 4; k++)
                {
                    float3 mean = m[k] / n;
                    float3 var = abs(s[k] / n - mean * mean);
                    float v = var.r + var.g + var.b;
                    if (v < best) { best = v; result = mean; }
                }
                return result;
            }

            // brush strokes: two jittered grids of elongated strokes in a slowly turning direction, laid in a random
            // order, each one colour (the scene at its centre) with bristle streaks along it; the strokes cover the frame
            float3 Strokes(float2 px, float3 under)
            {
                float pitch = max(_StrokePitch * _ScreenSize.y / 1080.0, 3.0);
                float halfLength = pitch * 0.55 * clamp(_StrokeLength, 1.0, 1.8);
                float halfWidth = pitch * 0.5;
                float bestPriority = -1;
                float2 bestCentre = 0, bestLocal = 0, bestId = 0;
                [unroll] for (int grid = 0; grid < 2; grid++)
                {
                    float2 offset = grid * 0.5 * pitch;
                    float2 cell = floor((px - offset) / pitch);
                    [unroll] for (int y = -1; y <= 1; y++)
                    [unroll] for (int x = -1; x <= 1; x++)
                    {
                        float2 id = cell + float2(x, y) + grid * 131.0;
                        float2 centre = (cell + float2(x, y) + 0.15 + 0.7 * Hash22(id)) * pitch + offset;
                        float a = (Noise2(centre / (pitch * 7.0)) - 0.5) * 3.2 + 0.7 + (Hash21(id + 3.0) - 0.5) * 0.5;
                        float2 d = px - centre;
                        float2 local = float2(d.x * cos(a) + d.y * sin(a), -d.x * sin(a) + d.y * cos(a));
                        float e = (local.x * local.x) / (halfLength * halfLength) + (local.y * local.y) / (halfWidth * halfWidth);
                        float priority = Hash21(id + 71.0);
                        if (e < 1.0 && priority > bestPriority)
                        {
                            bestPriority = priority;
                            bestCentre = centre;
                            bestLocal = local / float2(halfLength, halfWidth);
                            bestId = id;
                        }
                    }
                }
                if (bestPriority < 0) return under;
                float3 c = Source(clamp(bestCentre * _ScreenSize.zw, 0.001, 0.999));
                // bristles: streaks along the stroke, a lighter ridge and darker grooves, fading at the stroke's ends
                float bristle = Noise2(float2(bestLocal.x * 1.5, bestLocal.y * 7.0) + bestId * 3.1) - 0.5;
                c *= 1.0 + bristle * 0.35 * (1.0 - bestLocal.x * bestLocal.x * 0.5) + (Hash21(bestId + 29.0) - 0.5) * 0.12;
                return lerp(under, c, _Strokes);
            }

            // pointillist dabs: two jittered grids of round (or stretched) dabs, each the scene colour at its centre moved
            // a little in lightness and hue (broken colour, _DotsHue), with the paper between them
            float3 Dabs(float2 px, float3 under)
            {
                float pitch = max(_DotsPitch * _ScreenSize.y / 1080.0, 2.0);
                float bestD = 1e9;
                float2 bestCentre = 0, bestId = 0;
                [unroll] for (int grid = 0; grid < 2; grid++)
                {
                    float2 offset = grid * 0.5 * pitch;
                    float2 cell = floor((px - offset) / pitch);
                    [unroll] for (int y = -1; y <= 1; y++)
                    [unroll] for (int x = -1; x <= 1; x++)
                    {
                        float2 id = cell + float2(x, y) + grid * 97.0;
                        float2 centre = (cell + float2(x, y) + 0.2 + 0.6 * Hash22(id)) * pitch + offset;
                        float a = Hash21(id + 13.0) * 0.6 - 0.3;           // a small tilt per dab
                        float2 d = px - centre;
                        d = float2(d.x * cos(a) - d.y * sin(a), d.x * sin(a) + d.y * cos(a));
                        d.x /= max(_DotsStretch, 0.25);
                        float r = pitch * (0.42 + 0.18 * Hash21(id + 5.0));
                        float dist = length(d) / r;
                        if (dist < 1.0 && dist < bestD) { bestD = dist; bestCentre = centre; bestId = id; }
                    }
                }
                if (bestD > 1.0) return lerp(under, _PaperColor.rgb, _Dots * 0.6);
                float3 c = Source(clamp(bestCentre * _ScreenSize.zw, 0.001, 0.999));
                float3 lab = OkLab(c);
                float h = (Hash21(bestId + 41.0) - 0.5) * 1.6 * _DotsHue;            // hue turn, radians
                lab.yz = float2(lab.y * cos(h) - lab.z * sin(h), lab.y * sin(h) + lab.z * cos(h)) * (1.0 + 0.25 * _DotsHue);
                lab.x *= 0.88 + 0.24 * Hash21(bestId + 29.0) * (0.35 + _DotsHue);     // each dab lighter or darker
                return lerp(under, FromOkLab(lab), _Dots);
            }

            float EdgeAt(float2 uv, float2 offset, float dc, float3 nc)
            {
                float2 a = uv + offset, b = uv - offset;
                float da = EyeDepth(a), db = EyeDepth(b);
                // the second difference of 1/depth: zero across any flat surface, large at silhouettes
                float lap = abs(1.0 / da + 1.0 / db - 2.0 / dc) * dc;
                // far away a pixel spans metres and the floor itself bends the second difference: the bar rises with distance
                float depthEdge = saturate((lap - 0.015 - dc * 0.002) * 40.0) * _OutlineDepth;
                // creases only where all three samples are surfaces (the sky writes no normal)
                float far = _ProjectionParams.z * 0.98;
                float normalEdge = 0;
                if (dc < far && da < far && db < far)
                {
                    float3 na = SampleSceneNormals(a), nb = SampleSceneNormals(b);
                    float crease = 1.0 - min(dot(nc, na), dot(nc, nb));
                    normalEdge = saturate((crease - 0.2) * 8.0) * _OutlineNormal;
                }
                return max(depthEdge, normalEdge);
            }

            half4 Frag(Varyings input) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(input);
                float2 uv = input.texcoord;
                float2 screen = _ScreenSize.xy;
                float2 px = uv * screen;
                float block = 1.0;
                float2 cell = px;
                if (_Pixel > 0.5)
                {
                    block = max(1.0, round(screen.y / _Pixel));
                    cell = floor(px / block);
                    px = (cell + 0.5) * block;
                    uv = px / screen;
                }
                float2 texel = block / screen;
                float scale = screen.y / 1080.0;

                float2 uvw = uv;
                if (_Wobble > 0)
                    uvw += (float2(Noise2(px * 0.035), Noise2(px * 0.035 + 41.0)) - 0.5) * 2.0 * _Wobble * scale / screen;

                float3 c = _Pixel > 0.5 ? SourcePoint(uv) : Source(uvw);

                if (_TiltShift > 0)
                {
                    float band = saturate(abs(uv.y - 0.5) * 2.0 - 0.25) / 0.75;
                    float radius = band * band * _TiltShift * 10.0 * scale;
                    if (radius > 0.5)
                    {
                        float3 sum = c;
                        [unroll] for (int k = 0; k < 12; k++)
                        {
                            float a = k * 0.5235988;
                            float2 o = float2(cos(a), sin(a)) * radius * (k % 2 == 0 ? 1.0 : 0.55);
                            sum += Source(uvw + o / screen);
                        }
                        c = sum / 13.0;
                    }
                }

                if (_Kuwahara > 0.5)
                    c = Kuwahara(uvw, min(_Kuwahara, 8.0) * scale * texel);
                if (_Strokes > 0)
                    c = Strokes(px, c);
                if (_Dots > 0)
                    c = Dabs(px, c);

                if (_Posterise > 0.5)
                {
                    float3 g = LinearToSRGB(saturate(c));
                    g = floor(g * _Posterise + 0.5) / _Posterise;
                    c = SRGBToLinear(g);
                }

                float lum = Luminance(LinearToSRGB(saturate(c)));
                // print marks stay off the sky (the far plane): a comic sky is clean paper or flat colour
                float sky = (_Halftone > 0 || _Hatch > 0) && EyeDepth(uv) > _ProjectionParams.z * 0.98 ? 1.0 : 0.0;
                if (_Threshold > 0)
                {
                    float3 lab = OkLab(c);
                    float3 two = lum > _ThresholdLevel ? float3(1, 1, 1) : float3(0, 0, 0);
                    float keep = 0;
                    float3 keyColour = 0;
                    [unroll] for (int k = 0; k < 4; k++)
                    {
                        if (k >= (int)_KeyCount) break;
                        float4 key = k == 0 ? _Key0 : k == 1 ? _Key1 : k == 2 ? _Key2 : _Key3;
                        float3 kl = (k == 0 ? _KeyLab0 : k == 1 ? _KeyLab1 : k == 2 ? _KeyLab2 : _KeyLab3).xyz;
                        // same hue family and clearly coloured: the key colour stays
                        float chroma = length(lab.yz);
                        float hueMatch = dot(normalize(lab.yz + 1e-5), normalize(kl.yz + 1e-5));
                        if (chroma > 0.06 && hueMatch > 0.85) { keep = 1; keyColour = key.rgb; }
                    }
                    c = lerp(c, keep > 0.5 ? keyColour : two, _Threshold);
                }

                if (_Halftone > 0 && sky < 0.5)
                {
                    float pitch = max(_HalftonePitch * scale, 2.0);
                    float a = radians(_HalftoneAngle);
                    float2 r = float2(px.x * cos(a) - px.y * sin(a), px.x * sin(a) + px.y * cos(a)) / pitch;
                    float2 f = frac(r) - 0.5;
                    // dots in the mid tones and darks only: lit flats (lightness above 0.65) stay clean
                    float darkness = saturate((0.65 - lum) / 0.65);
                    float radius = sqrt(darkness) * 0.62;
                    float soft = _Threshold > 0 ? 0.0 : 0.06;           // two-value styles: hard dot edges, no grey
                    float dotMask = 1.0 - smoothstep(radius - soft - 1e-4, radius + soft, length(f));
                    c = lerp(c, _HalftoneColor.rgb, dotMask * _Halftone * step(0.05, darkness));
                }

                if (_Hatch > 0 && sky < 0.5)
                {
                    // engraved lines that swell with the tone: one direction in the mid tones, a cross in the darks,
                    // a third set in the deepest shadow; anti-aliased, so a later threshold keeps them clean
                    float pitch = max(_HatchPitch * scale, 3.0);
                    float darkness = saturate(1.0 - lum);
                    float d1 = abs(frac((px.x + px.y) / (pitch * 1.41421)) - 0.5) * pitch;
                    float d2 = abs(frac((px.x - px.y) / (pitch * 1.41421)) - 0.5) * pitch;
                    float d3 = abs(frac(px.y / pitch) - 0.5) * pitch;
                    float w1 = saturate((darkness - 0.15) * 1.6) * pitch * 0.42;
                    float w2 = saturate((darkness - 0.45) * 1.8) * pitch * 0.38;
                    float w3 = saturate((darkness - 0.75) * 3.0) * pitch * 0.35;
                    float ink = 1.0 - smoothstep(w1 - 0.6, w1 + 0.6, d1);
                    ink = max(ink, 1.0 - smoothstep(w2 - 0.6, w2 + 0.6, d2));
                    ink = max(ink, 1.0 - smoothstep(w3 - 0.6, w3 + 0.6, d3));
                    c = lerp(c, _HatchColor.rgb, saturate(ink) * _Hatch);
                }

                float edge = 0;
                if (_Outline > 0)
                {
                    float dc = EyeDepth(uvw);
                    float3 nc = SampleSceneNormals(uvw);
                    float w = max(_Outline * scale, 1.0);
                    float fade = 1.0 - _OutlineFade * saturate(dc / 60.0);
                    w *= lerp(0.5, 1.0, fade);
                    float2 step1 = _Pixel > 0.5 ? texel : w / screen;
                    edge = max(EdgeAt(uvw, float2(step1.x, 0), dc, nc), EdgeAt(uvw, float2(0, step1.y), dc, nc));
                    edge = max(edge, EdgeAt(uvw, step1 * 0.7071, dc, nc) * 0.9);
                    edge = max(edge, EdgeAt(uvw, float2(step1.x, -step1.y) * 0.7071, dc, nc) * 0.9);
                    edge = saturate(edge) * lerp(0.35, 1.0, fade);
                    if (_Pixel > 0.5 || _Threshold > 0) edge = step(0.5, edge);
                }
                if (_EdgesOnly > 0)
                    c = lerp(c, _PaperColor.rgb, _EdgesOnly);
                if (edge > 0)
                {
                    float3 lineColour = _OutlineColor.rgb;
                    if (_OutlineInvert > 0.5) lineColour = Luminance(LinearToSRGB(saturate(c))) < 0.5 ? float3(1, 1, 1) : float3(0, 0, 0);
                    c = lerp(c, lineColour, edge * _OutlineColor.a);
                }

                if (_EdgeDarken > 0)
                {
                    float3 cx = Source(uvw + float2(texel.x * 2.0, 0)), cy = Source(uvw + float2(0, texel.y * 2.0));
                    float grad = length(cx - c) + length(cy - c);
                    c *= 1.0 - saturate(grad * 2.0) * _EdgeDarken;
                }

                if (_Paper > 0)
                {
                    float2 p = px / (max(_PaperScale, 0.05) * scale);
                    float grain = Fbm(p * 0.35) * 0.6 + Noise2(p * 1.7) * 0.4;
                    float3 paper = _PaperColor.rgb * (0.86 + 0.28 * grain);
                    c = lerp(c, c * paper, _Paper);
                }

                if (_PaletteMode > 0.5 && _PaletteCount > 0.5)
                {
                    float3 lab = OkLab(c);
                    int count = (int)_PaletteCount;
                    float lo = _PaletteLoHi.x, hi = _PaletteLoHi.y;
                    // the ordered dither spans the lightness step between neighbouring palette colours, so a 1-bit
                    // palette dithers every mid tone and a 16-colour one only blends neighbours
                    if (_Dither > 0)
                        lab.x += (Bayer4(cell) - 0.5) * _Dither * (hi - lo) / max(count - 1.0, 1.0);
                    float3 best = _P0.rgb;
                    if (_PaletteMode < 1.5)
                    {
                        float bestD = 1e9;
                        FORGE_NEAREST(0) FORGE_NEAREST(1) FORGE_NEAREST(2) FORGE_NEAREST(3)
                        FORGE_NEAREST(4) FORGE_NEAREST(5) FORGE_NEAREST(6) FORGE_NEAREST(7)
                        FORGE_NEAREST(8) FORGE_NEAREST(9) FORGE_NEAREST(10) FORGE_NEAREST(11)
                        FORGE_NEAREST(12) FORGE_NEAREST(13) FORGE_NEAREST(14) FORGE_NEAREST(15)
                    }
                    else
                    {
                        // by brightness through the palette, darkest first (RenderPackSetup sorts it)
                        float t = saturate((lab.x - lo) / max(hi - lo, 1e-3));
                        int index = (int)min(floor(t * count), count - 1);
                        FORGE_PICK(0) FORGE_PICK(1) FORGE_PICK(2) FORGE_PICK(3) FORGE_PICK(4) FORGE_PICK(5) FORGE_PICK(6) FORGE_PICK(7)
                        FORGE_PICK(8) FORGE_PICK(9) FORGE_PICK(10) FORGE_PICK(11) FORGE_PICK(12) FORGE_PICK(13) FORGE_PICK(14) FORGE_PICK(15)
                    }
                    c = best;
                }

                if (_Glyphs > 0.5)
                {
                    float cw = screen.x / _Glyphs, ch = cw * 1.6;
                    float2 g = floor(px / float2(cw, ch));
                    float2 centre = (g + 0.5) * float2(cw, ch);
                    float3 cc = Source(centre / screen);
                    float gl = Luminance(LinearToSRGB(saturate(cc)));
                    int index = (int)min(floor(gl * 10.0), 9.0);
                    float2 f = (px - g * float2(cw, ch)) / float2(cw, ch);
                    f = (f - float2(0.12, 0.1)) / float2(0.76, 0.8);
                    float on = Glyph(index, f);
                    c = on * _GlyphColor.rgb;
                }

                if (_Scanlines > 0)
                {
                    float row = _Pixel > 0.5 ? fmod(floor(input.texcoord.y * screen.y), block) : fmod(floor(input.texcoord.y * screen.y), 2.0);
                    float dark = _Pixel > 0.5 ? (block >= 2.0 && row < 1.0) : row > 0.5;
                    c *= 1.0 - dark * _Scanlines;
                }

                return half4(c, 1);
            }
            ENDHLSL
        }
    }
}
