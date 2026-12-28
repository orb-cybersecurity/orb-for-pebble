# Network connections and privacy

Watchapps' ordinary XHR and `fetch()` requests use Orb's permission and redirect
checks. Core's retained compatibility interceptors run before those checks:

- With weather interception enabled (the default), supported OpenWeatherMap
  `/data/2.5/weather` and Yahoo `query.yahooapis.com/v1/public/yql` requests skip
  the watchapp Internet permission check, even when access is denied.
  OpenWeatherMap requests first send the app's key and requested coordinates to
  `api.openweathermap.org`; a 401 response falls back to Core's weather service.
  Yahoo forecasts use Core's weather service; supported location lookups use the
  phone's geocoder.
- Timeline pin emulation handles legacy pin requests locally. Adding pins
  requires timeline permission.

PKJS browser resources load only from Orb's bundled assets. The debug toggle for
sending PKJS requests through the WebView has been removed; saved choices are
migrated automatically. Settings pages use live permission checks for WebSockets
and close when a network permission is revoked, stopping the page's active
connections. Reopen settings after changing its permissions.

Built-in services contact these hosts; watchapps and custom store sources can
also contact their configured hosts:

- **Rebble:** sign-in configuration (`boot.rebble.io`), the Rebble app store
  (`appstore-api.rebble.io`), app downloads and images (`binaries.rebble.io`,
  `assets2.rebble.io`), firmware for older Pebble watches (`cohorts.rebble.io`),
  and Rebble dictation if you choose it.
- **Core's Pebble app store** (`appstore-api.repebble.com`), its search endpoint
  (`appsearch.cluster.repebble.com`) and timeline icons (`developer.repebble.com`). Language contribution pages (`translate.repebble.com`)
  open in your browser.
- **Algolia**, a third-party search service, when you search the Rebble store,
  using that store's public search-only keys.
- **Core's weather service** (`weather-api.repebble.com`) while weather is on, which
  it is by default. It receives the coordinates of each weather location. Watch apps
  that ask Yahoo's old weather API are answered from this service, with the
  coordinates they ask about. OpenWeatherMap 2.5 requests contact
  `api.openweathermap.org` first, falling back to Core's service on a 401 response.
- **GitHub** (`api.github.com`, `github.com` and their release-download hosts,
  including `release-assets.githubusercontent.com`), for firmware releases for
  Core watches and the language-pack manifest at
  `https://github.com/coredevices/pebbleos-translations/releases/latest/download/manifest.json`.
  The manifest is cached and refreshed during background sync. It supplies
  language-pack URLs: current packs are restricted to that repository's releases;
  archived packs may use any HTTPS host named by the manifest, including
  `binaries.rebble.io`.

Language-pack downloads must match the manifest's exact byte count and SHA-256.
The catalog and downloads have size limits. The manifest is trusted through HTTPS
and has no separate signature; its digest checks detect mismatched downloads,
but do not protect against replacement of both the catalog and a pack.

Rebble's boot configuration supplies the locker and dictation endpoints. A custom
server requires confirmation of its host. Additional store feeds you enable and
watchapps you install can use their own HTTPS hosts.

App store pages open in your browser. Watch apps you install run their own
JavaScript on the phone and can contact their own servers, as on every Pebble app.

Settings pages keep saved local storage within their original web origin. Legacy
save callbacks must come from that origin's main page; a callback bound to the
open configuration request can also return from a sign-in redirect. Imported
watchapp and firmware archives reject JSON metadata larger than 1 MiB and text
files larger than 8 MiB.

Outbound web connections use HTTPS, with system CAs only; user-installed CAs are
not trusted. Orb blocks plain HTTP for itself, watchapps and their settings pages.
The LAN developer server is an exception: it is off by default and uses an
unencrypted local connection when enabled.

[docs/no-account.md](no-account.md) lists what using Orb without a Core
account costs.

Orb sends no telemetry and has no analytics. Mixpanel, Firebase, Crashlytics,
Core's analytics and Core's watch analytics and Memfault diagnostics uploads are
all removed. Data the watch offers for them is dropped on the phone.

The per-app network-usage and plugin-action history screens introduced in 2.0.0
store their records in Orb's databases on the phone and in Android backups and
transfers you enable. They enter a shared log file only when you choose Share Logs.
