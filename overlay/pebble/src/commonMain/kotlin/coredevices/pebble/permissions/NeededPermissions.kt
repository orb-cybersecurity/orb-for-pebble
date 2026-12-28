package coredevices.pebble.permissions

import coredevices.util.Permission
import io.rebble.libpebblecommon.database.entity.LockerAppPermission
import io.rebble.libpebblecommon.permissions.permissionOf
import io.rebble.libpebblecommon.plugin.PluginPermissions

/**
 * The phone permissions Orb asks for on its own, first after its welcome page and later in the
 * Permissions screen. One that only a feature needs is left out while the feature is off.
 * docs/accrescent.md has the whole list.
 */
fun neededPermissions(
    hasPairedWatch: Boolean,
    /** Before Android 12, finding a watch over Bluetooth needs the location permission. */
    scanNeedsLocation: Boolean,
    watchappsUseLocation: Boolean,
    calendarOnWatch: Boolean,
): Set<Permission> = buildSet {
    if (scanNeedsLocation || watchappsUseLocation) add(Permission.Location)
    if (watchappsUseLocation) add(Permission.BackgroundLocation)
    add(Permission.Bluetooth)
    add(Permission.PostNotifications)
    if (hasPairedWatch) {
        add(Permission.ReadNotifications)
        add(Permission.ReadCallLog)
        if (calendarOnWatch) add(Permission.Calendar)
        add(Permission.Contacts)
        add(Permission.ReadPhoneState)
    }
}

/** True if an installed watchapp asks for the phone's location, or did so, and the user has not said no. */
fun List<LockerAppPermission>.useLocation(): Boolean =
    any { permissionOf(it.permission) == PluginPermissions.LOCATION && it.granted != false }
