package coredevices.pebble.config

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * Reads the sources that go into the Android app. It runs no WebView, so it shows what the code
 * says and not what a WebView on a phone then does.
 */
class WebViewSettingsTest {
    private val root = File("..")

    /** Every module of the build, without the iOS and the test source sets. */
    private val sources: Map<String, String> = run {
        fun folders(of: File): List<File> = of.listFiles().orEmpty().filter { it.isDirectory }
        fun built(set: File) = !set.name.startsWith("ios") && !set.name.endsWith("Test")
        val modules = (folders(root) + folders(File(root, "orb"))).filter { File(it, "src").isDirectory }
        val sets = modules.flatMap { folders(File(it, "src")) }.filter(::built)
        sets.flatMap { set -> set.walkTopDown().filter { it.isFile }.toList() }
            .associate { it.relativeTo(root).invariantSeparatorsPath to it }
            .filterKeys { it.endsWith(".kt") || it.endsWith(".java") || it.endsWith(".xml") }
            .mapValues { it.value.readText() }
    }
    private val code = sources.filterKeys { !it.endsWith(".xml") }

    private val js = "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js"
    private val engine = "$js/JsEngine.android.kt"
    private val runner = "$js/WebViewJsRunner.kt"
    private val shared = "$js/WebViewSettings.kt"
    private val signIn = "pebble/src/androidMain/kotlin/coredevices/pebble/config/WebSignIn.android.kt"
    private val page = "pebble/src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt"
    private val screen = "pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt"

    private fun count(text: String, pattern: String) = Regex(pattern).findAll(text).count()

    @Test fun theSourcesWereFound() {
        for (file in listOf(engine, runner, shared, signIn, page, screen)) assertTrue(file in sources, file)
        assertTrue("androidApp/src/main/AndroidManifest.xml" in sources)
        assertTrue(sources.size > 500, "only ${sources.size} files")
    }

    /** A WebView in a new place fails here until it gets the settings and a line in this list. */
    @Test fun webViewsAreMadeInFivePlacesOnly() {
        // The class's constructor, a subclass, the library's factory, the library's composables, and
        // a reference to one of them, as in AndroidView(factory = ::WebView).
        val makers = "(?:(?:Accompanist|Actual)?WebView|defaultWebViewFactory)"
        val made = """(?<!\w)$makers\(|::$makers\b"""
        assertEquals(
            mapOf(engine to 1, runner to 1, signIn to 1, page to 1, screen to 1),
            code.mapValues { count(it.value, made) }.filterValues { it > 0 },
        )
        // Under another name they would not be seen above.
        val renamed = """\bimport\s+[\w.]*\b$makers\s+as\b|\btypealias\s+\w+\s*=\s*[\w.]*\bWebView\b"""
        assertEquals(emptySet(), code.filterValues { count(it, renamed) > 0 }.keys)
        // The patterns do see what they are for, and nothing else.
        assertEquals(1, count("val view = android.webkit.WebView(context)", made))
        assertEquals(1, count("AndroidView(factory = ::WebView, modifier = modifier)", made))
        assertEquals(1, count("AccompanistWebView(state)", made))
        assertEquals(0, count("val page = createWebView(::WebViewState, WebView::class, WebViewClient())", made))
        assertEquals(1, count("import android.webkit.WebView as Page", renamed))
        assertEquals(1, count("typealias Page = android.webkit.WebView", renamed))
        val inLayouts = sources.filterKeys { it.endsWith(".xml") }.filterValues { count(it, """<[\w.]*WebView[\s/>]""") > 0 }
        assertEquals(emptySet(), inLayouts.keys)
    }

    @Test fun eachOfThemGetsOrbsSettingsBeforeAnythingElse() {
        assertTrue("        val view = WebView(appContext.context)\n        view.applyOrbSettings()\n" in code.getValue(engine))
        assertTrue("        webView = WebView(context).also {\n            it.applyOrbSettings()\n" in code.getValue(runner))
        // The profile has to come first: WebView refuses it once anything else was done with the view.
        assertTrue(
            "    private fun createWebView(): WebView = WebView(activity).apply {\n" +
                "        WebViewCompat.setProfile(this, PROFILE)\n        applyOrbSettings()\n" in code.getValue(signIn),
        )
        // The sign-in's pop-ups are made by the same function.
        assertTrue("                val popup = createWebView()\n" in code.getValue(signIn))
        assertTrue(
            "): NativeWebView = defaultWebViewFactory(params).apply {\n" +
                "    val profile = coredevices.pebble.config.ConfigPageProfile.openFor(this, uuid)\n" +
                "    applyOrbSettings()\n" in code.getValue(page),
        )
        // The composable takes its view from that factory.
        val composable = code.getValue(screen).substringAfter("                    WebView(\n").substringBefore("\n                    )\n")
        assertTrue("factory = { webViewFactory(it, " in composable)
    }

