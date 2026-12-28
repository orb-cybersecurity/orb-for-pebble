// libpebble3 and pebble keep these classes internal; the tests build them to stay close to the real app.
@file:Suppress("INVISIBLE_MEMBER", "INVISIBLE_REFERENCE")
@file:OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)

package coredevices.coreapp

import android.content.Context
import android.content.SharedPreferences
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import co.touchlab.kermit.LogWriter
import co.touchlab.kermit.Logger
import co.touchlab.kermit.Severity
import coredevices.pebble.config.ConfigPageBridge
import coredevices.pebble.config.ConfigPageFileAccess
import coredevices.pebble.config.ConfigScript
import coredevices.pebble.config.parseConfigStorageWrite
import io.ktor.client.HttpClient
import io.rebble.libpebblecommon.NotificationConfigFlow
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.LibPebble
import io.rebble.libpebblecommon.database.entity.LockerEntry
import io.rebble.libpebblecommon.js.AppMessageRequest
import io.rebble.libpebblecommon.js.BRIDGE_CALLS
import io.rebble.libpebblecommon.js.CompanionAppDevice
import io.rebble.libpebblecommon.js.ConfigPageGate
import io.rebble.libpebblecommon.js.GuardedDispatch
import io.rebble.libpebblecommon.js.GuardedInterface
import io.rebble.libpebblecommon.js.HttpInterceptorManager
import io.rebble.libpebblecommon.js.JsTokenUtil
import io.rebble.libpebblecommon.js.RemoteTimelineEmulator
import io.rebble.libpebblecommon.js.WebViewJsRunner
import io.rebble.libpebblecommon.metadata.pbw.appinfo.PbwAppInfo
import io.rebble.libpebblecommon.metadata.pbw.appinfo.Resources
import io.rebble.libpebblecommon.permissions.AppPermissions
import io.rebble.libpebblecommon.permissions.DataUsageRecorder
import io.rebble.libpebblecommon.permissions.NetworkAccess
import io.rebble.libpebblecommon.permissions.PermissionDecision
import io.rebble.libpebblecommon.permissions.RunningApps
import io.rebble.libpebblecommon.plugin.ConfigMessageTarget
import io.rebble.libpebblecommon.plugin.JsPlugin
import io.rebble.libpebblecommon.plugin.PluginClient
import io.rebble.libpebblecommon.plugin.PluginLogs
import io.rebble.libpebblecommon.plugin.PluginManifest
import io.rebble.libpebblecommon.plugin.PluginNetworkVerdict
import io.rebble.libpebblecommon.plugin.PluginRegistry
import io.rebble.libpebblecommon.plugin.PluginSources
import io.rebble.libpebblecommon.plugin.files.PluginFileAccess
import io.rebble.libpebblecommon.plugin.files.PluginFileSystem
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import org.mockito.Mockito
import java.io.File
import java.lang.reflect.InvocationTargetException
import java.lang.reflect.Method
import java.lang.reflect.Proxy
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.uuid.Uuid

/**
 * Starts Orb's script runner and its plugin engine with a stand-in for the WebView, takes what they
 * hand to it, and calls each function of it as a hostile script would. What is found there, and in
 * the code behind the settings page, has to be in docs/js-bridge.md, in BRIDGE_CALLS and in
 * HostileCalls.kt, and nothing else may be.
 */
class BridgeInventoryTest {
    private val handed = mutableMapOf<String, Any>()
    private val refusals = mutableListOf<String>()
    private val oldWriters = Logger.config.logWriterList
    private val oldSeverity = Logger.config.minSeverity

    @BeforeTest fun listen() {
        Logger.setMinSeverity(Severity.Warn)
        Logger.setLogWriters(object : LogWriter() {
            override fun log(severity: Severity, message: String, tag: String, throwable: Throwable?) {
                if (tag == "BridgeGuard") synchronized(refusals) { refusals += message }
            }
        })
    }

    @AfterTest fun tearDown() {
        Dispatchers.resetMain()
        Logger.setLogWriters(oldWriters)
        Logger.setMinSeverity(oldSeverity)
    }

    // ------------------------------------------------------------------ the list

