// Assets with moving parts (forge-models, model_parts.Assembly in Blender): the FBX hierarchy becomes a prefab that
// works in play. Called by ModelImport for every sidecar with an "assembly" kind.
//   hierarchy   imported with bakeAxisConversion: the root has no rotation and every part's local rotation is 0 and
//               scale 1 at rest (gate M1, checked again here); each part's position is checked against the sidecar
//               through the Blender -> Unity mapping (x, y, z) -> (-x, z, -y), so a wrong axis shows as a failure.
//   colliders   the <Part>_col meshes become compound colliders on their part: boxes fitted to the mesh, convex mesh
//               colliders (at most 255 triangles); the collider meshes themselves are removed.
//   hinges      HingedPart with the axis in the parent's space and the open angle's sign measured here: the part is
//               turned both ways and the one that moves its centre the way the build script named wins. Doors and lids
//               in the world get a kinematic Rigidbody (MoveRotation); doors on a vehicle stay in its compound.
//   vehicles    one Rigidbody on the root (mass, interpolation, the centre of mass from SOCKET_COM), a WheelCollider per
//               wheel on its own GameObject under WheelColliders/, placed at SOCKET_<Wheel> and raised by half the
//               suspension travel, and VehicleRig, which moves the visual wheels from GetWorldPose.
//   LOD Group   on the root, one level per sidecar level: interiors and glass drop out where the sidecar says.
//   lighting    static parts of a building or door: static flags (Contribute GI ...) and lightmaps on LOD0; moving
//               parts and every vehicle part: light probes only.
using System.Collections.Generic;
using System.Linq;
using __PROJECT__.Parts;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

namespace __PROJECT__.EditorTools.Models
{
    public static class ModelAssembly
    {
        const StaticEditorFlags StaticFlags = StaticEditorFlags.ContributeGI | StaticEditorFlags.OccluderStatic |
                                              StaticEditorFlags.OccludeeStatic | StaticEditorFlags.BatchingStatic |
                                              StaticEditorFlags.ReflectionProbeStatic;

