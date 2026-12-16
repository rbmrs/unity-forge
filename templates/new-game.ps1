<#
.SYNOPSIS
  Create a new Unity game from templates\unity-game: the project skeleton, Scripts\unity.ps1, git + LFS, the
  first editor open (packages, URP, Input System, TextMeshPro, player settings) and a private GitHub repo.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File templates\new-game.ps1 -Slug island-survival -Title "Island Survival" -Description "Stranded on a tropical island"
.EXAMPLE
  ... -Slug tap-tower -Platform mobile -Orientation portrait
  An Android phone game: the skeleton with templates\unity-game-mobile laid over it and Platform.json at its root.
.NOTES
  -Path defaults to <games>\<slug>, where <games> is $env:UNITY_FORGE_GAMES, else %USERPROFILE%\UnityGames. Keep it
  short: Unity fails on paths over 260 characters under Library\PackageCache.
  The GitHub repo is <owner>/<slug>, private, pushed after the first open. -Owner defaults to the signed-in gh user.
  -NoGitHub skips it (offline).
#>
param(
    [Parameter(Mandatory = $true)][ValidatePattern('^(?!.*--)[a-z0-9][a-z0-9-]*[a-z0-9]$', Options = 'None')][string]$Slug,
    [string]$Path,
    # C# namespace, assembly prefix and exe name; default from the slug: island-survival -> IslandSurvival
    [string]$Project,
    # default from the slug: Island Survival
    [string]$Title,
    [string]$Description = '',
    # default: the newest installed LTS editor
    [string]$UnityVersion,
    [ValidateSet('desktop', 'mobile')][string]$Platform = 'desktop',
    [ValidateSet('landscape', 'portrait')][string]$Orientation,
    [string]$Owner,
    [switch]$NoSetup,
    [switch]$NoGitHub
)
$ErrorActionPreference = 'Stop'
$games = if ($env:UNITY_FORGE_GAMES) { $env:UNITY_FORGE_GAMES } else { Join-Path $env:USERPROFILE 'UnityGames' }
if (-not $Path) { $Path = Join-Path $games $Slug }
if ($Platform -eq 'mobile' -and -not $Orientation) { throw 'a mobile game is held one way: pass -Orientation landscape or -Orientation portrait' }
if ($Platform -ne 'mobile' -and $Orientation) { throw '-Orientation goes with -Platform mobile' }
$words = $Slug -split '-'
if (-not $Project) { $Project = ($words | ForEach-Object { $_.Substring(0, 1).ToUpperInvariant() + $_.Substring(1) }) -join '' }
if (-not $Title) { $Title = ($words | ForEach-Object { $_.Substring(0, 1).ToUpperInvariant() + $_.Substring(1) }) -join ' ' }
if ($Project -cnotmatch '^[A-Z][A-Za-z0-9]{1,30}$') { throw "project name '$Project' must be PascalCase letters/digits (pass -Project)" }
# the title lands in C# string literals (ProjectSetup.cs) and in a comment line of Scripts\unity.ps1
if ($Title -match '["\\\r\n]') { throw "no quotes, backslashes or line breaks in the title: '$Title'" }
if ((Test-Path -LiteralPath $Path) -and @(Get-ChildItem -LiteralPath $Path -Force).Count) { throw "$Path exists and is not empty" }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'git not found (run setup.ps1 first)' }

# The editor: the newest installed LTS final patch, unless -UnityVersion names one. LTS lines come from Unity's release
# API, else a known list. With no LTS installed it stops, lists what is installed and the latest LTS: choose, then
# pass -UnityVersion.
$editors = if ($env:UNITY_HUB_EDITORS) { $env:UNITY_HUB_EDITORS } else { 'C:\Program Files\Unity\Hub\Editor' }
function Get-VersionKey([string]$v) {
    if ($v -match '^(\d+)\.(\d+)\.(\d+)([abfp])(\d+)') { return '{0:D5}.{1:D4}.{2:D4}.{3}.{4:D4}' -f [int]$Matches[1], [int]$Matches[2], [int]$Matches[3], 'abfp'.IndexOf($Matches[4]), [int]$Matches[5] }
    return '0'
}
$installed = @(Get-ChildItem -LiteralPath $editors -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -cmatch '^\d+\.\d+\.\d+[abfp]\d+$' -and (Test-Path (Join-Path $_.FullName 'Editor\Unity.exe')) } |
    Select-Object -ExpandProperty Name)
$ltsLines = @('2021.3', '2022.3', '6000.0', '6000.3', '6000.7')
$latestLts = 'unknown (offline)'
try {
    $r = Invoke-RestMethod -TimeoutSec 15 'https://services.api.unity.com/unity/editor/release/v1/releases?stream=LTS&limit=25&order=RELEASE_DATE_DESC'
    if ($r.results) {
        # at most 25 releases come back: keep the known lines too
        $ltsLines = @($ltsLines + @($r.results | ForEach-Object { ($_.version -split '\.')[0..1] -join '.' }) | Select-Object -Unique)
        $latestLts = $r.results[0].version
    }
} catch { }
if (-not $UnityVersion) {
    $UnityVersion = $installed | Where-Object { $_ -cmatch 'f\d+$' -and $ltsLines -contains ((($_ -split '\.')[0..1]) -join '.') } |
        Sort-Object { Get-VersionKey $_ } -Descending | Select-Object -First 1
    if (-not $UnityVersion) { throw "no LTS editor under $editors (installed: $($installed -join ', '); latest LTS: $latestLts): install the latest LTS through Unity Hub, or pass -UnityVersion <an installed version>" }
}
if ($installed -notcontains $UnityVersion) { throw "Unity $UnityVersion is not installed under $editors" }

