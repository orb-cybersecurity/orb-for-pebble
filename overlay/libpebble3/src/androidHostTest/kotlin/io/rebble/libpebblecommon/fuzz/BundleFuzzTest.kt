package io.rebble.libpebblecommon.fuzz

import android.content.ContextWrapper
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.rebble.libpebblecommon.PacketPriority
import io.rebble.libpebblecommon.WatchConfig
import io.rebble.libpebblecommon.asFlow
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.PebbleProtocolHandler
import io.rebble.libpebblecommon.connection.PebbleSocketIdentifier
import io.rebble.libpebblecommon.connection.PhoneCapabilities
import io.rebble.libpebblecommon.connection.PlatformFlags
import io.rebble.libpebblecommon.connection.endpointmanager.FirmwareUpdateTrigger
import io.rebble.libpebblecommon.connection.endpointmanager.LastFirmwareUpdateStates
import io.rebble.libpebblecommon.connection.endpointmanager.PendingFirmwareInstalls
import io.rebble.libpebblecommon.connection.endpointmanager.RealFirmwareUpdater
import io.rebble.libpebblecommon.connection.endpointmanager.asFirmwareVersion
import io.rebble.libpebblecommon.connection.endpointmanager.putbytes.PutBytesSession
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import io.rebble.libpebblecommon.disk.pbw.PbwApp
import io.rebble.libpebblecommon.disk.pbw.bestVariantFor
import io.rebble.libpebblecommon.disk.pbw.toLockerEntry
import io.rebble.libpebblecommon.disk.pbz.PbzFirmware
import io.rebble.libpebblecommon.metadata.WatchHardwarePlatform
import io.rebble.libpebblecommon.metadata.WatchType
import io.rebble.libpebblecommon.permissions.requestedPermissions
import io.rebble.libpebblecommon.protocolhelpers.PebblePacket
import io.rebble.libpebblecommon.services.FirmwareVersion
import io.rebble.libpebblecommon.services.PutBytesService
import io.rebble.libpebblecommon.services.SystemService
import io.rebble.libpebblecommon.services.WatchInfo
import io.rebble.libpebblecommon.web.FirmwareDownloader
import io.rebble.libpebblecommon.web.FirmwareUpdateManager
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.io.RawSource
import kotlinx.io.buffered
import kotlinx.io.files.Path
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.util.concurrent.atomic.AtomicReference
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import kotlin.random.Random
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.time.Instant

/**
 * Watchapp and firmware files. They come from a store, from the web and from other apps. A reader
 * may refuse one with the exceptions in [refusal], which every place that opens a file catches.
 */
class BundleFuzzTest {
    private val dir: File = Files.createTempDirectory("fuzz-bundle").toFile()
    private val file = File(dir, "bundle")
    private val refusal = { e: Throwable -> e is IllegalStateException || e is IllegalArgumentException || e is IOException }

    // Text in a file may be 1 MiB for each platform, and it is read more than once.
    private val allocationLimit = { _: Int -> 768L shl 20 }

    @AfterTest fun cleanUp() { dir.deleteRecursively() }

    @Test fun watchapps() = quietly {
        val apps = listOf("variant_root_and_chalk.pbw", "variant_chalk_only.pbw", "variant_no_target_platforms.pbw").map { entries(resource(it)) } +
            listOf(entries(resource("variant_root_and_chalk.pbw")).also { it["appinfo.json"] = FULL_APPINFO.encodeToByteArray() })
        Fuzzer(
            name = "watchapps",
            seeds = apps.map(::zip),
            generate = { changed(apps.random(it), it) },
            maxSize = 1 shl 20,
            allocationLimit = allocationLimit,
            refusal = refusal,
        ) { bytes ->
            file.writeBytes(bytes)
            val app = PbwApp(Path(file.path))
            // Each of these is one the app calls by itself, so one refusal must not hide the others.
            val results = listOf<() -> Any?>(
                { app.info.encoded() },
                { app.requestedPermissions().all.size },
                { app.toLockerEntry(Instant.fromEpochSeconds(0), orderIndex = 0).platforms.size },
                { app.getTextFile("appinfo.json")?.length?.countLeadingZeroBits() },
                { app.hasPKJS },
            ) + WatchType.entries.map { type ->
                {
                    app.bestVariantFor(type)?.also { variant ->
                        app.getBinaryFor(variant)?.use(::drain)
                        app.getResourcesFor(variant)?.use(::drain)
                        app.getWorkerFor(variant)?.use(::drain)
                    }
                }
            }
            results.joinToString { result ->
                try { "${result()}" } catch (e: Exception) { if (refusal(e)) Fuzzer.origin(e) else throw e }
            }
        }.run()
    }

