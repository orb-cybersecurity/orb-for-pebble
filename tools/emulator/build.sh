#!/usr/bin/env bash
# Build the three APKs of the emulator run, each from a clean clone of a commit of this repository.
#
# Usage: tools/emulator/build.sh OUT [COMMIT] [RELEASED]
# COMMIT is HEAD if it is not given, RELEASED the newest release tag without it. It needs the Android SDK and
# JDK 21 like the release build, and some 3 GB below OUT while it runs.
#
#   new.apk   the release build of COMMIT
#   link.apk  the same with the link to the emulated watch
#   old.apk   RELEASED with that link
#
# All of them also hold the native code for this machine's processor. Not one may be released:
# tools/check_apk.py refuses the watch link, and tools/release_build.sh any ABI that a phone does not have.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$1"
OUT=$(cd "$1" && pwd)
COMMIT=$(git -C "$ROOT" rev-parse "${2:-HEAD}")
RELEASED=${3:-$(git -C "$ROOT" for-each-ref 'refs/tags/*-orb*' --sort=-creatordate --count=1 --no-contains="$COMMIT" --format='%(refname:short)')}
GRADLE=${GRADLE:-./gradlew --no-daemon}
case $(uname -m) in
  arm64|aarch64) ABI=() ;;
  *) ABI=(--extra-abi x86_64) ;;
esac

build() { # name commit link
  local tree="$OUT/src-$1"
  rm -rf "$tree"
  git clone -q --no-checkout "$ROOT" "$tree"
  git -C "$tree" checkout -q --detach "$2"
  # The submodules come from the checkouts here, so nothing is downloaded twice.
  git -C "$tree" config -f .gitmodules --get-regexp '\.path$' | while read -r key path; do
    local name=${key#submodule.} here
    name=${name%.path}
    here=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir)/modules/$name
    git -C "$tree" submodule init -q "$path"
    [ ! -d "$here" ] || git -C "$tree" config "submodule.$name.url" "$here"
  done
  git -C "$tree" -c protocol.file.allow=always submodule update -q --init --recursive
  (cd "$tree" && python3 apply.py ${ABI[@]+"${ABI[@]}"})  # the bash of macOS calls an empty array unbound
  [ "$3" = no ] || python3 "$ROOT/tools/emulator/watch_link.py" "$tree"
  (cd "$tree/mobileapp" && $GRADLE :androidApp:assembleRelease --console=plain)
  cp "$tree/mobileapp/androidApp/build/outputs/apk/release/androidApp-release-unsigned.apk" "$OUT/$1.apk"
  rm -rf "$tree"
}

build new "$COMMIT" no
build link "$COMMIT" yes
build old "$RELEASED" yes
python3 "$ROOT/tools/check_apk.py" "$OUT/new.apk"
if python3 "$ROOT/tools/check_apk.py" "$OUT/link.apk" > "$OUT/link-check.txt" 2>&1; then
  echo "tools/check_apk.py does not refuse the watch link" >&2
  exit 1
fi
grep -q OrbTestWatchReceiver "$OUT/link-check.txt"
echo "new and link: $COMMIT, old: $RELEASED"
