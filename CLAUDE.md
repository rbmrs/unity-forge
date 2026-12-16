# unity-forge

This repo is the kit, not a game. Games are created elsewhere (`%UNITY_FORGE_GAMES%`, else `%USERPROFILE%\UnityGames`).

- The repo is both the `unity-forge` plugin and its own `rbmrs` marketplace (`.claude-plugin/marketplace.json`,
  source `./`). Skills live in `skills/` and
  reach bundled files through `${CLAUDE_PLUGIN_ROOT}`. After editing anything the plugin ships, bump the version in
  `.claude-plugin/plugin.json` and push; installs pick it up with `/plugin marketplace update rbmrs`.
- `templates/unity-game/` is copied by `templates/new-game.ps1` with `__PROJECT__`, `__SLUG__`, `__TITLE__`,
  `__DESCRIPTION__`, `__UNITY_VERSION__` replaced (mobile adds `__ORIENTATION__`, `__PORTRAIT__`, `__PHONE_WIDTH__`,
  `__PHONE_HEIGHT__`, `__ANDROID_NAME__`). Keep the `# @mobile-setup@` line in `Scripts/unity.ps1`: new-game.ps1
  replaces it.
- Two runner families, kept in step: `.ps1` (Windows PowerShell 5.1: no `??`, no ternaries) and `.sh` (macOS / Linux,
  bash 3.2 compatible so macOS's /bin/bash and zsh users both run them). A change to `new-game.*` or
  `Scripts/unity.*` goes into both. Keep the `# @mobile-setup@` line in `Scripts/unity.sh` too.
- Unity version: no fixed line. new-game picks the newest installed LTS editor; the skill asks the person first.
