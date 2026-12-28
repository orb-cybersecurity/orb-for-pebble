package coredevices.speex

// Orb for Pebble: the low band of the Speex decoder, after nb_celp.c, ltp.c, quant_lsp.c, filters.c
// and modes.c of libspeex 1.2.1. Copyright (C) 2002-2006 Jean-Marc Valin. The licence is in
// speex-COPYING.txt in the app's META-INF/orb-notices.
//
// Left out is what Orb's use of libspeex never reached: concealment of lost frames, callbacks for
// in-band messages (they are skipped), the output level and streams with only this band's filter.

/** What a decoder call ends with, as libspeex returns it. */
internal const val DECODED: Int = 0
internal const val END_OF_STREAM: Int = -1
internal const val CORRUPT_STREAM: Int = -2

private const val ORDER = 10
private const val PITCH_START = 17
private const val PITCH_END = 144

/** Where the current frame starts in the excitation. The longest look back from it is this long. */
private const val FRAME_START = 2 * PITCH_END + SUBFRAME_SAMPLES + 6

/** A codebook of pitch gains: three gains in a row, and a fourth number for the encoder. */
private class PitchGains(val table: ByteArray, val pitchBits: Int, val gainBits: Int)

/** One of the bit rates of the low band. Mode 0, which sends nothing, has none. */
private class NarrowbandMode(
    /** Line spectral pairs from five codebooks and not from three. */
    val finePairs: Boolean,
    /** The pitch is sent once for the frame and not for each subframe. */
    val framePitch: Boolean,
    /** The pitch gains, or null when one gain is sent for the frame. */
    val pitchGains: PitchGains?,
    /** The gains to choose from for the innovation of a subframe, and the bits of that choice. */
    val gains: IntArray?,
    val gainBits: Int,
    /** The innovation, or null when it is noise. */
    val innovation: SplitCodebook?,
    val secondInnovation: Boolean,
    /** The gain of the filter that brings out the pitch, or 0 for no such filter. */
    val combGain: Int,
)

private val GAINS_NARROWBAND = PitchGains(SpeexPitchGainTables.NARROWBAND, pitchBits = 7, gainBits = 7)
private val GAINS_LOW = PitchGains(SpeexPitchGainTables.LOW_BIT_RATE, pitchBits = 7, gainBits = 5)
private val GAINS_VERY_LOW = PitchGains(SpeexPitchGainTables.LOW_BIT_RATE, pitchBits = 0, gainBits = 5)

private val SUBFRAME_GAINS_1 = intArrayOf(11546, 17224)
private val SUBFRAME_GAINS_3 = intArrayOf(1002, 2680, 5086, 7016, 9108, 11781, 15380, 21740)

private val FRAME_GAINS = intArrayOf(
    18900, 25150, 33468, 44536, 59265, 78865, 104946, 139653,
    185838, 247297, 329081, 437913, 582736, 775454, 1031906, 1373169,
    1827293, 2431601, 3235761, 4305867, 5729870, 7624808, 10146425, 13501971,
    17967238, 23909222, 31816294, 42338330, 56340132, 74972501, 99766822, 132760927,
)

private val CODEBOOK_5_64 = SplitCodebook(SpeexInnovationTables.NARROWBAND_5_64, 5, 8, 6)

