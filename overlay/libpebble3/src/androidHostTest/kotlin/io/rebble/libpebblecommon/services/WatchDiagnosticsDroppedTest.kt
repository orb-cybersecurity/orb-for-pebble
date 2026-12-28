package io.rebble.libpebblecommon.services

import TestPebbleProtocolHandler
import co.touchlab.kermit.LogWriter
import co.touchlab.kermit.Logger
import co.touchlab.kermit.Severity
import io.rebble.libpebblecommon.SystemAppIDs.SYSTEM_APP_UUID
import io.rebble.libpebblecommon.database.dao.HealthDao
import io.rebble.libpebblecommon.database.entity.HealthStatDao
import io.rebble.libpebblecommon.datalogging.Datalogging
import io.rebble.libpebblecommon.datalogging.HealthDataProcessor
import io.rebble.libpebblecommon.datalogging.ThirdPartyDatalogEvent
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import io.rebble.libpebblecommon.di.LibPebbleCoroutineScope
import io.rebble.libpebblecommon.metadata.WatchColor
import io.rebble.libpebblecommon.metadata.WatchHardwarePlatform
import io.rebble.libpebblecommon.packets.DataLoggingIncomingPacket
import io.rebble.libpebblecommon.packets.DataLoggingOutgoingPacket
import io.rebble.libpebblecommon.protocolhelpers.PebblePacket
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.time.Instant

/**
 * The watch's firmware sends its usage statistics and crash data as data logging sessions of the
 * system app. Orb takes them, so that the watch can free its memory, and keeps nothing.
 */
class WatchDiagnosticsDroppedTest {
    private val payload = "DIAGNOSTICS-0123456789".encodeToByteArray()
    private val logged = CopyOnWriteArrayList<String>()
    private val before = Logger.config.logWriterList

    @BeforeTest
    fun recordLogs() {
        Logger.addLogWriter(object : LogWriter() {
            override fun log(severity: Severity, message: String, tag: String, throwable: Throwable?) {
                logged += "$tag $message $throwable"
            }
        })
    }

    @AfterTest
    fun restoreLogs() = Logger.setLogWriters(before)

    /** A database table that fails the test when anything touches it. */
    private inline fun <reified T> untouched(): T =
        java.lang.reflect.Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, _ ->
            throw AssertionError("${T::class.simpleName}.${method.name} was called")
        } as T

    private val watch = WatchInfo(
        runningFwVersion = FirmwareVersion.from(
            tag = "v4.9.0", isRecovery = false, gitHash = "abcdef0", timestamp = Instant.fromEpochSeconds(0),
            isDualSlot = false, isSlot0 = false,
        )!!,
        recoveryFwVersion = null,
        platform = WatchHardwarePlatform.PEBBLE_SILK,
        bootloaderTimestamp = Instant.fromEpochSeconds(0),
        board = "BOARD",
        serial = "SERIAL",
        btAddress = "11:22:33:44:55:66",
        resourceCrc = 0,
        resourceTimestamp = Instant.fromEpochSeconds(0),
        language = "en_US",
        languageVersion = 1,
        capabilities = emptySet(),
        isUnfaithful = false,
        healthInsightsVersion = null,
        javascriptVersion = null,
        color = WatchColor.entries.first(),
    )

    @Test
    fun systemSessionsOtherThanHealthAreAcknowledgedAndForgotten() = runTest {
        val sent = mutableListOf<PebblePacket>()
        val handler = TestPebbleProtocolHandler { sent += it }
        val health = HealthDataProcessor(
            LibPebbleCoroutineScope(backgroundScope.coroutineContext), untouched<HealthDao>(), untouched<HealthStatDao>(),
        )
        val datalogging = Datalogging(health)
        val forCompanionApps = mutableListOf<ThirdPartyDatalogEvent>()
        backgroundScope.launch { datalogging.thirdPartyEvents.collect { forCompanionApps += it } }
        val service = DataLoggingService(handler, ConnectionCoroutineScope(backgroundScope.coroutineContext), datalogging)
        service.initialInit()
        service.realInit(watch)
        runCurrent()

        val tags = (0u..255u).filter { it !in HealthDataProcessor.HEALTH_TAGS }
        for (tag in tags) {
            sent.clear()
            handler.receivePacket(DataLoggingIncomingPacket.OpenSession().apply {
                sessionId.set(7u)
                applicationUUID.set(SYSTEM_APP_UUID)
                this.tag.set(tag)
                dataItemSize.set(payload.size.toUShort())
            })
            handler.receivePacket(DataLoggingIncomingPacket.SendDataItems().apply {
                sessionId.set(7u)
                this.payload.set(this@WatchDiagnosticsDroppedTest.payload.asUByteArray())
            })
            handler.receivePacket(DataLoggingIncomingPacket.CloseSession().apply { sessionId.set(7u) })
            runCurrent()
            assertEquals(List(3) { DataLoggingOutgoingPacket.ACK::class }, sent.map { it::class }, "tag $tag")
        }

        assertEquals(emptyList(), forCompanionApps)
        assertTrue(logged.any { "tag: ${tags.last()}" in it }, "the test records Orb's log")
        val text = logged.joinToString("\n")
        for (form in listOf(payload.decodeToString(), payload.joinToString(), payload.toHexString(),
                payload.toHexString(HexFormat.UpperCase))) {
            assertFalse(form in text, "the log holds the payload as $form")
        }
    }
}