        public static bool Build(ModelSidecar side, string fbxPath, string prefabPath, GameObject model,
                                 Dictionary<string, Material> materials, string[] slots, List<string> errors)
        {
            var source = Object.Instantiate(model);
            var root = new GameObject(side.name);
            var report = new Dictionary<string, object> { ["assembly"] = side.assembly, ["parts"] = side.parts?.Length ?? 0 };
            try
            {
                // the file's root node: the instance itself (one top node) or a child of it
                var top = source.name.Replace("(Clone)", "") == side.root ? source.transform : Deep(source.transform, side.root) ?? source.transform;
                if (Quaternion.Angle(top.rotation, Quaternion.identity) > 0.01f || (top.lossyScale - Vector3.one).magnitude > 1e-4f)
                    errors.Add($"the root node carries a rotation or scale ({top.rotation.eulerAngles}, {top.lossyScale}): bakeAxisConversion is off");
                foreach (var child in top.Cast<Transform>().ToList()) child.SetParent(root.transform, false);
                var nodes = new Dictionary<string, Transform>();
                foreach (var t in root.GetComponentsInChildren<Transform>(true)) nodes[t.name] = t;

                // M1 in Unity: nothing rotated or scaled at rest
                var worstRot = 0f; var worstScale = 0f; var worstName = "";
                foreach (var t in nodes.Values)
                {
                    if (t == root.transform) continue;
                    var r = Quaternion.Angle(t.localRotation, Quaternion.identity);
                    var s = (t.localScale - Vector3.one).magnitude;
                    if (r > worstRot || s > worstScale) worstName = t.name;
                    worstRot = Mathf.Max(worstRot, r); worstScale = Mathf.Max(worstScale, s);
                }
                if (worstRot > 0.01f || worstScale > 1e-4f) errors.Add($"M1: {worstName} rotated {worstRot:0.###} deg or scaled {worstScale:0.#####} at rest");
                report["m1_rotation"] = worstRot.ToString("0.####");

                var parts = side.parts ?? new ModelPart[0];
                var byNode = parts.ToDictionary(p => p.node);
                var levels = Enumerable.Range(0, Mathf.Max(1, side.lods?.Length ?? 1)).Select(_ => new List<Renderer>()).ToArray();
                var vehicle = side.assembly == "vehicle";
                var worstPos = 0f;
                var hinges = new List<string>();
                var colliders = 0;
                var lod0Materials = new HashSet<Material>();
                var wheels = new List<(ModelPart part, Transform node)>();

                foreach (var p in parts)
                {
                    if (!nodes.TryGetValue(p.node, out var node)) { errors.Add($"no node {p.node} in the FBX"); continue; }
                    var parentPivot = string.IsNullOrEmpty(p.parent) || !byNode.ContainsKey(p.parent) ? new float[] { 0, 0, 0 } : byNode[p.parent].pivot;
                    var expected = ModelSidecars.FromBlender(p.pivot) - ModelSidecars.FromBlender(parentPivot);
                    if ((node.localPosition - expected).magnitude > worstPos) report["pivot_worst"] = $"{p.name} unity {node.localPosition:F3} blender ({p.pivot[0]:0.###} {p.pivot[1]:0.###} {p.pivot[2]:0.###})";
                    worstPos = Mathf.Max(worstPos, (node.localPosition - expected).magnitude);

                    var moving = Moves(p, byNode);
                    var isStatic = p.@static && !moving && !vehicle;
                    foreach (var row in p.lods ?? new PartLod[0])
                    {
                        if (!nodes.TryGetValue(row.@object, out var meshNode)) { errors.Add($"no mesh {row.@object}"); continue; }
                        var r = meshNode.GetComponent<MeshRenderer>();
                        if (r == null) { errors.Add($"{row.@object} has no renderer"); continue; }
                        if (row.level < levels.Length && !levels[row.level].Contains(r)) levels[row.level].Add(r);
                        r.receiveGI = isStatic && row.level == 0 ? ReceiveGI.Lightmaps : ReceiveGI.LightProbes;
                        r.shadowCastingMode = p.cast_shadows ? ShadowCastingMode.On : ShadowCastingMode.Off;
                        GameObjectUtility.SetStaticEditorFlags(meshNode.gameObject, isStatic ? StaticFlags : 0);
                        foreach (var m in r.sharedMaterials)
                        {
                            if (m == null || !materials.ContainsValue(m)) errors.Add($"{row.@object}: slot without a kit material ({(m == null ? "none" : m.name)})");
                            else if (row.level == 0) lod0Materials.Add(m);
                        }
                    }
                    GameObjectUtility.SetStaticEditorFlags(node.gameObject, isStatic ? StaticFlags : 0);

                    foreach (var c in p.colliders ?? new ModelCollider[0])
                    {
                        if (!nodes.TryGetValue(c.@object, out var cn)) { errors.Add($"no collider mesh {c.@object}"); continue; }
                        var mf = cn.GetComponent<MeshFilter>();
                        var mesh = mf != null ? mf.sharedMesh : null;
                        if (mesh == null) { errors.Add($"{c.@object} has no mesh"); continue; }
                        var b = mesh.bounds;
                        if (c.type == "box")
                        {
                            var box = node.gameObject.AddComponent<BoxCollider>();
                            box.center = cn.localPosition + b.center;
                            box.size = b.size;
                        }
                        else
                        {
                            if (mesh.triangles.Length / 3 > 255) errors.Add($"{c.@object}: {mesh.triangles.Length / 3} triangles, a convex collider takes 255");
                            var mc = node.gameObject.AddComponent<MeshCollider>();
                            mc.sharedMesh = mesh;
                            mc.convex = true;
                        }
                        colliders++;
                        Object.DestroyImmediate(cn.gameObject);
                    }

                    if (p.role == "hinge") hinges.Add(Hinge(p, node, root.transform, vehicle, errors));
                    if (p.role == "wheel") wheels.Add((p, node));
                }
                if (worstPos > 0.001f) errors.Add($"a part sits {worstPos * 1000:0.#} mm from its sidecar pivot: the Blender -> Unity mapping differs");
                report["pivots_mm"] = (worstPos * 1000).ToString("0.###");

                // LOD Group: one level per sidecar level, even with one (terrain and culling both want it)
                var group = root.AddComponent<LODGroup>();
                var lods = new List<LOD>();
                for (var i = 0; i < levels.Length; i++)
                {
                    var screen = side.lods != null && i < side.lods.Length ? side.lods[i].screen : 0.02f;
                    lods.Add(new LOD(Mathf.Clamp01(screen), levels[i].ToArray()));
                }
                group.SetLODs(lods.ToArray());
                group.RecalculateBounds();

                if (vehicle) Vehicle(side, root, nodes, wheels, errors, report);

                // size: what Unity reads against what Blender wrote
                var rs = levels[0];
                if (rs.Count > 0 && side.dims_m != null && side.dims_m.Length == 3)
                {
                    var bounds = rs[0].bounds;
                    foreach (var r in rs) bounds.Encapsulate(r.bounds);
                    var s = bounds.size;
                    var off = Mathf.Max(Mathf.Abs(s.x - side.dims_m[0]), Mathf.Abs(s.y - side.dims_m[2]), Mathf.Abs(s.z - side.dims_m[1]));
                    report["size_m"] = $"{s.x:0.###}x{s.y:0.###}x{s.z:0.###}";
                    if (off > 0.002f) errors.Add($"size {report["size_m"]} m in Unity, {side.dims_m[0]:0.###}x{side.dims_m[2]:0.###}x{side.dims_m[1]:0.###} expected");
                }
                if (lod0Materials.Count > Mathf.Max(1, side.material_budget)) errors.Add($"M5: {lod0Materials.Count} materials at LOD0, the budget is {side.material_budget}");

                report["lods"] = levels.Select(l => l.Count).ToArray();
                report["colliders"] = colliders;
                report["materials"] = lod0Materials.Select(m => m.name).OrderBy(n => n).ToArray();
                if (hinges.Count > 0) report["hinges"] = hinges;
                PrefabUtility.SaveAsPrefabAsset(root, prefabPath, out var saved);
                if (!saved) errors.Add("the prefab was not saved");
                if (errors.Count > 0) report["error"] = string.Join("; ", errors);
                ForgeLog.Row("model.prefab", prefabPath, report, status: errors.Count == 0 ? "ok" : "failed");
            }
            finally
            {
                Object.DestroyImmediate(root);
                Object.DestroyImmediate(source);
            }
            return errors.Count == 0;
        }

