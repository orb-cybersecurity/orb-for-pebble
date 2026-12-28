package coredevices.speex

// Orb for Pebble: the filters of the Speex decoder, after filters.c, lsp.c, ltp.c and cb_search.c
// of libspeex 1.2.1. Copyright (C) 2002-2006 Jean-Marc Valin, David Rowe. The licence is in
// speex-COPYING.txt in the app's META-INF/orb-notices.
//
// An array and an offset stand where the C code has a pointer. Kotlin checks every index.

internal const val SUBFRAMES: Int = 4
internal const val SUBFRAME_SAMPLES: Int = 40

/** Samples of one frame in one of the two bands. */
internal const val BAND_SAMPLES: Int = SUBFRAMES * SUBFRAME_SAMPLES

/** The bits after the point in the innovation and in what is added to it. */
internal const val SIGNAL_SHIFT: Int = 14

/** 1.0 as a coefficient of a prediction filter. */
private const val LPC_ONE: Int = 8192

/** The split codebook of an innovation: [parts] vectors of [length] samples, 2^[indexBits] to choose from. */
internal class SplitCodebook(
    val table: ByteArray,
    val length: Int,
    val parts: Int,
    val indexBits: Int,
    val signed: Boolean = false,
) {
    /** Reads one innovation of [SUBFRAME_SAMPLES] samples into [innovation]. */
    fun read(bits: SpeexBits, innovation: IntArray) {
        for (part in 0 until parts) {
            val negative = signed && bits.read(1) == 1
            val row = bits.read(indexBits) * length
            for (i in 0 until length) {
                val value = table[row + i].toInt() shl (SIGNAL_SHIFT - 5)
                innovation[part * length + i] = if (negative) -value else value
            }
        }
    }
}

/** Multiplies [signal] by [scale] in place. */
internal fun scaleSignal(signal: IntArray, scale: Int) {
    for (i in signal.indices) signal[i] = multiplyWideQ14(signal[i] shr 7, scale) shl 7
}

/** Moves the poles of a filter inwards: coefficient i is multiplied by [gamma] to the power i + 1. */
internal fun widenBandwidth(gamma: Int, coefficients: IntArray, widened: IntArray) {
    var factor = gamma
    for (i in coefficients.indices) {
        widened[i] = int16(multiplyP(factor, coefficients[i], 15))
        factor = int16(multiplyP(factor, gamma, 15))
    }
}

/** The gain of a prediction filter at the upper end of its band. */
internal fun gainAtUpperEnd(coefficients: IntArray): Int {
    var gain = LPC_ONE
    for (i in coefficients.indices) gain += if (i % 2 == 0) -coefficients[i] else coefficients[i]
    return gain
}

/** The all-pole synthesis filter. [memory] holds its state from one call to the next. */
internal fun synthesize(
    input: ShortArray, inputAt: Int,
    coefficients: IntArray, memory: IntArray,
    output: ShortArray, outputAt: Int,
    count: Int,
) {
    val last = coefficients.size - 1
    for (i in 0 until count) {
        val sample = int16(saturate(input[inputAt + i] + shiftRounded(memory[0], 13), 32767))
        for (j in 0 until last) memory[j] = memory[j + 1] - multiply(coefficients[j], sample)
        memory[last] = -multiply(coefficients[last], sample)
        output[outputAt + i] = sample.toShort()
    }
}

/** The high-pass filter for the output of a wideband stream's low band, in place. */
internal fun highPass(samples: ShortArray, count: Int, memory: IntArray) {
    for (i in 0 until count) {
        val input = samples[i].toInt()
        val sum = multiply(16162, input) + memory[0]
        memory[0] = memory[1] + multiply(-32322, input) + (multiplyWideQ15(32313, sum) shl 1)
        memory[1] = multiply(16162, input) + (multiplyWideQ15(-15947, sum) shl 1)
        samples[i] = saturate(shiftRounded(sum, 14), 32767).toShort()
    }
}

/** The root mean square of [count] samples, a multiple of four. */
internal fun rootMeanSquare(samples: ShortArray, at: Int, count: Int): Int {
    var peak = 10
    for (i in at until at + count) {
        val magnitude = if (samples[i] < 0) -samples[i] else samples[i].toInt()
        if (magnitude > peak) peak = int16(magnitude)
    }
    if (peak > 16383) {
        return int16(squareRoot(energy(samples, at, count, down = 1, up = 0) / count) shl 4)
    }
    val up = if (peak < 2048) 3 else if (peak < 4096) 2 else if (peak < 8192) 1 else 0
    return int16(squareRoot(energy(samples, at, count, down = 0, up = up) / count) shl (3 - up))
}

/**
 * The sum of the squares, shifted down by 6 bits. One sample of -32768 hides the peak from the caller,
 * and then the squares of four samples can need all 32 bits. So they are shifted as an unsigned
 * number. The C code leaves this case open. The compiler of the Android NDK did the same there.
 */
private fun energy(samples: ShortArray, at: Int, count: Int, down: Int, up: Int): Int {
    var sum = 0
    for (group in 0 until count / 4) {
        var part = 0
        for (i in 4 * group until 4 * group + 4) {
            val sample = (samples[at + i].toInt() shr down) shl up
            part += multiply(sample, sample)
        }
        sum += part ushr 6
    }
    return sum
}

/** The inner product of [count] samples, a multiple of four, shifted down by 6 bits. */
internal fun innerProduct(a: ShortArray, aAt: Int, b: ShortArray, bAt: Int, count: Int): Int {
    var sum = 0
    for (group in 0 until count / 4) {
        var part = 0
        for (i in 4 * group until 4 * group + 4) part += a[aAt + i] * b[bAt + i]
        sum += part shr 6
    }
    return sum
}

