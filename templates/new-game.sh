#!/usr/bin/env bash
# Create a new Unity game from templates/unity-game (macOS / Linux; Windows uses new-game.ps1): the project skeleton,
# Scripts/unity.sh, git + LFS, the first editor open (packages, URP, Input System, TextMeshPro, player settings) and a
# private GitHub repo. Runs from any shell (zsh, bash); bash 3.2 compatible.
#
#   templates/new-game.sh --slug island-survival --title "Island Survival" --description "Stranded on a tropical island"
#   templates/new-game.sh --slug tap-tower --platform mobile --orientation portrait
#
# Options: --slug (required), --path, --project, --title, --description, --unity-version, --platform desktop|mobile,
#          --orientation landscape|portrait, --owner, --no-setup, --no-github
# --path defaults to <games>/<slug>, <games> = $UNITY_FORGE_GAMES, else ~/UnityGames.
# --unity-version defaults to the newest installed LTS editor (lines from Unity's release API, else a known list).
# With no LTS installed it stops and lists what is installed and the latest LTS: choose, then pass --unity-version.
# Editors folder: $UNITY_HUB_EDITORS, else /Applications/Unity/Hub/Editor (macOS) or ~/Unity/Hub/Editor (Linux).
set -euo pipefail

die() { echo "new-game: $*" >&2; exit 1; }
here="$(cd "$(dirname "$0")" && pwd)"
slug='' path='' project='' title='' description='' unity_version='' platform='desktop' orientation='' owner=''
no_setup=0 no_github=0
while [ $# -gt 0 ]; do
  case "$1" in
    --slug) slug="$2"; shift 2 ;;
    --path) path="$2"; shift 2 ;;
    --project) project="$2"; shift 2 ;;
    --title) title="$2"; shift 2 ;;
    --description) description="$2"; shift 2 ;;
    --unity-version) unity_version="$2"; shift 2 ;;
    --platform) platform="$2"; shift 2 ;;
    --orientation) orientation="$2"; shift 2 ;;
    --owner) owner="$2"; shift 2 ;;
    --no-setup) no_setup=1; shift ;;
    --no-github) no_github=1; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) die "unknown option $1" ;;
  esac
done

[ -n "$slug" ] || die 'pass --slug <kebab-case-name>'
echo "$slug" | grep -Eq '^[a-z0-9][a-z0-9-]*[a-z0-9]$' && ! echo "$slug" | grep -q -- '--' || die "slug '$slug' must be kebab-case"
case "$platform" in desktop|mobile) ;; *) die '--platform is desktop or mobile' ;; esac
if [ "$platform" = mobile ]; then
  case "$orientation" in landscape|portrait) ;; *) die 'a mobile game is held one way: pass --orientation landscape or portrait' ;; esac
elif [ -n "$orientation" ]; then die '--orientation goes with --platform mobile'; fi

games="${UNITY_FORGE_GAMES:-$HOME/UnityGames}"
[ -n "$path" ] || path="$games/$slug"
pascal() { echo "$1" | awk -F- -v sep="$2" '{ for (i = 1; i <= NF; i++) printf "%s%s%s", (i > 1 ? sep : ""), toupper(substr($i,1,1)), substr($i,2) }'; }
[ -n "$project" ] || project="$(pascal "$slug" '')"
[ -n "$title" ] || title="$(pascal "$slug" ' ')"
echo "$project" | grep -Eq '^[A-Z][A-Za-z0-9]{1,30}$' || die "project name '$project' must be PascalCase letters/digits (pass --project)"
# the title lands in C# string literals (ProjectSetup.cs) and in a comment line of Scripts/unity.sh
case "$title" in *\"*|*\\*|*$'\n'*|*$'\r'*) die "no quotes, backslashes or line breaks in the title: '$title'" ;; esac
if [ -d "$path" ] && [ -n "$(ls -A "$path")" ]; then die "$path exists and is not empty"; fi
command -v git >/dev/null || die 'git not found'
git lfs version >/dev/null 2>&1 || die 'git-lfs not found (macOS: brew install git-lfs)'

