package io.rebble.libpebblecommon.locker

import android.content.Context
import com.russhwolf.settings.MapSettings
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.rebble.libpebblecommon.*
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.WatchManager
import io.rebble.libpebblecommon.database.dao.TimelinePinRealDao
import io.rebble.libpebblecommon.database.dao.TimelineReminderRealDao
import io.rebble.libpebblecommon.permissions.FakePermissionDao
import io.rebble.libpebblecommon.permissions.permissions
import io.rebble.libpebblecommon.plugin.PluginPermissions.SHOW_NOTIFICATIONS
import io.rebble.libpebblecommon.web.*
import io.rebble.libpebblecommon.connection.WebServices
import io.rebble.libpebblecommon.disk.pbw.toLockerEntry
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.async
import kotlinx.coroutines.yield
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.withTimeout
import kotlinx.io.buffered
import kotlinx.io.files.SystemFileSystem
import io.rebble.libpebblecommon.database.dao.LockerEntryRealDao
import io.rebble.libpebblecommon.database.entity.LockerEntry
import io.rebble.libpebblecommon.database.entity.LockerEntryAppstoreData
import io.rebble.libpebblecommon.disk.pbw.PbwApp
import io.rebble.libpebblecommon.updates.*
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.io.files.Path
import org.mockito.Mockito.*
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.uuid.Uuid
import kotlin.test.*

