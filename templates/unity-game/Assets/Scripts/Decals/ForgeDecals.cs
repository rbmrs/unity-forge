// Blood and gore decals with safe defaults (forge-models, "Decals and gore"), in edit mode (an editor step) and in play:
//   ForgeDecals.Place(point, normal, "splat", size: 0.6f, surface: wall.transform)
//   ForgeDecals.PlaceOnHit(raycastHit, "spatter")
// Kinds come from the game's decal set (Assets/Art/Decals/Resources/ForgeDecals.asset, made by the editor step
// DecalSetup.Apply): splat, spatter, pool, drip, smear, gore. Each kind's material has its own draw order, its texture
// is mipmapped (with a transparent border mip), clamped and sRGB, and its colour was measured on screen through the art
// style's grade (DecalSetup), so it stays red.
// What Place does for you:
//   - a URP DecalProjector sized to the surface: the box reaches FrontFor (relief + 1.37 cm, at least 3.37 cm) in front of
//     the surface and BackFor (a fifth of the footprint plus the relief, 3 to 25 cm) behind it, never a thin slab whose
//     face lies on the surface (that face flickers), never a deep box that paints through a wall or onto the floor below
//   - angle fade from 55 to 80 degrees, so the decal does not streak down a perpendicular wall or show on a back face
//   - no two decals of one draw order overlap on one plane (their order would flip from frame to frame): a decal whose
//     centre falls inside another one's footprint grows that one instead (merge, and the grown one takes in every
//     neighbour it then meets, or does not grow past MaxMergedSize); one that only touches the edge moves off it, by no
//     more than its own radius, else it merges too. Kinds with different draw orders (gore on a pool) may overlap: the
//     order between them is fixed
//   - the box is never deeper than the footprint (DecalCheck's "deep"): the smallest decal is MinSize
//   - deterministic: the turn about the normal comes from `seed` (or the point)
using System;
using UnityEngine;
using UnityEngine.Rendering.Universal;

namespace __PROJECT__.Decals
{
    public static class ForgeDecals
    {
        /// <summary>The check (DecalCheck) fails a projector thinner than this: its box cannot hold the surface.</summary>
        public const float MinDepth = 0.02f;
        /// <summary>The check fails a projector deeper than this (or deeper than its footprint).</summary>
        public const float MaxDepth = 0.5f;
        /// <summary>Two decals are on one plane within this angle and this distance.</summary>
        public const float CoplanarDegrees = 10f, CoplanarDistance = 0.03f;
        /// <summary>The gap left between a moved decal and the one it touched, and the largest merged footprint.</summary>
        public const float Gap = 0.01f, MaxMergedSize = 3f;
        /// <summary>The smallest footprint: its box still holds FrontFor in front and 2 cm behind the surface.</summary>
        public const float MinSize = 0.08f;
        public const float StartAngleFade = 55f, EndAngleFade = 80f, DrawDistance = 60f;

        static ForgeDecalSet cached;

        /// <summary>The game's decal set (Resources/ForgeDecals), or null before DecalSetup.Apply ran.</summary>
        public static ForgeDecalSet Set
        {
            get
            {
                if (cached == null) cached = Resources.Load<ForgeDecalSet>(ForgeDecalSet.ResourceName);
                return cached;
            }
            set => cached = value;
        }

        /// <summary>The box's reach in front of the surface: the relief plus 1.37 cm, at least 3.37 cm. The odd millimetres
        /// keep a box face off geometry built on a 1 cm or 10 cm grid (a kerb, a ground patch): a face on a surface flickers.</summary>
        public static float FrontFor(float relief) => Mathf.Max(0.0337f, relief + 0.0137f);

        /// <summary>The box's reach behind the surface: a fifth of the footprint (3 to 25 cm) plus the relief, plus 0.71 cm.</summary>
        public static float BackFor(float size, float relief) => Mathf.Clamp(0.2f * size, 0.03f, 0.25f) + relief + 0.0071f;

