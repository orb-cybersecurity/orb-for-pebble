# Orb and the rules of Accrescent

[Accrescent](https://accrescent.app) is an app store for Android. Orb has not been submitted to
it. This page answers the questions of its
[publishing requirements](https://accrescent.app/docs/guide/appendix/requirements/) and says where
in the code each answer can be checked.

## Requests

These are the requests Orb makes to a service on its own account. They were recorded with a
capture proxy on an Android 16 emulator, where a firewall refused and counted everything of Orb
that did not go through the proxy. It counted nothing. The recording is from 2026-12-24, before
weather moved to phone apps. Requests that need a watch or a Rebble
account were started through a test hook, with a made-up watch and account.

No request carried the watch's serial number, Bluetooth address or installed firmware version, the
phone's model or Android version, an install or device ID, or a cookie. The user agent is
`ktor-client`, or `Algolia for Kotlin (3.54.0); JVM (0); Search (3.54.0)` for searches. Every service
sees the phone's IP address, as with any request.

### Without a tap

| Host | When | What Orb sends |
|---|---|---|
| `github.com`, `release-assets.githubusercontent.com` | At the first start and every 6 hours, for the list of language packs | Nothing about the phone or the watch |
| The host that the list names, GitHub for current packs | 3 minutes after a watch connects, if a pack installed from the list has another version. The setting "Update Language Packs Automatically" turns it off | The address of the pack, which names the language |
| `api.github.com`, `github.com`, `release-assets.githubusercontent.com` | When a Core watch connects and every 6 hours, for firmware | The list request has no detail of the watch. The download names the board, such as `obelix_pvt` |
| `cohorts.rebble.io` (Rebble) | The same for an older Pebble | The board, such as `silk` |
| `appstore-api.repebble.com` (Core) | Every 6 hours if apps from this store are installed | The store IDs of these apps |
| `appstore-api.rebble.io` (Rebble) | Every 6 hours if apps from this store are installed or Rebble is signed in | The store IDs, and the account token when signed in |

The interval of 6 hours can be changed in the settings. Orb asks no weather service: weather comes from
a weather app on the phone, and is off until the user turns it on.

### After a tap

| Host | When | What Orb sends |
|---|---|---|
| `appstore-api.repebble.com` | The Apps tab or an app's page is opened | `platform=android` and the type of watch, such as `emery` |
| `assets.repebble.com` | The same, for pictures, and when an app from this store goes to the watch | The address of the file |
| `appsearch.cluster.repebble.com` (Core) | A search in the store, with each letter typed | The search text, the type of app, the store's public key and a random number for this one request |
| `appstore-api.rebble.io`, `assets2.rebble.io`, `binaries.rebble.io` | The same with the Rebble store switched on, and app downloads | As for Core's store. The account token goes with requests to `appstore-api.rebble.io` when signed in |
| `7683ow76eq-dsn.algolia.net` (Algolia) | A search with the Rebble store switched on | As for Core's search |
| `boot.rebble.io` | Signing in to Rebble | The account token and a fixed version, `v9.9.9`. The sign-in page itself opens in the browser |
| The dictation host that Rebble names | Dictation on the watch, if a Rebble mode was chosen | The recording, the language and the format. The account token is part of the host name |
| `developer.repebble.com` (Core) | The list of icons is opened | The name of each icon that comes into view |

Watchapps can make requests of their own. Orb checks
[each watchapp's permissions](network.md#watchapp-permissions). A watchapp's settings page opens
in a WebView. Its server gets the phone's languages and the WebView's user agent, which names
the phone's model and Android version.

`RequestFieldsTest` checks the firmware, sign-in and search requests.

### What Orb left out

- The firmware request to Rebble had the app version, the phone's platform and the account token.
  Rebble's [service](https://github.com/pebble-dev/rebble-cohorts/blob/master/cohorts/api.py) uses
  these for its statistics only.
- The sign-in request to Rebble had the phone's language. Rebble's
  [service](https://github.com/pebble-dev/rebble-boot/blob/master/boot/stage2.py) does not know the
  format in which it came.
- Searches now ask Algolia to keep them out of its statistics
  ([`analytics=false`](https://www.algolia.com/doc/api-reference/api-parameters/analytics/)).

### Statistics of the watch

The firmware of a watch offers usage statistics and crash data to the phone. Orb acknowledges
them, so that the watch frees its memory, and does nothing else with them. They are not stored, not
logged and not sent (`WatchDiagnosticsDroppedTest`). An update from a version that still had tables
for them deletes these tables (`RestoredDataTest`).

"Share Logs" makes a file on the phone, and the user chooses where it goes. It holds Orb's log and
a summary with Orb's settings and the watch's serial number and firmware version. The watch's own
log and its last crash are in it only if the user selects them.

## Permissions

Accrescent reviews the permissions in this table. Each one is asked for in Android's own dialog,
and Orb works without any of them except for the feature in the second column.
`NeededPermissions.kt` decides what the welcome page and Settings → About → Permissions offer.

| Permission | What needs it | When Orb asks | What is shared, and with whom |
|---|---|---|---|
| `ACCESS_FINE_LOCATION`, `ACCESS_COARSE_LOCATION` | Watchapps that show something about the place, such as sunrise. On Android 11 and older also finding a watch | Once an installed watchapp asks for location. On Android 11 and older on the welcome page | A watchapp gets them only if the user allowed it to, and can send them where its own internet permission lets it. The user can choose the approximate location |
| `ACCESS_BACKGROUND_LOCATION` | The same while Orb is not on the screen. A watch is normally used that way | Right after location, on Android 13 and newer, except where only the search for a watch needs location | The same |
| `BLUETOOTH_SCAN` | Finding and connecting a watch | On the welcome page, or when a search starts | Nothing. It has the flag `neverForLocation` |
| `READ_CONTACTS` | The caller's name on the watch, contacts to mute or prefer in notifications, and the contacts of the watch's Chat app | On a tap in Permissions, after a watch was paired | Names go to the watch. Orb sends contacts to no server |
| `READ_CALL_LOG` | Missed calls in the timeline of the watch | On a tap in Permissions, after a watch was paired | Missed calls go to the watch |
| `READ_PHONE_STATE` | Showing an incoming call on the watch. The type of mobile network for watchfaces that show it | On a tap in Permissions, after a watch was paired | The call goes to the watch. A watchapp can get the type of network |
| `SEND_SMS` | Sending a message from the watch's Chat app | Only from the settings of Chat | The message goes to the chosen contact by SMS, and only to contacts listed in Chat's settings |
| `RECORD_AUDIO` | Dictation with the phone's speech recognizer. Android wants the caller to have this permission. Orb does not open the phone's microphone and passes on the recording of the watch | When the system recognizer is chosen in Speech Recognition, or through a notification when a dictation needs it | The recording goes to the speech recognizer that the user chose in Android |

Orb does not have `QUERY_ALL_PACKAGES` or `REQUEST_INSTALL_PACKAGES`, and no accessibility, VPN or
input method service.

Orb also asks for these, which are not on Accrescent's list.

| Permission | What needs it | When Orb asks |
|---|---|---|
| Notification access | Notifications on the watch, the main use of most watches | On a tap in Permissions, after a watch was paired |
| `POST_NOTIFICATIONS`, `BLUETOOTH_CONNECT` | The connection to the watch and its notification | On the welcome page |
| `READ_CALENDAR`, `WRITE_CALENDAR` | Calendar events on the watch, and answers to invitations | On a tap, while the calendar is switched on, which is the default |
| Health Connect, writing only | Steps, sleep, heart rate and exercise in Health Connect | When the user switches it on |

### What other apps can reach

Orb accepts weather from weather apps through one exported receiver, `PhoneWeatherReceiver`. It
needs no permission, so any app on the phone can send there while weather is on. It is disabled in
the manifest, and Orb enables it only when the user turns weather on and chooses the weather app.
When the user chose Breezy Weather or QuickWeather, Orb refuses a sender that Android names as another
app. In any case it takes at most six updates at once and one more each minute, and uses only values
within fixed bounds. The place name is the only text it takes.

### Installed apps

Orb lists the apps whose notifications can go to the watch. Through `<queries>` it sees the apps with
an icon in the launcher, the phone's speech recognizers, Health Connect, and the companion apps of
watchapps. An app without an icon joins the list when it posts its first notification. The list
stays on the phone, except that the watch gets the names and mute settings of the apps.

### Reductions that would cost a feature

- Without background location, watchfaces that show sunrise or similar would only update while Orb is open.
- With approximate location only, navigation and sports watchapps could not work. The user can
  make that choice in Android's dialog today.
- Without `READ_PHONE_STATE`, an incoming call would show only on phones where Android has made Orb a
  companion app of the watch, and the type of mobile network would be missing.
- Without `READ_CALL_LOG`, missed calls would not be in the timeline.
- Without `SEND_SMS`, the watch's Chat app could not send.

## Updates and links

Orb does not look for newer versions of itself, does not say that there is one, and has no link to a
place to get it. It cannot install apps on the phone. It uses neither root nor adb.

It updates other things. Firmware and language packs go to the watch over Bluetooth, and watchapps
are installed on the watch. None of them is an Android app.

These links open the browser.

- On an app's page in the store, its website, its source code, its author and its page in the web store.
- On the same page, the phone app that some watchapps come with. The author of the watchapp sets
  this address, and it can lead to another app store. It never leads to Orb.
- In the language settings, the page where volunteers translate the watch.
- The Rebble sign-in, and a link in a watchapp's settings page that asks for the browser.

## Building the set

Accrescent takes an APK set, a file that ends in `.apks`.

```sh
python3 apply.py
tools/accrescent_apks.sh build dist/orb-unsigned.apks
tools/accrescent_apks.sh sign dist/orb-unsigned.apks dist/orb.apks
```

`build` runs the Gradle task of the release APK and the one of the app bundle together, and lets
[bundletool](https://github.com/google/bundletool) split the bundle. It stops if the compiled code
or a native library in the set differs from the one in the release APK. Two builds of one commit
give the same set.

`sign` signs each APK of the set with the release key, which is in slot 82 of a YubiKey. bundletool
can sign only with a key from a file, so the script calls `tools/release_sign.sh` for each APK. That
script gives the YubiKey's PKCS#11 library to `apksigner`. An APK of the set differs from the unsigned
one only by its signature. `ORB_PKCS11_MODULE` names another library, such as SoftHSM's for a trial
with a key that is thrown away.

`tools/accrescent_rules.py` checks a set, and `tools/check_apk.py` a single APK, for the rules that
a program can check.

- Not debuggable, not test-only, and a target SDK that Google Play accepts for new apps
- Each 32-bit library has its 64-bit counterpart
- Signed by one certificate with scheme v2, v3 or v3.1, and not a debug certificate
- No reviewed permission that is missing in the table above, and no reviewed service
- A set of at most 1 GiB

Three rules are Orb's own, and `tools/check_apk.py` has them for the release APK too.

- The manifest opts in to memory tagging and to a zeroed native heap
- The manifest opts out of WebView's usage metrics and of Safe Browsing lookups
- No APK of the set breaks a rule listed at "Strict settings" in `tools/check_apk.py`, about loading
  code from memory or storage, native debugging, and how native libraries are built and stored

What the scripts do not cover:

- The TXT record at `_accverify.orbcybersecurity.com`, which proves who owns the domain of the app ID
  `com.orbcybersecurity.orb`
- The icon as a PNG of 512 x 512 pixels, which is `fastlane/metadata/android/en-US/images/icon.png`
- A Rebble account for the reviewer, if they want to see the features that need one
