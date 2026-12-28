package coredevices.speex

// Orb for Pebble: the class that libpebble3 decodes a watch's voice audio with. It has the interface
// of SpeexCodec in github.com/coredevices/kotlin-speex (Apache License 2.0, see
// kotlin-speex-LICENSE.txt in the app's META-INF/orb-notices). The decoder under it is Orb's own, in
// Kotlin, so no native code runs. The sizes and settings come from the watch, so each one is
// checked here before a decoder sees it.

/** What became of one frame. */
enum class SpeexDecodeResult {
    Success,
    EndOfStream,
    CorruptStream,
}

/** The calls to the decoder, behind an interface so that a test can count them. */
internal fun interface SpeexBackend {
    /** [DECODED], [END_OF_STREAM] or [CORRUPT_STREAM]. [decoded] is written only for the first. */
    fun decode(encoded: ByteArray, offset: Int, length: Int, decoded: ByteArray): Int
}

/**
 * A wideband Speex decoder. It takes the settings the decoder is built for and no others:
 * [SAMPLE_RATE], [FRAME_SAMPLES] samples in a frame and a bit rate up to [MAX_BIT_RATE].
 *
 * One recording needs one decoder, and one caller at a time.
 *
 * @throws IllegalArgumentException for other settings, before a decoder is created.
 */
class SpeexCodec internal constructor(
    sampleRate: Long,
    bitRate: Int,
    frameSize: Int,
    newBackend: () -> SpeexBackend,
) : AutoCloseable {
    constructor(sampleRate: Long, bitRate: Int, frameSize: Int) :
        this(sampleRate, bitRate, frameSize, { SpeexBackend(SpeexWideband()::decode) })

    private var backend: SpeexBackend?

    init {
        require(sampleRate == SAMPLE_RATE) { "Speex sample rate $sampleRate is not supported" }
        require(frameSize == FRAME_SAMPLES) { "Speex frame size $frameSize is not supported" }
        require(bitRate in 1..MAX_BIT_RATE) { "Speex bit rate $bitRate is not supported" }
        backend = newBackend()
    }

    /**
     * Decodes one frame into the first [FRAME_BYTES] bytes of [decodedFrame], as 16-bit
     * little-endian samples.
     *
     * A frame without content, a frame longer than [MAX_ENCODED_BYTES] and a [decodedFrame] that
     * cannot hold a frame give [SpeexDecodeResult.CorruptStream] and do not reach the decoder.
     *
     * @param hasHeaderByte whether [encodedFrame] starts with a byte that is not part of the frame.
     */
    fun decodeFrame(
        encodedFrame: ByteArray,
        decodedFrame: ByteArray,
        hasHeaderByte: Boolean = true,
    ): SpeexDecodeResult {
        val backend = checkNotNull(backend) { "The Speex decoder is closed" }
        val offset = if (hasHeaderByte) 1 else 0
        val encodedBytes = encodedFrame.size - offset
        if (encodedBytes !in 1..MAX_ENCODED_BYTES || decodedFrame.size < FRAME_BYTES) {
            return SpeexDecodeResult.CorruptStream
        }
        return when (backend.decode(encodedFrame, offset, encodedBytes, decodedFrame)) {
            DECODED -> SpeexDecodeResult.Success
            END_OF_STREAM -> SpeexDecodeResult.EndOfStream
            else -> SpeexDecodeResult.CorruptStream
        }
    }

    /** Lets go of the decoder and its memory. A second call does nothing. */
    override fun close() {
        backend = null
    }

    companion object {
        const val SAMPLE_RATE: Long = 16_000

        /** Samples in one decoded frame. */
        const val FRAME_SAMPLES: Int = 320

        /** Bytes in one decoded frame. */
        const val FRAME_BYTES: Int = FRAME_SAMPLES * Short.SIZE_BYTES

        /** The highest bit rate of wideband Speex, in bits per second. */
        const val MAX_BIT_RATE: Int = 42_200

        /** The watch states the length of a frame in one byte. */
        const val MAX_ENCODED_BYTES: Int = 255
    }
}