        static bool Moves(ModelPart p, Dictionary<string, ModelPart> byNode)
        {
            for (var q = p; q != null; q = !string.IsNullOrEmpty(q.parent) && byNode.TryGetValue(q.parent, out var up) ? up : null)
                if (q.role == "hinge" || q.role == "wheel") return true;
            return false;
        }

        /// <summary>HingedPart on a hinge's node, the sign of its open angle measured by turning it both ways.</summary>
        static string Hinge(ModelPart p, Transform node, Transform root, bool vehicle, List<string> errors)
        {
            var axis = ModelSidecars.FromBlender(p.axis).normalized;
            var range = Mathf.Abs(p.open - p.closed);
            var want = ModelSidecars.FromBlender(p.open_dir);
            var rest = node.localRotation;
            var c0 = Centre(node, root);
            node.localRotation = rest * Quaternion.AngleAxis(range, axis);
            var plus = Centre(node, root) - c0;
            node.localRotation = rest * Quaternion.AngleAxis(-range, axis);
            var minus = Centre(node, root) - c0;
            node.localRotation = rest;
            var sign = Vector3.Dot(plus, want) >= Vector3.Dot(minus, want) ? 1f : -1f;
            var moved = sign > 0 ? plus : minus;
            var agree = Vector3.Angle(moved, want);
            if (agree > 10f) errors.Add($"{p.name}: opening moves its centre {agree:0} deg off the direction Blender measured");

            var h = node.GetComponent<HingedPart>();
            if (h == null) h = node.gameObject.AddComponent<HingedPart>();   // Unity's null: never ?? on components
            h.axis = axis;
            h.restRotation = rest;
            h.closedAngle = p.closed;
            h.openAngle = p.closed + sign * range;
            h.duration = Mathf.Max(0.05f, p.duration);
            h.eventAt = Mathf.Clamp01(p.event_at);
            if (!vehicle)
            {
                var rb = node.GetComponent<Rigidbody>();
                if (rb == null) rb = node.gameObject.AddComponent<Rigidbody>();
                rb.isKinematic = true;
                rb.useGravity = false;
                rb.interpolation = RigidbodyInterpolation.Interpolate;
            }
            return $"{p.name} {h.openAngle:+0;-0} deg about ({axis.x:0.##} {axis.y:0.##} {axis.z:0.##}), off {agree:0.#} deg";
        }

