package io.rebble.libpebblecommon.js

import io.ktor.client.HttpClient
import io.rebble.libpebblecommon.di.LibPebbleKoinComponent
import io.rebble.libpebblecommon.permissions.DataUsageRecorder
import io.rebble.libpebblecommon.permissions.NetworkAccess
import io.rebble.libpebblecommon.permissions.NetworkGate
import kotlinx.coroutines.CoroutineScope
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlin.uuid.Uuid

/**
 * A configuration page's sockets, on the same native transport and per-app gate as PKJS.
 * Only the origin-checked main-frame bridge can dispatch these non-blocking socket commands.
 */
public class ConfigPageSockets private constructor(
    private val eval: (String) -> Unit,
    private val newManager: ((String) -> Unit) -> WebSocketManager,
) : AutoCloseable {
    internal constructor(scope: CoroutineScope, uuid: Uuid, eval: (String) -> Unit,
                client: HttpClient, network: NetworkAccess, dataUsage: DataUsageRecorder) :
        this(eval, { events -> WebSocketManager(scope, events, client, uuid, network, dataUsage) })

    public companion object {
        public fun create(scope: CoroutineScope, uuid: Uuid, eval: (String) -> Unit): ConfigPageSockets {
            val koin = object : LibPebbleKoinComponent {}.getKoin()
            // The screen's scope: a failure in it would end the app.
            return ConfigPageSockets(scope.forScripts("a settings page"), uuid, eval, koin.get(),
                NetworkGate(koin.get(), "Watchapp settings", uuid), koin.get())
        }
    }

    private val guard = BridgeGuard()
    private var document: String? = null
    private var sockets: WebSocketManager? = null

    public fun dispatch(message: JsonElement): String {
        val call = Json.decodeFromJsonElement(Call.serializer(), message)
        require(call.document.length in 1..100)
        require(call.method in listOf("createInstance", "send", "close"))
        if (document != call.document) {
            require(call.method == "createInstance")
            close()
            document = call.document
            val token = Json.encodeToString(call.document)
            sockets = newManager { js ->
                eval("if (window.__orbSocketDocument === $token) { $js; }")
            }
        }
        val args = call.args.map { value ->
            when {
                value is JsonNull -> null
                value.isString -> value.content
                else -> value.booleanOrNull ?: value.doubleOrNull
            }
        }
        val manager = sockets!!
        require(guard.call(manager.name, call.method, args) { manager.dispatch(call.method, it) } is BridgeAnswer.Done)
        return "null"
    }

    override fun close() {
        sockets?.close()
        sockets = null
        document = null
    }

    @Serializable
    private data class Call(val document: String, val method: String, val args: List<JsonPrimitive>)
}
