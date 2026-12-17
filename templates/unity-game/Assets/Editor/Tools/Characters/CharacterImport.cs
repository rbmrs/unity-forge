// Sets the import settings of a character's model and clip files from the specs (CharacterSpec.cs):
//   rig:    Humanoid (an avatar made from each file, so Unity retargets the clips) or Generic (clips play on their bones)
//   scale:  the spec's scale on the file. A character's height is set on its prefab, not here: files are shared.
//   clips:  only the takes the slots name, each with its loop flag and its root baked into the pose (in place: the
//           game's motor moves the body), air clips with their height taken from the feet
//   events: OnFootstep where the measurement found each foot landing; OnAnimEvent HitStart, Contact, HitEnd,
//           ComboOpen, ComboClose where the measurement found them in an attack (Contact alone in an interact or a
//           pick-up); and the spec's own events (OnAnimEvent), which win over a measured one of the same name
//   turns:  root rotation left in the clip (not baked into the pose): the bridge hands it to the game's motor
// Import settings belong to a file, and characters share files (one animation library, many bodies; one body, many
// looks). So a file's settings come from EVERY spec that uses it, in the specs' name order, whichever character is
// being built: the result is the same after any build, and no character takes a clip away from another.
// A file whose settings already match is not imported again.
// Every clip is made in place. A locomotion clip that travels fails the "in place" check of the pipeline.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

namespace __PROJECT__.EditorTools.Characters
{
    public static class CharacterImport
    {
        /// <summary>What the importer made: the model, its avatar, and the clip of every slot.</summary>
        public sealed class Result
        {
            public GameObject model;
            public Avatar avatar;
            public readonly Dictionary<string, AnimationClip> clips = new Dictionary<string, AnimationClip>();
            /// <summary>A mirrored slot's clip as authored, by the slot's key: what the measurement samples
            /// (SampleAnimation does not mirror) before it swaps left and right.</summary>
            public readonly Dictionary<string, AnimationClip> unmirrored = new Dictionary<string, AnimationClip>();
        }

        /// <summary>What every spec together asks of one file.</summary>
        sealed class FilePlan
        {
            public string path, owner;
            public bool humanoid, isModel, hasClips, scaled;
            public float scale = 1f;
            public string root = "";
            public readonly List<ClipPlan> clips = new List<ClipPlan>();
        }

        sealed class ClipPlan
        {
            public string name, take, owner, orientation;
            public bool loop, air, rootRotation, mirror;
            public readonly List<ClipEvent> events = new List<ClipEvent>();
        }

        /// <summary>The OnAnimEvent names the measurement puts on clips (CharacterMeasure.Events).</summary>
        public static readonly string[] MeasuredEventNames = { "HitStart", "Contact", "HitEnd", "ComboOpen", "ComboClose" };

        /// <summary>"Armature|Idle_Loop" -> "Idle_Loop".</summary>
        public static string Short(string take)
        {
            var i = take.LastIndexOf('|');
            return i >= 0 ? take.Substring(i + 1) : take;
        }

        /// <summary>The clip a one-take file holds, from its name: "Human@Run_Forward.fbx" -> "Run_Forward".</summary>
        public static string FileClip(string path)
        {
            var stem = Path.GetFileNameWithoutExtension(path);
            var at = stem.IndexOf('@');
            return at >= 0 ? stem.Substring(at + 1) : stem;
        }

        static string Key(string source, string clip) => source + "|" + clip.ToLowerInvariant();

