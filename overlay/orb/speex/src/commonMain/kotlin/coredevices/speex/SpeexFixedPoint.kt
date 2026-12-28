package coredevices.speex

// Orb for Pebble: the arithmetic of the Speex decoder, after fixed_generic.h and math_approx.h of
// libspeex 1.2.1. Copyright (C) 2002-2003 Jean-Marc Valin. The licence is in speex-COPYING.txt in
// the app's META-INF/orb-notices.
//
// The decoder follows the fixed point build of libspeex bit for bit. Its 16-bit values are held in
// Int here and cut to 16 bits where the C code does that. Sums of 32 bits wrap around, which Kotlin
// defines and which the C code gets from the processor.

internal fun int16(value: Int): Int = value.toShort().toInt()

internal fun multiply(a: Int, b: Int): Int = int16(a) * int16(b)

/** A product shifted down by [shift] bits, without and with rounding. */
internal fun multiplyQ(a: Int, b: Int, shift: Int): Int = multiply(a, b) shr shift
internal fun multiplyP(a: Int, b: Int, shift: Int): Int = (multiply(a, b) + (1 shl (shift - 1))) shr shift

/** The product of a 16-bit and a 32-bit value, shifted down. P rounds the lower part. */
internal fun multiplyWideQ14(a: Int, b: Int): Int = multiply(a, b shr 14) + (multiply(a, b and 0x3fff) shr 14)
internal fun multiplyWideQ15(a: Int, b: Int): Int = multiply(a, b shr 15) + (multiply(a, b and 0x7fff) shr 15)
internal fun multiplyWideP15(a: Int, b: Int): Int =
    multiply(a, b shr 15) + ((multiply(a, b and 0x7fff) + 0x4000) shr 15)

internal fun shiftRounded(value: Int, shift: Int): Int = (value + ((1 shl shift) shr 1)) shr shift

internal fun saturate(value: Int, limit: Int): Int =
    if (value > limit) limit else if (value < -limit) -limit else value

/** Shifts down by [shift] bits, or up when it is negative. */
private fun shiftEither(value: Int, shift: Int): Int = if (shift > 0) value shr shift else value shl -shift

/**
 * Division as the ARM processors of phones do it: by zero it gives zero. No valid or damaged
 * stream of the tests divides by zero, and this keeps one that does from ending in an exception.
 */
internal fun divide(a: Int, b: Int): Int = if (b == 0) 0 else a / b

/** Division with rounding. The rounding term uses the lower 16 bits of [b], as in libspeex. */
internal fun divideRounded(a: Int, b: Int): Int = divide(a + (int16(b) shr 1), b)
internal fun divideRounded16(a: Int, b: Int): Int = int16(divideRounded(a, int16(b)))

/** The exponent of the highest power of 4 that is not above [value], read as unsigned. */
private fun log4(value: Int): Int = if (value == 0) 0 else (31 - value.countLeadingZeroBits()) shr 1

internal fun squareRoot(value: Int): Int {
    val k = log4(value) - 6
    val x = shiftEither(value, 2 * k)
    var root = int16(-12627 + multiplyQ(x, 4204, 14))
    root = int16(21173 + multiplyQ(x, root, 14))
    root = int16(3634 + multiplyQ(x, root, 14))
    return int16(shiftEither(root, 7 - k))
}

/** The cosine of an angle in Q13, in Q13. */
internal fun cosine(angle: Int): Int {
    val upperHalf = angle >= 12868
    val x = if (upperHalf) int16(25736 - angle) else angle
    val x2 = int16(multiplyP(x, x, 13))
    var sum = 340 + multiplyP(-10, x2, 13)
    sum = -4096 + multiplyP(x2, sum, 13)
    sum = multiplyP(x2, sum, 13)
    return int16(if (upperHalf) -8192 - sum else 8192 + sum)
}

/** e to the power of a value in Q11, in Q16. */
internal fun exponential(value: Int): Int {
    val x = int16(value)
    if (x > 21290) return Int.MAX_VALUE
    if (x < -21290) return 0
    val exponent = int16(multiplyP(23637, x, 14))
    val integer = exponent shr 11
    if (integer > 14) return Int.MAX_VALUE
    if (integer < -15) return 0
    val fraction = int16((exponent - int16(integer shl 11)) shl 3)
    var power = int16(3726 + multiplyQ(1301, fraction, 14))
    power = int16(11356 + multiplyQ(fraction, power, 14))
    power = int16(16384 + multiplyQ(fraction, power, 14))
    return shiftEither(power, -integer - 2)
}

/** The generator of the noise the decoder adds. It starts at the same number for each recording. */
internal class SpeexNoise {
    private var seed = 1000

    /** A random value with about the standard deviation [deviation]. */
    fun next(deviation: Int): Int {
        seed = seed * 1664525 + 1013904223
        val product = multiply(seed ushr 16, deviation)
        return int16(shiftRounded(product - (product shr 3), 14))
    }
}
