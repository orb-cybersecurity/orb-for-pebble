package io.rebble.libpebblecommon.js

import android.webkit.JavascriptInterface
import io.rebble.libpebblecommon.io.rebble.libpebblecommon.js.WebViewJSLocalStorageInterface

/*
 * What a watchapp's JavaScript sees in the script runner's WebView. Each function here hands its
 * arguments to the BridgeGuard, which checks them against BRIDGE_CALLS, and only then calls Core's
 * own. Core's classes carry no @JavascriptInterface any more, so there is no way around this file.
 *
 * Every parameter that is an object can be null: JavaScript passes null for whatever it likes.
 * A refused call answers with a value of the right type, as the script expects one.
 */

internal class GuardedPebble(private val guard: BridgeGuard, private val pebble: PKJSInterface) {
    @JavascriptInterface
    fun showSimpleNotificationOnPebble(title: String?, notificationText: String?) =
        guard.run("Pebble", "showSimpleNotificationOnPebble", title, notificationText) { (title, text) ->
            pebble.showSimpleNotificationOnPebble(title.text(), text.text())
        }

    @JavascriptInterface
    fun getAccountToken(): String = guard.ask("Pebble", "getAccountToken", "") { pebble.getAccountToken() }

    @JavascriptInterface
    fun getWatchToken(): String = guard.ask("Pebble", "getWatchToken", "") { pebble.getWatchToken() }

    @JavascriptInterface
    fun showToast(toast: String?) = guard.run("Pebble", "showToast", toast) { (toast) -> pebble.showToast(toast.text()) }

    @JavascriptInterface
    fun openURL(url: String?): String = guard.ask("Pebble", "openURL", "", url) { (url) -> pebble.openURL(url as String) }
}

internal class GuardedPrivatePebble(
    private val guard: BridgeGuard,
    private val pebble: PrivatePKJSInterface,
    private val startupScriptLoaded: (String) -> Unit,
) {
    @JavascriptInterface
    fun startupScriptHasLoaded(data: String?) =
        guard.run(NAME, "startupScriptHasLoaded", data) { (data) -> startupScriptLoaded(data as String) }

    @JavascriptInterface
    fun getTimelineTokenAsync(): String = guard.ask(NAME, "getTimelineTokenAsync", "") { pebble.getTimelineTokenAsync() }

    @JavascriptInterface
    fun logInterceptedSend() = guard.run(NAME, "logInterceptedSend") { pebble.logInterceptedSend() }

    @JavascriptInterface
    fun privateFnConfirmReadySignal(success: Boolean) =
        guard.run(NAME, "privateFnConfirmReadySignal", success) { pebble.privateFnConfirmReadySignal(success) }

    /** -1 is Core's answer for a message that was not sent. */
    @JavascriptInterface
    fun sendAppMessageString(jsonAppMessage: String?): Int =
        guard.ask(NAME, "sendAppMessageString", -1, jsonAppMessage) { (json) -> pebble.sendAppMessageString(json as String) }

    @JavascriptInterface
    fun privateLog(message: String?) = guard.run(NAME, "privateLog", message) { (message) -> pebble.privateLog(message.text()) }

    @JavascriptInterface
    fun onConsoleLog(level: String?, message: String?, source: String?) =
        guard.run(NAME, "onConsoleLog", level, message, source) { (level, message, source) ->
            pebble.onConsoleLog(level.text(), message.text(), source as String?)
        }

    @JavascriptInterface
    fun onError(message: String?, source: String?, line: Double?, column: Double?) =
        guard.run(NAME, "onError", message, source, line, column) { (message, source, line, column) ->
            pebble.onError(message as String?, source as String?, line as Double, column as Double)
        }

    @JavascriptInterface
    fun onUnhandledRejection(reason: String?) =
        guard.run(NAME, "onUnhandledRejection", reason) { (reason) -> pebble.onUnhandledRejection(reason.text()) }

    /** Core never wrote this one: it throws. */
    @JavascriptInterface
    fun getVersionCode(): Int = guard.ask(NAME, "getVersionCode", 0) { pebble.getVersionCode() }

    @JavascriptInterface
    fun signalAppScriptLoadedByBootstrap() =
        guard.run(NAME, "signalAppScriptLoadedByBootstrap") { pebble.signalAppScriptLoadedByBootstrap() }

    @JavascriptInterface
    fun getActivePebbleWatchInfo(): String =
        guard.ask(NAME, "getActivePebbleWatchInfo", "{}") { pebble.getActivePebbleWatchInfo() }

    @JavascriptInterface
    fun shouldIntercept(url: String?): Boolean =
        guard.ask(NAME, "shouldIntercept", false, url) { (url) -> pebble.shouldIntercept(url as String) }

    @JavascriptInterface
    fun onIntercepted(callbackId: String?, url: String?, method: String?, body: String?) =
        guard.run(NAME, "onIntercepted", callbackId, url, method, body) { (callbackId, url, method, body) ->
            pebble.onIntercepted(callbackId as String, url as String, method as String, body as String?)
        }

    @JavascriptInterface
    fun insertTimelinePin(pinJson: String?) =
        guard.run(NAME, "insertTimelinePin", pinJson) { (json) -> pebble.insertTimelinePin(json as String) }

    @JavascriptInterface
    fun deleteTimelinePin(id: String?) =
        guard.run(NAME, "deleteTimelinePin", id) { (id) -> pebble.deleteTimelinePin(id as String) }

    @JavascriptInterface
    fun subscribeToSource(subscriptionId: Int, requestJson: String?) =
        guard.run(NAME, "subscribeToSource", subscriptionId, requestJson) { (id, json) ->
            pebble.subscribeToSource(id as Int, json as String)
        }

    @JavascriptInterface
    fun unsubscribeSource(subscriptionId: Int) =
        guard.run(NAME, "unsubscribeSource", subscriptionId) { (id) -> pebble.unsubscribeSource(id as Int) }

    @JavascriptInterface
    fun invokeAction(callId: Int, requestJson: String?) =
        guard.run(NAME, "invokeAction", callId, requestJson) { (id, json) -> pebble.invokeAction(id as Int, json as String) }

    @JavascriptInterface
    fun enumeratePlugins(): String = guard.ask(NAME, "enumeratePlugins", "[]") { pebble.enumeratePlugins() }

    @JavascriptInterface
    fun queryPermission(callId: Int, permission: String?) =
        guard.run(NAME, "queryPermission", callId, permission) { (id, permission) ->
            pebble.queryPermission(id as Int, permission as String)
        }

    @JavascriptInterface
    fun configMessageReply(requestId: Int, json: String?) =
        guard.run(NAME, "configMessageReply", requestId, json) { (id, json) -> pebble.configMessageReply(id as Int, json as String) }

    @JavascriptInterface
    fun sendConfigMessage(json: String?) =
        guard.run(NAME, "sendConfigMessage", json) { (json) -> pebble.sendConfigMessage(json as String) }

    private companion object {
        const val NAME = "_Pebble"
    }
}