        /// <summary>Every spec's wishes, per file. Specs that disagree about a shared file stop the build: one of them
        /// must change, or take its own copy of the file.</summary>
        static Dictionary<string, FilePlan> Plan(CharacterSpec current, CharacterReport report)
        {
            var specs = new List<CharacterSpec>();
            foreach (var name in CharacterSpec.Names())
            {
                if (name == current.name) { specs.Add(current); continue; }
                try { specs.Add(CharacterSpec.Load(name)); }
                catch (Exception e) { report.warnings.Add($"spec {name} is not read ({e.Message}): its clips are not kept"); }
            }
            if (!specs.Contains(current)) specs.Add(current);
            var plans = new Dictionary<string, FilePlan>();
            foreach (var spec in specs)
            {
                foreach (var path in new[] { spec.model }.Concat(spec.AllSources()).Distinct())
                {
                    if (!plans.TryGetValue(path, out var plan))
                        plans[path] = plan = new FilePlan { path = path, owner = spec.name, humanoid = spec.Humanoid, root = spec.generic.root ?? "" };
                    if (plan.humanoid != spec.Humanoid)
                        throw new Exception($"{path} is used as {(plan.humanoid ? "humanoid" : "generic")} by {plan.owner} and as {spec.rig} by {spec.name}: a file has one rig");
                    if (!spec.Humanoid && plan.root != (spec.generic.root ?? ""))
                        throw new Exception($"{path}: {plan.owner} and {spec.name} name different root bones (generic.root)");
                    // a Humanoid clip file plays at any scale; every other file takes the spec's
                    if (path == spec.model || !spec.Humanoid)
                    {
                        if (plan.scaled && !Mathf.Approximately(plan.scale, spec.scale))
                            throw new Exception($"{path}: {plan.owner} and {spec.name} give it different scales ({plan.scale} and {spec.scale}). A file has one scale: use \"height\" for a character's own size");
                        plan.scale = spec.scale;
                        plan.scaled = true;
                    }
                    plan.isModel |= path == spec.model;
                    plan.hasClips |= spec.AllSources().Contains(path);
                }
                foreach (var s in spec.AllSlots())
                {
                    var plan = plans[s.source];
                    var air = s.wire == "jump_air";
                    var turn = s.wire == "turn";
                    // a mirrored slot gets a clip of its own (the take mirrored), beside the take as authored
                    if (s.mirror && !plan.clips.Any(c => string.Equals(c.name, s.clip, StringComparison.OrdinalIgnoreCase)))
                        plan.clips.Add(new ClipPlan { name = s.clip, take = s.clip, owner = $"{spec.name}.{s.id}", loop = s.loop, air = air, rootRotation = turn, orientation = s.orientation });
                    var name = CharacterSpec.ImportedName(s);
                    var clip = plan.clips.FirstOrDefault(c => string.Equals(c.name, name, StringComparison.OrdinalIgnoreCase));
                    if (clip == null)
                        plan.clips.Add(clip = new ClipPlan { name = name, take = s.clip, mirror = s.mirror, owner = $"{spec.name}.{s.id}", loop = s.loop, air = air, rootRotation = turn, orientation = s.orientation });
                    else if ((clip.loop != s.loop || clip.air != air || clip.rootRotation != turn || clip.orientation != s.orientation) && (spec == current || clip.owner.StartsWith(current.name + ".", StringComparison.Ordinal)))
                        report.warnings.Add($"clip {s.clip} is shared with different settings: {clip.owner}'s are used (loop {clip.loop}), not {spec.name}.{s.id}'s (loop {s.loop})");
                    foreach (var e in s.events.Where(e => !string.IsNullOrEmpty(e.name)))
                        if (!clip.events.Any(x => x.name == e.name && Mathf.Abs(x.time - e.time) < 0.005f)) clip.events.Add(e);
                }
            }
            return plans;
        }

