package coredevices.speex

import java.io.DataInputStream
import java.io.File
import java.util.zip.CRC32
import kotlin.random.Random
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue
import org.junit.Test

/**
 * The decoder against libspeex, the C decoder that Orb used before. What libspeex made of the streams
 * is recorded in test-data, so no C code is built or run here. tools/speex_reference makes the
 * record, and can make more of them.
 *
 * The samples must be the same, bit for bit.
 */
class SpeexStreamsTest {
    private val data = File(System.getProperty("orb.speex.data") ?: error("orb.speex.data is not set"))
    private val pcm = ByteArray(SpeexCodec.FRAME_BYTES)

    /** The recorded frames of a watch: a length byte, then that many bytes, as the watch sends them. */
    private val recording: List<ByteArray> = run {
        val bytes = data.resolve("speex-frames.dat").readBytes()
        val frames = mutableListOf<ByteArray>()
        var at = 0
        while (at < bytes.size) {
            val length = bytes[at].toInt() and 0xff
            frames += bytes.copyOfRange(at + 1, at + 1 + length)
            at += 1 + length
        }
        assertEquals(bytes.size, at)
        frames
    }
    private val recordingPcm = data.resolve("audio-result.pcm").readBytes()

    private fun codec() = SpeexCodec(sampleRate = 16_000, bitRate = 12_800, frameSize = 320)

    private fun SpeexWideband.decode(frame: ByteArray): Int = decode(frame, 0, frame.size, pcm)

    private class Stream(val name: String, val frames: List<ByteArray>, val results: List<Int>, val sums: List<Int>)

    /** The format is described in speex_reference.c. */
    private fun streams(file: File): Sequence<Stream> = sequence {
        DataInputStream(file.inputStream().buffered()).use { input ->
            while (true) {
                val length = input.read()
                if (length < 0) break
                val name = input.readNBytes(length).decodeToString()
                val count = input.readUnsignedByte() or (input.readUnsignedByte() shl 8)
                val frames = ArrayList<ByteArray>(count)
                val results = ArrayList<Int>(count)
                val sums = ArrayList<Int>(count)
                repeat(count) {
                    frames += ByteArray(input.readUnsignedByte()).also(input::readFully)
                    results += input.readByte().toInt()
                    sums += if (results.last() == DECODED) Integer.reverseBytes(input.readInt()) else 0
                }
                yield(Stream(name, frames, results, sums))
            }
        }
    }

    /** Compares every frame of a file, and returns the names of its streams and the count of each result. */
    private fun compare(file: File): Pair<List<String>, Map<Int, Int>> {
        val names = mutableListOf<String>()
        val results = mutableMapOf<Int, Int>()
        for (stream in streams(file)) {
            names += stream.name
            val decoder = SpeexWideband()
            for ((index, frame) in stream.frames.withIndex()) {
                val expected = stream.results[index]
                assertEquals(expected, decoder.decode(frame), "result of frame $index of ${stream.name}")
                if (expected == DECODED) {
                    val sum = CRC32().also { it.update(pcm, 0, pcm.size) }.value.toInt()
                    assertEquals(stream.sums[index], sum, "samples of frame $index of ${stream.name}")
                }
                results.merge(expected, 1, Int::plus)
            }
        }
        return names to results
    }

    @Test
    fun theRecordingOfAWatchDecodesToTheSamplesOfLibspeex() {
        for (header in listOf(false, true)) {
            val decoded = ArrayList<Byte>()
            codec().use { codec ->
                for (frame in recording) {
                    val sent = if (header) byteArrayOf(frame.size.toByte()) + frame else frame
                    assertEquals(SpeexDecodeResult.Success, codec.decodeFrame(sent, pcm, header))
                    decoded += pcm.asList()
                }
            }
            assertContentEquals(recordingPcm, decoded.toByteArray())
        }
    }

    @Test
    fun everyModeAndDamagedStreamsDecodeAsLibspeexDoes() {
        val (names, results) = compare(data.resolve("streams.dat"))
        for (low in 0..8) {
            for (high in 0..4) {
                for (kind in listOf("encoded", "random")) {
                    assertEquals(1, names.count { "$kind low $low high $high" in it }, "$kind $low $high")
                }
            }
        }
        // Noise in the high band while the encoder sends nothing, which the streams above do not reach.
        assertEquals(1, names.count { it == "1 pauses" })
        assertEquals(106, names.size)
        assertEquals(mapOf(DECODED to DECODED_FRAMES, CORRUPT_STREAM to CORRUPT_FRAMES, END_OF_STREAM to ENDED_FRAMES), results)
    }

