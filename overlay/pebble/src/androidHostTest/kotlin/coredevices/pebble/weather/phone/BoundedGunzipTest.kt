package coredevices.pebble.weather.phone

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.util.zip.GZIPOutputStream
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class BoundedGunzipTest {
    private fun gzip(data: ByteArray) = ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(data) } }.toByteArray()

    @Test
    fun upToTheLimitItComesBackWhole() {
        val data = ByteArray(20_000) { it.toByte() }
        assertContentEquals(data, boundedGunzip(gzip(data), 20_000))
        assertNull(boundedGunzip(gzip(data), 19_999))
        assertContentEquals(ByteArray(0), boundedGunzip(gzip(ByteArray(0)), 10))
    }

    @Test
    fun whatIsNoGzipIsNull() {
        assertNull(boundedGunzip("nonsense".encodeToByteArray(), 100))
        assertNull(boundedGunzip(ByteArray(0), 100))
        assertNull(boundedGunzip(gzip(ByteArray(20_000) { (it * 31).toByte() }).copyOf(100), 20_000))
    }

    /** 200 MB of zeros in about 200 KB. Only the start of them may be unpacked. */
    @Test
    fun aGzipBombStopsAtTheLimit() {
        val bomb = ByteArrayOutputStream().also { out ->
            GZIPOutputStream(out).use { gzip -> val zeros = ByteArray(1 shl 20); repeat(200) { gzip.write(zeros) } }
        }.toByteArray()
        var taken = 0
        val counted = object : InputStream() {
            override fun read(): Int = if (taken < bomb.size) bomb[taken++].toInt() and 0xff else -1
            override fun read(b: ByteArray, off: Int, len: Int): Int {
                if (taken == bomb.size) return -1
                val size = minOf(len, bomb.size - taken)
                bomb.copyInto(b, off, taken, taken + size)
                taken += size
                return size
            }
        }
        assertNull(boundedGunzip(counted, MAX_UNPACKED_BYTES))
        assertTrue(taken < bomb.size / 20, "read $taken of ${bomb.size}")
    }
}