        /// <summary>Applies the specs to the importers of this character's files and loads the results. measured: per
        /// clip, the events the measurement found (footsteps, hit windows, contacts); null on the first pass.</summary>
        public static Result Apply(CharacterSpec spec, CharacterReport report, Dictionary<string, List<AnimationEvent>> measured = null)
        {
            var result = new Result();
            var files = new[] { spec.model }.Concat(spec.AllSources()).Distinct().ToList();
            foreach (var path in files)
                if (!(AssetImporter.GetAtPath(path) is ModelImporter))
                    throw new Exception($"{path} is not a model file in the project (FBX, or a format with a model importer)");
            var plans = Plan(spec, report);
            foreach (var path in files)
            {
                var plan = plans[path];
                var mi = (ModelImporter)AssetImporter.GetAtPath(path);
                var changed = SetRig(mi, plan);
                if (plan.scaled && !Mathf.Approximately(mi.globalScale, plan.scale)) { mi.globalScale = plan.scale; changed = true; }
                if (!plan.isModel && mi.materialImportMode != ModelImporterMaterialImportMode.None) { mi.materialImportMode = ModelImporterMaterialImportMode.None; changed = true; }
                if (!plan.hasClips && mi.importAnimation) { mi.importAnimation = false; changed = true; }
                if (plan.hasClips) changed |= SetClips(mi, plan, measured, report);
                if (changed) mi.SaveAndReimport();
            }

            // a Humanoid clip file needs its own valid avatar, or its clips are not Humanoid motion
            foreach (var path in files.Where(f => f != spec.model && spec.Humanoid))
            {
                var avatar = AssetDatabase.LoadAllAssetsAtPath(path).OfType<Avatar>().FirstOrDefault();
                if (avatar == null || !avatar.isValid || !avatar.isHuman)
                    report.Check($"avatar {Path.GetFileName(path)}", false, "Unity could not map this clip file's skeleton to a Humanoid: its clips cannot be retargeted");
            }
            NormalMaps(spec.model, report);
            result.model = AssetDatabase.LoadAssetAtPath<GameObject>(spec.model);
            result.avatar = AssetDatabase.LoadAllAssetsAtPath(spec.model).OfType<Avatar>().FirstOrDefault();
            report.modelScale = ((ModelImporter)AssetImporter.GetAtPath(spec.model)).globalScale;
            foreach (var path in spec.AllSources())
            {
                var clips = AssetDatabase.LoadAllAssetsAtPath(path).OfType<AnimationClip>()
                    .Where(c => !c.name.StartsWith("__preview__", StringComparison.Ordinal)).ToList();
                foreach (var s in spec.AllSlots().Where(s => s.source == path))
                {
                    var clip = clips.FirstOrDefault(c => string.Equals(c.name, CharacterSpec.ImportedName(s), StringComparison.OrdinalIgnoreCase));
                    if (clip != null) result.clips[CharacterSpec.ClipKey(s)] = clip;
                    var authored = s.mirror ? clips.FirstOrDefault(c => string.Equals(c.name, s.clip, StringComparison.OrdinalIgnoreCase)) : null;
                    if (authored != null) result.unmirrored[CharacterSpec.ClipKey(s)] = authored;
                }
            }
            return result;
        }

        static bool SetRig(ModelImporter mi, FilePlan plan)
        {
            var changed = false;
            var type = plan.humanoid ? ModelImporterAnimationType.Human : ModelImporterAnimationType.Generic;
            if (mi.animationType != type) { mi.animationType = type; changed = true; }
            // each file makes its own avatar: a Humanoid clip then plays on any Humanoid body, whatever its skeleton
            if (mi.avatarSetup != ModelImporterAvatarSetup.CreateFromThisModel) { mi.avatarSetup = ModelImporterAvatarSetup.CreateFromThisModel; changed = true; }
            if (!mi.useFileScale) { mi.useFileScale = true; changed = true; }
            if (!plan.humanoid)
            {
                var root = "";
                if (!string.IsNullOrEmpty(plan.root))
                {
                    root = mi.transformPaths.FirstOrDefault(p => p == plan.root || p.EndsWith("/" + plan.root, StringComparison.Ordinal));
                    if (root == null) throw new Exception($"{mi.assetPath}: no bone named \"{plan.root}\" (generic.root)");
                }
                if ((mi.motionNodeName ?? "") != root) { mi.motionNodeName = root; changed = true; }
            }
            return changed;
        }

