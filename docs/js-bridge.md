# What scripts can call in Orb

A watchapp can bring JavaScript that runs on the phone, a plugin is a script, and a
watchapp's settings page is a web page. None of it is Orb's code. This page lists every
function that such a script can call in the app, what Orb accepts from it, and what
happens to a call that does not fit.

The list is kept by a test. `BridgeInventoryTest` starts Orb's own script runner and
plugin engine with a stand-in for the WebView, looks at what they hand to it, and reads
the settings page's code. It fails when a function has no row here, no entry in
`BRIDGE_CALLS` (`BridgeCalls.kt`), or no hostile call in `HostileCalls.kt`. A row for a
function that no longer exists fails too. `PluginRequestsTest` does the same for the
operations of the plugin's storage and files.

## Rules for every call

1. A function that `BRIDGE_CALLS` does not name is refused.
2. The number of arguments, their types and their lengths are checked before Orb's code
   for the function runs. Numbers and booleans are taken as text where text is wanted,
   as before. Not-a-number and infinity are brought into range or refused.
3. JSON is refused when it is nested more than 32 deep.
4. After the watchapp or the plugin has stopped, all calls are refused.
5. One session has at most 512 jobs running. More calls are refused until some end.
   Orb keeps at most 32 M of scripts for a page that has not run them yet. What comes after
   that is dropped until the page has caught up.
6. Whatever goes wrong inside a call ends the call, not the app. That includes running
   out of memory or stack.
7. No function takes the id of a watchapp. Orb puts in the id of the one that calls, so a
   script cannot ask for the data of another.

"Refused" means that nothing happened. A function in `Pebble`, `_Pebble`,
`_localStorage` and `_PebbleGeo` of a watchapp then returns an empty value. The objects
of the plugin engine, and `_XMLHTTPRequestManager` and `_WebSocketManager` everywhere,
throw a `TypeError`. "Cut" means that the text is shortened and the call goes on.
Sizes in K and M are characters, 1,024 and 1,048,576 of them.

## Watchapp scripts (PebbleKit JS)

| Function | Accepted | Otherwise |
| --- | --- | --- |
| `Pebble.showSimpleNotificationOnPebble` | title of 1 K, text of 10,000 | cut; 20 notifications at once for each app, then one every 3 seconds, needs the permission |
| `Pebble.getAccountToken` | no arguments | empty text |
| `Pebble.getWatchToken` | no arguments | empty text |
| `Pebble.showToast` | text of 500 | cut; 5 at once, then one every 2 seconds |
| `Pebble.openURL` | address of 8 M; `http`, `https` or `data` | refused; an address that can't be read opens nothing |
| `_Pebble.startupScriptHasLoaded` | address of 64 K | refused; only the app's own script is ever loaded, once |
| `_Pebble.getTimelineTokenAsync` | no arguments | |
| `_Pebble.logInterceptedSend` | no arguments | 1,000 log calls at once, then 100 a second, the rest is dropped |
| `_Pebble.privateFnConfirmReadySignal` | true or false | |
| `_Pebble.sendAppMessageString` | JSON of 256 K | -1; at most 128 messages wait for the watch, 32 of them sent and not answered |
| `_Pebble.privateLog` | text of 4,000 | cut; counts as a log call |
| `_Pebble.onConsoleLog` | level of 16, text and source of 4,000 | cut; counts as a log call |
| `_Pebble.onError` | text and source of 4,000, line, column | cut; counts as a log call |
| `_Pebble.onUnhandledRejection` | text of 4,000 | cut; counts as a log call |
| `_Pebble.getVersionCode` | no arguments | always 0, Core never wrote it |
| `_Pebble.signalAppScriptLoadedByBootstrap` | no arguments | |
| `_Pebble.getActivePebbleWatchInfo` | no arguments | |
| `_Pebble.shouldIntercept` | address of 8 M | false |
| `_Pebble.onIntercepted` | id of 1 K, address of 8 M, method of 32, body of 1 M or none | refused; with 16 M waiting for an answer, more get status 500; the timeline's address takes 1,000 at once, then 10 a second, and more get status 429 |
| `_Pebble.insertTimelinePin` | JSON of 64 K | refused; 1,000 at once, then 10 a second; 500 pins for each app, the oldest goes; 8 reminders for each pin; needs the permission |
| `_Pebble.deleteTimelinePin` | id of 1 K | refused; only the app's own pins |
| `_Pebble.subscribeToSource` | number, JSON of 64 K | refused; 64 at once; needs the source's permission |
| `_Pebble.unsubscribeSource` | number | refused |
| `_Pebble.invokeAction` | number, JSON of 1 M | refused; with 4 M waiting for an answer, more get an error; needs the action's permission |
| `_Pebble.enumeratePlugins` | no arguments | |
| `_Pebble.queryPermission` | number, name of 1 K | refused; only about the app itself |
| `_Pebble.configMessageReply` | number, JSON of 8 M | refused; an unknown number does nothing |
| `_Pebble.sendConfigMessage` | JSON of 8 M | refused; 16 wait for the page, more are dropped |

