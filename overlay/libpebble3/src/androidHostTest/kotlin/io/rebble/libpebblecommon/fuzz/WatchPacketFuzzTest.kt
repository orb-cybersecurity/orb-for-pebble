package io.rebble.libpebblecommon.fuzz

import io.ktor.utils.io.ByteChannel
import io.ktor.utils.io.close
import io.ktor.utils.io.writeByteArray
import io.rebble.libpebblecommon.LibPebbleConfig
import io.rebble.libpebblecommon.WatchConfigFlow
import io.rebble.libpebblecommon.connection.Negotiator
import io.rebble.libpebblecommon.connection.PebbleProtocolRunner
import io.rebble.libpebblecommon.connection.PebbleProtocolStreams
import io.rebble.libpebblecommon.connection.PebbleSocketIdentifier
import io.rebble.libpebblecommon.connection.PhoneCapabilities
import io.rebble.libpebblecommon.connection.PlatformFlags
import io.rebble.libpebblecommon.connection.RealPebbleProtocolHandler
import io.rebble.libpebblecommon.connection.endpointmanager.toWatchLanguagePacks
import io.rebble.libpebblecommon.database.dao.HealthDao
import io.rebble.libpebblecommon.database.entity.HealthStatDao
import io.rebble.libpebblecommon.datalogging.Datalogging
import io.rebble.libpebblecommon.datalogging.HealthDataProcessor
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import io.rebble.libpebblecommon.di.LibPebbleCoroutineScope
import io.rebble.libpebblecommon.exceptions.PacketDecodeException
import io.rebble.libpebblecommon.imaging.ImagingService
import io.rebble.libpebblecommon.packets.Imaging
import io.rebble.libpebblecommon.packets.SystemMessage
import io.rebble.libpebblecommon.protocolhelpers.PebblePacket
import io.rebble.libpebblecommon.services.AppFetchService
import io.rebble.libpebblecommon.services.AudioStreamService
import io.rebble.libpebblecommon.services.DataLoggingService
import io.rebble.libpebblecommon.services.MusicService
import io.rebble.libpebblecommon.services.PhoneControlService
import io.rebble.libpebblecommon.services.PutBytesService
import io.rebble.libpebblecommon.services.SystemService
import io.rebble.libpebblecommon.services.VoiceService
import io.rebble.libpebblecommon.services.app.AppRunStateService
import io.rebble.libpebblecommon.services.appmessage.AppMessageService
import io.rebble.libpebblecommon.services.blobdb.BlobDBService
import io.rebble.libpebblecommon.services.blobdb.TimelineService
import io.rebble.libpebblecommon.voice.VoiceLimits
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import java.util.concurrent.atomic.AtomicReference
import kotlin.random.Random
import kotlin.test.Test

/** What a watch, or something that poses as one, can send on an open connection. */
class WatchPacketFuzzTest {
    /** One packet: it is decoded or refused with [PacketDecodeException]. */
    @Test fun packets() = quietly {
        Fuzzer(
            name = "packets",
            seeds = PacketSamples.kinds.map { PacketSamples.packet(Random(1), it) },
            generate = { PacketSamples.packet(it) },
            repair = { bytes, _ -> PacketSamples.withLength(bytes) },
            refusal = { it is PacketDecodeException },
        ) { bytes ->
            val packet = PebblePacket.deserialize(bytes.asUByteArray())
            packet.toString()
            (packet as? SystemMessage.LanguagePacksResponse)?.toWatchLanguagePacks()
            // Which fields are there and how large they are, roughly.
            packet::class.simpleName + packet.m.getStruct().joinToString("") { (32 - it.size.countLeadingZeroBits()).toString() }
        }.run()
    }

    /**
     * The bytes of a connection. A packet that is refused must not take the ones after it with it,
     * and the end of the stream must end the reader.
     */
    @Test fun stream() = quietly {
        Fuzzer(
            name = "stream",
            seeds = listOf(stream(Random(1))),
            generate = ::stream,
            refusal = { false },
        ) { bytes ->
            val streams = PebbleProtocolStreams(inboundPPBytes = filled(bytes), inboundMessagesFlow = MutableSharedFlow(replay = bytes.size + 1))
            runBlocking(Dispatchers.Unconfined) { PebbleProtocolRunner(streams, PebbleSocketIdentifier("fuzz")).run() }
            val seen = streams.inboundMessagesFlow.replayCache
            val expected = split(bytes).count { runCatching { PebblePacket.deserialize(it.asUByteArray()) }.isSuccess }
            check(seen.size == expected) { "${seen.size} packets arrived and not $expected" }
            expected.coerceAtMost(8)
        }.run()
    }

