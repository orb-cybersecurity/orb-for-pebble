package io.rebble.libpebblecommon.fuzz

import android.content.ContextWrapper
import io.rebble.libpebblecommon.PacketPriority
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.PebbleProtocolHandler
import io.rebble.libpebblecommon.connection.PebbleSocketIdentifier
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import io.rebble.libpebblecommon.packets.GetBytesInboundMessage
import io.rebble.libpebblecommon.packets.GetBytesOutgoingPacket
import io.rebble.libpebblecommon.packets.LogDump
import io.rebble.libpebblecommon.protocolhelpers.PebblePacket
import io.rebble.libpebblecommon.protocolhelpers.ProtocolEndpoint
import io.rebble.libpebblecommon.services.GetBytesService
import io.rebble.libpebblecommon.services.LogDumpService
import io.rebble.libpebblecommon.services.ScreenshotService
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.ExperimentalForInheritanceCoroutinesApi
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.FlowCollector
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestCoroutineScheduler
import java.io.File
import java.io.IOException
import java.nio.file.Files
import kotlin.random.Random
import kotlin.test.AfterTest
import kotlin.test.Test

/** Longer answers of a watch: a picture of its screen, its memory after a crash and its log. */
class TransferFuzzTest {
    private val dir: File = Files.createTempDirectory("fuzz-transfer").toFile()
    private val context = AppContext(object : ContextWrapper(null) {
        override fun getCacheDir() = dir
    })
    private val watch = PebbleSocketIdentifier("fuzz")

    @AfterTest fun cleanUp() { dir.deleteRecursively() }

    /** All packets that are in the input, and then the connection is gone. */
    @OptIn(ExperimentalForInheritanceCoroutinesApi::class)
    private class Answers(private val packets: List<PebblePacket>) : SharedFlow<PebblePacket> {
        override val replayCache = emptyList<PebblePacket>()
        override suspend fun collect(collector: FlowCollector<PebblePacket>): Nothing {
            packets.forEach { collector.emit(it) }
            throw IOException("the connection is gone")
        }
    }

    @Test fun screenshot() = quietly {
        Fuzzer(
            name = "screenshot",
            seeds = List(20) { screen(Random(it)) },
            generate = ::screen,
            repair = { bytes, _ -> frames(bytes) },
            refusal = { false },
        ) { bytes ->
            val handler = object : PebbleProtocolHandler {
                override val inboundMessages = Answers(packets(bytes))
                override val rawInboundMessages = emptyFlow<ByteArray>()
                override suspend fun send(message: PebblePacket, priority: PacketPriority) = Unit
                override suspend fun send(message: ByteArray, priority: PacketPriority) = Unit
            }
            val scope = ConnectionCoroutineScope(SupervisorJob())
            val picture = runBlocking { ScreenshotService(handler, scope).takeScreenshot() }
            scope.cancel()
            picture?.let { "${it.width.countLeadingZeroBits()} ${it.height.countLeadingZeroBits()}" }
        }.run()
    }

    @Test fun coreDump() = quietly {
        Fuzzer(
            name = "core-dump",
            seeds = List(20) { memory(Random(it)) },
            generate = ::memory,
            repair = { bytes, _ -> frames(bytes) },
            refusal = { false },
        ) { bytes ->
            val answers = packets(bytes)
            transfer({ request, watch ->
                if (request is GetBytesOutgoingPacket) for (answer in answers) {
                    when (answer) {
                        is GetBytesInboundMessage.GetBytesImageInfo -> answer.transactionId.set(request.transactionId.get())
                        is GetBytesInboundMessage.GetBytesImageData -> answer.transactionId.set(request.transactionId.get())
                        else -> Unit
                    }
                    watch.emit(answer)
                }
            }) { handler, scope ->
                val file = GetBytesService(handler, scope, context, watch).getCoreDump(unread = false)
                val got = answers.filterIsInstance<GetBytesInboundMessage.GetBytesImageData>().sumOf { it.data.get().size }
                file?.let { File(it.toString()).length().also { size -> check(size <= got) { "$size bytes in the file and $got received" } }.coerceAtMost(64) }
            }
        }.run()
    }

    /** The watch gives this answer to every question, also when it is asked for logs without end. */
    @Test fun logDump() = quietly {
        Fuzzer(
            name = "log-dump",
            seeds = List(20) { log(Random(it)) },
            generate = ::log,
            repair = { bytes, _ -> frames(bytes) },
            maxSize = 4_000,
            allocationLimit = { 512L shl 20 },
            refusal = { false },
        ) { bytes ->
            val answers = packets(bytes)
            transfer({ request, watch -> if (request is LogDump) answers.forEach { watch.emit(it) } }) { handler, _ ->
                val file = LogDumpService(handler, context, watch).apply { init(supportsInfiniteLogDump = bytes.size % 2 == 0) }.gatherLogs()
                val size = file?.let { File(it.toString()).length() }
                check(size == null || size <= 9L shl 20) { "$size bytes of log" }
                size?.countLeadingZeroBits()
            }
        }.run()
    }

