package coredevices.pebble.services

import com.russhwolf.settings.MapSettings
import io.rebble.libpebblecommon.connection.ConnectedPebble
import io.rebble.libpebblecommon.connection.PebbleSocketIdentifier
import io.rebble.libpebblecommon.connection.endpointmanager.InstalledLanguagePack
import io.rebble.libpebblecommon.connection.endpointmanager.LanguagePackInstallState
import io.rebble.libpebblecommon.connection.endpointmanager.WatchLanguagePack
import io.rebble.libpebblecommon.updates.UpdateConsent
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.runTest
import kotlinx.io.files.Path
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class LanguageUpdateConsentTest {
    @Test fun aSinglePackUpdateWaitsForAnAnswer() = runTest { checkUpdate(severalPacks = false) }

    @Test fun aMultiplePackUpdateKeepsTheOldPackUntilAnAnswer() = runTest { checkUpdate(severalPacks = true) }

    @Test fun anApprovedUpdateInstallsOnceAndTheNextVersionNeedsAnAnswer() = runTest {
        for (severalPacks in listOf(false, true)) {
            val settings = MapSettings()
            val consent = UpdateConsent(settings)
            val id = PebbleSocketIdentifier("watch")
            val origin = LanguagePackOrigin(settings)
            origin.installedFromList(id, published(3), severalPacks)
            val watch = Watch()
            val connected = MutableStateFlow<ConnectedPebble.Language?>(watch)
            val updates = LanguagePackUpdates(origin, { true }, { Path("pack.pbl") }, consent::offer, consent::installed)
            updates.update(id, severalPacks, listOf(published(4)), connected)
            val request = consent.pending.value.single()
            assertEquals(0, watch.installs)
            assertTrue(consent.approve(request))
            assertEquals(1, watch.installs)
            assertFalse(consent.approve(request))
            updates.update(id, severalPacks, listOf(published(4)), connected)
            assertEquals(1, watch.installs)
            origin.installedFromList(id, published(3), severalPacks)
            updates.update(id, severalPacks, listOf(published(5)), connected)
            assertEquals(1, watch.installs)
            assertNotEquals(request.id, consent.pending.value.single().id)
        }
    }

    @Test fun aDeferredPackStaysInstalledAfterRestartAndReconnect() = runTest {
        val settings = MapSettings()
        val id = PebbleSocketIdentifier("watch")
        val origin = LanguagePackOrigin(settings)
        origin.installedFromList(id, published(3), false)
        val watch = Watch()
        val connected = MutableStateFlow<ConnectedPebble.Language?>(watch)
        val consent = UpdateConsent(settings)
        val updates = LanguagePackUpdates(origin, { true }, { error("No download was approved") }, consent::offer, consent::installed)
        updates.update(id, false, listOf(published(4)), connected)
        consent.defer(consent.pending.value.single())
        val restarted = UpdateConsent(settings)
        val afterRestart = LanguagePackUpdates(origin, { true }, { error("No download was approved") }, restarted::offer, restarted::installed)
        afterRestart.update(id, false, listOf(published(4)), connected)
        assertEquals(0, watch.installs)
        assertEquals(0, watch.removals)
        assertTrue(restarted.pending.value.isEmpty())
    }

    @Test fun aFailedDownloadCanRetryWithoutAnotherAnswer() = runTest {
        val settings = MapSettings()
        val id = PebbleSocketIdentifier("watch")
        val origin = LanguagePackOrigin(settings)
        origin.installedFromList(id, published(3), false)
        val consent = UpdateConsent(settings)
        val watch = Watch()
        val connected = MutableStateFlow<ConnectedPebble.Language?>(watch)
        var downloads = 0
        val updates = LanguagePackUpdates(origin, { true }, {
            downloads++
            if (downloads == 1) error("Download interrupted")
            Path("pack.pbl")
        }, consent::offer, consent::installed)
        updates.update(id, false, listOf(published(4)), connected)
        assertFailsWith<IllegalStateException> { consent.approve(consent.pending.value.single()) }
        updates.update(id, false, listOf(published(4)), connected)
        assertEquals(2, downloads)
        assertEquals(1, watch.installs)
        assertTrue(consent.pending.value.isEmpty())
    }

    @Test fun aChangedDigestNeedsAnotherAnswer() {
        val id = PebbleSocketIdentifier("watch")
        val pack = published(4)
        val first = languageUpdateRequest(id, "de_DE", 3, pack, false)
        val changed = languageUpdateRequest(id, "de_DE", 3, pack.copy(sha256 = "f".repeat(64)), false)
        assertNotEquals(first.id, changed.id)
        assertNotEquals(first.id, languageUpdateRequest(id, "de_DE", 5, pack, false).id)
    }

    private suspend fun checkUpdate(severalPacks: Boolean) {
        val id = PebbleSocketIdentifier("watch")
        val origin = LanguagePackOrigin(MapSettings())
        val old = published(3)
        origin.installedFromList(id, old, severalPacks)
        val watch = Watch()
        val connected = MutableStateFlow<ConnectedPebble.Language?>(watch)
        var downloads = 0
        val updates = LanguagePackUpdates(origin, { true }, {
            downloads++
            Path("pack.pbl")
        })
        updates.update(id, severalPacks, listOf(published(4)), connected)
        assertEquals(0, downloads, "An update must wait for an answer before downloading")
        assertEquals(0, watch.removals, "The installed pack must remain while the update waits")
        assertEquals(0, watch.installs, "No update was approved")
    }

    private fun published(version: Int) = PublishedLanguagePack(
        locale = "de_DE", name = "German", nativeName = "Deutsch", version = version,
        updatedAt = "2026-01-01T00:00:00Z",
        url = "https://github.com/coredevices/pebbleos-translations/releases/download/packs-test/de_DE.pbl",
        sha256 = "0".repeat(64), size = 1, translatedStrings = 1, totalStrings = 1,
        translationUrl = "https://translate.repebble.com/projects/pebbleos/watch/",
    ).asLanguagePack()

    private class Watch : ConnectedPebble.Language {
        var removals = 0
        var installs = 0
        override val installedLanguagePack = InstalledLanguagePack::class.java
            .getDeclaredConstructor(String::class.java, Int::class.java).newInstance("de_DE", 3)
        override val languagePackInstallState = LanguagePackInstallState.Idle()
        override suspend fun listLanguagePacks() = listOf(WatchLanguagePack::class.java.getDeclaredConstructor(
            Int::class.java, String::class.java, String::class.java, Int::class.java,
            Boolean::class.java, Boolean::class.java, Boolean::class.java,
        ).newInstance(0, "de_DE", "Deutsch", 3, true, true, true))
        override suspend fun removeLanguagePack(pack: WatchLanguagePack): Boolean { removals++; return true }
        override suspend fun setActiveLanguage(pack: WatchLanguagePack?): Boolean = error("unused")
        override fun installLanguagePack(path: Path, name: String, activate: Boolean, onInstalled: suspend () -> Unit) { installs++; kotlinx.coroutines.runBlocking { onInstalled() } }
        override fun installLanguagePack(url: String, name: String, activate: Boolean): Unit = error("unused")
    }
}
