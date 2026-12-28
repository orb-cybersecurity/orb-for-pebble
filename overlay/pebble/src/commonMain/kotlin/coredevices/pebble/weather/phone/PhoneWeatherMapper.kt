package coredevices.pebble.weather.phone

import coredevices.pebble.weather.ConditionTemps
import coredevices.pebble.weather.Conditions
import coredevices.pebble.weather.ConditionsData
import coredevices.pebble.weather.ConditionsObservation
import coredevices.pebble.weather.DailyDayNight
import coredevices.pebble.weather.DailyForecast
import coredevices.pebble.weather.DailyForecastData
import coredevices.pebble.weather.DailyForecasts
import coredevices.pebble.weather.HourlyForecast
import coredevices.pebble.weather.HourlyForecastData
import coredevices.pebble.weather.HourlyForecasts
import coredevices.pebble.weather.WeatherResponse
import coredevices.pebble.weather.iconCode
import coredevices.pebble.weather.iso8601
import coredevices.util.WeatherUnit
import kotlinx.datetime.DateTimeUnit
import kotlinx.datetime.TimeZone
import kotlinx.datetime.offsetAt
import kotlinx.datetime.plus
import kotlinx.datetime.toLocalDateTime
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.time.Instant

private const val HOURS = 48
private const val KMH_PER_MPH = 1.609344

/**
 * A place, already as it is at [now], in the form that upstream builds the watch's record, the
 * timeline pins and the backlight times from. Its times are in the phone's [timeZone], because the
 * payload names none.
 */
internal fun PhoneWeatherPlace.toWeatherResponse(units: WeatherUnit, now: Long, timeZone: TimeZone): WeatherResponse {
    val today = days.first()
    val temps = ConditionTemps(
        feelsLike = (this.now.feelsLikeKelvin ?: this.now.kelvin).inUnits(units),
        temp = this.now.kelvin.inUnits(units),
        max24Hour = today.highKelvin.inUnits(units),
        min24Hour = today.lowKelvin.inUnits(units),
    )
    val condition = conditionOf(this.now.code)
    val date = Instant.fromEpochSeconds(now).toLocalDateTime(timeZone).date
    return WeatherResponse(
        fcstdaily7 = DailyForecasts(DailyForecastData(days.mapIndexed { index, day ->
            DailyForecast(
                sunriseRaw = day.sunRise.asIso8601(timeZone),
                sunsetRaw = day.sunSet.asIso8601(timeZone),
                day = dayNight(day.code, day.highKelvin.inUnits(units), night = false),
                night = dayNight(day.code, day.lowKelvin.inUnits(units), night = true),
                maxTemp = day.highKelvin.inUnits(units),
                minTemp = day.lowKelvin.inUnits(units),
                dow = date.plus(index, DateTimeUnit.DAY).dayOfWeek.name.take(3).lowercase().replaceFirstChar { it.uppercase() },
                uvIndex = day.uvIndex,
                pop = day.rainChance,
                windSpeed = day.windKmh.inUnits(units),
                windDirection = day.windDegrees,
                humidityPct = day.humidity,
            )
        })),
        conditions = Conditions(
            ConditionsData(
                ConditionsObservation(
                    metric = temps.takeIf { units == WeatherUnit.Metric },
                    imperial = temps.takeIf { units == WeatherUnit.Imperial },
                    ukHybrid = temps.takeIf { units == WeatherUnit.UkHybrid },
                    phrase12Char = condition.short,
                    phrase22Char = condition.phrase,
                    phrase32Char = condition.phrase,
                    iconCode = iconCode(condition.name, isNight(now)),
                    obs_time = updatedAt,
                    windSpeed = this.now.windKmh.inUnits(units),
                    windDirection = this.now.windDegrees,
                )
            )
        ),
        fcsthourly = hoursFrom(startOfDay(now, timeZone), units)?.let { HourlyForecasts(HourlyForecastData(it)) },
    )
}

/** Today's and tomorrow's hours. One that the weather app did not send takes the nearest there is. */
private fun PhoneWeatherPlace.hoursFrom(midnight: Long, units: WeatherUnit): List<HourlyForecast>? {
    if (hours.isEmpty()) return null
    return (0 until HOURS).map { index ->
        val at = midnight + index * SECONDS_PER_HOUR
        val hour = hours.minBy { abs(it.at - at) }
        HourlyForecast(
            iconCode = iconCode(conditionOf(hour.code).name, isNight(at)),
            temp = hour.kelvin.inUnits(units),
            uvIndex = hour.uvIndex,
            pop = hour.rainChance,
        )
    }
}

/** By the sun times of the day whose middle is nearest; without any it is day. */
private fun PhoneWeatherPlace.isNight(at: Long): Boolean {
    val day = days.filter { it.sunRise != null && it.sunSet != null }
        .minByOrNull { abs((it.sunRise!! + it.sunSet!!) / 2 - at) } ?: return false
    return at < day.sunRise!! || at >= day.sunSet!!
}

private fun dayNight(code: Int, temp: Int, night: Boolean): DailyDayNight {
    val condition = conditionOf(code)
    return DailyDayNight(
        narrative = condition.phrase,
        temp = temp,
        iconCode = iconCode(condition.name, night),
        phrase12Char = condition.short,
        phrase22Char = condition.phrase,
        phrase32Char = condition.phrase,
    )
}

private fun Long?.asIso8601(timeZone: TimeZone): String {
    val instant = Instant.fromEpochSeconds(this ?: return "")
    return iso8601(instant, timeZone.offsetAt(instant).totalSeconds / 60)
}

/** Weather apps send whole kelvin, made from Celsius by adding 273.15. */
private fun Int.inUnits(units: WeatherUnit): Int {
    val celsius = this - 273.15
    return (if (units == WeatherUnit.Imperial) celsius * 9 / 5 + 32 else celsius).roundToInt()
}

/** In what upstream expects: km/h with metric units, mph otherwise. */
private fun Double?.inUnits(units: WeatherUnit): Int? =
    this?.let { (if (units == WeatherUnit.Metric) it else it / KMH_PER_MPH).roundToInt() }
