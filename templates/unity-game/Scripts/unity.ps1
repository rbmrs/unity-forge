# __TITLE__: headless Unity runs for this project. Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 setup                  (first open: packages, URP, settings)
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 compile                (open, import, compile, quit)
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 step -Method <Ns.Class.Method> [-Render] [-NoQuit]
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 test [-Platform EditMode|PlayMode] [-Filter <name>]
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 build [-Development] [-Backend mono|il2cpp]
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 apk                    (mobile games: the Android APK)
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 play [-Scenario <n>] [-Render] [-Seconds 60] [-Extra "..."]
#   powershell -ExecutionPolicy Bypass -File Scripts/unity.ps1 shot [-Scene <Assets/...unity>] [-Width 1920] [-Height 1080]
# `step` runs one static editor method (Assets/Editor/Steps/) with -batchmode -executeMethod. -Render drops -nographics:
# only for steps that need the GPU (lightmap bakes, screenshots, shader warm-up).
# `shot` renders each build scene (or -Scene) from its main camera to Logs/shots/<scene>.png.
# Editor: $env:UNITY_EDITOR, else the version in ProjectSettings/ProjectVersion.txt under the Unity Hub editors folder
# ($env:UNITY_HUB_EDITORS, else C:\Program Files\Unity\Hub\Editor), else the newest installed patch of the same line.
# Unity locks the project: close any editor that has it open first. Logs go to Logs/unity-ps1/.
param(
  [Parameter(Position = 0)][ValidateSet('setup', 'compile', 'step', 'test', 'build', 'apk', 'play', 'shot')][string]$Mode,
  [string]$Method = '',
  [switch]$Render,
  [switch]$NoQuit,
  [ValidateSet('EditMode', 'PlayMode')][string]$Platform = 'EditMode',
  [string]$Filter = '',
  [switch]$Development,
  [ValidateSet('', 'mono', 'il2cpp')][string]$Backend = '',
  [int]$Scenario = 0,
  [int]$Seconds = 60,
  [string]$Extra = '',
  [string]$Scene = '',
  [int]$Width = 1920,
  [int]$Height = 1080
)
$ErrorActionPreference = 'Continue'
$Proj = Split-Path $PSScriptRoot -Parent
$Version = if ((Get-Content (Join-Path $Proj 'ProjectSettings\ProjectVersion.txt') -Raw) -match 'm_EditorVersion:\s*(\S+)') { $Matches[1] } else { '' }

# A Unity version as a sortable key: 6000.3.28f1 -> 6000.0003.0028.2.0001 (a < b < f < p).
function Get-VersionKey([string]$v) {
  if ($v -match '^(\d+)\.(\d+)\.(\d+)([abfp])(\d+)') { return '{0:D5}.{1:D4}.{2:D4}.{3}.{4:D4}' -f [int]$Matches[1], [int]$Matches[2], [int]$Matches[3], 'abfp'.IndexOf($Matches[4]), [int]$Matches[5] }
  return $null
}
function Find-Unity {
  if ($env:UNITY_EDITOR) { return $env:UNITY_EDITOR }
  $editors = if ($env:UNITY_HUB_EDITORS) { $env:UNITY_HUB_EDITORS } else { 'C:\Program Files\Unity\Hub\Editor' }
  $exact = Join-Path $editors "$Version\Editor\Unity.exe"
  if (Test-Path -LiteralPath $exact) { return $exact }
  # never an older editor, never another line: a newer patch of the same line only
  $want = Get-VersionKey $Version
  $line = (($Version -split '\.') | Select-Object -First 2) -join '.'
  $best = Get-ChildItem -LiteralPath $editors -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name.StartsWith("$line.") -and (Get-VersionKey $_.Name) -and [string]::CompareOrdinal((Get-VersionKey $_.Name), $want) -ge 0 -and (Test-Path (Join-Path $_.FullName 'Editor\Unity.exe')) } |
    Sort-Object { Get-VersionKey $_.Name } -Descending | Select-Object -First 1
  if ($best) { return (Join-Path $best.FullName 'Editor\Unity.exe') }
  return $null
}
$Unity = Find-Unity
if (-not $Unity -or -not (Test-Path -LiteralPath $Unity)) { Write-Error "Unity $Version not found: install it through Unity Hub (or set UNITY_EDITOR to its Unity.exe)"; exit 2 }
$Logs = Join-Path $Proj 'Logs\unity-ps1'
New-Item -ItemType Directory -Force $Logs | Out-Null
$t0 = Get-Date

function Invoke-Unity([string]$Log, [string[]]$More, [switch]$Graphics, [switch]$Quit) {
  Remove-Item -LiteralPath $Log -ErrorAction SilentlyContinue   # an editor that never starts must not show an old log
  $a = @('-batchmode', '-projectPath', $Proj, '-logFile', $Log)
  if (-not $Graphics) { $a += '-nographics' }
  if ($Quit) { $a += '-quit' }
  $a += $More
  & $Unity @a | Out-Null   # piped, so PowerShell waits for Unity.exe (a GUI program) to exit
  return $LASTEXITCODE
}
function Show-Errors([string]$Log) {
  if (-not (Test-Path $Log)) { Write-Host "no log: $Log"; return }
  Select-String -Path $Log -Pattern 'error CS\d+|\w+Exception: |Aborting batchmode|Scripts have compiler errors|executeMethod .* could not be found|another Unity instance|No valid Unity Editor license|\[forge\]' |
    Select-Object -Last 40 | ForEach-Object { $_.Line.Trim() }
  if (Select-String -Path $Log -Pattern 'No valid Unity Editor license' -Quiet) {
    Write-Host 'LICENCE: no activated Unity licence. Unity Hub > sign in > Settings > Licenses > Add, then run this again.'
  }
}
function Done([int]$Code) { Write-Host "exit code $Code ($([int]((Get-Date) - $t0).TotalSeconds) s)"; exit $Code }