/** By mode number. The comments give the bit rate of the mode in kbit/s. */
private val MODES = arrayOf(
    null,
    // 2.15, for background noise
    NarrowbandMode(false, true, null, null, 0, null, false, 0),
    // 5.95
    NarrowbandMode(false, true, GAINS_VERY_LOW, null, 0,
        SplitCodebook(SpeexInnovationTables.NARROWBAND_10_16, 10, 4, 4), false, 19661),
    // 8
    NarrowbandMode(false, false, GAINS_LOW, SUBFRAME_GAINS_1, 1,
        SplitCodebook(SpeexInnovationTables.NARROWBAND_10_32, 10, 4, 5), false, 18022),
    // 11
    NarrowbandMode(false, false, GAINS_LOW, SUBFRAME_GAINS_1, 1,
        SplitCodebook(SpeexInnovationTables.NARROWBAND_8_128, 8, 5, 7), false, 14746),
    // 15
    NarrowbandMode(true, false, GAINS_NARROWBAND, SUBFRAME_GAINS_3, 3, CODEBOOK_5_64, false, 8192),
    // 18.2
    NarrowbandMode(true, false, GAINS_NARROWBAND, SUBFRAME_GAINS_3, 3,
        SplitCodebook(SpeexInnovationTables.NARROWBAND_5_256, 5, 8, 8), false, 4915),
    // 24.6
    NarrowbandMode(true, false, GAINS_NARROWBAND, SUBFRAME_GAINS_3, 3, CODEBOOK_5_64, true, 1638),
    // 3.95
    NarrowbandMode(false, true, null, null, 0,
        SplitCodebook(SpeexInnovationTables.NARROWBAND_20_32, 20, 2, 5), false, 16384),
)

private const val VOCODER_MODE = 1
private const val USER_MESSAGE = 13
private const val MESSAGE = 14
private const val TERMINATOR = 15

/** Bits of the high band's modes, for a frame with more than one such layer. */
private val HIGH_BAND_BITS = intArrayOf(0, 36, 112, 192, 352, 0, 0, 0)

/** The decoder of the low band, 0 to 4 kHz. */
internal class SpeexNarrowband {
    private val excitation = ShortArray(FRAME_START + BAND_SAMPLES + 6)
    private val pairs = IntArray(ORDER)
    private val lastPairs = IntArray(ORDER)
    private val subframePairs = IntArray(ORDER)
    private val filter = IntArray(ORDER)
    private val nextFilter = IntArray(ORDER)
    private val filterMemory = IntArray(ORDER)
    private val highPassMemory = IntArray(2)
    private val pairsToFilter = PairsToFilter(ORDER)
    private val noise = SpeexNoise()
    private val pitchFilter = PitchFilter(excitation)

    private val pitchSum = IntArray(SUBFRAME_SAMPLES)
    private val innovation = IntArray(SUBFRAME_SAMPLES)
    private val innovation2 = IntArray(SUBFRAME_SAMPLES)
    private val pitchGain = IntArray(3)
    private var pitch = 0

    private var firstFrame = true
    private var pulse = 0
    private var vocoderPulse = 0
    private var vocoderInnovation = 0
    private var vocoderMean = 0

    /** Whether the encoder said that it sends nothing until the sound changes. */
    var silence: Boolean = false
        private set

    /** For each subframe the gain of the synthesis filter at 4 kHz, where the bands meet. */
    val gainAtBandEdge: IntArray = IntArray(SUBFRAMES)

    /**
     * Decodes the low band of a frame into the first half of [samples]. The second half receives
     * the innovation, from which the high band can be made.
     */
    fun decode(bits: SpeexBits, samples: ShortArray): Int {
        val number = readMode(bits)
        if (number < 0) return number

        excitation.copyInto(excitation, 0, BAND_SAMPLES, excitation.size)
        val mode = MODES[number]
        if (mode == null) {
            decodeNothing(samples)
            return DECODED
        }

        readPairs(bits, mode.finePairs)
        if (firstFrame) pairs.copyInto(lastPairs)

        val framePitch = if (mode.framePitch) PITCH_START + bits.read(7) else 0
        val frameGain = if (mode.pitchGains == null) multiplyP(2185, bits.read(4) shl 6, 15) else 0
        val gain = multiplyWideQ15(28406, FRAME_GAINS[bits.read(5)])
        silence = number == VOCODER_MODE && bits.read(4) == 15

        val bestPitch = readExcitation(bits, number, mode, framePitch, frameGain, gain, samples)
        if (mode.combGain > 0) {
            pitchFilter.enhance(FRAME_START - SUBFRAME_SAMPLES, samples, 0, bestPitch, mode.combGain)
            pitchFilter.enhance(FRAME_START + SUBFRAME_SAMPLES, samples, 2 * SUBFRAME_SAMPLES, bestPitch, mode.combGain)
        } else {
            val from = FRAME_START - SUBFRAME_SAMPLES
            excitation.copyInto(samples, 0, from, from + BAND_SAMPLES)
        }
        synthesizeFrame(samples)
        pairs.copyInto(lastPairs)
        firstFrame = false
        return DECODED
    }

