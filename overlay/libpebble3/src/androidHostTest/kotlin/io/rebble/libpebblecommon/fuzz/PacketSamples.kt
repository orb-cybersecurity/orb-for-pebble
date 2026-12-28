package io.rebble.libpebblecommon.fuzz

import co.touchlab.kermit.LogWriter
import co.touchlab.kermit.Logger
import co.touchlab.kermit.Severity
import io.rebble.libpebblecommon.SystemAppIDs.SYSTEM_APP_UUID
import io.rebble.libpebblecommon.packets.blobdb.TimelineItem
import io.rebble.libpebblecommon.protocolhelpers.PacketRegistry
import io.rebble.libpebblecommon.protocolhelpers.PebblePacket
import io.rebble.libpebblecommon.protocolhelpers.ProtocolEndpoint
import io.rebble.libpebblecommon.structmapper.Mappable
import io.rebble.libpebblecommon.structmapper.NumberStructElement
import io.rebble.libpebblecommon.structmapper.SBytes
import io.rebble.libpebblecommon.structmapper.SFixedList
import io.rebble.libpebblecommon.structmapper.SFixedString
import io.rebble.libpebblecommon.structmapper.SLongString
import io.rebble.libpebblecommon.structmapper.SOptional
import io.rebble.libpebblecommon.structmapper.SString
import io.rebble.libpebblecommon.structmapper.SUUID
import io.rebble.libpebblecommon.structmapper.SUnboundBytes
import io.rebble.libpebblecommon.structmapper.StructElement
import io.rebble.libpebblecommon.structmapper.StructMappable
import io.rebble.libpebblecommon.util.DataBuffer
import io.rebble.libpebblecommon.util.Endian
import java.io.ByteArrayOutputStream
import kotlin.random.Random

/**
 * Makes packets the way the watch does. It walks the fields that a packet class declares, so a new
 * packet or field is covered without a change here. Sizes and counts mostly fit what follows them.
 */
internal object PacketSamples {
    class Kind(val endpoint: ProtocolEndpoint, val type: UByte?, val typeOffset: Int, val decoder: (UByteArray) -> PebblePacket)

    /** Every packet the app can decode. */
    @Suppress("UNCHECKED_CAST")
    val kinds: List<Kind> = run {
        val offsets = registry("typeOffsets") as Map<ProtocolEndpoint, Int>
        val typed = registry("typedDecoders") as Map<ProtocolEndpoint, Map<UByte, (UByteArray) -> PebblePacket>>
        val universal = registry("universalDecoders") as Map<ProtocolEndpoint, (UByteArray) -> PebblePacket>
        typed.flatMap { (endpoint, decoders) -> decoders.map { (type, decoder) -> Kind(endpoint, type, offsets[endpoint] ?: HEADER, decoder) } } +
            universal.map { (endpoint, decoder) -> Kind(endpoint, null, HEADER, decoder) }
    }

    private fun registry(field: String): Any = PacketRegistry::class.java.getDeclaredField(field).run {
        isAccessible = true
        get(PacketRegistry)
    }

    fun packet(random: Random, kind: Kind = kinds.random(random)): ByteArray {
        val head = random.nextBytes(HEADER + 4)
        kind.type?.let { head[kind.typeOffset] = it.toByte() }
        // The image type, by which the decoder picks the class.
        head[HEADER + 2] = random.nextInt(3).toByte()
        val packet = kind.decoder(head.asUByteArray())
        val body = Writer(random).also { it.write(packet.m) }.bytes()
        if (kind.endpoint == ProtocolEndpoint.IMAGING && body.size > 2) body[2] = head[HEADER + 2]
        kind.type?.let { if (body.size > kind.typeOffset - HEADER) body[kind.typeOffset - HEADER] = it.toByte() }
        return frame(kind.endpoint.value, body)
    }

    fun bytesOf(mappable: Mappable, random: Random): ByteArray = Writer(random).also { it.write(mappable) }.bytes()

    fun frame(endpoint: UShort, body: ByteArray): ByteArray = withLength(ByteArray(HEADER).also {
        it[2] = (endpoint.toInt() shr 8).toByte()
        it[3] = endpoint.toByte()
    } + body)

