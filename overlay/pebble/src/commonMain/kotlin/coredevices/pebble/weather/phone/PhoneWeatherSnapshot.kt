package coredevices.pebble.weather.phone

import kotlinx.serialization.Serializable

/** The most places Orb takes from one payload. Upstream has the same limit for its own list. */
internal const val MAX_PLACES = 5

/** Today and the seven days after it, so that seven are left when the date changes. */
internal const val MAX_DAYS = 8
internal const val MAX_HOURS = 400

internal val KELVIN = 173..343
internal val PERCENT = 0..100
internal val WIND_KMH = 0.0..500.0
internal val WIND_DEGREES = 0..360
internal val UV_INDEX = 0.0..30.0
internal const val SECONDS_PER_DAY = 86_400L
internal const val SECONDS_PER_HOUR = 3_600L

/** Hours far away from the present are of no use, and their distance must not overflow. */
internal const val HOURS_WITHIN = 30 * SECONDS_PER_DAY

/**
 * One place of a payload: all that Orb keeps of what the weather app sent. Temperatures are kelvin,
 * wind is km/h, times are epoch seconds, and the coordinates have one decimal.
 */
@Serializable
internal data class PhoneWeatherPlace(
    val name: String,
    val current: Boolean,
    /** When the weather app made this forecast, and never after Orb received it. */
    val updatedAt: Long,
    val latitude: Double? = null,
    val longitude: Double? = null,
    val now: PhoneWeatherNow,
    /** The first is the day of receipt, and each one after it is the next day. */
    val days: List<PhoneWeatherDay>,
    val hours: List<PhoneWeatherHour> = emptyList(),
)

@Serializable
internal data class PhoneWeatherNow(
    val kelvin: Int,
    val feelsLikeKelvin: Int? = null,
    val code: Int,
    val windKmh: Double? = null,
    val windDegrees: Int? = null,
)

@Serializable
internal data class PhoneWeatherDay(
    val highKelvin: Int,
    val lowKelvin: Int,
    val code: Int,
    val humidity: Int? = null,
    val rainChance: Int? = null,
    val uvIndex: Double? = null,
    val windKmh: Double? = null,
    val windDegrees: Int? = null,
    /** Both or neither. */
    val sunRise: Long? = null,
    val sunSet: Long? = null,
)

@Serializable
internal data class PhoneWeatherHour(
    val at: Long,
    val kelvin: Int,
    val code: Int,
    val rainChance: Int? = null,
    val uvIndex: Double? = null,
    val windKmh: Double? = null,
    val windDegrees: Int? = null,
)

/**
 * Whether every value is one the parser may give out. It is asked again wherever places come from
 * outside the parser, which is the stored file today, so the parser can move to another process.
 */
internal fun List<PhoneWeatherPlace>.isWithinBounds(receivedAt: Long): Boolean =
    size in 1..MAX_PLACES && count { it.current } <= 1 && all { it.isWithinBounds(receivedAt) }

private fun PhoneWeatherPlace.isWithinBounds(receivedAt: Long): Boolean =
    name.isNotEmpty() && cleanPlaceName(name) == name &&
        updatedAt in 0..receivedAt &&
        (latitude == null) == (longitude == null) &&
        latitude.isIn(-90.0..90.0) && latitude.hasOneDecimal() &&
        longitude.isIn(-180.0..180.0) && longitude.hasOneDecimal() &&
        now.kelvin in KELVIN && now.feelsLikeKelvin.isIn(KELVIN) && isConditionCode(now.code) &&
        now.windKmh.isIn(WIND_KMH) && now.windDegrees.isIn(WIND_DEGREES) &&
        days.size in 2..MAX_DAYS && days.all { it.isWithinBounds(receivedAt) } &&
        hours.size <= MAX_HOURS && hours.all { it.isWithinBounds(receivedAt) } &&
        hours.zipWithNext().all { (first, second) -> first.at < second.at }

private fun PhoneWeatherDay.isWithinBounds(receivedAt: Long): Boolean =
    highKelvin in KELVIN && lowKelvin in KELVIN && isConditionCode(code) &&
        humidity.isIn(PERCENT) && rainChance.isIn(PERCENT) && uvIndex.isIn(UV_INDEX) &&
        windKmh.isIn(WIND_KMH) && windDegrees.isIn(WIND_DEGREES) &&
        if (sunRise == null || sunSet == null) {
            sunRise == null && sunSet == null
        } else {
            sunRise in receivedAt - HOURS_WITHIN..receivedAt + HOURS_WITHIN && sunSet in sunRise + 1..sunRise + SECONDS_PER_DAY
        }

private fun PhoneWeatherHour.isWithinBounds(receivedAt: Long): Boolean =
    at in receivedAt - HOURS_WITHIN..receivedAt + HOURS_WITHIN && kelvin in KELVIN && isConditionCode(code) &&
        rainChance.isIn(PERCENT) && uvIndex.isIn(UV_INDEX) && windKmh.isIn(WIND_KMH) && windDegrees.isIn(WIND_DEGREES)

private fun Int?.isIn(range: IntRange) = this == null || this in range

private fun Double?.isIn(range: ClosedFloatingPointRange<Double>) = this == null || this in range

private fun Double?.hasOneDecimal() = this == null || roundToOneDecimal(this) == this
