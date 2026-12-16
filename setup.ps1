<#
.SYNOPSIS
  Set up a Windows PC for unity-forge: the toolchain, the Claude Code skills and the games folder. Safe to run again.
.DESCRIPTION
  1. Installs what is missing through winget (asks once): Git, Git LFS, GitHub CLI, Python 3.12, Unity Hub, ffmpeg.
  2. git lfs install; checks git user.name / user.email.
  3. Installs the skills as the unity-forge plugin (rbmrs marketplace).
  4. Creates the games folder (-Games, else $env:UNITY_FORGE_GAMES, else %USERPROFILE%\UnityGames) with a CLAUDE.md
     that points sessions there at the skills. A -Games other than the default is saved as UNITY_FORGE_GAMES.
  5. Reports what only you can do: Unity Hub sign-in and licence, the 6.3 LTS editor, gh auth login, Windows long paths.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File setup.ps1
  powershell -ExecutionPolicy Bypass -File setup.ps1 -Yes -SkipInstall
#>
param(
    [string]$Games,
    [switch]$SkipInstall,
    [switch]$Yes
)
$ErrorActionPreference = 'Continue'
$forge = $PSScriptRoot
$todo = New-Object System.Collections.Generic.List[string]
function Has([string]$c) { [bool](Get-Command $c -ErrorAction SilentlyContinue) }
function Ask([string]$q) { if ($Yes) { return $true }; return (Read-Host "$q [Y/n]") -notmatch '^[nN]' }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User') }
function Get-UnityHub {
    foreach ($p in "$env:ProgramFiles\Unity Hub\Unity Hub.exe", "$env:LOCALAPPDATA\Programs\Unity Hub\Unity Hub.exe") { if (Test-Path $p) { return $p } }
    try { if (Get-AppxPackage -Name 'UnityTechnologies.UnityHub' -ErrorAction Stop) { return 'appx' } } catch { }
    return $null
}

# --- 1. toolchain ---------------------------------------------------------------------------------------------------
Write-Host '1. toolchain'
$packages = @(
    @{ id = 'Git.Git'; name = 'Git'; test = { Has git } },
    @{ id = 'GitHub.GitLFS'; name = 'Git LFS'; test = { (Has git) -and ((& git lfs version 2>$null) -match 'git-lfs') } },
    @{ id = 'GitHub.cli'; name = 'GitHub CLI'; test = { Has gh } },
    @{ id = 'Python.Python.3.12'; name = 'Python 3.12'; test = { (Has python) -and ((& python --version 2>&1) -match 'Python 3') } },
    @{ id = 'Unity.UnityHub'; name = 'Unity Hub'; test = { [bool](Get-UnityHub) } },
    @{ id = 'Gyan.FFmpeg'; name = 'ffmpeg'; test = { Has ffmpeg } }
)
$missing = @($packages | Where-Object { -not (& $_.test) })
foreach ($p in $packages) { if ($missing -notcontains $p) { Write-Host "  ok       $($p.name)" } }
if ($missing.Count) {
    Write-Host "  missing: $(($missing | ForEach-Object { $_.name }) -join ', ')"
    if ($SkipInstall -or -not (Has winget)) {
        foreach ($p in $missing) { $todo.Add("install $($p.name): winget install -e --id $($p.id)") }
    } elseif (Ask '  Install them with winget?') {
        foreach ($p in $missing) {
            Write-Host "  winget install $($p.id)"
            & winget install -e --id $p.id --accept-package-agreements --accept-source-agreements --silent | Out-Host
        }
        Refresh-Path
        foreach ($p in $missing) { if (-not (& $p.test)) { $todo.Add("install $($p.name) (winget install -e --id $($p.id)); a new terminal may be needed") } }
    } else { foreach ($p in $missing) { $todo.Add("install $($p.name): winget install -e --id $($p.id)") } }
}

