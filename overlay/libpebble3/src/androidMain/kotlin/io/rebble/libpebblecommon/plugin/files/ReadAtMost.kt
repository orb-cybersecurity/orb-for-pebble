package io.rebble.libpebblecommon.plugin.files

import io.rebble.libpebblecommon.js.BridgeLimits
import java.io.ByteArrayOutputStream
import java.io.InputStream

/** All of it, or an error: whoever offers a file need not say how long it is, or can be wrong. */
internal fun InputStream.readAtMost(max: Long = BridgeLimits.FILE_BYTES): ByteArray {
    val whole = ByteArrayOutputStream()
    val piece = ByteArray(16_384)
    while (true) {
        val read = read(piece)
        if (read < 0) return whole.toByteArray()
        require(whole.size() + read <= max) { "more than $max bytes" }
        whole.write(piece, 0, read)
    }
}
