// Procedural blood and gore decal textures (generated here, so CC0 by construction: no download, no licence to track).
// Each is square, RGB the blood colour shaded by thickness (thicker is darker, clots darker still), A the shape with
// a 1.5-pixel soft edge and a transparent border of 1/32 of the side, so a clamped texture and its mips never smear
// the edge texel across the projector box.
//   splat    a hit: a ragged blob, spikes thrown outward, satellite drops       (floors, walls, props)
//   spatter  a spray of small drops, elongated away from the centre
//   pool     a wide, thick puddle (floors)
//   drip     runs from a band at the top down the texture (walls: ForgeDecals keeps the texture's top up)
//   smear    a dragged streak along the texture's x
//   gore     a splat with dark clots and chunks
using System;
using UnityEngine;

namespace __PROJECT__.EditorTools.Decals
{
    public static class DecalTextures
    {
        public static readonly string[] Kinds = { "splat", "spatter", "pool", "drip", "smear", "gore" };

        /// <summary>The kind's pixels (row 0 at the bottom, as Texture2D.SetPixels32 takes them).</summary>
        public static Color32[] Make(string kind, Color albedo, int px, int seed)
        {
            var rnd = new System.Random(seed);
            var shape = Shape(kind, rnd);
            var outp = new Color32[px * px];
            var border = px / 32f;
            var aa = 1.5f / px * 2f;                                // the soft edge in [-1, 1] units
            for (var y = 0; y < px; y++)
            for (var x = 0; x < px; x++)
            {
                var u = (x + 0.5f) / px * 2f - 1f;
                var v = (y + 0.5f) / px * 2f - 1f;
                var edgeDist = Mathf.Min(Mathf.Min(x, px - 1 - x), Mathf.Min(y, px - 1 - y));
                float sd, thick, clot;
                shape(u, v, out sd, out thick, out clot);
                var a = Mathf.Clamp01(0.5f - sd / aa);
                if (edgeDist < border) a = 0f;
                else if (edgeDist < border + 2f) a *= (edgeDist - border) / 2f;
                var shade = Mathf.Lerp(1.05f, 0.72f, Mathf.Clamp01(thick)) * Mathf.Lerp(1f, 0.45f, Mathf.Clamp01(clot));
                shade *= 0.94f + 0.12f * Fbm(u * 9f + seed, v * 9f, 3);
                var c = albedo * shade;
                outp[y * px + x] = new Color(Mathf.Clamp01(c.r), Mathf.Clamp01(c.g), Mathf.Clamp01(c.b), a * 0.97f);
            }
            return outp;
        }

        delegate void ShapeFn(float u, float v, out float sd, out float thick, out float clot);

