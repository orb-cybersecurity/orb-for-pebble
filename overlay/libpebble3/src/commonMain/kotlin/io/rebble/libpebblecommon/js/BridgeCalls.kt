package io.rebble.libpebblecommon.js

import io.rebble.libpebblecommon.js.BridgeLimits.HUGE
import io.rebble.libpebblecommon.js.BridgeLimits.LARGE
import io.rebble.libpebblecommon.js.BridgeLimits.NAME
import io.rebble.libpebblecommon.js.BridgeLimits.SMALL

/** Every limit on what a watchapp's or a plugin's JavaScript can ask of Orb. docs/js-bridge.md explains them. */
internal object BridgeLimits {
    /** Text lengths, in characters. */
    const val NAME = 1_024
    const val SMALL = 65_536
    const val LARGE = 1_048_576
    const val HUGE = 8 * 1_048_576
    const val LOG_LINE = 4_000

    /** The JSON a call may carry is nested no deeper than this: parsing and printing it recurse. */
    const val JSON_DEPTH = 32

    /** Work a session has started and that is not finished: requests, subscriptions, prompts. */
    const val RUNNING_JOBS = 512
    /** Scripts waiting to run in the page, in characters. */
    const val QUEUED_SCRIPT = 32 * 1_048_576

    const val OPEN_REQUESTS = 256
    const val RUNNING_REQUESTS = 64
    const val REQUEST_HEADERS = 128
    /** Addresses, headers and bodies of a session's open and running requests, in characters. */
    const val REQUEST_CHARS_IN_ALL = 48L * 1_048_576
    /** A response, as sent and unpacked. */
    const val RESPONSE_BYTES = 8 * 1_048_576
    /** All the responses of a session that are being read. */
    const val RESPONSE_BYTES_IN_ALL = 32L * 1_048_576
    /** An answer written as the script that hands it over, in characters. */
    const val ANSWER_CHARS = 24 * 1_048_576
    /** A synchronous request holds up the script, and every other script's calls into Orb. */
    const val SYNC_REQUEST_SECONDS = 30

    const val SOCKET_QUEUED_BYTES = 8L * 1_048_576
    const val SOCKET_QUEUED_BYTES_IN_ALL = 32L * 1_048_576
    const val SOCKET_CLOSE_REASON_BYTES = 123

    const val STORED_CHARS = 5L * 1_048_576
    const val STORED_KEYS = 4_096

    const val WAITING_APP_MESSAGES = 128
    const val SUBSCRIPTIONS = 64
    const val POSITION_REQUESTS = 16
    /** What a session's calls of actions carry while they wait, and its requests that Orb answers itself. */
    const val ACTION_CHARS = 4L * 1_048_576
    const val INTERCEPTED_CHARS = 16L * 1_048_576

    const val PINS_PER_APP = 500
    const val REMINDERS_PER_PIN = 8
    const val PERMISSION_ROWS = 500

    /** A plugin's calls that are answered later: waiting, worked on at once, and the text they carry. */
    const val PROMISES = 1_000
    const val PROMISES_AT_ONCE = 16
    const val PROMISE_CHARS = 48L * 1_048_576
    const val SECRETS = 256
    const val FILE_BYTES = 8L * 1_048_576
    const val OPEN_FILE_STREAMS = 16
    const val FILE_STREAM_BYTES_IN_ALL = 32L * 1_048_576

    const val CONFIG_MESSAGE = 16 * 1_048_576
    /** The arguments of one call of the plugin engine, together, as JSON. */
    const val CALL_CHARS = 64 * 1_048_576
}

/** What one argument of a bridge call may be. */
internal sealed interface BridgeArg {
    /**
     * Text of at most [max] characters. Numbers and booleans count as their text, as they always
     * have. A longer text is refused, or cut where [cut] says that a part of it is still of use.
     */
    data class Text(val max: Int, val cut: Boolean = false, val optional: Boolean = false, val json: Boolean = false) : BridgeArg