        /// <summary>A decal of `kind` on the surface at `point` facing `normal`. `size` <= 0: the kind's own size.
        /// `relief`: how far the surface's bumps stand out (a flat wall 0.02, rubble 0.1). Returns the projector placed,
        /// or the one it merged into; null when the set or the kind is missing (logged).</summary>
        public static DecalProjector Place(Vector3 point, Vector3 normal, string kind, float size = -1f,
                                           Transform surface = null, int seed = 0, float relief = 0.02f)
        {
            var s = Set;
            var k = s != null ? s.Find(kind) : null;
            if (k == null || k.material == null)
            {
                Debug.LogError(s == null ? "ForgeDecals: no decal set (run the editor step DecalSetup.Apply)"
                                         : $"ForgeDecals: no kind \"{kind}\" in the decal set");
                return null;
            }
            return Place(point, normal, k.material, size > 0f ? size : k.size, kind, k.spin, surface, seed, relief);
        }

        /// <summary>Place at a raycast hit, on the collider it hit.</summary>
        public static DecalProjector PlaceOnHit(RaycastHit hit, string kind, float size = -1f, int seed = 0, float relief = 0.02f) =>
            Place(hit.point, hit.normal, kind, size, hit.collider != null ? hit.collider.transform : null, seed, relief);

        /// <summary>The same with any decal material (its draw order is the material's own).</summary>
        public static DecalProjector Place(Vector3 point, Vector3 normal, Material material, float size, string kind,
                                           bool spin, Transform surface, int seed, float relief)
        {
            if (material == null) throw new ArgumentNullException(nameof(material));
            var n = normal.sqrMagnitude > 1e-8f ? normal.normalized : Vector3.up;
            size = Mathf.Clamp(size, MinSize, MaxMergedSize);
            relief = Mathf.Clamp(relief, 0f, 0.2f);
            var order = Order(material);
            var p = point;
            var r = size * 0.7072f;
            for (var pass = 0; pass < 4; pass++)
            {
                var hit = Touching(p, n, r, order, null);
                if (hit == null) break;
                var away = InPlane(p - hit.Point, n);
                var d = away.magnitude;
                if (d < hit.Radius * 0.5f || pass == 3) return Merge(hit, p, r).Projector;
                var moved = hit.Point + away / d * (hit.Radius + r + Gap);
                moved -= n * Vector3.Dot(moved - point, n);                       // stay on the surface's plane
                if ((moved - point).magnitude > r) return Merge(hit, p, r).Projector;
                p = moved;
            }

            var go = new GameObject("Decal_" + kind);
            if (surface != null) go.transform.SetParent(surface, true);
            var dp = go.AddComponent<DecalProjector>();
            dp.material = material;
            dp.scaleMode = DecalScaleMode.ScaleInvariant;
            dp.startAngleFade = StartAngleFade;
            dp.endAngleFade = EndAngleFade;
            dp.drawDistance = DrawDistance;
            dp.fadeScale = 0.9f;
            dp.fadeFactor = 1f;
            var fd = go.AddComponent<ForgeDecal>();
            fd.surface = surface;
            fd.kind = kind;
            var turn = spin ? Turn(seed, p) : 0f;
            Fit(fd, p, n, size, relief, turn);
            return dp;
        }

        /// <summary>A decal material's draw order (URP's `_DrawOrder`; 0 without one).</summary>
        public static float Order(Material m) => m != null && m.HasProperty("_DrawOrder") ? m.GetFloat("_DrawOrder") : 0f;

        /// <summary>The decal of draw order `order` on the plane through `p` (normal `n`) whose footprint meets a circle of
        /// radius `r` at `p`.</summary>
        public static ForgeDecal Touching(Vector3 p, Vector3 n, float r, float order, ForgeDecal except)
        {
            foreach (var d in ForgeDecal.All)
            {
                if (d == null || d == except || !Coplanar(d, p, n)) continue;
                if (Order(d.Projector.material) != order) continue;
                if (InPlane(d.Point - p, n).magnitude < d.Radius + r) return d;
            }
            return null;
        }

        public static bool Coplanar(ForgeDecal d, Vector3 p, Vector3 n) =>
            Vector3.Angle(d.Normal, n) < CoplanarDegrees && Mathf.Abs(Vector3.Dot(d.Point - p, n)) < CoplanarDistance;

