package io.rebble.libpebblecommon.connection

import io.rebble.libpebblecommon.connection.endpointmanager.LastFirmwareUpdateStates
import java.lang.reflect.Proxy
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.URI
import java.net.http.HttpClient
import java.net.http.WebSocket
import java.nio.ByteBuffer
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit
import kotlin.coroutines.intrinsics.suspendCoroutineUninterceptedOrReturn
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull

class DeveloperConnectionRemovedTest {
    private val serverClass get() = try {
        Class.forName("io.rebble.libpebblecommon.connection.devconnection.DevConnectionServer")
    } catch (_: ClassNotFoundException) {
        null
    }

    @Test
    fun developerTransportIsNotPackaged() {
        assertNull(serverClass)
    }

    @Test
    fun aLanClientCannotSendPacketsToTheWatch() = runBlocking {
        val type = serverClass ?: return@runBlocking
        val received = CopyOnWriteArrayList<ByteArray>()
        val libPebble = Proxy.newProxyInstance(
            LibPebble::class.java.classLoader, arrayOf(LibPebble::class.java),
        ) { _, method, _ -> error("Unexpected watch operation ${method.name}") } as LibPebble
        val server = type.getDeclaredConstructor(LibPebble::class.java, LastFirmwareUpdateStates::class.java)
            .apply { isAccessible = true }.newInstance(libPebble, LastFirmwareUpdateStates())
        val relay: suspend (ByteArray) -> Unit = { received.add(it) }
        val job = launch(Dispatchers.IO) {
            invokeSuspend(server, "start", PebbleSocketIdentifier("test-watch"), emptyFlow<String>(), emptyFlow<ByteArray>(), relay)
        }
        var socket: WebSocket? = null
        try {
            val address = NetworkInterface.getNetworkInterfaces().asSequence()
                .filter { it.isUp && !it.isLoopback }
                .flatMap { it.inetAddresses.asSequence() }
                .filterIsInstance<Inet4Address>().firstOrNull()?.hostAddress ?: "127.0.0.1"
            for (attempt in 1..50) {
                socket = runCatching {
                    HttpClient.newHttpClient().newWebSocketBuilder()
                        .header("Origin", "https://page.example")
                        .buildAsync(URI("ws://$address:9000/"), object : WebSocket.Listener {})
                        .get(2, TimeUnit.SECONDS)
                }.getOrNull()
                if (socket != null) break
                delay(200)
            }
            socket?.sendBinary(ByteBuffer.wrap(byteArrayOf(0x01, 0x00, 0x00, 0x7f, 0x7f)), true)
                ?.get(2, TimeUnit.SECONDS)
            if (socket != null) withTimeoutOrNull(5_000) { while (received.isEmpty()) delay(50) }
            assertEquals(0, received.size, "A LAN client reached the watch transport")
            assertNull(socket, "The developer listener accepted a LAN client")
        } finally {
            socket?.abort()
            invokeSuspend(server, "stop")
            job.cancel()
        }
    }

    private suspend fun invokeSuspend(target: Any, method: String, vararg args: Any?): Any? =
        suspendCoroutineUninterceptedOrReturn { continuation ->
            target.javaClass.methods.single { it.name.substringBefore('$') == method && it.parameterCount == args.size + 1 }
                .invoke(target, *args, continuation)
        }
}
