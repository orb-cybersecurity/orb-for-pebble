# Installing Orb

Each [GitHub release](https://github.com/orb-cybersecurity/orb-for-pebble/releases)
is one signed APK. The launcher shows **Orb**. The application ID is
`com.orbcybersecurity.orb`.

GrapheneOS is the supported platform. Other ARM phones running Android 8 or
newer without Google Play services may work, but are untested. Orb is not in
the GrapheneOS App Store, Accrescent, F-Droid or Google Play. Accrescent is
the goal once it accepts new developers. The [F-Droid recipe](../fdroid/README.md)
is in this repository.

## With Obtainium

[Obtainium](https://obtainium.imranr.dev) checks GitHub for new releases and
offers each update. It needs no store account or Google Play services.

1. Install Obtainium from its [releases page](https://github.com/ImranR98/Obtainium/releases) or from F-Droid.
2. Tap **Add App** and enter `https://github.com/orb-cybersecurity/orb-for-pebble`.
3. Tap **Add**, then **Install**. Android asks once to allow Obtainium to install apps.

## Without Obtainium

Download the APK from the releases page and open it. Check for updates yourself.

## Checking the first install

Each release lists the same signing certificate SHA-256 fingerprint.

```
2e3e6c81aa66f5f11ac8d4cbe369e5ec7e98019ef0f4aaa5259c0c1421154621
```

[AppVerifier](https://github.com/soupslurpr/AppVerifier) can compare it on the
phone. Android refuses an update signed with another key.

## Other Pebble apps

Android can install Orb alongside the original Pebble app, Cobble, Gadgetbridge,
Core's app or microPebble. Uninstall them first. Orb will not connect while it
finds one of them. **Ignore other Pebble apps** overrides that check, but can
make Bluetooth Low Energy connections unreliable.

## Dictation

For Rebble dictation, sign in with a paid subscription and choose a Rebble
mode under **Speech Recognition**.

For system dictation, choose **System (On-Device)**. You need Android 13 or
newer and a recognizer that accepts recorded audio. GrapheneOS supplies none
by default. Orb passes the watch's recording to the recognizer selected in
Android and does not open the phone's microphone.

The `reimagined` development branch of [Transcribro](https://github.com/soupslurpr/Transcribro)
requires Android 17. It turned a recording from Orb into text on an Android 17
emulator. At the time of that test no release included this support. This
combination has yet to be tried on GrapheneOS or with a real watch.

## Tested versions

Orb is in early development. The 1.18.0.1 release was tested on GrapheneOS
with a real watch.

Orb 2.2.0.5-orb1 is based on Core 2.2.0.5. It was updated from 2.0.0-orb2 on a
Pixel 10 Pro with GrapheneOS and used with a Pebble Time 2: connecting and
reconnecting over Bluetooth, sync, and a watchface with a script and a settings
page. The other features ran on an [Android 16 emulator](emulator-run.md#last-run).
Dictation, weather on the watch, and backup and restore have yet to be tried on
GrapheneOS.