    @Test fun everyFunctionHasARowItsLimitsAndAHostileCall() {
        val found = functionsOf(scriptRunner()) + functionsOf(pluginEngine()) + pageFunctions()
        assertTrue(found.size > 60, "the search itself is broken: $found")
        assertEquals(found.sorted(), documented().sorted(), "rows of docs/js-bridge.md")
        assertEquals((found - pageFunctions()).sorted(), BRIDGE_CALLS.flatMap { (name, calls) -> calls.keys.map { "$name.$it" } }.sorted(), "BRIDGE_CALLS")
        assertEquals(found.sorted(), (HOSTILE_CALLS.keys + HOSTILE_MESSAGES.keys).sorted(), "HostileCalls.kt")
        assertEquals(emptySet(), HOSTILE_CALLS.filterValues { it.isEmpty() }.keys + HOSTILE_MESSAGES.filterValues { it.isEmpty() }.keys)
    }

    /** Anything else that is handed to a WebView would not be in the list above. */
    @Test fun nothingElseIsHandedToAWebView() {
        val sources = File("..").listFiles()!!.filter { it.isDirectory }
            .flatMap { module -> listOf("main", "androidMain", "commonMain").map { File(module, "src/$it") } }
            .filter { it.isDirectory }
            .flatMap { dir -> dir.walk().filter { it.extension == "kt" || it.extension == "java" } }
        fun uses(pattern: String) = sources.associate { it.name to Regex(pattern).findAll(it.readText()).count() }.filterValues { it > 0 }
        assertEquals(
            mapOf("GuardedInterfaces.kt" to 5 + 23 + 6 + 5, "JsEngine.android.kt" to 1),
            uses("""(?m)^\s*@(android\.webkit\.)?JavascriptInterface"""),
        )
        assertEquals(mapOf("WebViewJsRunner.kt" to 1, "JsEngine.android.kt" to 1), uses("""addJavascriptInterface\("""))
        assertEquals(mapOf("WatchappSettingsScreen.android.kt" to 2), uses("""addWebMessageListener\("""))
        // The library that shows the settings page has a bridge of its own, for a page that is given one.
        assertEquals(emptyMap(), uses("""(?i)webViewJsBridge"""))
    }

    // ------------------------------------------------------------------ the calls

    @Test fun aWatchappsScriptGetsNoHostileCallThrough() = callAll { scriptRunner() }

    @Test fun aPluginsScriptGetsNoHostileCallThrough() = callAll { pluginEngine() }

    private fun callAll(start: () -> Map<String, Any>) {
        for (function in functionsOf(start())) {
            // A new session for each: the guard does not write out every refusal of a session.
            val objects = start()
            for ((i, hostile) in HOSTILE_CALLS.getValue(function).withIndex()) {
                refusals.clear()
                call(objects, function, hostile.args)
                val mismatches = refusals.filter { "the arguments don't fit" in it }
                assertEquals(if (hostile.taken) 0 else 1, mismatches.size, "$function, hostile call ${i + 1}: $refusals")
                if (!hostile.taken) assertTrue(function in mismatches.single())
            }
        }
        // The jobs that calls started do fail here, on stand-ins that answer null. BridgeLimitsTest has real ones.
    }

    @Test fun afterTheEndEveryCallIsRefused() {
        val (objects, end) = scriptRunnerAndItsEnd()
        end()
        assertRefused(objects)
        val (more, endPlugin) = pluginEngineAndItsEnd()
        endPlugin()
        assertRefused(more)
    }

    private fun assertRefused(objects: Map<String, Any>) {
        val functions = functionsOf(objects)
        for (function in functions.take(40)) {
            refusals.clear()
            call(objects, function, HOSTILE_CALLS.getValue(function).firstOrNull { it.taken }?.args ?: emptyList())
            assertTrue(refusals.single().endsWith("the session is over"), "$function: $refusals")
        }
    }

    /** Two that fit alone and not together. The limit itself has its test in BridgeLimitsTest. */
    @Test fun aWatchappsStoreIsBounded() {
        val storage = scriptRunner().getValue("_localStorage")
        fun set(key: String) = exposed(storage).single { it.name == "setItem" }.invoke(storage, key, "x".repeat(3 * 1_048_576))
        assertEquals(true, set("a"))
        assertEquals(false, set("b"))
        assertEquals(setOf("a"), stored.keys)
    }

