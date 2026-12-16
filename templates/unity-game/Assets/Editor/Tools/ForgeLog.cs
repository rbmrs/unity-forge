// One console line per editor-tool result, so Scripts/unity.ps1 can show what a headless run did.
// Lines start with "[forge]"; unity.ps1 prints them from the run's log. Nothing is written to disk.
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace __PROJECT__.EditorTools
{
    public static class ForgeLog
    {
        /// <summary>The project folder (the parent of Assets/).</summary>
        public static string ProjectRoot => Directory.GetParent(Application.dataPath).FullName;

        /// <summary>Logs "[forge] op target status {k=v, ...}". Status is "ok" or "failed".</summary>
        public static void Row(string op, string target, IDictionary<string, object> parameters = null, string status = "ok")
        {
            var details = parameters == null ? "" : " " + string.Join(", ", parameters.Select(kv => $"{kv.Key}={Format(kv.Value)}"));
            var line = $"[forge] {op} {target} {(status == "failed" ? "FAILED" : "ok")}{details}";
            if (status == "failed") Debug.LogError(line);
            else Debug.Log(line);
        }

        static string Format(object v)
        {
            if (v is string s) return s;
            if (v is IEnumerable e) return "[" + string.Join(", ", e.Cast<object>().Select(Format)) + "]";
            return v?.ToString() ?? "null";
        }
    }
}