    /** The level of the excitation in one subframe. */
    fun excitationLevel(subframe: Int): Int =
        rootMeanSquare(excitation, FRAME_START + subframe * SUBFRAME_SAMPLES, SUBFRAME_SAMPLES)

    /**
     * Finds the low band in the frame and returns its mode, or [END_OF_STREAM] or
     * [CORRUPT_STREAM]. Messages in front of it are skipped, and up to two high band layers. Each
     * turn of the loop reads at least five bits, so the loop ends with the frame.
     *
     * A layer whose mode has no size makes the count of bits to skip negative. The reader goes back
     * to the start of that layer, finds it a second time and then a third layer: corrupt.
     */
    private fun readMode(bits: SpeexBits): Int {
        while (true) {
            if (bits.remaining() < 5) return END_OF_STREAM
            if (bits.read(1) == 1) {
                bits.skip(HIGH_BAND_BITS[bits.read(3)] - 4)
                if (bits.remaining() < 5) return END_OF_STREAM
                if (bits.read(1) == 1) {
                    bits.skip(HIGH_BAND_BITS[bits.read(3)] - 4)
                    if (bits.read(1) == 1) return CORRUPT_STREAM
                }
            }
            if (bits.remaining() < 4) return END_OF_STREAM
            when (val mode = bits.read(4)) {
                in MODES.indices -> return mode
                TERMINATOR -> return END_OF_STREAM
                MESSAGE -> bits.skip(messageBits(bits.read(4)))
                USER_MESSAGE -> bits.skip(5 + 8 * bits.read(4))
                else -> return CORRUPT_STREAM
            }
        }
    }

    private fun messageBits(kind: Int): Int = when {
        kind < 2 -> 1
        kind < 8 -> 4
        kind < 10 -> 8
        kind < 12 -> 16
        kind < 14 -> 32
        else -> 64
    }

    /** A frame without content: noise at the level of the last frame, which fades. */
    private fun decodeNothing(samples: ShortArray) {
        widenBandwidth(30474, filter, nextFilter)
        val level = rootMeanSquare(excitation, FRAME_START, BAND_SAMPLES)
        for (i in 0 until BAND_SAMPLES) excitation[FRAME_START + i] = noise.next(level).toShort()
        firstFrame = true
        synthesize(excitation, FRAME_START, nextFilter, filterMemory, samples, 0, BAND_SAMPLES)
        samples.fill(0, BAND_SAMPLES, 2 * BAND_SAMPLES)
    }

    private fun readPairs(bits: SpeexBits, fine: Boolean) {
        for (i in 0 until ORDER) pairs[i] = (i + 1) shl 11
        addPairs(bits, SpeexLspTables.NARROWBAND, pairs, 0, ORDER, 5)
        addPairs(bits, SpeexLspTables.NARROWBAND_LOW_1, pairs, 0, 5, 4)
        if (fine) addPairs(bits, SpeexLspTables.NARROWBAND_LOW_2, pairs, 0, 5, 3)
        addPairs(bits, SpeexLspTables.NARROWBAND_HIGH_1, pairs, 5, 5, 4)
        if (fine) addPairs(bits, SpeexLspTables.NARROWBAND_HIGH_2, pairs, 5, 5, 3)
    }

