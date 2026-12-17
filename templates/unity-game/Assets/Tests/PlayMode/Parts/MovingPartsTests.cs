// The moving-part gate in play mode (forge-models). Every prefab under Assets/Art/Models is tried for what it carries:
//   HingedPart   opens through its range, then closes, its colliders never inside the rest of the asset (checked
//                with Physics.ComputePenetration every physics step), its events fire once each; a part saved open
//                starts open; a door stops (Blocked) at a CharacterController standing in its way and never moves it
//   VehicleRig   on flat ground, under full throttle for 4 s, drives forward at least 4 m, stays upright, and its
//                visual wheels turn; it holds its top speed; a full-steer turn at speed does not roll it
//   a tree       (a renderer with Forge/TreeWind): a terrain takes it as a tree prototype and places an instance
//                with nothing logged, while a prefab without a LOD Group is refused
//   LODGroup     with parts that drop out (interiors, glass): those renderers draw near and not far. This needs a
//                graphics device, which `forge.py test` does not start: the rendered proof for every game is
//                `forge.py step --method <Project>.EditorTools.Models.PartsCheck.Lod --render`; here the test is skipped.
// Results go to the log as "[forge] parts.<test> <prefab> ..." rows.
//   python3 Scripts/forge.py test --platform PlayMode
// The assembly compiles only with the Unity Test Framework (com.unity.test-framework, added by forge.py setup).
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.TestTools;

namespace __PROJECT__.Parts.Tests
{
    public class MovingPartsTests
    {
        const string None = "(none yet)";
        const string Root = "Assets/Art/Models";

        static IEnumerable<string> Find(System.Func<GameObject, bool> keep)
        {
#if UNITY_EDITOR
            var paths = UnityEditor.AssetDatabase.FindAssets("t:Prefab", new[] { Root })
                .Select(UnityEditor.AssetDatabase.GUIDToAssetPath)
                .Where(p => { var g = UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(p); return g != null && keep(g); })
                .OrderBy(p => p).ToArray();
            if (paths.Length > 0) return paths;
#endif
            return new[] { None };
        }

        static IEnumerable<string> Hinged() => Find(g => g.GetComponentInChildren<HingedPart>(true) != null);
        static IEnumerable<string> Doors() => Find(g => g.GetComponent<VehicleRig>() == null && g.GetComponentsInChildren<HingedPart>(true)
            .Any(h => Mathf.Abs(h.axis.y) > 0.9f && h.GetComponent<Rigidbody>() != null));
        static IEnumerable<string> Vehicles() => Find(g => g.GetComponent<VehicleRig>() != null);
        static IEnumerable<string> Trees() => Find(IsTree);
        static IEnumerable<string> Dropping() => Find(g => Dropped(g).Length > 0);

        static bool IsTree(GameObject g) => g.GetComponentsInChildren<Renderer>(true)
            .Any(r => r.sharedMaterials.Any(m => m != null && m.shader != null && m.shader.name == "Forge/TreeWind"));

        /// <summary>Renderers of LOD0 whose part (the mesh's parent) draws nothing in the last LOD: interiors, glass.</summary>
        static Renderer[] Dropped(GameObject g)
        {
            var group = g.GetComponent<LODGroup>();
            if (group == null || group.lodCount < 2) return new Renderer[0];
            var lods = group.GetLODs();
            var last = new HashSet<Transform>(lods[lods.Length - 1].renderers.Where(r => r != null).Select(r => r.transform.parent));
            return lods[0].renderers.Where(r => r != null && r.transform.parent != g.transform && !last.Contains(r.transform.parent)).ToArray();
        }

        static GameObject Load(string path)
        {
            if (path == None) Assert.Ignore("no such prefab under Assets/Art/Models yet: build one with models.py build");
#if UNITY_EDITOR
            return UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(path);
#else
            return null;
#endif
        }