    /** More streams of tools/speex_reference, named with -Porb.speex.streams=FILE. */
    @Test
    fun moreStreamsDecodeAsLibspeexDoes() {
        val file = System.getProperty("orb.speex.streams") ?: return
        val (names, results) = compare(File(file))
        println("The decoder gives the results and samples of libspeex for ${names.size} streams: $results")
        assertTrue(results.getValue(DECODED) > 0)
    }

    /** Decoding changes the decoder's state, so the same audio shows that no refused call reached it. */
    @Test
    fun refusedCallsBetweenFramesChangeNothing() {
        val refused = listOf(0 to 640, 256 to 640, 257 to 640, 70_000 to 640, 32 to 0, 32 to 639)
        val decoded = ArrayList<Byte>()
        codec().use { codec ->
            for ((index, frame) in recording.withIndex()) {
                val (encodedBytes, decodedBytes) = refused[index % refused.size]
                val untouched = ByteArray(decodedBytes) { 0x5a }
                val result = codec.decodeFrame(ByteArray(encodedBytes) { 0x7f }, untouched, hasHeaderByte = false)
                assertEquals(SpeexDecodeResult.CorruptStream, result)
                assertTrue(untouched.all { it == 0x5a.toByte() })
                assertEquals(SpeexDecodeResult.Success, codec.decodeFrame(frame, pcm, hasHeaderByte = false))
                decoded += pcm.asList()
            }
        }
        assertContentEquals(recordingPcm, decoded.toByteArray())
    }

    /** Frames that need no luck to be refused: an unused mode in each band, a terminator, and no content. */
    @Test
    fun aFrameThatDoesNotDecodeLeavesTheOutputAlone() {
        val frames = mapOf(
            byteArrayOf(0b0_1001_000) to CORRUPT_STREAM, // low band mode 9
            byteArrayOf(0b0_0000_1_11.toByte(), 0b0_0000000) to CORRUPT_STREAM, // high band mode 6
            byteArrayOf(0b1_101_0_000.toByte(), 0) to CORRUPT_STREAM, // a layer without a size, so found twice
            byteArrayOf(0b0_1111_000) to END_OF_STREAM,
            byteArrayOf(0b1_001_0000.toByte(), 0, 0, 0, 0b0000_1_101) to END_OF_STREAM, // four bits after a layer
            byteArrayOf(0b0_1101_111, 0b1_0000000.toByte()) to END_OF_STREAM, // a message past the end
        )
        for ((frame, expected) in frames) {
            pcm.fill(0x5a)
            assertEquals(expected, SpeexWideband().decode(frame), frame.contentToString())
            assertTrue(pcm.all { it == 0x5a.toByte() }, frame.contentToString())
        }
    }

    @Test
    fun aDecodedFrameIsWrittenOnlyIntoItsOwnBytes() {
        val decoded = ByteArray(SpeexCodec.FRAME_BYTES + 64) { 0x5a }
        codec().use { assertEquals(SpeexDecodeResult.Success, it.decodeFrame(recording.first(), decoded, false)) }
        assertContentEquals(recordingPcm.copyOf(SpeexCodec.FRAME_BYTES), decoded.copyOf(SpeexCodec.FRAME_BYTES))
        assertTrue(decoded.drop(SpeexCodec.FRAME_BYTES).all { it == 0x5a.toByte() })
    }

    /**
     * Frames of every length the boundary lets through, with content no encoder made: each gives a
     * known result. An index outside an array would be an exception here. The time limit is for a
     * decoder that hangs. This needs about a second.
     */
    @Test(timeout = 120_000)
    fun noiseOfEveryLengthGivesAKnownResult() {
        val random = Random(20261226)
        repeat(40) {
            val decoder = SpeexWideband()
            for (length in (1..SpeexCodec.MAX_ENCODED_BYTES).shuffled(random)) {
                val frame = random.nextBytes(length)
                // Half of them start with a mode that exists, so that they are decoded.
                if (random.nextBoolean()) frame[0] = (random.nextInt(9) shl 3 or random.nextInt(8)).toByte()
                assertTrue(decoder.decode(frame) in setOf(DECODED, END_OF_STREAM, CORRUPT_STREAM))
            }
        }
    }