class ReleaseContentTest {
    private fun contentTest(block: suspend CoroutineScope.() -> Unit) = runBlocking { withTimeout(15_000, block) }
    private val id = Uuid.parse("00000000-0000-0000-0000-000000000001")
    private val newMetadata = """, "manifestVersion":2, "plugin":{"script":"new.js"}, "configPage":"new.html", "usesPermissions":["Location"]"""
    private fun storeApp() = io.rebble.libpebblecommon.web.LockerEntry(
        id = "store", uuid = id.toString(), title = "Dialer for Pebble", type = "watchapp",
        category = "Tools", version = "2", hearts = 0, isConfigurable = false, isTimelineEnabled = false,
        links = LockerEntryLinks("", "", ""), developer = LockerEntryDeveloper("author", "Example", ""),
        hardwarePlatforms = emptyList(), compatibility = mock(LockerEntryCompatibility::class.java),
        companions = LockerEntryCompanions(null, null), pbw = LockerEntryPBW("https://store.example/app.pbw", 0, "2"),
    )
    private fun app(version: String) = LockerEntry(id, version, "Dialer for Pebble", "watchapp", "Example", false,
        version, appstoreData = LockerEntryAppstoreData(0, "author", false, "", "", "https://store.example/app.pbw", null), platforms = emptyList())
    private fun bytes(version: String, uuid: Uuid = id, metadata: String = ""): ByteArray {
        val out = ByteArrayOutputStream()
        ZipOutputStream(out).use {
            it.putNextEntry(ZipEntry("appinfo.json"))
            it.write("""{"uuid":"$uuid","shortName":"Dialer","longName":"Dialer","companyName":"Example","versionLabel":"$version","watchapp":{"watchface":false},"appKeys":{},"resources":{"media":[]}$metadata}""".toByteArray())
            if (metadata.isNotEmpty()) {
                it.closeEntry()
                it.putNextEntry(ZipEntry("new.js"))
                it.write("const version = 2;".toByteArray())
                it.closeEntry()
                it.putNextEntry(ZipEntry("new.html"))
                it.write("<p>Settings</p>".toByteArray())
            }
        }
        return out.toByteArray()
    }
    private inner class Fixture : AutoCloseable {
        val directory = kotlin.io.path.createTempDirectory("content").toFile()
        val settings = MapSettings()
        var consent = UpdateConsent(settings)
        val updateLock = Mutex()
        var selected: LockerEntry? = app("1")
        var beforePublish: (LockerEntry) -> Unit = {}
        val permissionDao = FakePermissionDao()
        val permissions = permissions(permissionDao)
        val dao = mock(LockerEntryRealDao::class.java) { call ->
            when {
                call.method.name.startsWith("getEntry") -> selected
                call.method.name == "getAll" -> listOfNotNull(selected)
                call.method.name.startsWith("getAll") -> emptyList<Any>()
                call.method.name == "installUpdate" -> {
                    // Run the DAO body and model Room's rollback for these in-memory rows.
                    val previous = selected
                    val answers = permissionDao.rows.value
                    try {
                        call.callRealMethod()
                    } catch (failure: Throwable) {
                        selected = previous
                        permissionDao.rows.value = answers
                        throw failure
                    }
                }
                call.method.name == "insertOrReplaceAndOrder" && call.arguments[0] is LockerEntry -> {
                    val entry = call.arguments[0] as LockerEntry
                    beforePublish(entry)
                    selected = entry
                    Unit
                }
                call.method.name.startsWith("markForDeletion") -> { selected = null; Unit }
                else -> RETURNS_DEFAULTS.answer(call)
            }
        }
        val watches = mock(WatchManager::class.java)
        val webServices = mock(WebServices::class.java)
        val context = mock(Context::class.java).also {
            `when`(it.filesDir).thenReturn(directory)
            `when`(it.cacheDir).thenReturn(directory)
        }
        var response = bytes("1")
        var downloadGate: CompletableDeferred<Unit>? = null
        val downloadStarted = CompletableDeferred<Unit>()
        val client = HttpClient(MockEngine {
            downloadStarted.complete(Unit)
            withTimeout(5000) { downloadGate?.await() }
            respond(response)
        })
        val cache = StaticLockerPBWCache(AppContext(context), client, ErrorTracker())
        val locker = mock(Locker::class.java, CALLS_REAL_METHODS)
        init {
            for ((name, value) in listOf("lockerEntryDao" to dao, "settings" to settings, "updateConsent" to consent,
                "clock" to kotlin.time.Clock.System, "updateFiles" to AppUpdateFiles(AppContext(context)),
                "lockerPBWCache" to cache, "appUpdateLock" to updateLock,
                "permissions" to permissions, "appPermissionDao" to permissionDao,
                "watchManager" to watches, "webServices" to webServices,
                "timelinePinDao" to mock(TimelinePinRealDao::class.java),
                "timelineReminderDao" to mock(TimelineReminderRealDao::class.java),
                "config" to WatchConfigFlow(MutableStateFlow(LibPebbleConfig())))) {
                Locker::class.java.getDeclaredField(name).apply { isAccessible = true }.set(locker, value)
            }
        }
        suspend fun offer(candidate: LockerEntry): PendingUpdate {
            val previous = requireNotNull(selected)
            val request = requireNotNull(appUpdateRequest(previous, candidate)).copy(
                retryPayload = kotlinx.serialization.json.Json.encodeToString(StoreUpdatePayload(previous, candidate)))
            consent.offer(request) {}
            resume()
            return request
        }
        suspend fun restart() {
            consent = UpdateConsent(settings)
            Locker::class.java.getDeclaredField("updateConsent").apply { isAccessible = true }.set(locker, consent)
            resume()
        }
        private suspend fun resume() {
            val resume = Locker::class.java.getDeclaredMethod("resumePendingFileUpdates", kotlin.coroutines.Continuation::class.java)
            resume.isAccessible = true
            kotlin.coroutines.intrinsics.suspendCoroutineUninterceptedOrReturn<Unit> { resume.invoke(locker, it) }
        }
        suspend fun cacheInstalled(): File {
            val installed = requireNotNull(selected)
            val file = File(directory, "installed.pbw").apply { writeBytes(bytes(installed.version)) }
            SystemFileSystem.source(Path(file.path)).buffered().use { cache.addPBWFileForApp(id, installed.version, it) }
            val cached = requireNotNull(cache.cachedPBWFileForApp(id, installed.version))
            locker.rememberAppDigest(installed, cached)
            permissions.setDecisions(id, mapOf(SHOW_NOTIFICATIONS to false, "Location" to true))
            return File(cached.toString())
        }
        suspend fun setupRemoval() {
            `when`(watches.watches).thenReturn(MutableStateFlow(emptyList()))
            `when`(webServices.removeFromLocker(id)).thenReturn(true)
        }
        override fun close() { client.close(); directory.deleteRecursively() }
    }