        static void Row(string op, string path, string details) => Debug.Log($"[forge] parts.{op} {path} ok {details}");

        readonly List<Object> made = new List<Object>();

        [SetUp] public void Clock() => Time.captureDeltaTime = 1f / 60f;

        [TearDown]
        public void Clean()
        {
            Time.captureDeltaTime = 0f;
            foreach (var o in made) if (o != null) Object.Destroy(o);
            made.Clear();
        }

        GameObject Spawn(GameObject prefab, Vector3 at)
        {
            var go = Object.Instantiate(prefab, at, Quaternion.identity);
            made.Add(go);
            return go;
        }

        [UnityTest]
        public IEnumerator Hinges_open_and_close_without_touching_their_frame([ValueSource(nameof(Hinged))] string path)
        {
            var go = Spawn(Load(path), new Vector3(0, 0, 0));
            var body = go.GetComponent<Rigidbody>();
            if (body != null) body.isKinematic = true;          // a vehicle stands still while its doors move
            yield return new WaitForFixedUpdate();
            foreach (var h in go.GetComponentsInChildren<HingedPart>())
            {
                var mine = h.GetComponentsInChildren<Collider>().Where(c => !(c is WheelCollider)).ToArray();
                var rest = go.GetComponentsInChildren<Collider>().Where(c => !(c is WheelCollider) && !mine.Contains(c)).ToArray();
                var reached = 0; var opened = 0; var closed = 0;
                h.Reached.AddListener(() => reached++);
                h.Opened.AddListener(() => opened++);
                h.Closed.AddListener(() => closed++);
                var start = Centre(h.transform);
                var worst = 0f; var where = "";
                h.Open();
                var limit = h.duration * 3f + 1f;
                var steps = 0;
                for (var t = 0f; h.IsMoving && t < limit; t += Time.fixedDeltaTime)
                {
                    steps++;
                    yield return new WaitForFixedUpdate();
                    Physics.SyncTransforms();
                    foreach (var a in mine)
                    foreach (var b in rest)
                        if (Physics.ComputePenetration(a, a.transform.position, a.transform.rotation, b, b.transform.position, b.transform.rotation, out _, out var depth) && depth > worst)
                        {
                            worst = depth;
                            where = $"{a.name} into {b.name} at {h.Angle:0} deg";
                        }
                }
                Assert.IsTrue(h.IsOpen, $"{h.name} did not open in {limit:0.0} s ({steps} physics steps, openness {h.Openness:0.00}, moving {h.IsMoving}, enabled {h.isActiveAndEnabled})");
                Assert.AreEqual(h.openAngle, h.Angle, 0.5f, $"{h.name} stopped short");
                var moved = (Centre(h.transform) - start).magnitude;
                Assert.Greater(moved, 0.05f, $"{h.name} did not move its mesh");
                Assert.LessOrEqual(worst, 0.001f, $"{h.name}: collider {worst * 1000:0.0} mm inside ({where})");
                Assert.AreEqual(1, reached, "Reached fired once on the way open");
                Assert.AreEqual(1, opened, "Opened fired once");
                h.Close();
                for (var t = 0f; h.IsMoving && t < limit; t += Time.fixedDeltaTime) yield return new WaitForFixedUpdate();
                Assert.AreEqual(1, closed, "Closed fired once");
                Assert.Less(Quaternion.Angle(h.transform.localRotation, h.restRotation), 0.5f, $"{h.name} did not close");
                Row("hinge", path, $"part={h.name}, open={h.openAngle:0} deg, centre_moved={moved:0.00} m, worst_penetration_mm={worst * 1000:0.00}");
            }
        }

        static Vector3 Centre(Transform t)
        {
            var rs = t.GetComponentsInChildren<Renderer>();
            return rs.Length == 0 ? t.position : rs.Aggregate(Vector3.zero, (s, r) => s + r.bounds.center) / rs.Length;
        }

