#!/usr/bin/env bash
# __TITLE__: headless Unity runs for this project (macOS / Linux; Windows uses Scripts/unity.ps1). Run from the
# project folder, from any shell (zsh, bash):
#   Scripts/unity.sh setup                                         (first open: packages, URP, settings)
#   Scripts/unity.sh compile                                       (open, import, compile, quit)
#   Scripts/unity.sh step --method <Ns.Class.Method> [--render] [--no-quit]
#   Scripts/unity.sh test [--platform EditMode|PlayMode] [--filter <name>]
#   Scripts/unity.sh build [--development] [--backend mono|il2cpp] [--target mac|windows|linux]
#   Scripts/unity.sh apk                                           (mobile games: the Android APK)
#   Scripts/unity.sh play [--scenario <n>] [--render] [--seconds 60] [--extra "..."]
#   Scripts/unity.sh shot [--scene <Assets/...unity>] [--width 1920] [--height 1080]
# Flags also accept the PowerShell spelling (-Method, -Render, -NoQuit ...).
# `build` defaults to this machine's player: Build/macOS/__PROJECT__.app on macOS, Build/Linux on Linux.
# `step` runs one static editor method (Assets/Editor/Steps/) with -batchmode -executeMethod. --render drops
# -nographics: only for steps that need the GPU (lightmap bakes, screenshots, shader warm-up).
# `shot` renders each build scene (or --scene) from its main camera to Logs/shots/<scene>.png.
# Editor: $UNITY_EDITOR, else the version in ProjectSettings/ProjectVersion.txt under the Unity Hub editors folder
# ($UNITY_HUB_EDITORS, else /Applications/Unity/Hub/Editor or ~/Unity/Hub/Editor), else the newest installed patch of
# the same line. Unity locks the project: close any editor that has it open first. Logs go to Logs/unity-sh/.
set -uo pipefail

mode="${1:-}"; [ $# -gt 0 ] && shift
method='' render=0 no_quit=0 platform=EditMode filter='' development=0 backend='' target='' scenario=0 seconds=60
extra='' scene='' width=1920 height=1080
while [ $# -gt 0 ]; do
  key="$(printf '%s' "${1#-}" | sed 's/^-//' | tr '[:upper:]' '[:lower:]' | tr -d '-')"
  case "$key" in
    method) method="$2"; shift 2 ;;
    render) render=1; shift ;;
    noquit) no_quit=1; shift ;;
    platform) platform="$2"; shift 2 ;;
    filter) filter="$2"; shift 2 ;;
    development) development=1; shift ;;
    backend) backend="$2"; shift 2 ;;
    target) target="$2"; shift 2 ;;
    scenario) scenario="$2"; shift 2 ;;
    seconds) seconds="$2"; shift 2 ;;
    extra) extra="$2"; shift 2 ;;
    scene) scene="$2"; shift 2 ;;
    width) width="$2"; shift 2 ;;
    height) height="$2"; shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
case "$mode" in setup|compile|step|test|build|apk|play|shot) ;; *) sed -n '2,13p' "$0"; exit 2 ;; esac

proj="$(cd "$(dirname "$0")/.." && pwd)"
version="$(sed -n 's/^m_EditorVersion:[[:space:]]*//p' "$proj/ProjectSettings/ProjectVersion.txt" | tr -d '\r')"
os="$(uname)"