    /** Makes the length in the header right. */
    fun withLength(packet: ByteArray): ByteArray {
        if (packet.size < HEADER) return packet
        val length = packet.size - HEADER
        return packet.copyOf().also {
            it[0] = (length shr 8).toByte()
            it[1] = length.toByte()
        }
    }

    private class Writer(private val random: Random) {
        private val out = ByteArrayOutputStream()
        private var order = Endian.Big

        fun bytes(): ByteArray = out.toByteArray()

        fun write(field: Mappable) {
            if (field.endianness != Endian.Unspecified) order = field.endianness
            when (field) {
                is io.rebble.libpebblecommon.structmapper.StructMapper -> field.getStruct().forEach(::write)
                is StructMappable -> field.m.getStruct().forEach(::write)
                is TimelineItem.Action -> field.m.getStruct().forEach(::write)
                is SOptional<*> -> if (random.nextInt(4) != 0) write(field.value)
                is SFixedList<*> -> {
                    val count = (field.linkedCount?.valueNumber?.toInt() ?: field.count).coerceIn(0, 300)
                    val make = SFixedList::class.java.getDeclaredField("itemFactory").run {
                        isAccessible = true
                        @Suppress("UNCHECKED_CAST")
                        get(field) as () -> Mappable
                    }
                    repeat(count) { if (out.size() < 60_000) write(make()) }
                }
                is SUnboundBytes -> out.write(random.nextBytes(length()))
                is SString -> text(random.nextInt(40)).let { out.write(it.size); out.write(it) }
                is SLongString -> text(length()).let { number(it.size.toLong(), 2); out.write(it) }
                is SUUID -> out.write(if (random.nextInt(3) == 0) SYSTEM_APP_UUID.toByteArray() else random.nextBytes(16))
                is SFixedString -> out.write(text(random.nextInt(field.size.coerceIn(0, 60_000) + 1)).copyOf(field.size.coerceIn(0, 60_000)))
                is SBytes -> out.write(random.nextBytes(if (field.size < 0) length() else field.size.coerceAtMost(60_000)))
                is NumberStructElement -> {
                    // Later fields read their size or count from this one.
                    val before = out.size()
                    number(value(), field.size)
                    val written = out.toByteArray().copyOfRange(before, out.size())
                    field.fromBytes(DataBuffer(written.asUByteArray()).apply { setEndian(order) })
                }
                is StructElement<*> -> out.write(random.nextBytes(field.size))
                else -> error("PacketSamples does not know ${field::class}")
            }
        }

        private fun length() = if (random.nextInt(20) == 0) random.nextInt(8_000) else random.nextInt(40)

        private fun value(): Long = when (random.nextInt(20)) {
            in 0..11 -> random.nextLong(9)
            in 12..15 -> random.nextLong(256)
            in 16..17 -> Fuzzer.interesting(random)
            else -> random.nextLong()
        }

        private fun number(value: Long, size: Int) {
            for (i in 0 until size) out.write((value shr (8 * if (order == Endian.Little) i else size - 1 - i)).toInt())
        }

        private fun text(length: Int): ByteArray = when (random.nextInt(4)) {
            0 -> random.nextBytes(length)
            1 -> SAMPLES.random(random).encodeToByteArray()
            else -> ByteArray(length) { random.nextInt(32, 127).toByte() }
        }
    }

    private const val HEADER = 4
    private val SAMPLES = listOf("v4.9.9-core54", "v99999999999.1.1", "v1.99999999999", "activityPreferences", "C1110000", "en_US", "", "é😀")
}

/** Reads every message a logger gets, so that the text of each one is made, and keeps none. */
internal object NoLog : LogWriter() {
    override fun log(severity: Severity, message: String, tag: String, throwable: Throwable?) = Unit
}

/** Runs [block] with the log thrown away. */
internal fun quietly(block: () -> Unit) {
    val writers = Logger.config.logWriterList
    val least = Logger.config.minSeverity
    Logger.setLogWriters(NoLog)
    Logger.setMinSeverity(Severity.Verbose)
    try {
        block()
    } finally {
        Logger.setLogWriters(writers)
        Logger.setMinSeverity(least)
    }
}