    /** Reads the excitation of the four subframes. Returns the pitch that fits the frame best. */
    private fun readExcitation(
        bits: SpeexBits, number: Int, mode: NarrowbandMode,
        framePitch: Int, frameGain: Int, gain: Int, samples: ShortArray,
    ): Int {
        var bestPitch = 40
        var bestGain = 0
        for (subframe in 0 until SUBFRAMES) {
            val offset = subframe * SUBFRAME_SAMPLES
            val at = FRAME_START + offset
            excitation.fill(0, at, at + SUBFRAME_SAMPLES)

            val table = mode.pitchGains
            if (table == null) {
                repeatPitch(at, framePitch, frameGain)
            } else {
                readPitch(bits, table, at, if (mode.framePitch) framePitch else PITCH_START)
            }
            for (i in pitchSum.indices) pitchSum[i] = saturate(pitchSum[i], PITCH_LIMIT)

            val total = pitchGainSum()
            if (isBetterPitch(total, bestPitch, bestGain)) {
                bestPitch = pitch
                if (total > bestGain) bestGain = total
            }

            val gains = mode.gains
            val scale = if (gains == null) gain else multiplyWideQ14(gains[bits.read(mode.gainBits)], gain)
            readInnovation(bits, mode, scale)
            for (i in 0 until SUBFRAME_SAMPLES) {
                val sum = (pitchSum[i] shl 1) + innovation[i]
                excitation[at + i] = saturate(shiftRounded(sum, SIGNAL_SHIFT), 32767).toShort()
                samples[BAND_SAMPLES + offset + i] = shiftRounded(innovation[i], SIGNAL_SHIFT).toShort()
            }
            if (number == VOCODER_MODE) vocode(at, framePitch, frameGain, gain)
        }
        return bestPitch
    }

    private fun readPitch(bits: SpeexBits, gains: PitchGains, at: Int, start: Int) {
        pitch = start + bits.read(gains.pitchBits)
        val row = 4 * bits.read(gains.gainBits)
        for (i in 0 until 3) pitchGain[i] = 32 + gains.table[row + i]
        pitchSum.fill(0)
        for (i in 0 until 3) {
            // Samples of this subframe are not known yet, so a short pitch is used twice.
            val delay = pitch + 1 - i
            val gain = pitchGain[2 - i] shl 7
            for (j in 0 until minOf(SUBFRAME_SAMPLES, delay)) {
                pitchSum[j] += multiply(gain, excitation[at + j - delay].toInt())
            }
            for (j in delay until minOf(SUBFRAME_SAMPLES, delay + pitch)) {
                pitchSum[j] += multiply(gain, excitation[at + j - delay - pitch].toInt())
            }
        }
    }

    private fun repeatPitch(at: Int, framePitch: Int, frameGain: Int) {
        val gain = minOf(frameGain, 63)
        for (i in 0 until SUBFRAME_SAMPLES) {
            pitchSum[i] = multiply(excitation[at + i - framePitch].toInt(), gain shl 7)
            excitation[at + i] = shiftRounded(pitchSum[i], 13).toShort()
        }
        pitch = framePitch
        pitchGain[0] = 0
        pitchGain[1] = gain
        pitchGain[2] = 0
    }

    private fun pitchGainSum(): Int {
        fun outer(gain: Int) = if (gain > 0) gain else -(gain shr 1)
        val middle = pitchGain[1]
        return int16((if (middle < 0) -middle else middle) + outer(pitchGain[0]) + outer(pitchGain[2]))
    }

    private fun isBetterPitch(gain: Int, bestPitch: Int, bestGain: Int): Boolean {
        fun near(a: Int, b: Int) =
            distance(2 * a, b) < 3 || distance(3 * a, b) < 4 || distance(4 * a, b) < 5
        return (gain > bestGain && !near(bestPitch, pitch)) ||
            (gain > multiplyQ(19661, bestGain, 15) && near(pitch, bestPitch)) ||
            (multiplyQ(21955, gain, 15) > bestGain && near(bestPitch, pitch))
    }

    private fun distance(a: Int, b: Int): Int = if (a < b) b - a else a - b

    private fun readInnovation(bits: SpeexBits, mode: NarrowbandMode, scale: Int) {
        val codebook = mode.innovation
        if (codebook == null) {
            for (i in innovation.indices) innovation[i] = noise.next(1) shl SIGNAL_SHIFT
        } else {
            codebook.read(bits, innovation)
        }
        scaleSignal(innovation, scale)
        if (mode.secondInnovation && codebook != null) {
            codebook.read(bits, innovation2)
            scaleSignal(innovation2, multiplyWideQ15(14895, scale))
            for (i in innovation.indices) innovation[i] += innovation2[i]
        }
    }

