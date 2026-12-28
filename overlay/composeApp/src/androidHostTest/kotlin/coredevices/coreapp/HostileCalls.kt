package coredevices.coreapp

/** A call with arguments no honest script would use, and whether Orb takes it. */
internal class Hostile(val taken: Boolean, val args: List<Any?>)

private fun refused(vararg args: Any?) = Hostile(taken = false, args.asList())

/** Harmless after all: cut, brought into range, or about nothing that exists. */
private fun taken(vararg args: Any?) = Hostile(taken = true, args.asList())

private const val K = 1_024
private const val M = 1_048_576

/** Longer than the longest text any function takes, and than each one's own limit by one. */
private fun long(limit: Int) = "x".repeat(limit + 1)
private fun longJson(limit: Int) = "\"" + "x".repeat(limit) + "\""
private val DEEP = "[".repeat(100_000)
private val DEEP_BY_ONE = "[".repeat(33) + "]".repeat(33)
private const val ODD = "\u0000\uD800\u202E'\"\\</script>\n"
private val NAN = Double.NaN
private val ENDLESS = Double.POSITIVE_INFINITY

/** For a function that takes a number of the script's own, and then [json]. */
private fun numbered(limit: Int) = arrayOf(
    refused(-1, "{}"), refused(1, null), refused(1, longJson(limit)), refused(1, DEEP), refused(1, DEEP_BY_ONE), taken(0, ODD),
)

private fun json(limit: Int) =
    listOf(refused(null), refused(longJson(limit)), refused(DEEP), refused(DEEP_BY_ONE), taken(ODD), taken(""), taken("null"))

private val POSITION = listOf(
    refused(-1.0, 0.0, 0.0, 0.0), refused(NAN, 0.0, 0.0, 0.0), refused(1e300, 0.0, 0.0, 0.0),
    taken(1.0, NAN, NAN, NAN), taken(1.0, ENDLESS, ENDLESS, ENDLESS), taken(1.0, -ENDLESS, -1e300, -1.0),
)
private val WATCH = listOf(
    refused(-1.0, 200.0, 0.0), refused(NAN, 200.0, 0.0), refused(ENDLESS, 200.0, 0.0),
    taken(1.0, NAN, 0.0), taken(1.0, ENDLESS, 1.0), taken(1.0, -5.0, NAN), taken(1.0, 0.0, 0.0),
)

/** For functions without arguments. Too many of them, or one after the end, is tried on every function. */
private val NOTHING = listOf(taken())

/**
 * At least one for every function JavaScript can call; BridgeInventoryTest makes each of these calls
 * on what Orb hands to the WebView. Numbers and text arrive the way a WebView passes them on.
 */
