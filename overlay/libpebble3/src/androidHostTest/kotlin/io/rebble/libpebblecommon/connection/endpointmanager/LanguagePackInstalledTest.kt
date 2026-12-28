package io.rebble.libpebblecommon.connection.endpointmanager

import TestPebbleProtocolHandler
import android.content.ContextWrapper
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.rebble.libpebblecommon.ErrorTracker
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.endpointmanager.putbytes.PutBytesSession
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import io.rebble.libpebblecommon.packets.PutBytesAbort
import io.rebble.libpebblecommon.packets.PutBytesCommand
import io.rebble.libpebblecommon.packets.PutBytesOutgoingPacket
import io.rebble.libpebblecommon.packets.PutBytesResponse
import io.rebble.libpebblecommon.packets.PutBytesResult
import io.rebble.libpebblecommon.services.PutBytesService
import io.rebble.libpebblecommon.web.FirmwareDownloader
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.io.files.Path
import java.io.File
import java.nio.file.Files
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse

/** The origin of a language pack is noted in this callback, so it must not come without an installed pack. */
@OptIn(ExperimentalCoroutinesApi::class)
class LanguagePackInstalledTest {
    private val dir = Files.createTempDirectory("language-installed").toFile()
    private val installed = mutableListOf<String>()

    @AfterTest fun cleanUp() { dir.deleteRecursively() }

    private fun TestScope.installer(refused: PutBytesCommand? = null, silentAt: PutBytesCommand? = null): RealLanguagePackInstaller {
        val handler = TestPebbleProtocolHandler { packet ->
            if (packet !is PutBytesOutgoingPacket || packet is PutBytesAbort) return@TestPebbleProtocolHandler
            if (packet.command.get() == silentAt?.value) return@TestPebbleProtocolHandler
            val answer = if (packet.command.get() == refused?.value) PutBytesResult.NACK else PutBytesResult.ACK
            receivePacket(PutBytesResponse().apply { result.set(answer.value); cookie.set(7u) })
        }
        val scope = ConnectionCoroutineScope(backgroundScope.coroutineContext)
        val service = PutBytesService(handler, scope).apply { init() }
        val context = object : ContextWrapper(null) {
            override fun getCacheDir() = File(dir, "cache")
            override fun getFilesDir() = File(dir, "files")
        }
        runCurrent()
        return RealLanguagePackInstaller(
            PutBytesSession(service), scope, FirmwareDownloader(HttpClient(MockEngine { error("no network here") }), AppContext(context)), handler, ErrorTracker(),
        )
    }

    private fun RealLanguagePackInstaller.install(name: String) {
        val file = File(dir, "$name.pbl").apply { writeBytes(ByteArray(5000) { 1 }) }
        installLanguagePack(Path(file.path), name) {
            // Nothing else can start before the note is written.
            assertFalse(state.value is LanguagePackInstallState.Idle)
            installed += name
        }
    }

    @Test fun aConfirmedInstallIsReportedOnce() = runTest {
        val installer = installer()
        installer.install("German")
        assertEquals(emptyList(), installed)
        installer.state.first { it is LanguagePackInstallState.Idle }
        assertEquals(LanguagePackInstallState.Idle("German"), installer.state.value)
        assertEquals(listOf("German"), installed)
    }

    @Test fun anInstallTheWatchRefusesOrDoesNotAnswerIsNotReported() = runTest {
        for (command in listOf(PutBytesCommand.INIT, PutBytesCommand.PUT, PutBytesCommand.COMMIT, PutBytesCommand.INSTALL)) {
            for (installer in listOf(installer(refused = command), installer(silentAt = command))) {
                installer.install("German")
                installer.state.first { it is LanguagePackInstallState.Idle }
                assertEquals(LanguagePackInstallState.Idle(), installer.state.value, "$command")
            }
        }
        assertEquals(emptyList(), installed)
    }

    @Test fun anInstallDuringAnotherOneIsNotReported() = runTest {
        val installer = installer()
        installer.install("From a file")
        installer.install("German")
        installer.state.first { it is LanguagePackInstallState.Idle }
        assertEquals(listOf("From a file"), installed)
    }
}
