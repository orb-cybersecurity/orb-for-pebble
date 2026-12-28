# Running Orb on an emulator before a release

`tools/emulator/run.py` installs Orb on an Android emulator, taps through it, connects an emulated
watch and writes `result.md`. Run it before each release, on the commit that is to be released.

## What it needs

- The Android SDK with an emulator image that allows `adb root`: AOSP or Google APIs, not Google Play.
  Orb's weather needs Android 13, and the sender of weather is known from Android 14 on. The last run used Android 16.
- The Pebble SDK (`pebble sdk install latest`, 4.44 in the last run). It has the emulator with PebbleOS and the compiler for the test
  watchapps. It is found in the folder of the `pebble` tool or in `PEBBLE_SDK_HOME`.
- Python 3, JDK 21, `openssl` and `gzip`. Nothing from PyPI.

```sh
tools/emulator/build.sh OUT                  # new.apk, link.apk and old.apk
emulator -avd NAME -no-window -no-snapshot &
python3 tools/emulator/run.py --new OUT/new.apk --link OUT/link.apk --old OUT/old.apk --out OUT/run
```

It takes about 25 minutes. It ends with 1 if a check failed, and `--only watch,voice` runs single steps, with the ones they need.
`OUT/run` then holds `result.md`, `result.json`, a picture of each screen and the logs of each step.
**It deletes Orb and its data on the emulator.** It refuses a phone.

## The three APKs

- `new.apk` is the release build with the native code for the emulator's processor added
  (`apply.py --extra-abi x86_64`). All else is what a release has, R8 included.
- `link.apk` is the same with a link to an emulated watch. Orb can only connect over Bluetooth. Core's
  app has a socket for tests, which `apply.py` takes out, and `watch_link.py` puts it back in the build
  copy with a receiver that only adb can call.
- `old.apk` is the last released version with that link. The run makes data with it and updates to `new.apk`.

`run.py` signs them with a throwaway key that it makes. None can become a release: `tools/check_apk.py`
refuses the receiver (`tools/test_emulator_tools.py`, and `build.sh` tries it), and
`tools/release_build.sh` refuses the additional processor.

## What it checks

| Step | Checks |
| --- | --- |
| First start | fresh install, Android's questions, second start |
| Screens | the four tabs, all three kinds of apps, all sections of the settings to their end, landscape, dark, large text |
| Weather | switching on, choosing the app and switching off by tapping; plain and gzip broadcasts; another app with and without its name; a gzip bomb, nonsense and impossible values; that another app can use up the updates |
| Backup | a device transfer brings everything back, a cloud backup without encryption copies nothing, weather is off after it |
| No network | first and second start, all tabs, a watchapp from a file |
| Update | the released version with watchapps, what their scripts stored, permissions, settings, places and a weather provider; all but the places and their coordinates is there after the update |
| Watch | connection and sync, what Orb gives the watch, three watchapps with their scripts in Android's WebView, settings pages, install with permissions |
| Hostile watchapp | every function of the script bridge with arguments no honest script sends, addresses, frames, and floods of all kinds |
| Voice | the recorded Speex frames of `overlay/orb/speex/test-data` through Orb to a recognizer, bit for bit; false frames; a dictation that the emulated watch records itself |
| Old weather | 40 hours later Orb takes the weather off the watch and the settings say how old it is |
| Weather off | Orb takes the weather off the watch and empties the coordinates |

After each step it reads Android's log and Orb's own. A crash, a hang, or a place, coordinate, stored
value, message, notification or dictation of the run in one of them is a failure. `result.md` begins with the
SHA-256 of the APKs that were given.

The test watchapps are in `tools/emulator/fixtures`. They talk to a server on this machine. Their names
lead to it through the emulator's hosts file, with a certificate authority made for the run, so Orb's own rules for hosts,
HTTPS and redirects apply as they do outside.

## What it does not check

- **Bluetooth:** pairing, the BLE and Classic links, and reconnecting. The emulated watch is on a socket.
- **A watch's display of weather:** the firmware in the SDK has no weather app. The relay in `watch.py`
  says that it has one and keeps the records, so what Orb sends is checked and what a watch shows is not.
- Notifications, calls, music and calendar of other apps on the phone, firmware updates and health data.
- GrapheneOS with its memory tagging and its own WebView, and phones with ARM processors.
- The app stores beyond opening their pages, the sign-in to Rebble, and the weather apps themselves.
  A small app that sends what they send stands in for them.
- A web sign-in that a settings page asks for. It has a test of its own for an emulator or a test device,
  `tools/signin_process_device_test.sh SERIAL`, with the debug build.

## Last run

2026-12-27, on a wiped emulator with Android 16 (AOSP image, x86_64) and PebbleOS of SDK 4.44 as an emery watch.
190 of 190 checks passed in 22 minutes. `new.apk` was built with `build.sh` from the code of 2.2.0.5-orb1, SHA-256
`a4add99e6bc97755fdfb503b983e54fec1b9af07a511d2ed5c64d1e18532b643`, and `old.apk` from 2.0.0-orb2.
`tools/signin_process_device_test.sh` passed three times on the same emulator, 6 tests each.

| Step | Passed |
| --- | --- |
| First start on a fresh install | 7 of 7 |
| Every main screen | 33 of 33 |
| Weather from a phone app | 20 of 20 |
| Backup and restore | 16 of 16 |
| Start without a network | 10 of 10 |
| The released version, with data | 7 of 7 |
| Update over the released version | 18 of 18 |
| Watch: connection, sync, watchapps and their scripts | 38 of 38 |
| A hostile watchapp | 20 of 20 |
| Voice | 8 of 8 |
| Old weather | 6 of 6 |
| Weather off with a watch | 7 of 7 |
