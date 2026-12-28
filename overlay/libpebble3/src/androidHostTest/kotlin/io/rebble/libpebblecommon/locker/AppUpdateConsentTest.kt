package io.rebble.libpebblecommon.locker

import com.russhwolf.settings.MapSettings
import io.rebble.libpebblecommon.database.entity.LockerEntry
import io.rebble.libpebblecommon.database.entity.LockerEntryAppstoreData
import io.rebble.libpebblecommon.updates.UpdateConsent
import io.rebble.libpebblecommon.updates.UpdateKind
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertFailsWith
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.uuid.Uuid

class AppUpdateConsentTest {
    private val id = Uuid.parse("00000000-0000-0000-0000-000000000001")
    private val old = app("1.0")

    @Test fun theFirstInstallAndUnchangedReleaseNeedNoUpdateQuestion() {
        assertNull(appUpdateRequest(null, old))
        assertNotNull(appUpdateRequest(old, old.copy(title = "A new title")))
        assertNull(appUpdateRequest(old.copy(systemApp = true), app("2.0")))
    }

    @Test fun appsAndFacesKeepTheInstalledVersionUntilAnAnswer() = runTest {
        for (type in listOf("watchapp", "watchface")) {
            val previous = old.copy(type = type)
            val next = app("2.0").copy(type = type)
            var installed = previous
            val consent = UpdateConsent(MapSettings())
            val request = assertNotNull(appUpdateRequest(previous, next))
            assertEquals(if (type == "watchface") UpdateKind.Watchface else UpdateKind.Watchapp, request.kind)
            assertFalse(consent.offer(request) { installed = next; consent.installed(request) })
            assertEquals(previous, installed)
            assertEquals(listOf(request), consent.pending.value)
            assertTrue(consent.approve(request))
            assertEquals(next, installed)
            assertTrue(consent.pending.value.isEmpty())
        }
    }

    @Test fun notNowSurvivesRestartAndDoesNotReplaceTheOldRelease() = runTest {
        val settings = MapSettings()
        val next = app("2.0")
        val request = assertNotNull(appUpdateRequest(old, next))
        var installed = old
        val first = UpdateConsent(settings)
        assertFalse(first.offer(request) { installed = next })
        first.defer(request)
        val restarted = UpdateConsent(settings)
        assertEquals(listOf(request), restarted.pending.value)
        repeat(4) { assertFalse(restarted.offer(request) { installed = next }) }
        assertEquals(old, installed)
        assertEquals(1, restarted.pending.value.size)
        assertTrue(restarted.approve(request))
        assertEquals(next, installed)
    }

    @Test fun theAnswerAppliesOnceToTheExactCandidate() = runTest {
        val settings = MapSettings()
        val consent = UpdateConsent(settings)
        val request = assertNotNull(appUpdateRequest(old, app("2.0")))
        var installs = 0
        assertFalse(consent.offer(request) { installs++; consent.installed(request) })
        assertTrue(consent.approve(request))
        assertFalse(consent.approve(request))
        assertEquals(1, installs)
        assertFalse(UpdateConsent(settings).offer(request) { installs++ })
        assertEquals(1, installs)
        val later = assertNotNull(appUpdateRequest(app("2.0"), app("3.0")))
        assertFalse(UpdateConsent(settings).offer(later) { installs++ })
    }

    @Test fun aReplacedCandidateInvalidatesAnOpenQuestion() = runTest {
        val consent = UpdateConsent(MapSettings())
        val first = assertNotNull(appUpdateRequest(old, app("2.0")))
        val second = assertNotNull(appUpdateRequest(old, app("3.0")))
        var installs = 0
        consent.offer(first) { installs++ }
        consent.offer(second) { installs++ }
        assertFalse(consent.approve(first))
        assertEquals(0, installs)
        assertEquals(listOf(second), consent.pending.value)
    }

    @Test fun anEarlierAnswerCannotReplaceADifferentInstalledRelease() = runTest {
        val consent = UpdateConsent(MapSettings())
        val approved = assertNotNull(appUpdateRequest(old, app("2.0")))
        consent.offer(approved) { consent.installed(approved) }
        assertTrue(consent.approve(approved))
        val rollback = assertNotNull(appUpdateRequest(app("3.0"), app("2.0")))
        assertNotEquals(approved.id, rollback.id)
        assertFalse(consent.offer(rollback) { error("No answer was given for this replacement") })
    }