    /** A whole number from 0, such as the script's own id of a call. */
    data object Id : BridgeArg

    /** A number brought into [min]..[max]. NaN and a missing one become [missing]. */
    data class Number(val min: Double, val max: Double, val missing: Double?) : BridgeArg

    data object Flag : BridgeArg
}

/** Calls that share an allowance: [burst] at once, then [perSecond]. */
internal enum class BridgeRate(val burst: Int, val perSecond: Double) {
    Logs(1_000, 100.0),
    /** Counted for each app where notifications are made, since pins and requests bring them as well. */
    Notifications(20, 1.0 / 3),
    Toasts(5, 0.5),
    Pins(1_000, 10.0),
    PageCalls(5_000, 500.0),
}

internal class BridgeCall(vararg val args: BridgeArg, val rate: BridgeRate? = null)

private fun text(max: Int) = BridgeArg.Text(max)
private fun optional(max: Int) = BridgeArg.Text(max, optional = true)
private fun cut(max: Int) = BridgeArg.Text(max, cut = true, optional = true)
private fun json(max: Int) = BridgeArg.Text(max, json = true)
private val id = BridgeArg.Id
private val flag = BridgeArg.Flag
private val milliseconds = BridgeArg.Number(-1.0, 1e12, missing = -1.0)
private val interval = BridgeArg.Number(200.0, 86_400_000.0, missing = 500.0)
private val yesOrNo = BridgeArg.Number(0.0, 1.0, missing = 0.0)

private val GEOLOCATION = mapOf(
    "getCurrentPosition" to BridgeCall(id, milliseconds, milliseconds, yesOrNo),
    "watchPosition" to BridgeCall(id, interval, yesOrNo),
    // Scripts clear a watch they never had, too.
    "clearWatch" to BridgeCall(BridgeArg.Number(-1.0, Int.MAX_VALUE.toDouble(), missing = -1.0)),
    "getRequestCallbackID" to BridgeCall(),
    "getWatchCallbackID" to BridgeCall(),
)

private val LOCAL_STORAGE = mapOf(
    "getLength" to BridgeCall(),
    "clear" to BridgeCall(),
    "getItem" to BridgeCall(optional(BridgeLimits.STORED_CHARS.toInt())),
    "key" to BridgeCall(BridgeArg.Number(-1.0, 1e9, missing = 0.0)),
    "removeItem" to BridgeCall(optional(BridgeLimits.STORED_CHARS.toInt())),
    "setItem" to BridgeCall(optional(BridgeLimits.STORED_CHARS.toInt()), optional(BridgeLimits.STORED_CHARS.toInt())),
)

private fun promises(max: Int) = mapOf("request" to BridgeCall(id, json(max)))

/**
 * Every function JavaScript can call, by the name of the object it sees, with what each argument
 * may be. A call that is not listed is refused. BridgeInventoryTest holds this list against the
 * code, against the table in docs/js-bridge.md and against the hostile calls the tests make.
 */