# --- the editor -------------------------------------------------------------------------------------------------
if [ -n "${UNITY_HUB_EDITORS:-}" ]; then editors="$UNITY_HUB_EDITORS"
elif [ "$(uname)" = Darwin ]; then editors=/Applications/Unity/Hub/Editor
else editors="$HOME/Unity/Hub/Editor"; fi
editor_bin() { if [ "$(uname)" = Darwin ]; then echo "$editors/$1/Unity.app/Contents/MacOS/Unity"; else echo "$editors/$1/Editor/Unity"; fi; }
# 6000.3.28f1 -> sortable key
vkey() { echo "$1" | awk -F'[.abfp]' -v s="$1" '{ t = s; sub(/^[0-9]+\.[0-9]+\.[0-9]+/, "", t); k = index("abfp", substr(t,1,1)); printf "%05d.%04d.%04d.%d.%04d\n", $1, $2, $3, k, $4 }'; }
installed() { ls "$editors" 2>/dev/null | grep -E '^[0-9]+\.[0-9]+\.[0-9]+[abfp][0-9]+$' | while read -r v; do [ -x "$(editor_bin "$v")" ] && echo "$v"; done; }
# LTS lines (e.g. 6000.3) and the newest LTS release, from Unity's release API; a known list when offline
api='https://services.api.unity.com/unity/editor/release/v1/releases?stream=LTS&limit=25&order=RELEASE_DATE_DESC'
lts_json="$(curl -fsS --max-time 15 "$api" 2>/dev/null || true)"
lts_lines="$(printf '%s' "$lts_json" | grep -Eo '"version":"[0-9]+\.[0-9]+\.' | grep -Eo '[0-9]+\.[0-9]+' | sort -u || true)"
latest_lts="$(printf '%s' "$lts_json" | grep -Eo '"version":"[^"]+"' | head -1 | cut -d'"' -f4 || true)"
# the API returns at most 25 releases: add the known lines so older LTS lines still count
lts_lines="$(printf '%s\n2021.3\n2022.3\n6000.0\n6000.3\n6000.7\n' "$lts_lines" | grep -v '^$' | sort -u)"

if [ -z "$unity_version" ]; then
  best='' bestk=''
  for v in $(installed); do
    line="$(echo "$v" | cut -d. -f1-2)"
    echo "$lts_lines" | grep -qx "$line" || continue
    echo "$v" | grep -q 'f' || continue
    k="$(vkey "$v")"; if [ -z "$bestk" ] || [[ "$k" > "$bestk" ]]; then best="$v"; bestk="$k"; fi
  done
  if [ -z "$best" ]; then
    echo "new-game: no LTS editor installed under $editors." >&2
    echo "  installed: $(installed | tr '\n' ' ')" >&2
    echo "  latest LTS: ${latest_lts:-unknown (offline)}" >&2
    die 'install the latest LTS through Unity Hub, or pass --unity-version <an installed version>'
  fi
  unity_version="$best"
fi
[ -x "$(editor_bin "$unity_version")" ] || die "Unity $unity_version is not installed under $editors"

# --- copy the template ------------------------------------------------------------------------------------------
android_name="$(echo "$project" | tr '[:upper:]' '[:lower:]')"
if [ "$orientation" = portrait ]; then portrait=true pw=1080 ph=1920; else portrait=false pw=1920 ph=1080; fi
sedq() { printf '%s' "$1" | sed 's/[&|\\]/\\&/g'; }
title_q="$(sedq "$title")" description_q="$(sedq "$description")"
expand() {
  sed -e "s|__PROJECT__|$project|g" -e "s|__SLUG__|$slug|g" -e "s|__TITLE__|$title_q|g" \
      -e "s|__DESCRIPTION__|$description_q|g" -e "s|__UNITY_VERSION__|$unity_version|g" \
      -e "s|__ORIENTATION__|$orientation|g" -e "s|__PORTRAIT__|$portrait|g" -e "s|__PHONE_WIDTH__|$pw|g" \
      -e "s|__PHONE_HEIGHT__|$ph|g" -e "s|__ANDROID_NAME__|$android_name|g" -e 's/\r$//'
}
copy_template() {
  local from="$1" f rel dst
  (cd "$from" && find . -type f) | while read -r f; do
    rel="$(printf '%s' "${f#./}" | expand)"
    dst="$path/$rel"
    mkdir -p "$(dirname "$dst")"
    expand < "$from/${f#./}" > "$dst"
  done
}
mkdir -p "$path"
path="$(cd "$path" && pwd)"
copy_template "$here/unity-game"
u="$path/Scripts/unity.sh"
if [ "$platform" = mobile ]; then
  copy_template "$here/unity-game-mobile"
  # the mobile setup runs fifth in the first open, after configure
  sed -i.bak "s#^  \# @mobile-setup@#  'mobile|-executeMethod $project.EditorTools.Urp.MobileSetup.Apply|quit'#" "$u"
  printf '{"platform":"mobile","orientation":"%s"}\n' "$orientation" > "$path/Platform.json"
else
  sed -i.bak '/# @mobile-setup@/d' "$u"
fi
rm -f "$u.bak"
chmod +x "$u"
# the PowerShell runner too, for the same game opened on Windows
ps="$path/Scripts/unity.ps1"
if [ -f "$ps" ]; then
  if [ "$platform" = mobile ]; then
    perl -0pi -e "s/\\\$true\\)\\n      # \\@mobile-setup\\@/\\\$true),\\n      @('mobile', @('-executeMethod', '$project.EditorTools.Urp.MobileSetup.Apply'), \\\$true)/" "$ps"
  else
    perl -0pi -e 's/\n      # \@mobile-setup\@//' "$ps"
  fi
fi

# --- git --------------------------------------------------------------------------------------------------------
commit_all() {
  git -C "$path" add -A
  git -C "$path" commit -q -m "$1" || die "commit failed (git user.name / user.email set?): set them, delete $path and run again"
  git -C "$path" rev-parse --short HEAD
}
git -C "$path" init -q -b main
git -C "$path" lfs install --local >/dev/null
sha="$(commit_all "Create the $title project (Unity $unity_version skeleton)")"

setup='skipped (--no-setup): run Scripts/unity.sh setup, then commit'
if [ "$no_setup" = 0 ]; then
  echo "first editor open with Unity $unity_version (packages, URP, settings; a few minutes)"
  if (cd "$path" && ./Scripts/unity.sh setup); then setup="done, commit $(commit_all 'Set up packages, URP and the shared player settings')"
  else setup="FAILED: read Logs/unity-sh/setup_*.log, fix it (licence? network?), run Scripts/unity.sh setup again, then commit"; fi
fi

remote='none (--no-github)'
if [ "$no_github" = 0 ]; then
  if ! command -v gh >/dev/null; then remote='none: gh not installed (brew install gh)'
  elif ! gh auth status >/dev/null 2>&1; then remote="none: not signed in (gh auth login), then: gh repo create <owner>/$slug --private --source . --push"
  else
    [ -n "$owner" ] || owner="$(gh api user --jq .login)"
    full="$owner/$slug"
    if gh repo view "$full" --json name >/dev/null 2>&1; then remote="none: $full already exists (not linked; check it, then git remote add origin)"
    elif gh repo create "$full" --private --description "$title" --source "$path" --remote origin --push; then remote="https://github.com/$full (private, pushed)"
    else remote="FAILED to create $full"; fi
  fi
fi

echo "created $title ($project, Unity $unity_version) at $path"
if [ "$platform" = mobile ]; then echo "  platform: Android phone, $orientation"; fi
echo "  first commit: $sha"
echo "  first open: $setup"
echo "  remote: $remote"
