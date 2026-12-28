package io.rebble.libpebblecommon.js

import com.russhwolf.settings.MapSettings
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.plugins.websocket.WebSockets
import io.ktor.http.HttpHeaders
import io.ktor.http.headersOf
import io.ktor.utils.io.ByteReadChannel
import io.ktor.utils.io.writeFully
import io.ktor.utils.io.writer
import io.rebble.libpebblecommon.LibPebbleConfig
import io.rebble.libpebblecommon.NotificationConfigFlow
import io.rebble.libpebblecommon.connection.ConnectedPebbleDevice
import io.rebble.libpebblecommon.connection.FakeAppMessages
import io.rebble.libpebblecommon.connection.fakeWatch
import io.rebble.libpebblecommon.database.entity.LockerAppPermission
import io.rebble.libpebblecommon.database.entity.LockerEntry
import io.rebble.libpebblecommon.metadata.pbw.appinfo.PbwAppInfo
import io.rebble.libpebblecommon.metadata.pbw.appinfo.Resources
import io.rebble.libpebblecommon.permissions.APP
import io.rebble.libpebblecommon.permissions.AppPermissions
import io.rebble.libpebblecommon.permissions.DataUsageRecorder
import io.rebble.libpebblecommon.permissions.FakePermissionDao
import io.rebble.libpebblecommon.permissions.NetworkAccess
import io.rebble.libpebblecommon.permissions.permissions
import io.rebble.libpebblecommon.permissions.subject
import io.rebble.libpebblecommon.plugin.PluginNetworkVerdict
import io.rebble.libpebblecommon.plugin.PluginPermissions
import io.rebble.libpebblecommon.util.GeolocationPositionResult
import io.rebble.libpebblecommon.util.SystemGeolocation
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.job
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.io.files.Path
import okio.Buffer
import okio.GzipSink
import okio.buffer
import okio.use
import org.koin.dsl.module
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFails
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration
import kotlin.time.Duration.Companion.days
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TestTimeSource
import kotlin.uuid.Uuid

/** What docs/js-bridge.md says of the limits, one test for each, on the code that keeps them. */
class BridgeLimitsTest {
    private val internet = NetworkAccess { _, _ -> PluginNetworkVerdict.Allowed }
    private val recorder = DataUsageRecorder { _, _, _, _, _ -> }

    // ------------------------------------------------------------------ the guard

    private fun guarded(guard: BridgeGuard = BridgeGuard(), owner: String = "_localStorage", method: String = "clear", block: () -> Unit = {}) =
        guard.call(owner, method, emptyList()) { block() }

    @Test fun onlyListedFunctionsAreCalled() {
        var called = 0
        assertIs<BridgeAnswer.Done<*>>(guarded { called++ })
        assertEquals(BridgeAnswer.Refused, guarded(method = "destroy") { called++ })
        assertEquals(BridgeAnswer.Refused, guarded(owner = "nobody") { called++ })
        assertEquals(1, called)
    }

    @Test fun nothingThatIsThrownGetsOut() {
        fun deep(n: Int): Int = if (n < 0) 0 else deep(n + 1) + 1
        assertEquals(BridgeAnswer.Refused, guarded { deep(0) })
        assertEquals(BridgeAnswer.Refused, guarded { throw OutOfMemoryError() })
        assertEquals(BridgeAnswer.Refused, guarded { TODO() })
    }

    @Test fun aClosedSessionIsOver() {
        val guard = BridgeGuard()
        guard.close()
        // Counted, not thrown: the guard would answer the same to a call that fails.
        var called = 0
        assertEquals(BridgeAnswer.Refused, guarded(guard) { called++ })
        assertEquals(0, called)
    }

    @Test fun aSessionStartsOnlySoManyJobs() = runTest {
        val scope = backgroundScope.forScripts("the test")
        val guard = BridgeGuard(scope)
        repeat(BridgeLimits.RUNNING_JOBS) { assertIs<BridgeAnswer.Done<*>>(guarded(guard) { scope.launch { awaitCancellation() } }) }
        var called = 0
        assertEquals(BridgeAnswer.Refused, guarded(guard) { called++ })
        assertEquals(0, called)
        scope.coroutineContext.job.children.first().cancel()
        runCurrent()
        assertIs<BridgeAnswer.Done<*>>(guarded(guard))
    }

    @Test fun aFailingJobOfAScriptEndsAlone() = runTest {
        var reached: Throwable? = null
        val app = CoroutineScope(backgroundScope.coroutineContext + Job() + CoroutineExceptionHandler { _, e -> reached = e })
        val scripts = app.forScripts("the test")
        val other = scripts.launch { awaitCancellation() }
        scripts.launch { throw StackOverflowError() }
        runCurrent()
        assertNull(reached)
        assertTrue(other.isActive && app.coroutineContext.job.isActive)
    }

    @Test fun frequentCallsAreSkippedAndComeBack() {
        val clock = TestTimeSource()
        val rates = BridgeRates(clock)
        assertEquals(BridgeRate.Toasts.burst, (1..100).count { rates.take(BridgeRate.Toasts) })
        assertTrue(rates.take(BridgeRate.Logs), "each kind has its own")
        clock += 2.seconds
        assertEquals(1, (1..100).count { rates.take(BridgeRate.Toasts) })
        val guard = BridgeGuard(rates = rates)
        assertEquals(BridgeAnswer.Skipped, guard.call("Pebble", "showToast", listOf("x")) { error("called") })
    }

