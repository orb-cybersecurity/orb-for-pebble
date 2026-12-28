# What is different from Core's app

## Removed

- Firebase sign-in, Firestore, Storage, Crashlytics and Cloud Messaging;
  Google sign-in; and Google Play in-app updates.
- Core accounts and features that require them: submitting bug reports to Core
  and its support chat, battery history, messaging app developers through Core's
  store, and cloud speech recognition. Their code is removed, not hidden. Bug
  reports can still be saved and shared as files.
- Both Mixpanel collectors, Firebase user linkage, process-exit analytics,
  and Core's watch analytics and Memfault diagnostics uploads.
- The Cactus speech engine, distributed only as a prebuilt binary.
- Support for Core's Index 01 ring. Its radio library is closed source, so Orb
  removes the ring's code entirely and has no plans to support the ring.
- The health library's Google Fit fallback. Health Connect remains available
  where the phone supports it.
- The link to Core's getting-started guide, which describes Core's app.
- Classic PebbleKit, the original API for phone apps. Phone apps need PebbleKit 2.
- Core's test hooks for adb, which let a shell user attach an emulated watch,
  start the developer connection or change any setting, and a Bluetooth pairing
  logger that wrote pairing keys into the shared logs.

## Replaced

- **Links and files from other apps:** Orb asks before acting on them. A Rebble sign-in
  link must use https and names the server it would switch to; watchapps and language
  packs are named before anything is installed, and a watchapp that would replace an
  installed one says so.
- **Locker:** Core keeps the list of your store apps in its cloud under a Core
  account. Orb keeps it on the phone. Signed in to Rebble, Orb brings in your
  Rebble locker. A sync refreshes apps from the store they came from and never
  removes an installed app.
- **Backup:** Android copies the whole databases, including notification history,
  per-app network usage and plugin-action history; app settings including the Rebble
  sign-in; and everything in `files/pbw/` (store and sideloaded PBWs and extracted
  PKJS files). Files in `cache/`, including logs, are excluded. These backups can
  exceed a backup service's quota. They go only to backup services that encrypt on
  the phone, or in a device-to-device transfer such as Seedvault's. Core's rules only excluded
  Firebase's files.
- **Firmware updates for Core watches:** Orb uses Core's public GitHub releases
  because Core's update server requires an account. Older Pebble watches still
  update through Rebble. A version can be pinned under Settings → Debug after
  enabling "Show debug options".
- **PebbleKit 2 companions:** Watch data and app control require a stored PebbleKit2
  declaration and allowed access. Queries return nothing until the companion is
  allowed: by the user, automatically for watchapps built before permissions unless
  "Ask before older apps use other permissions" is on, or with "Ask before apps use
  permissions" set to "Never". Observers can see that connected watches, the running
  watchapp, or companion access changed; no watch, app, companion or serial is
  revealed.
- **Dictation:** Orb uses the phone's selected speech recognition service.
  System/offline dictation is not yet available on GrapheneOS. Rebble dictation
  works with a Rebble subscription; select a Rebble mode in speech settings.
  Other Android systems need Android 13 or newer and a recognizer app that accepts recorded audio for system dictation.

For Core watches running normal firmware, Orb selects the newest non-draft,
non-prerelease firmware newer than the installed version, checking the watch board,
published SHA-256 digest,
download hash, manifest board and version, and CRCs. If a release fails these
checks, it tries the next older eligible release. Automatic and offered updates refuse
firmware older than normal running firmware. Recovery firmware can take a normal
release regardless of its recovery version. An explicit hidden version pin may
downgrade, but is never installed automatically. Original Pebble firmware must match Rebble’s
published SHA-256 too.
