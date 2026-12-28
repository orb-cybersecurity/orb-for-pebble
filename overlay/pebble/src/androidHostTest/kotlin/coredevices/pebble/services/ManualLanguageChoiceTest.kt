package coredevices.pebble.services

import android.content.ContextWrapper
import com.russhwolf.settings.MapSettings
import coredevices.util.CoreConfig
import coredevices.util.CoreConfigFlow
import coredevices.util.sha256
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.rebble.libpebblecommon.connection.*
import io.rebble.libpebblecommon.connection.endpointmanager.*
import io.rebble.libpebblecommon.packets.ProtocolCapsFlag
import io.rebble.libpebblecommon.services.WatchInfo
import io.rebble.libpebblecommon.updates.UpdateConsent
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import java.io.File
import org.mockito.Mockito.*
import kotlin.test.*

class ManualLanguageChoiceTest {
    @Test fun handPickedReplacementUsesOrb1RemoveThenInstallWithFourOccupiedSlots() = runBlocking {
        checkChoice(several = true)
    }
    @Test fun aHandPickedSinglePackReplacementNeedsNoSecondQuestion() = runBlocking {
        checkChoice(several = false)
    }
    private suspend fun checkChoice(several: Boolean) {
        val directory = kotlin.io.path.createTempDirectory("manual-language").toFile()
        val bytes = byteArrayOf(1, 2, 3)
        val client = HttpClient(MockEngine { respond(bytes) })
        val settings = MapSettings()
        val consent = UpdateConsent(settings)
        val origin = LanguagePackOrigin(settings)
        val id = PebbleSocketIdentifier("watch")
        val pack = LanguagePack("de_DE", "https://packs.example/german.pbl", null, "Deutsch", "German", 2,
            "german", sha256(bytes).toHexString(), bytes.size.toLong())
        val installed = InstalledLanguagePack::class.java.getDeclaredConstructor(String::class.java, Int::class.java)
            .newInstance("de_DE", 1)
        val ctor = WatchLanguagePack::class.java.getDeclaredConstructor(Int::class.java, String::class.java,
            String::class.java, Int::class.java, Boolean::class.java, Boolean::class.java, Boolean::class.java)
        val slots = (0..3).map { ctor.newInstance(it, if (it == 0) "de_DE" else "locale$it", "Pack $it", 1, true, true, it == 0) }.toMutableList()
        val info = mock(WatchInfo::class.java)
        `when`(info.capabilities).thenReturn(if (several) setOf(ProtocolCapsFlag.SupportsMultipleLanguagePacks) else emptySet())
        var installs = 0
        val watch = mock(Class.forName("io.rebble.libpebblecommon.connection.FakeConnectedDevice")) { call ->
            val method = call.method
            val args = call.arguments
            when (method.name) {
                "getIdentifier" -> id
                "getWatchInfo" -> info
                "getInstalledLanguagePack" -> installed
                "getLanguagePackInstallState" -> LanguagePackInstallState.Idle("Previous pack")
                "listLanguagePacks" -> slots.toList()
                "removeLanguagePack" -> slots.remove(args[0])
                "installLanguagePack" -> {
                    if (several) check(slots.size < 4)
                    check(args[2] == true)
                    installs++
                    if (several) slots += ctor.newInstance(0, "de_DE", "Deutsch", 2, true, true, true)
                    @Suppress("UNCHECKED_CAST")
                    runBlocking { (args[3] as suspend () -> Unit).invoke() }
                    null
                }
                else -> RETURNS_DEFAULTS.answer(call)
            }
        } as ConnectedPebbleDevice
        val context = AppContext(object : ContextWrapper(null) {
            override fun getFilesDir() = directory
            override fun getCacheDir() = directory
        })
        try {
            val repository = LanguagePackRepository(Json, client, settings, context, origin,
                CoreConfigFlow(MutableStateFlow(CoreConfig())), consent)
            if (several) {
                assertEquals(4, watch.listLanguagePacks().size)
                assertTrue(watch.removeLanguagePack(slots.first()))
            }
            repository.install(watch, pack, true)
            assertEquals(1, installs)
            assertTrue(consent.pending.value.isEmpty())
            if (several) assertEquals(4, watch.listLanguagePacks().size)
            assertTrue(origin.isFromList(id, "de_DE", 2))
        } finally { client.close(); directory.deleteRecursively() }
    }
}