    @Test fun argumentsAreBroughtIntoShapeOrRefused() {
        fun one(arg: BridgeArg, given: Any?) = fit(BridgeCall(arg), listOf(given))?.single()
        val text = BridgeArg.Text(3)
        assertEquals("abc", one(text, "abc"))
        assertNull(fit(BridgeCall(text), listOf("abcd")))
        assertNull(fit(BridgeCall(text), listOf(null)))
        assertNull(fit(BridgeCall(text), emptyList()))
        assertNull(fit(BridgeCall(text), listOf("a", "b")))
        assertNull(fit(BridgeCall(text), listOf(listOf("a"))))
        assertEquals("abc", one(BridgeArg.Text(3, cut = true), "abcd"))
        assertEquals("1.0", one(text, 1.0))
        assertEquals(7, one(BridgeArg.Id, 7.0))
        for (bad in listOf(-1, Double.NaN, Double.POSITIVE_INFINITY, 2147483648.0, "7", null)) assertNull(fit(BridgeCall(BridgeArg.Id), listOf(bad)))
        val number = BridgeArg.Number(1.0, 5.0, missing = 2.0)
        assertEquals(listOf(5.0, 1.0, 2.0, 2.0), listOf(Double.POSITIVE_INFINITY, -9.0, Double.NaN, null).map { one(number, it) })
        assertNull(fit(BridgeCall(number), listOf("3")))
    }

    @Test fun nestedJsonIsMeasuredWithoutRecursion() {
        assertTrue(jsonWithinDepth("[".repeat(32) + "]".repeat(32)))
        assertFalse(jsonWithinDepth("[".repeat(33)))
        assertFalse(jsonWithinDepth("{\"a\":".repeat(1_000_000)))
        assertTrue(jsonWithinDepth("[" + "[],".repeat(1_000) + "\"" + "[".repeat(100) + "\\\"" + "{".repeat(100) + "\"]"))
        assertFalse(jsonWithinDepth("]".repeat(50) + "[".repeat(33)), "closing first earns nothing")
    }

    @Test fun scriptsWaitingForThePageAreBounded() = runTest {
        val queue = ScriptQueue(max = 1_000)
        repeat(100) { queue.add("x".repeat(100)) }
        val ran = mutableListOf<String>()
        val pump = launch { queue.run { ran += it } }
        runCurrent()
        assertEquals(6, ran.size)
        queue.add("y")
        runCurrent()
        assertEquals("y", ran.last(), "what ran makes room")
        queue.close()
        pump.join()
    }

    /** The page has a script when it says that it ran it, not when the WebView was handed it. */
    @Test fun scriptsAHangingPageDoesNotRunAreBounded() = runTest {
        val queue = ScriptQueue(max = 1_000)
        val given = mutableListOf<Pair<String, () -> Unit>>()
        val pump = launch { queue.runAnswered { js, ran -> given += js to ran } }
        repeat(100) { queue.add("x".repeat(100)); runCurrent() }
        assertEquals(6, given.size)
        // A short one after a long one that was dropped would be half of something.
        queue.add("y")
        given.dropLast(1).forEach { it.second() }
        queue.add("y")
        runCurrent()
        assertEquals(6, given.size)
        given.last().second()
        queue.add("z")
        runCurrent()
        assertEquals("z", given.last().first)
        queue.close()
        pump.join()
    }

    // ------------------------------------------------------------------ requests

    private fun CoroutineScope.requests(evals: MutableList<String>, client: HttpClient, syncTimeout: Duration = 30.seconds) =
        XMLHTTPRequestManager(this, { evals += it }, HttpInterceptorManager(emptyList(), recorder), APP, client, internet, recorder, syncTimeout = syncTimeout)

    private fun XMLHTTPRequestManager.get(id: Int, async: Boolean = true): Any? {
        dispatch("open", listOf(id, "GET", "https://a.example/", async, "", ""))
        return dispatch("send", listOf(id, "", null, false))
    }

    private suspend fun TestScope.awaitRequests() = coroutineContext.job.children.toList().joinAll()
    private val failed = """{"type":"error","notAllowed":false}"""

    @Test fun anAnswerWithoutEndIsGivenUp() = runTest {
        var sent = 0L
        val client = HttpClient(MockEngine {
            respond(CoroutineScope(Dispatchers.Default).writer(autoFlush = true) {
                val piece = ByteArray(65_536)
                // Not without end after all: if nothing gives it up, this test has to fail and not to hang.
                while (sent < 128L * 1_048_576) { channel.writeFully(piece); sent += piece.size }
            }.channel)
        })
        assertEquals(failed, requests(mutableListOf(), client).get(1, async = false))
        assertTrue(sent < 2L * BridgeLimits.RESPONSE_BYTES, "read $sent bytes")
    }

    @Test fun anAnswerThatUnpacksToTooMuchIsGivenUp() = runTest {
        val packed = Buffer().also { out ->
            GzipSink(out).buffer().use { sink -> repeat(16) { sink.write(ByteArray(1_048_576) { 120 }) } }
        }.readByteArray()
        assertTrue(packed.size < 1_048_576)
        val client = HttpClient(MockEngine { respond(packed, headers = headersOf(HttpHeaders.ContentEncoding, "gzip")) })
        assertEquals(failed, requests(mutableListOf(), client).get(1, async = false))
    }

