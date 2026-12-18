// One run from a character's spec to a character that plays: import settings, measurement, Animator Controller, prefab,
// checks, and a strip of poses to look at.
//   python3 <forge>/tools/characters.py add <game> --genre <genre> --tier m      writes the spec, then runs this
//   python3 <forge>/tools/characters.py build <game> [--character <Name>]        runs this again after a spec edit
//   python3 <forge>/tools/characters.py gate-unity <game>                          the same checks and gates, building nothing
//   python3 Scripts/forge.py step --method __PROJECT__.EditorTools.Characters.CharacterPipeline.Run --render
// The last form builds every spec in Assets/Characters. The environment variable FORGE_CHARACTER names one spec;
// FORGE_CHARACTER_STRIP=0 skips the strip. The strip needs graphics (--render); without them it is skipped.
// Output: Assets/Characters/<Name>/<Name>.controller, <Name>.prefab, Materials/; Logs/characters/<Name>.report.json
// and <Name>_strip.png. The run exits 1 when a check or a fixed gate fails; a failed [P] gate (a proposed threshold)
// warns, and stops too with FORGE_STRICT=1 (CharacterGates.cs, references/gates.md).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
using Debug = UnityEngine.Debug;

namespace __PROJECT__.EditorTools.Characters
{
    public static class CharacterPipeline
    {
        sealed class StopBuild : Exception { }

        public static void Run()
        {
            AudioListener.volume = 0f;   // the strips and gates step clips: a hooked-up footstep must stay silent
            var only = Environment.GetEnvironmentVariable("FORGE_CHARACTER");
            var names = string.IsNullOrEmpty(only) ? CharacterSpec.Names() : new List<string> { only };
            if (names.Count == 0)
            {
                ForgeLog.Row("character", "-", new Dictionary<string, object> { ["error"] = $"no spec in {CharacterSpec.Folder}: run characters.py add" }, status: "failed");
                EditorApplication.Exit(1);
                return;
            }
            var strip = Environment.GetEnvironmentVariable("FORGE_CHARACTER_STRIP") != "0";
            var ok = true;
            foreach (var name in names) ok &= Build(name, strip);
            if (!ok) EditorApplication.Exit(1);
        }