    @Test fun cacheWriteFailureKeepsInstalledAppAndPermissionAnswersForRetry() = contentTest {
        Fixture().use { f ->
            val installed = f.cacheInstalled()
            val original = installed.readBytes()
            val answers = f.permissionDao.rows.value
            val blocked = File(installed.parentFile, "${id}_2.pbw")
            assertTrue(blocked.mkdir())
            f.response = bytes("2", metadata = newMetadata)
            f.locker.addAppToLocker(storeApp(), mapOf(SHOW_NOTIFICATIONS to true))
            val request = f.consent.pending.value.single()
            assertFailsWith<kotlinx.io.IOException> { f.consent.approve(request) }
            assertEquals(app("1"), f.selected)
            assertContentEquals(original, installed.readBytes())
            assertEquals(answers, f.permissionDao.rows.value)
            assertNotNull(f.locker.acceptedAppDigest(app("2")), "A retry must still check the first download")
            assertEquals(listOf(request), f.consent.pending.value)
            assertTrue(request.id in f.consent.approved.value)
            assertTrue(blocked.delete())
            assertTrue(f.consent.approve(request))
            assertEquals("2", f.selected?.version)
            assertTrue(f.consent.pending.value.isEmpty())
        }
    }

    @Test fun failedRowWriteRestoresSameVersionFileDigestAndPermissions() = contentTest {
        Fixture().use { f ->
            val installed = f.cacheInstalled()
            val original = installed.readBytes()
            val digest = f.locker.acceptedAppDigest(app("1"))
            val answers = f.permissionDao.rows.value
            val changed = File(f.directory, "changed.pbw").apply { writeBytes(bytes("1", metadata = newMetadata)) }
            f.locker.offerChangedDownload(app("1"), Path(changed.path))
            val request = f.consent.pending.value.single()
            f.beforePublish = { error("Row write failed") }
            assertEquals("Row write failed", assertFailsWith<IllegalStateException> { f.consent.approve(request) }.message)
            assertEquals(app("1"), f.selected)
            assertContentEquals(original, installed.readBytes())
            assertEquals(digest, f.locker.acceptedAppDigest(app("1")))
            assertEquals(answers, f.permissionDao.rows.value)
            assertEquals(listOf(request), f.consent.pending.value)
            assertTrue(request.id in f.consent.approved.value)
            f.beforePublish = {}
            assertTrue(f.consent.approve(request))
            assertContentEquals(changed.readBytes(), installed.readBytes())
            assertEquals(request.fileDigest, f.locker.acceptedAppDigest(app("1")))
            assertTrue(f.consent.pending.value.isEmpty())
        }
    }

    @Test fun tryAgainAfterReorderingAndRefreshingUsesTheSameApproval() = contentTest {
        Fixture().use { f ->
            val refresh = LockerModelWrapper(LockerModel(listOf(storeApp())), emptySet())
            f.locker.update(refresh)
            val request = f.consent.pending.value.single()
            f.response = bytes("2", Uuid.random())
            assertFailsWith<IllegalStateException> { f.consent.approve(request) }
            f.selected = app("1").copy(orderIndex = 7)
            f.locker.update(refresh)
            assertEquals(listOf(request), f.consent.pending.value)
            f.response = bytes("2")
            assertTrue(f.consent.approve(request))
            assertEquals("2", f.selected?.version)
            assertEquals(7, f.selected?.orderIndex)
            assertTrue(f.consent.pending.value.isEmpty())
        }
    }

    @Test fun afterAnInterruptionTryAgainRepeatsTheWholeUpdate() = contentTest {
        for (version in listOf("1", "2")) for (committed in listOf(false, true)) Fixture().use { f ->
            val installed = f.cacheInstalled()
            f.response = bytes(version, metadata = newMetadata)
            val changed = File(f.directory, "changed.pbw").apply { writeBytes(f.response) }
            if (version == "1") f.locker.offerChangedDownload(app("1"), Path(changed.path)) else f.offer(app("2"))
            val request = f.consent.pending.value.single()
            val answers = f.permissionDao.rows.value
            var decisions = ""
            f.beforePublish = { decisions = f.settings.getString("orb.update_decisions", "") }
            assertTrue(f.consent.approve(request))
            val published = assertNotNull(f.selected)
            // Killed after the new file was in place, before or after the row and the permissions were stored.
            f.settings.putString("orb.update_decisions", decisions)
            if (!committed) {
                f.selected = app("1")
                f.permissionDao.rows.value = answers
            }
            f.beforePublish = {}
            f.restart()
            assertEquals(listOf(request), f.consent.pending.value)
            assertTrue(request.id in f.consent.approved.value)
            assertTrue(f.consent.approve(request))
            assertEquals(published, f.selected)
            assertEquals(listOf("Location"), f.permissionDao.rows.value.values.filter { it.declared }.map { it.permission })
            assertContentEquals(f.response, File(assertNotNull(f.cache.cachedPBWFileForApp(id, version)).toString()).readBytes())
            assertTrue(f.consent.pending.value.isEmpty())
            assertTrue(UpdateConsent(f.settings).pending.value.isEmpty())
            assertTrue(installed.parentFile.list().orEmpty().none { it.startsWith("download-") })
        }
    }