        /// <summary>A signed distance (negative inside, in [-1, 1] units), the thickness and the clot amount at (u, v).</summary>
        static ShapeFn Shape(string kind, System.Random rnd)
        {
            float R() => (float)rnd.NextDouble();
            var phase = R() * 100f;
            switch (kind)
            {
                case "pool":
                {
                    var lobes = Drops(rnd, 7, 0.35f, 0.62f, 0.12f, 0.22f, false);
                    return (float u, float v, out float sd, out float thick, out float clot) =>
                    {
                        var r = Mathf.Sqrt(u * u + v * v);
                        var th = Mathf.Atan2(v, u);
                        var edge = 0.6f * (1f + 0.14f * (Fbm(Mathf.Cos(th) * 2f + phase, Mathf.Sin(th) * 2f, 4) - 0.5f) * 2f);
                        sd = Mathf.Min(r - edge, lobes(u, v));
                        thick = Mathf.Clamp01(1f - r / Mathf.Max(edge, 0.01f)) * 0.9f;
                        clot = 0f;
                    };
                }
                case "spatter":
                {
                    var drops = Drops(rnd, 140, 0.05f, 0.88f, 0.008f, 0.035f, true);
                    return (float u, float v, out float sd, out float thick, out float clot) =>
                    {
                        sd = drops(u, v);
                        thick = 0.3f;
                        clot = 0f;
                    };
                }
                case "drip":
                {
                    var n = 6;
                    var xs = new float[n]; var ends = new float[n]; var ws = new float[n];
                    for (var i = 0; i < n; i++) { xs[i] = -0.7f + 1.4f * (i + 0.2f + 0.6f * R()) / n; ends[i] = -0.85f + 0.9f * R(); ws[i] = 0.025f + 0.03f * R(); }
                    return (float u, float v, out float sd, out float thick, out float clot) =>
                    {
                        // the band along the top, ragged
                        var band = Mathf.Abs(v - 0.68f) - (0.1f + 0.06f * Fbm(u * 4f + phase, 0.5f, 3)) ;
                        band = Mathf.Max(band, Mathf.Abs(u) - 0.82f);
                        sd = band;
                        for (var i = 0; i < n; i++)
                        {
                            if (v > 0.7f) continue;
                            var t = Mathf.InverseLerp(0.7f, ends[i], v);
                            var w = ws[i] * Mathf.Lerp(1f, 0.55f, t) + 0.006f * Fbm(v * 12f + i, phase, 2);
                            var line = v < ends[i] ? 9f : Mathf.Abs(u - xs[i] - 0.02f * Mathf.Sin(v * 7f + i)) - w;
                            var bead = Mathf.Sqrt((u - xs[i]) * (u - xs[i]) + (v - ends[i]) * (v - ends[i])) - ws[i] * 1.5f;
                            sd = Mathf.Min(sd, Mathf.Min(line, bead));
                        }
                        thick = Mathf.Clamp01(-sd * 12f) * 0.7f;
                        clot = 0f;
                    };
                }
                case "smear":
                    return (float u, float v, out float sd, out float thick, out float clot) =>
                    {
                        // round at the start (the hand came down), thinning to a dry tail at the end
                        var start = Mathf.Sqrt(Mathf.Clamp01(1f - Mathf.Pow(Mathf.Max(0f, -0.62f - u) / 0.24f, 2f)));
                        var half = 0.24f * start * (1f + 0.35f * (Fbm(u * 3f + phase, 0.2f, 3) - 0.5f)) * Mathf.Lerp(1f, 0.35f, Mathf.Clamp01((u + 0.2f) / 1.1f));
                        sd = Mathf.Max(Mathf.Abs(v) - half, Mathf.Abs(u) - 0.86f);
                        var streak = Fbm(v * 28f + phase, u * 1.5f, 2);
                        sd += (streak - 0.45f) * 0.06f * Mathf.Clamp01((u + 0.6f) / 1.4f);
                        thick = Mathf.Clamp01(1f - Mathf.Abs(v) / Mathf.Max(half, 0.01f)) * Mathf.Lerp(0.8f, 0.2f, Mathf.Clamp01((u + 0.8f) / 1.6f));
                        clot = 0f;
                    };
                default:   // splat, gore
                {
                    var gore = kind == "gore";
                    var spikes = 9 + rnd.Next(7);
                    var angles = new float[spikes]; var lengths = new float[spikes]; var widths = new float[spikes];
                    for (var i = 0; i < spikes; i++) { angles[i] = R() * Mathf.PI * 2f; lengths[i] = 0.5f + 0.38f * R(); widths[i] = 0.03f + 0.05f * R(); }
                    var sats = Drops(rnd, 26, 0.48f, 0.9f, 0.012f, 0.05f, true);
                    var chunks = gore ? Drops(rnd, 9, 0.05f, 0.4f, 0.03f, 0.07f, false) : null;
                    return (float u, float v, out float sd, out float thick, out float clot) =>
                    {
                        var r = Mathf.Sqrt(u * u + v * v);
                        var th = Mathf.Atan2(v, u);
                        var edge = 0.36f * (1f + 0.3f * (Fbm(Mathf.Cos(th) * 2.5f + phase, Mathf.Sin(th) * 2.5f, 4) - 0.5f) * 2f);
                        sd = r - edge;
                        for (var i = 0; i < spikes; i++)
                        {
                            var d = Mathf.DeltaAngle(th * Mathf.Rad2Deg, angles[i] * Mathf.Rad2Deg) * Mathf.Deg2Rad;
                            var across = Mathf.Abs(Mathf.Sin(d)) * r;
                            if (Mathf.Cos(d) < 0f) continue;
                            var t = Mathf.Clamp01(r / lengths[i]);
                            var w = widths[i] * (1f - t * 0.85f);
                            float tx = Mathf.Cos(angles[i]) * lengths[i] - u, ty = Mathf.Sin(angles[i]) * lengths[i] - v;
                            var s = r > lengths[i] ? Mathf.Sqrt(tx * tx + ty * ty) - 0.005f : across - w;
                            sd = Mathf.Min(sd, s);
                        }
                        sd = Mathf.Min(sd, sats(u, v));
                        thick = Mathf.Clamp01(1f - r / 0.4f);
                        clot = 0f;
                        if (gore)
                        {
                            var k = chunks(u, v);
                            clot = Mathf.Clamp01(-k * 40f) * 0.9f + Mathf.Clamp01((Fbm(u * 7f + phase, v * 7f, 3) - 0.58f) * 5f) * thick;
                            sd = Mathf.Min(sd, k);
                        }
                    };
                }
            }
        }