        [UnityTest]
        public IEnumerator Hinges_saved_open_start_open([ValueSource(nameof(Hinged))] string path)
        {
            // what a scene step does: SetOpen(1) on an instance, then the scene is saved; play deserialises it
            var holder = new GameObject("Inactive");
            made.Add(holder);
            holder.SetActive(false);
            var edited = Object.Instantiate(Load(path), holder.transform);
            foreach (var h in edited.GetComponentsInChildren<HingedPart>(true)) h.SetOpen(1f);
            var body = edited.GetComponent<Rigidbody>();
            if (body != null) body.isKinematic = true;
            var played = Object.Instantiate(edited);                    // a copy carries only what is serialised
            made.Add(played);
            played.SetActive(true);
            for (var i = 0; i < 10; i++) yield return new WaitForFixedUpdate();
            foreach (var h in played.GetComponentsInChildren<HingedPart>())
            {
                Assert.IsTrue(h.IsOpen, $"{h.name} saved open came back at openness {h.Openness:0.00}");
                Assert.AreEqual(h.openAngle, h.Angle, 0.5f, $"{h.name} saved open is not at its open angle");
                var want = h.restRotation * Quaternion.AngleAxis(h.openAngle, h.axis);
                Assert.Less(Quaternion.Angle(h.transform.localRotation, want), 0.5f, $"{h.name} snapped away from the saved pose");
            }
            Row("saved_open", path, $"hinges={played.GetComponentsInChildren<HingedPart>().Length}, all open after 10 physics steps");
        }

        [UnityTest]
        public IEnumerator Door_stops_at_a_character_in_its_way([ValueSource(nameof(Doors))] string path)
        {
            var go = Spawn(Load(path), new Vector3(50f, 0f, 0f));
            var h = go.GetComponentsInChildren<HingedPart>().First(x => Mathf.Abs(x.axis.y) > 0.9f && x.GetComponent<Rigidbody>() != null);
            var col = h.GetComponentInChildren<Collider>();
            // where the leaf's middle is at half its swing: the character stands there
            h.SetOpen(0.5f);
            Physics.SyncTransforms();
            var spot = col.bounds.center;
            h.SetOpen(0f);
            Physics.SyncTransforms();
            var ground = h.transform.position.y;
            var who = new GameObject("Character");
            made.Add(who);
            var cc = who.AddComponent<CharacterController>();
            cc.height = 1.7f;
            cc.radius = 0.25f;
            cc.center = new Vector3(0f, 0.85f, 0f);
            who.transform.position = new Vector3(spot.x, ground + 0.02f, spot.z);
            Physics.SyncTransforms();
            var start = who.transform.position;
            var blocked = 0;
            h.Blocked.AddListener(() => blocked++);
            h.Open();
            for (var t = 0f; t < h.duration * 2f + 1f; t += Time.fixedDeltaTime) yield return new WaitForFixedUpdate();
            var moved = (who.transform.position - start).magnitude;
            Row("blocked", path, $"part={h.name}, stopped at openness {h.Openness:0.00} ({h.Angle:0} deg), blocked events={blocked}, character moved {moved * 1000:0.0} mm");
            Assert.AreEqual(1, blocked, "Blocked did not fire once");
            Assert.IsTrue(h.IsBlocked, "the door does not report itself blocked");
            Assert.Less(h.Openness, 0.5f, "the door went through the character");
            Assert.Less(moved, 0.001f, "the door moved the character");
            Physics.SyncTransforms();
            foreach (var c in h.GetComponentsInChildren<Collider>())
                Assert.IsFalse(Physics.ComputePenetration(c, c.transform.position, c.transform.rotation, cc, who.transform.position, who.transform.rotation, out _, out var depth) && depth > 0.003f,
                               "the door stands inside the character");
            // once the character leaves, the door carries on
            Object.Destroy(who);
            for (var t = 0f; t < h.duration * 2f + 1f; t += Time.fixedDeltaTime) yield return new WaitForFixedUpdate();
            Assert.IsTrue(h.IsOpen, "the door did not finish opening once the way was clear");
        }