        /// <summary>Builds one character. True when every check passed.</summary>
        public static bool Build(string name, bool strip)
        {
            var report = new CharacterReport { name = name };
            var errors = new List<string>();
            void Console(string message, string stack, LogType type)
            {
                if ((type == LogType.Error || type == LogType.Exception || type == LogType.Assert) && !message.StartsWith("[forge]", StringComparison.Ordinal))
                    errors.Add(message.Split('\n')[0]);
            }
            Application.logMessageReceived += Console;
            var clock = Stopwatch.StartNew();
            void Phase(string phase)
            {
                report.timings.Add(new Timing { phase = phase, seconds = (float)clock.Elapsed.TotalSeconds });
                clock.Restart();
            }
            try
            {
                var spec = CharacterSpec.Load(name);
                report.rig = spec.rig;
                System.IO.Directory.CreateDirectory(spec.Dir);

                var imported = CharacterImport.Apply(spec, report);
                Phase("import settings (rig, scale, clips)");
                if (imported.model == null) throw new Exception($"{spec.model} did not import as a model");
                // the avatar, the import log and a clip for every slot: the same front gate-unity runs
                if (!CharacterGates.Front(spec, imported, report)) throw new StopBuild();

                CharacterMeasure.Run(spec, imported, report);
                Phase("measure (speed, footsteps, seams)");

                // a forward gait the Animator plays off its facing gets a rotation offset, then everything is measured
                // again on the clips as they now play
                // and a moving loop whose planted soles the Animator lifts or sinks gets a height offset
                var yaws = CharacterMeasure.Yaws(spec, report);
                var heights = CharacterMeasure.Heights(spec, report);
                if (yaws.Count > 0 || heights.Count > 0)
                {
                    string Id(SlotReport r) => CharacterImport.ClipId(r.source, r.mirror ? r.clip + CharacterSpec.MirrorSuffix : r.clip);
                    var rows = spec.AllSlots().Select(s => report.Row(s)).Where(r => r != null).ToList();
                    var turned = rows.Where(r => yaws.ContainsKey(Id(r))).Select(r => $"{r.id} {r.heading:0.0}").ToList();
                    var lowered = rows.Where(r => heights.ContainsKey(Id(r))).Select(r => $"{r.id} {r.soleLift * 100f:0.0}").ToList();
                    imported = CharacterImport.Apply(spec, report, null, yaws, heights);
                    report.slots.Clear();
                    report.overrides.Clear();
                    CharacterMeasure.Run(spec, imported, report);
                    if (turned.Count > 0) report.warnings.Add($"turned straight ahead in the Animator (degrees it ran to the right): {string.Join(", ", turned)}");
                    if (lowered.Count > 0) report.warnings.Add($"planted soles put at the rest pose's height in the Animator (cm they stood above it): {string.Join(", ", lowered)}");
                    Phase("forward gaits turned straight, loops put on the ground (importer offsets), measured again");
                }

                var events = CharacterImport.MeasuredEvents(spec, report);
                if (events.Count > 0)
                {
                    imported = CharacterImport.Apply(spec, report, events);   // imports again only when the events changed
                    Phase("measured events: footsteps, hit windows (import again if new)");
                }

                var ctl = CharacterAnimatorBuilder.Build(spec, imported, report);
                Phase("animator controller");
                CharacterAnimatorBuilder.Prefab(spec, imported, ctl, report);
                Phase("prefab and restyle");
                if (spec.overrides.Count > 0)
                {
                    CharacterOverrides.Build(spec, imported, ctl, report);
                    Phase("override controllers");
                }
                CharacterAnimatorBuilder.Verify(spec, imported, report);
                Phase("checks");
                // the Unity gates, the same code as characters.py gate-unity (before the strip: it opens a new scene)
                CharacterGates.All(spec, imported, report, CharacterGates.Options.For(spec), Phase);

                if (strip && SystemInfo.graphicsDeviceType == GraphicsDeviceType.Null)
                    report.warnings.Add("no strip: this run has no graphics (run the step with --render)");
                else if (strip)
                {
                    CharacterStrip.Render(spec, report);
                    Phase("strips (Animator stepped through every state of every layer)");
                }
            }
            catch (StopBuild) { }
            catch (Exception e)
            {
                report.Check("pipeline", false, e.Message);
                Debug.LogException(e);
            }
            finally
            {
                Application.logMessageReceived -= Console;
            }
            // an error a failed check already tells is not told twice
            errors = errors.Where(e => !report.checks.Any(c => !c.ok && (e.Contains(c.detail) || c.detail.Contains(e)))).ToList();
            report.Check("console", errors.Count == 0, errors.Count == 0 ? "no errors logged" : $"{errors.Count} error(s): {string.Join(" | ", errors.Take(4))}");
            report.Save();

            // a failed [P] gate warns (its threshold is a proposal); with FORGE_STRICT=1 (add or build --strict) it stops too
            var failed = report.checks.Where(c => CharacterReport.Stops(c, CharacterReport.Strict)).ToList();
            var warned = report.checks.Where(c => !c.ok && !failed.Contains(c)).ToList();
            var locomotion = report.slots.Where(s => s.wire == "locomotion" && s.threshold >= 0f).OrderBy(s => s.threshold);
            ForgeLog.Row("character", name, new Dictionary<string, object>
            {
                ["rig"] = report.rig,
                ["slots"] = report.slots.Count,
                ["thresholds"] = locomotion.Select(s => $"{s.id} {s.threshold:0.###}").ToArray(),
                ["checks"] = $"{report.checks.Count - failed.Count - warned.Count}/{report.checks.Count}" + (warned.Count > 0 ? $", {warned.Count} [P] gate(s) warn" : ""),
                ["strip"] = string.IsNullOrEmpty(report.strip) ? "-" : report.strip,
            }, status: failed.Count == 0 ? "ok" : "failed");
            foreach (var c in failed) ForgeLog.Row("character.check", $"{name} {c.id} {c.name}".Replace("  ", " "), new Dictionary<string, object> { ["detail"] = c.detail }, status: "failed");
            foreach (var c in warned) ForgeLog.Row("character.check", $"{name} {c.id} {c.name}", new Dictionary<string, object> { ["value"] = c.value, ["detail"] = c.detail }, status: "warning");
            return failed.Count == 0;
        }
    }
}
