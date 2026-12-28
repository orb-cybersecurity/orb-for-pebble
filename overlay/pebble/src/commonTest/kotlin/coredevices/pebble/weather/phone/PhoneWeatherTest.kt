package coredevices.pebble.weather.phone

import com.russhwolf.settings.MapSettings
import coredevices.database.WeatherLocationDao
import coredevices.database.WeatherLocationEntity
import coredevices.pebble.weather.Day
import coredevices.pebble.weather.OpenWeather25Interceptor
import coredevices.pebble.weather.WeatherFetcher
import coredevices.pebble.weather.YahooWeatherInterceptor
import coredevices.util.CoreConfig
import coredevices.util.CoreConfigFlow
import coredevices.util.CoreConfigHolder
import io.rebble.libpebblecommon.connection.FakeLibPebble
import io.rebble.libpebblecommon.connection.LibPebble
import io.rebble.libpebblecommon.database.dao.WatchPreference
import io.rebble.libpebblecommon.database.entity.BoolWatchPref
import io.rebble.libpebblecommon.database.entity.NumberWatchPref
import io.rebble.libpebblecommon.database.entity.TimelinePin
import io.rebble.libpebblecommon.weather.WeatherLocationData
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.TestResult
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.yield
import kotlinx.datetime.TimeZone
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Clock
import kotlin.time.Instant
import kotlin.uuid.Uuid

private const val CERTIFICATE = "c0ffee"

private class FakePlatform(override val supported: Boolean = true) : PhoneWeatherPlatform {
    val files = mutableMapOf<String, String>()
    var enabled = false
    val signedBy = mutableMapOf(KnownWeatherApp.BreezyWeather.packageName to CERTIFICATE)
    override fun setReceiverEnabled(enabled: Boolean) { this.enabled = enabled }
    override fun isInstalled(packageName: String) = packageName in signedBy
    override fun certificateOf(packageName: String) = signedBy[packageName]
    override fun isSignedBy(packageName: String, certificate: String) = signedBy[packageName] == certificate
    override fun gunzip(data: ByteArray, limit: Int) = data.takeIf { it.size <= limit }
    override fun readFile(name: String) = files[name]
    override fun writeFile(name: String, text: String) { files[name] = text }
    override fun deleteFile(name: String) { files -= name }
}

private class FakeDao : WeatherLocationDao {
    val rows = MutableStateFlow(emptyList<WeatherLocationEntity>())
    override suspend fun upsert(location: WeatherLocationEntity) {
        rows.value = (rows.value.filter { it.key != location.key } + location).sortedBy { it.orderIndex }
    }
    /** Runs before each delete, to stop there. */
    var onDelete: suspend () -> Unit = {}
    override suspend fun delete(location: WeatherLocationEntity) { onDelete(); rows.value = rows.value.filter { it.key != location.key } }
    override suspend fun updateOrder(key: Uuid, newIndex: Int) = error("not used")
    override fun getAllLocationsFlow() = rows
    /** Runs before each read. */
    var onRead: () -> Unit = {}
    override suspend fun getAllLocations(): List<WeatherLocationEntity> { onRead(); return rows.value }
}

private class FakeWatch(private val base: FakeLibPebble = FakeLibPebble()) : LibPebble by base {
    var weather = listOf<WeatherLocationData.WeatherLocationDataPopulated>()
    var updates = 0
    var coordinatesCleared = 0
    val pins = mutableMapOf<Uuid, TimelinePin>()
    val deletedPins = mutableSetOf<Uuid>()
    val prefs = mutableListOf<WatchPreference<*>>()
    override val watchPrefs = MutableStateFlow<List<WatchPreference<*>>>(
        listOf(WatchPreference(BoolWatchPref.BacklightColorDayNightEnabled, true))
    )
    override fun updateWeatherData(weatherData: List<WeatherLocationData>) {
        updates++
        weather = weatherData.map { it as WeatherLocationData.WeatherLocationDataPopulated }
    }
    override suspend fun clearWeatherData() {
        weather = emptyList()
        coordinatesCleared++
    }
    override fun insertOrReplace(pin: TimelinePin) { pins[pin.itemId] = pin }
    override fun delete(pinUuid: Uuid) {
        pins -= pinUuid
        deletedPins += pinUuid
    }
    override fun setWatchPref(watchPref: WatchPreference<*>) { prefs += watchPref }
}

