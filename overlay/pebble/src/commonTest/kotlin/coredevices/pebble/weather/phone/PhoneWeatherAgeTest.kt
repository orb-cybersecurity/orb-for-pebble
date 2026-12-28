package coredevices.pebble.weather.phone

import kotlinx.datetime.TimeZone
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Instant

class PhoneWeatherAgeTest {
    private val place = placeOf(spec())!!
    private fun at(hours: Double) = place.at(NOW + (hours * HOUR).toLong(), NOW, dateOf(NOW, UTC), UTC)

    @Test
    fun itIsShownAsReceivedForSixHours() {
        assertEquals(place, at(0.0))
        assertEquals(place, at(5.0))
        assertEquals(place, at(6.0))
    }

    @Test
    fun afterThatTheNearestHourIsThePresent() {
        val present = at(7.0)!!
        assertEquals(place.hours.first { it.at == NOW + 7 * HOUR }.kelvin, present.now.kelvin)
        assertNull(present.now.feelsLikeKelvin)
        assertNull(place.copy(hours = emptyList()).at(NOW + 7 * HOUR, NOW, dateOf(NOW, UTC), UTC), "nothing to say about the present")
        val lastHour = place.copy(hours = place.hours.filter { it.at <= NOW + 7 * HOUR })
        assertNotNull(lastHour.at(NOW + 8 * HOUR + HOUR / 2, NOW, dateOf(NOW, UTC), UTC))
        assertNull(lastHour.at(NOW + 8 * HOUR + HOUR / 2 + 1, NOW, dateOf(NOW, UTC), UTC))
    }

    @Test
    fun aNewDateMovesTheDays() {
        val tomorrow = at(13.0)!!
        assertEquals(place.days.drop(1), tomorrow.days)
        assertNull(place.copy(days = place.days.take(2)).at(NOW + 13 * HOUR, NOW, dateOf(NOW, UTC), UTC), "tomorrow would be missing")
    }

    /** Evening in Los Angeles is the next morning in Berlin, but the forecast still starts at the day before. */
    @Test
    fun aJourneyToAnotherTimeZoneMovesTheDaysWithTheDate() {
        val received = time("2026-03-11T03:00:00Z")
        val firstDay = dateOf(received, TimeZone.of("America/Los_Angeles"))
        val there = place.copy(updatedAt = received)
        assertEquals(place.days.drop(1), there.at(received + HOUR / 2, received, firstDay, TimeZone.of("Europe/Berlin"))!!.days)
        assertEquals(place.days, there.at(received + HOUR / 2, received, firstDay, TimeZone.of("America/New_York"))!!.days)
    }

    @Test
    fun oldWeatherIsWithdrawn() {
        assertNotNull(at(35.0))
        assertNull(at(37.0))
    }

    @Test
    fun aClockThatWasSetBackWithdrawsIt() {
        assertNull(place.at(NOW - DAY, NOW, dateOf(NOW, UTC), UTC))
        assertNotNull(place.at(NOW - 5 * 60, NOW, dateOf(NOW, UTC), UTC))
    }

    private fun time(text: String) = Instant.parse(text).epochSeconds

    /** What the firmware does in weather_service.c: a record from before the start of yesterday is dropped. */
    private fun watchDrops(updatedAt: Long, now: Long, timeZone: TimeZone) = updatedAt < startOfDay(now, timeZone) - DAY

    @Test
    fun orbNeverKeepsWhatTheWatchDrops() {
        val berlin = TimeZone.of("Europe/Berlin")
        val justAfterMidnight = time("2026-03-10T00:10:00Z")
        assertTrue(isExpired(justAfterMidnight - 24 * HOUR - 11 * 60, justAfterMidnight, UTC))
        assertFalse(isExpired(justAfterMidnight - 23 * HOUR, justAfterMidnight, UTC))
        val evening = time("2026-03-10T23:00:00Z")
        assertFalse(isExpired(evening - 35 * HOUR, evening, UTC))
        // The watch would still keep this one.
        assertFalse(watchDrops(evening - 37 * HOUR, evening, UTC))
        assertTrue(isExpired(evening - 37 * HOUR, evening, UTC))
        // Also around the two days of 2026 on which the clocks change.
        for (day in listOf("2026-03-10", "2026-03-29", "2026-03-30", "2026-10-25", "2026-10-26")) {
            for (quarter in 0 until 96) for (age in 0..160) {
                val now = time("${day}T00:00:00Z") + quarter * 900
                val updatedAt = now - age * 900
                if (watchDrops(updatedAt, now, berlin)) assertTrue(isExpired(updatedAt, now, berlin), "$day $quarter $age")
            }
        }
    }
}