# --- 2. git ---------------------------------------------------------------------------------------------------------
Write-Host '2. git'
if (Has git) {
    & git lfs install 2>&1 | Out-Null
    foreach ($k in 'user.name', 'user.email') {
        if (-not (& git config --global $k)) { $todo.Add("set git $($k): git config --global $k `"...`"") } else { Write-Host "  ok       $k" }
    }
}

# --- 3. skills ------------------------------------------------------------------------------------------------------
Write-Host '3. skills'
if (Has claude) {
    & claude plugin marketplace add rbmrs/unity-forge 2>&1 | Out-Null
    & claude plugin install unity-forge@rbmrs 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { Write-Host '  ok       plugin unity-forge@rbmrs' }
    else { $todo.Add('install the skills in Claude Code: /plugin marketplace add rbmrs/unity-forge, then /plugin install unity-forge@rbmrs') }
} else { $todo.Add('install Claude Code, then in it: /plugin marketplace add rbmrs/unity-forge and /plugin install unity-forge@rbmrs') }

# --- 4. games folder ------------------------------------------------------------------------------------------------
Write-Host '4. games folder'
$default = Join-Path $env:USERPROFILE 'UnityGames'
if (-not $Games) { $Games = if ($env:UNITY_FORGE_GAMES) { $env:UNITY_FORGE_GAMES } else { $default } }
New-Item -ItemType Directory -Force $Games | Out-Null
if ($Games -ne $default) {
    [Environment]::SetEnvironmentVariable('UNITY_FORGE_GAMES', $Games, 'User')
    Write-Host "  saved    UNITY_FORGE_GAMES=$Games"
}
if ($Games.Length -gt 40) { $todo.Add("the games folder path is long ($($Games.Length) chars): Unity fails past 260 under Library\PackageCache; prefer a short one (-Games C:\Games)") }
$claudeMd = @"
# Unity games (unity-forge)

Each folder here is one Unity 6.3 LTS game made with unity-forge ($forge).

- Read the **forge-game** skill before any game work; **forge-sound** for any sound; **forge-mobile** for a game with
  a Platform.json.
- New game: ``powershell -ExecutionPolicy Bypass -File $forge\templates\new-game.ps1 -Slug <slug> -Title "<Title>" -Description "<one line>"``
- Art styles: ``python $forge\tools\art-style.py pick --genre <genre>``; sounds: ``python $forge\tools\sfx.py search "<query>"``.
- Work inside one game's folder at a time; each game is its own git repo.
"@
[IO.File]::WriteAllText((Join-Path $Games 'CLAUDE.md'), $claudeMd, (New-Object Text.UTF8Encoding($false)))
Write-Host "  ok       $Games (CLAUDE.md written)"

# --- 5. what only you can do ------------------------------------------------------------------------------------------
Write-Host '5. checks'
$editors = if ($env:UNITY_HUB_EDITORS) { $env:UNITY_HUB_EDITORS } else { 'C:\Program Files\Unity\Hub\Editor' }
$unity = Get-ChildItem -LiteralPath $editors -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^6000\.3\.' } | Select-Object -First 1
if ($unity) { Write-Host "  ok       Unity $($unity.Name)" } else { $todo.Add('Unity Hub: sign in, add a licence (Settings > Licenses), install the newest 6000.3 LTS editor with Windows Build Support (IL2CPP)') }
if ($unity -and -not (Test-Path (Join-Path $unity.FullName 'Editor\Data\PlaybackEngines\AndroidPlayer'))) { Write-Host '  note     no Android Build Support module (only needed for mobile APKs)' }
if (Has gh) { & gh auth status 2>&1 | Out-Null; if ($LASTEXITCODE -eq 0) { Write-Host '  ok       gh signed in' } else { $todo.Add('sign in to GitHub (new games get a private repo): gh auth login --web') } }
$lp = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction SilentlyContinue).LongPathsEnabled
if ($lp -eq 1) { Write-Host '  ok       long paths' } else { $todo.Add('enable Windows long paths (admin PowerShell): Set-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem LongPathsEnabled 1') }

Write-Host ''
if ($todo.Count) { Write-Host 'TODO:'; $todo | ForEach-Object { Write-Host "  - $_" } } else { Write-Host 'All set. Start a session in the games folder: cd' $Games '; claude' }