        /// <summary>The file keeps the takes its slots name, in every spec. True when the clip list changed.</summary>
        static bool SetClips(ModelImporter mi, FilePlan plan, Dictionary<string, List<AnimationEvent>> measured, CharacterReport report)
        {
            var changed = false;
            if (!mi.importAnimation) { mi.importAnimation = true; changed = true; mi.SaveAndReimport(); }   // the takes are unknown until animation is imported
            var takes = mi.defaultClipAnimations;   // every take with its full range; clipAnimations is empty on a first import
            var now = mi.clipAnimations ?? new ModelImporterClipAnimation[0];
            if (takes.Length == 0)
            {
                report.Check($"clips {Path.GetFileName(plan.path)}", false, "no animation takes: the file holds none, or its rig did not import (see the avatar and import checks)");
                return changed;
            }
            var fileClip = FileClip(plan.path);
            var wanted = new List<ModelImporterClipAnimation>();
            foreach (var clip in plan.clips)
            {
                var take = takes.FirstOrDefault(t => string.Equals(Short(t.name), clip.take, StringComparison.OrdinalIgnoreCase))
                    ?? (takes.Length == 1 && string.Equals(fileClip, clip.take, StringComparison.OrdinalIgnoreCase) ? takes[0] : null);
                if (take == null)
                {
                    report.Check($"clip {clip.owner}", false, $"{plan.path} has no take \"{clip.take}\" (takes: {string.Join(", ", takes.Select(t => Short(t.name)).Take(60))})");
                    continue;
                }
                var c = new ModelImporterClipAnimation
                {
                    name = clip.name,
                    takeName = take.takeName,
                    firstFrame = take.firstFrame,
                    lastFrame = take.lastFrame,
                    loopTime = clip.loop,
                    loopPose = false,
                    mirror = clip.mirror,
                    // in place: rotation and position stay in the pose, on the clip's own root; the motor moves the body.
                    // A turn keeps its root rotation out of the pose: the bridge gives it to the motor (TakeTurn)
                    lockRootRotation = !clip.rootRotation,
                    keepOriginalOrientation = clip.orientation == "original",
                    lockRootPositionXZ = true,
                    keepOriginalPositionXZ = true,
                    // an air loop keeps its lowest foot at the body's origin, so the motor's height is the feet's height
                    lockRootHeightY = !clip.air,
                    keepOriginalPositionY = !clip.air,
                    heightFromFeet = clip.air,
                };
                // measured events (footsteps, hit windows, contacts): the ones on the file stay unless this build measured
                // the clip and found them elsewhere (two bodies that share a clip measure nearly the same moments:
                // neither build undoes the other's)
                var auto = (now.FirstOrDefault(x => x.name == clip.name)?.events ?? new AnimationEvent[0]).Where(IsMeasured).ToList();
                if (measured != null && measured.TryGetValue(Key(plan.path, clip.name), out var found) && !Same(found, auto)) auto = found;
                var own = new HashSet<string>(clip.events.Select(e => e.name));   // the spec's events win over measured ones of their name
                var list = auto.Where(e => e.functionName == "OnFootstep" || !own.Contains(e.stringParameter))
                    .Select(e => new AnimationEvent { functionName = e.functionName, intParameter = e.intParameter, stringParameter = e.stringParameter, time = e.time }).ToList();
                foreach (var e in clip.events)
                    list.Add(new AnimationEvent { functionName = "OnAnimEvent", stringParameter = e.name, time = Mathf.Clamp01(e.time) });
                c.events = list.OrderBy(e => e.time).ToArray();
                wanted.Add(c);
            }
            if (Signature(now) != Signature(wanted.ToArray()))
            {
                mi.clipAnimations = wanted.ToArray();
                changed = true;
            }
            return changed;
        }

        static bool IsMeasured(AnimationEvent e) => e.functionName == "OnFootstep" || (e.functionName == "OnAnimEvent" && MeasuredEventNames.Contains(e.stringParameter));

        static bool Same(List<AnimationEvent> a, List<AnimationEvent> b) =>
            a.Count == b.Count && a.OrderBy(e => e.time).ThenBy(e => e.functionName).Zip(b.OrderBy(e => e.time).ThenBy(e => e.functionName),
                (x, y) => Mathf.Abs(x.time - y.time) < 0.03f && x.functionName == y.functionName && x.intParameter == y.intParameter && x.stringParameter == y.stringParameter).All(v => v);

        /// <summary>The fields this tool sets, as text: equal text means the file needs no new import.</summary>
        static string Signature(ModelImporterClipAnimation[] clips) => string.Join("\n", (clips ?? new ModelImporterClipAnimation[0]).Select(c =>
            $"{c.name}|{c.takeName}|{c.firstFrame:0.###}|{c.lastFrame:0.###}|{c.loopTime}|{c.loopPose}|{c.mirror}|{c.lockRootRotation}|{c.keepOriginalOrientation}|" +
            $"{c.lockRootPositionXZ}|{c.keepOriginalPositionXZ}|{c.lockRootHeightY}|{c.keepOriginalPositionY}|{c.heightFromFeet}|" +
            string.Join(";", (c.events ?? new AnimationEvent[0]).Select(e => $"{e.functionName}:{e.stringParameter}:{e.intParameter}:{e.time:0.####}"))));

