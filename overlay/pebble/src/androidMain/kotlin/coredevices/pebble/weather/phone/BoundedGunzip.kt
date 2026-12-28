package coredevices.pebble.weather.phone

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.util.zip.GZIPInputStream

/** Unpacks at most [limit] bytes. Null for more than that and for what is no gzip. */
internal fun boundedGunzip(data: InputStream, limit: Int): ByteArray? = try {
    GZIPInputStream(data).use { gzip ->
        val out = ByteArrayOutputStream()
        val buffer = ByteArray(8 * 1024)
        while (true) {
            // Asks for one byte more than allowed, which shows that there is more, and for nothing beyond.
            val read = gzip.read(buffer, 0, minOf(buffer.size, limit + 1 - out.size()))
            if (read < 0) return@use out.toByteArray()
            out.write(buffer, 0, read)
            if (out.size() > limit) return@use null
        }
        @Suppress("UNREACHABLE_CODE")
        null
    }
} catch (_: IOException) {
    null
}

internal fun boundedGunzip(data: ByteArray, limit: Int): ByteArray? = boundedGunzip(ByteArrayInputStream(data), limit)