    /** Each of these characters takes six in the script that hands the answer over. */
    @Test fun anAnswerThatIsTooLongAsAScriptIsGivenUp() = runTest {
        val client = HttpClient(MockEngine { respond(ByteArray(BridgeLimits.ANSWER_CHARS / 6 + 1) { 1 }) })
        assertEquals(failed, requests(mutableListOf(), client).get(1, async = false))
    }

    @Test fun answersShareTheMemoryTheyAreReadInto() {
        val budget = ByteBudget(100)
        val first = Allotment(budget, max = 80)
        first.take(0, 60)
        assertFailsWith<TooMuchForAScriptException> { first.take(60, 21) }
        val second = Allotment(budget, max = 80)
        assertFailsWith<TooMuchForAScriptException> { second.take(0, 41) }
        first.giveBack()
        second.take(0, 41)
    }

    @Test fun aSynchronousRequestDoesNotHoldTheScriptForever() = runTest {
        val client = HttpClient(MockEngine { awaitCancellation() })
        val start = kotlin.time.TimeSource.Monotonic.markNow()
        assertEquals("""{"type":"timeout"}""", requests(mutableListOf(), client, syncTimeout = 50.milliseconds).get(1, async = false))
        assertTrue(start.elapsedNow() < 5.seconds)
    }

    @Test fun onlySoManyRequestsRunAndTheRestFail() = runTest {
        val evals = mutableListOf<String>()
        val scope = backgroundScope.forScripts("the test")
        val requests = scope.requests(evals, HttpClient(MockEngine { awaitCancellation() }))
        for (id in 1..BridgeLimits.RUNNING_REQUESTS + 1) requests.get(id)
        val last = BridgeLimits.RUNNING_REQUESTS + 1
        assertTrue(evals.toList().any { "get($last)" in it && "\"error\"" in it })
        assertFalse(evals.toList().any { "get(1)" in it && "\"error\"" in it })
        scope.cancel()
    }

    /** What counts is the requests on their way, not the objects they were made with. */
    @Test fun oneObjectSentAgainAndAgainIsManyRequests() = runTest {
        val evals = mutableListOf<String>()
        val reached = java.util.concurrent.atomic.AtomicInteger()
        val scope = CoroutineScope(Dispatchers.Default).forScripts("the test")
        val requests = scope.requests(evals, HttpClient(MockEngine { reached.incrementAndGet(); awaitCancellation() }))
        requests.dispatch("open", listOf(1, "GET", "https://a.example/", true, "", ""))
        repeat(BridgeLimits.RUNNING_REQUESTS * 3) { requests.dispatch("send", listOf(1, "", null, false)) }
        waitUntil { reached.get() >= BridgeLimits.RUNNING_REQUESTS }
        Thread.sleep(100)
        assertEquals(BridgeLimits.RUNNING_REQUESTS, reached.get())
        scope.cancel()
    }

    @Test fun requestsShareTheMemoryTheirAddressesHeadersAndBodiesTake() = runTest {
        val max = BridgeLimits.REQUEST_CHARS_IN_ALL.toInt()
        val evals = mutableListOf<String>()
        val scope = backgroundScope.forScripts("the test")
        val requests = scope.requests(evals, HttpClient(MockEngine { awaitCancellation() }))
        fun open(id: Int, length: Int) = requests.dispatch("open", listOf(id, "GET", "https://a.example/".padEnd(length, 'x'), true, "", ""))
        fun send(id: Int, body: String?) = requests.dispatch("send", listOf(id, "", body, false))
        fun failed(id: Int) = evals.toList().any { "get($id)" in it && "\"error\"" in it }
        // Only opened: the oldest makes way.
        open(1, max / 2)
        open(2, max / 2)
        open(3, max / 2)
        send(1, null)
        assertTrue(failed(1))
        // On its way: it stays, and there is no room for another.
        open(2, 100)
        open(3, 100)
        send(2, "x".repeat(max / 2))
        send(3, "x".repeat(max / 2))
        assertTrue(failed(3) && !failed(2))
        assertFailsWith<IllegalStateException> { open(4, max / 2 + 1) }
        // Headers count, and one that is written over does not count twice.
        open(5, 100)
        repeat(20) { requests.dispatch("setRequestHeader", listOf(5, "X", "x".repeat(max / 4))) }
        assertFailsWith<IllegalStateException> { requests.dispatch("setRequestHeader", listOf(5, "Y", "x".repeat(max / 4))) }
        // What ends gives its room back, and so does a body that can't be read.
        requests.dispatch("abort", listOf(5))
        requests.dispatch("abort", listOf(2))
        waitUntil { runCurrent(); runCatching { open(6, max / 2 + 1) }.isSuccess }
        open(6, 100)
        repeat(20) {
            open(7, 100)
            assertFails { requests.dispatch("send", listOf(7, "", "!".repeat(max / 4), true)) }
            requests.dispatch("abort", listOf(7))
            runCurrent()
        }
        waitUntil { runCurrent(); runCatching { open(8, max - 1_000) }.isSuccess }
        scope.cancel()
    }