    /** The mode for background noise: pulses at the pitch, mixed with the noise. */
    private fun vocode(at: Int, framePitch: Int, frameGain: Int, gain: Int) {
        val voiced = int16(multiplyP(24576, frameGain - 13, 14)).coerceIn(0, 64)
        excitation.fill(0, at, at + SUBFRAME_SAMPLES)
        while (pulse < SUBFRAME_SAMPLES) {
            if (pulse >= 0) {
                val height = shiftRounded(multiply(voiced, shiftRounded(gain, SIGNAL_SHIFT)), 6)
                excitation[at + pulse] = multiply(squareRoot(2 * framePitch), height).toShort()
            }
            pulse += framePitch
        }
        pulse -= SUBFRAME_SAMPLES

        for (i in 0 until SUBFRAME_SAMPLES) {
            val now = excitation[at + i].toInt()
            val pulses = int16(multiplyQ(22938, now, 15) + multiplyQ(9830, vocoderPulse, 15))
            val noises =
                multiplyQ(32767 - multiply(435, voiced), shiftRounded(innovation[i], SIGNAL_SHIFT), 15) -
                    int16(multiplyQ(multiply(77, voiced), shiftRounded(vocoderInnovation, SIGNAL_SHIFT), 15))
            val mixed = int16(pulses + noises)
            vocoderPulse = now
            vocoderInnovation = innovation[i]
            vocoderMean = int16(shiftRounded(multiply(26214, vocoderMean) + multiply(6554, mixed), 15))
            excitation[at + i] = (mixed - vocoderMean).toShort()
        }
    }

    /** Turns the excitation in [samples] into sound, with a filter between the last frame's and this one's. */
    private fun synthesizeFrame(samples: ShortArray) {
        for (subframe in 0 until SUBFRAMES) {
            interpolatePairs(lastPairs, pairs, subframePairs, subframe, margin = 16)
            pairsToFilter.convert(subframePairs, nextFilter)
            gainAtBandEdge[subframe] = gainAtUpperEnd(nextFilter)
            val at = subframe * SUBFRAME_SAMPLES
            synthesize(samples, at, filter, filterMemory, samples, at, SUBFRAME_SAMPLES)
            nextFilter.copyInto(filter)
        }
        highPass(samples, BAND_SAMPLES, highPassMemory)
    }

    private companion object {
        /** 32000 as an excitation, in the format of [pitchSum]. */
        const val PITCH_LIMIT = 32000 shl (SIGNAL_SHIFT - 1)
    }
}

/** The filter that brings out the pitch of a voice: multicomb() and interp_pitch() in filters.c. */
private class PitchFilter(private val excitation: ShortArray) {
    private val back = ShortArray(COUNT)
    private val other = ShortArray(COUNT)
    private val fits = Array(4) { IntArray(7) }