        /// <summary>`n` round (or, `stretch`, radially elongated) drops between radius r0 and r1 from the centre: the
        /// signed distance to the nearest.</summary>
        static Func<float, float, float> Drops(System.Random rnd, int n, float r0, float r1, float s0, float s1, bool stretch)
        {
            var px = new float[n]; var py = new float[n]; var rad = new float[n]; var ax = new float[n]; var ay = new float[n]; var el = new float[n];
            for (var i = 0; i < n; i++)
            {
                var a = (float)rnd.NextDouble() * Mathf.PI * 2f;
                var t = Mathf.Pow((float)rnd.NextDouble(), 0.7f);
                var r = Mathf.Lerp(r0, r1, t);
                px[i] = Mathf.Cos(a) * r; py[i] = Mathf.Sin(a) * r;
                rad[i] = Mathf.Lerp(s1, s0, t) * (0.6f + 0.8f * (float)rnd.NextDouble());
                ax[i] = Mathf.Cos(a); ay[i] = Mathf.Sin(a);
                el[i] = stretch ? 1f + 1.8f * t : 1f;
            }
            return (u, v) =>
            {
                var best = 9f;
                for (var i = 0; i < n; i++)
                {
                    float dx = u - px[i], dy = v - py[i];
                    var along = (dx * ax[i] + dy * ay[i]) / el[i];
                    var across = -dx * ay[i] + dy * ax[i];
                    var d = Mathf.Sqrt(along * along + across * across) - rad[i];
                    if (d < best) best = d;
                }
                return best;
            };
        }

        static float Hash(int x, int y)
        {
            unchecked
            {
                var h = x * 374761393 + y * 668265263;
                h = (h ^ (h >> 13)) * 1274126177;
                return ((h ^ (h >> 16)) & 0x7fffffff) / (float)int.MaxValue;
            }
        }

        static float Noise(float x, float y)
        {
            int xi = Mathf.FloorToInt(x), yi = Mathf.FloorToInt(y);
            float fx = x - xi, fy = y - yi;
            fx = fx * fx * (3f - 2f * fx); fy = fy * fy * (3f - 2f * fy);
            var a = Mathf.Lerp(Hash(xi, yi), Hash(xi + 1, yi), fx);
            var b = Mathf.Lerp(Hash(xi, yi + 1), Hash(xi + 1, yi + 1), fx);
            return Mathf.Lerp(a, b, fy);
        }

        /// <summary>Fractal value noise in [0, 1].</summary>
        public static float Fbm(float x, float y, int octaves)
        {
            float sum = 0f, amp = 0.5f, norm = 0f;
            for (var i = 0; i < octaves; i++)
            {
                sum += Noise(x, y) * amp;
                norm += amp;
                x *= 2.03f; y *= 2.03f; amp *= 0.5f;
            }
            return sum / norm;
        }
    }
}
