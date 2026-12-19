// ForgeDecals' safe defaults in play: the box sized to the surface, no overlap on one plane (merge or move off), a
// decal on another plane left alone, and the same placement turned the same way every time.
using System.Collections;
using System.Linq;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.Rendering.Universal;
using UnityEngine.TestTools;

namespace __PROJECT__.Decals.Tests
{
    public class ForgeDecalsTests
    {
        Material material;

        [SetUp]
        public void SetUp()
        {
            foreach (var d in ForgeDecal.All.ToList()) Object.DestroyImmediate(d.gameObject);
            material = new Material(Shader.Find("Shader Graphs/Decal") ?? Shader.Find("Universal Render Pipeline/Unlit"));
        }

        [TearDown]
        public void TearDown()
        {
            foreach (var d in ForgeDecal.All.ToList()) Object.DestroyImmediate(d.gameObject);
            Object.Destroy(material);
        }

        DecalProjector Put(Vector3 p, Vector3 n, float size, int seed = 1) =>
            ForgeDecals.Place(p, n, material, size, "splat", true, null, seed, 0.02f);

        [UnityTest]
        public IEnumerator BoxIsSizedToTheSurface()
        {
            var dp = Put(Vector3.zero, Vector3.up, 0.6f);
            yield return null;
            var fd = dp.GetComponent<ForgeDecal>();
            Assert.That(dp.size.z, Is.InRange(ForgeDecals.MinDepth, ForgeDecals.MaxDepth));
            Assert.That(dp.size.z, Is.LessThanOrEqualTo(dp.size.x));
            Assert.That(dp.scaleMode, Is.EqualTo(DecalScaleMode.ScaleInvariant));
            // the surface lies inside the box, a safe distance from both faces
            var front = fd.front;
            var back = dp.size.z - front;
            Assert.That(front, Is.GreaterThan(0.02f));
            Assert.That(back, Is.GreaterThan(0.02f));
            Assert.That((fd.Point - Vector3.zero).magnitude, Is.LessThan(1e-4f));
            Assert.That(Vector3.Angle(fd.Normal, Vector3.up), Is.LessThan(0.01f));
            Assert.That(dp.endAngleFade, Is.LessThan(90f));
        }

        [UnityTest]
        public IEnumerator OneOnTopOfAnotherMerges()
        {
            var a = Put(Vector3.zero, Vector3.up, 0.5f);
            var b = Put(new Vector3(0.05f, 0f, 0f), Vector3.up, 0.5f);
            yield return null;
            Assert.That(b, Is.SameAs(a));
            Assert.That(ForgeDecal.All.Count, Is.EqualTo(1));
            Assert.That(a.size.x, Is.GreaterThanOrEqualTo(0.5f));
        }

        [UnityTest]
        public IEnumerator OneAtTheEdgeMovesOffOrMerges()
        {
            Put(Vector3.zero, Vector3.up, 0.5f);
            Put(new Vector3(0.6f, 0f, 0f), Vector3.up, 0.4f);
            yield return null;
            var all = ForgeDecal.All.ToList();
            for (var i = 0; i < all.Count; i++)
            for (var j = i + 1; j < all.Count; j++)
            {
                var gap = Vector3.Distance(all[i].Point, all[j].Point) - all[i].Radius - all[j].Radius;
                Assert.That(gap, Is.GreaterThanOrEqualTo(0f), "two decals overlap on one plane");
            }
        }

        [UnityTest]
        public IEnumerator AnotherPlaneIsLeftAlone()
        {
            Put(Vector3.zero, Vector3.up, 0.5f);
            Put(new Vector3(0f, 0.3f, 0.2f), Vector3.back, 0.5f);      // a wall beside it
            Put(new Vector3(0.1f, 0.5f, 0f), Vector3.up, 0.5f);        // a table top above it
            yield return null;
            Assert.That(ForgeDecal.All.Count, Is.EqualTo(3));
        }

        [UnityTest]
        public IEnumerator SamePlacementSameTurn()
        {
            var a = Put(new Vector3(3f, 0f, 1f), Vector3.up, 0.4f, 0);
            var turn = a.GetComponent<ForgeDecal>().turn;
            Object.DestroyImmediate(a.gameObject);
            var b = Put(new Vector3(3f, 0f, 1f), Vector3.up, 0.4f, 0);
            yield return null;
            Assert.That(b.GetComponent<ForgeDecal>().turn, Is.EqualTo(turn));
        }
    }
}
