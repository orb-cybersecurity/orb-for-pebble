package io.rebble.libpebblecommon.voice

import coredevices.speex.SpeexDecodeResult
import io.rebble.libpebblecommon.packets.VoiceAttribute
import io.rebble.libpebblecommon.util.DataBuffer
import kotlinx.coroutines.flow.asFlow
import kotlinx.coroutines.flow.count
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Sizes that a watch sends for a voice session. Orb must refuse the ones its decoder is not
 * built for before a decoder exists, and a frame whose stated length does not fit before the
 * decoder sees it.
 */
@OptIn(ExperimentalUnsignedTypes::class)
class VoiceBoundsTest {
    private class RecordingCodec(private val result: SpeexDecodeResult = SpeexDecodeResult.Success) : SpeexFrameCodec {
        val frames = mutableListOf<ByteArray>()
        val bufferSizes = mutableListOf<Int>()
        var closed = 0

        override fun decodeFrame(encodedFrame: ByteArray, decodedFrame: ByteArray): SpeexDecodeResult {
            frames += encodedFrame
            bufferSizes += decodedFrame.size
            decodedFrame.fill(frames.size.toByte())
            return result
        }

        override fun close() {
            closed++
        }
    }

    private fun speex(
        sampleRate: Long = 16_000,
        bitRate: Int = 9_800,
        bitstreamVersion: Int = 4,
        frameSize: Int = 320,
    ) = VoiceEncoderInfo.Speex(sampleRate, "1.2.1", bitRate, bitstreamVersion, frameSize)

    /** The settings as a watch sends them: a 20 byte version, then the numbers, little endian. */
    private fun settingsBytes(sampleRate: UInt, bitRate: UShort, bitstreamVersion: UByte, frameSize: UShort): UByteArray =
        "1.2.1".encodeToByteArray().asUByteArray().copyOf(20) +
            ubyteArrayOf(
                sampleRate.toUByte(), (sampleRate shr 8).toUByte(), (sampleRate shr 16).toUByte(), (sampleRate shr 24).toUByte(),
                bitRate.toUByte(), (bitRate.toUInt() shr 8).toUByte(),
                bitstreamVersion,
                frameSize.toUByte(), (frameSize.toUInt() shr 8).toUByte(),
            )

    /** The attribute a session request carries the settings in, read as from the watch. */
    private fun attribute(content: UByteArray, id: UByte = 0x01u): VoiceAttribute =
        VoiceAttribute().apply {
            fromBytes(DataBuffer(ubyteArrayOf(id, content.size.toUByte(), (content.size shr 8).toUByte()) + content))
        }

    private fun fromWatch(sampleRate: UInt = 16_000u, bitRate: UShort = 9_800u, bitstreamVersion: UByte = 4u, frameSize: UShort = 320u) =
        VoiceEncoderInfo.fromProtocol(listOf(attribute(settingsBytes(sampleRate, bitRate, bitstreamVersion, frameSize))))

    private val unsupported = listOf(
        speex(sampleRate = 0),
        speex(sampleRate = 8_000),
        speex(sampleRate = 32_000),
        speex(sampleRate = 0xffff_ffff),
        speex(frameSize = 0),
        speex(frameSize = 1),
        speex(frameSize = 160),
        speex(frameSize = 319),
        speex(frameSize = 321),
        speex(frameSize = 640),
        speex(frameSize = 65_535),
        speex(bitRate = 0),
        speex(bitRate = 42_201),
        speex(bitRate = 65_535),
        speex(bitstreamVersion = 0),
        speex(bitstreamVersion = 3),
        speex(bitstreamVersion = 5),
        speex(bitstreamVersion = 255),
    )

    @Test
    fun theSettingsWatchesSendAreTaken() {
        // Core's firmware, then the settings of the older Pebble firmware.
        assertEquals(speex(), fromWatch())
        assertEquals(speex(bitRate = 12_800), fromWatch(bitRate = 12_800u))
        assertNull(VoiceLimits.refusal(speex(bitRate = 1)))
        assertNull(VoiceLimits.refusal(speex(bitRate = 42_200)))
    }

    @Test
    fun aSessionWithUnsupportedSettingsHasNoSettings() {
        for (info in unsupported) {
            assertNotNull(VoiceLimits.refusal(info), "$info")
            assertNull(
                fromWatch(info.sampleRate.toUInt(), info.bitRate.toUShort(), info.bitstreamVersion.toUByte(), info.frameSize.toUShort()),
                "$info",
            )
        }
    }

    @Test
    fun settingsThatAreCutShortAreRefusedWithoutAnError() {
        val whole = settingsBytes(16_000u, 9_800u, 4u, 320u)
        assertEquals(VoiceLimits.SPEEX_INFO_BYTES, whole.size)
        for (size in 0 until whole.size) {
            assertNull(VoiceEncoderInfo.fromProtocol(listOf(attribute(whole.copyOf(size)))), "$size bytes")
        }
        assertEquals(speex(), VoiceEncoderInfo.fromProtocol(listOf(attribute(whole + ubyteArrayOf(1u, 2u, 3u)))))
        assertNull(VoiceEncoderInfo.fromProtocol(listOf(attribute(whole, id = 0x03u))))
        assertNull(VoiceEncoderInfo.fromProtocol(emptyList()))
    }

    @Test
    fun noDecoderIsCreatedForUnsupportedSettings() {
        for (info in unsupported) {
            var created = 0
            val decoder = openSpeexDecoder(info) {
                created++
                RecordingCodec()
            }
            assertNull(decoder, "$info")
            assertEquals(0, created, "$info")
        }
    }

