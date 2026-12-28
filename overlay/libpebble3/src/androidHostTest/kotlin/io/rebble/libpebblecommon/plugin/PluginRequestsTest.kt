package io.rebble.libpebblecommon.plugin

import io.rebble.libpebblecommon.js.BridgeLimits
import io.rebble.libpebblecommon.permissions.APP
import io.rebble.libpebblecommon.permissions.FakePermissionDao
import io.rebble.libpebblecommon.permissions.permissions
import io.rebble.libpebblecommon.plugin.files.FakePluginFileSystem
import io.rebble.libpebblecommon.plugin.files.FileAccessMode
import io.rebble.libpebblecommon.plugin.files.PluginFileAccess
import io.rebble.libpebblecommon.plugin.files.PluginFileSystemJsBridge
import io.rebble.libpebblecommon.plugin.files.file
import io.rebble.libpebblecommon.plugin.files.readAtMost
import io.rebble.libpebblecommon.storage.SecureStorage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

private const val VAULT = "content://docs/tree/Vault"
private const val THEIRS = "content://docs/tree/Theirs"
private val TOO_LONG = "x".repeat(BridgeLimits.FILE_BYTES.toInt() + 1)

/**
 * The operations behind the plugin engine's promises, each called as a hostile plugin would. An
 * operation without a row in docs/js-bridge.md or without a hostile call here fails the first test.
 */
class PluginRequestsTest {
    private val fileSystem = FakePluginFileSystem()

    private val secrets = object : SecureStorage {
        val values = mutableMapOf<String, String>()
        override suspend fun get(key: String) = values[key]
        override suspend fun set(key: String, value: String) { values[key] = value }
        override suspend fun remove(key: String) { values.remove(key) }
        override suspend fun count() = values.size
        override suspend fun destroy() = values.clear()
    }

