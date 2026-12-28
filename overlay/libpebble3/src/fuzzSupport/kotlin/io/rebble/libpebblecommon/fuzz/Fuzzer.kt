package io.rebble.libpebblecommon.fuzz

import java.io.File
import java.util.concurrent.atomic.AtomicReference
import kotlin.random.Random

/**
 * Runs one parser on many malformed inputs. Malformed input has to end in a clean refusal, so each
 * of these is a finding:
 *
 * - an exception for which [refusal] is false, and any [Error], such as a full heap or stack,
 * - an input that takes longer than [HANG_SECONDS],
 * - an input for which the parser allocates more than [allocationLimit] says.
 *
 * Inputs come from [generate], which knows the format, and from changes to the [seeds] and to
 * earlier inputs that made the parser do something new. "New" is what [target] returns and where an
 * exception came from. After the changes, [repair] can correct lengths and checksums, so that the
 * change is not refused at the first check.
 *
 * A normal test run takes [DEFAULT_RUNS] inputs from a fixed seed. `ORB_FUZZ_SECONDS` runs for that
 * time instead and `ORB_FUZZ_SEED` sets the seed. `tools/fuzz.sh` sets both. The report of a finding
 * has the input as hex, so that it can go into a test of its own.
 */
class Fuzzer(
    private val name: String,
    private val seeds: List<ByteArray>,
    private val generate: (Random) -> ByteArray? = { null },
    private val repair: (ByteArray, Random) -> ByteArray = { bytes, _ -> bytes },
    private val maxSize: Int = 70_000,
    private val runs: Int = DEFAULT_RUNS,
    private val allocationLimit: (Int) -> Long = { size -> (32L shl 20) + 256L * size },
    private val refusal: (Throwable) -> Boolean,
    private val target: (ByteArray) -> Any?,
) {
    private class Finding(val what: String, val input: ByteArray, val problem: Throwable?)

    private class Outcome(val signature: String, val finding: String?, val problem: Throwable?)

    private val findings = LinkedHashMap<String, Finding>()
    private var inputs = 0L

    // What the watchdog looks at.
    @Volatile private var startedAt = 0L
    @Volatile private var current = ByteArray(0)

    fun run() {
        val seconds = System.getenv("ORB_FUZZ_SECONDS")?.toLongOrNull()
        val seed = System.getenv("ORB_FUZZ_SEED")?.toLongOrNull() ?: 15L
        val failure = AtomicReference<Throwable>()
        val started = System.nanoTime()
        // The stack of a thread that Android starts is about this large.
        val worker = Thread(null, {
            try {
                loop(Random(seed), seconds?.let { started + it * 1_000_000_000L })
            } catch (e: Throwable) {
                failure.set(e)
            }
        }, "fuzz-$name", 1L shl 20)
        worker.isDaemon = true
        worker.start()
        while (worker.isAlive) {
            worker.join(200)
            val since = startedAt
            if (since != 0L && System.nanoTime() - since > HANG_SECONDS * 1_000_000_000L && worker.isAlive) {
                val stack = worker.stackTrace.joinToString("\n    at ")
                throw AssertionError("$name: an input takes longer than $HANG_SECONDS s (seed $seed)\ninput: ${hex(current)}\n    at $stack")
            }
        }
        failure.get()?.let { throw it }
        val took = (System.nanoTime() - started) / 1_000_000_000L
        val summary = "$name: $inputs inputs in $took s, seed $seed, ${findings.size} finding(s)"
        println(summary)
        System.getenv("ORB_FUZZ_REPORTS")?.let { File(it).mkdirs(); File(it, "$name.txt").writeText("$took $inputs $seed ${findings.size}\n") }
        if (findings.isNotEmpty()) {
            val first = findings.values.first().problem
            throw AssertionError(
                summary + findings.values.joinToString("") { "\n\n${it.what}\ninput: ${hex(it.input)}" + stackOf(it.problem) },
                first,
            )
        }
    }

    private fun loop(random: Random, deadline: Long?) {
        val corpus = seeds.toMutableList()
        val seen = HashSet<String>()
        for (seed in seeds) check(seed, seen, corpus)
        while (if (deadline == null) inputs < runs else System.nanoTime() < deadline) {
            val made = if (corpus.isEmpty() || random.nextInt(2) == 0) generate(random) else null
            var input = made ?: if (corpus.isEmpty()) random.nextBytes(random.nextInt(64)) else corpus.random(random)
            if (made == null || random.nextInt(3) == 0) {
                input = mutate(input, random, corpus)
                if (random.nextInt(4) != 0) input = repair(input, random)
            }
            if (input.size > maxSize) input = input.copyOf(maxSize)
            check(input, seen, corpus)
        }
    }

    private fun check(input: ByteArray, seen: MutableSet<String>, corpus: MutableList<ByteArray>) {
        inputs++
        val outcome = execute(input)
        if (outcome.finding != null) {
            // The rest of a run goes on, to report other findings too.
            if (outcome.signature !in findings && findings.size < MAX_FINDINGS) {
                findings[outcome.signature] = Finding(outcome.finding, shorten(input, outcome.signature), outcome.problem)
            }
        } else if (seen.size < MAX_CORPUS && seen.add(outcome.signature) && input.size <= MAX_CORPUS_INPUT) {
            corpus.add(input)
        }
    }

    private fun execute(input: ByteArray): Outcome {
        current = input
        val before = allocatedBytes()
        startedAt = System.nanoTime()
        var problem: Throwable? = null
        val result = try {
            target(input)
        } catch (e: Throwable) {
            problem = e
            null
        }
        val took = System.nanoTime() - startedAt
        startedAt = 0L
        val allocated = allocatedBytes() - before
        val signature = problem?.let(::origin) ?: "returned $result"
        return when {
            problem != null && (problem is Error || !refusal(problem)) -> Outcome(signature, "$name: not a clean refusal: ${short(problem)}", problem)
            allocated > allocationLimit(input.size) ->
                Outcome("allocates", "$name: ${input.size} bytes of input make the parser allocate $allocated bytes", problem)
            took > SLOW_SECONDS * 1_000_000_000L -> Outcome("slow", "$name: an input takes ${took / 1_000_000} ms", problem)
            else -> Outcome(signature, null, problem)
        }
    }

    /** A shorter input with the same finding, as far as cutting pieces out gets in a short time. */
    private fun shorten(input: ByteArray, signature: String): ByteArray {
        if (signature == "slow") return input
        var best = input
        val until = System.nanoTime() + 2_000_000_000L
        var piece = best.size / 2
        while (piece >= 1) {
            var at = 0
            while (at + piece <= best.size) {
                if (System.nanoTime() > until) return best
                val shorter = best.copyOfRange(0, at) + best.copyOfRange(at + piece, best.size)
                if (execute(shorter).let { it.finding != null && it.signature == signature }) best = shorter else at += piece
            }
            piece /= 2
        }
        return best
    }

    private fun short(e: Throwable) = "${e.javaClass.name}: ${e.message?.take(300)}"

    private fun stackOf(e: Throwable?) =
        e?.let { generateSequence(it) { cause -> cause.cause }.take(6).joinToString("") { cause ->
            "\n${short(cause)}\n    at " + cause.stackTrace.take(12).joinToString("\n    at ")
        } }.orEmpty()

    private fun hex(bytes: ByteArray): String =
        bytes.take(MAX_SHOWN).joinToString("") { "%02x".format(it) } + if (bytes.size > MAX_SHOWN) " (first $MAX_SHOWN of ${bytes.size} bytes)" else ""

    companion object {
        const val DEFAULT_RUNS = 3_000
        private const val HANG_SECONDS = 30L
        private const val SLOW_SECONDS = 10L
        private const val MAX_FINDINGS = 20
        private const val MAX_CORPUS = 4_000
        private const val MAX_CORPUS_INPUT = 20_000
        private const val MAX_SHOWN = 4_096

        /** The class of an exception and of its causes, each with the place of ours it came from. */
        fun origin(e: Throwable): String = generateSequence(e) { it.cause }.take(6).joinToString(" < ") { cause ->
            val frames = cause.stackTrace
            val ours = frames.firstOrNull { ("rebble" in it.className || "coredevices" in it.className) && ".fuzz." !in it.className }
            "${cause.javaClass.name}@${ours?.let { "${it.className}:${it.lineNumber}" }}"
        }

        // The compile classpath of a host test is Android's, which has no java.lang.management.
        private val threads = Class.forName("java.lang.management.ManagementFactory").getMethod("getThreadMXBean").invoke(null)
        private val allocated = Class.forName("com.sun.management.ThreadMXBean").getMethod("getTotalThreadAllocatedBytes")

        /** By all threads, because some parsers run on another one. Only the test itself runs besides them. */
        private fun allocatedBytes(): Long = allocated.invoke(threads) as Long

        private val INTERESTING = longArrayOf(
            0, 1, 2, 3, 4, 7, 8, 15, 16, 17, 31, 32, 64, 127, 128, 255, 256, 257, 1000, 1024, 4095, 4096, 32767, 32768,
            65535, 65536, 0x7FFFFFFE, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFE, 0xFFFFFFFF,
        )

        fun interesting(random: Random): Long = INTERESTING.random(random)

        /** One to eight small changes that know nothing about the format. */
        fun mutate(input: ByteArray, random: Random, corpus: List<ByteArray>): ByteArray {
            var bytes = input.copyOf()
            repeat(1 shl random.nextInt(4)) {
                if (bytes.isEmpty()) {
                    bytes = random.nextBytes(1 + random.nextInt(8))
                    return@repeat
                }
                val at = random.nextInt(bytes.size)
                when (random.nextInt(10)) {
                    0 -> bytes[at] = (bytes[at].toInt() xor (1 shl random.nextInt(8))).toByte()
                    1 -> bytes[at] = random.nextInt().toByte()
                    2 -> bytes[at] = interesting(random).toByte()
                    3 -> number(bytes, at, 2, random)
                    4 -> number(bytes, at, 4, random)
                    5 -> bytes = bytes.copyOf(at)
                    6 -> { // cut a piece out
                        val end = minOf(bytes.size, at + 1 + random.nextInt(minOf(bytes.size, 64)))
                        bytes = bytes.copyOfRange(0, at) + bytes.copyOfRange(end, bytes.size)
                    }
                    7 -> { // repeat a piece
                        val piece = bytes.copyOfRange(at, minOf(bytes.size, at + 1 + random.nextInt(64)))
                        var more = piece
                        repeat(random.nextInt(4)) { more += piece }
                        bytes = bytes.copyOfRange(0, at) + more + bytes.copyOfRange(at, bytes.size)
                    }
                    8 -> bytes = bytes.copyOfRange(0, at) + random.nextBytes(1 + random.nextInt(16)) + bytes.copyOfRange(at, bytes.size)
                    else -> if (corpus.isNotEmpty()) { // the end of another input
                        val other = corpus.random(random)
                        if (other.isNotEmpty()) bytes = bytes.copyOfRange(0, at) + other.copyOfRange(random.nextInt(other.size), other.size)
                    }
                }
            }
            return bytes
        }

        private fun number(bytes: ByteArray, at: Int, size: Int, random: Random) {
            if (at + size > bytes.size) return
            val value = if (random.nextInt(4) == 0) (bytes.size + random.nextInt(-8, 9)).toLong() else interesting(random)
            val little = random.nextBoolean()
            for (i in 0 until size) bytes[at + i] = (value shr (8 * if (little) i else size - 1 - i)).toByte()
        }
    }
}