    @Test
    fun aDecoderThatCannotBeCreatedIsNoDecoder() {
        assertNull(openSpeexDecoder(speex()) { throw IllegalStateException("no decoder") })
        assertNull(openSpeexDecoder(speex()) { throw IllegalArgumentException("no decoder") })
    }

    @Test
    fun framesWhoseLengthDoesNotFitNeverReachTheDecoder() {
        val codec = RecordingCodec()
        val decoder = assertNotNull(openSpeexDecoder(speex()) { codec })
        val frames = listOf(
            ubyteArrayOf(),
            ubyteArrayOf(0u),
            ubyteArrayOf(0u, 1u, 2u, 3u),
            ubyteArrayOf(1u),
            ubyteArrayOf(5u, 1u, 2u, 3u, 4u),
            ubyteArrayOf(255u) + UByteArray(254),
            ubyteArrayOf(200u) + UByteArray(32),
        )
        for (frame in frames) {
            assertNull(decoder.decode(frame), frame.toList().toString())
        }
        assertEquals(emptyList(), codec.frames)
        decoder.close()
        assertEquals(1, codec.closed)
    }

    @Test
    fun theDecoderGetsTheFrameAndABufferForOneFrame() {
        val codec = RecordingCodec()
        val decoder = assertNotNull(openSpeexDecoder(speex()) { codec })
        val first = assertNotNull(decoder.decode(ubyteArrayOf(3u, 10u, 11u, 12u)))
        // What follows the stated length is not part of the frame.
        val second = assertNotNull(decoder.decode(ubyteArrayOf(2u, 20u, 21u, 2u, 30u, 31u)))
        val longest = assertNotNull(decoder.decode(ubyteArrayOf(255u) + UByteArray(255) { 7u }))
        assertContentEquals(byteArrayOf(10, 11, 12), codec.frames[0])
        assertContentEquals(byteArrayOf(20, 21), codec.frames[1])
        assertContentEquals(ByteArray(255) { 7 }, codec.frames[2])
        assertEquals(listOf(640, 640, 640), codec.bufferSizes)
        assertEquals(listOf(640, 640, 640), listOf(first.size, second.size, longest.size))
        // Each result is a copy, so a later frame does not change an earlier one.
        assertTrue(first.all { it == 1.toByte() })
        assertTrue(second.all { it == 2.toByte() })
    }

    @Test
    fun aFrameTheDecoderRejectsGivesNoAudio() {
        for (result in listOf(SpeexDecodeResult.CorruptStream, SpeexDecodeResult.EndOfStream)) {
            val decoder = assertNotNull(openSpeexDecoder(speex()) { RecordingCodec(result) })
            assertNull(decoder.decode(ubyteArrayOf(1u, 9u)))
        }
    }

    @Test
    fun aDictationIsPassedOnFrameByFrameUpToABadOne() = runTest {
        val bad = listOf(
            ubyteArrayOf(),
            ubyteArrayOf(0u, 1u),
            ubyteArrayOf(1u),
            ubyteArrayOf(5u, 1u, 2u, 3u, 4u),
        )
        for (frame in bad) {
            val passedOn = mutableListOf<List<UByte>>()
            assertFailsWith<IllegalStateException>(frame.toList().toString()) {
                VoiceLimits.recording(flowOf(ubyteArrayOf(2u, 7u, 8u), ubyteArrayOf(1u, 9u, 6u, 6u), frame, ubyteArrayOf(1u, 5u)))
                    .collect { passedOn += it.toList() }
            }
            assertEquals(listOf(listOf<UByte>(2u, 7u, 8u), listOf<UByte>(1u, 9u)), passedOn)
        }
    }

    @Test
    fun aDictationEndsAtTheLimitOfFrames() = runTest {
        assertEquals(15_000, VoiceLimits.MAX_RECORDING_FRAMES)
        val limit = VoiceLimits.MAX_RECORDING_FRAMES.toInt()
        assertEquals(limit, VoiceLimits.recording(List(limit) { ubyteArrayOf(1u, 1u) }.asFlow()).count())
        var passedOn = 0
        assertFailsWith<IllegalStateException> {
            VoiceLimits.recording(List(limit + 50) { ubyteArrayOf(1u, 1u) }.asFlow()).collect { passedOn++ }
        }
        assertEquals(limit, passedOn)
    }

    @Test
    fun aRecordingStopsAtTheLimit() = runTest {
        val chunk = ByteArray(1 shl 20)
        var decoded = 0
        var closed = false
        val decoder = object : AudioFrameDecoder {
            override fun open(encoderInfo: VoiceEncoderInfo) = object : AudioPcmDecoder {
                override fun decode(frame: UByteArray): ByteArray {
                    decoded++
                    return chunk
                }

                override fun close() {
                    closed = true
                }
            }
        }
        val wholeChunks = (VoiceLimits.MAX_RECORDING_BYTES / chunk.size).toInt()
        val kept = decoder.decodeAll(speex(), List(wholeChunks) { ubyteArrayOf(1u) }.asFlow())
        assertEquals(wholeChunks.toLong() * chunk.size, kept.size)

        decoded = 0
        closed = false
        val error = assertFailsWith<IllegalStateException> {
            decoder.decodeAll(speex(), List(wholeChunks + 50) { ubyteArrayOf(1u) }.asFlow())
        }
        assertEquals("The recording is longer than Orb accepts", error.message)
        assertEquals(wholeChunks + 1, decoded)
        assertTrue(closed)
    }
}
