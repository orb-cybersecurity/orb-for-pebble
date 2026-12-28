package io.rebble.libpebblecommon.fuzz

import TestPebbleProtocolHandler
import android.content.ContextWrapper
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.endpointmanager.AppFetchProvider
import io.rebble.libpebblecommon.connection.endpointmanager.putbytes.PutBytesSession
import io.rebble.libpebblecommon.database.dao.LockerEntryRealDao
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import io.rebble.libpebblecommon.disk.pbw.PbwApp
import io.rebble.libpebblecommon.disk.pbw.toLockerEntry
import io.rebble.libpebblecommon.locker.Locker
import io.rebble.libpebblecommon.locker.LockerPBWCache
import io.rebble.libpebblecommon.metadata.WatchType
import io.rebble.libpebblecommon.packets.AppFetchRequest
import io.rebble.libpebblecommon.packets.AppFetchResponse
import io.rebble.libpebblecommon.packets.PutBytesAbort
import io.rebble.libpebblecommon.packets.PutBytesAppInit
import io.rebble.libpebblecommon.packets.PutBytesOutgoingPacket
import io.rebble.libpebblecommon.packets.PutBytesResponse
import io.rebble.libpebblecommon.packets.PutBytesResult
import io.rebble.libpebblecommon.services.AppFetchService
import io.rebble.libpebblecommon.services.PutBytesService
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.io.files.Path
import java.io.File
import java.lang.reflect.Proxy
import java.nio.file.Files
import java.util.concurrent.CopyOnWriteArrayList
import java.util.zip.ZipOutputStream
import java.util.zip.ZipEntry
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.Instant
import kotlin.uuid.Uuid

/** Damaged watchapps that Orb has already stored. */
class MalformedBundleTest {
    private val dir: File = Files.createTempDirectory("malformed-bundle").toFile()
    private val context = AppContext(object : ContextWrapper(null) {
        override fun getFilesDir() = dir
        override fun getCacheDir() = File(dir, "cache")
    })
    private val cache = object : LockerPBWCache(context) {
        override suspend fun handleCacheMiss(appId: Uuid, version: String, locker: Locker): Path? = null
    }
    private val app = Uuid.parse("5bfacb04-9449-461e-b3e6-7637d490ed53")

    @AfterTest fun cleanUp() { dir.deleteRecursively() }

    /** A locker that has only what reading an app takes. The rest of it needs most of the app. */
    private fun locker(table: LockerEntryRealDao): Locker {
        val unsafe = Class.forName("sun.misc.Unsafe").getDeclaredField("theUnsafe").apply { isAccessible = true }.get(null)
        val locker = unsafe.javaClass.getMethod("allocateInstance", Class::class.java).invoke(unsafe, Locker::class.java) as Locker
        for ((name, value) in listOf("lockerEntryDao" to table, "lockerPBWCache" to cache)) {
            Locker::class.java.getDeclaredField(name).apply { isAccessible = true }.set(locker, value)
        }
        return locker
    }

    private fun stored(version: String) = File(dir, "pbw/${app}_$version.pbw").also { it.parentFile!!.mkdirs() }

    @Test fun watchThatStopsAnsweringEndsItsInstallAndNotTheNextOne() = runBlocking {
        stored("").writeBytes(javaClass.classLoader!!.getResourceAsStream("variant_chalk_only.pbw")!!.use { it.readBytes() })
        // What PutBytesService ends with when no answer comes, without its 45 seconds of waiting.
        assertEquals(emptyList(), problemsOfTwoFetches { withTimeout(1.milliseconds) { awaitCancellation() } })
    }

    /** The watch asks twice for the app, and both times it has to get an answer. */
    private suspend fun problemsOfTwoFetches(onInstall: suspend () -> Unit = {}): List<Throwable> {
        val problems = CopyOnWriteArrayList<Throwable>()
        val scope = ConnectionCoroutineScope(SupervisorJob() + Dispatchers.Default + CoroutineExceptionHandler { _, e -> problems += e })
        val answers = Channel<AppFetchResponse>(Channel.UNLIMITED)
        val handler = TestPebbleProtocolHandler { packet ->
            if (packet is AppFetchResponse) answers.send(packet)
            if (packet is PutBytesAppInit) onInstall()
            if (packet is PutBytesOutgoingPacket && packet !is PutBytesAbort) scope.launch {
                receivePacket(PutBytesResponse().apply { result.set(PutBytesResult.ACK.value); cookie.set(7u) })
            }
        }
        try {
            val fetches = AppFetchService(handler, scope).apply { init() }
            val putBytes = PutBytesService(handler, scope).apply { init() }
            AppFetchProvider(cache, fetches, PutBytesSession(putBytes), scope, locker(empty())).init(WatchType.CHALK)
            repeat(2) {
                withTimeout(20.seconds) {
                    fetches.receivedMessages.send(AppFetchRequest().apply { uuid.set(app) })
                    answers.receive()
                }
            }
            delay(200)
            return problems.toList()
        } finally {
            scope.cancel()
        }
    }

    @Test fun pageThatIsTooLargeIsNoPage() = runBlocking {
        val file = stored("1.0")
        ZipOutputStream(file.outputStream()).use { zip ->
            for ((name, text) in listOf("appinfo.json" to APPINFO, "config.html" to "x".repeat((8 shl 20) + 1), "small.html" to "ok")) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(text.encodeToByteArray())
            }
        }
        val entry = PbwApp(Path(file.path)).toLockerEntry(Instant.fromEpochSeconds(0), orderIndex = 0)
        val table = Proxy.newProxyInstance(javaClass.classLoader, arrayOf(LockerEntryRealDao::class.java)) { _, method, _ ->
            check(method.name.startsWith("getEntryFlow")) { method.name }
            flowOf(entry)
        } as LockerEntryRealDao
        val locker = locker(table)
        assertEquals("ok", locker.getAppFile(app, "small.html"))
        assertNull(locker.getAppFile(app, "config.html"))
        assertNull(locker.appConfigPageUrl(app))
    }

    private companion object {
        const val APPINFO = """{"uuid": "5bfacb04-9449-461e-b3e6-7637d490ed53", "shortName": "a", "versionLabel": "1.0", "configPage": "config.html", "resources": {"media": []}}"""
    }
}
