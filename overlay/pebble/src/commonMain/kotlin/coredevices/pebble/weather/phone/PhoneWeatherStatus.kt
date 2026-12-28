package coredevices.pebble.weather.phone

import kotlinx.datetime.TimeZone
import kotlinx.datetime.toLocalDateTime
import kotlin.time.Instant

/** What the settings say about weather. Made when it is shown, so it is right between two updates. */
internal data class PhoneWeatherState(
    val supported: Boolean,
    val on: Boolean,
    val offAfterRestore: Boolean = false,
    val sourceMissing: Boolean = false,
    val marker: PhoneWeatherMarker? = null,
    val installed: List<KnownWeatherApp> = emptyList(),
    val refusal: LastRefusal? = null,
    val weather: StoredWeather? = null,
)

internal fun phoneWeatherText(state: PhoneWeatherState, now: Long, timeZone: TimeZone): String {
    val weather = state.weather
    val refusal = state.refusal?.takeIf { it.at >= (weather?.receivedAt ?: 0) }
    return when {
        !state.supported -> "Weather from a phone app needs Android 13 or later."
        !state.on && state.offAfterRestore -> "Weather is off on this phone. Turn it on here and choose your weather app."
        !state.on -> "Off. The watch shows no weather. If you turn this on again, check that Orb is still ticked in your weather app."
        state.sourceMissing || refusal?.reason == PhoneWeatherRefusal.SourceMissing ->
            "The weather app you chose is no longer installed or has changed. Choose a weather app again."
        refusal?.reason == PhoneWeatherRefusal.WrongSender || refusal?.reason == PhoneWeatherRefusal.Unattested ->
            "Weather that did not come from the app you chose was refused. If your weather app has changed, choose it again."
        refusal?.reason == PhoneWeatherRefusal.NoUsablePlace ->
            "Weather arrived but could not be used. It lacked the temperature or tomorrow's forecast, or it was too old."
        refusal != null -> "Weather arrived but could not be read."
        weather == null && KnownWeatherApp.BreezyWeather in state.installed ->
            "No weather received yet. Open Breezy Weather and tick Orb under Data sharing. If weather was off in Orb, " +
                "Breezy Weather has removed the tick."
        weather == null && KnownWeatherApp.QuickWeather in state.installed ->
            "No weather received yet. Turn on Gadgetbridge in the settings of QuickWeather."
        weather == null ->
            "No weather received yet. Install a weather app that shares weather with Gadgetbridge, such as Breezy Weather " +
                "or QuickWeather. Then allow Orb in its sharing settings."
        now - weather.receivedAt > SHOWN_AS_RECEIVED_SECONDS ->
            "Last weather received ${(now - weather.receivedAt) / SECONDS_PER_HOUR} hours ago. Check that your weather app " +
                "still updates in the background and that Orb is still ticked."
        else -> {
            val places = if (weather.places.size == 1) "1 place" else "${weather.places.size} places"
            val app = KnownWeatherApp.of(state.marker?.packageName)
            val sender = if (weather.attested && app != null) "Sent by ${app.label}." else "Sender not verified."
            "Received at ${clockTime(weather.receivedAt, timeZone)}. $places. $sender"
        }
    }
}

/** The line under one place in Orb's list. */
internal fun placeText(place: PhoneWeatherPlace, weather: StoredWeather, now: Long, timeZone: TimeZone): String {
    val made = "Forecast from ${clockTime(place.updatedAt, timeZone)}"
    return when {
        place.at(now, weather.receivedAt, weather.firstDay, timeZone) == null -> "Too old. The watch shows no weather for this place."
        daysBetween(place.updatedAt, now, timeZone) > 0 -> "$made yesterday"
        else -> made
    }
}

private fun clockTime(at: Long, timeZone: TimeZone): String {
    val time = Instant.fromEpochSeconds(at).toLocalDateTime(timeZone)
    return "${time.hour.toString().padStart(2, '0')}:${time.minute.toString().padStart(2, '0')}"
}
