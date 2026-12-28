package io.rebble.libpebblecommon.js

import co.touchlab.kermit.Logger
import kotlinx.atomicfu.atomic
import kotlinx.atomicfu.locks.SynchronizedObject
import kotlinx.atomicfu.locks.synchronized
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlin.time.DurationUnit
import kotlin.time.TimeSource
import kotlin.uuid.Uuid

/** Whether [json] opens at most [depth] brackets inside one another. One pass, and no recursion of its own. */
internal fun jsonWithinDepth(json: String, depth: Int = BridgeLimits.JSON_DEPTH): Boolean {
    var open = 0
    var quoted = false
    var i = 0
    while (i < json.length) {
        when (json[i]) {
            '\\' -> if (quoted) i++
            '"' -> quoted = !quoted
            '[', '{' -> if (!quoted && ++open > depth) return false
            ']', '}' -> if (!quoted && open > 0) open--
        }
        i++
    }
    return true
}

/** The allowances of [BridgeRate], for as long as the app or the plugin runs. */
internal class BridgeRates(private val clock: TimeSource = TimeSource.Monotonic) {
    private class Allowance(var left: Double, var at: kotlin.time.TimeMark)

    private val lock = SynchronizedObject()
    private val allowances = mutableMapOf<BridgeRate, Allowance>()

    fun take(rate: BridgeRate): Boolean = synchronized(lock) {
        val allowance = allowances.getOrPut(rate) { Allowance(rate.burst.toDouble(), clock.markNow()) }
        val gained = allowance.at.elapsedNow().toDouble(DurationUnit.SECONDS) * rate.perSecond
        allowance.at = clock.markNow()
        allowance.left = (allowance.left + gained).coerceAtMost(rate.burst.toDouble())
        if (allowance.left < 1) return@synchronized false
        allowance.left -= 1
        true
    }
}

/** One [BridgeRates] for each app. */
internal class AppRates(private val clock: TimeSource = TimeSource.Monotonic) {
    private val lock = SynchronizedObject()
    private val apps = mutableMapOf<Uuid, BridgeRates>()

    fun take(app: Uuid, rate: BridgeRate): Boolean =
        synchronized(lock) { apps.getOrPut(app) { BridgeRates(clock) } }.take(rate)
}

/** A scope for what scripts start. A job that fails ends alone: without a handler it would end the app. */
internal fun CoroutineScope.forScripts(what: String): CoroutineScope = CoroutineScope(
    coroutineContext + SupervisorJob(coroutineContext[Job]) + CoroutineExceptionHandler { _, e ->
        Logger.withTag("Scripts").e { "A job of $what failed with ${e::class.simpleName}" }
    }
)

/** Whether [scope] has as many jobs running as one session's scripts may start. */
internal fun isFullOfJobs(scope: CoroutineScope?): Boolean {
    val children = scope?.coroutineContext?.get(Job)?.children ?: return false
    return children.take(BridgeLimits.RUNNING_JOBS).count() >= BridgeLimits.RUNNING_JOBS
}

/** What became of a call. */
internal sealed interface BridgeAnswer<out T> {
    data class Done<T>(val value: T) : BridgeAnswer<T>

    /** The arguments don't fit, the session is over or full, or the call failed. */
    data object Refused : BridgeAnswer<Nothing>

    /** One call too many of a kind that is merely too frequent. Nothing the script has to hear of. */
    data object Skipped : BridgeAnswer<Nothing>
}

/**
 * Stands between JavaScript and one session's functions. A call gets through only if
 * [BRIDGE_CALLS] lists it and its arguments fit, and nothing that is thrown gets out: on the main
 * thread or in a coroutine it would end the app.
 */
