package io.rebble.libpebblecommon.voice

import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull

/** The decoder the app uses, from the settings and the frames of a watch to the samples. */
@OptIn(ExperimentalUnsignedTypes::class)
class SpeexDecoderTest {
    private fun speex(sampleRate: Long = 16_000, bitRate: Int = 9_800, bitstreamVersion: Int = 4, frameSize: Int = 320) =
        VoiceEncoderInfo.Speex(sampleRate, "1.2.1", bitRate, bitstreamVersion, frameSize)

    @Test
    fun unsupportedSettingsGiveNoDecoder() {
        val unsupported = listOf(
            speex(sampleRate = 0),
            speex(sampleRate = 8_000),
            speex(sampleRate = 0xffff_ffff),
            speex(frameSize = 0),
            speex(frameSize = 160),
            speex(frameSize = 319),
            speex(frameSize = 65_535),
            speex(bitRate = 0),
            speex(bitRate = 65_535),
            speex(bitstreamVersion = 3),
        )
        for (info in unsupported) {
            assertNull(SpeexAudioFrameDecoder().open(info), "$info")
        }
    }

    @Test
    fun framesDecodeUntilOneIsDamaged() {
        val decoder = assertNotNull(SpeexAudioFrameDecoder().open(speex()))
        // The length of the frame, then one that sends nothing in either band.
        assertContentEquals(ByteArray(VoiceLimits.FRAME_BYTES), decoder.decode(ubyteArrayOf(1u, 0u)))
        assertNull(decoder.decode(ubyteArrayOf(1u, 0b0_1001_000u)), "a mode that does not exist")
        assertNull(decoder.decode(ubyteArrayOf(1u, 0b0_1111_000u)), "the end of a stream")
        assertNull(decoder.decode(ubyteArrayOf(2u, 0u)), "a length past the end")
        assertNotNull(decoder.decode(ubyteArrayOf(1u, 0u)))
        decoder.close()
    }
}