    private fun io.rebble.libpebblecommon.metadata.pbw.appinfo.PbwAppInfo.encoded() = "${toString().isNotEmpty()} ${loadablePlugin != null}"

    @Test fun firmware() = quietly {
        val bundles = listOf("normal_asterix_test.pbz", "normal_obelix_test.pbz").map { entries(resource(it)) }
        Fuzzer(
            name = "firmware",
            seeds = bundles.map(::zip),
            generate = { changed(bundles.random(it), it) },
            maxSize = 1 shl 20,
            allocationLimit = allocationLimit,
            refusal = refusal,
        ) { bytes ->
            file.writeBytes(bytes)
            install(bytes.size)
            PbzFirmware(Path(file.path)).manifests.joinToString { manifest ->
                manifest.getFirmware().use(::drain)
                manifest.getResources()?.use(::drain)
                "${manifest.manifest.asFirmwareVersion() != null} ${manifest.manifest.firmware.slot}"
            }
        }.run()
    }

    /** What the app does with a firmware file that the user picks, up to the first answer of the watch. */
    private fun install(pick: Int) {
        val problem = AtomicReference<Throwable>()
        val scope = ConnectionCoroutineScope(SupervisorJob() + Dispatchers.Unconfined + CoroutineExceptionHandler { _, e -> problem.compareAndSet(null, e) })
        val watch = PebbleSocketIdentifier("fuzz")
        val handler = object : PebbleProtocolHandler {
            override val inboundMessages = MutableSharedFlow<PebblePacket>()
            override val rawInboundMessages = emptyFlow<ByteArray>()
            override suspend fun send(message: PebblePacket, priority: PacketPriority) = Unit
            override suspend fun send(message: ByteArray, priority: PacketPriority) = Unit
        }
        val context = AppContext(object : ContextWrapper(null) {
            override fun getCacheDir() = File(dir, "cache")
            override fun getFilesDir() = File(dir, "files")
        })
        val updates = object : FirmwareUpdateManager {
            override fun init(watchInfo: WatchInfo) = Unit
            override fun checkForUpdates(force: Boolean) = Unit
            override val availableUpdates = emptyFlow<io.rebble.libpebblecommon.connection.FirmwareUpdateCheckState>()
        }
        val config = WatchConfig().asFlow()
        try {
            RealFirmwareUpdater(
                watch, SystemService(handler, scope, PhoneCapabilities(emptySet()), PlatformFlags(0u), config), PutBytesSession(PutBytesService(handler, scope)),
                FirmwareDownloader(HttpClient(MockEngine { error("no network here") }), context), scope, updates, PendingFirmwareInstalls(), LastFirmwareUpdateStates(), config,
            ).apply {
                init(
                    watchPlatform = if (pick % 2 == 0) WatchHardwarePlatform.CORE_ASTERIX else WatchHardwarePlatform.CORE_OBELIX_PVT,
                    runningSlot = listOf(null, 0, 1)[pick % 3],
                    supportsResume = false,
                    runningFwVersion = FirmwareVersion.from("v4.9.99", pick % 5 == 0, "", Instant.fromEpochSeconds(0), isDualSlot = pick % 3 != 0, isSlot0 = pick % 3 == 1)!!,
                )
                sideloadFirmware(Path(file.path), FirmwareUpdateTrigger.entries.first())
            }
        } finally {
            scope.cancel()
        }
        problem.get()?.let { throw AssertionError("installing it ends the connection: $it", it) }
    }

