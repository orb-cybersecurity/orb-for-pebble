// libpebble3 keeps these classes internal; the tests build them to stay close to the real app.
@file:Suppress("INVISIBLE_MEMBER", "INVISIBLE_REFERENCE")
@file:OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)

package coredevices.coreapp

import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.webkit.ValueCallback
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import io.ktor.client.HttpClient
import io.rebble.libpebblecommon.NotificationConfigFlow
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.LibPebble
import io.rebble.libpebblecommon.database.entity.LockerEntry
import io.rebble.libpebblecommon.js.CompanionAppDevice
import io.rebble.libpebblecommon.js.HttpInterceptorManager
import io.rebble.libpebblecommon.js.JsEngine
import io.rebble.libpebblecommon.js.JsTokenUtil
import io.rebble.libpebblecommon.js.RemoteTimelineEmulator
import io.rebble.libpebblecommon.js.WebViewJsRunner
import io.rebble.libpebblecommon.js.applyOrbSettings
import io.rebble.libpebblecommon.metadata.pbw.appinfo.PbwAppInfo
import io.rebble.libpebblecommon.metadata.pbw.appinfo.Resources
import io.rebble.libpebblecommon.permissions.AppPermissions
import io.rebble.libpebblecommon.permissions.DataUsageRecorder
import io.rebble.libpebblecommon.plugin.PluginClient
import io.rebble.libpebblecommon.plugin.PluginRegistry
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.currentTime
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.mockito.Mockito
import java.io.File
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertTrue

/**
 * Runs Orb's own code around a WebView, with a stand-in for the WebView. It shows which settings
 * the code asks for before it loads a page, and what the code does when it is told that the
 * renderer process is gone. It does not show what a WebView on a phone does.
 *
 * The plugin engine and the script runner are built here. The settings page and the sign-in need a
 * screen: WebViewSettingsTest and WebViewRendererGoneTest read their sources.
 */
class WebViewCallsTest {
    /** What the page's settings hold. Everything Orb closes starts open. */
    private val held = OPEN.toMutableMap()
    private val settings: WebSettings = Mockito.mock(WebSettings::class.java) { call ->
        if (call.method.name.startsWith("set")) held[call.method.name] = call.arguments[0]
        Mockito.RETURNS_DEFAULTS.answer(call)
    }

    private val views = mutableListOf<WebView>()
    private lateinit var client: WebViewClient
    private var heldAtLoad: Map<String, Any?>? = null
    private var pageLoads = true
    private var scriptsAreAnswered = true
    private val scripts = mutableListOf<String>()
    private val posted = mutableListOf<Runnable>()

    private val context: Context = Mockito.mock(Context::class.java, Mockito.RETURNS_DEEP_STUBS)

    @AfterTest fun tearDown() = Dispatchers.resetMain()

