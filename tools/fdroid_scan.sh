#!/bin/sh
# Run F-Droid's source scanner on a commit of this repository (default HEAD) the way F-Droid's
# build server does: fresh clone, submodules, signing lines stripped, prebuild, then scan.
# Needs `fdroid` from fdroidserver on PATH.
#
# The result is read from what the scanner prints. Its --exit-code counts only for APK files:
# fdroidserver 2.4.6 ends with 0 for an app's source, whatever it found and also when it scanned
# nothing. tools/test_fdroid_scan.py checks this script.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
commit=$(git -C "$root" rev-parse --verify "${1:-HEAD}^{commit}")
code=$(git -C "$root" show "$commit:version.properties" | sed -n 's/^versionCode=//p')
case "$code" in
    ''|*[!0-9]*) echo "No valid versionCode at $commit" >&2; exit 1 ;;
esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/metadata"
sed -e "s#^Repo: .*#Repo: file://$root#" \
    -e "/^    versionCode: $code\$/,/^    commit: /s#^    commit: .*#    commit: $commit#" \
    "$root/fdroid/com.orbcybersecurity.orb.yml" > "$work/metadata/com.orbcybersecurity.orb.yml"
cd "$work"
status=0
LC_ALL=C.UTF-8 fdroid scanner --exit-code --no-color -v "com.orbcybersecurity.orb:$code" > log 2>&1 || status=$?
cat log
if [ "$status" -ne 0 ]; then
    echo "F-Droid's scanner ended with $status" >&2
    exit 1
fi
if ! grep -q "\.\.\.scanning version " log; then
    echo "F-Droid's scanner scanned nothing" >&2
    exit 1
fi
if ! grep -qx "0 problems found" log; then
    echo "F-Droid's scanner found problems, see above" >&2
    exit 1
fi