private class Extras(val gz: () -> ByteArray? = { null }, val text: () -> String? = { null }) : PhoneWeatherExtras {
    var reads = 0
    override fun gzip(): ByteArray? { reads++; return gz() }
    override fun json(): String? { reads++; return text() }
}

@OptIn(ExperimentalCoroutinesApi::class)
class PhoneWeatherTest {
    // The code under test uses the zone of the machine, so the times are of a real day at noon there.
    private var clock = NOW
    private val breezy = KnownWeatherApp.BreezyWeather.packageName
    private val settings = MapSettings("migrated_weather_units_to_watch_pref" to true, "migrated_uk_weather_units_to_temperature_pref" to true)
    private val dao = FakeDao()
    private val watch = FakeWatch()

    private inner class App(val platform: FakePlatform = FakePlatform(), config: CoreConfig? = null) {
        val holder = CoreConfigHolder(CoreConfig(), settings, Json { ignoreUnknownKeys = true }).also { h -> config?.let(h::update) }
        val time = object : Clock { override fun now() = Instant.fromEpochSeconds(clock) }
        val store = PhoneWeatherStore(platform)
        val fetcher = WeatherFetcher(CoreConfigFlow(holder.config), watch, time, settings, store)
        val phone = PhoneWeather(platform, store, holder, dao, fetcher, watch, settings, time)
        val answers = LocalWeatherAnswers(store, time)

        fun CoroutineScope.send(extras: Extras, sender: String? = null, version: Int = 34) =
            phone.offer(PhoneWeatherBroadcast(version, ACTION_GENERIC_WEATHER, sender), extras, this)
        fun CoroutineScope.send(vararg specs: JsonObject, sender: String? = null) =
            send(Extras(gz = { "[${specs.joinToString()}]".encodeToByteArray() }), sender)
    }

    private fun test(block: suspend CoroutineScope.() -> Unit): TestResult = runTest(UnconfinedTestDispatcher()) {
        (this as TestScope).backgroundScope.block()
    }

    private val PhoneWeather.reason get() = lastRefusal.value?.reason

    @Test
    fun nothingIsTakenUntilTheUserTurnsItOn() = test {
        val app = App()
        app.phone.start()
        assertFalse(app.holder.config.value.phoneWeather)
        assertFalse(app.platform.enabled)
        val extras = Extras()
        with(app) { send(extras) }
        assertEquals(0, extras.reads)
        assertEquals(0, watch.updates)
    }

    @Test
    fun weatherGoesFromTheBroadcastToTheWatch() = test {
        val app = App()
        app.phone.start()
        assertTrue(app.phone.turnOn(KnownWeatherApp.BreezyWeather))
        assertTrue(app.platform.enabled)
        with(app) { send(spec("Berlin", current = true), spec("Paris")) }

        assertEquals(listOf("Berlin", "Paris"), watch.weather.map { it.locationName })
        val berlin = watch.weather.first()
        assertEquals(10, berlin.currentTemp)
        assertEquals("Rain", conditionOf(501).phrase)
        assertEquals("Light rain", berlin.forecastShort)
        assertEquals(NOW, berlin.lastUpdateTimeUtcSecs)
        assertTrue(berlin.isCurrentLocation)
        assertEquals(CURRENT_PLACE_KEY, berlin.key)
        assertEquals(6, watch.pins.size)
        assertEquals(setOf(NumberWatchPref.BacklightColorSunriseMinute, NumberWatchPref.BacklightColorSunsetMinute), watch.prefs.map { it.pref }.toSet())
        assertEquals(NOW, app.store.mappedAt)
        assertNull(app.phone.reason)
    }