        /// <summary>The events the measurement found, per clip, in the importer's time (0..1 along the clip): the
        /// footsteps, and the hit window, contact and combo window of an action. A mirrored slot shares its clip's.</summary>
        public static Dictionary<string, List<AnimationEvent>> MeasuredEvents(CharacterSpec spec, CharacterReport report)
        {
            // a clip used by two slots (a jab that opens and ends a combo) carries the events of both
            var events = new Dictionary<string, List<AnimationEvent>>();
            foreach (var s in spec.AllSlots())
            {
                var r = report.Row(s);
                if (r == null || (r.footsteps.Length == 0 && r.measuredEvents.Count == 0)) continue;
                var key = Key(s.source, CharacterSpec.ImportedName(s));   // a mirrored clip: its feet swapped
                if (!events.TryGetValue(key, out var list)) list = new List<AnimationEvent>();
                if (s.footsteps && !list.Any(e => e.functionName == "OnFootstep"))
                    for (var i = 0; i < r.footsteps.Length; i++)
                        list.Add(new AnimationEvent { functionName = "OnFootstep", intParameter = r.footstepFeet[i], time = Mathf.Clamp01(r.footsteps[i]) });
                foreach (var e in r.measuredEvents.Where(e => !list.Any(x => x.functionName == "OnAnimEvent" && x.stringParameter == e.name)))
                    list.Add(new AnimationEvent { functionName = "OnAnimEvent", stringParameter = e.name, time = Mathf.Clamp01(e.time) });
                if (list.Count > 0) events[key] = list;
            }
            return events;
        }

        /// <summary>The model's height in metres as it stands in its file's pose, from its vertices (a skinned mesh's
        /// bounds are padded).</summary>
        public static float HeightOf(GameObject model)
        {
            if (model == null) return 0f;
            var go = UnityEngine.Object.Instantiate(model);
            var mesh = new Mesh();
            try
            {
                go.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
                float min = float.MaxValue, max = float.MinValue;
                void Add(Mesh m, Transform t)
                {
                    foreach (var v in m.vertices)
                    {
                        var y = t.TransformPoint(v).y;
                        if (y < min) min = y;
                        if (y > max) max = y;
                    }
                }
                foreach (var smr in go.GetComponentsInChildren<SkinnedMeshRenderer>())
                {
                    smr.BakeMesh(mesh, true);
                    Add(mesh, smr.transform);
                }
                foreach (var mf in go.GetComponentsInChildren<MeshFilter>())
                    if (mf.sharedMesh != null) Add(mf.sharedMesh, mf.transform);
                return max > min ? max - Mathf.Min(0f, min) : 0f;
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(mesh);
                UnityEngine.Object.DestroyImmediate(go);
            }
        }

        /// <summary>The errors and warnings Unity wrote while importing a file.</summary>
        public static void ImportLog(string path, CharacterReport report)
        {
            var log = AssetImporter.GetImportLog(path);
            if (log == null || log.logEntries == null) return;
            var errors = log.logEntries.Where(e => (e.flags & UnityEditor.AssetImporters.ImportLogFlags.Error) != 0).Select(e => e.message).ToList();
            foreach (var w in log.logEntries.Where(e => (e.flags & UnityEditor.AssetImporters.ImportLogFlags.Warning) != 0).Take(5))
                report.warnings.Add($"{Path.GetFileName(path)}: {w.message.Split('\n')[0]}");
            // the animation warnings themselves sit in the importer's serialized fields (no API returns them)
            if (AssetImporter.GetAtPath(path) is ModelImporter mi)
            {
                var so = new SerializedObject(mi);
                foreach (var field in new[] { "m_AnimationImportWarnings", "m_AnimationRetargetingWarnings" })
                {
                    var text = so.FindProperty(field)?.stringValue;
                    if (!string.IsNullOrWhiteSpace(text))
                        report.warnings.Add($"{Path.GetFileName(path)} ({field.Substring(2)}): {string.Join(" | ", text.Split('\n').Where(x => x.Trim().Length > 0).Take(3))}");
                }
            }
            report.Check($"import {Path.GetFileName(path)}", errors.Count == 0, errors.Count == 0 ? "no import errors" : string.Join(" | ", errors.Take(3)));
        }