internal class GuardedLocalStorage(private val guard: BridgeGuard, private val storage: WebViewJSLocalStorageInterface) {
    @JavascriptInterface
    fun getLength(): Int = guard.ask(NAME, "getLength", 0) { storage.getLength() }

    @JavascriptInterface
    fun clear() = guard.run(NAME, "clear") { storage.clear() }

    /** The value as JSON, so "null" is no value. */
    @JavascriptInterface
    fun getItem(key: String?): String = guard.ask(NAME, "getItem", "null", key) { (key) -> storage.getItem(key as String?) }

    @JavascriptInterface
    fun key(index: Double): String? = guard.ask(NAME, "key", null, index) { (index) -> storage.key(index as Double) }

    @JavascriptInterface
    fun removeItem(key: String?) = guard.run(NAME, "removeItem", key) { (key) -> storage.removeItem(key as String?) }

    /** False if there is no room; `localStorage.setItem` then throws, as a browser's does. */
    @JavascriptInterface
    fun setItem(key: String?, value: String?): Boolean =
        guard.ask(NAME, "setItem", false, key, value) { (key, value) -> storage.setItem(key as String?, value as String?) }

    private companion object {
        const val NAME = "_localStorage"
    }
}

internal class GuardedGeolocation(private val guard: BridgeGuard, private val geolocation: GeolocationInterface) {
    @JavascriptInterface
    fun getCurrentPosition(id: Double, maximumAgeMs: Double, timeoutMs: Double, highAccuracy: Double): Int =
        guard.ask(NAME, "getCurrentPosition", 0, id, maximumAgeMs, timeoutMs, highAccuracy) { (id, maximumAge, timeout, high) ->
            geolocation.getCurrentPosition((id as Int).toDouble(), maximumAge as Double, timeout as Double, high as Double)
        }

    @JavascriptInterface
    fun watchPosition(id: Double, interval: Double, highAccuracy: Double): Int =
        guard.ask(NAME, "watchPosition", 0, id, interval, highAccuracy) { (id, interval, high) ->
            geolocation.watchPosition((id as Int).toDouble(), interval as Double, high as Double)
        }

    @JavascriptInterface
    fun clearWatch(id: Int) =
        guard.run(NAME, "clearWatch", id) { (id) -> geolocation.clearWatch((id as Double).toInt()) }

    @JavascriptInterface
    fun getRequestCallbackID(): Int = guard.ask(NAME, "getRequestCallbackID", 0) { geolocation.getRequestCallbackID() }

    @JavascriptInterface
    fun getWatchCallbackID(): Int = guard.ask(NAME, "getWatchCallbackID", 0) { geolocation.getWatchCallbackID() }

    private companion object {
        const val NAME = "_PebbleGeo"
    }
}

private fun Any?.text(): String = this as String? ?: "null"

private fun <T> BridgeGuard.ask(owner: String, method: String, refused: T, vararg args: Any?, block: (List<Any?>) -> T): T =
    when (val answer = call(owner, method, args.asList(), block)) {
        is BridgeAnswer.Done -> answer.value
        else -> refused
    }

private fun BridgeGuard.run(owner: String, method: String, vararg args: Any?, block: (List<Any?>) -> Unit) {
    call(owner, method, args.asList(), block)
}
