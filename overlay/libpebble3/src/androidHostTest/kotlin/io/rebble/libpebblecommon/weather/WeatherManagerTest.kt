package io.rebble.libpebblecommon.weather

import io.rebble.libpebblecommon.database.dao.WeatherAppRealDao
import io.rebble.libpebblecommon.database.entity.AppPrefsEntryDao
import io.rebble.libpebblecommon.database.entity.WeatherAppEntry
import io.rebble.libpebblecommon.di.LibPebbleCoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import java.lang.reflect.Proxy
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.uuid.Uuid

@OptIn(ExperimentalCoroutinesApi::class)
class WeatherManagerTest {
    private val calls = mutableListOf<String>()
    private var stored = emptyList<WeatherAppEntry>()

    private inline fun <reified T> recording(crossinline answer: (String, Array<Any?>) -> Any? = { _, _ -> Unit }): T =
        Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, arguments ->
            // A suspend function is on the class with its continuation as the last argument.
            answer(method.name.substringBefore('-'), arguments ?: emptyArray())
        } as T

    private fun place(name: String) = WeatherLocationData.WeatherLocationDataPopulated(
        key = Uuid.random(), currentTemp = 1, currentWeatherType = WeatherType.Sun, todayHighTemp = 2, todayLowTemp = 0,
        tomorrowWeatherType = WeatherType.Sun, tomorrowHighTemp = 2, tomorrowLowTemp = 0, lastUpdateTimeUtcSecs = 5,
        isCurrentLocation = false, locationName = name, forecastShort = "Clear", latitude = 52.5, longitude = 13.4,
    )

    private val dao = recording<WeatherAppRealDao> { name, arguments ->
        when (name) {
            "getAllFlow" -> flowOf(emptyList<WeatherAppEntry>())
            "getAll" -> stored
            "insertOrReplace" -> {
                @Suppress("UNCHECKED_CAST")
                stored = arguments[0] as List<WeatherAppEntry>
                calls += "store ${stored.size}"
            }
            else -> { calls += name }
        }
    }

    private fun TestScope.manager() =
        WeatherManager(dao, LibPebbleCoroutineScope(backgroundScope.coroutineContext), recording<AppPrefsEntryDao>())

    /** Here nothing that is launched runs before the caller waits. */
    @Test
    fun anUpdateDoesNotComeAfterTheClearingThatFollowedIt() = runTest(StandardTestDispatcher()) {
        val manager = manager()
        manager.updateWeatherData(listOf(place("Berlin")))
        manager.clearWeatherData()
        runCurrent()
        assertEquals(emptyList(), stored)
    }

    @Test
    fun clearingMarksTheRecordsAndThenEmptiesTheirCoordinates() = runTest(UnconfinedTestDispatcher()) {
        val manager = manager()
        manager.updateWeatherData(listOf(place("Berlin"), place("Paris")))
        assertEquals(listOf("store 2"), calls)
        calls.clear()

        manager.clearWeatherData()
        assertEquals(listOf("markForDeletion", "markForDeletion", "store 0", "clearCoordinates"), calls)
    }
}