    @Test fun orbsSettingsCloseFilesContentProvidersAndSafeBrowsing() {
        val body = code.getValue(shared).substringAfter("public fun WebView.applyOrbSettings() {\n").substringBefore("\n}")
        assertEquals(
            listOf(
                "settings.allowFileAccess = false",
                "settings.allowContentAccess = false",
                "settings.allowFileAccessFromFileURLs = false",
                "settings.allowUniversalAccessFromFileURLs = false",
                "settings.safeBrowsingEnabled = false",
            ),
            body.lines().map { it.trim() },
        )
    }

    /**
     * The library that shows the settings page copies its own values onto the view after Orb's
     * factory has run. Version 2.0.3 was read for which ones: these five, and not content access.
     * A new version has to be read again before this test is changed to its number.
     */
    @Test fun theSettingsPagesLibraryCopiesTheSameValues() {
        assertTrue("\nwebview = \"2.0.3\"\n" in File(root, "gradle/libs.versions.toml").readText())
        val state = code.getValue(screen).substringAfter("val state = rememberWebViewState(url) {\n").substringBefore("\n        }\n")
        for (line in listOf(
            "allowFileAccessFromFileURLs = false",
            "allowUniversalAccessFromFileURLs = false",
            "androidWebSettings.allowFileAccess = false",
            "androidWebSettings.safeBrowsingEnabled = false",
            "androidWebSettings.enableSandbox = false",
        )) {
            assertTrue("            $line\n" in "$state\n", line)
        }
    }

    /** Wherever one of these is set in the app, it is set to `false`. */
    @Test fun nothingOpensThemAgain() {
        val assigned = Regex(
            """\b(?:allowFileAccess|allowContentAccess|allowFileAccessFromFileURLs|allowUniversalAccessFromFileURLs""" +
                """|safeBrowsingEnabled|enableSandbox)\s*=(?!=)\s*([^\s,;)]*)""",
        )
        val called = Regex(
            """\bset(?:AllowFileAccess|AllowContentAccess|AllowFileAccessFromFileURLs|AllowUniversalAccessFromFileURLs""" +
                """|SafeBrowsingEnabled|EnableSandbox)\s*\(\s*([^\s)]*)""",
        )
        val others = code.flatMap { (file, text) ->
            (assigned.findAll(text) + called.findAll(text))
                .filter { it.groupValues[1] != "false" }.map { "$file: ${it.value}" }
        }
        assertEquals(emptyList(), others)
        // The patterns do see what they are for.
        assertEquals(5, assigned.findAll(code.getValue(shared)).count())
        assertTrue(assigned.findAll(code.getValue(runner)).count() >= 4)
        assertEquals("true", assigned.find("settings.allowContentAccess = true")!!.groupValues[1])
        assertEquals("allowed", assigned.find("allowFileAccessFromFileURLs = allowed")!!.groupValues[1])
        assertEquals("true", called.find("settings.setAllowFileAccess(true)")!!.groupValues[1])
        assertEquals("on", called.find("it.setSafeBrowsingEnabled( on )")!!.groupValues[1])
    }

    /**
     * The call switches debugging on for every WebView of the process. tools/check_apk.py looks
     * for it in the APK as well, where the code of the libraries is too.
     */
    @Test fun nothingSwitchesWebViewDebuggingOn() {
        assertEquals(emptySet(), code.filterValues { "WebContentsDebugging" in it }.keys)
        val settings = code.getValue("pebble/src/commonMain/kotlin/coredevices/pebble/ui/WatchSettingsScreen.kt")
        assertTrue("PKJS Debugger" !in settings)
        assertEquals(emptySet(), code.filterKeys { "/androidMain/" in it || "/main/" in it }.filterValues { "pkjsInspectable" in it }.keys)
    }
}
