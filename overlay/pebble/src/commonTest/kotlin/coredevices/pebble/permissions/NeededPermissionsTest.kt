package coredevices.pebble.permissions

import coredevices.util.Permission
import io.rebble.libpebblecommon.database.entity.LockerAppPermission
import io.rebble.libpebblecommon.plugin.PluginPermissions
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.uuid.Uuid

class NeededPermissionsTest {
    private val location = setOf(Permission.Location, Permission.BackgroundLocation)

    private fun needed(
        hasPairedWatch: Boolean = true,
        scanNeedsLocation: Boolean = false,
        watchappsUseLocation: Boolean = false,
        calendarOnWatch: Boolean = false,
    ) = neededPermissions(hasPairedWatch, scanNeedsLocation, watchappsUseLocation, calendarOnWatch)

    @Test
    fun locationIsLeftOutWhileNothingUsesIt() {
        assertTrue(needed().none { it in location })
    }

    @Test
    fun watchappsNeedLocationInTheBackgroundToo() {
        assertTrue(needed(watchappsUseLocation = true).containsAll(location))
    }

    @Test
    fun scanningOnOldAndroidNeedsNoBackgroundLocation() {
        assertEquals(setOf(Permission.Location), needed(scanNeedsLocation = true) intersect location)
    }

    @Test
    fun beforeAWatchIsPairedOnlyWhatPairingNeeds() {
        assertEquals(
            setOf(Permission.Bluetooth, Permission.PostNotifications),
            needed(hasPairedWatch = false, calendarOnWatch = true),
        )
    }

    @Test
    fun calendarFollowsItsSwitch() {
        assertFalse(Permission.Calendar in needed())
        assertTrue(Permission.Calendar in needed(calendarOnWatch = true))
    }

    @Test
    fun textMessagesAndTheMicrophoneAreNeverInTheList() {
        val all = needed(scanNeedsLocation = true, watchappsUseLocation = true, calendarOnWatch = true)
        assertEquals(setOf(Permission.SendSms, Permission.RecordAudio, Permission.SpeechRecognizer), Permission.entries.toSet() - all)
    }

    @Test
    fun aRefusedWatchappDoesNotCount() {
        fun row(permission: String, granted: Boolean?) =
            LockerAppPermission(Uuid.random(), permission, granted, requestedAtMs = 0)
        assertFalse(listOf(row(PluginPermissions.LOCATION, false), row(PluginPermissions.INTERNET, true)).useLocation())
        assertTrue(listOf(row(PluginPermissions.LOCATION, null)).useLocation())
        assertTrue(listOf(row(PluginPermissions.LOCATION, true)).useLocation())
    }
}