    /** Every one of these is refused. */
    private val hostile: Map<String, List<String>> = mapOf(
        "_PluginSecureStorageBridge.getItem" to listOf("", ""","key":"""""", ""","key":{}"""),
        "_PluginSecureStorageBridge.setItem" to listOf(
            "", ""","key":"a"""", ""","key":"a","value":1""", ""","key":"a","value":"${"x".repeat(BridgeLimits.SMALL + 1)}"""",
            ""","key":"${"x".repeat(BridgeLimits.NAME + 1)}","value":"a"""",
        ),
        "_PluginSecureStorageBridge.removeItem" to listOf("", ""","key":[]"""),
        "_PluginFileSystemBridge.grants" to listOf(),
        "_PluginFileSystemBridge.queryPermission" to listOf("", ""","id":"$VAULT","mode":"everything""""),
        "_PluginFileSystemBridge.getHandle" to listOf("", ""","id":"$THEIRS"""", ""","id":"content://nobody"""", ""","id":{}"""),
        "_PluginFileSystemBridge.stat" to listOf(""","id":"$THEIRS","path":[]""", ""","id":"$VAULT","path":[".."]""", ""","id":"$VAULT","path":"a""""),
        "_PluginFileSystemBridge.list" to listOf(""","id":"$THEIRS","path":[]""", ""","id":"$VAULT","path":["a/b"]""", ""","id":"$VAULT","path":["a.txt"]"""),
        "_PluginFileSystemBridge.read" to listOf(
            ""","id":"$THEIRS","path":["b.txt"]""", ""","id":"$VAULT","path":["..","b.txt"]""", ""","id":"$VAULT","path":["big"]""",
            ""","id":"$VAULT","path":["a.txt"],"encoding":"none"""",
        ),
        "_PluginFileSystemBridge.write" to listOf(
            ""","id":"$THEIRS","path":["b.txt"],"data":""""", ""","id":"$VAULT","path":["a.txt"]""", ""","id":"$VAULT","path":["a.txt"],"data":"not base64!"""",
            ""","id":"$VAULT","path":["a.txt"],"data":"${"AAAA".repeat(BridgeLimits.FILE_BYTES.toInt() / 3 + 2)}"""",
        ),
        "_PluginFileSystemBridge.openWritable" to listOf(""","id":"$THEIRS","path":[]""", ""","id":"$VAULT","path":["big"],"keepExistingData":true"""),
        "_PluginFileSystemBridge.mkdir" to listOf(""","id":"$THEIRS","path":["d"]""", ""","id":"$VAULT","path":["."]"""),
        "_PluginFileSystemBridge.remove" to listOf(""","id":"$THEIRS","path":[]""", ""","id":"$VAULT","path":[""]"""),
        "_PluginFileSystemBridge.streamWrite" to listOf(
            "", ""","stream":99,"text":"a"""", ""","stream":"x","text":"a"""", ""","stream":1""", ""","stream":1,"data":"not base64!"""",
            ""","stream":1,"text":"$TOO_LONG"""",
        ),
        "_PluginFileSystemBridge.streamTruncate" to listOf(
            ""","stream":99,"size":0""", ""","stream":1""", ""","stream":1,"size":-1""", ""","stream":1,"size":1e3""",
            ""","stream":1,"size":2147483647""", ""","stream":1,"size":9223372036854775807""", ""","stream":1,"size":${BridgeLimits.FILE_BYTES + 1}""",
        ),
        "_PluginFileSystemBridge.streamClose" to listOf("", ""","stream":99""", ""","stream":-1"""),
        "_PluginFileSystemBridge.streamAbort" to listOf("", ""","stream":99""", ""","stream":{}"""),
    )

    @Test fun everyOperationHasARowAndAHostileCall() {
        val plugin = "src/commonMain/kotlin/io/rebble/libpebblecommon/plugin"
        fun operations(bridge: String, file: String) = File("$plugin/$file").readText().substringBefore("companion object").let { source ->
            Regex("""operation == "(\w+)"""").findAll(source).map { it.groupValues[1] } +
                source.split("when (operation) {").drop(1).flatMap(::branches)
        }.map { "$bridge.$it" }.toSet()
        val found = operations("_PluginSecureStorageBridge", "PluginSecureStorageJsBridge.kt") +
            operations("_PluginFileSystemBridge", "files/PluginFileSystemJsBridge.kt")
        assertTrue(found.size > 15, "the search itself is broken: $found")
        val rows = File("../../docs/js-bridge.md").readLines()
            .mapNotNull { Regex("""^\| `(_Plugin(?:SecureStorage|FileSystem)Bridge\.\w+)` \|""").find(it)?.groupValues?.get(1) }
            .filterNot { it.endsWith(".request") }
        assertEquals(found.sorted(), rows.sorted(), "rows of docs/js-bridge.md")
        assertEquals(found.sorted(), hostile.keys.sorted(), "hostile calls")
        // The one that takes nothing can't be called wrongly; whatever it is given, it lists only this plugin's.
        assertEquals(setOf("_PluginFileSystemBridge.grants"), hostile.filterValues { it.isEmpty() }.keys)
        assertEquals(4, File(plugin).walk().count { it.extension == "kt" && ": PromiseJsBridge(" in it.readText() }, "bridges that take operations or one kind of request")
    }

    private fun branches(source: String): List<String> {
        var depth = 1
        val found = mutableListOf<String>()
        for (line in source.lines()) {
            if (depth == 1) Regex("""^\s*"(\w+)" ->""").find(line)?.let { found += it.groupValues[1] }
            depth += line.count { it == '{' } - line.count { it == '}' }
            if (depth <= 0) break
        }
        return found
    }

    private fun bridgeTest(block: suspend (secrets: (String) -> String, files: (String) -> String) -> Unit) = runTest {
        val dao = FakePermissionDao()
        val access = PluginFileAccess(permissions(dao), dao, fileSystem)
        fileSystem.dir(VAULT) {
            file("a.txt", "mine")
            children["big"] = FakePluginFileSystem.File(// Plain text, so that the answer alone would not be too long.
                ByteArray(BridgeLimits.FILE_BYTES.toInt() + 1) { 'x'.code.toByte() })
        }
        fileSystem.dir(THEIRS) { file("b.txt", "theirs") }
        access.grantPluginFile(APP, VAULT, FileAccessMode.ReadWrite, VAULT)
        access.grantPluginFile(kotlin.uuid.Uuid.random(), THEIRS, FileAccessMode.ReadWrite, THEIRS)
        val replies = mutableListOf<String>()
        val scope = CoroutineScope(backgroundScope.coroutineContext + UnconfinedTestDispatcher(testScheduler))
        val bridges = listOf(
            PluginSecureStorageJsBridge(scope, { replies += it }, secrets),
            PluginFileSystemJsBridge(scope, { replies += it }, APP, access, fileSystem),
        ).map { bridge ->
            { request: String ->
                val before = replies.size
                bridge.dispatch("request", listOf(1, request))
                assertEquals(before + 1, replies.size, "one answer to ${request.take(80)}")
                replies.last()
            }
        }
        block(bridges[0], bridges[1])
    }

    @Test fun hostileOperationsAreRefusedAndChangeNothing() = bridgeTest { secret, file ->
        assertTrue("result" in file("""{"operation":"openWritable","id":"$VAULT","path":["new.txt"]}"""))
        for ((name, calls) in hostile) for (rest in calls) {
            val (bridge, operation) = name.split(".")
            val request = """{"operation":"$operation"$rest}"""
            val answer = if (bridge == "_PluginSecureStorageBridge") secret(request) else file(request)
            assertTrue("\"error\"" in answer, "$name took ${rest.take(80)}: ${answer.take(200)}")
        }
        assertEquals(emptyMap(), secrets.values)
        assertEquals("theirs", (((fileSystem.roots[THEIRS] as FakePluginFileSystem.Dir).children["b.txt"]) as FakePluginFileSystem.File).bytes.decodeToString())
        assertEquals(setOf("a.txt", "big"), (fileSystem.roots[VAULT] as FakePluginFileSystem.Dir).children.keys)
        assertTrue(THEIRS !in file("""{"operation":"grants","id":"$THEIRS"}"""))
    }

    @Test fun secureStorageHasRoomForSoManyValues() = bridgeTest { secret, _ ->
        fun set(key: String) = secret("""{"operation":"setItem","key":"$key","value":"x"}""")
        repeat(BridgeLimits.SECRETS) { assertTrue("result" in set("k$it")) }
        assertTrue("is full" in set("more"))
        assertTrue("result" in set("k0"), "one that is there can be replaced")
        assertEquals(BridgeLimits.SECRETS, secrets.values.size)
    }

    @Test fun openStreamsShareTheirRoom() = bridgeTest { _, file ->
        fun open() = file("""{"operation":"openWritable","id":"$VAULT","path":["new.txt"]}""")
        fun grow(stream: Int, size: Long) = file("""{"operation":"streamTruncate","stream":$stream,"size":$size}""")
        repeat(BridgeLimits.OPEN_FILE_STREAMS) { assertTrue("result" in open()) }
        assertTrue("\"error\"" in open())
        val full = (BridgeLimits.FILE_STREAM_BYTES_IN_ALL / BridgeLimits.FILE_BYTES).toInt()
        for (stream in 1..full) assertTrue("\"error\"" !in grow(stream, BridgeLimits.FILE_BYTES))
        assertTrue("\"error\"" in grow(full + 1, 1))
        assertTrue("\"error\"" in file("""{"operation":"streamWrite","stream":${full + 1},"text":"a"}"""))
        assertTrue("\"error\"" in file("""{"operation":"streamWrite","stream":${full + 1},"data":"AAAA"}"""))
        file("""{"operation":"streamAbort","stream":1}""")
        assertTrue("\"error\"" !in grow(full + 1, 1), "a closed one makes room")
    }

    @Test fun oneFileAtATimeIsInMemory() = runTest {
        val dao = FakePermissionDao()
        fileSystem.dir(VAULT) { file("a.txt", "mine") }
        var reading = 0
        var most = 0
        val slow = object : io.rebble.libpebblecommon.plugin.files.PluginFileSystem by fileSystem {
            override suspend fun read(scope: String, path: List<String>): ByteArray {
                most = maxOf(most, ++reading)
                kotlinx.coroutines.delay(10)
                reading--
                return fileSystem.read(scope, path)
            }
        }
        val access = PluginFileAccess(permissions(dao), dao, slow)
        access.grantPluginFile(APP, VAULT, FileAccessMode.ReadWrite, VAULT)
        val replies = mutableListOf<String>()
        val files = PluginFileSystemJsBridge(backgroundScope, { replies += it }, APP, access, slow)
        repeat(5) { files.dispatch("request", listOf(it, """{"operation":"read","id":"$VAULT","path":["a.txt"]}""")) }
        repeat(5) { files.dispatch("request", listOf(it, """{"operation":"openWritable","id":"$VAULT","path":["a.txt"],"keepExistingData":true}""")) }
        testScheduler.advanceTimeBy(1_000)
        assertEquals(10, replies.count { "result" in it }, replies.toString())
        assertEquals(1, most)
    }

    /** A file can be offered without its size, which then counts as 0. */
    @Test fun aFileWithoutASizeIsReadOnlySoFar() {
        var given = 0L
        val endless = object : java.io.InputStream() {
            override fun read() = error("one by one")
            override fun read(b: ByteArray, off: Int, len: Int): Int = if (given > 4 * BridgeLimits.FILE_BYTES) -1 else len.also { given += it }
        }
        assertFailsWith<IllegalArgumentException> { endless.readAtMost() }
        assertTrue(given < 2 * BridgeLimits.FILE_BYTES)
        val whole = ByteArray(BridgeLimits.FILE_BYTES.toInt()) { it.toByte() }
        assertContentEquals(whole, whole.inputStream().readAtMost())
        val source = File("src/androidMain/kotlin/io/rebble/libpebblecommon/plugin/files/PluginFileSystem.android.kt").readText()
        assertEquals(1, Regex("""openInputStream\(""").findAll(source).count())
        assertTrue("openInputStream(file.uri)?.use { it.readAtMost() }" in source)
    }

    // ------------------------------------------------------------------ the promises themselves

    private class Bridge(scope: CoroutineScope, eval: (String) -> Unit, val answer: suspend () -> JsonElement) :
        PromiseJsBridge(scope, eval, "_Test", "reply", "failed") {
        override suspend fun handle(request: JsonObject) = answer()
    }

    @Test fun whatFailsInARequestRejectsItsPromise() = runTest {
        val replies = mutableListOf<String>()
        val scope = CoroutineScope(backgroundScope.coroutineContext + UnconfinedTestDispatcher(testScheduler))
        for (failure in listOf(OutOfMemoryError(), StackOverflowError(), IllegalStateException())) {
            Bridge(scope, { replies += it }) { throw failure }.dispatch("request", listOf(1, "{}"))
        }
        assertEquals(3, replies.count { it.startsWith("globalThis.reply(1,{\"error\"") })
    }

    @Test fun anAnswerThatIsTooLongRejectsThePromise() = runTest {
        val replies = mutableListOf<String>()
        val scope = CoroutineScope(backgroundScope.coroutineContext + UnconfinedTestDispatcher(testScheduler))
        Bridge(scope, { replies += it }) { kotlinx.serialization.json.JsonPrimitive("x".repeat(BridgeLimits.ANSWER_CHARS)) }.dispatch("request", listOf(1, "{}"))
        assertTrue(replies.single().startsWith("globalThis.reply(1,{\"error\""))
    }

    @Test fun requestsThatWaitAreBoundedAndWorkedOnAFewAtATime() = runTest {
        val replies = mutableListOf<String>()
        var working = 0
        val bridge = Bridge(CoroutineScope(backgroundScope.coroutineContext + UnconfinedTestDispatcher(testScheduler)), { replies += it }) {
            working++
            awaitCancellation()
        }
        repeat(BridgeLimits.PROMISES) { bridge.dispatch("request", listOf(it, "{}")) }
        assertEquals(BridgeLimits.PROMISES_AT_ONCE, working)
        assertEquals(emptyList(), replies)
        bridge.dispatch("request", listOf(5_000, "{}"))
        assertTrue(replies.single().startsWith("globalThis.reply(5000,{\"error\""))
        bridge.close()
    }

    @Test fun theTextOfWaitingRequestsIsBounded() = runTest {
        val replies = mutableListOf<String>()
        val bridge = Bridge(backgroundScope, { replies += it }) { JsonNull }
        val request = "{\"a\":\"" + "x".repeat((BridgeLimits.PROMISE_CHARS / 2).toInt()) + "\"}"
        bridge.dispatch("request", listOf(1, request))
        bridge.dispatch("request", listOf(2, request))
        assertTrue(replies.single().startsWith("globalThis.reply(2,{\"error\""))
        testScheduler.runCurrent()
        bridge.dispatch("request", listOf(3, request))
        testScheduler.runCurrent()
        assertEquals(1, replies.count { "error" in it })
    }
}
