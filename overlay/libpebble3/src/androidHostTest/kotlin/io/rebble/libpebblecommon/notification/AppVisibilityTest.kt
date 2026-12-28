package io.rebble.libpebblecommon.notification

import android.content.pm.ApplicationInfo
import io.rebble.libpebblecommon.database.MillisecondInstant
import io.rebble.libpebblecommon.database.entity.MuteState
import io.rebble.libpebblecommon.database.entity.NotificationAppItem
import io.rebble.libpebblecommon.io.rebble.libpebblecommon.notification.MissingApps
import io.rebble.libpebblecommon.io.rebble.libpebblecommon.notification.isSystemApp
import io.rebble.libpebblecommon.io.rebble.libpebblecommon.notification.mergedWithOsApp
import io.rebble.libpebblecommon.io.rebble.libpebblecommon.notification.missingApps
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.time.Instant

/** The notification app list without the permission to see every installed app. */
class AppVisibilityTest {
    private val launcherApp = app("com.example.chat", autoAdded = false)
    private val muted = app("com.example.service", autoAdded = false).copy(muteState = MuteState.Always)
    private val otherProfile = app("com.example.work", autoAdded = true)

    @Test
    fun theFirstSyncAfterTheUpdateDeletesNoSettings() {
        assertEquals(
            MissingApps(delete = emptyList(), keep = listOf(muted.copy(autoAdded = true))),
            missingApps(listOf(muted, otherProfile), firstNarrowSync = true),
        )
    }

    @Test
    fun anotherPebbleAppThatIsGoneIsForgottenAtOnce() {
        val core = app("coredevices.coreapp", autoAdded = false)
        assertEquals(MissingApps(delete = listOf(core), keep = emptyList()), missingApps(listOf(core), firstNarrowSync = true))
    }

    @Test
    fun laterSyncsDeleteOnlyAppsTheyWouldSeeIfInstalled() {
        assertEquals(
            MissingApps(delete = listOf(launcherApp), keep = emptyList()),
            missingApps(listOf(launcherApp, muted.copy(autoAdded = true), otherProfile), firstNarrowSync = false),
        )
    }

    @Test
    fun anAppSeenForAWhileKeepsItsMark() {
        val seen = muted.mergedWithOsApp("Service", emptyList(), isSystemApp = true, inLauncher = false)
        assertTrue(seen.autoAdded)
        assertEquals(MuteState.Always, seen.muteState)
        assertEquals("Service", seen.name)
        assertFalse(seen.mergedWithOsApp("Service", emptyList(), isSystemApp = true, inLauncher = true).autoAdded)
    }

    @Test
    fun systemAppsAreToldApartByTheirFlag() {
        assertTrue(isSystemApp("com.android.somesystemthing", ApplicationInfo.FLAG_SYSTEM))
        assertFalse(isSystemApp("com.example.chat", 0))
        assertFalse(isSystemApp("com.google.android.dialer", ApplicationInfo.FLAG_SYSTEM))
    }

    private fun app(pkg: String, autoAdded: Boolean) = NotificationAppItem(
        packageName = pkg,
        name = pkg,
        muteState = MuteState.Never,
        channelGroups = emptyList(),
        stateUpdated = MillisecondInstant(Instant.fromEpochMilliseconds(0)),
        lastNotified = MillisecondInstant(Instant.fromEpochMilliseconds(0)),
        vibePatternName = null,
        colorName = null,
        iconCode = null,
        autoAdded = autoAdded,
    )
}
