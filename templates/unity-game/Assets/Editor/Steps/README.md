# Editor steps

Static C# methods that build or change content: scenes, prefabs, materials, imports, lighting, build settings. Run
one headless with:

    powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 step -Method __PROJECT__.EditorSteps.<Class>.<Method>

Why steps instead of hand edits: Unity's YAML is full of GUIDs and fileIDs, and one wrong value breaks references
silently. Code that calls `EditorSceneManager`, `PrefabUtility`, `AssetDatabase` and `SerializedObject` stays correct
and can be run again.

- One class per file, namespace `__PROJECT__.EditorSteps`.
- Reach files through the project (`"Assets/..."`), never absolute paths.
- Open a scene first, then load the assets you assign; read references back before saving.
- Create a folder before `EditorSceneManager.SaveScene` into it, and check what it returns.
- `-Render` for steps that need the GPU (lightmap bakes, screenshots); `-NoQuit` for `AssetDatabase.ImportPackage`
  (it finishes on the editor's update loop: exit from `importPackageCompleted`).
- Log a result line with `__PROJECT__.EditorTools.ForgeLog.Row(op, target, details)`; `unity.ps1` prints it.