    @Test fun theInstalledFileIsNeverMissingDuringAReplacement() = contentTest {
        Fixture().use { f ->
            val installed = f.cacheInstalled()
            val changed = File(f.directory, "changed.pbw").apply { writeBytes(bytes("1", metadata = newMetadata)) }
            val before = installed.readBytes()
            // The new file cannot be moved into place. The installed one must not have been moved away for it.
            assertFailsWith<kotlinx.io.IOException> { f.cache.cacheUpdate(app("1"), Path(f.directory.path, "missing.pbw")) {} }
            assertContentEquals(before, installed.readBytes())
            f.cache.cacheUpdate(app("1"), Path(changed.path)) { assertTrue(installed.isFile) }
            assertTrue(installed.isFile)
        }
    }

    @Test fun approvedStoreFileRecordsMetadataAndPermissionsBeforePublication() = contentTest {
        Fixture().use { f ->
            f.selected = app("1").copy(pluginManifest = "old.js", configPage = "old.html")
            f.response = bytes("2", metadata = newMetadata)
            val request = f.offer(f.selected!!.copy(version = "2", pbwVersionCode = "2"))
            var published = 0
            f.beforePublish = { entry ->
                assertTrue(f.updateLock.isLocked)
                assertEquals("new.html", entry.configPage)
                assertTrue(requireNotNull(entry.pluginManifest).contains("new.js"))
                assertEquals(2, entry.manifestVersion)
                assertEquals(listOf("Location"), f.permissionDao.rows.value.values.filter { it.declared }.map { it.permission })
                published++
            }
            assertTrue(f.consent.approve(request))
            assertEquals(1, published)
        }
    }

    @Test fun removalUsesThePublicationLock() = contentTest {
        Fixture().use { f ->
            f.setupRemoval()
            f.updateLock.lock()
            val removal = async { f.locker.removeApp(id) }
            yield()
            try {
                assertFalse(removal.isCompleted, "Removal must acquire the publication lock")
                assertNotNull(f.selected)
            } finally { f.updateLock.unlock() }
            assertTrue(removal.await())
        }
    }

    @Test fun removalDuringApprovedDownloadReturnsAndCannotResurrectTheApp() = contentTest {
        Fixture().use { f ->
            f.setupRemoval()
            f.downloadGate = CompletableDeferred()
            val request = f.offer(app("2"))
            val approval = async { runCatching { f.consent.approve(request) } }
            withTimeout(5000) { f.downloadStarted.await() }
            try {
                assertEquals(true, withTimeoutOrNull(2000) { f.locker.removeApp(id) }, "Removal must not wait for the download")
                assertNull(f.selected)
            } finally { f.downloadGate!!.complete(Unit) }
            assertTrue(approval.await().isFailure, "The removed row cannot be republished")
            assertNull(f.selected)
            assertNull(f.cache.cachedPBWFileForApp(id, "2"))
            assertTrue(f.consent.pending.value.isEmpty())
        }
    }

    @Test fun approvalForgottenDuringDownloadCannotPublish() = contentTest {
        Fixture().use { f ->
            f.downloadGate = CompletableDeferred()
            val request = f.offer(app("2"))
            val approval = async { runCatching { f.consent.approve(request) } }
            withTimeout(5000) { f.downloadStarted.await() }
            f.consent.forget(request.target)
            f.downloadGate!!.complete(Unit)
            assertTrue(approval.await().isFailure)
            assertEquals("1", f.selected?.version)
            assertNull(f.cache.cachedPBWFileForApp(id, "2"))
        }
    }

    @Test fun identicalOrb1SideloadLearnsCachedDigestWithoutAQuestion() = contentTest {
        Fixture().use { f ->
            val file = File(f.directory, "orb1-sideload.pbw").apply { writeBytes(bytes("1.0")) }
            val pbw = PbwApp(Path(file.path))
            f.selected = pbw.toLockerEntry(kotlin.time.Clock.System.now(), 0)
            SystemFileSystem.source(Path(file.path)).buffered().use { f.cache.addPBWFileForApp(id, "1.0", it) }
            assertNull(f.locker.acceptedAppDigest(f.selected!!))
            assertTrue(f.locker.sideloadApp(pbw, loadOnWatch = false))
            assertTrue(f.consent.pending.value.isEmpty(), "Identical bytes need no approval")
            assertEquals(appFileDigest(pbw), f.locker.acceptedAppDigest(f.selected!!))
        }
    }

