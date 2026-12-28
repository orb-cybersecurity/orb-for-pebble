# Using Orb without a Core account

Orb cannot sign in to a Core Devices account. This page lists what that account
does in Core's Pebble app and what Orb offers instead. Each entry was checked
against Core's 2.2.0.5 code. A change to Orb that costs users something adds its entry
here in the same commit.

Core's app signs every user in to an anonymous account at first start. Users can
then sign in with Google, Apple or GitHub. Data kept under the anonymous account
is lost when the app is reinstalled, so restoring anything from Core's cloud
needs one of those sign-ins.

A Rebble account is separate, and Orb supports it. To sign in, turn on the Rebble
store under Configure Appstore Sources. Orb opens `boot.rebble.io` in your
browser, and the sign-in link from there brings you back to Orb. Several entries
below depend on it.

## Gone, with no replacement

**Hearts in Core's app store.** Liking an app in Core's store sends the Core
account's token to `appstore-api.repebble.com`. Orb has no token, so Core's store
treats you as signed out (`AppstoreService.isLoggedIn()` is false for it). Hearts
in the Rebble store work when you are signed in to Rebble.

**Battery history.** Core's battery screen is a Core web page opened with your
Core account's token (`BatterySettingsScreen`). Orb removes the screen. There is
no replacement.

**Plugin sign-ins through Core.** Core lets plugins sign in to other services
through a sign-in broker that Core hosts, as your Core account
(`HostedPluginOAuthApi`). Orb removes it. A plugin that signs in this way cannot
sign in.

**Sharing permission answers with Core's web store.** Core stores your answers
to watchapp permission requests, and how often apps may ask, under your account,
so its web store and your other phones ask the same way (`PermissionDecisionSync`,
`PermissionSettingsSync`). Orb keeps them on the phone only. A new phone asks
again unless you restore Orb's data from a backup (see the locker entry).

## Gone, with a workaround

**Your list of store apps across phones and reinstalls (the locker).** Core keeps
the list in its cloud under your account (`FirestoreLocker`). Orb keeps it on the
phone (overlay `FirestoreLocker.kt`, `LocalLocker`). Android's backup carries it
instead. On GrapheneOS that is Seedvault, which encrypts the backup on the phone
and writes it to a USB drive or any folder the system file picker reaches. Orb's
backup rules (`res/xml/data_extraction_rules.xml`) copy whole databases, including
health data, notification history, per-app network usage and plugin-action history; app settings
including the Rebble sign-in; and everything in `files/pbw/`, including store and
sideloaded PBWs and extracted PKJS files. This carries watches, the locker, store
ownership and permission answers too. These files and histories can exceed a backup
service's quota.

1. On the old phone, open Settings → System → Backup and turn backups on. Write
   down the recovery code it shows. Choose where backups go, then run a backup.
2. On the new phone, install Orb, then restore that backup from the same Backup
   screen, using the recovery code.
3. Open Orb. It starts where the old phone left off, without onboarding. Pair the
   watch again under Devices.

What does not come back:

- **The Bluetooth pairing.** It belongs to the phone, not to Orb, so step 3 is
  always needed.
- **Plugin secrets**, such as a plugin's sign-in to another service. They are
  encrypted under a key that never leaves the old phone. Orb drops them on the
  new phone, and the plugin asks again.
- **Files under `cache/`, including logs**, which Orb fetches or writes again as
  needed. Cached store PBWs under `files/pbw/` are included.

Without a backup, nothing restores apps from Core's store. If you are signed in to
Rebble, Orb brings in your Rebble locker on each sync. A sync never removes an
installed app, so nothing is lost if a store can't be reached.

[backup-check.md](backup-check.md) is the procedure that checks a backup and
restore on the emulator, and when it last passed.

**Dictation and voice replies.** Core's cloud speech recognition (Wispr Flow)
needs your Core account. Orb removes it, along with Core's on-device engine,
which ships only as a prebuilt binary. What remains:

- Rebble dictation. It needs a Rebble account with a paid subscription. Choose a
  Rebble mode under Speech Recognition.
