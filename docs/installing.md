# Installing Orb

Orb is one signed APK, published on [GitHub Releases](https://github.com/orb-cybersecurity/orb-for-pebble/releases). The launcher shows it as **Orb**, and its application ID is `com.orbcybersecurity.orb`. It is not in the GrapheneOS App Store, Accrescent, F-Droid or Google Play.

## With Obtainium

1. Install Obtainium from its [releases page](https://github.com/ImranR98/Obtainium/releases) or from F-Droid.
2. Tap **Add App** and enter `https://github.com/orb-cybersecurity/orb-for-pebble`.
3. Tap **Add**, then **Install**. Android asks once to allow Obtainium to install apps.

## Without Obtainium

Download the APK from the releases page and open it. Nothing will then tell you about updates.

## Checking the first install

The signing certificate has the same SHA-256 in every release:

```
2e3e6c81aa66f5f11ac8d4cbe369e5ec7e98019ef0f4aaa5259c0c1421154621
```

[AppVerifier](https://github.com/soupslurpr/AppVerifier) can compare it on the phone. Android refuses an update that is signed with another key.

## Other Pebble apps

Orb does not connect to a watch while the original Pebble app, Cobble, Gadgetbridge, Core's app or microPebble is installed. Uninstall them first. The setting **Ignore other Pebble apps** turns this off, but Bluetooth connections can then become unreliable.
