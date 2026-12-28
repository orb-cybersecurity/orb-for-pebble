#!/bin/bash
# Opens a sign-in page on a device and checks that it shares no process with scripts and settings pages.
#
# Usage: tools/signin_process_device_test.sh SERIAL
#
# SERIAL is that of a test device or an emulator, unlocked. Orb's debug build is installed on it and
# removed again, with its data. Build it first, for an emulator after apply.py --extra-abi x86_64:
#   cd mobileapp && ./gradlew :androidApp:assembleDebug :androidApp:assembleDebugAndroidTest
set -euo pipefail

SERIAL=${1:?usage: $0 SERIAL}
APKS=$(cd "$(dirname "$0")/../mobileapp/androidApp/build/outputs/apk" && pwd)
ADB=("${ANDROID_HOME:-$HOME/Android/Sdk}/platform-tools/adb" -s "$SERIAL")
APP=com.orbcybersecurity.orb

if "${ADB[@]}" shell pm list packages "$APP" | grep -q "^package:$APP"; then
    echo "$APP is installed on $SERIAL already. This test would delete its data." >&2
    exit 1
fi
trap '"${ADB[@]}" uninstall "$APP.test" >/dev/null || true; "${ADB[@]}" uninstall "$APP" >/dev/null || true' EXIT
"${ADB[@]}" install -g "$APKS/debug/androidApp-debug.apk"
"${ADB[@]}" install -g "$APKS/androidTest/debug/androidApp-debug-androidTest.apk"
RESULT=$("${ADB[@]}" shell am instrument -w -e class coredevices.coreapp.WebSignInProcessDeviceTest \
    "$APP.test/androidx.test.runner.AndroidJUnitRunner")
echo "$RESULT"
# am ends with 0 whatever the tests did.
grep -qE '^OK \([1-9][0-9]* tests?\)' <<<"$RESULT"
