package coredevices.pebble.weather.phone

import kotlinx.datetime.LocalDate
import kotlinx.datetime.TimeZone
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlin.math.abs
import kotlin.math.roundToInt

private const val MAX_DEPTH = 8

/**
 * Each value becomes objects of 80 bytes and more, whatever its length. The fields that weather apps
 * send take more than ten bytes each, so no real payload comes near this.
 */
private const val MAX_VALUES = MAX_UNPACKED_BYTES / 10
private const val MAX_FORECASTS = 7

/** What Orb calls the current place when the weather app gives no usable name for it. */
internal const val CURRENT_PLACE_NAME = "Current location"

internal sealed interface ParsedWeather {
    /** [firstDay] is the day that the first of the days of each place stands for. */
    data class Places(val places: List<PhoneWeatherPlace>, val receivedAt: Long, val firstDay: LocalDate) : ParsedWeather
    data class Refused(val reason: PhoneWeatherRefusal) : ParsedWeather
}

/**
 * Reads the weather that apps share with Gadgetbridge. [list] is the form with all places, else
 * [text] is one place. Everything in it can come from any app on the phone, so a field is taken
 * only within its bounds, one of the wrong type counts as missing, and unknown ones are ignored.
 */
internal fun parsePhoneWeather(text: String, list: Boolean, receivedAt: Long, timeZone: TimeZone): ParsedWeather {
    // Before the JSON library sees it, because that one reads nested values recursively.
    if (nestsDeeperThan(text, MAX_DEPTH) || hasMoreValuesThan(text, MAX_VALUES)) return ParsedWeather.Refused(PhoneWeatherRefusal.BadData)
    val root = try {
        Json.parseToJsonElement(text)
    } catch (_: SerializationException) {
        return ParsedWeather.Refused(PhoneWeatherRefusal.BadData)
    } catch (_: IllegalArgumentException) {
        return ParsedWeather.Refused(PhoneWeatherRefusal.BadData)
    }
    val specs: List<JsonElement> = when {
        list && root is JsonArray -> root.take(MAX_PLACES)
        !list && root is JsonObject -> listOf(root)
        else -> return ParsedWeather.Refused(PhoneWeatherRefusal.BadData)
    }
    var currentSeen = false
    val places = specs.mapNotNull { spec ->
        (spec as? JsonObject)?.place(receivedAt, timeZone, currentAllowed = !currentSeen)
            ?.also { if (it.current) currentSeen = true }
    }
    if (places.isEmpty()) return ParsedWeather.Refused(PhoneWeatherRefusal.NoUsablePlace)
    return ParsedWeather.Places(places, receivedAt, dateOf(receivedAt, timeZone))
}

/** Counts brackets outside of strings. Whether the text is JSON at all is not its question. */
internal fun nestsDeeperThan(text: String, limit: Int): Boolean {
    var depth = 0
    var inString = false
    var escaped = false
    for (char in text) {
        when {
            escaped -> escaped = false
            inString -> if (char == '\\') escaped = true else if (char == '"') inString = false
            char == '"' -> inString = true
            char == '{' || char == '[' -> if (++depth > limit) return true
            char == '}' || char == ']' -> depth--
        }
    }
    return false
}

/** Counts what begins a value or follows one. Such characters in texts count too, which are few in weather. */
internal fun hasMoreValuesThan(text: String, limit: Int): Boolean =
    text.count { it == ',' || it == '{' || it == '[' } > limit

private fun JsonObject.place(receivedAt: Long, timeZone: TimeZone, currentAllowed: Boolean): PhoneWeatherPlace? {
    val timestamp = seconds("timestamp") ?: return null
    if (timestamp > receivedAt + MAX_AHEAD_SECONDS) return null
    val updatedAt = minOf(timestamp, receivedAt)
    if (isExpired(updatedAt, receivedAt, timeZone)) return null

    val current = currentAllowed && whole("isCurrentLocation", 1..1) != null
    val name = cleanPlaceName(text("location").orEmpty()).ifEmpty { if (current) CURRENT_PLACE_NAME else return null }
    val code = code("currentConditionCode")
    val now = PhoneWeatherNow(
        kelvin = whole("currentTemp", KELVIN) ?: return null,
        feelsLikeKelvin = whole("feelsLikeTemp", KELVIN),
        code = code,
        windKmh = decimal("windSpeed", WIND_KMH),
        windDegrees = whole("windDirection", WIND_DEGREES),
    )
    val today = day(receivedAt, timeZone, position = 0, high = "todayMaxTemp", low = "todayMinTemp", code = code)
        ?.copy(humidity = whole("currentHumidity", PERCENT)) ?: return null
    val days = listOf(today) + laterDays(today.sunRise, receivedAt, timeZone)
    // The watch's record has a place for tomorrow that cannot be left out.
    if (days.size < 2) return null

    val latitude = decimal("latitude", -90.0..90.0)
    val longitude = decimal("longitude", -180.0..180.0)
    val located = latitude != null && longitude != null
    return PhoneWeatherPlace(
        name = name,
        current = current,
        updatedAt = updatedAt,
        latitude = if (located) roundToOneDecimal(latitude!!) else null,
        longitude = if (located) roundToOneDecimal(longitude!!) else null,
        now = now,
        days = days,
        hours = hours(receivedAt),
    )
}

