# What is different from Core's app

Orb follows Core's Pebble app where it can. It uses GrapheneOS components or free
and open-source alternatives in place of Google services and libraries. Where
there is no free replacement, Orb leaves the feature out. Orb follows the look
of GrapheneOS apps and respects the system's permission switches and scopes.
When Android versions differ, support for GrapheneOS comes first.

## Removed

- Google Play services, Play Core, in-app updates through Google Play, Google's
  data transport library and Google sign-in.
- Firebase sign-in, Firestore, Storage, Crashlytics and Cloud Messaging.
- Core accounts, support chat, bug reports to Core, battery history, messages to
  developers through Core's store and cloud speech recognition. Orb removes the
  code for these features. You can still save and share a bug report as a file.
  See [Using Orb without a Core account](no-account.md).
- Usage analytics sent to Core's server through the Mixpanel library, Firebase
  user linkage, process-exit analytics, watch analytics and Memfault diagnostics
  uploads. Orb has no ad or data-broker analytics.
- The Cactus speech engine, distributed only as a prebuilt binary.
- Support for Core's Index 01 ring. Its radio library is closed source. Orb
  omits the ring code and has no plans to support it.
- The health library's Google Fit fallback. Health Connect remains available
  where the phone supports it.
- The link to Core's getting-started guide, which describes Core's app.
- Classic PebbleKit, the original API for phone apps. Phone apps need PebbleKit 2.
- The Bluetooth pairing logger and the adb test commands for attaching an
  emulated watch, starting the developer connection and changing settings.
- Pictures specified by web address in sideloaded watchapps. Opening the app
  list makes no request to those servers. Store apps keep their pictures.

## Replaced

- **Links and files from other apps.** Orb asks before acting on them. A Rebble
  sign-in link must use HTTPS and names the server it would switch to. Orb names
  watchapps and language packs before installing them and tells you when a
  watchapp would replace one you already have.
- **Text messages from the watch.** Chat sends SMS through the phone. Core
  requests SMS permission with the other permissions. Orb asks only in Chat's settings.
  It copies starred contacts to the watch only with your permission and sends
  messages only to contacts listed in Chat's settings.
- **Locker.** Core keeps your list of store apps in its cloud. Orb keeps it on
  the phone and imports your Rebble locker when you sign in to Rebble. A sync
  refreshes each app from its original store and never removes an installed app.
- **Backup.** Core's rules excluded only Firebase files. Orb allows backup
  services that encrypt on the phone and direct device transfers such as
  Seedvault's. Android copies whole databases, including health data, notification history,
  per-app network usage and plugin actions. It also copies settings including
  the Rebble sign-in and all of `files/pbw/` (store and sideloaded PBWs and
  extracted PKJS files). It skips `cache/`, including logs. The backup may
  exceed your service's quota. See [moving to another phone](no-account.md#gone-with-a-workaround).
- **Weather.** Core's app uses its own weather service. Orb takes
  [weather from a phone app](network.md#weather).
  Backups include place names and coordinates rounded to one decimal place.
  After a restore, turn weather on again.
- **Updates.** Orb asks before watchapp and watchface updates and automatic
  language pack updates. A language pack you choose by hand needs no extra
  question. Watchapp identity is its UUID; file names and version labels need
  not match the store. Orb remembers each accepted file's SHA-256 and asks
  again if a reload changes it. Failed updates remain available to retry.
- **Watch connections.** Orb starts a session only while the phone lists the
  watch as paired. When Android reports a pairing problem, Orb shows
  **Pair again** and keeps trying to connect.
- **Developer connection and settings sign-in.** Both have been removed.
- **Release logs.** Orb records warnings and errors.
- **Firmware updates.** Core's update server requires an account, so Orb reads
  Core's public GitHub releases. Original Pebbles still update through Rebble.
- **PebbleKit 2 companions.** Access to watch data and app control requires a
  stored declaration and a grant. Queries return nothing until you allow access
  or Orb grants it automatically. For watchapps built before Pebble had
  permissions, Orb grants access unless **Ask before older apps use other
  permissions** is on. It also grants access when **Ask before apps use
  permissions** is set to **Never**. Observers learn when the connected
  watches, running watchapp or companion access change. They get no watch,
  app, companion or serial number. [Internet and location](network.md#watchapp-permissions)
  have separate rules.
- **Dictation.** Orb passes the watch's recording to your chosen speech
  recognizer without opening the phone's microphone. You can also choose
  [Rebble dictation](installing.md#dictation) with a subscription.

## Firmware checks

For Core watches running normal firmware, Orb looks for the latest release
above the installed version. It skips drafts and prereleases and downloads
only from GitHub's hosts. Orb checks the target board, the download against
the published SHA-256, the manifest's board and version, and the CRCs. If any
check fails, Orb tries the next older eligible release. Original Pebble
firmware must match Rebble's SHA-256 too.

Orb never offers or automatically installs a downgrade over normal firmware.
Recovery firmware can take a normal release regardless of the recovery version.
To pin a version on a Core watch, enable **Show debug options** and open
**Settings → Debug**. A pin allows a downgrade only by manual installation.

## Languages and notifications

Orb has Core's eight languages. Text that Orb added or changed appears in
English in all eight.

Like Core's app, Orb shows a permanent notification while a watch is connected
or connecting. Android needs it to keep the connection in the background.
You can turn off that notification channel in Android's settings.

## Settings sign-in compatibility

Orb no longer supports `Pebble.webSignIn`. The current upstream settings pages
for [Apple Notes](https://github.com/coredevices/pebble-apps/blob/main/apple-notes/pbw/config.html)
and [Google Tasks & Keep](https://github.com/coredevices/pebble-apps/blob/main/google-tasks-keep/src/config.html)
call this API, so their new sign-in and sign-in renewal are affected.
[Google Home](https://github.com/coredevices/pebble-apps/blob/main/googlehome/pbw/package.json)
declares the same capability; its call site has not been checked.
These are source checks, not tests with installed watchapps.

Rebble account login still opens the browser. A settings page that accepts an
access token directly, as [Home Assistant](https://github.com/coredevices/pebble-apps/blob/main/homeassistant/README.md)
does, does not use this sign-in feature.