    @Test fun aRenamedCandidateNeedsItsOwnAnswer() = runTest {
        val consent = UpdateConsent(MapSettings())
        val next = app("2.0")
        val request = assertNotNull(appUpdateRequest(old, next))
        consent.offer(request) { consent.installed(request) }
        assertTrue(consent.approve(request))
        val renamed = assertNotNull(appUpdateRequest(old, next.copy(title = "Renamed")))
        assertNotEquals(request.id, renamed.id)
        assertFalse(consent.offer(renamed) {})
        assertEquals(listOf(renamed), consent.pending.value)
    }

    @Test fun anAnswerForOneFileDoesNotApproveDifferentBytesOrAStoreReplacement() {
        val next = app("2.0")
        val first = assertNotNull(appUpdateRequest(old, next, "a".repeat(64)))
        val second = assertNotNull(appUpdateRequest(old, next, "b".repeat(64)))
        assertNotEquals(first.id, second.id)
        val otherUrl = next.copy(appstoreData = requireNotNull(next.appstoreData).copy(pbwLink = "https://store.example/other.pbw"))
        assertNotEquals(appUpdateRequest(old, next)?.id, appUpdateRequest(old, otherUrl)?.id)
        assertNotEquals(appUpdateRequest(old, next)?.id, appUpdateRequest(old, next.copy(pbwVersionCode = "3"))?.id)
    }

    @Test fun changedRuntimeMetadataNeedsAnAnswerEvenWhenTheVersionIsUnchanged() {
        val installed = old.copy(pluginManifest = "first.js", configPage = "settings.html")
        for (changed in listOf(
            installed.copy(pluginManifest = "second.js"),
            installed.copy(configPage = "other.html"),
            installed.copy(manifestVersion = 2),
            installed.copy(capabilities = listOf("location")),
        )) {
            assertNotNull(appUpdateRequest(installed, changed))
            assertNotEquals(appUpdateFingerprint(installed), appUpdateFingerprint(changed))
        }
    }

    @Test fun aStaleDownloadCannotPublishForADifferentReleaseWithTheSameVersion() {
        val expected = selectedAppFingerprint(old, old.version)
        val replacement = old.copy(appstoreData = requireNotNull(old.appstoreData).copy(pbwLink = "https://store.example/replacement.pbw"))
        assertEquals(expected, selectedAppFingerprint(old, old.version, expected))
        assertFailsWith<IllegalStateException> { selectedAppFingerprint(replacement, old.version, expected) }
        assertFailsWith<IllegalStateException> { selectedAppFingerprint(null, old.version, expected) }
    }

    @Test fun deferredPermissionAnswersKeepTheirOriginalTime() {
        val options = SideloadUpdateOptions(false, mapOf("internet" to true, "location" to null), 17)
        val restored = Json.decodeFromString<SideloadUpdateOptions>(Json.encodeToString(options))
        val answers = updatePermissionAnswers(restored.granted, restored.decidedAtMs)
        assertEquals(17L, answers.getValue("internet").decidedAtMs)
        assertFalse("location" in answers)
        val first = appUpdateRequest(old, app("2.0"), "a".repeat(64), Json.encodeToString(options))
        val later = appUpdateRequest(old, app("2.0"), "a".repeat(64), Json.encodeToString(options.copy(decidedAtMs = 30)))
        assertEquals(first?.id, later?.id)
    }

    @Test fun removalClearsTheAnswerForTheRemovedApp() = runTest {
        val consent = UpdateConsent(MapSettings())
        val request = assertNotNull(appUpdateRequest(old, app("2.0")))
        consent.offer(request) { consent.installed(request) }
        consent.approve(request)
        consent.forget(request.target)
        assertFalse(consent.offer(request) {})
    }

    @Test fun approvalBeforeAConnectionSurvivesRestart() = runTest {
        val settings = MapSettings()
        val request = assertNotNull(appUpdateRequest(old, app("2.0")))
        UpdateConsent(settings).offer(request) {}
        assertFalse(UpdateConsent(settings).approve(request))
        assertTrue(UpdateConsent(settings).offer(request) {})
    }

    private fun app(version: String) = LockerEntry(
        id = id, version = version, title = "Example", type = "watchapp", developerName = "Example",
        configurable = false, pbwVersionCode = version, platforms = emptyList(),
        appstoreData = LockerEntryAppstoreData(0, "author", false, "", "", "https://store.example/$version.pbw", null),
    )
}
