package coredevices.pebble.weather.phone

import kotlinx.datetime.LocalDate
import kotlinx.datetime.TimeZone
import kotlinx.datetime.atStartOfDayIn
import kotlinx.datetime.daysUntil
import kotlinx.datetime.toLocalDateTime
import kotlin.math.abs
import kotlin.time.Instant

// Starting values. They need a look at what weather apps really send over a few days.
/** Up to this age a place is shown as the weather app sent it. */
internal const val SHOWN_AS_RECEIVED_SECONDS = 6 * SECONDS_PER_HOUR
private const val MAX_AGE_SECONDS = 36 * SECONDS_PER_HOUR
private const val NEAREST_HOUR_SECONDS = 90 * 60L

/** Clocks of the phone and of a weather service differ. */
internal const val MAX_AHEAD_SECONDS = 10 * 60L

/**
 * Whether weather made at [updatedAt] is off the watch by now. The watch itself drops a record from
 * before the start of yesterday, and Orb must not go on showing what the watch has dropped.
 */
internal fun isExpired(updatedAt: Long, now: Long, timeZone: TimeZone): Boolean =
    updatedAt > now + MAX_AHEAD_SECONDS ||
        now - updatedAt > MAX_AGE_SECONDS ||
        updatedAt < startOfDay(now, timeZone) - SECONDS_PER_DAY

/**
 * This place as it is at [now], or null when Orb has no weather left for it. [firstDay] is the
 * day that the first entry of [PhoneWeatherPlace.days] stands for.
 */
internal fun PhoneWeatherPlace.at(now: Long, receivedAt: Long, firstDay: LocalDate, timeZone: TimeZone): PhoneWeatherPlace? {
    if (receivedAt > now + MAX_AHEAD_SECONDS || isExpired(updatedAt, now, timeZone)) return null
    val daysLeft = days.drop(firstDay.daysUntil(dateOf(now, timeZone)).coerceAtLeast(0))
    if (daysLeft.size < 2) return null
    val present = if (now - updatedAt <= SHOWN_AS_RECEIVED_SECONDS) {
        this.now
    } else {
        val hour = hours.minByOrNull { abs(it.at - now) }?.takeIf { abs(it.at - now) <= NEAREST_HOUR_SECONDS } ?: return null
        PhoneWeatherNow(hour.kelvin, null, hour.code, hour.windKmh, hour.windDegrees)
    }
    return copy(now = present, days = daysLeft)
}

internal fun startOfDay(at: Long, timeZone: TimeZone): Long =
    dateOf(at, timeZone).atStartOfDayIn(timeZone).epochSeconds

internal fun daysBetween(from: Long, to: Long, timeZone: TimeZone): Int =
    dateOf(from, timeZone).daysUntil(dateOf(to, timeZone))

internal fun dateOf(at: Long, timeZone: TimeZone): LocalDate = Instant.fromEpochSeconds(at).toLocalDateTime(timeZone).date
