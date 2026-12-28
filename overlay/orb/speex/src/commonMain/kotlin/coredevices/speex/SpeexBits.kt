package coredevices.speex

// Orb for Pebble: the bit reader of the Speex decoder, after bits.c of libspeex 1.2.1.
// Copyright (C) 2002 Jean-Marc Valin. The licence is in speex-COPYING.txt in the app's
// META-INF/orb-notices.

/**
 * Reads the bits of one frame, the highest bit of a byte first. It never reads past the end: a
 * read that asks for more bits than are left gives 0, and so does every read after it until the
 * next [load]. libspeex does the same, so a frame that is cut short decodes to the same samples.
 */
internal class SpeexBits {
    private val bytes = ByteArray(MAX_BYTES)
    private var size = 0
    private var position = 0
    private var overflow = false

    /** Takes [length] bytes of [source], starting at [offset], as the next frame. */
    fun load(source: ByteArray, offset: Int, length: Int) {
        require(length in 0..MAX_BYTES) { "A Speex frame of $length bytes" }
        source.copyInto(bytes, 0, offset, offset + length)
        size = length * 8
        position = 0
        overflow = false
    }

    /** The bits that are left, or -1 after a read past the end. */
    fun remaining(): Int = if (overflow) -1 else size - position

    fun read(count: Int): Int {
        if (position + count > size) overflow = true
        if (overflow) return 0
        var value = 0
        repeat(count) {
            value = (value shl 1) or bitAt(position)
            position++
        }
        return value
    }

    /** The next bit, which stays unread. */
    fun peek(): Int {
        if (position + 1 > size) overflow = true
        return if (overflow) 0 else bitAt(position)
    }

    /** Skips [count] bits. [count] is negative for one kind of damaged frame, see [SpeexNarrowband]. */
    fun skip(count: Int) {
        if (position + count > size) overflow = true
        if (!overflow) position += count
    }

    private fun bitAt(at: Int): Int = (bytes[at shr 3].toInt() shr (7 - (at and 7))) and 1

    companion object {
        /** The watch states the length of a frame in one byte. */
        const val MAX_BYTES: Int = 255
    }
}