/** Reads a row of [table] and adds it, shifted up, to [count] of the [pairs] from [first] on. */
internal fun addPairs(bits: SpeexBits, table: ByteArray, pairs: IntArray, first: Int, count: Int, shift: Int) {
    val row = bits.read(6) * count
    for (i in 0 until count) pairs[first + i] = int16(pairs[first + i] + (table[row + i].toInt() shl shift))
}

/**
 * Line spectral pairs between those of the last frame and those of this one, for the subframe
 * [subframe]. They are kept [margin] apart, which keeps the filter made of them stable.
 */
internal fun interpolatePairs(before: IntArray, now: IntArray, pairs: IntArray, subframe: Int, margin: Int) {
    val last = pairs.size - 1
    val weight = ((1 + subframe) shl 14) / SUBFRAMES
    for (i in pairs.indices) {
        pairs[i] = int16(multiplyP(16384 - weight, before[i], 14) + multiplyP(weight, now[i], 14))
    }
    if (pairs[0] < margin) pairs[0] = margin
    if (pairs[last] > 25736 - margin) pairs[last] = 25736 - margin
    for (i in 1 until last) {
        if (pairs[i] < pairs[i - 1] + margin) pairs[i] = int16(pairs[i - 1] + margin)
        if (pairs[i] > pairs[i + 1] - margin) {
            pairs[i] = int16((pairs[i] shr 1) + ((pairs[i + 1] - margin) shr 1))
        }
    }
}

/** Turns [order] line spectral pairs into the coefficients of a prediction filter. */
internal class PairsToFilter(private val order: Int) {
    private val half = order / 2
    private val p = Array(half + 1) { IntArray(order + 3) }
    private val q = Array(half + 1) { IntArray(order + 3) }

    fun convert(pairs: IntArray, coefficients: IntArray) {
        // Two polynomials, P and Q, as products of second order ones. Row i holds the first i of
        // them. Its values from column 2 to column 2 + 2 * i are not zero, the outer two are known.
        for (i in 0..half) {
            p[i][2] = IMPULSE
            p[i][2 + 2 * i] = IMPULSE
            q[i][2] = IMPULSE
            q[i][2 + 2 * i] = IMPULSE
        }
        p[1][3] = -multiplyWideQ14(cosine(pairs[0]) shl 2, IMPULSE)
        q[1][3] = -multiplyWideQ14(cosine(pairs[1]) shl 2, IMPULSE)
        for (i in 1 until half) {
            nextRow(p[i], p[i + 1], cosine(pairs[2 * i]) shl 2, 2 * i)
            nextRow(q[i], q[i + 1], cosine(pairs[2 * i + 1]) shl 2, 2 * i)
        }
        var lastP = 0
        var lastQ = 0
        for (j in 0 until order) {
            val nextP = p[half][j + 3]
            val nextQ = q[half][j + 3]
            coefficients[j] = saturate(shiftRounded(nextP + lastP + nextQ - lastQ, 8), 32767)
            lastP = nextP
            lastQ = nextQ
        }
    }

    private fun nextRow(row: IntArray, next: IntArray, cosine: Int, width: Int) {
        for (j in 1 until width + 1) {
            next[j + 2] = row[j + 2] - multiplyWideQ14(cosine, row[j + 1]) + row[j]
        }
        next[width + 3] = row[width + 1] - multiplyWideQ14(cosine, row[width + 2])
    }

    private companion object {
        /** One half, with 21 bits after the point. */
        const val IMPULSE = 1 shl 20
    }
}

/** Joins the two bands of a frame into its 16 kHz samples. */
internal class BandJoiner {
    private val low = ShortArray(BAND_SAMPLES + HALF_TAPS)
    private val high = ShortArray(BAND_SAMPLES + HALF_TAPS)

    /**
     * Reads the low band from the first half of [samples] and the high band from the second, and
     * writes the joined frame over both.
     */
    fun join(samples: ShortArray) {
        // Newest sample first, and after them those the last frame left for this one.
        low.copyInto(low, BAND_SAMPLES, 0, HALF_TAPS)
        high.copyInto(high, BAND_SAMPLES, 0, HALF_TAPS)
        for (i in 0 until BAND_SAMPLES) {
            low[i] = samples[BAND_SAMPLES - 1 - i]
            high[i] = samples[2 * BAND_SAMPLES - 1 - i]
        }
        for (i in 0 until BAND_SAMPLES) {
            val newest = BAND_SAMPLES - 1 - i
            var even = 0
            var odd = 0
            for (j in 0 until HALF_TAPS) {
                val l = low[newest + j].toInt()
                val h = high[newest + j].toInt()
                even += TAPS[2 * j] * (l - h)
                odd += TAPS[2 * j + 1] * (l + h)
            }
            samples[2 * i] = saturate(shiftRounded(even, 15), 32767).toShort()
            samples[2 * i + 1] = saturate(shiftRounded(odd, 15), 32767).toShort()
        }
    }

    private companion object {
        const val HALF_TAPS = 32
        val TAPS = intArrayOf(
            2, -7, -7, 18, 15, -39, -25, 75, 35, -130, -41, 212, 38, -327, -17, 483,
            -32, -689, 124, 956, -283, -1307, 543, 1780, -973, -2467, 1733, 3633, -3339, -6409, 9059, 30153,
            30153, 9059, -6409, -3339, 3633, 1733, -2467, -973, 1780, 543, -1307, -283, 956, 124, -689, -32,
            483, -17, -327, 38, 212, -41, -130, 35, 75, -25, -39, 15, 18, -7, -7, 2,
        )
    }
}
