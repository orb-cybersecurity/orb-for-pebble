package coredevices.pebble.weather.phone

import coredevices.pebble.weather.WeatherPlugin

/**
 * What an OpenWeatherMap condition code is on the watch, and what Orb calls it. The text that a
 * weather app sends with the code is never read.
 *
 * The grouping follows the table that Gadgetbridge uses for Pebble (`WeatherMapper.kt`). It differs
 * in 611 and 612, which are heavy snow there, and in 613, which is not in that table.
 */
internal class Condition(
    /** One of the names that [coredevices.pebble.weather.iconCode] knows. */
    val name: String,
    val phrase: String,
    /** At most 12 characters. */
    val short: String = phrase,
)

/** "Not available" in the codes that weather apps use. */
internal const val UNKNOWN_CODE = 3200

private val UNKNOWN = Condition(WeatherPlugin.ICON_UNKNOWN, "Unknown")

private val CONDITIONS: Map<Int, Condition> = buildMap {
    fun add(name: String, phrase: String, vararg codes: Int, short: String = phrase) =
        codes.forEach { put(it, Condition(name, phrase, short)) }

    add(WeatherPlugin.ICON_HEAVY_RAIN, "Thunderstorm", 200, 201, 202, 210, 211, 212, 221, 230, 231, 232)
    add(WeatherPlugin.ICON_LIGHT_RAIN, "Drizzle", 300, 301, 302, 310, 311, 312, 313, 314, 321)
    add(WeatherPlugin.ICON_LIGHT_RAIN, "Light rain", 500)
    add(WeatherPlugin.ICON_LIGHT_RAIN, "Rain", 501)
    add(WeatherPlugin.ICON_HEAVY_RAIN, "Heavy rain", 502, 503, 504)
    add(WeatherPlugin.ICON_HEAVY_RAIN, "Freezing rain", 511, short = "Icy rain")
    add(WeatherPlugin.ICON_HEAVY_RAIN, "Rain showers", 520, 521, 522, 531)
    add(WeatherPlugin.ICON_LIGHT_SNOW, "Light snow", 600)
    add(WeatherPlugin.ICON_LIGHT_SNOW, "Snow", 601)
    add(WeatherPlugin.ICON_HEAVY_SNOW, "Heavy snow", 602)
    add(WeatherPlugin.ICON_RAIN_AND_SNOW, "Rain and snow", 611, 612, 613, 615, 616, short = "Rain & snow")
    add(WeatherPlugin.ICON_LIGHT_SNOW, "Light snow showers", 620, short = "Snow showers")
    add(WeatherPlugin.ICON_HEAVY_SNOW, "Snow showers", 621)
    add(WeatherPlugin.ICON_HEAVY_SNOW, "Heavy snow showers", 622, short = "Heavy snow")
    add(WeatherPlugin.ICON_UNKNOWN, "Mist", 701)
    add(WeatherPlugin.ICON_UNKNOWN, "Smoke", 711)
    add(WeatherPlugin.ICON_UNKNOWN, "Haze", 721)
    add(WeatherPlugin.ICON_UNKNOWN, "Dust", 731, 761)
    add(WeatherPlugin.ICON_UNKNOWN, "Fog", 741)
    add(WeatherPlugin.ICON_UNKNOWN, "Sand", 751)
    add(WeatherPlugin.ICON_UNKNOWN, "Volcanic ash", 762)
    add(WeatherPlugin.ICON_UNKNOWN, "Squalls", 771)
    add(WeatherPlugin.ICON_UNKNOWN, "Tornado", 781)
    add(WeatherPlugin.ICON_SUN, "Clear", 800)
    add(WeatherPlugin.ICON_PARTLY_CLOUDY, "Few clouds", 801)
    add(WeatherPlugin.ICON_PARTLY_CLOUDY, "Partly cloudy", 802, short = "Some clouds")
    add(WeatherPlugin.ICON_CLOUDY, "Mostly cloudy", 803, short = "Cloudy")
    add(WeatherPlugin.ICON_CLOUDY, "Overcast", 804)
    put(UNKNOWN_CODE, UNKNOWN)
}

internal fun isConditionCode(code: Int): Boolean = code in CONDITIONS

internal fun conditionOf(code: Int): Condition = CONDITIONS[code] ?: UNKNOWN

internal val allConditionCodes: Set<Int> get() = CONDITIONS.keys