        static Vector3 InPlane(Vector3 v, Vector3 n) => v - n * Vector3.Dot(v, n);

        /// <summary>The smallest circle (on the plane of normal n) round two circles.</summary>
        static void Enclose(Vector3 c1, float r1, Vector3 c2, float r2, Vector3 n, out Vector3 c, out float r)
        {
            var v = InPlane(c2 - c1, n);
            var d = v.magnitude;
            if (r1 >= d + r2) { c = c1; r = r1; return; }
            if (r2 >= d + r1) { c = c1 + v; r = r2; return; }
            r = (d + r1 + r2) * 0.5f;
            c = c1 + v / d * (r - r1);
        }

        /// <summary>`into` grows to cover a circle of radius r at p as well, and every decal of its draw order on its plane
        /// that the grown footprint then meets (those are removed), until nothing more is met. When that would pass
        /// MaxMergedSize, `into` stays as it was (the new mark is taken in by it): a merge never makes an overlap.</summary>
        static ForgeDecal Merge(ForgeDecal into, Vector3 p, float r)
        {
            var n = into.Normal;
            var order = Order(into.Projector.material);
            Enclose(into.Point, into.Radius, p, r, n, out var c, out var R);
            if (R <= into.Radius + 1e-5f) return into;                        // already covered
            var absorbed = new System.Collections.Generic.List<ForgeDecal>();
            for (var guard = 0; guard < 64; guard++)
            {
                if (R > MaxMergedSize * 0.7072f) return into;
                ForgeDecal other = null;
                foreach (var d in ForgeDecal.All)
                {
                    if (d == null || d == into || absorbed.Contains(d) || !Coplanar(d, c, n) || Order(d.Projector.material) != order) continue;
                    if (InPlane(d.Point - c, n).magnitude < d.Radius + R) { other = d; break; }
                }
                if (other == null) break;
                absorbed.Add(other);
                Enclose(c, R, other.Point, other.Radius, n, out c, out R);
            }
            foreach (var d in absorbed) Remove(d);
            var relief = Mathf.Max(0f, into.front - 0.0137f);
            Fit(into, c, n, R / 0.7072f, relief, into.turn);
            return into;
        }

        static void Remove(ForgeDecal d)
        {
            d.gameObject.SetActive(false);                                    // leaves ForgeDecal.All at once
            if (Application.isPlaying) UnityEngine.Object.Destroy(d.gameObject);
            else UnityEngine.Object.DestroyImmediate(d.gameObject);
        }

        /// <summary>Puts the projector's box on the surface: FrontFor in front, BackFor behind (the whole box never deeper
        /// than the footprint nor MaxDepth, at least 2 cm behind), the footprint `size`.</summary>
        public static void Fit(ForgeDecal fd, Vector3 point, Vector3 normal, float size, float relief, float turn)
        {
            var n = normal.normalized;
            size = Mathf.Max(size, MinSize);
            var depth = Mathf.Min(FrontFor(relief) + BackFor(size, relief), MaxDepth, size);
            var front = Mathf.Min(FrontFor(relief), depth - 0.02f);
            var up = Mathf.Abs(n.y) > 0.9f ? Vector3.forward : Vector3.up;   // on a wall the texture's top is up (drips run down)
            var rot = Quaternion.LookRotation(-n, up) * Quaternion.AngleAxis(turn, Vector3.forward);
            fd.transform.SetPositionAndRotation(point + n * front, rot);
            var dp = fd.Projector;
            dp.size = new Vector3(size, size, depth);
            dp.pivot = new Vector3(0f, 0f, depth * 0.5f);                    // the box runs from the projector into the surface
            fd.size = size;
            fd.depth = depth;
            fd.front = front;
            fd.turn = turn;
        }

        static float Turn(int seed, Vector3 p)
        {
            var h = seed != 0 ? seed : Mathf.RoundToInt(p.x * 7919f) ^ Mathf.RoundToInt(p.y * 104729f) ^ Mathf.RoundToInt(p.z * 1299709f);
            return new System.Random(h).Next(0, 360);
        }
    }
}