internal class BridgeGuard(
    /** The session's own scope: what its calls start are this scope's jobs. */
    private val scope: CoroutineScope? = null,
    private val rates: BridgeRates = BridgeRates(),
    private val calls: Map<String, Map<String, BridgeCall>> = BRIDGE_CALLS,
) {
    private val logger = Logger.withTag("BridgeGuard")
    private val closed = atomic(false)
    private val told = atomic(0)

    /** The session is over. A page can go on running for a moment, but not reach Orb. */
    fun close() {
        closed.value = true
    }

    fun <T> call(owner: String, method: String, args: List<Any?>, block: (List<Any?>) -> T): BridgeAnswer<T> {
        try {
            if (closed.value) return refused(owner, method, "the session is over")
            val call = calls[owner]?.get(method) ?: return refused(owner, method, "no such function")
            val fitting = fit(call, args) ?: return refused(owner, method, "the arguments don't fit")
            if (isFullOfJobs(scope)) return refused(owner, method, "too much is running")
            if (call.rate != null && !rates.take(call.rate)) return BridgeAnswer.Skipped
            return BridgeAnswer.Done(block(fitting))
        } catch (e: Throwable) {
            // Not only exceptions: running out of memory or stack is a failed call as well.
            return refused(owner, method, "failed with ${e::class.simpleName}")
        }
    }

    /** The script chose the names and the values, so only what the list knows is written out. */
    private fun refused(owner: String, method: String, why: String): BridgeAnswer.Refused {
        if (told.incrementAndGet() <= MAX_TOLD) {
            val name = if (calls[owner]?.containsKey(method) == true) "$owner.$method" else "an unknown function"
            when (why) {
                "the arguments don't fit" -> logger.w { "Script arguments refused" }
                "the session is over" -> logger.w { "Script session is over" }
                else -> logger.w { "Script call refused" }
            }
        }
        return BridgeAnswer.Refused
    }

    private companion object {
        const val MAX_TOLD = 50
    }
}

/** [args] as [call] wants them: Text as String, Id as Int, Number as Double, Flag as Boolean. Null if they don't fit. */
internal fun fit(call: BridgeCall, args: List<Any?>): List<Any?>? {
    if (args.size > call.args.size) return null
    return call.args.mapIndexed { i, wanted ->
        val given = args.getOrNull(i)
        when (wanted) {
            is BridgeArg.Text -> {
                val text = when (given) {
                    null -> if (wanted.optional) return@mapIndexed null else return null
                    is String -> given
                    is Number, is Boolean -> given.toString()
                    else -> return null
                }
                when {
                    text.length <= wanted.max -> if (wanted.json && !jsonWithinDepth(text)) return null else text
                    wanted.cut -> text.take(wanted.max)
                    else -> return null
                }
            }
            BridgeArg.Id -> {
                val number = (given as? Number)?.toDouble() ?: return null
                if (!(number >= 0 && number <= Int.MAX_VALUE)) return null
                number.toInt()
            }
            is BridgeArg.Number -> {
                val number = (given as? Number)?.toDouble() ?: if (given == null) Double.NaN else return null
                if (number.isNaN()) wanted.missing else number.coerceIn(wanted.min, wanted.max)
            }
            BridgeArg.Flag -> when (given) {
                is Boolean -> given
                is Number -> given.toDouble() != 0.0
                else -> null
            }
        }
    }
}

/** An interface of the plugin engine behind [guard]. A refused call throws, a skipped one answers null. */
internal class GuardedInterface(
    private val inner: JsEngineInterface,
    private val guard: BridgeGuard,
) : JsEngineInterface {
    override val name: String get() = inner.name
    override val methods: List<String> get() = inner.methods

    override fun dispatch(method: String, args: List<Any?>): Any? =
        when (val answer = guard.call(name, method, args) { inner.dispatch(method, it) }) {
            is BridgeAnswer.Done -> answer.value
            BridgeAnswer.Skipped -> null
            BridgeAnswer.Refused -> throw IllegalArgumentException("refused")
        }
}

/**
 * The one function behind the plugin engine's objects and PKJS's requests and sockets. Arguments
 * cross as a JSON array and come out shaped like JavaScriptCore's, every number a Double.
 */