        /// <summary>The centre of a part and everything under it, in the root's space (mesh bounds, current pose).</summary>
        static Vector3 Centre(Transform node, Transform root)
        {
            var filters = node.GetComponentsInChildren<MeshFilter>(true).Where(f => f.sharedMesh != null && !f.name.Contains("_col")).ToArray();
            if (filters.Length == 0) return root.InverseTransformPoint(node.position);
            var sum = Vector3.zero;
            foreach (var f in filters) sum += root.InverseTransformPoint(f.transform.TransformPoint(f.sharedMesh.bounds.center));
            return sum / filters.Length;
        }

        static void Vehicle(ModelSidecar side, GameObject root, Dictionary<string, Transform> nodes,
                            List<(ModelPart part, Transform node)> wheels, List<string> errors, Dictionary<string, object> report)
        {
            var v = side.vehicle ?? new VehicleSpec();
            var rb = root.AddComponent<Rigidbody>();
            rb.mass = v.mass;
            rb.interpolation = RigidbodyInterpolation.Interpolate;
            rb.collisionDetectionMode = CollisionDetectionMode.ContinuousDynamic;
            var rig = root.AddComponent<VehicleRig>();
            rig.motorTorque = v.motor_torque;
            rig.brakeTorque = v.brake_torque;
            rig.maxSteer = v.max_steer;
            rig.maxSpeedKmh = v.max_speed_kmh;
            if (nodes.TryGetValue("SOCKET_COM", out var com))
            {
                rig.centreOfMass = com;
                rb.automaticCenterOfMass = false;
                rb.centerOfMass = root.transform.InverseTransformPoint(com.position);
            }
            else errors.Add("a vehicle without SOCKET_COM");
            var holder = new GameObject("WheelColliders").transform;
            holder.SetParent(root.transform, false);
            var list = new List<VehicleRig.Wheel>();
            foreach (var (p, node) in wheels)
            {
                // the WheelCollider on its own object at the wheel's socket, never a child of the visual wheel
                var socket = nodes.TryGetValue("SOCKET_" + p.name, out var s) ? s : node;
                var go = new GameObject("WC_" + p.name);
                go.transform.SetParent(holder, false);
                go.transform.position = socket.position + root.transform.up * (v.suspension * 0.5f);
                var wc = go.AddComponent<WheelCollider>();
                wc.radius = p.radius > 0f ? p.radius : 0.35f;
                wc.mass = v.wheel_mass;
                wc.suspensionDistance = v.suspension;
                wc.suspensionSpring = new JointSpring { spring = v.spring, damper = v.damper, targetPosition = 0.5f };
                wc.center = Vector3.zero;
                list.Add(new VehicleRig.Wheel { collider = wc, visual = node, steer = p.steer, drive = p.drive, offset = Quaternion.identity });
            }
            if (list.Count < 3) errors.Add($"{list.Count} wheels: a vehicle needs three at least");
            rig.wheels = list.ToArray();
            report["wheels"] = list.Count;
            report["mass"] = v.mass;
            report["com"] = rb.centerOfMass.ToString("F3");
        }

        static Transform Deep(Transform t, string name)
        {
            if (t.name == name) return t;
            foreach (Transform c in t)
            {
                var hit = Deep(c, name);
                if (hit != null) return hit;
            }
            return null;
        }
    }
}
