package coredevices.pebble.config

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * The WebViews of an app can share a renderer process. When one dies, Android asks the client of
 * every WebView that used it, and ends the app unless each of them answers `true`.
 *
 * This reads the sources that go into the Android app. It kills no renderer process, so it shows
 * that every client answers and what the code then does, and not how a phone behaves.
 */
class WebViewRendererGoneTest {
    private val root = File("..")
    private val code: Map<String, String> = listOf("libpebble3", "pebble", "util", "composeApp", "androidApp")
        .flatMap { module -> File(root, "$module/src").listFiles().orEmpty().toList() }
        .filter { it.isDirectory && !it.name.startsWith("ios") && !it.name.endsWith("Test") }
        .flatMap { set -> set.walkTopDown().filter { it.isFile && (it.extension == "kt" || it.extension == "java") }.toList() }
        .associate { it.relativeTo(root).invariantSeparatorsPath to it.readText() }

    private val js = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js"
    private val engine = "$js/JsEngine.android.kt"
    private val runner = "$js/WebViewJsRunner.kt"
    private val signIn = "pebble/src/androidMain/kotlin/coredevices/pebble/config/WebSignIn.android.kt"
    private val page = "pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt"
    private val screen = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt"

    private val client = Regex("""\b(?:Accompanist)?WebViewClient(?:Compat)?\(|::(?:Accompanist)?WebViewClient(?:Compat)?\b(?!::)""")
    private val handler = "override fun onRenderProcessGone("

    /** The bodies of the handlers in [text], each from its `{` to the `}` that closes it. */
    private fun handlers(text: String): List<String> = Regex(Regex.escape(handler)).findAll(text).map { found ->
        val open = text.indexOf('{', text.indexOf("): Boolean", found.range.last))
        var depth = 0
        var end = open
        while (true) {
            if (text[end] == '{') depth++
            if (text[end] == '}' && --depth == 0) break
            end++
        }
        text.substring(open + 1, end)
    }.toList()

    @Test fun webViewClientsAreMadeInFourPlacesOnly() {
        val made = code.mapValues { client.findAll(it.value).count() }.filterValues { it > 0 }
        assertEquals(mapOf(engine to 1, runner to 1, signIn to 1, page to 1), made)
        // The patterns do see what they are for.
        assertEquals(1, client.findAll("webViewClient = object : WebViewClient() {").count())
        assertEquals(1, client.findAll("client = object : AccompanistWebViewClient() {").count())
        assertEquals(1, client.findAll("class Mine : WebViewClient() {").count())
        assertEquals(1, client.findAll("view.webViewClient = WebViewClientCompat()").count())
        assertEquals(1, client.findAll("val makeClient = ::WebViewClient").count())
        assertEquals(0, client.findAll("view.setWebViewClient(own)").count())
        // Under another name they would not be seen above.
        val renamed = Regex("""\bimport\s+[\w.]*WebViewClient(?:Compat)?\s+as\b|\btypealias\s+\w+\s*=\s*[\w.]*WebViewClient(?:Compat)?\b""")
        assertEquals(emptySet(), code.filterValues { renamed.containsMatchIn(it) }.keys)
        assertTrue(renamed.containsMatchIn("import android.webkit.WebViewClient as Client"))
        assertTrue(renamed.containsMatchIn("typealias Client = android.webkit.WebViewClient"))
    }