# 6000.3.28f1 -> 06000.0003.0028.2.0001 (a < b < f < p)
vkey() { echo "$1" | awk -F'[.abfp]' -v s="$1" '{ t = s; sub(/^[0-9]+\.[0-9]+\.[0-9]+/, "", t); k = index("abfp", substr(t,1,1)); printf "%05d.%04d.%04d.%d.%04d\n", $1, $2, $3, k, $4 }'; }
find_unity() {
  if [ -n "${UNITY_EDITOR:-}" ]; then echo "$UNITY_EDITOR"; return; fi
  local editors bin
  if [ -n "${UNITY_HUB_EDITORS:-}" ]; then editors="$UNITY_HUB_EDITORS"
  elif [ "$os" = Darwin ]; then editors=/Applications/Unity/Hub/Editor
  else editors="$HOME/Unity/Hub/Editor"; fi
  bin() { if [ "$os" = Darwin ]; then echo "$editors/$1/Unity.app/Contents/MacOS/Unity"; else echo "$editors/$1/Editor/Unity"; fi; }
  if [ -x "$(bin "$version")" ]; then bin "$version"; return; fi
  # never an older editor, never another line: a newer patch of the same line only
  local want line best='' bestk='' v k
  want="$(vkey "$version")"; line="$(echo "$version" | cut -d. -f1-2)"
  for v in $(ls "$editors" 2>/dev/null | grep -E "^${line//./\\.}\\.[0-9]+[abfp][0-9]+$"); do
    k="$(vkey "$v")"
    [[ "$k" < "$want" ]] && continue
    [ -x "$(bin "$v")" ] || continue
    if [ -z "$bestk" ] || [[ "$k" > "$bestk" ]]; then best="$v"; bestk="$k"; fi
  done
  [ -n "$best" ] && bin "$best"
}
unity="$(find_unity || true)"
if [ -z "$unity" ] || [ ! -x "$unity" ]; then echo "Unity $version not found: install it through Unity Hub (or set UNITY_EDITOR)" >&2; exit 2; fi
logs="$proj/Logs/unity-sh"
mkdir -p "$logs"
t0=$(date +%s)

# invoke_unity <log> <graphics 0|1> <quit 0|1> [more args...]
invoke_unity() {
  local log="$1" graphics="$2" quit="$3"; shift 3
  rm -f "$log"   # an editor that never starts must not show an old log
  local a=(-batchmode -projectPath "$proj" -logFile "$log")
  [ "$graphics" = 1 ] || a+=(-nographics)
  [ "$quit" = 1 ] && a+=(-quit)
  "$unity" "${a[@]}" "$@" >/dev/null 2>&1
}
show_errors() {
  local log="$1"
  if [ ! -f "$log" ]; then echo "no log: $log"; return; fi
  grep -E 'error CS[0-9]+|[A-Za-z]+Exception: |Aborting batchmode|Scripts have compiler errors|executeMethod .* could not be found|another Unity instance|No valid Unity Editor license|\[forge\]' "$log" |
    tail -40 | sed 's/^[[:space:]]*//'
  if grep -q 'No valid Unity Editor license' "$log"; then
    echo 'LICENCE: no activated Unity licence. Unity Hub > sign in > Settings > Licenses > Add, then run this again.'
  fi
}
done_() { echo "exit code $1 ($(( $(date +%s) - t0 )) s)"; exit "$1"; }

case "$mode" in
  setup)
    # each run needs what the run before it installed (Assets/Editor/Tools/ProjectSetup.cs); name|args|quit
    steps=(
      'packages|-executeMethod __PROJECT__.EditorTools.ProjectSetup.AddPackages|'
      'urp|-executeMethod __PROJECT__.EditorTools.Urp.UrpSetup.Apply|quit'
      'text|-executeMethod __PROJECT__.EditorTools.ProjectSetup.ImportTextEssentials|'
      'configure|-executeMethod __PROJECT__.EditorTools.ProjectSetup.Configure|quit'
  # @mobile-setup@
    )
    for s in "${steps[@]}"; do
      name="${s%%|*}"; rest="${s#*|}"; args="${rest%%|*}"; q="${rest#*|}"
      log="$logs/setup_$name.log"
      # shellcheck disable=SC2086
      invoke_unity "$log" 0 "$([ "$q" = quit ] && echo 1 || echo 0)" $args; code=$?
      show_errors "$log"
      echo "setup $name: exit code $code"
      [ "$code" = 0 ] || done_ "$code"
    done
    done_ 0 ;;
  compile)
    log="$logs/compile.log"
    invoke_unity "$log" 0 1; code=$?
    show_errors "$log"; done_ "$code" ;;
  step)
    echo "$method" | grep -Eq '^[A-Za-z_][A-Za-z0-9_.]*\.[A-Za-z_][A-Za-z0-9_]*$' || { echo 'pass --method <Namespace.Class.Method> (a static method of an editor step)' >&2; exit 2; }
    name="$(echo "$method" | awk -F. '{ print $(NF-1) "." $NF }')"
    log="$logs/step_$name.log"
    invoke_unity "$log" "$render" "$([ "$no_quit" = 1 ] && echo 0 || echo 1)" -executeMethod "$method"; code=$?
    show_errors "$log"; done_ "$code" ;;
  test)
    # -runTests quits by itself: never with -quit
    xml="$logs/tests_$platform.xml"; log="$logs/tests_$platform.log"
    more=(-runTests -testPlatform "$platform" -testResults "$xml")
    [ -n "$filter" ] && more+=(-testFilter "$filter")
    rm -f "$xml"
    invoke_unity "$log" 0 0 "${more[@]}"; code=$?
    if [ -f "$xml" ]; then
      python3 - "$xml" <<'PY'
