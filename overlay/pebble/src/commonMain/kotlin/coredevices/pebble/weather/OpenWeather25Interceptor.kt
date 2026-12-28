package coredevices.pebble.weather

import io.rebble.libpebblecommon.util.safeLogHost
import co.touchlab.kermit.Logger
import com.eygraber.uri.Uri
import coredevices.pebble.weather.phone.AnswerPlace
import coredevices.pebble.weather.phone.LocalWeatherAnswers
import coredevices.util.CoreConfigHolder
import coredevices.util.WeatherUnit
import io.rebble.libpebblecommon.js.HttpInterceptor
import io.rebble.libpebblecommon.js.InterceptResponse
import io.rebble.libpebblecommon.weather.WeatherType
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlin.math.roundToInt
import kotlin.time.Clock
import kotlin.uuid.Uuid

/**
 * Answers old watchapps that ask OpenWeatherMap 2.5 for the weather at a place near one of the user's
 * weather places. The answer comes from the weather Orb last received, without a connection. Every
 * other request is the watchapp's own: it goes to OpenWeatherMap under the watchapp's permission.
 *
 * The caller checks that the watchapp has the Internet and the Location permission first.
 */
class OpenWeather25Interceptor(
    private val answers: LocalWeatherAnswers,
    private val clock: Clock,
    private val coreConfigHolder: CoreConfigHolder,
) : HttpInterceptor {
    override val servedLocally: Boolean = true

    private val logger = Logger.withTag("OpenWeather25Interceptor")

    override fun shouldIntercept(url: String): Boolean {
        if (!coreConfigHolder.config.value.interceptPKJSWeather) {
            return false
        }
        val request = url.asOpenWeather25Request() ?: return false
        return answers.near(request.lat, request.lon) != null
    }

    override suspend fun onIntercepted(
        url: String,
        method: String,
        body: String?,
        appUuid: Uuid,
    ): InterceptResponse {
        if (!coreConfigHolder.config.value.interceptPKJSWeather) {
            return InterceptResponse.ERROR
        }
        val request = url.asOpenWeather25Request()
        if (request == null) {
            logger.w { "Weather request refused host=${safeLogHost(url)}" }
            return InterceptResponse.ERROR
        }

        // The place can have become too old since shouldIntercept.
        val place = answers.near(request.lat, request.lon) ?: return InterceptResponse.ERROR
        return answer(request, place)
    }

    private fun String.asOpenWeather25Request(): OpenWeather25Request? {
        val uri = Uri.parseOrNull(this.lowercase())
        if (uri?.authority == null) {
            return null
        }
        if (uri.authority != "api.openweathermap.org") {
            return null
        }
        if (uri.path != "/data/2.5/weather") {
            return null
        }
        val lat = uri.getQueryParameter("lat")?.toDoubleOrNull() ?: return null
        val lon = uri.getQueryParameter("lon")?.toDoubleOrNull() ?: return null
        val appId = uri.getQueryParameter("appid") ?: "invalid"
        val mode = uri.getQueryParameter("mode")
        if (mode != null && mode != "json") {
            return null
        }
        val units = uri.getQueryParameter("units")
        val lang = uri.getQueryParameter("lang")
        return OpenWeather25Request(lat = lat, lon = lon, appId = appId, units = units, lang = lang)
    }

    private fun answer(request: OpenWeather25Request, place: AnswerPlace): InterceptResponse {
        val units = request.units.asUnits()
        val weather = place.weather(units)
        val temps = weather.conditions.data.observation.tempsFor(units)
        val firstDay = weather.fcstdaily7.data.forecasts.firstOrNull()
        val weatherType = weather.conditions.data.observation.iconCode.toWeatherType()
        val weatherCode = weatherType.toOpenWeatherCode()
        val weatherIcon = weatherType.toOpenWeatherIcon()
        if (temps == null || firstDay == null) {
            return InterceptResponse.ERROR
        }
        val response = OpenWeather25Response(
            coord = OpenWeather25Response.Coord(
                lon = request.lon,
                lat = request.lat,
            ),
            weather = listOf(
                OpenWeather25Response.Weather(
                    id = weatherCode,
                    main = weather.conditions.data.observation.phrase12Char,
                    description = weather.conditions.data.observation.phrase32Char,
                    icon = weatherIcon,
                )
            ),
            base = "stations",
            main = OpenWeather25Response.Main(
                temp = temps.temp.toDouble().maybeKelvin(request.isKelvin),
                feels_like = temps.feelsLike.toDouble().maybeKelvin(request.isKelvin),
                temp_min = temps.min24Hour.toDouble().maybeKelvin(request.isKelvin),
                temp_max = temps.max24Hour.toDouble().maybeKelvin(request.isKelvin),
                pressure = 0, // TODO
                humidity = firstDay.humidityPct ?: 0,
                sea_level = 0, // TODO
                grnd_level = 0, // TODO
            ),
            visibility = 10000, // TODO
            wind = OpenWeather25Response.Wind(
                speed = weather.conditions.data.observation.windSpeed.asOpenWeatherSpeed(units),
                deg = weather.conditions.data.observation.windDirection ?: 0,
                gust = 0.0, // TODO
            ),
            clouds = OpenWeather25Response.Clouds(
                all = 0, // TODO
            ),
            dt = clock.now().epochSeconds,
            sys = OpenWeather25Response.Sys(
                type = 0,
                id = 0,
                country = "",
                sunrise = firstDay.sunrise.epochSeconds,
                sunset = firstDay.sunset.epochSeconds,
            ),
            timezone = 0, // TODO
            id = 0, // TODO
            name = place.name,
            cod = 200,
        )
        logger.d { "Weather request answered on the phone" }
        return InterceptResponse(
            result = Json.encodeToString(OpenWeather25Response.serializer(), response),
            status = 200,
        )
    }
}

