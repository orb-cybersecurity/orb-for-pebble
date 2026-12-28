package coredevices.pebble.weather

import coredevices.database.WeatherLocationDao
import coredevices.database.WeatherLocationEntity
import io.rebble.libpebblecommon.connection.FakeLibPebble
import io.rebble.libpebblecommon.connection.Weather
import io.rebble.libpebblecommon.database.entity.WeatherAppEntry
import io.rebble.libpebblecommon.plugin.NumericValueShape
import io.rebble.libpebblecommon.plugin.SeriesShape
import io.rebble.libpebblecommon.plugin.SourceShapeNames
import io.rebble.libpebblecommon.weather.WeatherHourlyForecast
import io.rebble.libpebblecommon.weather.WeatherLocationData
import io.rebble.libpebblecommon.weather.WeatherType
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.decodeFromJsonElement
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.time.Instant
import kotlin.uuid.Uuid

/** Weather made yesterday evening and put on the watch this morning: its hours start today. */
class WeatherPluginDayTest {
    private val made = Instant.parse("2026-10-20T21:00:00Z").epochSeconds
    private val mapped = Instant.parse("2026-10-21T09:00:00Z").epochSeconds
    private val today = Instant.parse("2026-10-21T00:00:00Z").epochSeconds
    private val key = Uuid.random()
    private val entry = WeatherAppEntry(
        key = key, currentTemp = 10, currentWeatherType = 0, todayHighTemp = 12, todayLowTemp = 5, tomorrowWeatherType = 0,
        tomorrowHighTemp = 13, tomorrowLowTemp = 6, lastUpdateTimeUtcSecs = made, isCurrentLocation = false,
        locationName = "Berlin", forecastShort = "", locationUtcOffsetMin = 0,
        todayHourly = List(24) { WeatherHourlyForecast(WeatherType.Sun, temp = it.toByte(), uvIndexX10 = (it * 10).toShort()) },
    )
    private val weather = object : Weather {
        override val currentWeather = flowOf(listOf(entry))
        override fun updateWeatherData(weatherData: List<WeatherLocationData>) = error("not used")
    }
    private val places = object : WeatherLocationDao {
        private val rows = listOf(WeatherLocationEntity(key, 0, "Berlin", null, null, false))
        override suspend fun upsert(location: WeatherLocationEntity) = error("not used")
        override suspend fun delete(location: WeatherLocationEntity) = error("not used")
        override suspend fun updateOrder(key: Uuid, newIndex: Int) = error("not used")
        override fun getAllLocationsFlow() = flowOf(rows)
        override suspend fun getAllLocations() = rows
    }

    @Test
    fun theForecastStartsAtTheDayItWasPutOnTheWatch() = runTest {
        val read = WeatherPlugin(weather, places, FakeLibPebble(), mappedAt = { mapped })
            .observe(WeatherPlugin.CATEGORY, WeatherPlugin.ITEM_LOCATION, null, null).first().instances.single().properties
        val hours: SeriesShape = Json.decodeFromJsonElement(
            read.getValue(WeatherPlugin.PROPERTY_HOURLY_TEMPERATURE).getValue(SourceShapeNames.SERIES))
        assertEquals(today, hours.start)
        val uv: NumericValueShape = Json.decodeFromJsonElement(
            read.getValue(WeatherPlugin.PROPERTY_UV_INDEX).getValue(SourceShapeNames.NUMERIC_VALUE))
        assertEquals(9.0, uv.value)
    }
}