        // --- restyle: the character's materials brought to the game's art style -----------------------------------------

        /// <summary>One material per material slot of the model, in Assets/Characters/<Name>/Materials: the spec's shader
        /// (URP Lit unless it says otherwise) with the imported colour and textures carried over, then the first rule
        /// of the override table that matches the material's name. The instance's renderers get the new materials.</summary>
        public static void Restyle(CharacterSpec spec, GameObject instance, CharacterReport report)
        {
            Directory.CreateDirectory(spec.MaterialsDir);
            var made = new Dictionary<Material, Material>();
            foreach (var r in instance.GetComponentsInChildren<Renderer>(true))
            {
                var mats = r.sharedMaterials;
                for (var i = 0; i < mats.Length; i++)
                {
                    var src = mats[i];
                    if (src == null) continue;
                    if (!made.TryGetValue(src, out var mat))
                    {
                        var rule = spec.restyle.materials.FirstOrDefault(m => Matches(m.match, src.name));
                        mat = Convert(spec, src, rule, report);
                        made[src] = mat;
                    }
                    mats[i] = mat;
                }
                r.sharedMaterials = mats;
            }
            AssetDatabase.SaveAssets();
            var unused = spec.restyle.materials.Where(m => !made.Keys.Any(s => Matches(m.match, s.name))).Select(m => m.match).ToList();
            if (unused.Count > 0)
                report.warnings.Add($"restyle: no material is named {string.Join(", ", unused)} (materials: {string.Join(", ", made.Keys.Select(m => m.name))})");
        }