private fun Double.maybeKelvin(kelvin: Boolean) = if (kelvin) {
    this + 273.15
} else {
    this
}

// https://openweathermap.org/weather-conditions?collection=other
private fun WeatherType.toOpenWeatherCode(): Int = when (this) {
    WeatherType.PartlyCloudy -> 802
    WeatherType.CloudyDay -> 804
    WeatherType.LightSnow -> 600
    WeatherType.LightRain -> 500
    WeatherType.HeavyRain -> 502
    WeatherType.HeavySnow -> 602
    WeatherType.Generic -> 800
    WeatherType.Sun -> 800
    WeatherType.RainAndSnow -> 616
    WeatherType.Unknown -> 800
}

private fun WeatherType.toOpenWeatherIcon(): String = when (this) {
    WeatherType.PartlyCloudy -> "03d"
    WeatherType.CloudyDay -> "04d"
    WeatherType.LightSnow -> "13d"
    WeatherType.LightRain -> "10d"
    WeatherType.HeavyRain -> "10d"
    WeatherType.HeavySnow -> "13d"
    WeatherType.Generic -> "01d"
    WeatherType.Sun -> "01d"
    WeatherType.RainAndSnow -> "13d"
    WeatherType.Unknown -> "01d"
}

/** Metres per second, except that imperial units have miles per hour. */
private fun Int?.asOpenWeatherSpeed(units: WeatherUnit): Double = when {
    this == null -> 0.0
    units == WeatherUnit.Metric -> (this / 3.6 * 10).roundToInt() / 10.0
    else -> toDouble()
}

private data class OpenWeather25Request(
    val lat: Double,
    val lon: Double,
    val appId: String,
    val units: String? = null,
    val lang: String? = null,
) {
    val isKelvin: Boolean = units == null || units == "standard"
}

private fun String?.asUnits(): WeatherUnit = when (this) {
    "imperial" -> WeatherUnit.Imperial
    else -> WeatherUnit.Metric
}

@Serializable
private data class OpenWeather25Response(
    val coord: Coord,
    val weather: List<Weather>,
    val base: String,
    val main: Main,
    val visibility: Int,
    val wind: Wind,
    val clouds: Clouds,
    val dt: Long,
    val sys: Sys,
    val timezone: Int,
    val id: Long,
    val name: String,
    val cod: Int,
) {
    @Serializable
    data class Coord(
        val lon: Double,
        val lat: Double
    )

    @Serializable
    data class Weather(
        val id: Int,
        val main: String,
        val description: String,
        val icon: String
    )

    @Serializable
    data class Main(
        val temp: Double,
        val feels_like: Double,
        val temp_min: Double,
        val temp_max: Double,
        val pressure: Int,
        val humidity: Int,
        val sea_level: Int? = null,
        val grnd_level: Int? = null
    )

    @Serializable
    data class Wind(
        val speed: Double,
        val deg: Int,
        val gust: Double? = null
    )

    @Serializable
    data class Clouds(
        val all: Int
    )

    @Serializable
    data class Sys(
        val type: Int? = null,
        val id: Int? = null,
        val country: String,
        val sunrise: Long,
        val sunset: Long
    )
}