switch ($Mode) {
  'setup' {
    # each run needs what the run before it installed (Assets/Editor/Tools/ProjectSetup.cs)
    $steps = @(
      @('packages', @('-executeMethod', '__PROJECT__.EditorTools.ProjectSetup.AddPackages'), $false),
      @('urp', @('-executeMethod', '__PROJECT__.EditorTools.Urp.UrpSetup.Apply'), $true),
      @('text', @('-executeMethod', '__PROJECT__.EditorTools.ProjectSetup.ImportTextEssentials'), $false),
      @('configure', @('-executeMethod', '__PROJECT__.EditorTools.ProjectSetup.Configure'), $true)
      # @mobile-setup@
    )
    foreach ($s in $steps) {
      $log = Join-Path $Logs "setup_$($s[0]).log"
      $code = Invoke-Unity $log $s[1] -Quit:$s[2]
      Show-Errors $log
      Write-Host "setup $($s[0]): exit code $code"
      if ($code -ne 0) { Done $code }
    }
    Done 0
  }
  'compile' {
    $log = Join-Path $Logs 'compile.log'
    $code = Invoke-Unity $log @() -Quit
    Show-Errors $log
    Done $code
  }
  'step' {
    if ($Method -notmatch '^[A-Za-z_][A-Za-z0-9_.]*\.[A-Za-z_][A-Za-z0-9_]*$') { Write-Error 'pass -Method <Namespace.Class.Method> (a static method of an editor step)'; exit 2 }
    $name = ($Method -split '\.')[-2..-1] -join '.'
    $log = Join-Path $Logs "step_$name.log"
    $code = Invoke-Unity $log @('-executeMethod', $Method) -Graphics:$Render -Quit:(-not $NoQuit)
    Show-Errors $log
    Done $code
  }
  'test' {
    # -runTests quits by itself: never with -quit
    $xml = Join-Path $Logs "tests_$Platform.xml"
    $log = Join-Path $Logs "tests_$Platform.log"
    $more = @('-runTests', '-testPlatform', $Platform, '-testResults', $xml)
    if ($Filter) { $more += @('-testFilter', $Filter) }
    Remove-Item -LiteralPath $xml -ErrorAction SilentlyContinue
    $code = Invoke-Unity $log $more
    if (Test-Path $xml) {
      $doc = [xml](Get-Content $xml -Raw)
      $run = $doc.'test-run'
      Write-Host "tests: $($run.total) total, $($run.passed) passed, $($run.failed) failed, $($run.skipped) skipped"
      $doc.SelectNodes("//test-case[@result='Failed']") | Select-Object -First 15 |
        ForEach-Object { Write-Host "  FAILED $($_.fullname): $($_.failure.message.'#cdata-section')" }
    } else { Show-Errors $log }
    Done $code
  }
  'build' {
    $log = Join-Path $Logs 'build.log'
    $more = @('-executeMethod', '__PROJECT__.EditorTools.BuildPlayer.BuildWindows', '-buildOut', (Join-Path $Proj 'Build\Windows'))
    if ($Development) { $more += '-development' }
    if ($Backend) { $more += @('-backend', $Backend) }
    $code = Invoke-Unity $log $more -Quit
    Show-Errors $log
    Done $code
  }
  'apk' {
    if (-not (Test-Path (Join-Path $Proj 'Assets\Editor\Tools\BuildAndroid.cs'))) { Write-Error 'not a mobile game (no Assets/Editor/Tools/BuildAndroid.cs)'; exit 2 }
    $log = Join-Path $Logs 'apk.log'
    $code = Invoke-Unity $log @('-buildTarget', 'Android', '-executeMethod', '__PROJECT__.EditorTools.BuildAndroid.Build', '-buildOut', (Join-Path $Proj 'Build\Android')) -Quit
    Show-Errors $log
    Done $code
  }
  'play' {
    $exe = Join-Path $Proj 'Build\Windows\__PROJECT__.exe'
    if (-not (Test-Path $exe)) { Write-Error "no player build at $exe (run: unity.ps1 build)"; exit 2 }
    $log = Join-Path $Logs 'play.log'
    Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
    $a = @('-logFile', $log)
    if ($Render) { $a += @('-screen-fullscreen', '0', '-screen-width', '1280', '-screen-height', '720') } else { $a += @('-batchmode', '-nographics') }
    if ($Scenario -gt 0) { $a += @('-scenario', "$Scenario") }
    $a += ($Extra -split ' ' | Where-Object { $_ })
    $psi = New-Object Diagnostics.ProcessStartInfo $exe, (($a | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' ')
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = Split-Path $exe
    $p = [Diagnostics.Process]::Start($psi)
    $code = if ($p.WaitForExit($Seconds * 1000)) { $p.ExitCode } else { Stop-Process -Id $p.Id -Force; 124 }
    if (Test-Path $log) { Select-String -Path $log -Pattern 'Exception|Error' | Select-Object -Last 20 | ForEach-Object { $_.Line.Trim() } }
    if ($code -eq 124) { Write-Host "stopped after $Seconds s (the timeout, not a crash)" }
    Done $code
  }
  'shot' {
    $log = Join-Path $Logs 'shot.log'
    $more = @('-executeMethod', '__PROJECT__.EditorTools.Shots.Capture', '-shotWidth', "$Width", '-shotHeight', "$Height")
    if ($Scene) { $more += @('-shotScene', $Scene) }
    $code = Invoke-Unity $log $more -Graphics -Quit
    Show-Errors $log
    Write-Host "shots: $(Join-Path $Proj 'Logs\shots')"
    Done $code
  }
}
