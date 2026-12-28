#!/usr/bin/env bash
# Build and sign the APK set that Accrescent takes. This script uploads nothing.
#
# Usage: tools/accrescent_apks.sh build OUT.apks
#        tools/accrescent_apks.sh sign IN.apks OUT.apks
#
# "build" makes the release APK and the app bundle of the applied tree in one Gradle run and lets
# bundletool split the bundle. It stops unless the set holds exactly the compiled code and the
# native libraries of the release APK. The set is unsigned. ORB_GRADLE holds more Gradle options.
#
# "sign" passes each APK of the set to tools/release_sign.sh, which signs it with the release key
# in slot 82 of the YubiKey through PKCS#11. bundletool itself can only sign with a key in a file.
# release_sign.sh says where the PIN comes from. With ORB_PIN_FILE or ORB_PIN_COMMAND it is not
# asked for again for each APK.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BUNDLETOOL_VERSION=1.18.3
BUNDLETOOL_SHA256=a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29
export JAVA_HOME=${JAVA_HOME:-$HOME/.local/jdk/jdk-21.0.13+9}
export ANDROID_HOME=${ANDROID_HOME:-$HOME/Android/Sdk}
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export PATH="$JAVA_HOME/bin:$PATH"
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/orb-tools
log() { echo "accrescent_apks: $*"; }
die() { echo "accrescent_apks: $*" >&2; exit 1; }
usage() { die "usage: tools/accrescent_apks.sh build OUT.apks | sign IN.apks OUT.apks"; }

WORK=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/orb-accrescent.XXXXXX"); chmod 700 "$WORK"
trap 'rm -rf "$WORK"' EXIT

case "${1:-}" in
build)
  [ $# = 2 ] || usage
  OUT=$(realpath -m "$2")
  [ ! -e "$OUT" ] || die "$OUT exists already"

  mkdir -p "$CACHE"
  BT="$CACHE/bundletool-all-$BUNDLETOOL_VERSION.jar"
  if [ ! -f "$BT" ]; then
    curl -sfL -o "$BT.part" "https://github.com/google/bundletool/releases/download/$BUNDLETOOL_VERSION/bundletool-all-$BUNDLETOOL_VERSION.jar"
    mv "$BT.part" "$BT"
  fi
  echo "$BUNDLETOOL_SHA256  $BT" | sha256sum -c --quiet - || die "bundletool checksum mismatch"

  OUTPUTS="$ROOT/mobileapp/androidApp/build/outputs"
  rm -f "$OUTPUTS"/apk/release/*.apk "$OUTPUTS"/bundle/release/*.aab
  # shellcheck disable=SC2086
  ( cd "$ROOT/mobileapp" && ./gradlew -q ${ORB_GRADLE:-} :androidApp:assembleRelease :androidApp:bundleRelease --console=plain )
  APK="$OUTPUTS/apk/release/androidApp-release-unsigned.apk"
  AAB="$OUTPUTS/bundle/release/androidApp-release.aab"
  [ -f "$APK" ] && [ -f "$AAB" ] || die "no unsigned release APK or no bundle in $OUTPUTS"

  # bundletool signs with ~/.android/debug.keystore if it finds one. In an empty home it does not.
  mkdir "$WORK/home"
  env -u ANDROID_SDK_HOME -u ANDROID_USER_HOME HOME="$WORK/home" \
    java -Duser.home="$WORK/home" -jar "$BT" build-apks --bundle="$AAB" --output="$WORK/orb.apks" \
    > "$WORK/log" 2>&1 || { cat "$WORK/log" >&2; die "bundletool failed"; }

  python3 - "$APK" "$WORK/orb.apks" <<'PYTHON' || die "the set is not the release APK in parts"
import hashlib, io, re, sys, zipfile

def code(apk):
    return {n: hashlib.sha256(apk.read(n)).hexdigest() for n in apk.namelist()
            if re.fullmatch(r"classes\d*\.dex|lib/.+", n)}

release, parts = code(zipfile.ZipFile(sys.argv[1])), {}
with zipfile.ZipFile(sys.argv[2]) as apks:
    for name in apks.namelist():
        if name.endswith(".apk"):
            for file, digest in code(zipfile.ZipFile(io.BytesIO(apks.read(name)))).items():
                if parts.setdefault(file, digest) != digest:
                    sys.exit(f"{file} differs between the APKs of the set")
if release != parts:
    sys.exit("different in the release APK and the set: "
             + ", ".join(sorted(f for f in {*release, *parts} if release.get(f) != parts.get(f))))
PYTHON
  python3 "$ROOT/tools/check_apk.py" "$APK" || die "the release APK contains what Orb must not ship"
  python3 "$ROOT/tools/accrescent_rules.py" "$WORK/orb.apks" || die "the set breaks a rule of Accrescent"
  ;;
sign)
  [ $# = 3 ] || usage
  IN=$2; OUT=$(realpath -m "$3")
  [ -f "$IN" ] || die "no file $IN"
  [ ! -e "$OUT" ] || die "$OUT exists already"
  [ -f "$ROOT/tools/release_sign.sh" ] || die "tools/release_sign.sh is missing"
  mkdir "$WORK/unsigned" "$WORK/signed"
  unzip -q "$IN" -d "$WORK/unsigned"
  mapfile -t APKS < <(cd "$WORK/unsigned" && find . -name '*.apk' -printf '%P\n' | sort)
  [ ${#APKS[@]} -gt 0 ] || die "$IN holds no APK"
  log "${#APKS[@]} APKs to sign. The YubiKey may want a touch for each."
  for apk in "${APKS[@]}"; do
    log "$apk"
    mkdir -p "$(dirname "$WORK/signed/$apk")"
    bash "$ROOT/tools/release_sign.sh" "$WORK/unsigned/$apk" "$WORK/signed/$apk" || die "$apk was not signed"
  done
  # The same archive with the signed APKs in place. bundletool's table of contents names only paths.
  python3 - "$IN" "$WORK/signed" "$WORK/orb.apks" <<'PYTHON'
import pathlib, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as old, zipfile.ZipFile(sys.argv[3], "w") as new:
    for entry in old.infolist():
        signed = pathlib.Path(sys.argv[2], entry.filename)
        new.writestr(entry, signed.read_bytes() if entry.filename.endswith(".apk") else old.read(entry))
PYTHON
  python3 "$ROOT/tools/accrescent_rules.py" "$WORK/orb.apks" || die "the signed set breaks a rule of Accrescent"
  ;;
*) usage ;;
esac

mkdir -p "$(dirname "$OUT")"
cp "$WORK/orb.apks" "$OUT.part"
mv "$OUT.part" "$OUT"
log "done: $OUT"
log "sha256 $(sha256sum "$OUT" | cut -d' ' -f1)"