    /** Runs [block] with a clock that jumps to the next timeout when nothing else is left to do. */
    @OptIn(ExperimentalCoroutinesApi::class)
    private fun transfer(
        answer: suspend (PebblePacket, MutableSharedFlow<PebblePacket>) -> Unit,
        block: suspend (PebbleProtocolHandler, ConnectionCoroutineScope) -> Any?,
    ): Any? {
        val scheduler = TestCoroutineScheduler()
        var problem: Throwable? = null
        val scope = ConnectionCoroutineScope(SupervisorJob() + StandardTestDispatcher(scheduler) + CoroutineExceptionHandler { _, e -> problem = e })
        val handler = object : PebbleProtocolHandler {
            override val inboundMessages = MutableSharedFlow<PebblePacket>()
            override val rawInboundMessages = emptyFlow<ByteArray>()
            override suspend fun send(message: PebblePacket, priority: PacketPriority) {
                scope.launch { answer(message, inboundMessages) }
            }
            override suspend fun send(message: ByteArray, priority: PacketPriority) = Unit
        }
        val result = CompletableDeferred<Any?>()
        scope.launch { result.complete(block(handler, scope)) }
        scheduler.advanceUntilIdle()
        scope.cancel()
        scheduler.advanceUntilIdle()
        dir.walkBottomUp().filter { it.isFile }.forEach { it.delete() }
        problem?.let { throw it }
        check(result.isCompleted) { "it waits without an end for the watch" }
        @OptIn(ExperimentalCoroutinesApi::class)
        return result.getCompleted()
    }

    private fun packets(bytes: ByteArray): List<PebblePacket> {
        val packets = ArrayList<PebblePacket>()
        var at = 0
        while (at + 4 <= bytes.size) {
            val end = at + 4 + ((bytes[at].toInt() and 0xFF) shl 8 or (bytes[at + 1].toInt() and 0xFF))
            if (end > bytes.size) break
            runCatching { PebblePacket.deserialize(bytes.copyOfRange(at, end).asUByteArray()) }.onSuccess { packets += it }
            at = end
        }
        return packets
    }

    /** One packet of all the bytes, when the first header does not fit them. */
    private fun frames(bytes: ByteArray) = if (packets(bytes).isEmpty()) PacketSamples.withLength(bytes) else bytes

    private fun number(value: Long, size: Int) = ByteArray(size) { (value shr (8 * (size - 1 - it))).toByte() }

    private fun screen(random: Random): ByteArray {
        val color = random.nextInt(2)
        val width = if (random.nextInt(4) == 0) Fuzzer.interesting(random) else random.nextInt(1, 30) * 8L
        val height = if (random.nextInt(4) == 0) Fuzzer.interesting(random) else random.nextLong(1, 240)
        val header = byteArrayOf(if (random.nextInt(10) == 0) 1 else 0) + number(if (random.nextInt(10) == 0) 7 else color + 1L, 4) + number(width, 4) + number(height, 4)
        val size = (width * height * (if (color == 1) 8 else 1) / 8).coerceIn(0, 60_000).toInt() + if (random.nextInt(6) == 0) random.nextInt(-20, 20) else 0
        val data = random.nextBytes(size.coerceAtLeast(0))
        val first = random.nextInt(data.size + 1)
        return PacketSamples.frame(ProtocolEndpoint.SCREENSHOT.value, header + data.copyOf(first)) +
            PacketSamples.frame(ProtocolEndpoint.SCREENSHOT.value, data.copyOfRange(first, data.size))
    }

    private fun memory(random: Random): ByteArray {
        val size = random.nextInt(1, 300)
        val claimed = when (random.nextInt(6)) {
            0 -> Fuzzer.interesting(random)
            1 -> random.nextLong(300)
            else -> size.toLong()
        }
        var bytes = PacketSamples.frame(ProtocolEndpoint.GET_BYTES.value, byteArrayOf(1, 0, if (random.nextInt(10) == 0) 1 else 0) + number(claimed, 4))
        var at = 0
        while (at < size) {
            val piece = random.nextInt(1, 120)
            bytes += PacketSamples.frame(ProtocolEndpoint.GET_BYTES.value, byteArrayOf(2, 0) + number(at.toLong(), 4) + random.nextBytes(piece))
            at += piece
        }
        return bytes
    }

    private fun log(random: Random): ByteArray {
        val kinds = PacketSamples.kinds.filter { it.endpoint == ProtocolEndpoint.LOG_DUMP }
        return (0..random.nextInt(8)).fold(ByteArray(0)) { all, _ -> all + PacketSamples.packet(random, kinds.random(random)) }
    }
}
