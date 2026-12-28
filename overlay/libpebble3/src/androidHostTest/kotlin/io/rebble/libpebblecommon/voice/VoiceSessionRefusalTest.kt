package io.rebble.libpebblecommon.voice

import coredevices.speex.SpeexDecodeResult
import io.rebble.libpebblecommon.PacketPriority
import io.rebble.libpebblecommon.connection.CompanionApp
import io.rebble.libpebblecommon.connection.PebbleProtocolHandler
import io.rebble.libpebblecommon.connection.endpointmanager.CompanionAppLifecycleManager
import io.rebble.libpebblecommon.connection.endpointmanager.audio.AudioStreamTarget
import io.rebble.libpebblecommon.connection.endpointmanager.audio.VoiceSessionManager
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import io.rebble.libpebblecommon.packets.AudioStream
import io.rebble.libpebblecommon.packets.AudioStreamSetupResult
import io.rebble.libpebblecommon.packets.DictationResult
import io.rebble.libpebblecommon.packets.Result
import io.rebble.libpebblecommon.packets.SessionSetupCommand
import io.rebble.libpebblecommon.packets.SessionSetupResult
import io.rebble.libpebblecommon.packets.SessionType
import io.rebble.libpebblecommon.permissions.APP
import io.rebble.libpebblecommon.permissions.FakePermissionDao
import io.rebble.libpebblecommon.permissions.permissions
import io.rebble.libpebblecommon.protocolhelpers.PebblePacket
import io.rebble.libpebblecommon.services.AudioStreamService
import io.rebble.libpebblecommon.services.VoiceService
import io.rebble.libpebblecommon.services.appmessage.AppMessageData
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.time.Duration.Companion.seconds
import kotlin.uuid.Uuid

/**
 * Whole voice sessions, from the packets a watch sends to the answers it gets. A bad size must
 * end in an answer that names a failure. The connection must stay up, and the session after it
 * must work.
 */
@OptIn(ExperimentalUnsignedTypes::class)
class VoiceSessionRefusalTest {
    private class Watch : PebbleProtocolHandler {
        override val inboundMessages = MutableSharedFlow<PebblePacket>()
        override val rawInboundMessages = emptyFlow<ByteArray>()
        private val answers = Channel<PebblePacket>(Channel.UNLIMITED)

        override suspend fun send(message: PebblePacket, priority: PacketPriority) = answers.send(message)
        override suspend fun send(message: ByteArray, priority: PacketPriority) = error("not expected")

        /** Sends [packet] once [listeners] read the connection: the service, then also a session. */
        suspend fun sends(packet: PebblePacket, listeners: Int = 1) = withTimeout(10.seconds) {
            inboundMessages.subscriptionCount.first { it >= listeners }
            inboundMessages.emit(packet)
        }

        suspend fun answer(): PebblePacket = withTimeout(10.seconds) { answers.receive() }
    }

    /** Keeps the frames it gets and returns silence for each. */
    private class Codec : SpeexFrameCodec {
        val frames = CopyOnWriteArrayList<List<Byte>>()
        override fun decodeFrame(encodedFrame: ByteArray, decodedFrame: ByteArray): SpeexDecodeResult {
            frames += encodedFrame.toList()
            return SpeexDecodeResult.Success
        }
        override fun close() = Unit
    }

    private class Decoder(private val codec: Codec) : AudioFrameDecoder {
        override fun open(encoderInfo: VoiceEncoderInfo) = openSpeexDecoder(encoderInfo) { codec }
    }

    private class Recognizer(private val read: suspend (VoiceEncoderInfo, Flow<UByteArray>) -> Unit) : TranscriptionProvider {
        val sessions = AtomicInteger()
        override suspend fun canServeSession() = true
        override suspend fun transcribe(
            encoderInfo: VoiceEncoderInfo,
            audioFrames: Flow<UByteArray>,
            isNotificationReply: Boolean,
        ): TranscriptionResult {
            sessions.incrementAndGet()
            read(encoderInfo, audioFrames)
            return TranscriptionResult.Success(emptyList())
        }
    }