$map = [ordered]@{ '__PROJECT__' = $Project; '__SLUG__' = $Slug; '__TITLE__' = $Title; '__DESCRIPTION__' = $Description; '__UNITY_VERSION__' = $UnityVersion }
if ($Platform -eq 'mobile') {
    $phone = if ($Orientation -eq 'portrait') { @(1080, 1920) } else { @(1920, 1080) }
    $map['__ORIENTATION__'] = $Orientation
    $map['__PORTRAIT__'] = if ($Orientation -eq 'portrait') { 'true' } else { 'false' }
    $map['__PHONE_WIDTH__'] = "$($phone[0])"
    $map['__PHONE_HEIGHT__'] = "$($phone[1])"
    $map['__ANDROID_NAME__'] = $Project.ToLowerInvariant()
}
$utf8 = New-Object Text.UTF8Encoding($false)
function Expand([string]$s) { foreach ($k in $map.Keys) { $s = $s.Replace($k, $map[$k]) }; return $s }
function Copy-Template([string]$From) {
    foreach ($f in Get-ChildItem -LiteralPath $From -Recurse -File -Force) {
        $dst = Join-Path $Path (Expand ($f.FullName.Substring($From.Length + 1)))
        New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
        [IO.File]::WriteAllText($dst, (Expand ([IO.File]::ReadAllText($f.FullName))).Replace("`r`n", "`n"), $utf8)
    }
}

New-Item -ItemType Directory -Force $Path | Out-Null
$Path = (Resolve-Path -LiteralPath $Path).Path
Copy-Template (Join-Path $PSScriptRoot 'unity-game')
if ($Platform -eq 'mobile') {
    Copy-Template (Join-Path $PSScriptRoot 'unity-game-mobile')
    # the mobile setup runs fifth in the first open, after Configure
    $u = Join-Path $Path 'Scripts\unity.ps1'
    $line = "`$true),`n      @('mobile', @('-executeMethod', '$Project.EditorTools.Urp.MobileSetup.Apply'), `$true)"
    [IO.File]::WriteAllText($u, ([IO.File]::ReadAllText($u)).Replace("`$true)`n      # @mobile-setup@", $line), $utf8)
    [IO.File]::WriteAllText((Join-Path $Path 'Platform.json'), (([ordered]@{ platform = 'mobile'; orientation = $Orientation } | ConvertTo-Json -Compress) + "`n"), $utf8)
} else {
    $u = Join-Path $Path 'Scripts\unity.ps1'
    [IO.File]::WriteAllText($u, ([IO.File]::ReadAllText($u)).Replace("`n      # @mobile-setup@", ''), $utf8)
}

function Invoke-Git { $ErrorActionPreference = 'Continue'; & git -C $Path @args 2>&1 | Out-Null; return $LASTEXITCODE }
function Commit-All([string]$Message) {
    Invoke-Git add -A | Out-Null
    if ((Invoke-Git commit -q -m $Message) -ne 0) { throw "commit failed (git user.name / user.email set?): set them, delete $Path and run again" }
    $ErrorActionPreference = 'Continue'
    return (& git -C $Path rev-parse --short HEAD)
}
Invoke-Git init -q -b main | Out-Null
Invoke-Git lfs install --local | Out-Null
$sha = Commit-All "Create the $Title project (Unity $UnityVersion skeleton)"

$setup = 'skipped (-NoSetup): run Scripts/unity.ps1 setup, then commit'
if (-not $NoSetup) {
    Write-Host "first editor open with Unity $UnityVersion (packages, URP, settings; a few minutes)"
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Path 'Scripts\unity.ps1') setup
    if ($LASTEXITCODE -eq 0) { $setup = "done, commit $(Commit-All 'Set up packages, URP and the shared player settings')" }
    else { $setup = "FAILED (exit $LASTEXITCODE): read Logs/unity-ps1/setup_*.log, fix it (licence? network?), run Scripts/unity.ps1 setup again, then commit" }
}

$remote = 'none (-NoGitHub)'
if (-not $NoGitHub) {
    $ErrorActionPreference = 'Continue'
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { $remote = 'none: gh not installed (run setup.ps1)' }
    else {
        & gh auth status 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { $remote = 'none: not signed in (gh auth login), then: gh repo create <owner>/' + $Slug + ' --private --source . --push' }
        else {
            if (-not $Owner) { $Owner = (& gh api user --jq .login).Trim() }
            $full = "$Owner/$Slug"
            & gh repo view $full --json name 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) { $remote = "none: $full already exists (not linked; check it, then git remote add origin)" }
            else {
                & gh repo create $full --private --description $Title --source $Path --remote origin --push 2>&1 | Out-Host
                $remote = if ($LASTEXITCODE -eq 0) { "https://github.com/$full (private, pushed)" } else { "FAILED to create $full" }
            }
        }
    }
    $ErrorActionPreference = 'Stop'
}

Write-Host "created $Title ($Project, Unity $UnityVersion) at $Path"
if ($Platform -eq 'mobile') { Write-Host "  platform: Android phone, $Orientation" }
Write-Host "  first commit: $sha"
Write-Host "  first open: $setup"
Write-Host "  remote: $remote"