/**
 * The days from tomorrow on. The list carries no dates and starts at tomorrow with the apps Orb
 * knows. Where the sunrise of today and of an entry are both there, their distance decides, so a
 * list that starts at today is read rightly too. That compares the place with itself, and not with
 * the calendar of the phone.
 */
private fun JsonObject.laterDays(todaysSunRise: Long?, receivedAt: Long, timeZone: TimeZone): List<PhoneWeatherDay> {
    val days = mutableListOf<PhoneWeatherDay>()
    var last = 0
    for (entry in list("forecasts").take(MAX_FORECASTS)) {
        if (entry !is JsonObject) break
        val expected = last + 1
        val bySun = entry.seconds("sunRise")?.takeIf { todaysSunRise != null && it in receivedAt - HOURS_WITHIN..receivedAt + HOURS_WITHIN }
            ?.let { ((it - todaysSunRise!!).toDouble() / SECONDS_PER_DAY).roundToInt() }
        val position = bySun?.takeIf { abs(it - expected) <= 1 } ?: expected
        last = position
        if (position <= days.size) continue
        if (position > days.size + 1) break
        // A day without a high or a low ends the list, because each day needs both.
        days += entry.day(receivedAt, timeZone, position, "maxTemp", "minTemp", entry.code("conditionCode"), sunIsWrong = bySun != null && bySun != position)
            ?: break
    }
    return days
}

private fun JsonObject.day(
    receivedAt: Long,
    timeZone: TimeZone,
    position: Int,
    high: String,
    low: String,
    code: Int,
    sunIsWrong: Boolean = false,
): PhoneWeatherDay? {
    val sunRise = seconds("sunRise")
    val sunSet = seconds("sunSet")
    val sunFits = !sunIsWrong && sunRise != null && sunSet != null &&
        sunRise in receivedAt - HOURS_WITHIN..receivedAt + HOURS_WITHIN &&
        sunSet in sunRise + 1..sunRise + SECONDS_PER_DAY &&
        abs(daysBetween(receivedAt, sunRise, timeZone) - position) <= 1
    return PhoneWeatherDay(
        highKelvin = whole(high, KELVIN) ?: return null,
        lowKelvin = whole(low, KELVIN) ?: return null,
        code = code,
        humidity = whole("humidity", PERCENT),
        rainChance = whole("precipProbability", PERCENT),
        uvIndex = decimal("uvIndex", UV_INDEX),
        windKmh = decimal("windSpeed", WIND_KMH),
        windDegrees = whole("windDirection", WIND_DEGREES),
        sunRise = sunRise.takeIf { sunFits },
        sunSet = sunSet.takeIf { sunFits },
    )
}

private fun JsonObject.hours(receivedAt: Long): List<PhoneWeatherHour> {
    var last = Long.MIN_VALUE
    return list("hourly").take(MAX_HOURS).mapNotNull { entry ->
        val hour = entry as? JsonObject ?: return@mapNotNull null
        val at = hour.seconds("timestamp")
            ?.takeIf { it > last && it in receivedAt - HOURS_WITHIN..receivedAt + HOURS_WITHIN } ?: return@mapNotNull null
        val kelvin = hour.whole("temp", KELVIN) ?: return@mapNotNull null
        last = at
        PhoneWeatherHour(
            at = at,
            kelvin = kelvin,
            code = hour.code("conditionCode"),
            rainChance = hour.whole("precipProbability", PERCENT),
            uvIndex = hour.decimal("uvIndex", UV_INDEX),
            windKmh = hour.decimal("windSpeed", WIND_KMH),
            windDegrees = hour.whole("windDirection", WIND_DEGREES),
        )
    }
}

private fun JsonObject.primitive(name: String): JsonPrimitive? = (this[name] as? JsonPrimitive)?.takeIf { it !is JsonNull }

private fun JsonObject.number(name: String): Double? =
    primitive(name)?.takeIf { !it.isString }?.content?.toDoubleOrNull()?.takeIf { it.isFinite() }

private fun JsonObject.decimal(name: String, range: ClosedFloatingPointRange<Double>): Double? = number(name)?.takeIf { it in range }

/** Senders round differently, so 20.4 percent is as good as 20. */
private fun JsonObject.whole(name: String, range: IntRange): Int? =
    number(name)?.takeIf { it >= range.first && it <= range.last }?.roundToInt()

private fun JsonObject.seconds(name: String): Long? =
    primitive(name)?.takeIf { !it.isString }?.content?.toLongOrNull()?.takeIf { it > 0 }

private fun JsonObject.text(name: String): String? = primitive(name)?.takeIf { it.isString }?.content

private fun JsonObject.list(name: String): List<JsonElement> = this[name] as? JsonArray ?: emptyList()

private fun JsonObject.code(name: String): Int =
    primitive(name)?.takeIf { !it.isString }?.content?.toIntOrNull()?.takeIf(::isConditionCode) ?: UNKNOWN_CODE