    @Test fun interruptedPreparationKeepsItsDigestAndAcceptedBytes() = contentTest {
        Fixture().use { f ->
            `when`(f.dao.getEntry(id)).thenReturn(app("1"))
            f.cache.prepareAcceptedUpdate(app("2"), f.locker)
            val accepted = assertNotNull(f.cache.cachedPBWFileForApp(id, "2"))
            val before = File(accepted.toString()).readBytes()
            val digest = f.locker.acceptedAppDigest(app("2"))
            f.response = bytes("different")
            assertFailsWith<IllegalStateException> { f.cache.prepareAcceptedUpdate(app("2"), f.locker) }
            assertContentEquals(before, File(accepted.toString()).readBytes())
            assertEquals(digest, f.locker.acceptedAppDigest(app("2")))
            val request = f.consent.pending.value.single()
            assertNotNull(request.fileDigest)
            assertFalse(request.id in f.consent.approved.value)
            val payload = kotlinx.serialization.json.Json.decodeFromString<StoreUpdatePayload>(request.retryPayload!!)
            assertEquals(app("2").appstoreData, payload.candidate.appstoreData)
            assertTrue(f.consent.approve(request))
            assertEquals("different", PbwApp(accepted).info.versionLabel)
            assertTrue(f.consent.pending.value.isEmpty())
        }
    }

    @Test fun anOrb1DownloadWithoutADigestIsAcceptedOnceAndThenChecked() = contentTest {
        Fixture().use { f ->
            `when`(f.dao.getEntry(id)).thenReturn(app("1"))
            val file = File(f.directory, "orb1.pbw").apply { writeBytes(bytes("1.0-rbl1")) }
            val fingerprint = appUpdateFingerprint(app("1"))
            f.locker.validateDownloadedApp(id, "1", Path(file.path), fingerprint)
            assertNotNull(f.locker.acceptedAppDigest(app("1")))
            file.writeBytes(bytes("new"))
            assertFailsWith<IllegalStateException> { f.locker.validateDownloadedApp(id, "1", Path(file.path), fingerprint) }
            assertTrue(f.consent.pending.value.single().reinstall)
            assertTrue(f.consent.approve(f.consent.pending.value.single()))
            assertEquals("new", PbwApp(assertNotNull(f.cache.cachedPBWFileForApp(id, "1"))).info.versionLabel)
        }
    }

    @Test fun wrongUuidIsRefusedEvenWithNoDigest() = contentTest {
        Fixture().use { f ->
            f.response = bytes("1", Uuid.random())
            assertFailsWith<IllegalStateException> { f.cache.prepareAcceptedUpdate(app("1"), f.locker) }
            assertNull(f.locker.acceptedAppDigest(app("1")))
            assertTrue(f.consent.pending.value.isEmpty())
        }
    }

    @Test fun failedInstallKeepsTryAgainAndConsumesOnlyOnSuccess() = contentTest {
        val settings = MapSettings()
        var consent = UpdateConsent(settings)
        val request = appUpdateRequest(app("1"), app("2"))!!
        consent.offer(request) { error("Offline") }
        assertFailsWith<IllegalStateException> { consent.approve(request) }
        consent = UpdateConsent(settings)
        assertEquals(listOf(request), consent.pending.value)
        assertTrue(request.id in consent.approved.value)
        consent.rebind(request) { consent.installed(request) }
        assertTrue(consent.approve(request))
        assertTrue(UpdateConsent(settings).pending.value.isEmpty())
    }

    @Test fun sideloadedBytesUseUuidAndDigestWithoutStoreMetadata() = contentTest {
        Fixture().use { f ->
            val selected = app("1").copy(sideloaded = true, appstoreData = null)
            `when`(f.dao.getEntry(id)).thenReturn(selected)
            val file = File(f.directory, "sideload.pbw").apply { writeBytes(bytes("1.0")) }
            f.locker.validateDownloadedApp(id, "1", Path(file.path), appUpdateFingerprint(selected))
            val digest = f.locker.acceptedAppDigest(selected)
            assertTrue(downloadedAppMatches(selected, PbwApp(Path(file.path)), digest))
            file.writeBytes(bytes("2.0"))
            assertFalse(downloadedAppMatches(selected, PbwApp(Path(file.path)), digest))
        }
    }
}