    @Test fun requestsThatAreOnlyOpenedMakeWay() = runTest {
        val evals = mutableListOf<String>()
        val requests = requests(evals, HttpClient(MockEngine { respond("ok") }))
        repeat(10_000) { requests.dispatch("getXHRInstanceID", emptyList()) }
        for (id in 1..BridgeLimits.OPEN_REQUESTS + 1) requests.dispatch("open", listOf(id, "GET", "https://a.example/", true, "", ""))
        // The first is forgotten: sending it is an error. The last is there.
        requests.dispatch("send", listOf(1, "", null, false))
        assertTrue(evals.any { "get(1)" in it && "\"error\"" in it })
        requests.dispatch("send", listOf(BridgeLimits.OPEN_REQUESTS + 1, "", null, false))
        awaitRequests()
        assertTrue(evals.any { "get(${BridgeLimits.OPEN_REQUESTS + 1})._onResponseComplete" in it })
    }

    @Test fun aRequestTakesOnlySoManyHeadersAndNoneIsMadeAfterTheEnd() = runTest {
        val requests = requests(mutableListOf(), HttpClient(MockEngine { respond("ok") }))
        requests.dispatch("open", listOf(1, "GET", "https://a.example/", true, "", ""))
        repeat(BridgeLimits.REQUEST_HEADERS) { requests.dispatch("setRequestHeader", listOf(1, "X-$it", "x")) }
        assertFailsWith<IllegalStateException> { requests.dispatch("setRequestHeader", listOf(1, "X-more", "x")) }
        requests.close()
        assertFailsWith<IllegalStateException> { requests.get(2) }
    }

    @Test fun aRequestThatCanNotBeMadeFails() = runTest {
        for (url in listOf("http://[::", "", "\u0000", "ftp://a.example/", "https://a.example:99999999/")) {
            val answer = requests(mutableListOf(), HttpClient(MockEngine { error("no connection") })).run {
                dispatch("open", listOf(1, "G ET\r\n", url, false, "", ""))
                dispatch("send", listOf(1, "", null, false))
            }
            assertEquals(failed, answer, url)
        }
    }

    /** Half an answer is none, whenever the connection breaks. */
    @Test fun anAnswerThatBreaksOffIsNotTakenForAWholeOne() = runTest {
        repeat(200) { i ->
            val body = io.ktor.utils.io.ByteChannel(autoFlush = true)
            val client = HttpClient(MockEngine {
                if (i % 2 == 0) body.cancel(kotlinx.io.IOException("broken"))
                else CoroutineScope(Dispatchers.Default).launch {
                    body.writeFully(ByteArray(100))
                    if (i % 4 == 1) kotlinx.coroutines.delay(1)
                    body.cancel(kotlinx.io.IOException("broken"))
                }
                respond(body)
            })
            assertEquals(failed, requests(mutableListOf(), client).get(1, async = false), "attempt $i")
        }
    }

    /** A connection that breaks off can look like a cancelled job. The script still has to hear of it. */
    @Test fun aRequestThatBreaksOffIsAnswered() = runTest {
        val evals = mutableListOf<String>()
        val client = HttpClient(MockEngine { throw kotlinx.coroutines.CancellationException("gone") })
        assertEquals(failed, requests(evals, client).get(1, async = false))
        requests(evals, client).get(2)
        awaitRequests()
        assertTrue(evals.any { "get(2)" in it && "\"error\"" in it })
    }

    // ------------------------------------------------------------------ sockets

    @Test fun aSocketKeepsOnlySoMuchWaiting() = runTest {
        val evals = mutableListOf<String>()
        val client = HttpClient(MockEngine { awaitCancellation() }) { install(WebSockets) }
        val sockets = WebSocketManager(this, { evals += it }, client, Uuid.random(), internet, recorder)
        sockets.dispatch("createInstance", listOf("wss://a.example/", ""))
        runCurrent()
        val half = "x".repeat((BridgeLimits.SOCKET_QUEUED_BYTES / 2).toInt())
        repeat(2) { sockets.dispatch("send", listOf(1, half, false)) }
        runCurrent()
        assertEquals(emptyList(), evals)
        sockets.dispatch("send", listOf(1, "x", false))
        awaitRequests()
        assertTrue(evals.any { "_onError" in it })
        sockets.close()
        assertFailsWith<IllegalStateException> { sockets.dispatch("createInstance", listOf("wss://a.example/", "")) }
    }

    @Test fun allSocketsShareWhatTheyKeepWaiting() = runTest {
        val evals = mutableListOf<String>()
        val client = HttpClient(MockEngine { awaitCancellation() }) { install(WebSockets) }
        val sockets = WebSocketManager(backgroundScope, { evals += it }, client, Uuid.random(), internet, recorder)
        val full = (BridgeLimits.SOCKET_QUEUED_BYTES_IN_ALL / BridgeLimits.SOCKET_QUEUED_BYTES).toInt()
        val most = "x".repeat(BridgeLimits.SOCKET_QUEUED_BYTES.toInt())
        for (id in 1..full + 1) sockets.dispatch("createInstance", listOf("wss://a.example/", "", "", id))
        runCurrent()
        for (id in 1..full) sockets.dispatch("send", listOf(id, most, false))
        runCurrent()
        assertEquals(emptyList(), evals)
        sockets.dispatch("send", listOf(full + 1, "x", false))
        runCurrent()
        assertTrue(evals.any { "get(${full + 1})._onError" in it })
        // One that is closed gives its room back.
        evals.clear()
        sockets.dispatch("close", listOf(1, 1000, ""))
        runCurrent()
        sockets.dispatch("createInstance", listOf("wss://a.example/", "", "", 100))
        sockets.dispatch("send", listOf(100, most, false))
        runCurrent()
        assertTrue(evals.none { "get(100)" in it }, evals.toString())
        sockets.close()
    }

