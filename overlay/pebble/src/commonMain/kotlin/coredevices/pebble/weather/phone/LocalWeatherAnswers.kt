package coredevices.pebble.weather.phone

import coredevices.pebble.weather.WeatherResponse
import coredevices.util.WeatherUnit
import kotlinx.datetime.TimeZone
import kotlin.math.PI
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.time.Clock
import kotlin.uuid.Uuid

private const val NEAR_KM = 25.0
private const val EARTH_RADIUS_KM = 6371.0

/** A place that old watchapps can be told about. */
internal class AnswerPlace(
    val key: Uuid,
    val name: String,
    private val place: PhoneWeatherPlace,
    private val now: Long,
    private val timeZone: TimeZone,
) {
    fun weather(units: WeatherUnit): WeatherResponse = place.toWeatherResponse(units, now, timeZone)
}

/**
 * The weather Orb holds, for watchapps that ask the old OpenWeatherMap or Yahoo services about it.
 * It has no way to ask anyone else. A place without weather for today, or without today's sun times,
 * which both answers need, is as good as not there.
 */
class LocalWeatherAnswers(private val store: PhoneWeatherStore, private val clock: Clock) {
    internal fun near(latitude: Double, longitude: Double): AnswerPlace? =
        find { it.place.distanceKm(latitude, longitude)?.takeIf { km -> km <= NEAR_KM } }

    internal fun named(name: String): AnswerPlace? =
        find { stored -> 0.0.takeIf { stored.place.name.equals(name.trim(), ignoreCase = true) } }

    internal fun withKey(key: Uuid): AnswerPlace? = find { stored -> 0.0.takeIf { stored.key == key } }

    /** The place with the smallest [distance], which is null for one that does not fit. */
    private fun find(distance: (StoredPlace) -> Double?): AnswerPlace? {
        val weather = store.weather.value ?: return null
        val now = clock.now().epochSeconds
        val timeZone = TimeZone.currentSystemDefault()
        return weather.places.mapNotNull { stored ->
            val away = distance(stored) ?: return@mapNotNull null
            val place = stored.place.at(now, weather.receivedAt, weather.firstDay, timeZone)
                ?.takeIf { it.days.first().sunRise != null } ?: return@mapNotNull null
            away to AnswerPlace(stored.key, place.name, place, now, timeZone)
        }.minByOrNull { it.first }?.second
    }
}

internal fun PhoneWeatherPlace.distanceKm(latitude: Double, longitude: Double): Double? {
    val lat1 = (this.latitude ?: return null) * PI / 180
    val lat2 = latitude * PI / 180
    val dLon = (longitude - (this.longitude ?: return null)) * PI / 180
    val h = sin((lat2 - lat1) / 2).pow(2) + cos(lat1) * cos(lat2) * sin(dLon / 2).pow(2)
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h.coerceIn(0.0, 1.0)))
}
