package coredevices.pebble.services

import com.russhwolf.settings.MapSettings
import io.rebble.libpebblecommon.connection.ConnectedPebble
import io.rebble.libpebblecommon.connection.PebbleSocketIdentifier
import io.rebble.libpebblecommon.connection.endpointmanager.InstalledLanguagePack
import io.rebble.libpebblecommon.connection.endpointmanager.LanguagePackInstallState
import io.rebble.libpebblecommon.connection.endpointmanager.WatchLanguagePack
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.runTest
import kotlinx.io.files.Path
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class LanguagePackUpdatesTest {
    private val id = PebbleSocketIdentifier("watch")
    private val settings = MapSettings()
    private val origin = LanguagePackOrigin(settings)
    private var enabled = true
    private var whileDownloading: suspend () -> Unit = {}
    private val downloads = mutableListOf<File>()
    private val watch = FakeWatch()
    private val connected = MutableStateFlow<ConnectedPebble.Language?>(watch)

    private fun updates() = LanguagePackUpdates(origin, { enabled }, {
        whileDownloading()
        Path(File.createTempFile("pack", ".pbl").apply { deleteOnExit(); downloads += this }.path)
    }, authorize = { _, _ -> true })

    /** A new process, which would try again. The watch confirms an install only after it, if it does at all. */
    private suspend fun update(severalPacks: Boolean = false, vararg available: LanguagePack = arrayOf(german(5))) {
        updates().update(id, severalPacks, available.toList(), connected)
        watch.confirm()
    }

    @Test
    fun aPackFromTheListIsUpdatedAndStaysOne() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.installed = installed("de_DE", 4)
        update()
        assertEquals(listOf(german(5).displayName()), watch.installs)
        watch.installed = installed("de_DE", 5)
        update(available = arrayOf(german(6)))
        assertEquals(listOf(german(5).displayName(), german(6).displayName()), watch.installs)
    }

    @Test
    fun aPackWithoutANoteIsNeverReplaced() = runTest {
        watch.installed = installed("de_DE", 4)
        watch.packs = listOf(pack(0, "de_DE", 4))
        update()
        update(severalPacks = true)
        origin.installedFromList(PebbleSocketIdentifier("another watch"), german(4), severalPacks = true)
        origin.installedFromList(id, german(3), severalPacks = true)
        update()
        update(severalPacks = true)
        assertUntouched()
        assertTrue(downloads.isEmpty())
    }

    @Test
    fun aPackFromAFileIsNeverReplacedEvenIfItLooksLikeTheOneFromTheList() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        origin.installedFromFile(id)
        watch.installed = installed("de_DE", 4)
        watch.packs = listOf(pack(0, "de_DE", 4))
        update()
        update(severalPacks = true)
        assertUntouched()
    }

    @Test
    fun aFileInstalledDuringTheDownloadWins() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.installed = installed("de_DE", 4)
        watch.packs = listOf(pack(0, "de_DE", 4))
        whileDownloading = { origin.installedFromFile(id) }
        update()
        origin.installedFromList(id, german(4), severalPacks = true)
        update(severalPacks = true)
        assertUntouched()
        assertEquals(2, downloads.size)
        assertFalse(downloads.any { it.exists() })
    }

    @Test
    fun theSwitchStopsAnUpdateEvenDuringItsDownload() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.installed = installed("de_DE", 4)
        watch.packs = listOf(pack(0, "de_DE", 4))
        whileDownloading = { enabled = false }
        update()
        enabled = true
        update(severalPacks = true)
        whileDownloading = {}
        update()
        update(severalPacks = true)
        assertUntouched()
        assertFalse(downloads.any { it.exists() })
    }

    @Test
    fun aPackChosenSinceTheWatchConnectedStays() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.installed = installed("de_DE", 4)
        whileDownloading = { watch.state = LanguagePackInstallState.Idle("Français") }
        update()
        whileDownloading = {}
        update()
        assertUntouched()
    }

    @Test
    fun anUpdateThatBrokeOffIsTriedAgain() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.installed = installed("de_DE", 4)
        watch.confirms = false
        update()
        update(available = arrayOf(german(6)))
        update(available = arrayOf(german(7)))
        assertEquals(3, watch.installs.size)
    }

    @Test
    fun onAWatchForSeveralPacksOnlyTheOnesFromTheListAreReplaced() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.packs = listOf(pack(0, "fr_FR", 4), pack(1, "de_DE", 3), pack(2, "de_DE", 4))
        update(severalPacks = true, german(5), german(5, "fr_FR"))
        assertEquals(listOf(2), watch.removed.map { it.slot })
        assertEquals(listOf(german(5).displayName()), watch.installs)
    }

    @Test
    fun twoPacksThatLookTheSameAreLeftAlone() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.packs = listOf(pack(0, "de_DE", 4), pack(1, "de_DE", 4))
        update(severalPacks = true)
        assertUntouched()
    }

    @Test
    fun aPackTheWatchWillNotRemoveIsNotAddedTwice() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.packs = listOf(pack(0, "de_DE", 4))
        watch.removes = false
        update(severalPacks = true)
        assertTrue(watch.installs.isEmpty())
        assertFalse(downloads.any { it.exists() })
    }

    @Test
    fun anInstallThatFailedOrNeverStartedLeavesNoNote() = runTest {
        for (severalPacks in listOf(false, true)) {
            origin.installedFromFile(id)
            origin.installedFromList(id, german(4), severalPacks)
            watch.installed = installed("de_DE", 4)
            watch.packs = listOf(pack(0, "de_DE", 4))
            watch.confirms = false
            val before = watch.installs.size
            update(severalPacks)
            assertEquals(before + 1, watch.installs.size)
            assertFalse(origin.isFromList(id, "de_DE", 5))
            assertTrue(origin.isFromList(id, "de_DE", 4))
            watch.confirms = true
            update(severalPacks)
            assertTrue(origin.isFromList(id, "de_DE", 5))
        }
    }

    @Test
    fun aFileInstalledWhileTheOldPackIsRemovedLeavesNoNote() = runTest {
        origin.installedFromList(id, german(4), severalPacks = true)
        watch.packs = listOf(pack(0, "de_DE", 4))
        watch.whileRemoving = {
            origin.installedFromFile(id)
            watch.installLanguagePack(Path("file.pbl"), "From a file") { origin.installedFromFile(id) }
        }
        update(severalPacks = true)
        assertEquals(listOf("From a file"), watch.installs)
        assertFalse(origin.isFromList(id, "de_DE", 4) || origin.isFromList(id, "de_DE", 5))
    }

    @Test
    fun onAWatchForOnePackOnlyTheLastOneIsNoted() = runTest {
        origin.installedFromList(id, german(4), severalPacks = false)
        origin.installedFromList(id, german(5, "fr_FR"), severalPacks = false)
        assertFalse(origin.isFromList(id, "de_DE", 4))
        assertTrue(origin.isFromList(id, "fr_FR", 5))
    }

    @Test
    fun aRenamedLocaleKeepsItsNote() = runTest {
        origin.installedFromList(id, german(4, "zh_Hant"), severalPacks = true)
        assertTrue(LanguagePackOrigin(settings).isFromList(id, "zh_TW", 4))
        assertFalse(origin.isFromList(id, "zh_TW", 5))
    }

    private fun assertUntouched() {
        assertTrue(watch.installs.isEmpty())
        assertTrue(watch.removed.isEmpty())
    }

    private fun german(version: Int, locale: String = "de_DE") = PublishedLanguagePack(
        locale = locale, name = "German", nativeName = "Deutsch", version = version,
        updatedAt = "2026-09-1${version}T17:28:12+02:00",
        url = "https://github.com/coredevices/pebbleos-translations/releases/download/packs-test/$locale.pbl",
        sha256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        size = 3, translatedStrings = 753, totalStrings = 777,
        translationUrl = "https://translate.repebble.com/projects/pebbleos/watch/",
    ).asLanguagePack()

    // Only libpebble3 can construct these.
    private fun installed(locale: String, version: Int) =
        InstalledLanguagePack::class.java.getDeclaredConstructor(String::class.java, Int::class.java)
            .newInstance(locale, version)

    private fun pack(slot: Int, locale: String, version: Int) = WatchLanguagePack::class.java.getDeclaredConstructor(
        Int::class.java, String::class.java, String::class.java, Int::class.java,
        Boolean::class.java, Boolean::class.java, Boolean::class.java,
    ).newInstance(slot, locale, "Deutsch", version, true, true, slot == 0)

    private inner class FakeWatch : ConnectedPebble.Language {
        val installs = mutableListOf<String>()
        val removed = mutableListOf<WatchLanguagePack>()
        var removes = true
        var confirms = true
        var whileRemoving: suspend () -> Unit = {}
        private var running: (suspend () -> Unit)? = null
        var state: LanguagePackInstallState = LanguagePackInstallState.Idle()
        var installed: InstalledLanguagePack? = null
        var packs = emptyList<WatchLanguagePack>()

        override val languagePackInstallState get() = state
        override val installedLanguagePack get() = installed
        override suspend fun setActiveLanguage(pack: WatchLanguagePack?): Boolean = error("not used")
        override suspend fun listLanguagePacks() = packs
        override suspend fun removeLanguagePack(pack: WatchLanguagePack): Boolean {
            if (removes) removed += pack
            whileRemoving()
            return removes
        }
        /** Like the installer, it ignores an install while another one is running. */
        override fun installLanguagePack(path: Path, name: String, activate: Boolean, onInstalled: suspend () -> Unit) {
            if (running != null) return
            installs += name
            running = onInstalled
        }
        suspend fun confirm() {
            if (confirms) running?.invoke()
            running = null
        }
        override fun installLanguagePack(url: String, name: String, activate: Boolean): Unit = error("not used")
    }
}