        [UnityTest]
        public IEnumerator Vehicle_drives_forward_and_its_wheels_turn([ValueSource(nameof(Vehicles))] string path)
        {
            var ground = GameObject.CreatePrimitive(PrimitiveType.Cube);
            made.Add(ground);
            ground.transform.localScale = new Vector3(400f, 1f, 400f);
            ground.transform.position = new Vector3(0, -0.5f, 0);
            var go = Spawn(Load(path), new Vector3(0, 0.15f, 0));
            var rig = go.GetComponent<VehicleRig>();
            var body = go.GetComponent<Rigidbody>();
            for (var i = 0; i < 90; i++) yield return new WaitForFixedUpdate();      // settle on the springs
            Assert.Greater(go.transform.up.y, 0.95f, "the vehicle is not upright after settling");
            var wheel = rig.wheels.First(w => w.drive && w.visual != null);
            var spin0 = Quaternion.Inverse(go.transform.rotation) * wheel.visual.rotation;
            var p0 = go.transform.position;
            var forward = go.transform.forward;
            var turned = 0f;
            var last = spin0;
            rig.Drive(1f, 0f, 0f);
            for (var t = 0f; t < 4f; t += Time.fixedDeltaTime)
            {
                yield return new WaitForFixedUpdate();
                var now = Quaternion.Inverse(go.transform.rotation) * wheel.visual.rotation;
                turned += Quaternion.Angle(last, now);
                last = now;
            }
            rig.Drive(0f, 0f, 1f);
            yield return null;
            var distance = Vector3.Dot(go.transform.position - p0, forward);
            var radius = wheel.collider.radius;
            Row("drive", path, $"distance={distance:0.00} m in 4 s, speed={body.linearVelocity.magnitude * 3.6f:0} km/h, " +
                               $"wheel_turned={turned:0} deg, rolled={turned * Mathf.Deg2Rad * radius:0.00} m, upright={go.transform.up.y:0.000}");
            Assert.Greater(distance, 4f, "under full throttle for 4 s it moved less than 4 m forward");
            Assert.Greater(go.transform.up.y, 0.9f, "it tipped over");
            Assert.Greater(turned, 360f, "the visual wheel did not turn a full turn");
            // the visual wheel rolls about as far as the body went (slip allowed): it follows its collider
            Assert.Greater(turned * Mathf.Deg2Rad * radius, distance * 0.6f, "the wheel turned far less than the body moved");
        }

        [UnityTest]
        public IEnumerator Vehicle_holds_top_speed_and_turns_without_rolling([ValueSource(nameof(Vehicles))] string path)
        {
            var ground = GameObject.CreatePrimitive(PrimitiveType.Cube);
            made.Add(ground);
            ground.transform.localScale = new Vector3(1000f, 1f, 1000f);
            ground.transform.position = new Vector3(0, -0.5f, 0);
            var go = Spawn(Load(path), new Vector3(0, 0.15f, 0));
            var rig = go.GetComponent<VehicleRig>();
            var body = go.GetComponent<Rigidbody>();
            for (var i = 0; i < 90; i++) yield return new WaitForFixedUpdate();
            rig.Drive(1f, 0f, 0f);
            var top = 0f;
            for (var t = 0f; t < 12f; t += Time.fixedDeltaTime)
            {
                yield return new WaitForFixedUpdate();
                top = Mathf.Max(top, rig.SpeedKmh);
            }
            Assert.LessOrEqual(top, rig.maxSpeedKmh * 1.05f, $"it went {top:0} km/h, past its top speed of {rig.maxSpeedKmh:0}");
            Assert.Greater(top, rig.maxSpeedKmh * 0.5f, $"it reached only {top:0} km/h of {rig.maxSpeedKmh:0}");
            // brake to a sensible cornering speed, then full steer with the throttle held
            while (rig.SpeedKmh > 35f) { rig.Drive(0f, 0f, 1f); yield return new WaitForFixedUpdate(); }
            var entry = rig.SpeedKmh;
            var heading = go.transform.forward;
            var lowest = 1f;
            rig.Drive(0.6f, 1f, 0f);
            for (var t = 0f; t < 3f; t += Time.fixedDeltaTime)
            {
                yield return new WaitForFixedUpdate();
                lowest = Mathf.Min(lowest, go.transform.up.y);
            }
            var turned = Vector3.SignedAngle(heading, go.transform.forward, Vector3.up);
            Row("turn", path, $"top={top:0} km/h of {rig.maxSpeedKmh:0}, turn entered at {entry:0} km/h, turned {turned:0} deg in 3 s, lowest up.y={lowest:0.000}");
            Assert.Greater(lowest, 0.8f, "it rolled in the turn");
            Assert.Greater(Mathf.Abs(turned), 45f, "full steer did not turn it");
        }