    /** The guard's limits have tests of their own; here, that the sessions give it what it counts by. */
    @Test fun theSessionsCountTheirJobsAndAPluginItsCalls() {
        fun guards(objects: Map<String, Any>) = behind(objects.getValue(DISPATCHER)).values.map { field(it, "guard") }.toSet()
        val runners = guards(scriptRunner())
        lateinit var plugin: JsPlugin
        val first = started(pageLoads = true) { scope ->
            plugin = plugin(scope)
            scope.launch { plugin.openConfigSession() }
            suspend { }
        }.first
        val firstGuard = guards(first).single()
        for (guard in runners + firstGuard) field(guard, "scope")
        assertEquals(1, runners.size)
        assertTrue(field(firstGuard, "rates") === field(plugin, "rates"), "a new session would start with a new allowance")
        // What outlives a session is bounded as well.
        val writes = field(plugin, "writes") as CoroutineScope
        repeat(io.rebble.libpebblecommon.js.BridgeLimits.RUNNING_JOBS) { writes.launch { kotlinx.coroutines.awaitCancellation() } }
        val job = writes.coroutineContext[kotlinx.coroutines.Job]!!
        val before = job.children.count()
        call(first, "_JsBridge.showNotification", listOf("{}"))
        assertEquals(before, job.children.count())
        writes.cancel()
    }

    @Test fun aSettingsPagesMessagesAreBoundedInLengthDepthAndRate() {
        val most = 16 * 1_048_576
        assertTrue(ConfigPageGate().admits("x".repeat(most)))
        assertEquals(false, ConfigPageGate().admits("x".repeat(most + 1)))
        assertEquals(false, ConfigPageGate().admits("[".repeat(33) + "]".repeat(33)))
        val gate = ConfigPageGate()
        assertTrue((1..20_000).count { gate.admits("{}") } < 15_000)
    }

    /** What Orb gives a page that hangs stays in Orb's memory until the page has run it. */
    @Test fun aPageThatHangsIsNotGivenEndlessScripts() {
        var given = 0
        started { scope ->
            val runner = runner(scope)
            scope.launch { runCatching { runner.start() } }
            clock.runCurrent()
            onScript = { given++; pageHangs = true }
            val queue = field(runner, "nativeEvals") as io.rebble.libpebblecommon.js.ScriptQueue
            repeat(100) {
                queue.add("x".repeat(1_048_576))
                clock.runCurrent()
            }
            suspend { }
        }
        assertTrue(given in 1..32, "$given")
    }

    /** What all watchapps' pages share is taken away before the watchapp's script is there. */
    @Test fun theBrowsersOwnStorageGoesBeforeTheScriptRuns() {
        val runner = File("../libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt").readText()
        val isolation = runner.indexOf("webView.evaluateJavascript(PKJS_ISOLATION_JS, null)")
        assertTrue(isolation >= 0 && isolation < runner.indexOf("webView.evaluateJavascript(appScript)"))
    }

    /** A plugin whose script never comes to its end must not keep later requests waiting. */
    @Test fun aPluginThatDoesNotStartIsGivenUp() {
        var ended = false
        started(pageLoads = false) { scope ->
            scope.launch {
                plugin(scope).invoke("a", kotlinx.serialization.json.JsonObject(emptyMap()), prompt = false)
                ended = true
            }
            suspend { }
        }
        assertEquals(false, ended)
        clock.advanceTimeBy(21_000)
        assertTrue(ended, "a request")
        ended = false
        started(pageLoads = false) { scope ->
            scope.launch {
                plugin(scope).openConfigSession()
                ended = true
            }
            suspend { }
        }
        assertEquals(false, ended)
        clock.advanceTimeBy(21_000)
        assertTrue(ended)
    }

    /** What reaches the dispatcher is text a script wrote, not the shim. */
    @Test fun theDispatcherTakesNothingItCanNotRead() {
        val dispatcher = scriptRunner().getValue(DISPATCHER)
        val dispatch = dispatcher.javaClass.methods.single { it.name == "dispatch" }
        for (args in listOf<Array<String?>>(
            arrayOf(null, null, null), arrayOf("_XMLHTTPRequestManager", null, "[]"), arrayOf("_XMLHTTPRequestManager", "abort", null),
            arrayOf("nobody", "abort", "[1]"), arrayOf("_XMLHTTPRequestManager", "toString", "[]"),
            arrayOf("_XMLHTTPRequestManager", "abort", "not json"), arrayOf("_XMLHTTPRequestManager", "abort", "{}"),
            arrayOf("_XMLHTTPRequestManager", "abort", "[".repeat(100_000)),
            arrayOf("_XMLHTTPRequestManager", "send", "[1,\"\"," + "[".repeat(40) + "]".repeat(40) + ",false]"),
            arrayOf("_XMLHTTPRequestManager", "abort", "[NaN]"),
        )) assertEquals(GuardedDispatch.REFUSED, dispatch.invoke(dispatcher, *args), args.joinToString().take(80))
    }

