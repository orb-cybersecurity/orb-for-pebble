package coredevices.pebble.weather.phone

import kotlinx.datetime.TimeZone
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlin.time.Instant

internal val NOW = Instant.parse("2026-03-10T12:00:00Z").epochSeconds
internal val UTC = TimeZone.UTC
internal const val DAY = 86_400L
internal const val HOUR = 3_600L
internal const val CANARY_TEXT = "text-of-the-weather-app"

/** Sunrise at 6 and sunset at 18 of the day [day] days after [NOW]'s. */
internal fun sunRise(day: Int, now: Long = NOW) = now - now.mod(DAY) + day * DAY + 6 * HOUR

/** One place with the fields that Breezy Weather sends. */
internal fun spec(name: String = "Berlin", current: Boolean = false, now: Long = NOW, timestamp: Long = now, days: Int = 7): JsonObject =
    Json.parseToJsonElement(
        """{
          "timestamp": $timestamp, "location": "$name", "currentTemp": 283, "currentConditionCode": 500,
          "currentCondition": "$CANARY_TEXT", "currentHumidity": 71, "windSpeed": 18.4, "windDirection": 270,
          "uvIndex": 2.4, "todayMaxTemp": 286, "todayMinTemp": 278, "feelsLikeTemp": 281, "precipProbability": 40,
          "sunRise": ${sunRise(0, now)}, "sunSet": ${sunRise(0, now) + 12 * HOUR},
          "latitude": 52.520008, "longitude": 13.404954, "isCurrentLocation": ${if (current) 1 else 0},
          "forecasts": [${(1..days).joinToString { day(it, now) }}],
          "hourly": [${(-12..60).joinToString { hour(now - now.mod(HOUR) + it * HOUR, 280 + it.mod(5)) }}]
        }"""
    ) as JsonObject

private fun day(index: Int, now: Long) = """{"conditionCode": 800, "maxTemp": ${286 + index}, "minTemp": ${276 + index},
    "humidity": 50, "windSpeed": 10.0, "windDirection": 90, "uvIndex": 3.5, "precipProbability": 5,
    "sunRise": ${sunRise(index, now)}, "sunSet": ${sunRise(index, now) + 12 * HOUR}}"""

private fun hour(at: Long, kelvin: Int) = """{"timestamp": $at, "temp": $kelvin, "conditionCode": 804, "humidity": 50,
    "windSpeed": 11.0, "windDirection": 180, "uvIndex": 1.5, "precipProbability": 12}"""

internal fun JsonObject.with(name: String, value: JsonElement) = JsonObject(this + (name to value))
internal fun JsonObject.with(name: String, value: Number) = with(name, JsonPrimitive(value))
internal fun JsonObject.with(name: String, value: String) = with(name, JsonPrimitive(value))
internal fun JsonObject.without(vararg names: String) = JsonObject(this - names.toSet())
internal fun JsonObject.editDays(edit: (Int, JsonObject) -> JsonObject) =
    with("forecasts", JsonArray((getValue("forecasts") as JsonArray).mapIndexed { index, day -> edit(index, day as JsonObject) }))

internal fun parse(spec: JsonElement, receivedAt: Long = NOW, timeZone: TimeZone = UTC): ParsedWeather =
    parsePhoneWeather(spec.toString(), list = spec is JsonArray, receivedAt = receivedAt, timeZone = timeZone)

internal fun placeOf(spec: JsonObject, receivedAt: Long = NOW, timeZone: TimeZone = UTC): PhoneWeatherPlace? =
    (parse(spec, receivedAt, timeZone) as? ParsedWeather.Places)?.places?.single()