import sys, xml.etree.ElementTree as ET
r = ET.parse(sys.argv[1]).getroot()
print(f"tests: {r.get('total')} total, {r.get('passed')} passed, {r.get('failed')} failed, {r.get('skipped')} skipped")
for c in [c for c in r.iter('test-case') if c.get('result') == 'Failed'][:15]:
    m = c.find('failure/message')
    print(f"  FAILED {c.get('fullname')}: {(m.text or '').strip() if m is not None else ''}")
PY
    else show_errors "$log"; fi
    done_ "$code" ;;
  build)
    [ -n "$target" ] || { [ "$os" = Darwin ] && target=mac || target=linux; }
    case "$target" in
      mac) m=BuildMac; out="$proj/Build/macOS" ;;
      windows) m=BuildWindows; out="$proj/Build/Windows" ;;
      linux) m=BuildLinux; out="$proj/Build/Linux" ;;
      *) echo '--target is mac, windows or linux' >&2; exit 2 ;;
    esac
    log="$logs/build.log"
    more=(-executeMethod "__PROJECT__.EditorTools.BuildPlayer.$m" -buildOut "$out")
    [ "$development" = 1 ] && more+=(-development)
    [ -n "$backend" ] && more+=(-backend "$backend")
    invoke_unity "$log" 0 1 "${more[@]}"; code=$?
    show_errors "$log"; done_ "$code" ;;
  apk)
    [ -f "$proj/Assets/Editor/Tools/BuildAndroid.cs" ] || { echo 'not a mobile game (no Assets/Editor/Tools/BuildAndroid.cs)' >&2; exit 2; }
    log="$logs/apk.log"
    invoke_unity "$log" 0 1 -buildTarget Android -executeMethod __PROJECT__.EditorTools.BuildAndroid.Build -buildOut "$proj/Build/Android"; code=$?
    show_errors "$log"; done_ "$code" ;;
  play)
    if [ "$os" = Darwin ]; then
      dir="$proj/Build/macOS"; exe="$(ls "$dir"/*.app/Contents/MacOS/* 2>/dev/null | head -1)"
    else
      dir="$proj/Build/Linux"; exe="$dir/__PROJECT__.x86_64"
    fi
    if [ -z "$exe" ] || [ ! -x "$exe" ]; then echo "no player build in $dir (run: Scripts/unity.sh build)" >&2; exit 2; fi
    log="$logs/play.log"; rm -f "$log"
    a=(-logFile "$log")
    if [ "$render" = 1 ]; then a+=(-screen-fullscreen 0 -screen-width 1280 -screen-height 720); else a+=(-batchmode -nographics); fi
    [ "$scenario" -gt 0 ] && a+=(-scenario "$scenario")
    # shellcheck disable=SC2206
    [ -n "$extra" ] && a+=($extra)
    (cd "$dir" && exec "$exe" "${a[@]}") >/dev/null 2>&1 &
    pid=$!
    waited=0
    while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt "$seconds" ]; do sleep 1; waited=$((waited + 1)); done
    if kill -0 "$pid" 2>/dev/null; then kill -9 "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; code=124
    else wait "$pid"; code=$?; fi
    [ -f "$log" ] && grep -E 'Exception|Error' "$log" | tail -20 | sed 's/^[[:space:]]*//'
    [ "$code" = 124 ] && echo "stopped after $seconds s (the timeout, not a crash)"
    done_ "$code" ;;
  shot)
    log="$logs/shot.log"
    more=(-executeMethod __PROJECT__.EditorTools.Shots.Capture -shotWidth "$width" -shotHeight "$height")
    [ -n "$scene" ] && more+=(-shotScene "$scene")
    invoke_unity "$log" 1 1 "${more[@]}"; code=$?
    show_errors "$log"
    echo "shots: $proj/Logs/shots"
    done_ "$code" ;;
esac
