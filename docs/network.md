# Network connections and privacy

## Watchapp permissions

You choose which watchapps can use the internet and your location. Apps built
before Pebble had permissions get neither until you allow it, even when
**Ask before apps use permissions** is set to **Never**. Internet access
does not include access to the local network.

Orb checks permission for each outgoing HTTP and WebSocket request. XHR and
`fetch()` also go through Orb's redirect checks. Revoking access closes open connections.
A settings page checks WebSocket permissions as they change and closes when
you revoke a network permission. Reopen settings after changing permissions.

On Android 12 and newer, Orb asks for location only when an installed watchapp
needs it. On Android 11 and older, finding a watch needs location too. Orb sees
apps with a launcher icon and the few kinds of app it works with. It learns of
other apps from their first notification. See [phone permissions](accrescent.md#permissions).

Watchapps run JavaScript on the phone and can contact their own servers.
Orb answers legacy timeline requests on the phone without internet access.
Adding a pin needs timeline permission.

## Weather

Weather is off by default and after a restore. On Android 13 or newer, Orb can
receive forecasts from an app that shares weather in Gadgetbridge format.
Orb contacts no weather service and sends no weather location to a server.
Your weather app makes its own requests under its own privacy terms.

1. Install a weather app and set your places in it. Breezy Weather and
   QuickWeather are on F-Droid. No compatible app was on Accrescent when checked.
2. In Orb's settings, turn on **Weather from a phone app** and choose the app.
3. In Breezy Weather, open **Data sharing**, turn on **Send Gadgetbridge data**
   and tick Orb. Check this again if you turn weather off in Orb, as Breezy
   Weather removes the tick. In QuickWeather, turn on **Gadgetbridge**.

While weather is on, any app on the phone can send it. Orb checks the values
but cannot always verify the sender. On Android 14 and newer a sender can let
Android identify it. If you chose Breezy Weather or QuickWeather, Orb refuses
updates that Android attributes to a different app. Once Android identifies
the chosen app, Orb also refuses unidentified updates. **Another app**
accepts updates from any sender.

Orb accepts six updates in a row, then one more per minute. Another app can
use up the allowance and keep your weather out for as long as it keeps sending.
Updates refused by the sender check do not count. With **Another app**, every
sender counts.

Orb takes the first five places. The only text it takes is the place name,
limited to 32 characters. Orb supplies its own weather phrases. It rounds
coordinates to one decimal place (about 11 km in latitude). The watch uses
them for sunrise and sunset. Orb stores place names and rounded coordinates
on the phone. Android backs up both. It excludes the forecast and the file
that enables the receiver.

The watch shows the time supplied by your weather app. After six hours Orb
uses the nearest hourly forecast if available. It removes weather older than
36 hours or from before yesterday. Turning weather off clears the places and
removes the weather and coordinates from the watch.

### Requests from older watchapps

Orb can answer supported OpenWeatherMap 2.5 (`/data/2.5/weather`) and Yahoo
(`query.yahooapis.com/v1/public/yql`) requests from the last forecast on the
phone. For a request by coordinates, the nearest place must be within 25 km.
Turn off **Answer old weather requests on the phone** to disable local answers.

- Without **Internet**, Orb refuses the request.
- With **Internet** and **Location**, Orb can answer from your saved weather
  without a connection.
- With **Internet** alone, or when no local answer is available, the watchapp
  can contact its own weather service under its usual network permissions.

## Settings pages and sign-in

Each watchapp's settings page has its own WebView profile. Orb restores saved
local storage only for that watchapp and the original web origin. Two apps
whose pages share an origin therefore keep separate settings.

When the page closes, WebView clears the profile. Cookies and page sign-ins
last one visit. Older WebViews can clear only cookies, web storage and the
HTTP cache at that point. Each time Orb starts it deletes the profile files,
including anything left by an older WebView or an interrupted visit. Settings
pages stay closed if that cleanup fails or WebView lacks profiles. Hashes of
sites visited by settings pages can remain in Orb's preferences until its next
start and can enter a backup in the meantime.

Orb 2.0.0-orb2 and earlier shared one profile across settings pages. On the
first start after an upgrade, Orb clears their cookies, web storage and caches.
It keeps the watchapp scripts' stored data and retries incomplete cleanup at
later starts.

A web sign-in requested by a settings page opens in its own Android process
(`:signin`), apart from watchapp scripts, plugins and settings pages. Orb
clears that process's WebView files and preferences before use, after the
process ends and at each start of Orb. If Android ends the process while you
switch apps, start the sign-in again. Signing in to Rebble opens your browser.

Legacy save callbacks must come from the main page at the settings page's
origin. A callback tied to the open configuration request can also return from
a sign-in redirect.

## Runtime privacy and hardening

Orb sends no telemetry. The phone discards the usage statistics and crash data
that the watch offers. See [what Orb leaves out](differences.md#removed)
and [the checks for each protection](building.md#what-the-checks-cover).
The following rules apply without changing any settings.

- Orb, watchapps and settings pages use HTTPS and trust only system certificate
  authorities. Android blocks plain HTTP and user-installed authorities.
  The optional LAN developer server is off by default. Its local connection
  is unencrypted.
- The watchapp script runner loads browser resources only from Orb's bundled
  assets. The debug option to send PKJS requests through WebView is gone.
  Orb migrates saved choices automatically.
- Orb checks arguments and limits calls from watchapp scripts, plugins and
  settings pages. It disables browser storage that scripts would share and
  keeps each watchapp's local storage separate. See [the calls and limits](js-bridge.md).
- Orb rejects imported watchapp and firmware archives with JSON metadata over
  1 MiB or text files over 8 MiB.
- The weather receiver stays disabled until you enable weather. Orb limits
  the size of compressed and unpacked data and rejects values outside the
  supported ranges.

Orb keeps per-app network usage and plugin actions in its local databases.
These histories, introduced in 2.0.0, are included in Android backups and
transfers you enable. They enter a shared log file only when you choose
**Share Logs**.

## Hosts

Orb's own service requests carry no watch serial number, phone model or
installation ID. [The request list](accrescent.md#requests) details what Orb
sends and which requests it makes without a tap. Store pages open in your
browser. Additional store feeds and watchapps can use their own HTTPS hosts.

- **Rebble** provides sign-in configuration (`boot.rebble.io`), the store
  (`appstore-api.rebble.io`), downloads and images (`binaries.rebble.io`,
  `assets2.rebble.io`), and firmware for original Pebbles (`cohorts.rebble.io`).
  Its boot configuration supplies locker and optional dictation endpoints.
  Orb asks you to confirm the host of a custom server.
- **Core's Pebble app store** uses `appstore-api.repebble.com`, images and app
  downloads at `assets.repebble.com`, search at `appsearch.cluster.repebble.com`
  and timeline icons at `developer.repebble.com`. Language contribution pages
  at `translate.repebble.com` open in your browser.
- **Algolia** handles Rebble store searches with that store's public search-only keys.
- **GitHub** serves Core watch firmware and the
  [language pack catalog](https://github.com/coredevices/pebbleos-translations/releases/latest/download/manifest.json)
  through `api.github.com`, `github.com` and release hosts including
  `release-assets.githubusercontent.com`.

Orb caches the language pack catalog and refreshes it during background sync.
If a pack installed from Orb's list differs from the catalog version, Orb
downloads and installs the catalog version while the watch is connected.
You can disable **Update Language Packs Automatically** in settings.
Current packs must come from that GitHub repository's releases.
Archived packs can use any HTTPS host in the catalog, including `binaries.rebble.io`.

Orb limits the size of the catalog and downloads. Each pack must match the
catalog's exact byte count and SHA-256. Orb trusts the catalog through HTTPS.
It has no separate signature, so the check catches a mismatched download but
cannot detect replacement of both the catalog and pack.

See [Using Orb without a Core account](no-account.md) for account requirements.
