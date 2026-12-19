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
        public IEnumerator SmallDecalIsNoDeeperThanItsFootprint()
        {
            var dp = Put(Vector3.zero, Vector3.up, 0.03f);
            yield return null;
            Assert.That(dp.size.x, Is.GreaterThanOrEqualTo(ForgeDecals.MinSize));
            Assert.That(dp.size.z, Is.LessThanOrEqualTo(dp.size.x));
            Assert.That(dp.size.z - dp.GetComponent<ForgeDecal>().front, Is.GreaterThanOrEqualTo(0.02f - 1e-5f));
        }

        [UnityTest]
        public IEnumerator AGrownDecalTakesInItsNeighbours()
        {
            // a row of decals just apart, then one in the middle that grows a merge across them
            for (var i = 0; i < 4; i++) Put(new Vector3(i * 0.75f, 0f, 0f), Vector3.up, 0.5f, i + 1);
            Put(new Vector3(1.1f, 0f, 0.05f), Vector3.up, 0.5f, 9);
            yield return null;
            AssertNoOverlap();
        }

        [UnityTest]
        public IEnumerator OtherDrawOrdersMayOverlap()
        {
            var other = new Material(material);
            if (!other.HasProperty("_DrawOrder")) { Object.Destroy(other); Assert.Ignore("no decal shader in this test run"); }
            other.SetFloat("_DrawOrder", ForgeDecals.Order(material) + 3f);
            var pool = Put(Vector3.zero, Vector3.up, 0.8f);
            var gore = ForgeDecals.Place(new Vector3(0.1f, 0f, 0f), Vector3.up, other, 0.4f, "gore", true, null, 2, 0.02f);
            yield return null;
            Assert.That(gore, Is.Not.SameAs(pool));
            Assert.That(ForgeDecal.All.Count, Is.EqualTo(2));
            Assert.That((gore.GetComponent<ForgeDecal>().Point - new Vector3(0.1f, 0f, 0f)).magnitude, Is.LessThan(1e-3f));
            Object.Destroy(other);
        }

        void AssertNoOverlap()
        {
            var all = ForgeDecal.All.ToList();
            for (var i = 0; i < all.Count; i++)
            for (var j = i + 1; j < all.Count; j++)
            {
                if (ForgeDecals.Order(all[i].Projector.material) != ForgeDecals.Order(all[j].Projector.material)) continue;
                var gap = Vector3.Distance(all[i].Point, all[j].Point) - all[i].Radius - all[j].Radius;
                Assert.That(gap, Is.GreaterThanOrEqualTo(-1e-4f), "two decals of one draw order overlap on one plane");
            }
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
