# Orb for Pebble

<img src="fastlane/metadata/android/en-US/images/icon.png" width="96" alt="Orb for Pebble icon">

A Pebble companion app for [GrapheneOS](https://grapheneos.org) with runtime privacy and hardening. No Google Play services, no Core account, no usage analytics.

Orb is based on [Core Devices' Pebble app](https://github.com/coredevices/mobileapp) and works with Core's new watches and the original Pebbles.

## Features

- **No account needed.** Browse, search and install from the Pebble app store without signing in.
- **Permissions for watchapps.** You control [internet and location access](docs/network.md#watchapp-permissions) for each watchapp, including older ones.
- **Weather.** On Android 13 or newer, you can [share weather from a phone app](docs/network.md#weather). Weather is off by default.
- **HTTPS for internet connections.** Orb and its watchapps trust only the system certificates. There is no developer connection.
- **Rebble support.** Sign in to use the Rebble store and your locker. Rebble subscribers can also use its dictation.
- **Firmware updates.** Core watches update from Core's GitHub releases, original Pebbles through Rebble. Orb checks each download before it installs it.
- **Backups.** Move your watchapps and settings to a new phone with Android's own backup, encrypted on GrapheneOS.

A watchapp or watchface is code. Install only what you trust.

## Install

1. Install [Obtainium](https://obtainium.imranr.dev).
2. Tap **Add App** and enter `https://github.com/orb-cybersecurity/orb-for-pebble`.
3. Tap **Add**, then **Install**.

Obtainium also checks for new versions. You can download the APK from [Releases](https://github.com/orb-cybersecurity/orb-for-pebble/releases) instead and update it yourself.

Signing certificate SHA-256:

```
2e3e6c81aa66f5f11ac8d4cbe369e5ec7e98019ef0f4aaa5259c0c1421154621
```

## Before you switch

- Uninstall other Pebble apps first. Orb does not connect to a watch while it finds another one, unless you tell it to.
- Orb is made for GrapheneOS. Other ARM phones with Android 8 or newer may work.
- [System dictation](docs/installing.md#dictation) needs Android 13 or newer and a recognizer that accepts recordings. GrapheneOS includes none by default.
- Core's Index 01 ring and phone apps that use the classic PebbleKit are not supported.

## Documentation

- [What is different from Core's app](docs/differences.md)
- [Installing, updates and other Pebble apps](docs/installing.md)
- [Using Orb without a Core account](docs/no-account.md)
- [Network connections and privacy](docs/network.md)

## Build from source

You need JDK 17 or newer, Python 3.10 or newer and Android SDK 37.

```sh
git clone --recurse-submodules https://github.com/orb-cybersecurity/orb-for-pebble.git
cd orb-for-pebble
echo "sdk.dir=/path/to/Android/Sdk" > mobileapp/local.properties
python3 apply.py
cd mobileapp
./gradlew :androidApp:assembleRelease
```

Core's source is a pinned submodule, and `apply.py` puts Orb's changes on top. [docs/building.md](docs/building.md) covers the checks and tests.

## Contributing

Bug reports and pull requests are welcome on [GitHub](https://github.com/orb-cybersecurity/orb-for-pebble/issues).

## License

[GPL-3.0-only](LICENSE). Core's code is copyright Core Devices and its contributors, and Core's separate commercial license does not cover Orb.

Pebble is a trademark of Core Devices LLC. Orb for Pebble is not affiliated with or endorsed by Core Devices or GrapheneOS.