internal val HOSTILE_CALLS: Map<String, List<Hostile>> = mapOf(
    "Pebble.showSimpleNotificationOnPebble" to listOf(taken(null, null), taken(long(5 * M), long(5 * M)), taken(ODD, ODD)),
    "Pebble.getAccountToken" to NOTHING,
    "Pebble.getWatchToken" to NOTHING,
    "Pebble.showToast" to listOf(taken(null), taken(long(5 * M)), taken(ODD)),
    "Pebble.openURL" to listOf(refused(null), refused(long(8 * M)), taken("javascript:alert(1)"), taken("http://[::"), taken(ODD)),

    "_Pebble.startupScriptHasLoaded" to listOf(refused(null), refused(long(64 * K)), taken("mailto:x"), taken("file:///x?params=$DEEP_BY_ONE")),
    "_Pebble.getTimelineTokenAsync" to NOTHING,
    "_Pebble.logInterceptedSend" to NOTHING,
    "_Pebble.privateFnConfirmReadySignal" to listOf(taken(true), taken(false)),
    "_Pebble.sendAppMessageString" to listOf(refused(null), refused(longJson(256 * K)), refused(DEEP), refused(DEEP_BY_ONE), taken("{}")),
    "_Pebble.privateLog" to listOf(taken(null), taken(long(5 * M)), taken(ODD)),
    "_Pebble.onConsoleLog" to listOf(taken(null, null, null), taken(long(5 * M), long(5 * M), "\n".repeat(M)), taken(ODD, ODD, ODD)),
    "_Pebble.onError" to listOf(taken(null, null, null, null), taken(long(5 * M), long(5 * M), NAN, ENDLESS), taken(ODD, ODD, -1.0, -ENDLESS)),
    "_Pebble.onUnhandledRejection" to listOf(taken(null), taken(long(5 * M)), taken(ODD)),
    "_Pebble.getVersionCode" to NOTHING,
    "_Pebble.signalAppScriptLoadedByBootstrap" to NOTHING,
    "_Pebble.getActivePebbleWatchInfo" to NOTHING,
    "_Pebble.shouldIntercept" to listOf(refused(null), refused(long(8 * M)), taken(ODD), taken("http://[::")),
    "_Pebble.onIntercepted" to listOf(
        refused(null, "https://a.com", "GET", null), refused("1", null, "GET", null), refused("1", "https://a.com", null, null),
        refused(long(K), "https://a.com", "GET", null), refused("1", "https://a.com", long(32), null),
        refused("1", "https://a.com", "PUT", long(M)), taken(ODD, ODD, ODD, ODD),
    ),
    "_Pebble.insertTimelinePin" to json(64 * K),
    "_Pebble.deleteTimelinePin" to listOf(refused(null), refused(long(K)), taken(ODD), taken("../../x")),
    "_Pebble.subscribeToSource" to listOf(*numbered(64 * K), taken(1, "[]"), taken(1, """{"category":1,"item":{}}""")),
    "_Pebble.unsubscribeSource" to listOf(refused(-1), taken(Int.MAX_VALUE)),
    "_Pebble.invokeAction" to listOf(*numbered(M), taken(1, """{"plugin":"x","action":"y","timeoutMs":-9223372036854775808}""")),
    "_Pebble.enumeratePlugins" to NOTHING,
    "_Pebble.queryPermission" to listOf(refused(-1, "Location"), refused(1, null), refused(1, long(K)), taken(1, ODD)),
    "_Pebble.configMessageReply" to listOf(*numbered(8 * M)),
    "_Pebble.sendConfigMessage" to json(8 * M),

    "_localStorage.getLength" to NOTHING,
    "_localStorage.clear" to NOTHING,
    "_localStorage.getItem" to listOf(taken(null), refused(long(5 * M)), taken(ODD)),
    "_localStorage.key" to listOf(taken(NAN), taken(-1.0), taken(ENDLESS), taken(null)),
    "_localStorage.removeItem" to listOf(taken(null), refused(long(5 * M)), taken(ODD)),
    "_localStorage.setItem" to listOf(taken(null, null), refused("a", long(5 * M)), refused(long(5 * M), "a"), taken(ODD, ODD)),

    "_PebbleGeo.getCurrentPosition" to POSITION,
    "_PebbleGeo.watchPosition" to WATCH,
    "_PebbleGeo.clearWatch" to listOf(taken(-1), taken(Int.MAX_VALUE), taken(0)),
    "_PebbleGeo.getRequestCallbackID" to NOTHING,
    "_PebbleGeo.getWatchCallbackID" to NOTHING,

    "_WebSocketManager.createInstance" to listOf(
        refused(), refused(null, "", ""), refused(long(64 * K), "", ""), refused("wss://a.com", long(K), ""),
        refused("wss://a.com", "", long(64 * K)), refused("wss://a.com", "", "", "seven"), refused("wss://a.com", "", "", 1.0, "more"),
        taken("http://[::", null, "not json"),
    ),
    "_WebSocketManager.send" to listOf(
        refused(), refused(null, "x", false), refused("1", "x", false), refused(NAN, "x", false), refused(-1.0, "x", false),
        refused(1.0, null, false), refused(1.0, long(8 * M), false), taken(99.0, "x", null), taken(99.0, "not base64!", true),
    ),
    "_WebSocketManager.close" to listOf(
        refused(), refused(null, 1000.0, ""), refused(1.0, "code", ""), taken(99.0, NAN, null), taken(99.0, -1.0, long(5 * M)),
    ),
    "_XMLHTTPRequestManager.getXHRInstanceID" to listOf(taken(), refused(1.0)),
    "_XMLHTTPRequestManager.open" to listOf(
        refused(), refused(null, "GET", "https://a.com", true, "", ""), refused(ENDLESS, "GET", "https://a.com", true, "", ""),
        refused(1.0, null, "https://a.com", true, "", ""), refused(1.0, long(32), "https://a.com", true, "", ""),
        refused(1.0, "GET", null, true, "", ""), refused(1.0, "GET", long(8 * M), true, "", ""),
        refused(1.0, "GET", "https://a.com", true, long(K), ""), refused(1.0, "GET", "https://a.com", true, "", long(K)),
        taken(1.0, "G\r\nX: y", "http://[::", null, null, null),
    ),
    "_XMLHTTPRequestManager.setRequestHeader" to listOf(
        refused(), refused(1.0, null, "x"), refused(1.0, long(K), "x"), refused(1.0, "X", long(64 * K)), taken(99.0, "X\r\nY", null),
    ),
    "_XMLHTTPRequestManager.send" to listOf(
        refused(), refused("1", "", null, false), refused(1.0, long(32), null, false), refused(1.0, "", long(16 * M), false),
        taken(99.0, null, null, null), taken(98.0, "no such type", "not base64!", false),
    ),
    "_XMLHTTPRequestManager.abort" to listOf(refused(), refused(NAN), refused("x"), taken(99.0)),

    "_JsBridge.respond" to listOf(refused(), *numbered(8 * M), refused("1", "{}")),
    "_JsBridge.log" to listOf(taken(), taken(long(5 * M), long(5 * M)), refused("a", "b", "c"), taken(ODD, ODD)),
    "_JsBridge.configMessage" to json(8 * M),
    "_JsBridge.refreshSources" to listOf(refused(), refused(longJson(64 * K)), refused(DEEP), taken("[]"), taken("""["../x"]""")),
    "_JsBridge.subscribeSource" to listOf(refused(), refused(longJson(64 * K)), refused(DEEP), taken("""{"category":"a","item":"b"}""")),
    "_JsBridge.showNotification" to json(64 * K),
    "_JsBridge.insertTimelinePin" to json(64 * K),
    "_JsBridge.deleteTimelinePin" to listOf(refused(), refused(long(K)), taken(ODD)),
    "_PluginSecureStorageBridge.request" to listOf(refused(), *numbered(128 * K), taken(1.0, """{"operation":{}}""")),
    "_PluginFileSystemBridge.request" to listOf(refused(), *numbered(24 * M), taken(1.0, """{"operation":[]}""")),
    "_PluginSourcesBridge.request" to listOf(refused(), *numbered(64 * K), taken(1.0, """{"category":[],"item":null}""")),
    "_PluginPermissionsBridge.request" to listOf(refused(), *numbered(2 * K), taken(1.0, """{"key":[]}""")),
)

