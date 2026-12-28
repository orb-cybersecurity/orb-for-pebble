package coredevices.pebble.services

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** The rule in [LanguagePackUpdates] only holds if every install on a watch goes past its notes. */
class LanguagePackWiringTest {
    private val sources = File("src/commonMain/kotlin/coredevices/pebble")
    private val repository = File(sources, "services/LanguagePackRepository.kt").readText()

    @Test fun aPackFromTheListIsNotedOnceItIsInstalled() {
        val install = repository.substringAfter("suspend fun install(").substringBefore("\n    }\n")
        assertTrue("ProtocolCapsFlag.SupportsMultipleLanguagePacks in watch.watchInfo.capabilities" in install)
        assertTrue("watch.installLanguagePack(prepareDownload(pack), pack.displayName(), activate) {" in install)
        assertTrue("origin.installedFromList(watch.identifier, pack, severalPacks)" in install)
        assertTrue("updateConsent.offer(" !in install)
    }

    @Test fun theDialogInstallsThroughTheRepository() {
        val dialog = File(sources, "ui/LanguagePackDialogs.kt").readText()
        assertTrue("languagePackRepository.install(watch, lp, activate)" in dialog)
    }

    @Test fun aPackFromAFileDeletesTheNotesBeforeAndAfterItsInstall() {
        val confirm = File(sources, "PebbleDeepLinkHandler.kt").readText()
            .substringAfter("override fun confirmPendingLanguagePack(").substringBefore("\n    }\n")
        assertTrue("""
            languagePackOrigin.installedFromFile(connectedWatch.identifier)
            connectedWatch.installLanguagePack(expected.file, expected.name) {
                languagePackOrigin.installedFromFile(connectedWatch.identifier)
            }
""" in confirm)
    }

    @Test fun nothingElseInstallsPacks() {
        // Every module, and calls only: libpebble3 declares the function and names it in a log line.
        val modules = File("..").listFiles { it: File -> File(it, "src").isDirectory }!!
        assertTrue(modules.map { it.name }.containsAll(listOf("pebble", "composeApp", "util", "libpebble3", "androidApp")))
        val call = Regex("""(?<!fun )\binstallLanguagePack\((?!\))""")
        assertEquals(1, call.findAll("watch.installLanguagePack(path) // fun installLanguagePack(path), installLanguagePack()").count())
        val callers = modules.flatMap { File(it, "src").walk() }
            .filter { it.extension == "kt" && "Test/" !in it.path }
            .associate { it.name to call.findAll(it.readText()).count() }
            .filterValues { it > 0 }
        assertEquals(mapOf("LanguagePackRepository.kt" to 1, "PebbleDeepLinkHandler.kt" to 1, "LanguagePackUpdates.kt" to 2), callers)
    }

    @Test fun theAutomaticUpdateAsksTheRuleAndTheSetting() {
        assertTrue("LanguagePackUpdates(origin, { coreConfig.value.autoUpdateLanguagePacks }, ::prepareDownload, updateConsent::offer, updateConsent::installed)" in repository)
        val everyWatch = repository.substringAfter("suspend fun autoUpdate(watches:").substringBefore("\n    }\n")
        val wait = everyWatch.indexOf("coreConfig.flow.first { it.autoUpdateLanguagePacks }")
        assertTrue(wait in 0 until everyWatch.indexOf("autoUpdate(current, watches)"))
        val oneWatch = repository.substringAfter("private suspend fun autoUpdate(watch:").substringBefore("\n    }\n")
        assertTrue("updates.update(" in oneWatch)
        assertTrue("severalPacks = ProtocolCapsFlag.SupportsMultipleLanguagePacks in watch.watchInfo.capabilities" in oneWatch)
    }

    @Test fun bothUsersOfTheNotesGetTheSameOnes() {
        assertTrue("    singleOf(::LanguagePackOrigin)\n" in File(sources, "watchModule.kt").readText())
    }
}