        [UnityTest]
        public IEnumerator Tree_is_accepted_by_a_terrain([ValueSource(nameof(Trees))] string path)
        {
            var prefab = Load(path);
            Assert.NotNull(prefab.GetComponent<LODGroup>(), "a terrain tree needs a LOD Group on its root, even with LOD0 only");
            var logged = new List<string>();
            void Catch(string message, string stack, LogType type) { if (type != LogType.Log) logged.Add($"{type}: {message}"); }
            Application.logMessageReceived += Catch;
            Terrain terrain;
            try
            {
                terrain = MakeTerrain(prefab, out var data);
                yield return null;
                yield return null;
                Assert.AreEqual(1, data.treePrototypes.Length);
                Assert.AreSame(prefab, data.treePrototypes[0].prefab, "the terrain dropped the prototype");
                Assert.AreEqual(4, data.treeInstanceCount, "the trees were not placed");
            }
            finally { Application.logMessageReceived -= Catch; }
            Assert.IsEmpty(logged, "the terrain logged about the tree: " + string.Join(" | ", logged));
            Row("tree", path, $"prototypes=1, instances={terrain.terrainData.treeInstanceCount}, lod_levels={prefab.GetComponent<LODGroup>().lodCount}");

            // the control: the same meshes without a LOD Group are refused, so the check above has teeth
            var bare = new GameObject("TreeWithoutLodGroup");
            made.Add(bare);
            var src = prefab.GetComponentInChildren<MeshFilter>();
            bare.AddComponent<MeshFilter>().sharedMesh = src.sharedMesh;
            bare.AddComponent<MeshRenderer>().sharedMaterials = src.GetComponent<MeshRenderer>().sharedMaterials;
            var refused = new List<string>();
            void Catch2(string message, string stack, LogType type) { if (type != LogType.Log) refused.Add(message); }
            LogAssert.ignoreFailingMessages = true;
            Application.logMessageReceived += Catch2;
            try
            {
                MakeTerrain(bare, out _);
                yield return null;
                yield return null;
            }
            finally
            {
                Application.logMessageReceived -= Catch2;
                LogAssert.ignoreFailingMessages = false;
            }
            Row("tree_control", path, $"without a LOD Group: {(refused.Count > 0 ? refused[0] : "nothing logged")}");
            Assert.IsNotEmpty(refused, "a prefab without a LOD Group was accepted too: this check proves nothing in this Unity version");
        }

