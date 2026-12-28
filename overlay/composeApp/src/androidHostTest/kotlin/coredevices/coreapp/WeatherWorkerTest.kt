package coredevices.coreapp

import androidx.work.NetworkType
import coredevices.util.CoreConfig
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.time.Duration.Companion.hours

class WeatherWorkerTest {
    @Test fun theJobNeedsNoNetwork() {
        val spec = weatherWorkRequest(3.hours).workSpec
        assertEquals(NetworkType.NOT_REQUIRED, spec.constraints.requiredNetworkType)
        assertEquals(3.hours.inWholeMilliseconds, spec.intervalDuration)
    }

    @Test fun itRunsOnlyWhileWeatherIsOn() {
        assertNull(weatherWorkInterval(CoreConfig()))
        assertEquals(2.hours, weatherWorkInterval(CoreConfig(phoneWeather = true, weatherSyncInterval = 2.hours)))
    }
}
