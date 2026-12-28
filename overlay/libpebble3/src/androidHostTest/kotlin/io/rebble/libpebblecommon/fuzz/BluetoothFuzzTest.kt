package io.rebble.libpebblecommon.fuzz

import io.ktor.utils.io.ByteChannel
import io.ktor.utils.io.InternalAPI
import io.rebble.libpebblecommon.BleConfig
import io.rebble.libpebblecommon.asFlow
import io.rebble.libpebblecommon.connection.ConnectionException
import io.rebble.libpebblecommon.connection.PebbleProtocolStreams
import io.rebble.libpebblecommon.connection.bt.ble.BlePlatformConfig
import io.rebble.libpebblecommon.connection.bt.ble.pebble.ConnectivityStatus
import io.rebble.libpebblecommon.connection.bt.ble.pebble.PebbleLeScanRecord.Companion.decodePebbleScanRecord
import io.rebble.libpebblecommon.connection.bt.ble.ppog.PPoG
import io.rebble.libpebblecommon.connection.bt.ble.ppog.PPoGPacketSender
import io.rebble.libpebblecommon.connection.bt.ble.ppog.PPoGStream
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestCoroutineScheduler
import kotlinx.io.readByteArray
import java.io.ByteArrayOutputStream
import kotlin.random.Random
import kotlin.test.Test

/** What arrives over Bluetooth before it is a packet of the watch. */
class BluetoothFuzzTest {
    /** Any device nearby can send an advertisement with this in it. */
    @Test fun advertisements() = quietly {
        Fuzzer(
            name = "advertisements",
            seeds = listOf("00".hexToByteArray() + "C11100000000".encodeToByteArray(), "00".hexToByteArray() + "C11100000000".encodeToByteArray() + byteArrayOf(1, 2, 4, 9, 9, 1)),
            generate = { it.nextBytes(it.nextInt(32)) },
            refusal = { it is ConnectionException },
        ) { bytes ->
            // Neither of these is in a packet, and the two are as short as each other.
            if (bytes.size % 2 == 0) runCatching { ConnectivityStatus(bytes) }.onFailure { if (it !is ConnectionException) throw it }
            val record = bytes.decodePebbleScanRecord()
            "${record != null} ${record?.extendedInfo != null}"
        }.run()
    }

    /**
     * The Bluetooth packets of one connection, each after a byte with its length. A malformed one
     * is ignored, so what arrives has to be what a second, much simpler reader finds in them. When
     * the two sides agree on a connection, the app must also be able to send.
     */
    @Test fun reassembly() = quietly {
        Fuzzer(
            name = "reassembly",
            seeds = List(20) { session(Random(it)) },
            generate = ::session,
            maxSize = 8_000,
            refusal = { false },
        ) { bytes -> connection(bytes) }.run()
    }

    @OptIn(ExperimentalCoroutinesApi::class, InternalAPI::class)
    private fun connection(input: ByteArray): Any? {
        val reversed = input.firstOrNull()?.let { it.toInt() and 1 == 1 } ?: false
        val packets = ArrayList<ByteArray>()
        var at = 1
        while (at < input.size) {
            val end = minOf(at + 1 + (input[at].toInt() and 0xFF), input.size)
            packets += input.copyOfRange(at + 1, end)
            at = end
        }
        val scheduler = TestCoroutineScheduler()
        val problems = ArrayList<Throwable>()
        val scope = ConnectionCoroutineScope(SupervisorJob() + StandardTestDispatcher(scheduler) + CoroutineExceptionHandler { _, e -> problems += e })
        val stream = PPoGStream()
        val streams = PebbleProtocolStreams(inboundPPBytes = ByteChannel(autoFlush = false))
        val sent = ArrayList<ByteArray>()
        val sender = object : PPoGPacketSender {
            override suspend fun sendPacket(packet: ByteArray): Boolean = sent.add(packet)
            override fun wasRestoredWithSubscribedCentral() = false
        }
        PPoG(streams, stream, sender, BleConfig().asFlow(), BlePlatformConfig(initialMtu = 23, desiredTxWindow = 20, desiredRxWindow = 19), scope).run(reversed)
        scope.launch { packets.forEach { stream.inboundPPoGBytesChannel.send(it) } }
        scheduler.advanceTimeBy(1_000)
        streams.outboundPPBytes.trySend(ByteArray(40) { 1 })
        scheduler.advanceUntilIdle()
        scope.cancel()
        scheduler.advanceUntilIdle()

        // It gives up when nothing arrives in time, when the watch starts over, and when the watch
        // stops confirming.
        problems.firstOrNull { it !is ConnectionException && !(it is IllegalStateException && (it.message in ENDS)) }?.let { throw it }
        val expected = expected(packets, reversed)
        val arrived = streams.inboundPPBytes.let { channel -> runCatching { channel.readBuffer.readByteArray() }.getOrDefault(ByteArray(0)) }
        check(arrived.contentEquals(expected.bytes.toByteArray())) { "${arrived.size} bytes arrived and not ${expected.bytes.size()}" }
        if (expected.open) check(sent.any { it[0].toInt() and 7 == 0 }) { "the connection is open, but nothing can be sent" }
        return "${expected.connected} ${expected.open} ${problems.firstOrNull()?.message} ${expected.bytes.size().countLeadingZeroBits()} ${packets.size.coerceAtMost(12)}"
    }

    private class Expected(val connected: Boolean, val open: Boolean, val bytes: ByteArrayOutputStream)

    private fun expected(packets: List<ByteArray>, reversed: Boolean): Expected {
        val bytes = ByteArrayOutputStream()
        var asked = false
        var connected = false
        var sequence = 0
        for (packet in packets) {
            if (packet.isEmpty()) continue
            when (packet[0].toInt() and 7) {
                0 -> if (connected && (packet[0].toInt() and 0xFF) shr 3 == sequence) {
                    bytes.write(packet, 1, packet.size - 1)
                    sequence = (sequence + 1) % 32
                }
                2 -> if (packet.size > 1 && packet[1] in 0..1) {
                    if (connected) return Expected(true, false, bytes)
                    asked = true
                }
                3 -> {
                    if (packet.size >= 3 && (packet[1].toInt() == 0 || packet[2].toInt() == 0)) continue
                    if (connected) return Expected(true, false, bytes)
                    if (asked || reversed) connected = true
                }
            }
        }
        return Expected(connected, connected, bytes)
    }

    private fun session(random: Random): ByteArray {
        val out = ByteArrayOutputStream()
        fun packet(vararg bytes: Byte) { out.write(bytes.size); out.write(bytes) }
        fun header(type: Int, sequence: Int) = ((sequence shl 3) or type).toByte()
        out.write(random.nextInt(2))
        if (random.nextInt(10) != 0) packet(header(2, 0), random.nextInt(if (random.nextInt(5) == 0) 4 else 2).toByte())
        when (random.nextInt(10)) {
            0 -> Unit
            1 -> packet(header(3, 0))
            2 -> packet(header(3, 0), random.nextInt().toByte(), random.nextInt().toByte())
            else -> packet(header(3, 0), 25, 25)
        }
        repeat(random.nextInt(50)) { i ->
            when (random.nextInt(12)) {
                0 -> packet(header(random.nextInt(8), random.nextInt(32)), *random.nextBytes(random.nextInt(4)))
                1 -> packet(header(1, i % 32))
                else -> packet(header(0, i % 32), *random.nextBytes(random.nextInt(20)))
            }
        }
        return out.toByteArray()
    }

    private companion object {
        val ENDS = setOf("We don't handle resetting PPoG - disconnect and reconnect", "Exceeded max retries")
    }
}
