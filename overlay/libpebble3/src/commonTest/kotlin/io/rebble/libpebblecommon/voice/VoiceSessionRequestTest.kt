package io.rebble.libpebblecommon.voice

import TestPebbleProtocolHandler
import io.rebble.libpebblecommon.packets.SessionSetupCommand
import io.rebble.libpebblecommon.packets.SessionType
import io.rebble.libpebblecommon.protocolhelpers.PebblePacket
import io.rebble.libpebblecommon.services.VoiceService
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.uuid.Uuid

/**
 * A session request as the watch sends it, read by the voice service. Settings Orb does not take
 * must leave the request without settings, which the session code answers with a failure, and
 * must not stop the service from reading the next request.
 */
@OptIn(ExperimentalUnsignedTypes::class)
class VoiceSessionRequestTest {
    private fun le16(value: Int) = ubyteArrayOf(value.toUByte(), (value shr 8).toUByte())

    private fun le32(value: Long) = le16(value.toInt()) + le16((value shr 16).toInt())

    private fun settings(sampleRate: Long = 16_000, bitRate: Int = 9_800, bitstreamVersion: Int = 4, frameSize: Int = 320) =
        "1.2.1".encodeToByteArray().asUByteArray().copyOf(20) + le32(sampleRate) + le16(bitRate) +
            ubyteArrayOf(bitstreamVersion.toUByte()) + le16(frameSize)

    /** A dictation request with its attributes, the settings and an app's UUID, as in the packet. */
    private fun request(sessionId: Int, settings: UByteArray, uuid: UByteArray? = null): SessionSetupCommand {
        val content = ubyteArrayOf(0x01u) + le32(0) + ubyteArrayOf(SessionType.Dictation.value) + le16(sessionId) +
            ubyteArrayOf(if (uuid == null) 1u else 2u, 0x01u) + le16(settings.size) + settings +
            (uuid?.let { ubyteArrayOf(0x03u) + le16(it.size) + it } ?: ubyteArrayOf())
        return SessionSetupCommand().also { PebblePacket.deserialize(content, it) }
    }

    @Test
    fun refusedSettingsLeaveTheRequestWithoutSettingsAndTheServiceReading() = runTest {
        val handler = TestPebbleProtocolHandler {}
        val service = VoiceService(handler)
        val requests = mutableListOf<VoiceService.SessionSetupRequest>()
        backgroundScope.launch { service.sessionSetupRequests.collect { requests += it } }
        runCurrent()

        val refused = listOf(
            settings(frameSize = 0),
            settings(frameSize = 1),
            settings(frameSize = 160),
            settings(frameSize = 65_535),
            settings(sampleRate = 0),
            settings(sampleRate = 8_000),
            settings(sampleRate = 0xffff_ffff),
            settings(bitRate = 0),
            settings(bitRate = 65_535),
            settings(bitstreamVersion = 0),
            settings().copyOf(28),
            settings().copyOf(1),
            ubyteArrayOf(),
        )
        for ((index, settings) in refused.withIndex()) {
            handler.receivePacket(request(index, settings))
            runCurrent()
            assertEquals(index + 1, requests.size, "request $index was not read")
            assertEquals(index, requests.last().sessionId)
            assertNull(requests.last().encoderInfo, "request $index")
        }

        handler.receivePacket(request(500, settings()))
        runCurrent()
        assertEquals(500, requests.last().sessionId)
        assertEquals(VoiceEncoderInfo.Speex(16_000, "1.2.1", 9_800, 4, 320), requests.last().encoderInfo)
    }

    @Test
    fun aUuidThatIsCutShortLeavesTheRequestWithoutSettingsAndTheServiceReading() = runTest {
        val handler = TestPebbleProtocolHandler {}
        val service = VoiceService(handler)
        val requests = mutableListOf<VoiceService.SessionSetupRequest>()
        backgroundScope.launch { service.sessionSetupRequests.collect { requests += it } }
        runCurrent()

        val app = Uuid.parse("00000000-0000-0000-0000-00000000a001")
        val uuid = app.toByteArray().asUByteArray()
        for (size in uuid.indices) {
            handler.receivePacket(request(size, settings(), uuid.copyOf(size)))
            runCurrent()
            assertEquals(size + 1, requests.size, "request with $size bytes was not read")
            assertEquals(Uuid.NIL, requests.last().appUuid)
            assertNull(requests.last().encoderInfo, "$size bytes")
        }

        handler.receivePacket(request(500, settings(), uuid))
        runCurrent()
        assertEquals(app, requests.last().appUuid)
        assertEquals(VoiceEncoderInfo.Speex(16_000, "1.2.1", 9_800, 4, 320), requests.last().encoderInfo)
    }
}