    /** The full coordinates go nowhere, and the rounded ones only into the watch's record. */
    @Test
    fun fullCoordinatesAndForeignTextsAreKeptNowhere() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        assertEquals(52.5, watch.weather.single().latitude)
        assertEquals(13.4, watch.weather.single().longitude)
        assertTrue(dao.rows.value.all { it.latitude == null && it.longitude == null })
        val kept = app.platform.files.toString() + settings.keys.map { settings.getStringOrNull(it) } + watch.weather + watch.pins + dao.rows.value
        for (canary in listOf("52.52", "13.40", CANARY_TEXT)) assertFalse(canary in kept, canary)
    }

    @Test
    fun keysStayWithTheirPlacesAndAreRandom() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec("Berlin"), spec("Paris"), spec("Berlin")) }
        val first = dao.rows.value
        assertEquals(3, first.map { it.key }.toSet().size)
        with(app) { send(spec("Paris"), spec("Berlin")) }
        assertEquals(listOf(first[1].key, first[0].key), dao.rows.value.map { it.key })
        assertEquals(listOf("Paris", "Berlin"), watch.weather.map { it.locationName })
        val other = withKeys(listOf(placeOf(spec("Berlin"))!!), emptyList())
        assertNotEquals(first[0].key, other.single().key)
    }

    @Test
    fun withoutSunTimesThereAreNoPinsAndTheBacklightStays() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec(current = true).without("sunRise").editDays { index, day -> if (index == 0) day.without("sunSet") else day }) }
        assertEquals(1, watch.weather.size)
        assertEquals(setOf(Day.DayAfterTomorrow.dayUuid, Day.DayAfterTomorrow.nightUuid), watch.pins.keys)
        assertTrue(watch.prefs.isEmpty())
    }

    @Test
    fun aRefusedPayloadChangesNothing() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        val before = watch.weather to dao.rows.value
        with(app) { send(spec().without("currentTemp")) }
        assertEquals(PhoneWeatherRefusal.NoUsablePlace, app.phone.reason)
        with(app) { send(Extras(text = { "nonsense" })) }
        assertEquals(PhoneWeatherRefusal.BadData, app.phone.reason)
        with(app) { send(Extras()) }
        assertEquals(PhoneWeatherRefusal.NoData, app.phone.reason)
        with(app) { send(Extras(gz = { ByteArray(MAX_GZIP_BYTES + 1) })) }
        assertEquals(PhoneWeatherRefusal.TooLarge, app.phone.reason)
        with(app) { send(Extras(text = { " ".repeat(MAX_JSON_LENGTH + 1) })) }
        assertEquals(PhoneWeatherRefusal.TooLarge, app.phone.reason)
        assertEquals(before, watch.weather to dao.rows.value)
        assertEquals(1, watch.updates)
    }

    /** A crafted extra fails with more than exceptions, and the next payload must still be taken. */
    @Test
    fun anExtraThatThrowsHarmsNothing() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        for (thrown in listOf(IllegalStateException(), Error("stack or memory"))) {
            with(app) { send(Extras(gz = { throw thrown })) }
            assertEquals(PhoneWeatherRefusal.BadExtras, app.phone.reason)
        }
        with(app) { send(spec()) }
        assertEquals(1, watch.weather.size)
    }

    @Test
    fun theSeventhPayloadIsRefusedUnopened() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { repeat(6) { send(spec()) } }
        val seventh = Extras()
        with(app) { send(seventh) }
        assertEquals(0, seventh.reads)
        assertEquals(6, watch.updates)
    }

    @Test
    fun onceTheChosenAppNamesItselfOthersAreRefused() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(KnownWeatherApp.BreezyWeather)
        with(app) { send(spec("Before")) }
        assertEquals(1, watch.updates)
        assertFalse(app.store.weather.value!!.attested)
        with(app) { send(spec("Attested"), sender = breezy) }
        assertTrue(app.store.weather.value!!.attested)

        // Also after a restart: a new app on the same files.
        val again = App(app.platform)
        again.phone.start()
        val updates = watch.updates
        val forged = Extras()
        with(again) { send(forged) }
        assertEquals(PhoneWeatherRefusal.Unattested, again.phone.reason)
        with(again) { send(forged, sender = "com.example") }
        assertEquals(PhoneWeatherRefusal.WrongSender, again.phone.reason)
        assertEquals(0, forged.reads)
        assertEquals(updates, watch.updates)
        assertEquals("Attested", watch.weather.single().locationName)

        again.phone.turnOn(KnownWeatherApp.BreezyWeather)
        with(again) { send(spec("Chosen again")) }
        assertEquals("Chosen again", watch.weather.single().locationName)
    }

    @Test
    fun anAppThatIsGoneOrSignedByOthersIsNotTheChosenOne() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(KnownWeatherApp.BreezyWeather)
        app.platform.signedBy[breezy] = "other"
        assertTrue(app.phone.isSourceMissing())
        val extras = Extras()
        with(app) { send(extras) }
        assertEquals(0, extras.reads)
        assertEquals(0, watch.updates)
        assertFalse(app.phone.turnOn(KnownWeatherApp.QuickWeather), "not installed")
    }

    @Test
    fun turningItOffTakesEverythingAway() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        watch.deletedPins.clear()
        val cleared = watch.coordinatesCleared
        app.phone.turnOff()
        assertFalse(app.platform.enabled)
        assertFalse(app.holder.config.value.phoneWeather)
        assertTrue(app.platform.files.isEmpty())
        assertTrue(dao.rows.value.isEmpty())
        assertTrue(watch.weather.isEmpty())
        assertEquals(cleared + 1, watch.coordinatesCleared)
        assertEquals(Day.entries.flatMap { listOf(it.dayUuid, it.nightUuid) }.toSet(), watch.deletedPins)
        app.fetcher.update()
        assertTrue(watch.weather.isEmpty())
    }

    /** The switch is on a screen, and leaving the screen cancels what the switch has started. */
    @Test
    fun leavingTheSettingsDoesNotStopTurningItOff() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        val screen = Job()
        dao.onDelete = { screen.cancel(); yield() }
        launch(screen) { app.phone.turnOff() }
        assertTrue(screen.isCancelled)
        assertTrue(dao.rows.value.isEmpty())
        assertTrue(watch.weather.isEmpty())
        assertTrue(watch.pins.isEmpty())
    }

    /** Android can end the process at any time. */
    @Test
    fun theNextStartFinishesTurningItOff() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        dao.onDelete = { throw IllegalStateException("the process ends here") }
        assertFailsWith<IllegalStateException> { app.phone.turnOff() }
        dao.onDelete = {}
        assertFalse(app.holder.config.value.phoneWeather)

        App(app.platform).phone.start()
        assertTrue(dao.rows.value.isEmpty())
        assertTrue(watch.weather.isEmpty())
        assertTrue(watch.pins.isEmpty())
    }

    @Test
    fun weatherOfTheFormerAppIsNotCreditedToTheNewOne() = test {
        val app = App()
        val quick = KnownWeatherApp.QuickWeather
        app.platform.signedBy[quick.packageName] = CERTIFICATE
        app.phone.start()
        app.phone.turnOn(KnownWeatherApp.BreezyWeather)
        with(app) { send(spec(), sender = breezy) }
        app.phone.turnOn(quick)
        val state = PhoneWeatherState(supported = true, on = true, marker = app.store.marker.value, weather = app.store.weather.value)
        assertFalse("Sent by" in phoneWeatherText(state, clock, UTC), phoneWeatherText(state, clock, UTC))
    }

    /** The first day of a payload is the day on which it was read, however long storing it takes. */
    @Test
    fun midnightBetweenReadingAndStoringMovesNoDay() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        clock = startOfDay(NOW, TimeZone.currentSystemDefault()) + DAY - 1
        val read = clock
        dao.onRead = { clock = read + 2 }
        with(app) { send(spec(now = read)) }
        // Today's high was 13 degrees and tomorrow's 14.
        assertEquals(14, watch.weather.single().todayHighTemp)
    }

    @Test
    fun turnedOffWhileAPayloadIsReadItIsNotUsed() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) {
            send(Extras(gz = {
                holder.update(holder.config.value.copy(phoneWeather = false))
                "[${spec()}]".encodeToByteArray()
            }))
        }
        assertNull(app.store.weather.value)
        assertTrue(dao.rows.value.isEmpty())
        assertEquals(0, watch.updates)
    }

    /** The background job can run between two steps of turning weather off. */
    @Test
    fun nothingGoesToTheWatchWhileItIsOff() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        app.holder.update(app.holder.config.value.copy(phoneWeather = false))
        app.fetcher.update()
        assertEquals(1, watch.updates)
    }

    /** The state of the receiver is kept by Android, which Orb does not rely on. */
    @Test
    fun aStartSetsTheReceiverToWhatTheSettingSays() = test {
        val app = App()
        app.platform.enabled = true
        app.phone.start()
        assertFalse(app.platform.enabled)
        app.phone.turnOn(null)
        app.platform.enabled = false
        App(app.platform).phone.start()
        assertTrue(app.platform.enabled)
    }

    @Test
    fun aRestoredSettingDoesNotOpenTheReceiver() = test {
        dao.upsert(WeatherLocationEntity(Uuid.random(), 0, "Old phone", null, null, false))
        settings.putBoolean(PhoneWeather.KEY_MIGRATED, true)
        val app = App(config = CoreConfig(phoneWeather = true))
        app.platform.enabled = true
        // Even before start() has run, the missing marker refuses.
        val extras = Extras()
        with(app) { send(extras) }
        assertEquals(0, extras.reads)

        app.phone.start()
        assertFalse(app.holder.config.value.phoneWeather)
        assertFalse(app.platform.enabled)
        assertTrue(dao.rows.value.isEmpty())
        assertEquals(1, watch.coordinatesCleared)
        assertTrue(app.phone.offAfterRestore.value)
        app.phone.noticeRestore()

        val again = App(app.platform)
        again.phone.start()
        assertFalse(again.phone.offAfterRestore.value)
        assertEquals(1, watch.coordinatesCleared)
    }

    @Test
    fun theOldServiceLeavesNothingBehind() = test {
        settings.putString("coreapp.config", """{"fetchWeather":true}""")
        dao.upsert(WeatherLocationEntity(Uuid.random(), 0, "Home", 52.520008, 13.404954, true))
        dao.upsert(WeatherLocationEntity(Uuid.random(), 1, "Paris", 48.85, 2.35, false))
        val app = App()
        app.phone.start()
        assertFalse(app.holder.config.value.phoneWeather)
        assertFalse(app.platform.enabled)
        assertTrue(dao.rows.value.isEmpty())
        assertEquals(1, watch.coordinatesCleared)
        assertEquals(6, watch.deletedPins.size)
        assertEquals(listOf("Home", "Paris"), app.phone.oldPlaces.value)

        assertEquals(listOf("Home", "Paris"), App(app.platform).phone.oldPlaces.value, "until the card is closed")
        app.phone.closeOldPlaces()
        val again = App(app.platform)
        again.phone.start()
        assertNull(again.phone.oldPlaces.value)
        assertFalse(settings.keys.any { "Paris" in settings.getStringOrNull(it).orEmpty() })
        assertEquals(1, watch.coordinatesCleared, "it runs once")
    }

    @Test
    fun whoHadWeatherOffGetsNoCard() = test {
        // A setting from before the tabs of the bar could be chosen is written anew as soon as it is read.
        settings.putString("coreapp.config", """{"fetchWeather":false}""")
        dao.upsert(WeatherLocationEntity(Uuid.random(), 0, "Home", 1.0, 1.0, true))
        val app = App()
        app.phone.start()
        assertNull(app.phone.oldPlaces.value)
        assertTrue(dao.rows.value.isEmpty())
    }

    @Test
    fun anOldAndroidCannotTurnItOn() = test {
        val app = App(FakePlatform(supported = false))
        app.phone.start()
        assertFalse(app.phone.turnOn(null))
        assertFalse(app.holder.config.value.phoneWeather)
        assertFalse(app.platform.enabled)
    }

    @Test
    fun theWatchFollowsTheClockWithoutANewPayload() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        clock = NOW + 7 * HOUR
        app.fetcher.update()
        assertEquals(NOW, watch.weather.single().lastUpdateTimeUtcSecs, "still the weather app's time")
        assertEquals(clock, app.store.mappedAt)
        clock = NOW + 37 * HOUR
        app.fetcher.update()
        assertTrue(watch.weather.isEmpty())
        assertTrue(watch.pins.isEmpty())
    }

    @Test
    fun aStoredFileThatIsNotWithinBoundsIsNotUsed() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec()) }
        assertNotNull(PhoneWeatherStore(app.platform).weather.value)
        app.platform.files[PhoneWeatherStore.WEATHER_FILE] = app.platform.files.getValue(PhoneWeatherStore.WEATHER_FILE).replace("Berlin", "Ber‮lin")
        assertNull(PhoneWeatherStore(app.platform).weather.value)
        app.platform.files[PhoneWeatherStore.WEATHER_FILE] = "nonsense"
        assertNull(PhoneWeatherStore(app.platform).weather.value)
    }

    private val openWeather = "https://api.openweathermap.org/data/2.5/weather"
    private fun yahoo(q: String) = "https://query.yahooapis.com/v1/public/yql?format=json&q=" + q.replace(" ", "%20").replace("\"", "%22")

    @Test
    fun oldWatchappsAreAnsweredAboutPlacesOrbHolds() = test {
        val app = App()
        app.phone.start()
        val open = OpenWeather25Interceptor(app.answers, app.time, app.holder)
        val old = YahooWeatherInterceptor(app.answers, app.holder)
        val near = "$openWeather?lat=52.6111&lon=13.4222&units=metric&appid=x"
        assertFalse(open.shouldIntercept(near), "no weather yet")
        app.phone.turnOn(null)
        with(app) { send(spec()) }

        assertTrue(open.servedLocally && old.servedLocally)
        assertTrue(open.shouldIntercept(near))
        val answer = open.onIntercepted(near, "GET", null, Uuid.random()).result
        assertTrue("\"temp\":10.0" in answer && "\"name\":\"Berlin\"" in answer && "52.6111" in answer, answer)
        assertFalse("52.5," in answer || "52.5}" in answer, "the stored place's own coordinates")
        assertFalse(open.shouldIntercept("$openWeather?lat=48.85&lon=2.35"), "Paris")
        assertFalse(open.shouldIntercept("$openWeather?lat=NaN&lon=13.4"))

        val byName = yahoo("select * from weather.forecast where woeid in (select woeid from geo.places(1) where text=\"berlin\") and u=\"c\"")
        assertTrue(old.shouldIntercept(byName))
        assertTrue("Berlin" in old.onIntercepted(byName, "GET", null, Uuid.random()).result)
        assertFalse(old.shouldIntercept(byName.replace("berlin", "berlin,%20de")))
        val number = { id: Int -> yahoo("select * from weather.forecast where woeid=$id and u=\"c\"") }
        assertFalse(old.shouldIntercept(number(1)), "no number given out yet")
        val place = yahoo("select woeid from geo.places(1) where text=\"(52.5,13.4)\"")
        assertTrue("\"woeid\":1" in old.onIntercepted(place, "GET", null, Uuid.random()).result)
        assertTrue(old.shouldIntercept(number(1)))
        assertFalse(old.shouldIntercept(number(2)) || old.shouldIntercept(number(0)))

        app.holder.update(app.holder.config.value.copy(interceptPKJSWeather = false))
        assertFalse(open.shouldIntercept(near) || old.shouldIntercept(byName))
        app.holder.update(app.holder.config.value.copy(interceptPKJSWeather = true))
        clock = NOW + 37 * HOUR
        assertFalse(open.shouldIntercept(near) || old.shouldIntercept(byName), "too old")
    }

    @Test
    fun aPlaceWithoutSunTimesAnswersNobody() = test {
        val app = App()
        app.phone.start()
        app.phone.turnOn(null)
        with(app) { send(spec().without("sunRise")) }
        assertNull(app.answers.near(52.5, 13.4))
    }
}
