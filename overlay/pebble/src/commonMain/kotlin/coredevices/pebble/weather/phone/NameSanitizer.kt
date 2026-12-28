package coredevices.pebble.weather.phone

import kotlin.math.roundToInt

private const val MAX_NAME_LENGTH = 32
private const val MAX_NAME_BYTES = 64

/**
 * The name of a place without anything that is not plain text: no control, format, private-use or
 * unassigned characters, so no bidi controls and no zero-width ones, and no surrogates. Characters
 * outside the basic plane go with the surrogates, and a watch has no glyphs for them.
 */
internal fun cleanPlaceName(raw: String): String {
    val name = StringBuilder()
    var bytes = 0
    var gap = false
    for (char in raw) {
        if (char.isWhitespace()) {
            gap = name.isNotEmpty()
            continue
        }
        if (char.category in REMOVED) continue
        val size = (if (gap) 1 else 0) + char.toString().encodeToByteArray().size
        val length = (if (gap) 1 else 0) + 1
        if (name.length + length > MAX_NAME_LENGTH || bytes + size > MAX_NAME_BYTES) break
        if (gap) name.append(' ')
        name.append(char)
        gap = false
        bytes += size
    }
    return name.toString()
}

private val REMOVED = setOf(
    CharCategory.CONTROL,
    CharCategory.FORMAT,
    CharCategory.SURROGATE,
    CharCategory.PRIVATE_USE,
    CharCategory.UNASSIGNED,
)

/** About 11 km. The watch needs no more for its sun times. */
internal fun roundToOneDecimal(degrees: Double): Double = (degrees * 10).roundToInt() / 10.0
