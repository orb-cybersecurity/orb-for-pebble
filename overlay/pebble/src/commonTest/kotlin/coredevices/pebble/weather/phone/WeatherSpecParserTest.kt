package coredevices.pebble.weather.phone

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class WeatherSpecParserTest {
    private fun refusal(text: String, list: Boolean = false) =
        (parsePhoneWeather(text, list, NOW, UTC) as? ParsedWeather.Refused)?.reason

    @Test
    fun aFullPayloadGivesAPlaceWithinBounds() {
        val place = assertNotNull(placeOf(spec(current = true)))
        assertEquals("Berlin", place.name)
        assertTrue(place.current)
        assertEquals(52.5, place.latitude)
        assertEquals(13.4, place.longitude)
        assertEquals(PhoneWeatherNow(283, 281, 500, 18.4, 270), place.now)
        assertEquals(8, place.days.size)
        assertEquals(listOf(286, 287, 288), place.days.take(3).map { it.highKelvin })
        assertEquals(73, place.hours.size)
        assertTrue(listOf(place).isWithinBounds(NOW))
        assertFalse(CANARY_TEXT in place.toString())
    }

    @Test
    fun quickWeatherSendsLessAndIsAccepted() {
        val place = placeOf(
            spec().without("feelsLikeTemp", "uvIndex", "latitude", "longitude", "isCurrentLocation", "hourly", "sunRise", "sunSet")
                .editDays { _, day -> day.without("sunRise", "sunSet", "uvIndex", "windSpeed", "windDirection", "precipProbability") }
        )
        assertNotNull(place)
        assertNull(place.now.feelsLikeKelvin)
        assertNull(place.latitude)
        assertEquals(8, place.days.size)
        assertTrue(listOf(place).isWithinBounds(NOW))
    }

    @Test
    fun theListFormHoldsUpToFivePlacesAndOneCurrent() {
        val parsed = parse(JsonArray(List(7) { spec("Place $it", current = true) })) as ParsedWeather.Places
        assertEquals(List(5) { "Place $it" }, parsed.places.map { it.name })
        assertEquals(listOf(true, false, false, false, false), parsed.places.map { it.current })
    }

    @Test
    fun oneBadPlaceDoesNotTakeTheOthersAway() {
        val parsed = parse(JsonArray(listOf(JsonNull, spec("Bad").without("currentTemp"), spec("Good")))) as ParsedWeather.Places
        assertEquals(listOf("Good"), parsed.places.map { it.name })
    }

    @Test
    fun wrongFormsAreRefused() {
        assertEquals(PhoneWeatherRefusal.BadData, refusal(""))
        assertEquals(PhoneWeatherRefusal.BadData, refusal("nonsense"))
        assertEquals(PhoneWeatherRefusal.BadData, refusal("""{"timestamp":"""))
        assertEquals(PhoneWeatherRefusal.BadData, refusal("[${spec()}]", list = false))
        assertEquals(PhoneWeatherRefusal.BadData, refusal("${spec()}", list = true))
        assertEquals(PhoneWeatherRefusal.NoUsablePlace, refusal("{}"))
        assertEquals(PhoneWeatherRefusal.NoUsablePlace, refusal("[]", list = true))
    }

    @Test
    fun deepNestingIsRefusedBeforeTheJsonIsRead() {
        val deep = "[".repeat(200_000) + "]".repeat(200_000)
        assertEquals(PhoneWeatherRefusal.BadData, refusal(deep, list = true))
        // A good place with a field that Orb does not know, nested one level too deep and not.
        val unknown = { levels: Int -> "${spec()}".dropLast(1) + ""","x":${"[".repeat(levels)}${"]".repeat(levels)}}""" }
        assertEquals(PhoneWeatherRefusal.BadData, refusal(unknown(8)))
        assertNull(refusal(unknown(7)))
        val nested = { levels: Int -> """{"x":${"[".repeat(levels)}${"]".repeat(levels)}}""" }
        assertFalse(nestsDeeperThan(nested(7), 8))
        assertTrue(nestsDeeperThan(nested(8), 8))
        // Brackets in a text are no nesting, also after an escaped quote.
        assertFalse(nestsDeeperThan("""{"x":"\"${"[".repeat(50)}"}""", 8))
    }

    /** Each needed field at both bounds, one step outside, and with a wrong type. */
    @Test
    fun aNeededFieldOutOfBoundsDropsThePlace() {
        for (field in listOf("currentTemp", "todayMaxTemp", "todayMinTemp")) {
            for (good in listOf(173, 343)) assertNotNull(placeOf(spec().with(field, good)), "$field $good")
            for (bad in listOf(172, 344, -1, 0)) assertNull(placeOf(spec().with(field, bad)), "$field $bad")
            assertNull(placeOf(spec().with(field, "283")), "$field as a text")
            assertNull(placeOf(spec().with(field, 1e300)), "$field huge")
            assertNull(placeOf(spec().without(field)), "$field missing")
        }
        assertNull(placeOf(spec().without("timestamp")))
        assertNull(placeOf(spec().with("timestamp", "$NOW")))
        assertNull(placeOf(spec().with("location", 5)))
    }

    @Test
    fun anOptionalFieldOutOfBoundsIsMissing() {
        fun check(field: String, good: List<Number>, bad: List<Number>, value: (PhoneWeatherPlace) -> Any?) {
            for (number in good) assertNotNull(value(placeOf(spec().with(field, number))!!), "$field $number")
            for (number in bad) assertNull(value(placeOf(spec().with(field, number))!!), "$field $number")
            assertNull(value(placeOf(spec().with(field, "1"))!!), "$field as a text")
            assertNull(value(placeOf(spec().with(field, JsonNull))!!), "$field null")
        }
        check("feelsLikeTemp", listOf(173, 343), listOf(172, 344)) { it.now.feelsLikeKelvin }
        check("windSpeed", listOf(0, 500), listOf(-0.1, 500.1, 1e308)) { it.now.windKmh }
        check("windDirection", listOf(0, 360), listOf(-1, 361)) { it.now.windDegrees }
        check("currentHumidity", listOf(0, 100), listOf(-1, 101)) { it.days[0].humidity }
        check("precipProbability", listOf(0, 100), listOf(-1, 101)) { it.days[0].rainChance }
        check("uvIndex", listOf(0, 30), listOf(-0.1, 30.1)) { it.days[0].uvIndex }
        check("latitude", listOf(-90, 90), listOf(-90.1, 90.1)) { it.latitude }
        check("longitude", listOf(-180, 180), listOf(-180.1, 180.1)) { it.longitude }
        check("sunRise", listOf(sunRise(0)), listOf(sunRise(3), 0, -5)) { it.days[0].sunRise }
        check("sunSet", listOf(sunRise(0) + 1, sunRise(0) + DAY), listOf(sunRise(0), sunRise(0) + DAY + 1)) { it.days[0].sunSet }
    }

    @Test
    fun oneCoordinateAloneIsNone() {
        assertNull(placeOf(spec().without("latitude"))!!.longitude)
    }

    @Test
    fun anUnknownConditionCodeIsNotAvailable() {
        for (code in listOf(0, -1, 199, 805, Int.MAX_VALUE)) {
            assertEquals(UNKNOWN_CODE, placeOf(spec().with("currentConditionCode", code))!!.now.code)
        }
    }

    @Test
    fun aTimestampAheadOfTheClockIsTheTimeOfReceiptOrRefused() {
        assertEquals(NOW, placeOf(spec(timestamp = NOW + 9 * 60))!!.updatedAt)
        assertNotNull(placeOf(spec(timestamp = NOW + 10 * 60)))
        assertNull(placeOf(spec(timestamp = NOW + 10 * 60 + 1)))
        assertNull(placeOf(spec(timestamp = NOW + 1000 * DAY)))
        assertNull(placeOf(spec(timestamp = 1)))
    }

    @Test
    fun theListOfDaysStartsTomorrow() {
        assertEquals(listOf(286, 287, 288), placeOf(spec(days = 2))!!.days.map { it.highKelvin })
        // The same without sun times, where only the order speaks.
        val plain = spec(days = 2).without("sunRise").editDays { _, day -> day.without("sunRise") }
        assertEquals(listOf(286, 287, 288), placeOf(plain)!!.days.map { it.highKelvin })
    }

    @Test
    fun aListThatStartsTodayIsReadByItsSunrise() {
        val spec = spec(days = 3).editDays { index, day ->
            day.with("sunRise", sunRise(index)).with("sunSet", sunRise(index) + 12 * HOUR)
        }
        // The first entry is today again, so tomorrow is the second one.
        assertEquals(listOf(286, 288, 289), placeOf(spec)!!.days.map { it.highKelvin })
    }

    @Test
    fun aPlaceFarAheadOfThePhonesCalendarKeepsItsDays() {
        // Local sunrise of a place 20 hours ahead of the phone lies on the day before.
        val shift = -20 * HOUR
        val spec = spec(days = 2).with("sunRise", sunRise(0) + shift).with("sunSet", sunRise(0) + shift + 12 * HOUR)
            .editDays { index, day -> day.with("sunRise", sunRise(index + 1) + shift).with("sunSet", sunRise(index + 1) + shift + 12 * HOUR) }
        val place = placeOf(spec)!!
        assertEquals(listOf(286, 287, 288), place.days.map { it.highKelvin })
        assertTrue(place.days.all { it.sunRise != null })
    }

    @Test
    fun aDayWithoutAHighOrLowEndsTheList() {
        val spec = spec().editDays { index, day -> if (index == 2) day.without("maxTemp") else day }
        assertEquals(listOf(286, 287, 288), placeOf(spec)!!.days.map { it.highKelvin })
        assertNull(placeOf(spec().editDays { index, day -> if (index == 0) day.without("minTemp") else day }), "no tomorrow")
        assertNull(placeOf(spec(days = 0)))
    }

    @Test
    fun hoursAreInOrderAndNearThePresent() {
        fun hours(vararg at: Long) = spec().with("hourly", JsonArray(at.map {
            JsonObject(mapOf("timestamp" to JsonPrimitive(it), "temp" to JsonPrimitive(280), "conditionCode" to JsonPrimitive(800)))
        }))
        assertEquals(listOf(NOW, NOW + 5), placeOf(hours(NOW, NOW, NOW - 1, NOW + 5, NOW + 40 * DAY, Long.MAX_VALUE))!!.hours.map { it.at })
        assertEquals(MAX_HOURS, placeOf(hours(*LongArray(1000) { NOW + it }))!!.hours.size)
    }

    @Test
    fun namesLoseWhatIsNoPlainText() {
        assertEquals("Sankt Peter", cleanPlaceName("  Sankt \n\t Peter  "))
        assertEquals("Berlin", cleanPlaceName("‮Ber​lin⁦\u0000﻿"))
        assertEquals("Ab", cleanPlaceName("A\uD83Db\uDE00"))
        assertEquals("Zürich 東京", cleanPlaceName("Zürich 東京"))
        assertEquals("x".repeat(32), cleanPlaceName("x".repeat(500)))
        // 21 characters of three bytes are 63 bytes.
        assertEquals(21, cleanPlaceName("東".repeat(40)).length)
        val once = cleanPlaceName("a ".repeat(40))
        assertEquals(once, cleanPlaceName(once))
    }

    @Test
    fun aPlaceWithoutANameIsOnlyTheCurrentOne() {
        assertNull(placeOf(spec(name = "​")))
        assertEquals(CURRENT_PLACE_NAME, placeOf(spec(name = " ", current = true))!!.name)
    }

    @Test
    fun brokenPayloadsEndInARefusalOrInBoundedPlaces() {
        val random = Random(20260310)
        val text = JsonArray(listOf(spec(days = 3), spec("Paris", current = true, days = 2))).toString()
        val pieces = listOf("-", "9999999999999999999", "1e999", "null", "\"", "[", "]", "{", "}", ",", "NaN", "\\u202e", "0", "true", "\uD800")
        var accepted = 0
        repeat(10_000) {
            val broken = StringBuilder(text)
            repeat(random.nextInt(1, 4)) {
                val at = random.nextInt(broken.length)
                when (random.nextInt(3)) {
                    0 -> broken.deleteRange(at, minOf(broken.length, at + random.nextInt(1, 12)))
                    1 -> broken.insert(at, pieces.random(random))
                    else -> broken[at] = text.random(random)
                }
            }
            val parsed = parsePhoneWeather(broken.toString(), list = true, receivedAt = NOW, timeZone = UTC)
            if (parsed is ParsedWeather.Places) {
                accepted++
                assertTrue(parsed.places.isWithinBounds(NOW), broken.toString())
            }
        }
        assertTrue(accepted > 1_000, "the changes should leave some payloads readable")
    }

    @Test
    fun theBoundsAreCheckedAgainOutsideTheParser() {
        val place = placeOf(spec())!!
        assertTrue(listOf(place).isWithinBounds(NOW))
        for (bad in listOf(
            place.copy(name = "a‮b"), place.copy(name = ""), place.copy(updatedAt = NOW + 1), place.copy(latitude = 52.52),
            place.copy(longitude = null), place.copy(days = place.days.take(1)), place.copy(hours = place.hours.reversed()),
            place.copy(now = place.now.copy(kelvin = 400)), place.copy(now = place.now.copy(code = 5)),
            place.copy(days = place.days.map { it.copy(humidity = 101) }), place.copy(days = place.days.map { it.copy(sunSet = null) }),
            place.copy(hours = place.hours.map { it.copy(uvIndex = Double.NaN) }),
        )) assertFalse(listOf(bad).isWithinBounds(NOW), bad.toString().take(200))
        assertFalse(List(6) { place }.isWithinBounds(NOW))
        assertFalse(emptyList<PhoneWeatherPlace>().isWithinBounds(NOW))
    }

    /** Breezy Weather sends up to sixteen days. */
    @Test
    fun aLongForecastIsCutAndNotRefused() {
        val place = placeOf(spec(days = 15))!!
        assertEquals(MAX_DAYS, place.days.size)
        assertTrue(listOf(place).isWithinBounds(NOW))
    }

    @Test
    fun sunTimesOfAnotherDayAreMissing() {
        fun moved(days: Int) = spec().with("sunRise", sunRise(days)).with("sunSet", sunRise(days) + 12 * HOUR)
        assertEquals(sunRise(0), placeOf(moved(0))!!.days.first().sunRise)
        // A place can be a day ahead of the phone.
        assertEquals(sunRise(1), placeOf(moved(1))!!.days.first().sunRise)
        for (days in listOf(-3, 2, 5)) {
            val today = placeOf(moved(days))!!.days.first()
            assertNull(today.sunRise, "$days")
            assertNull(today.sunSet, "$days")
        }
    }
}