    /** Closed in the same breath: it never gets as far as connecting. */
    @Test fun aSocketClosedAtOnceIsGone() = runTest {
        val evals = mutableListOf<String>()
        val client = HttpClient(MockEngine { awaitCancellation() }) { install(WebSockets) }
        val sockets = WebSocketManager(backgroundScope, { evals += it }, client, Uuid.random(), internet, recorder)
        for (id in 1..40) {
            sockets.dispatch("createInstance", listOf("wss://a.example/", "", "", id))
            sockets.dispatch("close", listOf(id, 1000, ""))
            runCurrent()
        }
        assertEquals(40, evals.count { "_onClose(1006" in it })
        sockets.close()
    }

    @Test fun aSocketIsClosedWithACodeAndAReasonThatExist() {
        assertEquals(listOf(1000, 3000, 4999, 1000, 1000, 1000, 1000), listOf(1000, 3000, 4999, 1005, 0, 65_535, -1).map(::closeCode))
        assertEquals("x".repeat(123), cutToBytes("x".repeat(500)))
        val cut = cutToBytes("😀".repeat(100))
        assertEquals(120, cut.encodeToByteArray().size)
        assertFalse('�' in cut.encodeToByteArray().decodeToString())
    }

    /** The settings page's sockets come straight from its messages. */
    @Test fun aSettingsPagesSocketCommandsAreCheckedToo() = runTest {
        val sockets = ConfigPageSockets(this, APP, {}, HttpClient(MockEngine { awaitCancellation() }) { install(WebSockets) }, internet, recorder)
        fun command(method: String, args: String) = sockets.dispatch(kotlinx.serialization.json.Json.parseToJsonElement("""{"document":"d","method":"$method","args":$args}"""))
        assertFailsWith<IllegalArgumentException> { command("createInstance", """["${"x".repeat(70_000)}","","",1]""") }
        assertFailsWith<IllegalArgumentException> { command("createInstance", """["wss://a.example/","","",1,2]""") }
        command("createInstance", """["wss://a.example/","","",1]""")
        assertFailsWith<IllegalArgumentException> { command("send", """["1","x",false]""") }
        assertFailsWith<IllegalArgumentException> { command("send", """[-1,"x",false]""") }
        sockets.close()
    }

    // ------------------------------------------------------------------ storage

    @Test fun localStorageIsBoundedAndCanAlwaysShrink() {
        val half = "x".repeat((BridgeLimits.STORED_CHARS / 2).toInt() - 10)
        val settings = MapSettings()
        settings.putString("a", half)
        assertTrue(hasRoomFor(settings, "b", half))
        settings.putString("b", half)
        assertFalse(hasRoomFor(settings, "c", "x".repeat(100)))
        assertTrue(hasRoomFor(settings, "a", "short"))
        settings.putString("c", half) // from before there was a limit
        assertTrue(hasRoomFor(settings, "c", half.dropLast(1)))
        assertFalse(hasRoomFor(settings, "c", half + "x"))
        val many = MapSettings()
        repeat(BridgeLimits.STORED_KEYS) { many.putString("k$it", "") }
        assertFalse(hasRoomFor(many, "one more", ""))
        assertTrue(hasRoomFor(many, "k1", "longer"))
    }

    // ------------------------------------------------------------------ what the app does for a script

    private class Runner(info: PbwAppInfo, device: CompanionAppDevice, urls: Channel<String> = Channel(1)) : JsRunner(
        info, LockerEntry(APP, "1", "test", "watchapp", "test", true, "1", platforms = emptyList()), Path("unused"), device, urls,
    ) {
        val evals = mutableListOf<String>()
        var opens: String? = null
        lateinit var scope: CoroutineScope
        override val networkAccess = NetworkAccess { url, _ -> if ("throws" in url) error("bad address") else PluginNetworkVerdict.Allowed }
        override suspend fun start() { _readyState.value = true }
        override suspend fun stop() {}
        override suspend fun loadAppJs(jsUrl: String) {}
        val intercepted = mutableListOf<Pair<String, Int>>()
        override suspend fun signalInterceptResponse(callbackId: String, result: InterceptResponse) { intercepted += callbackId to result.status }
        override suspend fun signalNewAppMessageData(data: String?) = true
        override suspend fun signalAudioStream(json: String) {}
        override suspend fun signalTimelineToken(callId: String, token: String) {}
        override suspend fun signalTimelineTokenFail(callId: String) {}
        override suspend fun signalReady() {}
        override suspend fun signalShowConfiguration() { opens?.let(::loadUrl) }
        override suspend fun signalWebviewClosed(data: String?) {}
        override suspend fun signalConfigMessage(requestId: Int, json: String) {}
        override suspend fun eval(js: String) { synchronized(evals) { evals += js } }
        override suspend fun evalWithResult(js: String): Any? = null
        override fun debugForceGC() {}
        val outgoing get() = _outgoingAppMessages
    }

    private val info = PbwAppInfo(APP.toString(), "test", versionLabel = "1", resources = Resources(), appKeys = mapOf("a" to 1))
    private val messages = FakeAppMessages()
    private val device = (fakeWatch(connected = true) as ConnectedPebbleDevice).let { CompanionAppDevice(it.identifier, it.watchInfo, messages) }

