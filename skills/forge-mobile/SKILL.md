---
name: forge-mobile
description: 'Rules for a unity-forge game that is an Android phone game (made with forge.py new-game --platform mobile; its root has a Platform.json): one renderer and its budgets, touch controls, the back button, safe area, building and testing at phone size, the APK. Use with forge-game in every session on such a game.'
---

# Mobile game (Unity)

Your game is an Android phone game, landscape or portrait, played by touch. Everything in **forge-game** holds; where
it names a keyboard, mouse, Escape, a 1920x1080 window or a desktop player as the product, the rule here applies.
Commands are the macOS form; on Windows write `python` for `python3`.

## Start

- Create it with `python3 "<forge>/tools/forge.py" new-game ... --platform mobile --orientation landscape` (or
  `portrait`). Choose the orientation with the person first: it never changes after.
- It writes `Platform.json`, lays the mobile files over the skeleton (`Assets/Editor/Tools/Urp/MobileSetup.cs`,
  `Assets/Editor/Tools/BuildAndroid.cs`, `Assets/Scripts/Phone.cs`) and runs the mobile setup in the first open: the
  URP pipeline asset set for a phone, one quality level (`Mobile`), the Android player settings (package
  `com.<project in lower case>.game`, minSdk 26, targetSdk 34, arm64, IL2CPP, Vulkan, the orientation) and the desktop
  player's window at the phone's size. Keep those settings and `Phone.cs` as they came.
- Android only: no iOS target, no tablet-only layout.

## Rendering

- **One renderer everywhere:** URP through the one pipeline asset (`Assets/Settings/Rendering/URP_Pipeline.asset`) at
  the one quality level, on the phone and the PC alike. Never add a quality level, a second pipeline asset or a
  per-platform override: the desktop player would then draw what the phone does not. No HDRP, no ray tracing, no look that
  needs a desktop GPU (many shadowed real-time lights, heavy post stacks, high MSAA). Light with baked or simple
  real-time lighting; check every material in the built player (desktop shaders can come out black or flat).
- **Judge the game at phone size.** On the computer (macOS or Windows) it is its desktop player in a window of
  1920x1080 (landscape) or 1080x1920 (portrait): `python3 Scripts/forge.py build`, then
  `python3 Scripts/forge.py play --render`. `Phone.cs` forces that size and sets `AspectLock.Target` to the phone's
  shape, so any other window shape is letterboxed (forge-game, "Screen shape"). Screenshots you judge by come from
  such a play, never from the editor's Game view at another size.
- **Budgets for a mid-range phone,** in any view the player can reach: at most 500k triangles, 700 draw calls, 1 GB of
  textures. Design to them from the first scene: fewer, merged and instanced meshes, the SRP Batcher, deliberate
  texture sizes, few transparent layers, few real-time lights.
- The art style still decides the look: bring it to the phone with materials, baked light and colour, not desktop
  post-processing.

## Touch

- **Touch only.** Everything is done with fingers: on-screen buttons, a virtual stick, taps, drags and swipes on the
  world. Nothing only by key, mouse or gamepad. Build controls as uGUI (or UI Toolkit) read through the Input System:
  `OnScreenStick`, `OnScreenButton`, the UI module's pointer events, or `Touchscreen.current` / EnhancedTouch for the
  world. In the desktop player a mouse click acts as a pointer on the UI, so the person can try it with the mouse; a
  control that reads only `Touchscreen` ignores the mouse.
- **The back button** is `<Keyboard>/escape` to the Input System. It does what Escape does on desktop: opens pause in
  play, closes what is open, goes back one screen in menus. It never quits without asking.
- **Sized for a thumb:** controls large and apart, inside `Screen.safeArea` (away from edges, the camera cut-out and
  the gesture bar), never under resting hands. Text readable at phone size.
- **One orientation:** the layout is built for the game's orientation alone and fills it.
- **Pause when the app leaves the foreground** (`OnApplicationPause(true)`) and come back to the pause menu.
  `runInBackground` stays on for the desktop player; Android pauses the app itself.

## Quality bar

Main menu, settings (volume, touch sensitivity where there is look or aim), pause on the back button, save/load where
it fits, HUD, sound, clear win/lose, the desktop player at phone size, and the Android APK (arm64, IL2CPP). Touch
controls whose size, place and response a player feels, and views inside the budgets.

## Building the APK

- `python3 Scripts/forge.py apk` writes `Build/Android/<Project>.apk`, signed with Unity's debug key (installs on a
  phone for testing; not a store upload).
- It needs the editor's **Android Build Support** module with OpenJDK and the Android SDK & NDK tools (Unity Hub >
  Installs > the editor > Add modules). Without it the build stops and says so; `forge.py machine-setup` notes when
  no editor has it.
- Install on a phone with `adb install -r Build/Android/<Project>.apk` (USB debugging on; `adb` is in the module's
  SDK `platform-tools` folder), or copy the file over.
- Day to day, build and test the desktop player; build the APK for phone playtests and releases.