    /** Filters [COUNT] samples of the excitation from [at] on into [output]. */
    fun enhance(at: Int, output: ShortArray, outputAt: Int, pitch: Int, combGain: Int) {
        shifted(at, pitch, back)
        shifted(at, if (pitch > 40) 2 * pitch else -pitch, other)

        // Half the values when one is large, so that the sums below fit 32 bits.
        var halve = false
        for (i in at until at + COUNT) if (excitation[i] > 16383 || excitation[i] < -16383) halve = true
        if (halve) {
            for (i in 0 until COUNT) {
                excitation[at + i] = (excitation[at + i].toInt() shr 1).toShort()
                back[i] = (back[i].toInt() shr 1).toShort()
                other[i] = (other[i].toInt() shr 1).toShort()
            }
        }

        val level = squareRoot(1 + innerProduct(excitation, at, excitation, at, COUNT))
        val c1 = int16(multiplyQ(13107, combGain, 15) + 2294)
        val c2 = int16(16384 + multiplyQ(28180, c1 - 2294, 14))
        val near = weight(at, back, level, c1, c2)
        val far = weight(at, other, level, c1, c2)
        val gain0 = multiplyQ(if (pitch > 40) 22938 else 19661, near, 15)
        val gain1 = multiplyQ(if (pitch > 40) 9830 else 19661, far, 15)
        for (i in 0 until COUNT) {
            val added = shiftRounded(multiply(gain0, back[i].toInt()) + multiply(gain1, other[i].toInt()), 8)
            output[outputAt + i] = (excitation[at + i] + added).toShort()
        }

        val newLevel = maxOf(rootMeanSquare(output, outputAt, COUNT), 1)
        val oldLevel = minOf(maxOf(rootMeanSquare(excitation, at, COUNT), 1), newLevel)
        val correction = divideRounded16(oldLevel shl 14, newLevel)
        for (i in outputAt until outputAt + COUNT) {
            val sample = multiplyQ(correction, output[i].toInt(), 14)
            output[i] = (if (halve) saturate(int16(sample), 16383) shl 1 else sample).toShort()
        }
        if (halve) {
            for (i in at until at + COUNT) excitation[i] = (excitation[i].toInt() shl 1).toShort()
        }
    }

    /** How much of [shifted] to add: the more, the better it fits the excitation. */
    private fun weight(at: Int, shifted: ShortArray, level: Int, c1: Int, c2: Int): Int {
        var shiftedLevel = squareRoot(1000 + innerProduct(shifted, 0, shifted, 0, COUNT))
        val fit = maxOf(innerProduct(shifted, 0, excitation, at, COUNT), 0)
        if ((shiftedLevel shl 6) < level) shiftedLevel = int16(1 + shiftRounded(level, 6))
        val match =
            if (fit > multiply(shiftedLevel, level)) 16384
            else divideRounded16(divideRounded(fit, level) shl 14, shiftedLevel)
        val ratio = divideRounded16(level shl 8, shiftedLevel)
        val damping = maxOf(int16(32767 - multiplyQ(multiplyQ(c2, match, 15), match, 13)), c1)
        return multiplyQ(divideRounded16(c1 shl 14, damping), ratio, 14)
    }

    /**
     * The excitation from about [pitch] samples ago, at the delay that fits best. The delay is
     * looked for in steps of a fraction of a sample. A negative [pitch] looks ahead.
     */
    private fun shifted(at: Int, pitch: Int, into: ShortArray) {
        for (j in 0 until 7) {
            fits[0][j] = innerProduct(excitation, at, excitation, at - pitch - 3 + j, COUNT)
        }
        for (i in 0 until 3) {
            for (j in 0 until 7) {
                var sum = 0
                for (k in maxOf(3 - j, 0) until minOf(10 - j, 7)) sum += multiplyWideQ15(SHIFTS[i][k], fits[0][j + k - 3])
                fits[i + 1][j] = sum
            }
        }
        var bestI = 0
        var bestJ = 0
        var best = fits[0][0]
        for (i in 0 until 4) {
            for (j in 0 until 7) {
                if (fits[i][j] > best) {
                    best = fits[i][j]
                    bestI = i
                    bestJ = j
                }
            }
        }
        val from = at - (pitch - bestJ + 3)
        if (bestI == 0) {
            excitation.copyInto(into, 0, from, from + COUNT)
            return
        }
        val shift = SHIFTS[bestI - 1]
        for (i in 0 until COUNT) {
            var sum = 0
            for (k in 0 until 7) sum += excitation[from + i + k - 3] * shift[k]
            into[i] = shiftRounded(sum, 15).toShort()
        }
    }

    private companion object {
        const val COUNT = 2 * SUBFRAME_SAMPLES

        /** Interpolation between samples, for the three fractions of a sample. */
        val SHIFTS = arrayOf(
            intArrayOf(-390, 1540, -4993, 20123, 20123, -4993, 1540),
            intArrayOf(-1064, 2817, -6694, 31589, 6837, -990, -209),
            intArrayOf(-209, -990, 6837, 31589, -6694, 2817, -1064),
        )
    }
}