        static bool Matches(string pattern, string name)
        {
            if (string.IsNullOrEmpty(pattern)) return false;
            var rx = "^" + System.Text.RegularExpressions.Regex.Escape(pattern).Replace("\\*", ".*").Replace("\\?", ".") + "$";
            return System.Text.RegularExpressions.Regex.IsMatch(name, rx, System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        }

        static Material Convert(CharacterSpec spec, Material src, MaterialRule rule, CharacterReport report)
        {
            var shaderName = rule != null && !string.IsNullOrEmpty(rule.shader) ? rule.shader : spec.restyle.shader;
            var shader = Shader.Find(shaderName);
            if (shader == null) throw new Exception($"restyle: no shader named \"{shaderName}\" in the project");
            var safe = string.Concat(src.name.Select(ch => char.IsLetterOrDigit(ch) || ch == '_' || ch == '-' ? ch : '_'));
            var path = $"{spec.MaterialsDir}/{spec.name}_{safe}.mat";
            var mat = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (mat == null)
            {
                mat = new Material(shader) { name = $"{spec.name}_{safe}" };
                AssetDatabase.CreateAsset(mat, path);
            }
            else if (mat.shader != shader) mat.shader = shader;

            // what the imported material says, whatever pipeline it was written for
            var baseMap = Tex(src, "_BaseMap", "_MainTex", "_BaseColorMap");
            var color = Col(src, Color.white, "_BaseColor", "_Color");
            var normal = Tex(src, "_BumpMap", "_NormalMap");
            Set(mat, baseMap, "_BaseMap", "_MainTex");
            Set(mat, color, "_BaseColor", "_Color");
            Set(mat, normal, "_BumpMap");
            if (mat.HasProperty("_BumpMap")) Keyword(mat, "_NORMALMAP", normal != null);
            if (src.HasProperty("_Metallic")) Set(mat, src.GetFloat("_Metallic"), "_Metallic");
            if (src.HasProperty("_Smoothness")) Set(mat, src.GetFloat("_Smoothness"), "_Smoothness");
            else if (src.HasProperty("_Glossiness")) Set(mat, src.GetFloat("_Glossiness"), "_Smoothness");

            if (rule != null)
            {
                if (rule.baseMap == "none") Set(mat, (Texture)null, "_BaseMap", "_MainTex");
                else if (!string.IsNullOrEmpty(rule.baseMap))
                {
                    var tex = AssetDatabase.LoadAssetAtPath<Texture>(rule.baseMap);
                    if (tex == null) throw new Exception($"restyle: no texture at {rule.baseMap}");
                    Set(mat, tex, "_BaseMap", "_MainTex");
                }
                if (!string.IsNullOrEmpty(rule.color)) Set(mat, Parse(rule.color), "_BaseColor", "_Color");
                if (rule.smoothness >= 0f) Set(mat, rule.smoothness, "_Smoothness", "_Glossiness");
                if (rule.metallic >= 0f) Set(mat, rule.metallic, "_Metallic");
                if (!string.IsNullOrEmpty(rule.emission))
                {
                    Set(mat, Parse(rule.emission), "_EmissionColor");
                    Keyword(mat, "_EMISSION", true);
                    mat.globalIlluminationFlags = MaterialGlobalIlluminationFlags.BakedEmissive;
                }
                foreach (var f in rule.floats ?? new NamedFloat[0])
                {
                    if (!mat.HasProperty(f.name)) throw new Exception($"restyle: shader {shaderName} has no property {f.name}");
                    mat.SetFloat(f.name, f.value);
                }
                foreach (var c in rule.colors ?? new NamedColor[0])
                {
                    if (!mat.HasProperty(c.name)) throw new Exception($"restyle: shader {shaderName} has no property {c.name}");
                    mat.SetColor(c.name, Parse(c.value));
                }
            }
            EditorUtility.SetDirty(mat);
            report.materials.Add(new MaterialReport
            {
                slot = src.name, material = path, shader = shaderName, rule = rule != null ? rule.match : "",
                texture = Tex(mat, "_BaseMap", "_MainTex") != null,
            });
            return mat;
        }

        /// <summary>The textures the model's materials use as normal maps, imported as normal maps: a pack's PNG arrives
        /// as a plain texture, and the shader then reads its colours as a wrong normal. Done before anything loads the
        /// model: a texture import imports the model again, and objects loaded from it before are then stale.</summary>
        static void NormalMaps(string model, CharacterReport report)
        {
            var paths = AssetDatabase.LoadAllAssetsAtPath(model).OfType<Material>()
                .Select(m => Tex(m, "_BumpMap", "_NormalMap")).Where(t => t != null)
                .Select(AssetDatabase.GetAssetPath).Distinct().ToList();
            var changed = new List<string>();
            foreach (var path in paths)
            {
                if (!(AssetImporter.GetAtPath(path) is TextureImporter ti) || ti.textureType == TextureImporterType.NormalMap) continue;
                ti.textureType = TextureImporterType.NormalMap;
                ti.SaveAndReimport();
                changed.Add(Path.GetFileName(path));
            }
            if (changed.Count > 0) report.warnings.Add($"imported as normal maps (the model's materials use them as such): {string.Join(", ", changed)}");
        }

        static Texture Tex(Material m, params string[] names)
        {
            foreach (var n in names)
                if (m.HasProperty(n) && m.GetTexture(n) != null) return m.GetTexture(n);
            return null;
        }

        static Color Col(Material m, Color fallback, params string[] names)
        {
            foreach (var n in names)
                if (m.HasProperty(n)) return m.GetColor(n);
            return fallback;
        }

        static void Set(Material m, Texture value, params string[] names)
        {
            foreach (var n in names)
                if (m.HasProperty(n)) m.SetTexture(n, value);
        }

        static void Set(Material m, Color value, params string[] names)
        {
            foreach (var n in names)
                if (m.HasProperty(n)) m.SetColor(n, value);
        }

        static void Set(Material m, float value, params string[] names)
        {
            foreach (var n in names)
                if (m.HasProperty(n)) m.SetFloat(n, value);
        }

        static void Keyword(Material m, string keyword, bool on)
        {
            if (on) m.EnableKeyword(keyword);
            else m.DisableKeyword(keyword);
        }

        /// <summary>"#RRGGBB" as a colour. Never new Color(200, 80, 60): Color takes 0..1.</summary>
        static Color Parse(string hex)
        {
            if (!ColorUtility.TryParseHtmlString(hex, out var c)) throw new Exception($"restyle: \"{hex}\" is not a colour (#RRGGBB)");
            return c;
        }
    }
}
