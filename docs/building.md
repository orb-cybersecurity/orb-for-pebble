# Building Orb

Requires JDK 17 or newer, Python 3.10 or newer, Android SDK 37, NDK r28b and CMake 3.22.1.

```sh
git clone --recurse-submodules --branch 2.0.0-orb2 https://github.com/orb-cybersecurity/orb-for-pebble.git
cd orb-for-pebble
echo "sdk.dir=/path/to/Android/Sdk" > mobileapp/local.properties
python3 apply.py
cd mobileapp
./gradlew :androidApp:assembleRelease
python3 ../tools/check_apk.py androidApp/build/outputs/apk/release/androidApp-release-unsigned.apk
```

`python3 apply.py --reset` restores `mobileapp/` to the pinned commit and applies
Orb's changes again.

Core's source is pinned as a submodule. `apply.py` applies Orb's overlay and edits,
and stops if the upstream files no longer match the expected versions.
`tools/check_apk.py` checks the APK for code Orb must not ship. It also checks that
the manifest keeps Orb's backup rules and HTTPS-only setting, with no debug
components. It reads the manifest with `aapt2` from the Android SDK.

Run the Python checks with `for t in tools/test_*.py; do python3 "$t"; done`.
The JavaScript transport tests require Node.js and use an in-memory transport.

Orb removes the code that needs Google services or a Core account instead of
stubbing it out, so nothing in the app only pretends to work. Speex, which Core
ships as a prebuilt library, is built from source.
