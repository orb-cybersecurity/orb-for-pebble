package coredevices.pebble.weather.phone

import coredevices.pebble.weather.tempsFor
import coredevices.pebble.weather.toWeatherType
import coredevices.util.WeatherUnit
import io.rebble.libpebblecommon.weather.WeatherType
import kotlinx.datetime.TimeZone
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class PhoneWeatherMapperTest {
    private fun response(spec: kotlinx.serialization.json.JsonObject = spec(), units: WeatherUnit = WeatherUnit.Metric) =
        placeOf(spec)!!.toWeatherResponse(units, NOW, UTC)

    @Test
    fun valuesAreInTheUnitsOfTheWatch() {
        val metric = response().conditions.data.observation
        assertEquals(listOf(10, 8, 13, 5), metric.tempsFor(WeatherUnit.Metric)!!.let { listOf(it.temp, it.feelsLike, it.max24Hour, it.min24Hour) })
        assertEquals(18, metric.windSpeed)
        assertNull(metric.tempsFor(WeatherUnit.Imperial))
        val imperial = response(units = WeatherUnit.Imperial).conditions.data.observation
        assertEquals(listOf(50, 46, 55, 41), imperial.tempsFor(WeatherUnit.Imperial)!!.let { listOf(it.temp, it.feelsLike, it.max24Hour, it.min24Hour) })
        assertEquals(11, imperial.windSpeed)
        assertEquals(NOW, metric.obs_time)
    }

    @Test
    fun withoutAFeelsLikeTemperatureTheCurrentOneStandsIn() {
        assertEquals(10, response(spec().without("feelsLikeTemp")).conditions.data.observation.metric!!.feelsLike)
    }

    @Test
    fun theHoursStartAtMidnightAndFillGapsWithTheNearest() {
        val hours = response().fcsthourly!!.data.hours
        assertEquals(48, hours.size)
        // The hour of noon is the 12th, and the payload has 280 K for it.
        assertEquals(7, hours[12].temp)
        assertEquals(8, hours[13].temp)
        assertNull(response(spec().without("hourly")).fcsthourly)
    }

    @Test
    fun daysHaveTheirNamesAndSunTimes() {
        val days = response().fcstdaily7.data.forecasts
        assertEquals(listOf("Tue", "Wed", "Thu"), days.take(3).map { it.dow })
        assertEquals("2026-03-10T06:00:00+0000", days[0].sunriseRaw)
        assertEquals("", response(spec().without("sunRise")).fcstdaily7.data.forecasts[0].sunriseRaw)
        val berlin = placeOf(spec())!!.toWeatherResponse(WeatherUnit.Metric, NOW, TimeZone.of("Europe/Berlin"))
        assertEquals("2026-03-10T07:00:00+0100", berlin.fcstdaily7.data.forecasts[0].sunriseRaw)
    }

    @Test
    fun rainWithSnowIsItsOwnKindAndSnowStaysSnow() {
        for (code in listOf(611, 612, 613, 615, 616)) {
            val now = response(spec().with("currentConditionCode", code)).conditions.data.observation
            assertEquals(WeatherType.RainAndSnow, now.iconCode.toWeatherType(), "$code")
            assertEquals("Rain and snow", now.phrase32Char)
        }
        assertEquals(WeatherType.LightSnow, response(spec().with("currentConditionCode", 600)).conditions.data.observation.iconCode.toWeatherType())
        assertEquals(WeatherType.HeavySnow, response(spec().with("currentConditionCode", 602)).conditions.data.observation.iconCode.toWeatherType())
    }

    @Test
    fun everyPhraseFitsItsField() {
        for (code in allConditionCodes) {
            val condition = conditionOf(code)
            assertTrue(condition.short.length <= 12, condition.short)
            assertTrue(condition.phrase.length <= 22, condition.phrase)
        }
    }

    @Test
    fun theWordsOfTheWeatherAppGoNowhere() {
        assertFalse(CANARY_TEXT in response().toString())
    }
}