internal class GuardedDispatch(interfaces: List<GuardedInterface>) {
    private val byName = interfaces.associateBy { it.name }

    /** The result as JSON, or [REFUSED], which is none; the page's side makes an Error of it. */
    fun dispatch(name: String?, method: String?, argsJson: String?): String? = try {
        val inner = byName.getValue(name!!)
        require(argsJson!!.length <= BridgeLimits.CALL_CHARS && jsonWithinDepth(argsJson))
        val args = Json.decodeFromString(JsonArray.serializer(), argsJson).map { it.toKotlin() }
        inner.dispatch(method!!, args)?.let { Json.encodeToString(JsonPrimitive.serializer(), it.toJson()) }
    } catch (e: Throwable) {
        REFUSED
    }

    private fun JsonElement.toKotlin(): Any? = when {
        this is JsonNull -> null
        this is JsonPrimitive && isString -> content
        this is JsonPrimitive -> booleanOrNull ?: doubleOrNull ?: content
        else -> toString()
    }

    private fun Any.toJson(): JsonPrimitive = when (this) {
        is Boolean -> JsonPrimitive(this)
        is Number -> JsonPrimitive(this)
        else -> JsonPrimitive(toString())
    }

    companion object {
        const val REFUSED = "refused"
    }
}

/** What a settings page may send to one of its two listeners. They run on the main thread. */
public class ConfigPageGate {
    private val rates = BridgeRates()

    /** Whether [message] is short and flat enough to be read there, and not one of too many. */
    public fun admits(message: String): Boolean =
        message.length <= BridgeLimits.CONFIG_MESSAGE && rates.take(BridgeRate.PageCalls) && jsonWithinDepth(message)

    public companion object {
        /** Calls of a page that are still being answered. */
        public const val RUNNING_CALLS: Int = 64
    }
}

/**
 * Scripts on their way into a page, in order, at most [max] characters of them. Once one had to be
 * dropped, so are those after it until the rest has run: they belong together, and a request that
 * is reported as done without its answer would be worse than one that is not reported.
 */
internal class ScriptQueue(private val max: Int = BridgeLimits.QUEUED_SCRIPT) {
    private val queue = Channel<String>(Channel.UNLIMITED)
    private val waiting = atomic(0L)
    private val full = atomic(false)
    private val dropping = atomic(false)

    fun add(js: String) {
        val size = js.length + PER_SCRIPT
        val now = waiting.addAndGet(size)
        if (now == size) dropping.value = false
        if (dropping.value || now > max) {
            dropping.value = true
            waiting.addAndGet(-size)
            if (full.compareAndSet(expect = false, update = true)) {
                Logger.withTag("ScriptQueue").w { "A script does not take what it asked for; the rest is dropped" }
            }
            return
        }
        if (queue.trySend(js).isFailure) waiting.addAndGet(-size)
    }

    suspend fun run(eval: suspend (String) -> Unit) {
        for (js in queue) {
            try {
                eval(js)
            } finally {
                waiting.addAndGet(-(js.length + PER_SCRIPT))
            }
        }
    }

    /**
     * For a page that says later that a script [ran][eval]. Until then it counts as waiting: a page
     * that hangs takes no more, and what it was given stays in the app's memory.
     */
    suspend fun runAnswered(eval: (js: String, ran: () -> Unit) -> Unit) {
        for (js in queue) {
            val size = js.length + PER_SCRIPT
            eval(js) { waiting.addAndGet(-size) }
        }
    }

    fun close() {
        queue.close()
    }

    private companion object {
        const val PER_SCRIPT = 64L
    }
}

/** Memory that several readers share. */
internal class ByteBudget(private val max: Long) {
    private val taken = atomic(0L)

    fun take(bytes: Long): Boolean {
        if (taken.addAndGet(bytes) <= max) return true
        taken.addAndGet(-bytes)
        return false
    }

    fun give(bytes: Long) {
        taken.addAndGet(-bytes)
    }
}