## Both script engines

| Function | Accepted | Otherwise |
| --- | --- | --- |
| `_localStorage.getLength` | no arguments | watchapp scripts only |
| `_localStorage.clear` | no arguments | |
| `_localStorage.getItem` | name of 5 M | no value |
| `_localStorage.key` | number | no name |
| `_localStorage.removeItem` | name of 5 M | |
| `_localStorage.setItem` | name and value, 5 M for the whole store and 4,096 names | `setItem` throws `QuotaExceededError`; a store that is over the limit can still shrink |
| `_PebbleGeo.getCurrentPosition` | number, three more numbers | refused; 16 at once, more get an error; needs the permission |
| `_PebbleGeo.watchPosition` | number, interval, accuracy | interval brought into 200 ms to a day; 8 at once; needs the permission |
| `_PebbleGeo.clearWatch` | number | an unknown one does nothing |
| `_PebbleGeo.getRequestCallbackID` | no arguments | |
| `_PebbleGeo.getWatchCallbackID` | no arguments | |
| `_WebSocketManager.createInstance` | address of 64 K, protocols of 1 K, headers of 64 K | throws; 16 sockets at once; needs the permission for the host |
| `_WebSocketManager.send` | number, text of 8 M | throws; the socket is closed when 64 messages or 8 MiB wait in it, or 32 MiB in all sockets |
| `_WebSocketManager.close` | number, code, reason | another code than 1000 or 3000 to 4999 becomes 1000, the reason is cut to 123 bytes |
| `_XMLHTTPRequestManager.getXHRInstanceID` | no arguments | |
| `_XMLHTTPRequestManager.open` | number, method of 32, address of 8 M, true or false, user and password of 1 K | throws; 256 opened, and 48 M of addresses, headers and bodies in all requests; the oldest unsent one goes first |
| `_XMLHTTPRequestManager.setRequestHeader` | number, name of 1 K, value of 64 K | throws; 128 headers; counts for the 48 M |
| `_XMLHTTPRequestManager.send` | number, type of 32, body of 16 M | throws; 64 running, more fail, and so does one without room in the 48 M; an answer over 8 MiB, sent or unpacked, fails; 32 MiB for all answers being read; a synchronous one ends after 30 seconds; needs the permission for the host |
| `_XMLHTTPRequestManager.abort` | number | an unknown one does nothing |

## Plugin scripts

| Function | Accepted | Otherwise |
| --- | --- | --- |
| `_JsBridge.respond` | number, JSON of 8 M | throws; an unknown number does nothing |
| `_JsBridge.log` | level of 16, text of 4,000 | cut; counts as a log call |
| `_JsBridge.configMessage` | JSON of 8 M | throws; 16 wait for the page, more are dropped |
| `_JsBridge.refreshSources` | JSON of 64 K, a list of names | throws; only the plugin's own sources |
| `_JsBridge.subscribeSource` | JSON of 64 K | throws; 8 at once |
| `_JsBridge.showNotification` | JSON of 64 K | throws; 20 notifications at once, then one every 3 seconds; needs the permission |
| `_JsBridge.insertTimelinePin` | JSON of 64 K | as `_Pebble.insertTimelinePin` |
| `_JsBridge.deleteTimelinePin` | id of 1 K | throws; only the plugin's own pins |
| `_PluginSecureStorageBridge.request` | number, JSON of 128 K | the promise is rejected |
| `_PluginFileSystemBridge.request` | number, JSON of 24 M | the promise is rejected |
| `_PluginSourcesBridge.request` | number, JSON of 64 K | the promise is rejected; needs the source's permission |
| `_PluginPermissionsBridge.request` | number, JSON of 2 K | the promise is rejected; only about the plugin itself |

Each of the last four works on 16 requests at a time and keeps 1,000 waiting, with 48 M of
text. A plugin's script has 20 seconds to come to its end when it starts.

Two of them stand for several operations. Each is refused by rejecting the promise.

