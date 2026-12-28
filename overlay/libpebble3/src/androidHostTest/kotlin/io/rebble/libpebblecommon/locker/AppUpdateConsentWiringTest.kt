package io.rebble.libpebblecommon.locker

import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

class AppUpdateConsentWiringTest {
    private val locker = File("src/commonMain/kotlin/io/rebble/libpebblecommon/locker/Locker.kt").readText()

    @Test fun lockerSyncKeepsTheInstalledEntryUntilTheUpdateIsAccepted() {
        val sync = locker.substringAfter("suspend fun update(locker:").substringBefore("private suspend fun deleteAppData")
        val offer = sync.indexOf("offerAppUpdate(existing, newWithExistingLocalProps)")
        assertTrue(offer >= 0, "A changed installed entry needs an update decision")
        assertTrue(offer < sync.indexOf("lockerEntryDao.insertOrReplaceAndOrder(toInsert"))
    }

    @Test fun directStoreReplacementUsesTheSameUpdateDecision() {
        val add = locker.substringAfter("override suspend fun addAppToLocker(").substringBefore("override suspend fun addAppsToLocker(")
        val offer = add.indexOf("offerAppUpdate(")
        assertTrue(offer >= 0, "Adding an existing app must also check for an update")
        assertTrue(offer < add.indexOf("lockerEntryDao.insertOrReplaceAndOrder("))
    }

    @Test fun anUnapprovedVersionCannotReplaceTheCachedFileOnLaunch() {
        val fetch = locker.substringAfter("suspend fun getPBWFileForApp(").substringBefore("fun cachedPBWFileForApp(")
        val check = fetch.indexOf("locker.checkAppVersion(appId, version)")
        assertTrue(check >= 0, "The file loader must verify the selected version")
        assertTrue(check < fetch.indexOf("pathForApp(appId, version)"))
    }

    @Test fun cacheCleanupPreservesAppsWithAnUnansweredUpdate() {
        val cleanup = locker.substringAfter("private suspend fun performCacheCleanup()").substringBefore("suspend fun prefetchStaleAppUpdates()")
        assertTrue("updateConsent.pending.value" in cleanup)
        assertTrue("filterNot" in cleanup)
        assertTrue(cleanup.indexOf("filterNot") < cleanup.indexOf("lockerPBWCache.cleanupCache(entries)"))
    }

    @Test fun downloadsArePublishedOnlyForTheStillSelectedCandidate() {
        val fetch = locker.substringAfter("suspend fun getPBWFileForApp(").substringBefore("fun cachedPBWFileForApp(")
        assertTrue("locker.publishAppFile(appId, version, selectedFingerprint)" in fetch)
        assertTrue("SystemFileSystem.atomicMove(fetched, pbwPath)" in fetch)
        val publish = locker.substringAfter("suspend fun publishAppFile(").substringBefore("private suspend fun resumePendingFileUpdates")
        assertTrue(publish.indexOf("checkAppVersion(id, version, expected)") < publish.indexOf("publish()"))
        assertTrue("val pbwPath = temporaryPbwPath()" in locker)
    }
}
