package coredevices.pebble.weather.phone

import co.touchlab.kermit.Logger
import coredevices.database.WeatherLocationEntity
import kotlinx.atomicfu.locks.SynchronizedObject
import kotlinx.atomicfu.locks.synchronized
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.datetime.LocalDate
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlin.uuid.Uuid

/** The last payload that was accepted. */
@Serializable
internal data class StoredWeather(
    val receivedAt: Long,
    /** Android named the chosen app as the sender. */
    val attested: Boolean,
    val places: List<StoredPlace>,
    /** The day of receipt by the phone's calendar of that time. The phone can be in another time zone by now. */
    val firstDay: LocalDate,
    /** When the watch data was last made from it. */
    val mappedAt: Long? = null,
)

@Serializable
internal data class StoredPlace(val key: Uuid, val place: PhoneWeatherPlace) {
    /** The row that upstream's list of places and its weather plugin read. It holds no coordinates. */
    fun toRow(index: Int) = WeatherLocationEntity(
        key = key,
        orderIndex = index,
        name = place.name,
        latitude = null,
        longitude = null,
        currentLocation = place.current,
    )
}

/** The marker and the last weather, in memory and in two files that no backup holds. */
class PhoneWeatherStore(private val platform: PhoneWeatherPlatform) {
    private val json = Json { ignoreUnknownKeys = true }
    private val writing = SynchronizedObject()

    // Read when first asked for: the app graph is built before Android gives out its directories.
    private val markerState by lazy { MutableStateFlow(read<PhoneWeatherMarker>(MARKER_FILE)) }
    private val weatherState by lazy {
        MutableStateFlow(read<StoredWeather>(WEATHER_FILE)?.takeIf { stored ->
            stored.receivedAt >= 0 && stored.places.map { it.place }.isWithinBounds(stored.receivedAt)
        })
    }

    val marker: StateFlow<PhoneWeatherMarker?> get() = markerState
    internal val weather: StateFlow<StoredWeather?> get() = weatherState

    /** The day that the forecast on the watch starts at, for upstream's weather plugin. */
    val mappedAt: Long? get() = weatherState.value?.mappedAt

    fun setMarker(marker: PhoneWeatherMarker) {
        write(MARKER_FILE, json.encodeToString(marker))
        markerState.value = marker
    }

    internal fun setWeather(weather: StoredWeather) = synchronized(writing) {
        write(WEATHER_FILE, json.encodeToString(weather))
        weatherState.value = weather
    }

    /** Notes when [weather] was put on the watch, unless other weather or none has taken its place. */
    internal fun markMapped(weather: StoredWeather, at: Long) = synchronized(writing) {
        if (weatherState.value === weather) setWeather(weather.copy(mappedAt = at))
    }

    /** For when another app is chosen: the stored weather is not from that one. */
    internal fun forgetSender(): Unit = synchronized(writing) {
        weatherState.value?.takeIf { it.attested }?.let { setWeather(it.copy(attested = false)) }
    }

    internal fun clearWeather() = synchronized(writing) {
        platform.deleteFile(WEATHER_FILE)
        weatherState.value = null
    }

    internal fun clear() {
        platform.deleteFile(MARKER_FILE)
        markerState.value = null
        clearWeather()
    }

    /** A full disk costs the weather at the next start of the app, and not the app. */
    private fun write(name: String, text: String) {
        try {
            platform.writeFile(name, text)
        } catch (e: Exception) {
            Logger.withTag("PhoneWeatherStore").w { "Could not write $name: ${e::class.simpleName}" }
        }
    }

    private inline fun <reified T> read(name: String): T? = try {
        platform.readFile(name)?.let { json.decodeFromString<T>(it) }
    } catch (_: Exception) {
        null
    }

    internal companion object {
        const val MARKER_FILE = "phone_weather_source.json"
        const val WEATHER_FILE = "phone_weather.json"
    }
}

internal val CURRENT_PLACE_KEY = Uuid.parse("6d0c9c1c-0a58-4b0f-8b54-5d3c1a0f7e21")

/**
 * The keys that the watch knows the places by. A place keeps the key of the row with its name. A new
 * one gets a random key, because one made from the name could be checked against a guess, and the
 * watch writes keys to its log.
 */
internal fun withKeys(places: List<PhoneWeatherPlace>, rows: List<WeatherLocationEntity>): List<StoredPlace> {
    val free = rows.filter { it.key != CURRENT_PLACE_KEY }.sortedBy { it.orderIndex }.toMutableList()
    return places.map { place ->
        val key = if (place.current) {
            CURRENT_PLACE_KEY
        } else {
            free.indexOfFirst { it.name == place.name }.takeIf { it >= 0 }?.let { free.removeAt(it).key } ?: Uuid.random()
        }
        StoredPlace(key, place)
    }
}