    @Test fun aSettingsPageGetsNoHostileMessageThrough() = runTest {
        val scope = scopeOf(this)
        val answers = mutableListOf<String>()
        val bridge = ConfigPageBridge(scope)
        bridge.attach { answers += it }
        bridge.scripts = mapOf("failing" to ConfigScript("failing", object : ConfigMessageTarget {
            override val configMessages = emptyFlow<String>()
            override suspend fun onConfigMessage(json: String): String? = throw StackOverflowError()
        }))
        bridge.webSignIn = { throw StackOverflowError() }
        bridge.openUrl = { throw StackOverflowError() }
        bridge.fileAccess = object : ConfigPageFileAccess {
            override suspend fun pick(request: coredevices.pebble.config.FilePickRequest) = throw StackOverflowError()
            override suspend fun handles() = throw StackOverflowError()
            override suspend fun revoke(scope: String) = throw StackOverflowError()
        }
        for ((function, messages) in HOSTILE_MESSAGES.filterKeys { it.startsWith("_PebbleConfigNative.") }) for (message in messages) {
            answers.clear()
            bridge.onCall(message)
            runCurrent()
            assertTrue(answers.all { "error" in it }, "$function took ${message.take(80)}: $answers")
            assertTrue(answers.size <= 1)
        }
        // One page can't keep more than so many calls going.
        val forever = CoroutineScope(scope.coroutineContext)
        val slow = ConfigPageBridge(forever)
        slow.attach { answers += it }
        slow.openUrl = { kotlinx.coroutines.awaitCancellation() }
        answers.clear()
        repeat(ConfigPageGate.RUNNING_CALLS + 1) { slow.onCall("""{"id":$it,"method":"openUrl","message":"https://a.com"}""") }
        runCurrent()
        assertTrue("reply(${ConfigPageGate.RUNNING_CALLS}," in answers.single() && "too many" in answers.single())
        assertEquals(emptyList(), failures)
        scope.cancel()
    }

    /** ConfigPageStore, which needs a real WebView, asks the gate and then this parser. */
    @Test fun aSettingsPageStoresNothingWithAHostileMessage() {
        val gate = ConfigPageGate()
        for ((function, messages) in HOSTILE_MESSAGES.filterKeys { it.startsWith("_OrbConfigStorage.") }) for (message in messages) {
            val write = if (gate.admits(message)) parseConfigStorageWrite(message) else null
            // One value that is too long for the store and not for the message; hasRoomFor() has the last word on it.
            if (message.length > 5 * 1_048_576) continue
            assertNull(write, "$function took ${message.take(80)}")
        }
        val store = File("../pebble/src/androidMain/kotlin/coredevices/pebble/config/ConfigPageStore.kt").readText()
        assertTrue(Regex("""fun write\(message: String\) \{\s*if \(!gate\.admits\(message\)\)""").containsMatchIn(store))
    }

    // ------------------------------------------------------------------ what is found

    private fun functionsOf(objects: Map<String, Any>): Set<String> = objects.flatMap { (name, given) ->
        if (name == DISPATCHER) {
            assertEquals(listOf("dispatch"), exposed(given).map { it.name })
            behind(given).flatMap { (inner, guarded) -> guarded.methods.map { "$inner.$it" } }
        } else exposed(given).map { "$name.${it.name}" }
    }.toSet()

    private fun exposed(given: Any): List<Method> = given.javaClass.methods.filter { it.isAnnotationPresent(JavascriptInterface::class.java) }

    @Suppress("UNCHECKED_CAST")
    private fun behind(dispatcher: Any): Map<String, GuardedInterface> =
        field(field(dispatcher, "guarded"), "byName") as Map<String, GuardedInterface>

    private fun field(of: Any, name: String): Any = of.javaClass.getDeclaredField(name).apply { isAccessible = true }.get(of)

