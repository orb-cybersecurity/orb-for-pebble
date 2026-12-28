package coredevices.speex

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/**
 * The boundary in front of the decoder, with the decoder replaced by a recorder. A size that it does
 * not support must be refused before it is called.
 */
class SpeexCodecBoundsTest {
    private class Recorder(private val result: Int = DECODED) : SpeexBackend {
        val calls = mutableListOf<String>()

        override fun decode(encoded: ByteArray, offset: Int, length: Int, decoded: ByteArray): Int {
            calls += "decode $offset $length of ${encoded.size} into ${decoded.size}"
            return result
        }
    }

    private fun codec(recorder: Recorder) = SpeexCodec(16_000, 12_800, 320) { recorder }

    @Test
    fun settingsTheDecoderIsNotBuiltForAreRefusedBeforeTheBackendIsAskedFor() {
        val settings = listOf(
            Triple(0L, 12_800, 320),
            Triple(8_000L, 12_800, 320),
            Triple(32_000L, 12_800, 320),
            Triple(-16_000L, 12_800, 320),
            Triple(0x1_0000_3E80L, 12_800, 320), // 16000 after a cut to 32 bits
            Triple(16_000L, 12_800, 0),
            Triple(16_000L, 12_800, 1),
            Triple(16_000L, 12_800, 160),
            Triple(16_000L, 12_800, 319),
            Triple(16_000L, 12_800, 321),
            Triple(16_000L, 12_800, 640),
            Triple(16_000L, 12_800, 65_535),
            Triple(16_000L, 12_800, -320),
            Triple(16_000L, 12_800, Int.MAX_VALUE),
            Triple(16_000L, 0, 320),
            Triple(16_000L, -1, 320),
            Triple(16_000L, 42_201, 320),
            Triple(16_000L, 65_535, 320),
        )
        for ((sampleRate, bitRate, frameSize) in settings) {
            var asked = 0
            assertFailsWith<IllegalArgumentException>("$sampleRate $bitRate $frameSize") {
                SpeexCodec(sampleRate, bitRate, frameSize) {
                    asked++
                    Recorder()
                }
            }
            assertEquals(0, asked, "$sampleRate $bitRate $frameSize")
        }
    }

    @Test
    fun supportedSettingsOpenOneDecoder() {
        for (bitRate in listOf(1, 9_800, 12_800, 16_000, 42_200)) {
            var asked = 0
            SpeexCodec(16_000, bitRate, 320) {
                asked++
                Recorder()
            }
            assertEquals(1, asked)
        }
    }

    @Test
    fun framesAndBuffersOfTheWrongSizeDoNotReachTheDecoder() {
        val recorder = Recorder()
        val codec = codec(recorder)
        val pcm = ByteArray(SpeexCodec.FRAME_BYTES)
        val refused = listOf(
            Triple(0, false, pcm),
            Triple(0, true, pcm),
            Triple(1, true, pcm),
            Triple(256, false, pcm),
            Triple(257, true, pcm),
            Triple(2_000, false, pcm),
            Triple(70_000, true, pcm),
            Triple(32, false, ByteArray(0)),
            Triple(32, false, ByteArray(1)),
            Triple(33, true, ByteArray(SpeexCodec.FRAME_BYTES - 1)),
            Triple(33, true, ByteArray(SpeexCodec.FRAME_BYTES / 2)),
        )
        for ((encodedSize, hasHeaderByte, decoded) in refused) {
            val result = codec.decodeFrame(ByteArray(encodedSize), decoded, hasHeaderByte)
            assertEquals(SpeexDecodeResult.CorruptStream, result, "$encodedSize $hasHeaderByte ${decoded.size}")
        }
        assertEquals(emptyList(), recorder.calls)
    }

    @Test
    fun theLargestAndSmallestSizesReachTheDecoder() {
        val recorder = Recorder()
        val codec = codec(recorder)
        val pcm = ByteArray(SpeexCodec.FRAME_BYTES)
        assertEquals(SpeexDecodeResult.Success, codec.decodeFrame(ByteArray(1), pcm, hasHeaderByte = false))
        assertEquals(SpeexDecodeResult.Success, codec.decodeFrame(ByteArray(2), pcm, hasHeaderByte = true))
        assertEquals(SpeexDecodeResult.Success, codec.decodeFrame(ByteArray(255), pcm, hasHeaderByte = false))
        assertEquals(SpeexDecodeResult.Success, codec.decodeFrame(ByteArray(256), pcm, hasHeaderByte = true))
        assertEquals(SpeexDecodeResult.Success, codec.decodeFrame(ByteArray(32), ByteArray(1_000), hasHeaderByte = false))
        assertEquals(
            listOf("decode 0 1 of 1 into 640", "decode 1 1 of 2 into 640", "decode 0 255 of 255 into 640",
                "decode 1 255 of 256 into 640", "decode 0 32 of 32 into 1000"),
            recorder.calls,
        )
    }

    @Test
    fun resultsOutsideTheKnownOnesCountAsCorrupt() {
        val pcm = ByteArray(SpeexCodec.FRAME_BYTES)
        val expected = mapOf(
            DECODED to SpeexDecodeResult.Success,
            END_OF_STREAM to SpeexDecodeResult.EndOfStream,
            CORRUPT_STREAM to SpeexDecodeResult.CorruptStream,
            1 to SpeexDecodeResult.CorruptStream,
            Int.MIN_VALUE to SpeexDecodeResult.CorruptStream,
        )
        for ((number, result) in expected) {
            assertEquals(result, codec(Recorder(number)).decodeFrame(ByteArray(32), pcm, false), "$number")
        }
    }

    @Test
    fun aClosedDecoderIsNotUsedAgain() {
        val recorder = Recorder()
        val codec = codec(recorder)
        codec.close()
        codec.close()
        assertFailsWith<IllegalStateException> {
            codec.decodeFrame(ByteArray(32), ByteArray(SpeexCodec.FRAME_BYTES), false)
        }
        assertEquals(emptyList(), recorder.calls)
    }
}
