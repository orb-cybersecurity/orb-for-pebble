# Building Orb

Use JDK 17 or newer, Python 3.10 or newer and Android SDK 37. The release
and emulator scripts use JDK 21. Run the commands from the repository root
unless a step changes directories.

```sh
git clone --recurse-submodules https://github.com/orb-cybersecurity/orb-for-pebble.git
cd orb-for-pebble
echo "sdk.dir=/path/to/Android/Sdk" > mobileapp/local.properties
python3 apply.py --check
python3 apply.py
(cd mobileapp && ./gradlew :androidApp:assembleRelease)
python3 tools/check_apk.py mobileapp/androidApp/build/outputs/apk/release/androidApp-release-unsigned.apk
tools/check_deps.sh
```

Core's source is pinned in the `mobileapp/` submodule. On a clean checkout,
`apply.py --check` checks the version, pin and hashes of the files Orb replaces.
`apply.py` copies the overlay and applies the edits. It stops if the expected
source no longer matches. `python3 apply.py --reset` discards local changes in
the submodule, restores the pin's files and applies Orb again.

Orb removes code that needs Google services or a Core account. Its Speex
decoder for the watch's voice recordings is Kotlin source in `overlay/orb/speex`.
It replaces the prebuilt C library. Orb compiles no native code. Kable, the
Bluetooth library, comes from its authors through Maven Central. Core's fork
on its own Maven server changes only the iOS part.

## Tests

Run the script tests after applying the overlay. The JavaScript transport tests
use Node.js and an in-memory transport. The PKJS isolation and runtime tests
use Chromium and `unshare`. Some manifest tests use the SDK's `aapt2`. Set
`ORB_APK` to the release APK to include tests that need a real APK.

```sh
(for t in tools/test_*.py; do python3 "$t" || exit 1; done)
```

Run the host tests from `mobileapp/` with Gradle.

```sh
./gradlew :libpebble3:testAndroidHostTest :pebble:testAndroidHostTest \
  :util:testAndroidHostTest :composeApp:testAndroidHostTest :speex:testAndroidHostTest
```

For the voice decoder and its input size checks alone, run
`./gradlew :speex:testAndroidHostTest :libpebble3:testAndroidHostTest --tests 'io.rebble.libpebblecommon.voice.*'`.
These tests also compare the decoder with recorded output from libspeex,
the C library Orb used before. `tools/speex_reference/speex_reference.py`
made the reference recordings and can make more.

From the repository root, `tools/fuzz.sh SECONDS [SEED]` tests the parsers of
watch packets, watchapp files, firmware files and the language pack catalog.
Each test runs for the given number of seconds. The host tests include a short
run. A failure in the release run stops the build before signing.

## What the checks cover

### Telemetry reduction

`tools/check_deps.sh` rejects the [removed libraries](differences.md#removed)
in release dependencies. `tools/check_apk.py` checks the APK for their classes
and service host names. `WatchDiagnosticsDroppedTest` checks that the phone
drops watch usage statistics and crash data.

### Runtime hardening

These checks cover [Orb's default protections](network.md#runtime-privacy-and-hardening).
`tools/check_apk.py` uses `aapt2` to read the manifest. It compares components
other apps can reach with `tools/exported_components.json` and rejects debug
components.

| What Orb enforces | Checks |
| --- | --- |
| Separate settings profiles and cleanup at close and startup | `ConfigStorageWiringTest`, `WebPageLeftoversTest` |
| No developer connection or settings sign-in process | `check_apk.py`, `DeveloperConnectionRemovedTest`, `SettingsSignInRemovedTest` |
| Phone bond admission and ordinary reconnect after explicit failures | `PhoneConnectionTest`, `PhoneBondTest` |
| Updates require approval and release logs stay quiet | `LanguageUpdateConsentTest`, `AppUpdateConsentWiringTest`, `ReleaseLoggingTest` |
| Teal colour roles and text contrast of at least 4.5 to 1 | `test_theme.py` |
| Explicit internet and location grants for older watchapps | `OrbRevocationTest` |
| Per-request checks, separate LAN access and closing connections on revocation | `WatchappNetworkGateTest`, `ConfigPageNetworkPolicyTest`, `ConfigPageSocketsTest` |
| HTTPS and system certificate authorities only for web requests | `check_apk.py`, `test_web_network.py` |
| Only bundled browser assets in the script runner | `PkjsAssetsTest`, `PkjsCspTest` |
| [Checked and bounded script calls](js-bridge.md) and separate watchapp storage | `BridgeInventoryTest`, `BridgeLimitsTest`, `test_pkjs_isolation.py` |
| GitHub hosts, digest, board, version and CRCs for Core firmware | `GitHubFirmwareTest`, `FirmwareDownloadPolicyTest` |
| A stored declaration and allowed access for PebbleKit 2 | `CompanionAuthorizationTest`, `PebbleKitGrantTest` |
| SMS only to contacts listed in Chat's settings | `ChatSendTest` |
| Limited visibility of installed apps | `AppVisibilityTest`, `check_apk.py` |
| Location requests only as needed by watchapps or older Android versions | `NeededPermissionsTest` |
| No weather service requests or built-in service address | `test_phone_weather.py`, `check_apk.py` |
| Weather receiver disabled by default and limits on decompression and parsing | `PhoneWeatherTest`, `check_apk.py`, `BoundedGunzipTest`, `WeatherSpecParserTest` |
| Local weather answers require Internet and Location | `PlaceAnswerTest` |
| Backups restricted to services that encrypt on the phone or direct transfers | `BackupRulesTest`, `check_apk.py` |

## Before a release

Run [the emulator procedure](emulator-run.md). `tools/emulator/run.py`
installs and updates Orb from the last release, taps through its screens,
connects an emulated watch and runs ordinary and hostile test watchapps.
The guide lists the checks and what still needs a phone and watch.

Confirm that a settings page requesting sign-in shows the unsupported message.
Check the main screens in light and dark themes. Bluetooth pairing and
reconnection still need a phone and watch; a socket-based emulated watch does
not exercise Android's Bluetooth stack.

## Release APK

`tools/release_build.sh` builds a clean release tag with the same
`assembleRelease` task, checks the APK and dependencies, and runs the fuzz
tests. It calls `tools/release_sign.sh` to sign with the release key on a
YubiKey. Signing adds only the signature so [F-Droid](../fdroid/README.md)
can copy it onto its own build.

Signing needs `opensc` and `yubico-piv-tool`. The script reads the PIN from
the file named by `ORB_PIN_FILE`, then falls back to the output of
`ORB_PIN_COMMAND` or a hidden prompt if the preceding option is unset.
See [building the APK set](accrescent.md#building-the-set) for Accrescent.

Before a release, run `python3 tools/check_release_text.py`. It rejects unresolved
named placeholders anywhere in the release inputs. The release build runs this
check before building or signing.

`design/theme.py` uses materialyoucolor 3.0.4 to regenerate `Theme.kt` with
`python3 design/theme.py --write`. The contrast test needs only Python. With
materialyoucolor installed it also checks the generated roles against the file.