    private fun pageFunctions(): Set<String> {
        val config = "../pebble/src/commonMain/kotlin/coredevices/pebble/config"
        val calls = branches(File("$config/ConfigPageBridge.kt").readText(), "when (call.method) {")
        val writes = Regex("""parts\[0] == "(\w+)"""").findAll(File("$config/ConfigPageStorage.kt").readText()).map { it.groupValues[1] }
        return calls.map { "_PebbleConfigNative.$it" }.toSet() + writes.map { "_OrbConfigStorage.$it" }
    }

    /** The texts that the branches of a `when` begin with, but not those of one inside it. */
    private fun branches(source: String, head: String): List<String> {
        var depth = 1
        val found = mutableListOf<String>()
        for (line in source.substringAfter(head).lines()) {
            if (depth == 1) Regex("""^\s*"(\w+)" ->""").find(line)?.let { found += it.groupValues[1] }
            depth += line.count { it == '{' } - line.count { it == '}' }
            if (depth <= 0) break
        }
        return found
    }

    /** The operations behind a plugin's `request` have rows of their own, which PluginRequestsTest reads. */
    private fun documented(): List<String> = File("../../docs/js-bridge.md").readLines()
        .dropWhile { !it.startsWith("## Watchapp scripts") }
        .mapNotNull { Regex("""^\| `([\w.]+)` \| .+ \|.*\|$""").find(it)?.groupValues?.get(1) }
        .filterNot { it.startsWith("_PluginSecureStorageBridge.") || it.startsWith("_PluginFileSystemBridge.") } +
        listOf("_PluginSecureStorageBridge.request", "_PluginFileSystemBridge.request")

    // ------------------------------------------------------------------ calling

    /** Nothing may come out of a call but the TypeError that the dispatcher's shim throws in the script. */
    private fun call(objects: Map<String, Any>, function: String, args: List<Any?>) {
        val (name, method) = function.split(".")
        val direct = objects[name]
        try {
            if (direct == null) {
                val dispatcher = objects.getValue(DISPATCHER)
                dispatcher.javaClass.methods.single { it.name == "dispatch" }.invoke(dispatcher, name, method, asJson(args))
            } else {
                val target = exposed(direct).single { it.name == method }
                target.invoke(direct, *target.parameterTypes.mapIndexed { i, type -> asAWebViewWould(type, args.getOrNull(i)) }.toTypedArray())
            }
        } catch (e: InvocationTargetException) {
            throw AssertionError("$function let ${e.targetException} out", e)
        }
    }

    /** JSON.stringify makes null of NaN and of infinity. */
    private fun asJson(args: List<Any?>) = JsonArray(args.map {
        when (it) {
            null -> JsonNull
            is Boolean -> JsonPrimitive(it)
            is Number -> if (it.toDouble().isFinite()) JsonPrimitive(it) else JsonNull
            else -> JsonPrimitive(it.toString())
        }
    }).toString()

    private fun asAWebViewWould(type: Class<*>, value: Any?): Any? = when (type) {
        String::class.java -> value?.toString()
        Int::class.javaPrimitiveType -> (value as? Number)?.toInt() ?: 0
        Double::class.javaPrimitiveType -> (value as? Number)?.toDouble() ?: 0.0
        Double::class.javaObjectType -> (value as? Number)?.toDouble()
        Boolean::class.javaPrimitiveType -> value == true
        else -> error("no rule for $type")
    }

    // ------------------------------------------------------------------ starting

    private val failures = mutableListOf<Throwable>()
    private lateinit var clock: kotlinx.coroutines.test.TestCoroutineScheduler
    private val stored = mutableMapOf<String, String>()
    private var onScript = {}
    private var pageHangs = false
    private val context: Context = Mockito.mock(Context::class.java, Mockito.RETURNS_DEEP_STUBS).also {
        Mockito.doReturn(preferences()).`when`(it).getSharedPreferences(Mockito.anyString(), Mockito.anyInt())
        Mockito.doReturn(it).`when`(it).applicationContext
    }

    private fun scopeOf(test: TestScope) = CoroutineScope(
        StandardTestDispatcher(test.testScheduler) + SupervisorJob() + CoroutineExceptionHandler { _, e -> failures += e },
    )

    private fun scriptRunner() = scriptRunnerAndItsEnd().first
    private fun pluginEngine() = pluginEngineAndItsEnd().first

    private fun scriptRunnerAndItsEnd() = started { scope ->
        val runner = runner(scope)
        scope.launch { runner.outgoingAppMessages.collect { it.state.value = AppMessageRequest.State.DataError } }
        scope.launch { runCatching { runner.start() } }
        suspend { runner.stop() }
    }

    private fun pluginEngineAndItsEnd() = started(pageLoads = true) { scope ->
        val plugin = plugin(scope)
        scope.launch { plugin.openConfigSession() }
        suspend { plugin.closeConfigSession() }
    }

    /** What was handed to the WebView, and a way to stop what handed it over. */
    private fun started(pageLoads: Boolean = false, start: (CoroutineScope) -> (suspend () -> Unit)): Pair<Map<String, Any>, () -> Unit> {
        handed.clear()
        val test = TestScope()
        clock = test.testScheduler
        Dispatchers.setMain(StandardTestDispatcher(test.testScheduler))
        fun <T> withStandIns(block: () -> T): T {
            val standIns = listOf(
                Mockito.mockStatic(WebView::class.java),
                Mockito.mockStatic(Looper::class.java),
                Mockito.mockStatic(Uri::class.java, Mockito.RETURNS_DEEP_STUBS),
                Mockito.mockConstruction(Handler::class.java),
                Mockito.mockConstruction(WebView::class.java) { view, _ -> prepare(view, pageLoads) },
            )
            try {
                return block()
            } finally {
                standIns.reversed().forEach { it.close() }
            }
        }
        val scope = scopeOf(test)
        val stop = withStandIns {
            start(scope).also { test.runCurrent() }
        }
        val end = {
            withStandIns {
                scope.launch { stop() }
                test.runCurrent()
            }
        }
        return handed.toMap() to end
    }

    private fun prepare(view: WebView, pageLoads: Boolean) {
        lateinit var client: WebViewClient
        Mockito.doReturn(Mockito.mock(WebSettings::class.java)).`when`(view).settings
        Mockito.doAnswer { client = it.getArgument(0); null }.`when`(view).webViewClient = Mockito.any()
        Mockito.doAnswer { handed[it.getArgument(1)] = it.getArgument(0); null }.`when`(view).addJavascriptInterface(Mockito.any(), Mockito.anyString())
        Mockito.doAnswer { if (pageLoads) client.onPageFinished(view, it.getArgument(0)); null }.`when`(view).loadUrl(Mockito.anyString())
        Mockito.doAnswer {
            onScript()
            if (!pageHangs) it.getArgument<ValueCallback<String>?>(1)?.onReceiveValue("null")
            null
        }.`when`(view).evaluateJavascript(Mockito.anyString(), Mockito.any())
    }

    private fun runner(scope: CoroutineScope) = WebViewJsRunner(
        appContext = AppContext(context),
        libPebble = Mockito.mock(LibPebble::class.java),
        jsTokenUtil = Mockito.mock(JsTokenUtil::class.java),
        device = Mockito.mock(CompanionAppDevice::class.java),
        scope = scope,
        appInfo = PbwAppInfo(uuid = APP.toString(), shortName = "Test", versionLabel = "1.0", resources = Resources(emptyList())),
        lockerEntry = Mockito.mock(LockerEntry::class.java),
        jsPath = kotlinx.io.files.Path("test.js"),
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

    private fun plugin(scope: CoroutineScope) = JsPlugin(
        pluginUuid = APP,
        name = "Test",
        manifest = PluginManifest(),
        script = { "" },
        appContext = AppContext(context),
        scope = scope,
        httpClient = Mockito.mock(HttpClient::class.java),
        httpInterceptorManager = Mockito.mock(HttpInterceptorManager::class.java),
        networkAccess = { NetworkAccess { _, _ -> PluginNetworkVerdict.Denied("not here") } },
        queryPermission = { PermissionDecision.Denied },
        runningApps = Mockito.mock(RunningApps::class.java),
        fileAccess = Mockito.mock(PluginFileAccess::class.java),
        fileSystem = Mockito.mock(PluginFileSystem::class.java),
        logs = PluginLogs(),
        dataUsage = DataUsageRecorder { _, _, _, _, _ -> },
        otherSources = Mockito.mock(PluginSources::class.java),
        timeline = Mockito.mock(RemoteTimelineEmulator::class.java),
    )

    /** Preferences in memory: only what the scripts' storage uses. */
    private fun preferences(): SharedPreferences {
        lateinit var editor: SharedPreferences.Editor
        editor = proxy { method, args ->
            when (method) {
                "putString" -> { stored[args[0] as String] = args[1] as String; editor }
                "remove" -> { stored.remove(args[0] as String); editor }
                "clear" -> { stored.clear(); editor }
                "commit" -> true
                else -> null
            }
        }
        return proxy { method, args ->
            when (method) {
                "getAll" -> stored.toMap()
                "getString" -> stored[args[0] as String] ?: args[1]
                "contains" -> args[0] in stored
                "edit" -> editor
                else -> null
            }
        }
    }

    private inline fun <reified T> proxy(crossinline answer: (String, Array<Any?>) -> Any?): T =
        Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, args -> answer(method.name, args ?: emptyArray()) } as T

    private companion object {
        const val DISPATCHER = "__jsEngineDispatch"
        val APP = Uuid.parse("00000000-0000-0000-0000-000000000001")
    }
}