        Terrain MakeTerrain(GameObject prefab, out TerrainData data)
        {
            data = new TerrainData { heightmapResolution = 33, size = new Vector3(40f, 10f, 40f) };
            made.Add(data);
            data.treePrototypes = new[] { new TreePrototype { prefab = prefab } };
            data.RefreshPrototypes();
            var trees = new List<TreeInstance>();
            for (var i = 0; i < 4; i++)
                trees.Add(new TreeInstance
                {
                    position = new Vector3(0.3f + 0.12f * i, 0f, 0.5f), prototypeIndex = 0, widthScale = 1f, heightScale = 1f,
                    rotation = i * 1.3f, color = Color.white, lightmapColor = Color.white,
                });
            data.SetTreeInstances(trees.ToArray(), true);
            var go = Terrain.CreateTerrainGameObject(data);
            go.transform.position = new Vector3(500f, 0f, 500f);
            made.Add(go);
            return go.GetComponent<Terrain>();
        }

        [UnityTest]
        public IEnumerator Lod_group_drops_its_interior_at_distance([ValueSource(nameof(Dropping))] string path)
        {
            var go = Spawn(Load(path), new Vector3(0, 0, 1000f));
            var group = go.GetComponent<LODGroup>();
            var dropped = Dropped(go);
            var lods = group.GetLODs();
            var camGo = new GameObject("LodCamera");
            made.Add(camGo);
            var cam = camGo.AddComponent<Camera>();
            cam.fieldOfView = 60f;
            var centre = go.transform.TransformPoint(group.localReferencePoint);
            var size = group.size;
            // distances where the group's screen height is twice LOD0's switch height, and half the last level's
            float At(float screen) => size / (2f * screen * Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad));
            var near = At(Mathf.Min(1f, lods[0].screenRelativeTransitionHeight * 2f)) * QualitySettings.lodBias;
            var far = At(lods[lods.Length - 2].screenRelativeTransitionHeight * 0.5f) * QualitySettings.lodBias;
            var rendered = SystemInfo.graphicsDeviceType != GraphicsDeviceType.Null;
            if (!rendered) Assert.Ignore("no graphics device in a batch test run: the rendered LOD proof is PartsCheck.Lod (forge.py step ... --render)");
            // rendered: only the dropping renderers on, black clear, count the pixels they draw (isVisible stays set
            // for the rest of a frame, so it cannot tell two renders apart)
            var others = go.GetComponentsInChildren<Renderer>().Where(r => !dropped.Contains(r)).ToArray();
            foreach (var r in others) r.enabled = false;
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = Color.black;
            bool Shown(float distance)
            {
                camGo.transform.position = centre - Vector3.forward * distance;
                camGo.transform.LookAt(centre);
                if (!rendered) return Level(distance) == 0;
                var rt = RenderTexture.GetTemporary(256, 256, 24);
                cam.targetTexture = rt;
                cam.Render();
                RenderTexture.active = rt;
                var tex = new Texture2D(256, 256, TextureFormat.RGBA32, false);
                tex.ReadPixels(new Rect(0, 0, 256, 256), 0, 0);
                RenderTexture.active = null;
                cam.targetTexture = null;
                RenderTexture.ReleaseTemporary(rt);
                var drawn = tex.GetPixels32().Count(c => c.r + c.g + c.b > 12);
                Object.Destroy(tex);
                return drawn > 0;
            }
            int Level(float distance)
            {
                var h = size / (2f * distance * Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad)) * QualitySettings.lodBias;
                for (var i = 0; i < lods.Length; i++) if (h >= lods[i].screenRelativeTransitionHeight) return i;
                return lods.Length;
            }
            yield return null;
            var nearShown = Shown(near);
            yield return null;
            var farShown = Shown(far);
            group.ForceLOD(0);
            var control = Shown(far);
            group.ForceLOD(-1);
            Assert.IsTrue(control, "with LOD0 forced the dropping parts draw nothing far away: the check cannot see them");
            Row("lod", path, $"rendered: {dropped.Length} renderers dropping, " +
                             $"near {near:0.0} m shown={nearShown}, far {far:0.0} m shown={farShown}");
            Assert.IsTrue(nearShown, $"the interior and glass are not drawn at {near:0.0} m");
            Assert.IsFalse(farShown, $"the interior and glass are still drawn at {far:0.0} m");
        }
    }
}