    private class Companion : CompanionApp, AudioStreamTarget {
        override val uuid: Uuid = APP
        val streams = AtomicInteger()
        val pcm = Channel<List<ByteArray>>(Channel.UNLIMITED)
        override suspend fun start(incomingAppMessages: Flow<AppMessageData>) = Unit
        override suspend fun stop() = Unit
        override suspend fun streamAudio(sampleRate: Int, pcm: Flow<ByteArray>, onReady: suspend () -> Unit): Boolean {
            streams.incrementAndGet()
            onReady()
            this.pcm.send(pcm.toList())
            return true
        }
    }

    /** Only the list of running companion apps is read. */
    private fun lifecycle(companion: CompanionApp?): CompanionAppLifecycleManager {
        val unsafe = sun.misc.Unsafe::class.java.getDeclaredField("theUnsafe").apply { isAccessible = true }
            .get(null) as sun.misc.Unsafe
        val manager = unsafe.allocateInstance(CompanionAppLifecycleManager::class.java) as CompanionAppLifecycleManager
        CompanionAppLifecycleManager::class.java.getDeclaredField("runningApps").apply {
            isAccessible = true
            set(manager, MutableStateFlow(listOfNotNull(companion)))
        }
        return manager
    }

    private fun session(
        recognizer: TranscriptionProvider,
        codec: Codec = Codec(),
        companion: CompanionApp? = null,
        test: suspend (Watch) -> Unit,
    ) = runBlocking {
        val failures = CopyOnWriteArrayList<Throwable>()
        val scope = ConnectionCoroutineScope(
            SupervisorJob() + Dispatchers.Default + CoroutineExceptionHandler { _, e -> failures += e }
        )
        val watch = Watch()
        try {
            VoiceSessionManager(
                VoiceService(watch), AudioStreamService(watch), scope, recognizer, lifecycle(companion),
                Decoder(codec), permissions(FakePermissionDao()),
            ).init()
            test(watch)
        } finally {
            scope.cancel()
        }
        assertEquals(emptyList(), failures)
    }

    private fun le16(value: Int) = ubyteArrayOf(value.toUByte(), (value shr 8).toUByte())

    private fun le32(value: Long) = le16(value.toInt()) + le16((value shr 16).toInt())

    private fun attribute(id: Int, content: UByteArray) = ubyteArrayOf(id.toUByte()) + le16(content.size) + content

    private fun settings(sampleRate: Long = 16_000, bitRate: Int = 9_800, bitstreamVersion: Int = 4, frameSize: Int = 320) =
        "1.2.1".encodeToByteArray().asUByteArray().copyOf(20) + le32(sampleRate) + le16(bitRate) +
            ubyteArrayOf(bitstreamVersion.toUByte()) + le16(frameSize)

    private fun request(type: SessionType, id: Int, settings: UByteArray, uuid: UByteArray? = null): SessionSetupCommand {
        val attributes = listOfNotNull(attribute(0x01, settings), uuid?.let { attribute(0x03, it) })
        val content = ubyteArrayOf(0x01u) + le32(0) + ubyteArrayOf(type.value) + le16(id) +
            ubyteArrayOf(attributes.size.toUByte()) + attributes.reduce { all, next -> all + next }
        return SessionSetupCommand().also { PebblePacket.deserialize(content, it) }
    }

    private fun audio(id: Int, frame: UByteArray) = AudioStream.DataTransfer().also {
        PebblePacket.deserialize(ubyteArrayOf(0x02u) + le16(id) + ubyteArrayOf(1u) + frame, it)
    }

    private fun stop(id: Int) = AudioStream.StopTransfer(id.toUShort())

    private val app = APP.toByteArray().asUByteArray()

    private val refused = listOf(
        settings(frameSize = 0),
        settings(frameSize = 160),
        settings(frameSize = 65_535),
        settings(sampleRate = 0),
        settings(sampleRate = 0xffff_ffff),
        settings(bitRate = 0),
        settings(bitstreamVersion = 0),
        settings().copyOf(28),
        ubyteArrayOf(),
    )

    private val badFrames = listOf(
        ubyteArrayOf(),
        ubyteArrayOf(0u),
        ubyteArrayOf(4u, 1u, 2u, 3u),
        ubyteArrayOf(255u) + UByteArray(32),
    )