    /** The decoder takes its memory when it is created. Frames, damaged ones too, take none. */
    @Test
    fun framesTakeNoMemory() {
        // Not in Android's class library, which these tests are compiled against.
        val threads = Class.forName("java.lang.management.ManagementFactory").getMethod("getThreadMXBean").invoke(null)
        val counter = Class.forName("com.sun.management.ThreadMXBean")
            .getMethod("getThreadAllocatedBytes", Long::class.javaPrimitiveType)
        @Suppress("DEPRECATION") // Its replacement is not in Android's class library either.
        fun count() = counter.invoke(threads, Thread.currentThread().id) as Long
        val random = Random(7)
        val frames = recording + List(300) { random.nextBytes(1 + random.nextInt(255)) }
        fun taken(work: () -> Unit): Long {
            val before = count()
            work()
            return count() - before
        }
        var decoder = SpeexWideband()
        // The first calls load classes, and the JVM takes memory for that.
        repeat(30) { taken { for (frame in frames) decoder.decode(frame) } }
        val created = taken { decoder = SpeexWideband() }
        assertTrue(created < 16_384, "a decoder takes $created bytes")
        val used = taken { for (frame in frames) decoder.decode(frame) }
        assertTrue(used < 32L * frames.size, "$used bytes for ${frames.size} frames")
    }

    /** The bits of an index choose among all rows of its table, and no more. So no index is outside. */
    @Test
    fun theTablesHaveARowForEveryIndex() {
        fun rows(table: ByteArray, bits: Int, length: Int) = assertEquals((1 shl bits) * length, table.size)
        with(SpeexLspTables) {
            rows(NARROWBAND, 6, 10)
            for (table in listOf(NARROWBAND_LOW_1, NARROWBAND_LOW_2, NARROWBAND_HIGH_1, NARROWBAND_HIGH_2)) rows(table, 6, 5)
            for (table in listOf(HIGH_BAND_1, HIGH_BAND_2)) rows(table, 6, 8)
        }
        rows(SpeexPitchGainTables.NARROWBAND, 7, 4)
        rows(SpeexPitchGainTables.LOW_BIT_RATE, 5, 4)
        with(SpeexInnovationTables) {
            rows(NARROWBAND_5_64, 6, 5)
            rows(NARROWBAND_5_256, 8, 5)
            rows(NARROWBAND_8_128, 7, 8)
            rows(NARROWBAND_10_16, 4, 10)
            rows(NARROWBAND_10_32, 5, 10)
            rows(NARROWBAND_20_32, 5, 20)
            rows(HIGH_BAND_8_128, 7, 8)
            rows(HIGH_BAND_10_32, 5, 10)
        }
    }

    @Test
    fun theBitReaderStopsAtTheEnd() {
        val bits = SpeexBits()
        assertFailsWith<IllegalArgumentException> { bits.load(ByteArray(300), 0, 256) }
        assertFailsWith<IllegalArgumentException> { bits.load(ByteArray(300), 0, -1) }
        // The byte after the frame, and the bytes of a longer frame before it, must not be read.
        bits.load(ByteArray(255) { -1 }, 0, 255)
        bits.load(byteArrayOf(-1, 0b1010_0101.toByte(), -1), 1, 1)
        assertEquals(0b101, bits.read(3))
        assertEquals(5, bits.remaining())
        assertEquals(0, bits.peek())
        assertEquals(0, bits.read(6))
        assertEquals(-1, bits.remaining())
        assertEquals(0, bits.read(1))
        bits.load(byteArrayOf(-1), 0, 1)
        bits.skip(8)
        assertEquals(0, bits.remaining())
        assertEquals(0, bits.peek())
        assertEquals(-1, bits.remaining())
        bits.load(byteArrayOf(-1), 0, 1)
        bits.skip(12)
        assertEquals(-1, bits.remaining())
    }

    @Test
    fun divisionByZeroGivesZero() {
        assertEquals(0, divide(5, 0))
        assertEquals(0, divideRounded(5, 0))
        assertEquals(0, divideRounded16(5, 0x1_0000))
        assertEquals(-3, divide(7, -2))
        assertEquals(Int.MIN_VALUE, divide(Int.MIN_VALUE, -1))
    }

    private companion object {
        const val DECODED_FRAMES = 3017
        const val CORRUPT_FRAMES = 289
        const val ENDED_FRAMES = 36
    }
}
