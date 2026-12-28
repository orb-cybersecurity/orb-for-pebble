#!/usr/bin/env bash
# Build Orb's signed release APK from a clean checkout of the release tag.
#
# Gradle builds one unsigned APK for both ARM ABIs, with the same task that F-Droid runs. The
# script checks it, and tools/release_sign.sh adds the signature with the key on the YubiKey
# (APK signature v2/v3). That APK is what goes on the GitHub release, where Obtainium picks it up.
#
# Usage: tools/release_build.sh
# Plug in the YubiKey with the release key first. tools/release_sign.sh says where its PIN comes
# from. Output: dist/orb-<version>.apk, and dist/orb-<version>.txt with its SHA-256 and the
# signing certificate's SHA-256.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export JAVA_HOME=${JAVA_HOME:-$HOME/.local/jdk/jdk-21.0.13+9}
export ANDROID_HOME=${ANDROID_HOME:-$HOME/Android/Sdk}
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export PATH="$JAVA_HOME/bin:$PATH"
source "$ROOT/tools/release_common.sh"
BT_DIR=$(ls -d "$ANDROID_HOME"/build-tools/*/ | sort -V | tail -1)
log() { echo "release_build: $*"; }
die() { echo "release_build: $*" >&2; exit 1; }

WORK=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/orb-release.XXXXXX"); chmod 700 "$WORK"
trap 'rm -rf "$WORK"' EXIT

# Only a clean checkout of the release tag is built: what ships is exactly what was pushed.
cd "$ROOT"
python3 tools/check_release_text.py || die "complete the release text before releasing"
[ -z "$(git status --porcelain --untracked-files=all)" ] || die "working tree is not clean"
[ -z "$(git ls-files --others -- overlay)" ] || die "untracked or ignored files in overlay/"
VERSION=$(python3 -c 'import apply; print(apply.read_version()[0])')
[ "$(git describe --exact-match --tags HEAD 2>/dev/null)" = "$VERSION" ] || die "HEAD is not tagged $VERSION"
BUILD_COMMIT=$(git rev-parse HEAD)
rm -f "dist/orb-$VERSION.apk" "dist/orb-$VERSION.txt"
python3 apply.py --reset >/dev/null

if [ ! -f mobileapp/local.properties ]; then
  printf 'sdk.dir=%s\n' "$ANDROID_HOME" > mobileapp/local.properties
fi
UNSIGNED=mobileapp/androidApp/build/outputs/apk/release/androidApp-release-unsigned.apk
rm -f "$UNSIGNED"
( cd mobileapp && ./gradlew -q :androidApp:assembleRelease --console=plain )
bash tools/check_deps.sh || die "the release build resolves dependencies Orb must not ship"
[ -f "$UNSIGNED" ] || die "no APK at $UNSIGNED"

# Checks before anything is signed: the expected package, both ARM ABIs, not debuggable.
# (here-strings, not pipes: grep -q exiting early would trip pipefail)
PKG=$("$BT_DIR/aapt2" dump packagename "$UNSIGNED")
[ "$PKG" = com.orbcybersecurity.orb ] || die "unexpected package $PKG"
BADGING=$("$BT_DIR/aapt2" dump badging "$UNSIGNED")
grep -q "native-code: 'arm64-v8a' 'armeabi-v7a'" <<<"$BADGING" || die "expected arm64-v8a and armeabi-v7a native code"
grep -q "application-debuggable" <<<"$BADGING" && die "debuggable APK"
python3 tools/check_apk.py "$UNSIGNED" || die "the APK contains code Orb must not ship"

# Its parsers, one minute for each fuzz test. The tests do not change the APK.
UNSIGNED_SHA=$(sha256sum "$UNSIGNED")
bash tools/fuzz.sh 60 || die "a fuzz test failed"
[ "$(sha256sum "$UNSIGNED")" = "$UNSIGNED_SHA" ] || die "the APK changed during the fuzz tests"

mkdir -p dist
APK="$WORK/orb.apk"
bash tools/release_sign.sh "$UNSIGNED" "$APK" || die "the APK was not signed"
CERT_SHA=$(orb_apk_certificate "$APK") || die "unexpected signing certificate"

# Verify the source identity again after the build, before publishing local artifacts.
[ "$(git rev-parse HEAD)" = "$BUILD_COMMIT" ] || die "HEAD changed during the build"
[ -z "$(git status --porcelain --untracked-files=all)" ] || die "working tree changed during the build"
[ -z "$(git ls-files --others -- overlay)" ] || die "untracked or ignored files in overlay/"

# All checks passed: only now does it get its release name.
cp "$APK" "dist/.orb-$VERSION.apk.part"
mv "dist/.orb-$VERSION.apk.part" "dist/orb-$VERSION.apk"
APK="dist/orb-$VERSION.apk"
{
  echo "version: $VERSION"
  echo "commit: $BUILD_COMMIT"
  echo "package: $PKG"
  echo "file: $(basename "$APK")"
  echo "size: $(stat -c %s "$APK") bytes"
  echo "sha256: $(sha256sum "$APK" | cut -d' ' -f1)"
  echo "signing certificate sha256: $CERT_SHA"
} | tee "dist/orb-$VERSION.txt"
log "done: $APK"