- "System (On-Device)" under Speech Recognition, using the phone's speech
  recognition app. It needs Android 13 or newer and an app that accepts the audio
  Orb hands it. See [dictation](installing.md#dictation) for the Transcribro
  version tested. The recognizer app manages its language models.

**Support chat and bug reports to Core.** Core's in-app support chat, its bug
report upload and the replies it pushes to the phone all use your Core account.
Orb removes them, including the voice-triggered report upload. Under Get
Help, Share Logs saves the app and watch logs to a ZIP file. Your problem
description is saved as `problem-description.txt` inside it. It includes local
per-app network usage from the last seven days and up to 100 recent watch-setting
changes made by apps. It also holds the serial number and firmware version of your
watches. Check what is in it, then attach it to an issue on Orb's
GitHub page. Core does not support Orb.

**Messaging an app's developer.** Core's store sends your message to the
developer through Core, as your account (`ContactDeveloperApi`). Orb removes it.
When the developer published a source code link, the app's page shows it, and
the project there is usually the way to reach them.

**CloudPebble and pebble-tool over the internet.** Core relays developer
connections to the watch through `cloudpebble-proxy.repebble.com`, using your
Core account. Orb never connects to it. Turn on "Use LAN developer connection" in
settings and connect pebble-tool on the same network instead. It is off by
default, and any device on that network can then reach the watch. Turning it off
stops an active developer connection and closes the LAN server.

## Different source

**Firmware updates for Core's watches.** Core's app asks Core's update server,
which needs your Core account's token (`EngDashOtaApi`). Orb reads Core's public
GitHub releases instead (overlay `GitHubFirmware.kt`). It installs the newest
release that is not a draft or prerelease and passes Orb's checks. Orb only sees
what Core publishes there. A build that Core's server hands only to some watches
or to a test group does not reach Orb. A version can be pinned under
Settings → Debug after turning on "Show debug options".

## Never needed an account

**Firmware updates for original Pebble watches.** Both apps ask Rebble's cohorts
service, where signing in is optional (`Cohorts.kt`).

**Installing apps and watchfaces.** Browsing, searching and installing from
Core's Pebble store works without any account. The Rebble store requires a free
Rebble sign-in before it can be enabled; its installs are also added to your Rebble
locker. You can also open a `.pbw` file from a file manager or a download. Orb
names the app before anything is installed.

**PebbleKit 2 companions.** Watch data and app control require a stored PebbleKit2
companion declaration and allowed access. Classic PebbleKit is removed; phone apps
need PebbleKit 2.
Queries return nothing until the companion is allowed: by the user, automatically
for watchapps built before permissions unless "Ask before older apps use other
permissions" is on, or with "Ask before apps use permissions" set to "Never".
Observers can see that connected watches, the running watchapp, or companion access
changed; no watch, app, companion or serial is revealed. PBW cache eviction
does not remove a declaration.

**Weather.** [Weather from a phone app](network.md#weather) needs no account.
Orb sends no weather location to any server. The phone's backup includes place
names and coordinates rounded to one decimal place. Weather is off after a
restore until you turn it on again.

**Timeline pins.** Neither app fetches pins from a server. Pins that watchapps
create through the timeline web API are handled on the phone
(`RemoteTimelineEmulator`). A watchapp's real timeline token comes from the
Rebble locker when you are signed in to Rebble. Core's store never supplies one.

**Pebble Chat.** Text messages from the watch go out through the phone's own SMS
service, not through Core. Orb sends them only to the contacts listed in Chat's
settings.

**Settings and watches on a new phone.** The only setting Core synced to the
account was a switch for experimental devices, used by the removed Index ring
(`UserConfig`). The list of your watches went to Core's cloud, but nothing read it
back (`FirestoreKnownWatchesSync`). So no setting or watch followed the account to
a new phone.

**"What's new" and the getting-started guide.** Neither needed an account. Orb
removes them because they describe Core's app. Orb's changes are listed with each
release on GitHub. Core's guide is still at `help.repebble.com` in a browser.

**Language packs.** No account is needed. Core's app and Orb fetch the catalog
from the `coredevices/pebbleos-translations` releases on GitHub and cache it on the
phone. Each download must match the catalog's size and SHA-256. The catalog has
no separate signature; see [the network list](network.md)
for its hosts and trust limits.

Both update packs by themselves, about three minutes after a watch connects. Orb has a
switch for it, "Update Language Packs Automatically", which is on by default. These are
the rules:

- Orb installs the catalog's current pack for a language whenever its version differs from
  the one on the watch. The new number can be lower, because archived packs were numbered
  separately. An archived pack is never installed by itself.
- A watch reports the language and version of a pack, not where it came from. Orb therefore
  notes each pack from its list once the watch has confirmed the install, and updates only a
  pack whose language and version are noted for that watch. A pack from another app or from Orb
  2.0.0-orb2 and older has no note. Install it from the list once to get updates.
- Installing a pack from a file in Orb deletes the notes of that watch, because Orb does not
  know which language the file holds. That ends the updates for every pack on it. A pack you
  install from the list after that is updated again.
- Orb takes a pack from elsewhere for its own if it has the same language and version as a
  noted one. That can happen if another app installed it, or if you restored a backup of Orb
  from before you installed it from a file.
- Newer firmware holds several packs and adds a new version next to the old one. Orb
  therefore removes the old one first. If the connection breaks before the new one has
  arrived, the watch is without that language until you install it from the list again. On
  such firmware, packs that only add fonts are not updated.

Updating from 1.18.0.1-orb2 keeps stores, locker ownership and watch data.
`coreapp.db` moves from v11 to Orb v12, deleting only the four removed telemetry
and sync tables. An install that already had commit `4e3b3ec` stays at the same
v12 schema. Separately, `libpebble3.db` follows Core's v51 → v52 → v53 → v54
migrations, adding local usage/action history and carrying microphone grants into
watch permission bits.

Updating from 2.0.0-orb1 or 2.0.0-orb2 keeps settings, stores, locker ownership
and watch data. Set your weather places in your chosen weather app again.
`libpebble3.db` follows Core's v54 → v55 → v56 → v57 migrations, which add columns and
the tables for Chat's contacts and quick replies. `coreapp.db` stays at v12. The Chat
tables are part of Android backups like the rest of the database.

Orb refuses automatic and offered downgrades of normal firmware. A watch in
recovery can install normal firmware regardless of its recovery version. An explicit
hidden version pin can downgrade a Core watch, with manual installation only. Original Pebble
firmware must match its published SHA-256. Outbound web connections trust system
CAs only, excluding user-installed CAs. The off-by-default LAN developer server
uses an unencrypted local connection.