    @Test
    fun aDictationWithRefusedSettingsIsAnsweredAndTheNextOneWorks() {
        val codec = Codec()
        val recognizer = Recognizer { info, frames -> Decoder(codec).decodeAll(info, frames) }
        session(recognizer) { watch ->
            val requests = refused.map { it to null } + (0 until app.size).map { settings() to app.copyOf(it) }
            for ((id, request) in requests.withIndex()) {
                watch.sends(request(SessionType.Dictation, id, request.first, request.second))
                val answer = assertIs<SessionSetupResult>(watch.answer(), "request $id")
                assertEquals(SessionType.Dictation.value, answer.sessionType.get(), "request $id")
                assertEquals(Result.FailInvalidMessage.value, answer.result.get(), "request $id")
            }
            assertEquals(0, recognizer.sessions.get())

            watch.sends(request(SessionType.Dictation, 500, settings(), app))
            assertEquals(Result.Success.value, assertIs<SessionSetupResult>(watch.answer()).result.get())
            watch.sends(audio(500, ubyteArrayOf(2u, 7u, 8u)), listeners = 2)
            watch.sends(stop(500), listeners = 2)
            assertEquals(Result.Success.value, assertIs<DictationResult>(watch.answer()).result.get())
            assertEquals(listOf(listOf<Byte>(7, 8)), codec.frames)
        }
    }

    /** One recognizer decodes on the phone. The other sends the frames on as they are. */
    @Test
    fun aDictationWithABadFrameIsAnsweredForBothRecognizers() {
        val codec = Codec()
        val sentOn = CopyOnWriteArrayList<List<UByte>>()
        val recognizers = listOf(
            Recognizer { info, frames -> Decoder(codec).decodeAll(info, frames) },
            Recognizer { _, frames -> sentOn += frames.toList().map { it.toList() } },
        )
        for (recognizer in recognizers) {
            session(recognizer) { watch ->
                for ((id, frame) in badFrames.withIndex()) {
                    watch.sends(request(SessionType.Dictation, id, settings()))
                    assertEquals(Result.Success.value, assertIs<SessionSetupResult>(watch.answer()).result.get())
                    watch.sends(audio(id, frame), listeners = 2)
                    assertEquals(
                        Result.FailRecognizerError.value,
                        assertIs<DictationResult>(watch.answer()).result.get(),
                        "frame $id",
                    )
                }
                watch.sends(request(SessionType.Dictation, 500, settings()))
                assertEquals(Result.Success.value, assertIs<SessionSetupResult>(watch.answer()).result.get())
                // What follows the stated length is not part of the frame.
                watch.sends(audio(500, ubyteArrayOf(2u, 7u, 8u, 9u)), listeners = 2)
                watch.sends(stop(500), listeners = 2)
                assertEquals(Result.Success.value, assertIs<DictationResult>(watch.answer()).result.get())
            }
        }
        assertEquals(listOf(listOf<Byte>(7, 8)), codec.frames)
        assertEquals(listOf(listOf<UByte>(2u, 7u, 8u)), sentOn)
    }

    @Test
    fun aMicrophoneStreamWithRefusedSettingsIsAnsweredAndTheNextOneWorks() {
        val codec = Codec()
        val companion = Companion()
        session(Recognizer { _, _ -> error("not expected") }, codec, companion) { watch ->
            for ((id, settings) in refused.withIndex()) {
                watch.sends(request(SessionType.AudioStream, id, settings, app))
                val answer = assertIs<AudioStreamSetupResult>(watch.answer(), "request $id")
                assertEquals(Result.FailServiceUnavailable.value, answer.result.get(), "request $id")
                assertEquals(id.toUShort(), answer.sessionId.get())
            }
            assertEquals(0, companion.streams.get())

            watch.sends(request(SessionType.AudioStream, 500, settings(), app))
            assertEquals(Result.Success.value, assertIs<AudioStreamSetupResult>(watch.answer()).result.get())
            for (frame in badFrames) watch.sends(audio(500, frame), listeners = 2)
            watch.sends(audio(500, ubyteArrayOf(2u, 7u, 8u)), listeners = 2)
            watch.sends(stop(500), listeners = 2)
            val pcm = withTimeout(10.seconds) { companion.pcm.receive() }
            assertEquals(listOf(listOf<Byte>(7, 8)), codec.frames)
            assertContentEquals(ByteArray(VoiceLimits.FRAME_BYTES), pcm.single())
        }
    }
}
