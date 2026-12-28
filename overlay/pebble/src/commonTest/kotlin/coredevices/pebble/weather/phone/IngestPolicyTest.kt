package coredevices.pebble.weather.phone

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class IngestPolicyTest {
    private var clock = NOW
    private val limit = PhoneWeatherRateLimit { clock }
    private val breezy = KnownWeatherApp.BreezyWeather.packageName
    private val bound = PhoneWeatherMarker(breezy, "ab")

    private fun decide(
        version: Int = 34,
        action: String? = ACTION_GENERIC_WEATHER,
        sender: String? = null,
        on: Boolean = true,
        marker: PhoneWeatherMarker? = bound,
    ) = refusalOf(PhoneWeatherBroadcast(version, action, sender), on, marker, limit)

    @Test
    fun theDecisions() {
        assertNull(decide(sender = breezy))
        assertNull(decide(sender = null), "Android 13, or a sender that does not name itself")
        assertNull(decide(version = 33))
        assertEquals(PhoneWeatherRefusal.OldAndroid, decide(version = 32))
        assertEquals(PhoneWeatherRefusal.WrongAction, decide(action = "other"))
        assertEquals(PhoneWeatherRefusal.WrongAction, decide(action = null))
        assertEquals(PhoneWeatherRefusal.Off, decide(on = false))
        assertEquals(PhoneWeatherRefusal.Off, decide(marker = null), "the setting alone opens nothing")
        assertEquals(PhoneWeatherRefusal.WrongSender, decide(sender = "com.example"))
        assertEquals(PhoneWeatherRefusal.Unattested, decide(marker = bound.copy(attested = true)))
        assertNull(decide(marker = PhoneWeatherMarker(), sender = "com.example"), "another app: anyone")
    }

    @Test
    fun theSeventhAtOnceIsRefusedAndOneComesBackEachMinute() {
        repeat(6) { assertNull(decide()) }
        assertEquals(PhoneWeatherRefusal.RateLimited, decide())
        clock += 59
        assertEquals(PhoneWeatherRefusal.RateLimited, decide())
        clock += 1
        assertNull(decide())
        assertEquals(PhoneWeatherRefusal.RateLimited, decide())
        clock += DAY
        repeat(6) { assertNull(decide()) }
        assertEquals(PhoneWeatherRefusal.RateLimited, decide())
        clock -= 2 * DAY
        assertEquals(PhoneWeatherRefusal.RateLimited, decide())
        clock += 60
        assertNull(decide())
    }

    @Test
    fun whatIsRefusedBeforeUsesNothingOfTheLimit() {
        repeat(50) {
            decide(sender = "com.example")
            decide(marker = bound.copy(attested = true))
        }
        repeat(6) { assertNull(decide()) }
    }
}