    /** Reads all of it and keeps nothing, as sending it to the watch does. */
    private fun drain(source: RawSource) {
        val buffered = source.buffered()
        val buffer = ByteArray(8192)
        while (buffered.readAtMostTo(buffer) != -1) Unit
    }

    private fun changed(entries: Map<String, ByteArray>, random: Random): ByteArray {
        val changed = LinkedHashMap(entries)
        repeat(1 + random.nextInt(2)) {
            val name = changed.keys.random(random)
            val old = changed.getValue(name)
            when {
                name.endsWith(".json") && random.nextInt(6) != 0 -> changed[name] = JsonChanges.change(String(old, Charsets.UTF_8), random).encodeToByteArray()
                random.nextInt(4) == 0 -> changed.remove(name)
                random.nextInt(4) == 0 -> { changed.remove(name); changed["../$name"] = old }
                random.nextInt(60) == 0 -> changed[name] = old.copyOf(20 shl 20)
                else -> changed[name] = Fuzzer.mutate(old, random, emptyList())
            }
            if (changed.isEmpty()) return zip(changed)
        }
        // The app checks sizes and checksums that the manifest names.
        if (random.nextBoolean()) repairManifests(changed)
        val zip = zip(changed)
        return if (random.nextInt(4) == 0) Fuzzer.mutate(zip, random, emptyList()) else zip
    }

    private fun repairManifests(entries: MutableMap<String, ByteArray>) {
        for ((name, manifest) in entries.entries.filter { it.key.endsWith("manifest.json") }.map { it.key to it.value }) {
            val inside = name.removeSuffix("manifest.json")
            var text = String(manifest, Charsets.UTF_8)
            for (part in listOf("firmware" to "tintin_fw.bin", "resources" to "system_resources.pbpack")) {
                val content = entries[inside + part.second] ?: continue
                val at = text.indexOf("\"${part.first}\"")
                if (at < 0) continue
                val crc = CRC32().apply { update(content) }.value
                text = text.substring(0, at) + text.substring(at).replaceFirst(Regex("\"size\": \\d+"), "\"size\": ${content.size}").replaceFirst(Regex("\"crc\": \\d+"), "\"crc\": $crc")
            }
            entries[name] = text.encodeToByteArray()
        }
    }

    private fun resource(name: String) = javaClass.classLoader!!.getResourceAsStream(name)!!.use { it.readBytes() }

    private fun entries(zip: ByteArray): LinkedHashMap<String, ByteArray> = LinkedHashMap<String, ByteArray>().also { all ->
        ZipInputStream(ByteArrayInputStream(zip)).use { input ->
            generateSequence { input.nextEntry }.filterNot { it.isDirectory }.forEach { all[it.name] = input.readBytes() }
        }
    }

    private fun zip(entries: Map<String, ByteArray>): ByteArray = ByteArrayOutputStream().also { out ->
        ZipOutputStream(out).use { zip ->
            entries.forEach { (name, content) -> zip.putNextEntry(ZipEntry(name)); zip.write(content); zip.closeEntry() }
        }
    }.toByteArray()

    private companion object {
        val FULL_APPINFO = """
            {"uuid": "5bfacb04-9449-461e-b3e6-7637d490ed53", "shortName": "fuzz", "longName": "Fuzz", "companyName": "test",
             "versionCode": 1.5, "versionLabel": "1.0", "sdkVersion": "3", "targetPlatforms": ["aplite", "basalt", "chalk"],
             "appKeys": {"one": 1, "two": 2}, "capabilities": ["location", "configurable", "health"], "manifestVersion": 2,
             "watchapp": {"watchface": true, "hiddenApp": false, "onlyShownOnCommunication": false},
             "companionApp": {"android": {"url": "https://example.com", "apps": [{"pkg": "com.example.app", "sha256": []}]}},
             "configPage": "config.html", "plugin": {"name": "fuzz", "script": "plugin.js"},
             "usesPermissions": [{"name": "network", "reason": "because", "required": true}, "health"],
             "resources": {"media": [{"menuIcon": true, "type": "png", "name": "ICON", "file": "icon.png", "targetPlatforms": ["basalt"]}]}}
        """.trimIndent()
    }
}
