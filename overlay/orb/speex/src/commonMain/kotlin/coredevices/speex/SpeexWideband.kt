package coredevices.speex

// Orb for Pebble: the wideband Speex decoder, after sb_celp.c, quant_lsp.c and modes_wb.c of libspeex
// 1.2.1. Copyright (C) 2002-2006 Jean-Marc Valin. The licence is in speex-COPYING.txt in the app's
// META-INF/orb-notices.

private const val ORDER = 8

/** One of the bit rates of the high band. Mode 0, which sends nothing, has none. */
private class HighBandMode(
    /** The innovation, or null when it is made from the one of the low band. */
    val innovation: SplitCodebook?,
    val secondInnovation: Boolean = false,
)

private val CODEBOOK_8_128 = SplitCodebook(SpeexInnovationTables.HIGH_BAND_8_128, 8, 5, 7, signed = true)

/** By mode number. Three bits hold it, and the numbers above these are not used. */
private val MODES = arrayOf(
    null,
    HighBandMode(null),
    HighBandMode(SplitCodebook(SpeexInnovationTables.HIGH_BAND_10_32, 10, 4, 5)),
    HighBandMode(CODEBOOK_8_128),
    HighBandMode(CODEBOOK_8_128, secondInnovation = true),
)

private val GAINS = intArrayOf(125, 164, 215, 282, 370, 484, 635, 832, 1090, 1428, 1871, 2452, 3213, 4210, 5516, 7228)

/**
 * A wideband Speex decoder: 16 kHz, 320 samples in a frame. Its samples are those of libspeex's
 * fixed point build, bit for bit.
 *
 * All its memory is taken when it is created. A frame of any content takes at most a fixed number
 * of steps: every loop is over a fixed count, or reads bits of the frame.
 */
internal class SpeexWideband {
    private val bits = SpeexBits()
    private val low = SpeexNarrowband()
    private val joiner = BandJoiner()
    private val pairsToFilter = PairsToFilter(ORDER)
    private val noise = SpeexNoise()

    private val samples = ShortArray(FRAME_SAMPLES)
    private val pairs = IntArray(ORDER)
    private val lastPairs = IntArray(ORDER)
    private val subframePairs = IntArray(ORDER)
    private val filter = IntArray(ORDER)
    private val nextFilter = IntArray(ORDER)
    private val filterMemory = IntArray(ORDER)
    private val innovation = IntArray(SUBFRAME_SAMPLES)
    private val innovation2 = IntArray(SUBFRAME_SAMPLES)

    /** The excitation of the subframe before. The high band is one subframe late, as the low one is. */
    private val excitation = ShortArray(SUBFRAME_SAMPLES)

    private var firstFrame = true
    private var lastLevel = 0

    /**
     * Decodes [length] bytes of [encoded] from [offset] on. When the result is [DECODED], the first
     * [FRAME_BYTES] bytes of [decoded] hold the frame as 16-bit little-endian samples. Otherwise
     * [decoded] is unchanged.
     */
    fun decode(encoded: ByteArray, offset: Int, length: Int, decoded: ByteArray): Int {
        bits.load(encoded, offset, length)
        val result = decodeFrame()
        if (result != DECODED) return result
        for (i in 0 until FRAME_SAMPLES) {
            val sample = samples[i].toInt()
            decoded[2 * i] = sample.toByte()
            decoded[2 * i + 1] = (sample shr 8).toByte()
        }
        return DECODED
    }

    private fun decodeFrame(): Int {
        val result = low.decode(bits, samples)
        if (result != DECODED) return result

        val number = if (bits.remaining() > 0 && bits.peek() == 1) {
            bits.read(1)
            bits.read(3)
        } else {
            0
        }
        if (number !in MODES.indices) return CORRUPT_STREAM
        val mode = MODES[number]
        if (mode == null) {
            decodeNothing()
        } else {
            decodeHighBand(mode)
        }
        joiner.join(samples)
        return DECODED
    }

    /** A frame without a high band: silence there, or noise while the encoder sends nothing. */
    private fun decodeNothing() {
        for (i in BAND_SAMPLES until FRAME_SAMPLES) samples[i] = if (low.silence) noise.next(lastLevel).toShort() else 0
        firstFrame = true
        synthesize(samples, BAND_SAMPLES, filter, filterMemory, samples, BAND_SAMPLES, BAND_SAMPLES)
    }

    private fun decodeHighBand(mode: HighBandMode) {
        for (i in 0 until ORDER) pairs[i] = 2560 * i + 6144
        addPairs(bits, SpeexLspTables.HIGH_BAND_1, pairs, 0, ORDER, 5)
        addPairs(bits, SpeexLspTables.HIGH_BAND_2, pairs, 0, ORDER, 4)
        if (firstFrame) pairs.copyInto(lastPairs)

        var energy = 0
        for (subframe in 0 until SUBFRAMES) {
            interpolatePairs(lastPairs, pairs, subframePairs, subframe, margin = 410)
            pairsToFilter.convert(subframePairs, nextFilter)
            val ratio = bandRatio(low.gainAtBandEdge[subframe])

            val at = BAND_SAMPLES + subframe * SUBFRAME_SAMPLES
            val codebook = mode.innovation
            if (codebook == null) {
                foldLowBand(at, ratio)
            } else {
                readInnovation(codebook, mode.secondInnovation, low.excitationLevel(subframe), ratio)
            }

            synthesize(excitation, 0, filter, filterMemory, samples, at, SUBFRAME_SAMPLES)
            for (i in excitation.indices) excitation[i] = shiftRounded(innovation[i], SIGNAL_SHIFT).toShort()
            nextFilter.copyInto(filter)
            val level = rootMeanSquare(excitation, 0, SUBFRAME_SAMPLES)
            energy += multiply(level, level) / SUBFRAMES
        }
        lastLevel = squareRoot(energy)
        pairs.copyInto(lastPairs)
        firstFrame = false
    }

    /** How the filters of the two bands compare at 4 kHz, where the bands meet. */
    private fun bandRatio(lowEdge: Int): Int {
        // The high band is stored upside down, so 4 kHz is the upper end of both filters.
        val highEdge = gainAtUpperEnd(nextFilter)
        val ratio = int16(saturate(divideRounded((lowEdge + 82) shl 7, 82 + highEdge), 32767))
        return maxOf(ratio, 1)
    }

    /** Makes the high band's innovation from the low band's, which lies in [samples] from [at] on. */
    private fun foldLowBand(at: Int, ratio: Int) {
        val gain = divideRounded(exponential(256 * (bits.read(5) - 10)), ratio)
        for (i in innovation.indices) {
            val folded = multiplyWideP15(multiplyQ(29491, samples[at + i].toInt(), 15), gain shl 6) shl SIGNAL_SHIFT
            innovation[i] = if (i % 2 == 0) folded else -folded
        }
    }

    private fun readInnovation(codebook: SplitCodebook, second: Boolean, lowLevel: Int, ratio: Int) {
        val gain = multiplyQ(28626, GAINS[bits.read(4)], 15)
        val scale = divideRounded(multiply(gain, lowLevel) shl 3, ratio) shl (SIGNAL_SHIFT - 3)
        codebook.read(bits, innovation)
        scaleSignal(innovation, scale)
        if (second) {
            codebook.read(bits, innovation2)
            scaleSignal(innovation2, multiplyWideP15(13107, scale))
            for (i in innovation.indices) innovation[i] += innovation2[i]
        }
    }

    companion object {
        const val FRAME_SAMPLES: Int = 2 * BAND_SAMPLES
        const val FRAME_BYTES: Int = 2 * FRAME_SAMPLES
    }
}