private fun call(method: String, message: String) = """{"id":1,"method":"$method","message":$message}"""

/** What a settings page may send, by the function it stands for. Whole messages, as the listeners get them. */
internal val HOSTILE_MESSAGES: Map<String, List<String>> = mapOf(
    "_PebbleConfigNative.socket" to listOf(
        call("socket", "null"), call("socket", "[]"), call("socket", """{"document":"","method":"send","args":[]}"""),
        call("socket", """{"document":"d","method":"toString","args":[]}"""),
        call("socket", """{"document":"d","method":"createInstance","args":[[]]}"""),
        call("socket", """{"document":"d","method":"createInstance","args":[null,"",""]}"""),
    ),
    "_PebbleConfigNative.hello" to listOf(call("hello", DEEP_BY_ONE), """{"id":1e99,"method":"hello"}""", """{"id":null,"method":"hello"}"""),
    "_PebbleConfigNative.targets" to listOf(call("targets", DEEP), """{"method":"targets"}"""),
    "_PebbleConfigNative.sendMessage" to listOf(
        """{"id":1,"method":"sendMessage","target":"nobody","message":1}""",
        """{"id":1,"method":"sendMessage","target":"failing","message":1}""",
        """{"id":1,"method":"sendMessage","target":"failing","message":$DEEP}""",
    ),
    "_PebbleConfigNative.webSignIn" to listOf(
        call("webSignIn", "null"), call("webSignIn", """{"url":"javascript:x","cookies":["a"],"domain":"a.com"}"""),
        call("webSignIn", """{"url":"https://a.com","cookies":["a"],"domain":"a.com/b"}"""),
        call("webSignIn", """{"url":"https://a.com","cookies":["a"],"domain":"a.com"}"""),
    ),
    "_PebbleConfigNative.showFilePicker" to listOf(
        call("showFilePicker", "null"), call("showFilePicker", """{"kind":"socket"}"""), call("showFilePicker", """{"kind":"file"}"""),
    ),
    "_PebbleConfigNative.fileGrants" to listOf(call("fileGrants", "{}")),
    "_PebbleConfigNative.revokeFileGrant" to listOf(
        call("revokeFileGrant", "null"), call("revokeFileGrant", """{"id":{}}"""), call("revokeFileGrant", """{"id":"theirs"}"""),
    ),
    "_PebbleConfigNative.openUrl" to listOf(
        call("openUrl", "null"), call("openUrl", "\"file:///etc/passwd\""), call("openUrl", "\"https://good.com@evil.com\""),
        call("openUrl", "\"https://[::\""), call("openUrl", "\"https://a.com\""),
    ),
    "_OrbConfigStorage.set" to listOf("""["set","a"]""", """["set","a",{}]""", """["set",null,null]""", """["set","a","${long(5 * M)}"]"""),
    "_OrbConfigStorage.remove" to listOf("""["remove"]""", """["remove",[]]""", """["remove","a","b"]"""),
    "_OrbConfigStorage.clear" to listOf("""["clear","a"]""", """{"0":"clear"}""", DEEP, "clear"),
)