| Operation | Accepted |
| --- | --- |
| `_PluginSecureStorageBridge.getItem` | name |
| `_PluginSecureStorageBridge.setItem` | name of 1 K, value of 64 K, 256 values |
| `_PluginSecureStorageBridge.removeItem` | name |
| `_PluginFileSystemBridge.grants` | nothing; lists only what the user gave this plugin |
| `_PluginFileSystemBridge.queryPermission` | entry, `read` or `readwrite` |
| `_PluginFileSystemBridge.getHandle` | entry the user gave this plugin, as for all that follow |
| `_PluginFileSystemBridge.stat` | path below the entry, without `..` |
| `_PluginFileSystemBridge.list` | path |
| `_PluginFileSystemBridge.read` | path of a file of at most 8 MiB, one at a time |
| `_PluginFileSystemBridge.write` | path, base64 of at most 8 MiB; needs write access |
| `_PluginFileSystemBridge.openWritable` | path; 16 open at once; needs write access |
| `_PluginFileSystemBridge.mkdir` | path; needs write access |
| `_PluginFileSystemBridge.remove` | path; needs write access |
| `_PluginFileSystemBridge.streamWrite` | open stream, text or base64; 8 MiB for each and 32 MiB for all |
| `_PluginFileSystemBridge.streamTruncate` | open stream, size within the same limits |
| `_PluginFileSystemBridge.streamClose` | open stream; write access is checked again |
| `_PluginFileSystemBridge.streamAbort` | open stream |

## Settings pages

A page talks to Orb through two listeners. Orb hears only the main document of the
page's own address, not a frame in it. A message is dropped when it is longer than 16 M,
when it is nested more than 32 deep, and after 5,000 messages at once, then 500 a second.
At most 64 calls are being answered at a time, and more get an error.

| Function | Accepted | Otherwise |
| --- | --- | --- |
| `_PebbleConfigNative.socket` | a command for `_WebSocketManager`, with its limits | an error |
| `_PebbleConfigNative.hello` | nothing | |
| `_PebbleConfigNative.targets` | nothing | |
| `_PebbleConfigNative.sendMessage` | name of one of the watchapp's own scripts, any JSON | an error |
| `_PebbleConfigNative.webSignIn` | `http` or `https` address, bare host, names of cookies | an error; only where Orb allows the app a sign-in |
| `_PebbleConfigNative.showFilePicker` | kind, mode, types | an error; the user picks |
| `_PebbleConfigNative.fileGrants` | nothing | an error where there is no plugin |
| `_PebbleConfigNative.revokeFileGrant` | id | an error |
| `_PebbleConfigNative.openUrl` | `http` or `https` address without tricks in the host, or a link to an app in the store | an error; the user is asked |
| `_OrbConfigStorage.set` | name and value, with the limits of `_localStorage` | ignored |
| `_OrbConfigStorage.remove` | name | ignored |
| `_OrbConfigStorage.clear` | nothing | ignored |

## What the browser itself offers

All watchapp scripts run in pages with the same origin and the same WebView profile. What
the browser keeps for an origin would be shared by all of them. Orb therefore takes
`indexedDB`, `caches`, Web SQL, the file systems, storage buckets, cookies,
`BroadcastChannel` and locks away before the watchapp's script runs
(`PkjsIsolationJs.kt`; `tools/test_pkjs_isolation.py` runs it in Chromium). Watchapps keep
their data in `localStorage`, which Orb holds separately for each. The plugin engine never
had these. Settings pages have a WebView profile for each watchapp.

The library that shows the settings page can give a page a bridge of its own. Orb does not
use it, and `BridgeInventoryTest` fails if that changes.

## What the limits do not cover

- `realm_guard.js` removes a frame as soon as it appears, but its own comment says that page
  code can reach a new frame for a moment. Two watchapps that both want to could pass data
  that way. The data of a watchapp that keeps to `localStorage` is not there.
- The WebView puts a script's text into the app's memory before Orb sees the call. The
  limits above come after that.
- The network library puts an incoming WebSocket message together before Orb sees it, and
  has no limit for it. The host has to be one the user has allowed.
- WebViews of the app can share one renderer process. A script that never stops keeps the
  others in that process waiting. Orb gives up on a plugin after 20 seconds. It does not
  notice a watchapp's script that hangs.
- All WebViews make their calls into the app on one thread. A synchronous request holds it
  for up to 30 seconds.
- These checks have not been measured on a phone. `tools/emulator/run.py` runs hostile calls and floods
  in the WebView of an Android emulator ([emulator-run.md](emulator-run.md)).
