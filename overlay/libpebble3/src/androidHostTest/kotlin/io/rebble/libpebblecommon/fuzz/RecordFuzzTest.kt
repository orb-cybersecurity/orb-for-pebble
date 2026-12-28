package io.rebble.libpebblecommon.fuzz

import coredev.BlobDatabase
import io.rebble.libpebblecommon.health.parsers.parseOverlayData
import io.rebble.libpebblecommon.health.parsers.parseStepsData
import io.rebble.libpebblecommon.services.blobdb.DbWrite
import io.rebble.libpebblecommon.services.blobdb.WriteType
import java.io.ByteArrayOutputStream
import kotlin.random.Random
import kotlin.test.Test

/** Records inside the packets of a watch: settings and app entries it writes back, and health data. */
class RecordFuzzTest {
    /** The input is one byte with the length of the key, the key, four bytes of time and the value. */
    @Test fun blobRecords() = quietly {
        fun bytes(write: DbWrite) = byteArrayOf(write.key.size.toByte()) + write.key.asByteArray() +
            ByteArray(4) { (write.timestamp shr (8 * it)).toByte() } + write.value.asByteArray()
        Fuzzer(
            name = "blob-records",
            seeds = List(20) { bytes(BlobRecords.record(Random(it))) },
            generate = { bytes(BlobRecords.record(it)) },
            refusal = { false },
        ) { bytes ->
            val keyEnd = minOf(1 + ((bytes.firstOrNull() ?: 0).toInt() and 0xFF), bytes.size)
            val timeEnd = minOf(keyEnd + 4, bytes.size)
            val time = bytes.copyOfRange(keyEnd, timeEnd).foldRight(0u) { byte, sum -> (sum shl 8) or byte.toUByte().toUInt() }
            BlobRecords.read(DbWrite(
                token = 1u, database = BlobDatabase.Invalid, timestamp = time,
                key = bytes.copyOfRange(minOf(1, keyEnd), keyEnd).asUByteArray(), value = bytes.copyOfRange(timeEnd, bytes.size).asUByteArray(),
                writeType = WriteType.Write,
            ))
        }.run()
    }

    /** The input is one byte that picks the parser, two bytes with the size of an item, and the items. */
    @Test fun healthData() = quietly {
        Fuzzer(
            name = "health-data",
            seeds = List(20) { health(Random(it)) },
            generate = ::health,
            refusal = { false },
        ) { bytes ->
            if (bytes.size < 3) return@Fuzzer null
            val itemSize = ((bytes[1].toInt() and 0xFF) or ((bytes[2].toInt() and 0xFF) shl 8)).toUShort()
            val payload = bytes.copyOfRange(3, bytes.size)
            val records = if (bytes[0].toInt() and 1 == 0) parseStepsData(payload, itemSize) else parseOverlayData(payload, itemSize)
            check(records.size <= payload.size / 6) { "${records.size} records from ${payload.size} bytes" }
            records.size.coerceAtMost(20)
        }.run()
    }

    private fun health(random: Random): ByteArray {
        val out = ByteArrayOutputStream()
        fun number(value: Long, size: Int) = repeat(size) { out.write((value shr (8 * it)).toInt()) }
        val steps = random.nextBoolean()
        val version = if (steps) listOf(5, 6, 7, 12, 13, 14, 225).random(random) else random.nextInt(1, 6)
        val sampleSize = if (random.nextInt(3) == 0) random.nextInt(24) else mapOf(5 to 6, 6 to 12, 7 to 13, 12 to 15, 13 to 16)[version] ?: 18
        val samples = random.nextInt(16)
        val itemSize = when {
            random.nextInt(6) == 0 -> random.nextInt(40)
            steps -> 9 + samples * sampleSize
            else -> if (version >= 3) 26 else 18
        }
        out.write(if (steps) 0 else 1)
        number(itemSize.toLong(), 2)
        repeat(1 + random.nextInt(4)) {
            val start = out.size()
            if (steps) {
                number(version.toLong(), 2)
                number(random.nextLong(), 4)
                out.write(0)
                out.write(sampleSize)
                out.write(samples)
            } else {
                number(version.toLong(), 2)
                number(0, 2)
                number(random.nextLong(8), 2)
            }
            out.write(random.nextBytes((itemSize - (out.size() - start)).coerceAtLeast(0)))
        }
        return out.toByteArray()
    }
}