    @Test fun messagesThatWaitForTheWatchAreBoundedAndABadOneIsAnswered() = runTest {
        val runner = Runner(info, device)
        val scope = CoroutineScope(Dispatchers.Default).forScripts("the test")
        val requests = Channel<AppMessageRequest>(Channel.UNLIMITED)
        scope.launch {
            runner.outgoing.collect {
                it.state.value = AppMessageRequest.State.TransactionId(5u)
                requests.send(it)
            }
        }
        waitUntil { runner.outgoing.subscriptionCount.value > 0 }
        val pebble = privateInterface(runner, scope)
        repeat(BridgeLimits.WAITING_APP_MESSAGES) { assertEquals(5, pebble.sendAppMessageString("{}")) }
        assertEquals(-1, pebble.sendAppMessageString("{}"))
        // The script has been given an id for this one, and hears that it failed.
        requests.receive().state.value = AppMessageRequest.State.DataError
        // The refusal above is answered too, sooner or later, so it is this answer that is waited for.
        waitUntil { synchronized(runner.evals) { runner.evals.any { "Nack" in it && "5" in it } } }
        var again = -1
        for (attempt in 1..1_000) { again = pebble.sendAppMessageString("{}"); if (again == 5) break; Thread.sleep(1) }
        assertEquals(5, again)
        scope.cancel()
    }

    /** For what happens on other threads. */
    private fun waitUntil(done: () -> Boolean) {
        val end = kotlin.time.TimeSource.Monotonic.markNow() + 20.seconds
        while (!done()) {
            assertFalse(end.hasPassedNow(), "it did not happen")
            Thread.sleep(1)
        }
    }

    private fun privateInterface(
        runner: Runner, scope: CoroutineScope, permissions: AppPermissions = permissions(FakePermissionDao()), interceptors: List<HttpInterceptor> = emptyList(),
    ): PrivatePKJSInterface {
        val registry = io.rebble.libpebblecommon.plugin.PluginRegistry(emptySet(), MapSettings())
        return object : PrivatePKJSInterface(
            runner, device, scope, runner.outgoing, Channel(1), unused(), unused(), HttpInterceptorManager(interceptors, recorder),
            NotificationConfigFlow(MutableStateFlow(LibPebbleConfig())), registry, permissions, unused(),
        ) {}
    }

    /** For what the function under test never touches. */
    @Suppress("UNCHECKED_CAST")
    private inline fun <reified T : Any> unused(): T = sun.misc.Unsafe::class.java.getDeclaredField("theUnsafe")
        .apply { isAccessible = true }.let { (it.get(null) as sun.misc.Unsafe).allocateInstance(T::class.java) as T }

    @Test fun aMessageThatIsNoneDoesNotEndTheAppsMessages() = runTest {
        withRunner { app, runner ->
            for (bad in listOf("""{"a":{}}""", """{"a":[1.5]}""", "[]", "{", "")) {
                val request = AppMessageRequest(bad)
                runner.outgoing.emit(request)
                runCurrent()
                assertEquals(AppMessageRequest.State.DataError, request.state.value, bad)
            }
            val good = AppMessageRequest("""{"a":1}""")
            runner.outgoing.emit(good)
            runCurrent()
            assertTrue(good.state.value !is AppMessageRequest.State.DataError && good.state.value !is AppMessageRequest.State.Pending)
            app.stop()
        }
    }

    @Test fun aSettingsAddressThatCanNotBeReadOpensNothing() = runTest {
        withRunner { app, runner ->
            for (bad in listOf("http://throws/", "http://a.example:port/", "https://a.example:99999999999/", "javascript:alert(1)", "file:///data/x", "intent:x", "")) {
                runner.opens = bad
                assertNull(app.requestConfigurationUrl(), bad)
            }
            runner.opens = "https://a.example/settings"
            assertTrue(app.requestConfigurationUrl()!!.startsWith("https://a.example/settings"))
            runner.opens = "data:text/html,hello"
            assertTrue(app.requestConfigurationUrl()!!.startsWith("data:"))
            app.stop()
        }
    }

    /** A request that Orb answers itself, and one that Orb fails to answer. */
    @Test fun interceptedRequestsShareTheirMemoryAndAFailureIsAnswered() = runTest {
        val runner = Runner(info, device)
        val hold = kotlinx.coroutines.CompletableDeferred<Unit>()
        val interceptor = object : HttpInterceptor {
            override fun shouldIntercept(url: String) = true
            override suspend fun onIntercepted(url: String, method: String, body: String?, appUuid: Uuid): InterceptResponse {
                if (method == "FAIL") throw StackOverflowError()
                hold.await()
                return InterceptResponse("", 200)
            }
        }
        val pebble = privateInterface(runner, backgroundScope.forScripts("the test"), interceptors = listOf(interceptor))
        val body = "x".repeat(BridgeLimits.LARGE)
        val fit = (BridgeLimits.INTERCEPTED_CHARS / BridgeLimits.LARGE).toInt() - 1
        repeat(fit) { pebble.onIntercepted("a$it", "https://a.example/", "PUT", body) }
        runCurrent()
        assertEquals(emptyList(), runner.intercepted)
        pebble.onIntercepted("more", "https://a.example/", "PUT", body)
        runCurrent()
        assertEquals(listOf("more" to 500), runner.intercepted)
        hold.complete(Unit)
        runCurrent()
        assertEquals(fit, runner.intercepted.count { it.second == 200 })
        pebble.onIntercepted("again", "https://a.example/", "PUT", body)
        pebble.onIntercepted("fails", "https://a.example/", "FAIL", null)
        runCurrent()
        assertEquals(listOf("again" to 200, "fails" to 500), runner.intercepted.takeLast(2))
    }

