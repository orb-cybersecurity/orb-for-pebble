package io.rebble.libpebblecommon.js

import com.russhwolf.settings.Settings
import io.ktor.client.statement.HttpResponse
import io.ktor.client.statement.bodyAsChannel
import io.ktor.http.Headers
import io.ktor.http.HttpStatusCode
import io.ktor.http.charset
import io.ktor.utils.io.charsets.Charset
import io.ktor.utils.io.readAvailable
import kotlinx.coroutines.CancellationException
import okio.Buffer
import okio.GzipSource
import okio.buffer
import okio.use

internal class TooMuchForAScriptException(what: String) : Exception(what)

/** A response read to its end. [body] holds the failure if it could not be, or was too long. */
internal class ReceivedResponse(
    val status: HttpStatusCode,
    val headers: Headers,
    val charset: Charset?,
    val body: Result<ByteArray>,
)

/** The memory one request takes from its session's [budget], for all of it to be given back at once. */
internal class Allotment(private val budget: ByteBudget, private val max: Int = BridgeLimits.RESPONSE_BYTES) {
    private var taken = 0L

    /** Before [bytes] more are kept of something that has [size] so far. */
    fun take(size: Long, bytes: Int) {
        if (size + bytes > max) throw TooMuchForAScriptException("the response is too long")
        if (!budget.take(bytes.toLong())) throw TooMuchForAScriptException("too much is being read")
        taken += bytes
    }

    fun giveBack() {
        budget.give(taken)
        taken = 0
    }
}

/** Reads the body piece by piece, so one without end is given up and not kept. */
internal suspend fun HttpResponse.receive(allotment: Allotment): ReceivedResponse {
    val body = try {
        val channel = bodyAsChannel()
        val whole = Buffer()
        val piece = ByteArray(16_384)
        while (true) {
            val read = channel.readAvailable(piece, 0, piece.size)
            if (read < 0) break
            allotment.take(whole.size, read)
            whole.write(piece, 0, read)
        }
        // A connection that broke off ends the loop as well.
        channel.closedCause?.let { throw it }
        Result.success(whole.readByteArray())
    } catch (e: CancellationException) {
        throw e
    } catch (e: Throwable) {
        Result.failure(e)
    }
    return ReceivedResponse(status, headers, charset(), body)
}

/** A few bytes can unpack to gigabytes, so this is counted while it goes. */
internal fun gunzipWithin(allotment: Allotment, bytes: ByteArray): ByteArray =
    GzipSource(Buffer().write(bytes)).buffer().use { source ->
        val whole = Buffer()
        val piece = ByteArray(16_384)
        while (true) {
            val read = source.read(piece)
            if (read < 0) break
            allotment.take(whole.size, read)
            whole.write(piece, 0, read)
        }
        whole.readByteArray()
    }

/** The close code a script may give; a browser refuses any other. */
internal fun closeCode(code: Int): Int = if (code in 3000..4999) code else 1000

/** At most [max] bytes of [text] in UTF-8, cut between characters. */
internal fun cutToBytes(text: String, max: Int = BridgeLimits.SOCKET_CLOSE_REASON_BYTES): String {
    var cut = text.take(max)
    while (cut.encodeToByteArray().size > max) cut = cut.dropLast(1)
    return if (cut.isNotEmpty() && cut.last().isHighSurrogate()) cut.dropLast(1) else cut
}

/** A watchapp's `localStorage` is held in memory and written as a whole. It can always shrink. */
internal fun hasRoomFor(settings: Settings, key: String, value: String): Boolean {
    val keys = settings.keys
    val old = if (key in keys) settings.getStringOrNull(key) else null
    if (old != null && value.length <= old.length) return true
    if (old == null && keys.size >= BridgeLimits.STORED_KEYS) return false
    val used = keys.sumOf { it.length.toLong() + (settings.getStringOrNull(it)?.length ?: 0) }
    val more = value.length.toLong() - (old?.length ?: 0) + if (old == null) key.length else 0
    return used + more <= BridgeLimits.STORED_CHARS
}