    /** A WebView without a client of Orb's would get the default answer, which ends the app. */
    @Test fun everyWebViewGetsOneOfThoseClients() {
        assertTrue("        view.webViewClient = object : WebViewClient() {\n" in code.getValue(engine))
        assertTrue("    private val webViewClient = object : WebViewClient() {\n" in code.getValue(runner))
        assertTrue("            it.webViewClient = webViewClient\n" in code.getValue(runner))
        // In createWebView(), so for the sign-in's pop-ups too.
        val created = code.getValue(signIn).substringAfter("    private fun createWebView(): WebView = WebView(activity).apply {\n")
            .substringBefore("\n    }\n")
        assertTrue("        webViewClient = object : WebViewClient() {\n" in created)
        // The settings page gets its client from the screen, which never leaves it out on Android.
        val params = code.getValue(page).substringAfter("internal actual fun rememberPlatformWebViewParams(").substringBefore("\n}\n")
        assertTrue("        PlatformWebViewParams(\n            client = object : AccompanistWebViewClient() {\n" in params)
        assertTrue("return null" !in params)
        val composable = code.getValue(screen).substringAfter("                    WebView(\n").substringBefore("\n                    )\n")
        assertTrue("platformWebViewParams = platformParams," in composable)
    }

    @Test fun everyClientAnswersThatItDealtWithIt() {
        for (file in listOf(engine, runner, signIn, page)) {
            val bodies = handlers(code.getValue(file))
            assertEquals(1, bodies.size, file)
            val answers = Regex("""\breturn(?:@\w+)?\s+(\S+)""").findAll(bodies.single()).map { it.groupValues[1] }.toList()
            assertEquals(listOf("true"), answers, file)
        }
        assertEquals(setOf(engine, runner, signIn, page), code.filterValues { handler in it }.keys)
    }

    @Test fun thePluginEngineStops() {
        val body = handlers(code.getValue(engine)).single()
        assertTrue("if (webView === view) webView = null\n" in body)
        assertTrue("post { view.destroy() }\n" in body)
        // Nothing waits for an answer that can't come any more.
        assertTrue("unanswered.toList().forEach { if (it.isActive) it.resume(Unit) }\n" in body)
        assertTrue("if (cont.isActive) cont.resumeWithException(IllegalStateException(" in body)
        val eval = code.getValue(engine).substringAfter("private suspend fun WebView.evalSuspend(js: String) {\n").substringBefore("\n    }\n")
        assertTrue(eval.trimStart().startsWith("// Stopped, or the renderer is gone: this view would never answer.\n        if (webView !== this) return\n"))
        assertTrue("unanswered += cont\n" in eval)
    }

    @Test fun theScriptRunnerIsNoLongerReadyAndLetsGoOfItsView() {
        val body = handlers(code.getValue(runner)).single()
        assertTrue("_readyState.value = false\n" in body)
        assertTrue("pageLoaded.complete(false)\n" in body)
        assertTrue("webView = null\n" in body)
        assertTrue("post { dead.destroy() }\n" in body)
    }

    @Test fun theSignInEndsAsIfCancelled() {
        assertTrue("handler.post { cancel() }\n" in handlers(code.getValue(signIn)).single())
        val cancel = code.getValue(signIn).substringAfter("    private fun cancel() {\n").substringBefore("\n    }\n")
        assertTrue("onCancelled()" in cancel)
        // Which destroys every page of the sign-in.
        val dispose = code.getValue(signIn).substringAfter("    fun dispose() {\n").substringBefore("\n    }\n")
        assertTrue("page.destroy()" in dispose)
    }

    @Test fun theSettingsPageCloses() {
        assertTrue("rendererGone.value()\n" in handlers(code.getValue(page)).single())
        assertTrue("    val rendererGone = rememberUpdatedState(onRendererGone)\n" in code.getValue(page))
        val common = code.getValue(screen)
        assertTrue("        val platformParams = rememberPlatformWebViewParams(mayLoad) { rendererGone = true }\n" in common)
        assertTrue("            if (rendererGone) withContext(Dispatchers.Main) { coreNav.goBack() }\n" in common)
        // The dead view leaves the screen, and leaving destroys it.
        assertTrue("                } else if (!rendererGone) {\n                    WebView(\n" in common)
        assertTrue("onDispose = { closeConfigPageNetwork(it) }" in common)
        val close = code.getValue(page).substringAfter("internal actual fun closeConfigPageNetwork(").substringBefore("\n}\n")
        assertTrue("store.profile.destroy(webView)" in close)
    }
}