    @Test fun waitingActionsShareTheirMemory() = runTest {
        val runner = Runner(info, device)
        val registry = io.rebble.libpebblecommon.plugin.PluginRegistry(emptySet(), MapSettings())
        val answer = kotlinx.coroutines.CompletableDeferred<Unit>()
        val installed = object : io.rebble.libpebblecommon.permissions.InstalledApps {
            override fun subjectsOf(appUuids: Set<Uuid>) = flow<Map<Uuid, io.rebble.libpebblecommon.permissions.PermissionSubject>> { answer.await(); emit(emptyMap()) }
            override fun pluginPermissions() = kotlinx.coroutines.flow.flowOf(emptyMap<String, io.rebble.libpebblecommon.permissions.PluginDefinedPermission>())
        }
        registry.registerPlugin(object : io.rebble.libpebblecommon.plugin.NativePlugin {
            override val pluginUuid = APP
            override val name = "test"
            override val description = ""
            override fun observe(category: String, item: String, properties: List<String>?, iconPixelSize: io.rebble.libpebblecommon.plugin.IconPixelSize?, limit: Int?) =
                kotlinx.coroutines.flow.emptyFlow<io.rebble.libpebblecommon.plugin.SourceEnvelope>()
            override val sources = emptyList<io.rebble.libpebblecommon.plugin.SourceDeclaration>()
        })
        val dispatcher = io.rebble.libpebblecommon.plugin.ActionDispatcher(
            registry, runner, backgroundScope.forScripts("the test"), permissions(FakePermissionDao(), installed = installed), unused(),
        )
        val request = """{"plugin":"$APP","action":"a","args":{"x":"${"x".repeat(BridgeLimits.LARGE - 1_000)}"}}"""
        repeat(20) { dispatcher.invoke(0, "{".padEnd(BridgeLimits.LARGE, 'x')) } // gives back what it took
        runCurrent()
        runner.evals.clear()
        for (id in 1..4) dispatcher.invoke(id, request)
        runCurrent()
        assertEquals(emptyList(), runner.evals)
        dispatcher.invoke(5, request)
        runCurrent()
        assertTrue("_signalActionResult(5," in runner.evals.single() && io.rebble.libpebblecommon.plugin.PluginErrors.RATE_LIMITED in runner.evals.single())
        answer.complete(Unit)
        runCurrent()
        assertEquals(5, runner.evals.size)
        dispatcher.invoke(6, request)
        runCurrent()
        assertFalse(io.rebble.libpebblecommon.plugin.PluginErrors.RATE_LIMITED in runner.evals.last())
    }

    /** One job that fails must not take the session with it: the script would never hear of anything again. */
    @Test fun aFailingJobLeavesTheWatchappsSessionAlive() = runTest {
        withRunner { app, runner ->
            runner.scope.launch { error("one job") }
            runCurrent()
            assertTrue(runner.scope.coroutineContext.job.isActive)
            val good = AppMessageRequest("""{"a":1}""")
            runner.outgoing.emit(good)
            runCurrent()
            assertTrue(good.state.value !is AppMessageRequest.State.Pending)
            app.stop()
            assertFalse(runner.scope.coroutineContext.job.isActive)
        }
    }

    private suspend fun TestScope.withRunner(test: suspend (PKJSApp, Runner) -> Unit) {
        val scope = io.rebble.libpebblecommon.di.ConnectionCoroutineScope(backgroundScope.coroutineContext)
        lateinit var runner: Runner
        val bindings = module { factory<JsRunner> { p -> Runner(info, device, p[5]).also { runner = it; it.scope = p[1] } } }
        val koin = object : io.rebble.libpebblecommon.di.LibPebbleKoinComponent {}.getKoin()
        koin.loadModules(listOf(bindings))
        try {
            val app = PKJSApp(device, Path("unused"), info, LockerEntry(APP, "1", "test", "watchapp", "test", true, "1", platforms = emptyList()), scope)
            app.start(kotlinx.coroutines.flow.emptyFlow())
            runCurrent()
            test(app, runner)
        } finally {
            koin.unloadModules(listOf(bindings))
        }
    }

    @Test fun positionRequestsAreBoundedAndTheIntervalIsANumber() = runTest {
        val permissions = permissions(FakePermissionDao())
        permissions.setDecisions(APP, mapOf(PluginPermissions.LOCATION to true))
        val intervals = mutableListOf<Duration>()
        val location = object : SystemGeolocation {
            override suspend fun getCurrentPosition(maximumAge: Duration?, timeout: Duration?, highAccuracy: Boolean) = awaitCancellation()
            override suspend fun watchPosition(interval: Duration, highAccuracy: Boolean): Flow<GeolocationPositionResult> = flow { intervals += interval }
        }
        val bindings = module { single { permissions }; single<SystemGeolocation> { location } }
        val koin = object : io.rebble.libpebblecommon.di.LibPebbleKoinComponent {}.getKoin()
        koin.loadModules(listOf(bindings))
        val delivered = mutableListOf<String>()
        val geo = object : GeolocationInterface(backgroundScope, { delivered += it }, APP) {}
        try {
            for (id in 1..BridgeLimits.POSITION_REQUESTS) geo.getCurrentPosition(id.toDouble(), Double.NaN, Double.POSITIVE_INFINITY, 0.0)
            runCurrent()
            assertEquals(emptyList(), delivered)
            geo.getCurrentPosition(17.0, 0.0, 0.0, 0.0)
            runCurrent()
            assertTrue("_resultGetError(17," in delivered.single())
            for (interval in listOf(Double.NaN, Double.POSITIVE_INFINITY, -1.0)) geo.watchPosition(1.0, interval, 0.0).also { runCurrent() }
            assertEquals(listOf(500.milliseconds, 1.days, 200.milliseconds), intervals)
        } finally {
            geo.clearAllWatches()
            koin.unloadModules(listOf(bindings))
        }
    }

