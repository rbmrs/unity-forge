// Override controllers: one base controller per character, and an AnimatorOverrideController per weapon or per
// character on the same rig, with other clips in some slots. Written by
//   python3 <forge>/tools/characters.py override <game> --character <Name> --name <Override> --slot attack=<clip> ...
// as Assets/Characters/<Name>/Overrides/<Override>.override.json, then built with the character:
//   Overrides/<Override>.overrideController    the base controller, the clips replaced (an override works per clip:
//                                              a clip that two slots share is replaced in both)
//   Overrides/<Name><Override>.prefab          with "prefab": true, a variant of the character's prefab on it
// The game swaps at run time with CharacterAnimator.UseController(overrideController). The states, transitions,
// parameters and thresholds stay the base's: a locomotion clip that measures another speed than the one it replaces
// fails the check (its feet would slide), and a replaced action gets its own measured events.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;

namespace __PROJECT__.EditorTools.Characters
{
    public static class CharacterOverrides
    {
        public static void Build(CharacterSpec spec, CharacterImport.Result imported, AnimatorController ctl, CharacterReport report)
        {
            foreach (var o in spec.overrides)
            {
                Directory.CreateDirectory(spec.OverridesDir);
                var path = o.ControllerPath(spec);
                var aoc = AssetDatabase.LoadAssetAtPath<AnimatorOverrideController>(path);
                if (aoc == null)
                {
                    aoc = new AnimatorOverrideController(ctl) { name = o.name };
                    AssetDatabase.CreateAsset(aoc, path);
                }
                else aoc.runtimeAnimatorController = ctl;
                var pairs = new List<KeyValuePair<AnimationClip, AnimationClip>>(aoc.overridesCount);
                aoc.GetOverrides(pairs);
                var replace = new Dictionary<AnimationClip, AnimationClip>();
                var problems = new List<string>();
                var lines = new List<string>();
                foreach (var s in spec.OverrideSlots().Where(s => s.variant == o.name))
                {
                    imported.clips.TryGetValue(s.id, out var from);
                    imported.clips.TryGetValue(CharacterSpec.ClipKey(s), out var to);
                    if (from == null || to == null) { problems.Add($"{s.id}: {(to == null ? $"no clip {s.clip} in {s.source}" : "the base slot has no clip")}"); continue; }
                    if (replace.TryGetValue(from, out var already) && already != to) problems.Add($"{s.id}: {from.name} is replaced twice, by {already.name} and {to.name}");
                    replace[from] = to;
                    var row = report.Row(s);
                    var baseRow = report.Slot(s.id);
                    if (row != null && baseRow != null && baseRow.speed > 0f)
                    {
                        // the tree keeps the base threshold: the new clip must walk at that speed
                        var off = row.speed < 0f ? float.MaxValue : Mathf.Abs(row.speed - baseRow.speed) / baseRow.speed;
                        if (off > 0.05f) problems.Add($"{s.id}: {to.name} measures {row.speed:0.00} m/s, the tree holds {baseRow.speed:0.00} (feet would slide: take a clip of that speed, or make it its own character)");
                    }
                    lines.Add($"{s.id} {from.name} -> {to.name}" + (row != null && row.measuredEvents.Count > 0 ? $" ({string.Join(" ", row.measuredEvents.Select(e => $"{e.name} {e.time:0.00}"))})" : ""));
                }
                for (var i = 0; i < pairs.Count; i++)
                    pairs[i] = new KeyValuePair<AnimationClip, AnimationClip>(pairs[i].Key, replace.TryGetValue(pairs[i].Key, out var to) ? to : null);
                aoc.ApplyOverrides(pairs);
                EditorUtility.SetDirty(aoc);
                AssetDatabase.SaveAssets();
                var done = pairs.Count(p => p.Value != null);
                if (!o.prefab && AssetDatabase.LoadAssetAtPath<GameObject>(o.PrefabPath(spec)) != null)
                {
                    AssetDatabase.DeleteAsset(o.PrefabPath(spec));   // the override no longer asks for its prefab
                    report.warnings.Add($"override {o.name}: {o.PrefabPath(spec)} removed (the override has no \"prefab\" any more)");
                }
                if (o.prefab)
                {
                    var basePrefab = AssetDatabase.LoadAssetAtPath<GameObject>(spec.PrefabPath);
                    var go = (GameObject)PrefabUtility.InstantiatePrefab(basePrefab);
                    try
                    {
                        go.name = spec.name + o.name;
                        go.GetComponent<Animator>().runtimeAnimatorController = aoc;
                        PrefabUtility.SaveAsPrefabAsset(go, o.PrefabPath(spec), out var saved);
                        if (!saved) problems.Add($"could not save {o.PrefabPath(spec)}");
                    }
                    finally { UnityEngine.Object.DestroyImmediate(go); }
                }
                report.Check($"override {o.name}", problems.Count == 0 && done == replace.Count && done > 0, problems.Count > 0 ? string.Join("; ", problems)
                    : $"{path}: {done} clip(s) replaced: {string.Join(", ", lines)}" + (o.prefab ? $"; prefab {o.PrefabPath(spec)}" : ""));
            }
        }
    }
}