internal val BRIDGE_CALLS: Map<String, Map<String, BridgeCall>> = mapOf(
    "Pebble" to mapOf(
        "showSimpleNotificationOnPebble" to BridgeCall(cut(NAME), cut(10_000)),
        "getAccountToken" to BridgeCall(),
        "getWatchToken" to BridgeCall(),
        "showToast" to BridgeCall(cut(500), rate = BridgeRate.Toasts),
        // A settings page can be a data: URL with the whole page in it.
        "openURL" to BridgeCall(text(HUGE)),
    ),
    "_Pebble" to mapOf(
        "startupScriptHasLoaded" to BridgeCall(text(SMALL)),
        "getTimelineTokenAsync" to BridgeCall(),
        "logInterceptedSend" to BridgeCall(rate = BridgeRate.Logs),
        "privateFnConfirmReadySignal" to BridgeCall(flag),
        "sendAppMessageString" to BridgeCall(json(262_144)),
        "privateLog" to BridgeCall(cut(BridgeLimits.LOG_LINE), rate = BridgeRate.Logs),
        "onConsoleLog" to BridgeCall(cut(16), cut(BridgeLimits.LOG_LINE), cut(BridgeLimits.LOG_LINE), rate = BridgeRate.Logs),
        "onError" to BridgeCall(
            cut(BridgeLimits.LOG_LINE), cut(BridgeLimits.LOG_LINE),
            BridgeArg.Number(0.0, 1e9, missing = 0.0), BridgeArg.Number(0.0, 1e9, missing = 0.0),
            rate = BridgeRate.Logs,
        ),
        "onUnhandledRejection" to BridgeCall(cut(BridgeLimits.LOG_LINE), rate = BridgeRate.Logs),
        "getVersionCode" to BridgeCall(),
        "signalAppScriptLoadedByBootstrap" to BridgeCall(),
        "getActivePebbleWatchInfo" to BridgeCall(),
        "shouldIntercept" to BridgeCall(text(HUGE)),
        "onIntercepted" to BridgeCall(text(NAME), text(HUGE), text(32), optional(LARGE)),
        "insertTimelinePin" to BridgeCall(json(SMALL), rate = BridgeRate.Pins),
        "deleteTimelinePin" to BridgeCall(text(NAME), rate = BridgeRate.Pins),
        "subscribeToSource" to BridgeCall(id, json(SMALL)),
        "unsubscribeSource" to BridgeCall(id),
        "invokeAction" to BridgeCall(id, json(LARGE)),
        "enumeratePlugins" to BridgeCall(),
        "queryPermission" to BridgeCall(id, text(NAME)),
        "configMessageReply" to BridgeCall(id, json(HUGE)),
        "sendConfigMessage" to BridgeCall(json(HUGE)),
    ),
    "_localStorage" to LOCAL_STORAGE,
    "_PebbleGeo" to GEOLOCATION,
    "_WebSocketManager" to mapOf(
        "createInstance" to BridgeCall(text(SMALL), optional(NAME), optional(SMALL), BridgeArg.Number(1.0, 2e9, missing = null)),
        "send" to BridgeCall(id, text(HUGE), flag),
        "close" to BridgeCall(id, BridgeArg.Number(0.0, 65_535.0, missing = 1000.0), cut(NAME)),
    ),
    "_XMLHTTPRequestManager" to mapOf(
        "getXHRInstanceID" to BridgeCall(),
        // A data: URL is as long as what it holds.
        "open" to BridgeCall(id, text(32), text(HUGE), flag, optional(NAME), optional(NAME)),
        "setRequestHeader" to BridgeCall(id, text(NAME), optional(SMALL)),
        "send" to BridgeCall(id, optional(32), optional(2 * HUGE), flag),
        "abort" to BridgeCall(id),
    ),
    "_JsBridge" to mapOf(
        "respond" to BridgeCall(id, json(HUGE)),
        "log" to BridgeCall(cut(16), cut(BridgeLimits.LOG_LINE), rate = BridgeRate.Logs),
        "configMessage" to BridgeCall(json(HUGE)),
        "refreshSources" to BridgeCall(json(SMALL)),
        "subscribeSource" to BridgeCall(json(SMALL)),
        "showNotification" to BridgeCall(json(SMALL)),
        "insertTimelinePin" to BridgeCall(json(SMALL), rate = BridgeRate.Pins),
        "deleteTimelinePin" to BridgeCall(text(NAME), rate = BridgeRate.Pins),
    ),
    "_PluginSecureStorageBridge" to promises(2 * SMALL),
    // A file crosses as text or base64, inside the request.
    "_PluginFileSystemBridge" to promises(3 * HUGE),
    "_PluginSourcesBridge" to promises(SMALL),
    "_PluginPermissionsBridge" to promises(2 * NAME),
)