    @Test fun askingForEndlessHostsDoesNotFillTheDatabase() = runTest {
        val dao = FakePermissionDao()
        dao.insertOrReplaceAll((1..BridgeLimits.PERMISSION_ROWS).map { LockerAppPermission(APP, "Internet/h$it.example", null, requestedAtMs = 1) })
        permissions(dao).request(subject(), "Internet/one-more.example")
        assertEquals(BridgeLimits.PERMISSION_ROWS, dao.rows.value.size)
    }

    @Test fun aSubscriptionThatEndedTakesNoRoom() = runTest {
        val runner = Runner(info, device)
        val registry = io.rebble.libpebblecommon.plugin.PluginRegistry(emptySet(), MapSettings())
        val nobody = object : io.rebble.libpebblecommon.permissions.InstalledApps {
            override fun subjectsOf(appUuids: Set<Uuid>) = kotlinx.coroutines.flow.flowOf(emptyMap<Uuid, io.rebble.libpebblecommon.permissions.PermissionSubject>())
            override fun pluginPermissions() = kotlinx.coroutines.flow.flowOf(emptyMap<String, io.rebble.libpebblecommon.permissions.PluginDefinedPermission>())
        }
        registry.registerPlugin(object : io.rebble.libpebblecommon.plugin.NativePlugin {
            override val pluginUuid = Uuid.random()
            override val name = "test"
            override val description = ""
            override fun observe(category: String, item: String, properties: List<String>?, iconPixelSize: io.rebble.libpebblecommon.plugin.IconPixelSize?, limit: Int?) =
                kotlinx.coroutines.flow.emptyFlow<io.rebble.libpebblecommon.plugin.SourceEnvelope>()
            override val sources = listOf(io.rebble.libpebblecommon.plugin.SourceDeclaration("c", listOf("i")))
        })
        val dispatcher = io.rebble.libpebblecommon.plugin.SourceDispatcher(registry, runner, backgroundScope.forScripts("the test"), permissions(FakePermissionDao(), installed = nobody), unused())
        for (id in 1..BridgeLimits.SUBSCRIPTIONS + 5) {
            dispatcher.subscribe(id, """{"category":"c","item":"i"}""")
            runCurrent()
        }
        assertEquals(BridgeLimits.SUBSCRIPTIONS + 5, runner.evals.size)
        assertTrue(runner.evals.none { io.rebble.libpebblecommon.plugin.PluginErrors.RATE_LIMITED in it })
    }

    @Test fun subscriptionsAreBounded() = runTest {
        val runner = Runner(info, device)
        val registry = io.rebble.libpebblecommon.plugin.PluginRegistry(emptySet(), MapSettings())
        val scope = backgroundScope.forScripts("the test")
        val forever = object : io.rebble.libpebblecommon.permissions.InstalledApps {
            override fun subjectsOf(appUuids: Set<Uuid>) = flow<Map<Uuid, io.rebble.libpebblecommon.permissions.PermissionSubject>> { awaitCancellation() }
            override fun pluginPermissions() = kotlinx.coroutines.flow.flowOf(emptyMap<String, io.rebble.libpebblecommon.permissions.PluginDefinedPermission>())
        }
        registry.registerPlugin(object : io.rebble.libpebblecommon.plugin.NativePlugin {
            override val pluginUuid = Uuid.random()
            override val name = "test"
            override val description = ""
            override fun observe(category: String, item: String, properties: List<String>?, iconPixelSize: io.rebble.libpebblecommon.plugin.IconPixelSize?, limit: Int?) =
                kotlinx.coroutines.flow.emptyFlow<io.rebble.libpebblecommon.plugin.SourceEnvelope>()
            override val sources = listOf(io.rebble.libpebblecommon.plugin.SourceDeclaration("c", listOf("i")))
        })
        val dispatcher = io.rebble.libpebblecommon.plugin.SourceDispatcher(registry, runner, scope, permissions(FakePermissionDao(), installed = forever), unused())
        for (id in 1..BridgeLimits.SUBSCRIPTIONS + 1) dispatcher.subscribe(id, """{"category":"c","item":"i"}""")
        runCurrent()
        assertTrue("_signalSourceError(${BridgeLimits.SUBSCRIPTIONS + 1}," in runner.evals.single(), runner.evals.toString())
        dispatcher.unsubscribe(1)
        runCurrent()
        dispatcher.subscribe(100, """{"category":"c","item":"i"}""")
        runCurrent()
        assertEquals(1, runner.evals.size)
    }
}
