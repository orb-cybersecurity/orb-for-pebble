#!/usr/bin/env bash
# Sign an unsigned release APK with the release key, which is in slot 82 of a YubiKey.
#
# Usage: tools/release_sign.sh UNSIGNED.apk SIGNED.apk
#
# The signed file is the unsigned one plus an APK Signing Block with the signatures v2 and v3.
# No other byte changes, and the script checks that. F-Droid builds the same commit with the same
# Gradle task and copies the signature onto its own file, which works only if the rest is equal.
#
# The YubiKey blinks and wants one touch. Its PIN comes from the first of these that is there, and
# it never appears on a command line or on the screen.
#   ORB_PIN_FILE     a file that holds the PIN
#   ORB_PIN_COMMAND  a shell command that prints the PIN, for example that of a password manager
#   a hidden prompt in the terminal
# Needs opensc and yubico-piv-tool. ORB_PKCS11_MODULE names another PKCS#11 library, for tests
# with a software token.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
log() { echo "release_sign: $*"; }
die() { echo "release_sign: $*" >&2; exit 1; }
[ $# = 2 ] || die "usage: tools/release_sign.sh UNSIGNED.apk SIGNED.apk"
IN=$1; OUT=$2
MODULE=${ORB_PKCS11_MODULE:-/usr/lib64/libykcs11.so.2}
KEY="X.509 Certificate for Retired Key 1"   # what the library calls slot 82
KEY_ID=05                                   # its number for the same slot
export JAVA_HOME=${JAVA_HOME:-$HOME/.local/jdk/jdk-21.0.13+9}
export ANDROID_HOME=${ANDROID_HOME:-$HOME/Android/Sdk}
export PATH="$JAVA_HOME/bin:$PATH"
source "$ROOT/tools/release_common.sh"
BT_DIR=$(ls -d "$ANDROID_HOME"/build-tools/*/ | sort -V | tail -1)

[ -f "$IN" ] || die "no file $IN"
[ ! -e "$OUT" ] || die "$OUT exists already"
[ -r "$MODULE" ] || die "$MODULE is missing. Install yubico-piv-tool"
command -v pkcs11-tool > /dev/null || die "pkcs11-tool is missing. Install opensc"

WORK=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/orb-sign.XXXXXX"); chmod 700 "$WORK"
trap 'rm -rf "$WORK" "$OUT.part"' EXIT

# Compare two APKs. "unsigned FILE" passes if the file has no signature of any kind.
# "signed OLD NEW" passes if NEW is OLD plus an APK Signing Block.
cat > "$WORK/bytes.py" <<'PYTHON'
import re, struct, sys, zipfile

def parts(path):
    """The entries, the directory and the end record of a ZIP, and whether it has a block."""
    data = open(path, "rb").read()
    end = data.rfind(b"PK\5\6")
    if end < 0:
        sys.exit(f"{path} is not an APK")
    directory = struct.unpack_from("<I", data, end + 16)[0]
    entries = directory
    if data[directory - 16:directory] == b"APK Sig Block 42":
        entries -= struct.unpack_from("<Q", data, directory - 24)[0] + 8
    # The end record names the place of the directory, which a signature moves.
    return data[:entries], data[directory:end], data[end:end + 16] + data[end + 20:], \
        entries != directory

if sys.argv[1] == "unsigned":
    names = zipfile.ZipFile(sys.argv[2]).namelist()
    if parts(sys.argv[2])[3] or any(re.fullmatch(r"META-INF/[^/]+\.(SF|RSA|DSA|EC)", n)
                                    for n in names):
        sys.exit(f"{sys.argv[2]} has a signature already")
else:
    old, new = parts(sys.argv[2]), parts(sys.argv[3])
    # apksigner fills up with zeros so that the block starts at a multiple of 4096.
    if not (new[3] and new[0].startswith(old[0]) and not new[0][len(old[0]):].strip(b"\0")
            and new[1:3] == old[1:3]):
        sys.exit("signing changed more than the signature")
PYTHON
python3 "$WORK/bytes.py" unsigned "$IN" || die "the input is no unsigned APK"

# Gradle aligns the APK. A file from elsewhere is aligned here, before it is signed.
APK=$IN
if ! "$BT_DIR/zipalign" -c -P 16 4 "$IN" > /dev/null; then
  APK=$WORK/aligned.apk
  "$BT_DIR/zipalign" -P 16 4 "$IN" "$APK" || die "zipalign failed"
  log "NOTE: $IN was not aligned, so it was changed before signing. The signature will not fit F-Droid's build."
fi

# A certificate can be read without the PIN. So another YubiKey is noticed before it gets a PIN
# that is wrong for it. A wrong PIN costs one of three tries.
pkcs11-tool --module "$MODULE" --slot-index 0 --read-object --type cert --id "$KEY_ID" \
  --output-file "$WORK/certificate" > /dev/null 2>&1 || true
[ "$(sha256sum "$WORK/certificate" 2> /dev/null | cut -d' ' -f1)" = "$ORB_CERT_SHA256" ] \
  || die "no YubiKey with Orb's release key in slot 82. Is it plugged in, and no other YubiKey?"

# Take the PIN. Whatever cannot be the PIN is not sent to the YubiKey.
if [ -n "${ORB_PIN_FILE:-}" ]; then
  PIN=$(cat "$ORB_PIN_FILE") || die "cannot read the file in ORB_PIN_FILE, no PIN was tried"
elif [ -n "${ORB_PIN_COMMAND:-}" ]; then
  PIN=$(bash -c "$ORB_PIN_COMMAND") || die "the command in ORB_PIN_COMMAND failed, no PIN was tried"
elif [ -t 0 ]; then
  read -rsp "release_sign: PIN of the YubiKey (nothing shows while you type): " PIN || true; echo
else
  die "no PIN. Set ORB_PIN_COMMAND or ORB_PIN_FILE, or run this in a terminal"
fi
[[ $PIN =~ ^[0-9]{8}$ ]] || die "that is not a PIN of eight digits, no PIN was tried"
( umask 077; printf '%s\n' "$PIN" > "$WORK/pin" )
unset PIN
printf 'name = YubiKey\nlibrary = %s\nslotListIndex = 0\n' "$MODULE" > "$WORK/pkcs11.cfg"

# The YubiKey waits only about 15 seconds, and a build takes minutes. So wait for the owner first.
if [ -t 0 ]; then read -rp "release_sign: Press Enter, then touch the YubiKey when it blinks. "; fi
log ">>> Touch the YubiKey when it blinks. <<<"
# --alignment-preserved keeps apksigner 35 and later from rewriting the entries.
if ! JDK_JAVA_OPTIONS="--add-exports=jdk.crypto.cryptoki/sun.security.pkcs11=ALL-UNNAMED" \
  "$BT_DIR/apksigner" sign --provider-class sun.security.pkcs11.SunPKCS11 \
    --provider-arg "$WORK/pkcs11.cfg" --ks NONE --ks-type PKCS11 --ks-key-alias "$KEY" \
    --ks-pass "file:$WORK/pin" --v1-signing-enabled false --v2-signing-enabled true \
    --v3-signing-enabled true --v4-signing-enabled false --alignment-preserved true \
    --in "$APK" --out "$WORK/signed.apk" 2> "$WORK/log"; then
  grep -v 'JDK_JAVA_OPTIONS' "$WORK/log" | head -20 >&2
  grep -q CKR_PIN_LOCKED "$WORK/log" && die "the PIN is blocked after three wrong tries"
  grep -q CKR_PIN_INCORRECT "$WORK/log" && die "the PIN is wrong. That cost one of three tries"
  die "signing failed. If the key blinked, it was not touched in time. If it did not, is it plugged in?"
fi

orb_apk_certificate "$WORK/signed.apk" > /dev/null || die "the key in slot 82 is not Orb's release key"
# Some parts of an APK set start at Android 10 or 12, and without the number apksigner skips v2 there.
SCHEMES=$("$BT_DIR/apksigner" verify -v --min-sdk-version 26 "$WORK/signed.apk" 2>/dev/null) || die "the signature does not verify"
for scheme in 'v2 scheme (APK Signature Scheme v2)' 'v3 scheme (APK Signature Scheme v3)'; do
  grep -qF "Verified using $scheme: true" <<<"$SCHEMES" || die "no signature of $scheme"
done
python3 "$WORK/bytes.py" signed "$APK" "$WORK/signed.apk" || die "the result is not the input plus a signature"
cp "$WORK/signed.apk" "$OUT.part"
mv "$OUT.part" "$OUT"
log "signed $OUT"
