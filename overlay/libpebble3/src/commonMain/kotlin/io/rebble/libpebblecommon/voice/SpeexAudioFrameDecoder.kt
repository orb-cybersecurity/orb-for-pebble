package io.rebble.libpebblecommon.voice

import co.touchlab.kermit.Logger
import coredevices.speex.SpeexCodec
import coredevices.speex.SpeexDecodeResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.IO
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.withContext
import kotlinx.io.Buffer

private val logger = Logger.withTag("SpeexAudioFrameDecoder")

/** One open decoder. [SpeexCodec] in the app; a test passes one that records its calls. */
internal interface SpeexFrameCodec {
    fun decodeFrame(encodedFrame: ByteArray, decodedFrame: ByteArray): SpeexDecodeResult
    fun close()
}

private fun newSpeexCodec(info: VoiceEncoderInfo.Speex): SpeexFrameCodec {
    val codec = SpeexCodec(
        sampleRate = info.sampleRate,
        bitRate = info.bitRate,
        frameSize = info.frameSize,
    )
    return object : SpeexFrameCodec {
        override fun decodeFrame(encodedFrame: ByteArray, decodedFrame: ByteArray): SpeexDecodeResult =
            codec.decodeFrame(encodedFrame, decodedFrame, hasHeaderByte = false)

        override fun close() = codec.close()
    }
}

@OptIn(ExperimentalUnsignedTypes::class)
public class SpeexAudioFrameDecoder : AudioFrameDecoder {
    override fun open(encoderInfo: VoiceEncoderInfo): AudioPcmDecoder? =
        openSpeexDecoder(encoderInfo, ::newSpeexCodec)
}

/**
 * Orb: the decoder is created only for the settings in [VoiceLimits], and it gets a frame only
 * when the length the watch stated for it fits the bytes the watch sent. The buffer for the
 * decoded audio holds one frame of the decoder.
 */
@OptIn(ExperimentalUnsignedTypes::class)
internal fun openSpeexDecoder(
    encoderInfo: VoiceEncoderInfo,
    newCodec: (VoiceEncoderInfo.Speex) -> SpeexFrameCodec,
): AudioPcmDecoder? {
    val speex = encoderInfo as? VoiceEncoderInfo.Speex ?: return null
    VoiceLimits.refusal(speex)?.let {
        logger.w { "Speex audio refused: unsupported $it" }
        return null
    }
    val codec = try {
        newCodec(speex)
    } catch (e: Exception) {
        logger.w(e) { "The Speex decoder could not be created" }
        return null
    }
    val pcm = ByteArray(VoiceLimits.FRAME_BYTES)
    return object : AudioPcmDecoder {
        override fun decode(frame: UByteArray): ByteArray? {
            val encoded = VoiceLimits.encodedFrame(frame) ?: return null
            val result = codec.decodeFrame(encoded, pcm)
            return if (result == SpeexDecodeResult.Success) pcm.copyOf() else null
        }

        override fun close() {
            codec.close()
        }
    }
}

/**
 * Decodes a whole recording; throws if the codec is unsupported, any frame fails or the decoded
 * audio grows past [VoiceLimits.MAX_RECORDING_BYTES].
 */
@OptIn(ExperimentalUnsignedTypes::class)
public suspend fun AudioFrameDecoder.decodeAll(
    encoderInfo: VoiceEncoderInfo,
    frames: Flow<UByteArray>,
): Buffer {
    val decoder = open(encoderInfo)
        ?: error("Unsupported voice encoding: ${encoderInfo::class.simpleName}")
    val output = Buffer()
    try {
        withContext(Dispatchers.IO) {
            frames.collect { frame ->
                val pcm = decoder.decode(frame) ?: error("Failed to decode audio frame")
                check(output.size + pcm.size <= VoiceLimits.MAX_RECORDING_BYTES) {
                    "The recording is longer than Orb accepts"
                }
                output.write(pcm)
            }
        }
    } finally {
        decoder.close()
    }
    return output
}