    /** The same bytes with the app's services behind them. Nothing may end the connection. */
    @Test fun services() = quietly {
        Fuzzer(
            name = "services",
            seeds = PacketSamples.kinds.map { PacketSamples.packet(Random(2), it) },
            generate = ::stream,
            repair = { bytes, _ -> PacketSamples.withLength(bytes) },
            maxSize = 20_000,
            refusal = { false },
        ) { bytes ->
            val problem = AtomicReference<Throwable>()
            val scope = ConnectionCoroutineScope(SupervisorJob() + Dispatchers.Unconfined + CoroutineExceptionHandler { _, e -> problem.compareAndSet(null, e) })
            val streams = PebbleProtocolStreams(inboundPPBytes = filled(bytes))
            try {
                connect(streams, scope)
                runBlocking(Dispatchers.Unconfined) { PebbleProtocolRunner(streams, PebbleSocketIdentifier("fuzz")).run() }
            } finally {
                scope.cancel()
            }
            problem.get()?.let { throw it }
        }.run()
    }

    private fun stream(random: Random): ByteArray {
        var bytes = ByteArray(0)
        repeat(1 + random.nextInt(4)) {
            var packet = PacketSamples.packet(random)
            if (random.nextInt(4) == 0) packet = PacketSamples.withLength(Fuzzer.mutate(packet, random, emptyList()))
            bytes += packet
        }
        return if (random.nextInt(8) == 0) bytes.copyOf(random.nextInt(bytes.size + 1)) else bytes
    }

    private fun split(bytes: ByteArray): List<ByteArray> {
        val packets = ArrayList<ByteArray>()
        var at = 0
        while (at + 2 <= bytes.size) {
            val end = at + 4 + ((bytes[at].toInt() and 0xFF) shl 8 or (bytes[at + 1].toInt() and 0xFF))
            if (end > bytes.size) break
            packets += bytes.copyOfRange(at, end)
            at = end
        }
        return packets
    }

    private fun filled(bytes: ByteArray) = ByteChannel(autoFlush = false).also { channel ->
        // The channel takes this much without a reader only on another coroutine.
        kotlinx.coroutines.CoroutineScope(Dispatchers.Unconfined).launch {
            channel.writeByteArray(bytes)
            channel.flush()
            channel.close()
        }
    }

    private fun connect(streams: PebbleProtocolStreams, scope: ConnectionCoroutineScope) {
        val config = MutableStateFlow(LibPebbleConfig())
        val handler = RealPebbleProtocolHandler(streams, scope, PebbleSocketIdentifier("fuzz"))
        scope.launch { for (sent in streams.outboundPPBytes) sent.size }
        val system = SystemService(handler, scope, PhoneCapabilities(emptySet()), PlatformFlags(0u), WatchConfigFlow(config)).apply { init() }
        val running = AppRunStateService(handler, scope).apply { init() }
        val health = HealthDataProcessor(LibPebbleCoroutineScope(scope.coroutineContext), empty<HealthDao>(), empty<HealthStatDao>())
        val datalogging = Datalogging(health)
        datalogging.thirdPartyEvents.launchIn(scope)
        val logging = DataLoggingService(handler, scope, datalogging).apply { initialInit() }
        BlobDBService(handler, scope).apply { init() }.also {
            it.writes.onEach(BlobRecords::read).launchIn(scope)
            it.syncCompletes.launchIn(scope)
        }
        scope.launch { Negotiator().negotiate(system, running, awaitAppVersionRequest = false)?.let { info -> logging.realInit(info) } }
        PutBytesService(handler, scope).init()
        AppFetchService(handler, scope).init()
        AppMessageService(handler, scope).init()
        ImagingService(handler, scope).apply {
            registerHandler(Imaging.ImageType.AlbumArt) { null }
            init()
        }
        val timeline = TimelineService(handler)
        timeline.actionInvocations.onEach { it.attributes.toString() }.launchIn(scope)
        timeline.displayedItems.launchIn(scope)
        MusicService(handler).run { musicActions.launchIn(scope); updateRequestTrigger.launchIn(scope) }
        PhoneControlService(handler).callActions.launchIn(scope)
        val audio = AudioStreamService(handler)
        VoiceService(handler).sessionSetupRequests.onEach { it.toString() }.launchIn(scope)
        VoiceLimits.recording(audio.dataFlowForSession(1u).map { it.frames.firstOrNull()?.data?.get() ?: ubyteArrayOf() }).catch { if (it !is IllegalStateException) throw it }.launchIn(scope)
    }
}
