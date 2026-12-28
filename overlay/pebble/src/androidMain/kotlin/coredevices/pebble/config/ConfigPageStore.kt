package coredevices.pebble.config

import android.webkit.WebView
import androidx.webkit.ScriptHandler
import androidx.webkit.WebViewCompat
import co.touchlab.kermit.Logger
import io.rebble.libpebblecommon.io.rebble.libpebblecommon.js.WebViewJSLocalStorageInterface
import io.rebble.libpebblecommon.js.ConfigPageGate
import kotlin.uuid.Uuid

/**
 * A watchapp's settings page and the settings it saved, for one visit to the page.
 *
 * Only the main document of the page's own origin gets them: that of the address the app gave, or
 * where that address redirected to. Main thread only.
 */
internal class ConfigPageStore(
    private val store: WebViewJSLocalStorageInterface,
    val document: ConfigPageDocument,
    val profile: ConfigPageProfile,
) {
    private val logger = Logger.withTag("ConfigStorage")
    private val visit = Uuid.random().toString()
    private var origin: String? = null
    private var script: String? = null
    private var startScript: ScriptHandler? = null
    private var guarded = false
    private val gate = ConfigPageGate()

    /** Before the page's own scripts, for every page of its origin. A data: page has no storage. */
    fun install(webView: WebView) {
        if (!guarded) {
            guarded = true
            WebViewCompat.addDocumentStartJavaScript(webView, configStorageGuardScript(visit), setOf("*"))
        }
        val expected = configPageOrigin(document.expectedUrl)
        if (expected == origin) return
        startScript?.remove()
        startScript = null
        origin = expected
        script = expected?.let { configStorageInstallScript(it, visit, saved(), WebViewJSLocalStorageInterface.INSTALL_JS) }
        script?.let { startScript = WebViewCompat.addDocumentStartJavaScript(webView, it, setOf(expected!!)) }
    }

    /** Also for the document that is already loading, if it is the page's: the script runs once in each. */
    fun installNow(webView: WebView) {
        install(webView)
        val current = script ?: return
        if (configPageMayRestoreStorage(origin, webView.url, true)) webView.evaluateJavascript(current, null)
    }

    fun write(message: String) {
        if (!gate.admits(message)) return logger.w("Storage write refused")
        when (val write = parseConfigStorageWrite(message)) {
            is ConfigStorageWrite.Set -> if (!store.setItem(write.key, write.value)) logger.w("The saved settings are full")
            is ConfigStorageWrite.Remove -> store.removeItem(write.key)
            ConfigStorageWrite.Clear -> store.clear()
            null -> logger.w("Malformed storage write ignored")
        }
    }

    private fun saved(): Map<String, String> = store.snapshot()
}
