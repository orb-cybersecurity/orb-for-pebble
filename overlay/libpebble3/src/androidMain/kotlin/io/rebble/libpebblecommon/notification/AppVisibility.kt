package io.rebble.libpebblecommon.io.rebble.libpebblecommon.notification

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import io.rebble.libpebblecommon.database.entity.NotificationAppItem
import io.rebble.libpebblecommon.notification.processor.NotificationProperties
import io.rebble.libpebblecommon.util.OtherPebbleAndroidApps

/**
 * The installed apps with an icon in the launcher, or [packageName] alone if it is one of them.
 *
 * Orb does not ask to see every installed app. Its manifest lets it see these at any time. Android
 * shows it other apps only for a while, for instance after one has posted a notification.
 */
internal fun PackageManager.launcherPackages(packageName: String? = null): Set<String> =
    queryIntentActivities(
        Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setPackage(packageName),
        PackageManager.MATCH_DISABLED_COMPONENTS,
    ).mapNotNullTo(mutableSetOf()) { it.activityInfo?.packageName }

/** Orb's list keeps these apart, and mutes them unless the user says otherwise. */
internal fun isSystemApp(packageName: String, flags: Int): Boolean =
    (flags and ApplicationInfo.FLAG_SYSTEM) != 0 && NotificationProperties.lookup(packageName) == null

internal data class MissingApps(val delete: List<NotificationAppItem>, val keep: List<NotificationAppItem>)

/**
 * What to do with stored apps that a full sync did not find. One with an icon in the launcher is gone.
 * [NotificationAppItem.autoAdded] marks the others, and their settings stay. Before the first sync
 * under the narrower view the mark was only on apps of other profiles, so that sync marks everything
 * it can't see. Only [alwaysVisible] apps are known to be gone then. A leftover entry of another
 * Pebble app would keep Orb from connecting.
 */
internal fun missingApps(
    missing: Collection<NotificationAppItem>,
    firstNarrowSync: Boolean,
    alwaysVisible: (String) -> Boolean = OtherPebbleAndroidApps::isOtherPebbleApp,
): MissingApps {
    val (gone, unseen) = missing.filter { !it.autoAdded }
        .partition { !firstNarrowSync || alwaysVisible(it.packageName) }
    return MissingApps(delete = gone, keep = unseen.map { it.copy(autoAdded = true) })
}
