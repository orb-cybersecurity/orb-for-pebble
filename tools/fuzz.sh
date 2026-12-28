#!/usr/bin/env bash
# Run every fuzz test for a fixed time, and fail when one has a finding or did not run that long.
#
# Usage: tools/fuzz.sh [SECONDS] [SEED]
# SECONDS is for each test, 60 without it. SEED is a number, a new one for each run without it. The
# overlay must be applied. A finding is printed with its input as hex. The same seed gives the same
# inputs in the same order.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SECONDS_EACH=${1:-60}
SEED=${2:-$(date +%s)}
[[ "$SECONDS_EACH" =~ ^[1-9][0-9]*$ && "$SEED" =~ ^[0-9]+$ ]] || { echo "fuzz: SECONDS and SEED are numbers" >&2; exit 1; }
TESTS="$ROOT/overlay/libpebble3/src/androidHostTest/kotlin $ROOT/overlay/pebble/src/androidHostTest/kotlin"
REPORTS=$(mktemp -d "${TMPDIR:-/tmp}/orb-fuzz.XXXXXX")
trap 'rm -rf "$REPORTS"' EXIT

# Every name that a fuzz test gives to its fuzzer, so that one that is skipped is noticed.
# shellcheck disable=SC2086
NAMES=$(grep -rhoE 'name = "[a-z-]+",$' --include='*FuzzTest.kt' $TESTS | cut -d'"' -f2 | sort)
[ "$(wc -w <<<"$NAMES")" -ge 13 ] || { echo "fuzz: fewer fuzz tests than expected" >&2; exit 1; }

echo "fuzz: $(wc -w <<<"$NAMES") tests of $SECONDS_EACH s each, seed $SEED"
export ORB_FUZZ_SECONDS=$SECONDS_EACH ORB_FUZZ_SEED=$SEED ORB_FUZZ_REPORTS=$REPORTS
# --rerun: a result from the build cache, or of an earlier run, is no run.
( cd "$ROOT/mobileapp" && ./gradlew --console=plain --no-configuration-cache --continue \
    :libpebble3:testAndroidHostTest --rerun --tests 'io.rebble.libpebblecommon.fuzz.*' \
    :pebble:testAndroidHostTest --rerun --tests 'coredevices.pebble.services.LanguageCatalogFuzzTest' \
    ${GRADLE_ARGS:-} )

FAILED=0
for name in $NAMES; do
  if ! read -r took inputs seed findings < "$REPORTS/$name.txt" 2>/dev/null; then
    echo "fuzz: $name did not run" >&2; FAILED=1; continue
  fi
  echo "fuzz: $name: $inputs inputs in $took s, seed $seed, $findings findings"
  if [ "$took" -lt "$SECONDS_EACH" ] || [ "$seed" != "$SEED" ] || [ "$findings" != 0 ] || [ "$inputs" -lt 100 ]; then
    echo "fuzz: $name is not a passed run of $SECONDS_EACH s" >&2; FAILED=1
  fi
done
exit "$FAILED"
