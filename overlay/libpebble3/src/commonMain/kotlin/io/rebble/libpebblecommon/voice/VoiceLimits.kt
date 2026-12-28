package io.rebble.libpebblecommon.voice

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow

/**
 * Orb: the audio settings and sizes Orb takes from a watch. A watch names its settings when it
 * starts a voice session and states the length of every frame it sends. Both are checked here,
 * before the decoder is created and before a frame reaches it.
 */
internal object VoiceLimits {
    /** Bytes of an app's UUID in a session request. */
    const val UUID_BYTES: Int = 16

    /** Bytes of the Speex settings in a session request: version, rates and frame size. */
    const val SPEEX_INFO_BYTES: Int = 29

    /** The decoder is wideband Speex: 16 kHz, 320 samples in a frame, bitstream version 4. */
    const val SAMPLE_RATE: Long = 16_000
    const val FRAME_SAMPLES: Int = 320
    const val FRAME_BYTES: Int = FRAME_SAMPLES * Short.SIZE_BYTES
    const val BITSTREAM_VERSION: Int = 4

    /** The highest bit rate of wideband Speex, in bits per second. */
    const val MAX_BIT_RATE: Int = 42_200

    /**
     * Decoded audio of one recording that is kept in memory for the speech recognizer: five
     * minutes. The watch ends a dictation after 15 seconds.
     */
    const val MAX_RECORDING_BYTES: Long = 5 * 60 * SAMPLE_RATE * Short.SIZE_BYTES

    /** The same limit in frames as the watch sends them. */
    const val MAX_RECORDING_FRAMES: Long = MAX_RECORDING_BYTES / FRAME_BYTES

    /** What is wrong with these settings, or null when the decoder supports them. */
    fun refusal(info: VoiceEncoderInfo.Speex): String? = when {
        info.sampleRate != SAMPLE_RATE -> "sample rate ${info.sampleRate}"
        info.frameSize != FRAME_SAMPLES -> "frame size ${info.frameSize}"
        info.bitRate !in 1..MAX_BIT_RATE -> "bit rate ${info.bitRate}"
        info.bitstreamVersion != BITSTREAM_VERSION -> "bitstream version ${info.bitstreamVersion}"
        else -> null
    }

    /**
     * What the watch sent for a frame is one byte with the frame's length and then the frame.
     * This is that length, or null when it is zero or more than the bytes that follow.
     */
    private fun statedLength(sent: UByteArray): Int? {
        if (sent.isEmpty()) return null
        return sent[0].toInt().takeIf { it in 1..sent.size - 1 }
    }

    /** The encoded frame without its length byte, or null when the length does not fit. */
    fun encodedFrame(sent: UByteArray): ByteArray? =
        statedLength(sent)?.let { sent.asByteArray().copyOfRange(1, 1 + it) }

    /**
     * The frames of one dictation, each with its length byte and nothing after the frame. Both
     * recognizers keep the whole recording in memory, so this fails at the first frame whose
     * length does not fit and at the first one past [MAX_RECORDING_FRAMES].
     */
    fun recording(sent: Flow<UByteArray>): Flow<UByteArray> = flow {
        var frames = 0L
        sent.collect { frame ->
            val length = statedLength(frame) ?: error("The length of an audio frame does not fit")
            check(++frames <= MAX_RECORDING_FRAMES) { "The recording is longer than Orb accepts" }
            emit(frame.copyOf(1 + length))
        }
    }
}