    /** Everything runs on the test's own thread, where the stand-ins are in place. */
    private fun withWebView(test: suspend TestScope.() -> Unit) = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        val standIns = listOf(
            Mockito.mockStatic(WebView::class.java),
            Mockito.mockStatic(Looper::class.java),
            Mockito.mockStatic(Uri::class.java, Mockito.RETURNS_DEEP_STUBS),
            Mockito.mockConstruction(Handler::class.java) { handler, _ ->
                Mockito.doAnswer { posted.add(it.getArgument(0)) }.`when`(handler).post(Mockito.any())
            },
            Mockito.mockConstruction(WebView::class.java) { view, _ -> prepare(view) },
        )
        try {
            test()
        } finally {
            standIns.reversed().forEach { it.close() }
        }
    }

    private fun prepare(view: WebView) {
        views += view
        Mockito.doReturn(settings).`when`(view).settings
        Mockito.doAnswer { client = it.getArgument(0); null }.`when`(view).webViewClient = Mockito.any()
        Mockito.doAnswer {
            if (heldAtLoad == null) heldAtLoad = held.toMap()
            if (pageLoads) client.onPageFinished(view, it.getArgument(0))
            null
        }.`when`(view).loadUrl(Mockito.anyString())
        Mockito.doAnswer {
            scripts += it.getArgument<String>(0)
            if (scriptsAreAnswered) it.getArgument<ValueCallback<String>?>(1)?.onReceiveValue("null")
            null
        }.`when`(view).evaluateJavascript(Mockito.anyString(), Mockito.any())
    }

    // No return types here: the compiler does not resolve a type it can't see when it is written out.
    private fun TestScope.engine() = JsEngine(AppContext(context), this, "test", emptyList())

    private fun TestScope.runner(script: String = "test.js") = WebViewJsRunner(
        appContext = AppContext(context),
        libPebble = Mockito.mock(LibPebble::class.java),
        jsTokenUtil = Mockito.mock(JsTokenUtil::class.java),
        device = Mockito.mock(CompanionAppDevice::class.java),
        scope = backgroundScope,
        appInfo = PbwAppInfo(
            uuid = "00000000-0000-0000-0000-000000000001",
            shortName = "Test",
            versionLabel = "1.0",
            resources = Resources(emptyList()),
        ),
        lockerEntry = Mockito.mock(LockerEntry::class.java),
        jsPath = kotlinx.io.files.Path(script),
        urlOpenRequests = Channel(Channel.UNLIMITED),
        logMessages = Channel(Channel.UNLIMITED),
        remoteTimelineEmulator = Mockito.mock(RemoteTimelineEmulator::class.java),
        httpInterceptorManager = Mockito.mock(HttpInterceptorManager::class.java),
        notificationConfigFlow = Mockito.mock(NotificationConfigFlow::class.java),
        pluginRegistry = Mockito.mock(PluginRegistry::class.java),
        permissions = Mockito.mock(AppPermissions::class.java, Mockito.RETURNS_DEEP_STUBS),
        pluginClient = Mockito.mock(PluginClient::class.java),
        httpClient = Mockito.mock(HttpClient::class.java),
        dataUsage = DataUsageRecorder { _, _, _, _, _ -> },
    )

    private fun assertClosed(values: Map<String, Any?>?) = assertEquals(CLOSED, values?.filterKeys { it in CLOSED })

    @Test fun orbsSettingsCloseWhatStartsOpenAndTouchNothingElse() = withWebView {
        WebView(context).applyOrbSettings()
        assertEquals(CLOSED, held)
    }

    @Test fun thePluginEngineIsClosedBeforeItsPageLoads() = withWebView {
        engine().start()
        assertEquals(1, views.size)
        assertClosed(heldAtLoad)
        assertClosed(held)
    }

    /** The page never loads here: the runner's client calls Android's own first, and a host test has none. */
    @Test fun theScriptRunnerIsClosedBeforeItsPageLoads() = withWebView {
        pageLoads = false
        val runner = runner()
        assertIs<IllegalStateException>(runCatching { runner.start() }.exceptionOrNull())
        assertEquals(1, views.size)
        assertClosed(heldAtLoad)
        assertClosed(held)
    }

    @Test fun thePluginEngineLetsGoOfAScriptWhenTheRendererIsGone() = withWebView {
        val engine = engine()
        engine.start()
        scriptsAreAnswered = false
        val waiting = async { engine.eval("never answered") }
        runCurrent()
        assertTrue(waiting.isActive)

        assertTrue(client.onRenderProcessGone(views.single(), null))
        runCurrent()
        assertTrue(waiting.isCompleted)
        waiting.await()

        // The view goes, but not while it is still calling its client.
        Mockito.verify(views.single(), Mockito.never()).destroy()
        posted.single().run()
        Mockito.verify(views.single()).destroy()

        // What comes later is dropped, and stopping the engine does not touch the view again.
        val before = scripts.size
        engine.eval("too late")
        engine.stop()
        assertEquals(before, scripts.size)
        Mockito.verify(views.single()).destroy()
    }

    @Test fun thePluginEngineDoesNotStartWhenTheRendererGoesBeforeThePageIsThere() = withWebView {
        pageLoads = false
        val engine = engine()
        val starting = async { runCatching { engine.start() } }
        runCurrent()
        assertTrue(starting.isActive)
        assertTrue(client.onRenderProcessGone(views.single(), null))
        runCurrent()
        assertIs<IllegalStateException>(starting.await().exceptionOrNull())
        assertEquals(emptyList(), scripts)
    }

    @Test fun theScriptRunnerIsNotReadyAnyMoreAndFailsAtOnceWhenTheRendererIsGone() = withWebView {
        pageLoads = false
        val runner = runner()
        val starting = async { runCatching { runner.start() } }
        runCurrent()
        assertTrue(starting.isActive)
        runner.onReadyConfirmed(true)
        assertTrue(runner.readyState.value)

        assertTrue(client.onRenderProcessGone(views.single(), null))
        assertFalse(runner.readyState.value)
        runCurrent()
        assertIs<IllegalStateException>(starting.await().exceptionOrNull())
        // Not after the time it gives a page to load.
        assertEquals(0, currentTime)

        // The view goes, but not while it is still calling its client, and gets no more scripts.
        Mockito.verify(views.single(), Mockito.never()).destroy()
        posted.single().run()
        Mockito.verify(views.single()).destroy()
        runner.eval("too late")
        assertEquals(emptyList(), scripts)
    }

    @Test fun theAppsScriptRunsWhileItsPageIsThere() = withWebView {
        assertTrue(APP_SCRIPT in scriptsAfterLoading { })
    }

    @Test fun theAppsScriptDoesNotRunWhenItsPageGoesWhileItIsRead() = withWebView {
        val given = scriptsAfterLoading { assertTrue(client.onRenderProcessGone(views.single(), null)) }
        assertEquals(1, given.size, "only the storage script, from before: $given")
        assertFalse(APP_SCRIPT in given)
    }

    /** The page asks for the app's script. [meanwhile] happens between that and the script's turn. */
    private suspend fun TestScope.scriptsAfterLoading(meanwhile: () -> Unit): List<String> {
        val file = File.createTempFile("app", ".js").apply { writeText(APP_SCRIPT) }
        try {
            pageLoads = false
            val runner = runner(file.path)
            val starting = async { runCatching { runner.start() } }
            runCurrent()
            val loading = async { runner.loadAppJs(kotlinx.io.files.Path(file.path).toString()) }
            // Up to the reading, which has a thread of its own. Its result waits for this thread.
            runCurrent()
            meanwhile()
            loading.await()
            starting.cancel()
            return scripts.toList()
        } finally {
            file.delete()
        }
    }

    private companion object {
        const val APP_SCRIPT = "the app's own script"
        val CLOSED: Map<String, Any?> = listOf(
            "setAllowFileAccess",
            "setAllowContentAccess",
            "setAllowFileAccessFromFileURLs",
            "setAllowUniversalAccessFromFileURLs",
            "setSafeBrowsingEnabled",
        ).associateWith { false }
        val OPEN: Map<String, Any?> = CLOSED.mapValues { true }
    }
}
