package coredevices.pebble.weather.phone

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class PhoneWeatherStatusTest {
    private val stored = StoredWeather(NOW, attested = false, withKeys(listOf(placeOf(spec())!!), emptyList()), dateOf(NOW, UTC))
    private val on = PhoneWeatherState(supported = true, on = true, marker = PhoneWeatherMarker(KnownWeatherApp.BreezyWeather.packageName, "ab"))
    private fun text(state: PhoneWeatherState, now: Long = NOW) = phoneWeatherText(state, now, UTC)

    @Test
    fun eachStateSaysWhatToDo() {
        assertTrue("Android 13" in text(on.copy(supported = false, on = false)))
        assertTrue(text(on.copy(on = false)).startsWith("Off."))
        assertTrue("off on this phone" in text(on.copy(on = false, offAfterRestore = true)))
        assertTrue("Install a weather app" in text(on))
        assertTrue("tick Orb" in text(on.copy(installed = listOf(KnownWeatherApp.BreezyWeather))))
        assertTrue("QuickWeather" in text(on.copy(installed = listOf(KnownWeatherApp.QuickWeather))))
        assertTrue("no longer installed" in text(on.copy(weather = stored, sourceMissing = true)))
    }

    @Test
    fun onlyAnAttestedPayloadNamesItsSender() {
        assertEquals("Received at 12:00. 1 place. Sender not verified.", text(on.copy(weather = stored)))
        assertEquals("Received at 12:00. 1 place. Sent by Breezy Weather.", text(on.copy(weather = stored.copy(attested = true))))
        assertTrue("9 hours ago" in text(on.copy(weather = stored), NOW + 9 * HOUR))
    }

    @Test
    fun aRefusalIsShownUntilWeatherArrives() {
        val refused = on.copy(weather = stored, refusal = LastRefusal(PhoneWeatherRefusal.WrongSender, NOW + 5))
        assertTrue("was refused" in text(refused))
        assertTrue("could not be read" in text(refused.copy(refusal = LastRefusal(PhoneWeatherRefusal.BadData, NOW + 5))))
        assertTrue(text(refused.copy(refusal = LastRefusal(PhoneWeatherRefusal.BadData, NOW - 5))).startsWith("Received"))
    }
}
