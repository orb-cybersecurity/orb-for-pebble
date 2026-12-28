package coredevices.pebble.weather.phone

import co.touchlab.kermit.Logger
import com.russhwolf.settings.Settings
import coredevices.database.WeatherLocationDao
import coredevices.pebble.weather.WeatherFetcher
import coredevices.util.CoreConfigHolder
import io.rebble.libpebblecommon.connection.LibPebble
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.datetime.TimeZone
import kotlinx.serialization.json.Json
import kotlin.time.Clock

/** The two extras that Orb reads from a broadcast. Asking for one opens what another app has sent. */
interface PhoneWeatherExtras {
    fun gzip(): ByteArray?
    fun json(): String?
}

/** The last payload that was refused and could matter to the user. */
data class LastRefusal(val reason: PhoneWeatherRefusal, val at: Long)

/**
 * Weather from a weather app on the same phone. Orb asks no weather service.
 *
 * Any app can send the broadcast while weather is on. Nothing in it is trusted: the sender is
 * checked as far as Android names it, and the parser gives out bounded values only.
 */
class PhoneWeather(
    private val platform: PhoneWeatherPlatform,
    private val store: PhoneWeatherStore,
    private val coreConfigHolder: CoreConfigHolder,
    private val weatherLocationDao: WeatherLocationDao,
    private val weatherFetcher: WeatherFetcher,
    private val libPebble: LibPebble,
    private val settings: Settings,
    private val clock: Clock,
) {
    private val logger = Logger.withTag("PhoneWeather")
    private val changes = Mutex()
    private val limit = PhoneWeatherRateLimit { clock.now().epochSeconds }

    // One at a time, and only the newest one waits.
    private val waiting = Channel<Waiting>(Channel.CONFLATED)
    private var working = false
    private val background = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    private class Waiting(val extras: PhoneWeatherExtras, val sender: String?)

    val supported: Boolean get() = platform.supported
    val marker: StateFlow<PhoneWeatherMarker?> get() = store.marker
    internal val weather: StateFlow<StoredWeather?> get() = store.weather

    private val _lastRefusal = MutableStateFlow<LastRefusal?>(null)
    val lastRefusal: StateFlow<LastRefusal?> = _lastRefusal

    private val _offAfterRestore by lazy { MutableStateFlow(settings.getBoolean(KEY_OFF_AFTER_RESTORE, false)) }
    /** Weather was on where the backup came from. True until the user has seen that it is off here. */
    val offAfterRestore: StateFlow<Boolean> get() = _offAfterRestore

    private val _oldPlaces by lazy { MutableStateFlow(readOldPlaces()) }
    /** The places from the time when Orb asked a weather service. Null when there is nothing to say. */
    val oldPlaces: StateFlow<List<String>?> get() = _oldPlaces

    /** Known weather apps on this phone. */
    fun installedApps(): List<KnownWeatherApp> = KnownWeatherApp.entries.filter { platform.isInstalled(it.packageName) }

    suspend fun start() {
        changes.withLock {
            forgetServiceWeather()
            val on = coreConfigHolder.config.value.phoneWeather
            val chosenHere = store.marker.value != null
            if (on && (!chosenHere || !platform.supported)) {
                logger.i { "Weather was not turned on on this phone: off" }
                turnOffLocked()
                if (platform.supported) {
                    settings.putBoolean(KEY_OFF_AFTER_RESTORE, true)
                    _offAfterRestore.value = true
                }
            } else {
                // The process can have ended while weather was being turned off. The rows go last and show it.
                if (!on && (chosenHere || weatherLocationDao.getAllLocations().isNotEmpty())) {
                    store.clear()
                    clearPlaces()
                }
                // The component's state is Android's. It is set here every time and not relied upon.
                platform.setReceiverEnabled(on)
            }
        }
        weatherFetcher.init()
    }

    /** [app] is null for a weather app that Orb does not know. False if weather stays off. */
    suspend fun turnOn(app: KnownWeatherApp?): Boolean = changes.withLock {
        if (!platform.supported) return@withLock false
        val certificate = app?.let { platform.certificateOf(it.packageName) ?: return@withLock false }
        // What is stored came from the app that was chosen before.
        if (app?.packageName != store.marker.value?.packageName) store.forgetSender()
        store.setMarker(PhoneWeatherMarker(app?.packageName, certificate))
        _lastRefusal.value = null
        noticeRestore()
        coreConfigHolder.update(coreConfigHolder.config.value.copy(phoneWeather = true))
        platform.setReceiverEnabled(true)
        true
    }

    /** The switch is on a screen that can go away, and what it starts here has to come to its end. */
    suspend fun turnOff() = withContext(NonCancellable) { changes.withLock { turnOffLocked() } }

    private suspend fun turnOffLocked() {
        platform.setReceiverEnabled(false)
        coreConfigHolder.update(coreConfigHolder.config.value.copy(phoneWeather = false))
        store.clear()
        _lastRefusal.value = null
        clearPlaces()
    }

    /** Takes the places off the phone and the weather off the watch. */
    private suspend fun clearPlaces() {
        weatherFetcher.deletePins()
        // Marks the records as deleted and empties their coordinates, for a watch that never comes back.
        libPebble.clearWeatherData()
        // Last, because start() takes a row that is left as a sign that this did not come to its end.
        weatherLocationDao.getAllLocations().forEach { weatherLocationDao.delete(it) }
    }

    /** Orb's list of places held full coordinates while it asked a weather service. Runs once. */
    private suspend fun forgetServiceWeather() {
        if (settings.getBoolean(KEY_MIGRATED, false)) return
        val names = weatherLocationDao.getAllLocations().map { it.name }
        if (names.isNotEmpty() && !settings.hasKey(KEY_OLD_PLACES) && coreConfigHolder.config.value.fetchWeather) {
            settings.putString(KEY_OLD_PLACES, Json.encodeToString(names))
            _oldPlaces.value = names
        }
        clearPlaces()
        settings.putBoolean(KEY_MIGRATED, true)
    }

    fun closeOldPlaces() {
        settings.remove(KEY_OLD_PLACES)
        _oldPlaces.value = null
    }

    fun noticeRestore() {
        settings.remove(KEY_OFF_AFTER_RESTORE)
        _offAfterRestore.value = false
    }

    private fun readOldPlaces(): List<String>? = try {
        settings.getStringOrNull(KEY_OLD_PLACES)?.let { Json.decodeFromString<List<String>>(it) }
    } catch (_: IllegalArgumentException) {
        null
    }

    /**
     * Takes a broadcast in. Runs on Android's main thread, so it opens nothing: [extras] is asked
     * later, in the background, and the sender learns neither the outcome nor how long it took.
     */
    fun offer(broadcast: PhoneWeatherBroadcast, extras: PhoneWeatherExtras, scope: CoroutineScope = background) {
        val marker = store.marker.value
        val refusal = refusalOf(broadcast, coreConfigHolder.config.value.phoneWeather, marker, limit)
        if (refusal != null) return refuse(refusal)
        if (marker!!.isFrom(broadcast.sender) && !marker.attested) store.setMarker(marker.copy(attested = true))
        waiting.trySend(Waiting(extras, broadcast.sender))
        work(scope)
    }

    private fun work(scope: CoroutineScope) {
        if (working) return
        working = true
        scope.launch {
            for (next in waiting) {
                try {
                    take(next)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    // Without its text, which can hold what the payload held.
                    logger.e { "Weather could not be stored: ${e::class.simpleName}" }
                }
            }
        }
    }

    private suspend fun take(next: Waiting) {
        val parsed = read(next.extras)
        when (parsed) {
            is ParsedWeather.Refused -> refuse(parsed.reason)
            is ParsedWeather.Places -> accept(parsed, next.sender)
        }
    }

    internal fun read(extras: PhoneWeatherExtras): ParsedWeather {
        fun refused(reason: PhoneWeatherRefusal) = ParsedWeather.Refused(reason)
        val marker = store.marker.value ?: return refused(PhoneWeatherRefusal.Off)
        if (!marker.isStillThere()) return refused(PhoneWeatherRefusal.SourceMissing)
        val gzip: ByteArray?
        val json: String?
        try {
            gzip = extras.gzip()
            json = if (gzip == null) extras.json() else null
        } catch (_: Throwable) {
            // Not only exceptions: a crafted extra can run out of memory or stack while it is built.
            return refused(PhoneWeatherRefusal.BadExtras)
        }
        if (gzip == null && json == null) return refused(PhoneWeatherRefusal.NoData)
        if (gzip != null && gzip.size > MAX_GZIP_BYTES || json != null && json.length > MAX_JSON_LENGTH) {
            return refused(PhoneWeatherRefusal.TooLarge)
        }
        return try {
            val text = json ?: platform.gunzip(gzip!!, MAX_UNPACKED_BYTES)?.decodeToString(throwOnInvalidSequence = true)
                ?: return refused(PhoneWeatherRefusal.BadData)
            val now = clock.now().epochSeconds
            val parsed = parsePhoneWeather(text, list = gzip != null, receivedAt = now, timeZone = TimeZone.currentSystemDefault())
            if (parsed is ParsedWeather.Places && !parsed.places.isWithinBounds(now)) refused(PhoneWeatherRefusal.BadData) else parsed
        } catch (_: Throwable) {
            refused(PhoneWeatherRefusal.BadData)
        }
    }

    private suspend fun accept(parsed: ParsedWeather.Places, sender: String?) {
        changes.withLock {
            // It may have been turned off while the payload was read.
            val marker = store.marker.value
            if (!coreConfigHolder.config.value.phoneWeather || marker == null) return refuse(PhoneWeatherRefusal.Off)
            val rows = weatherLocationDao.getAllLocations()
            val stored = withKeys(parsed.places, rows)
            store.setWeather(StoredWeather(parsed.receivedAt, marker.isFrom(sender), stored, parsed.firstDay))
            rows.filter { row -> stored.none { it.key == row.key } }.forEach { weatherLocationDao.delete(it) }
            stored.forEachIndexed { index, place -> weatherLocationDao.upsert(place.toRow(index)) }
            _lastRefusal.value = null
            logger.i { "Weather received: places=${stored.size}" }
        }
        weatherFetcher.update()
    }

    private fun refuse(reason: PhoneWeatherRefusal) {
        logger.i { "Weather refused: $reason" }
        if (reason in SHOWN_REFUSALS) _lastRefusal.value = LastRefusal(reason, clock.now().epochSeconds)
    }

    private fun PhoneWeatherMarker.isFrom(sender: String?): Boolean = packageName != null && sender == packageName

    private fun PhoneWeatherMarker.isStillThere(): Boolean =
        packageName == null || certificate != null && platform.isSignedBy(packageName, certificate)

    fun isSourceMissing(): Boolean = store.marker.value?.isStillThere() == false

    internal companion object {
        const val KEY_MIGRATED = "phone_weather_migrated"
        const val KEY_OLD_PLACES = "phone_weather_old_places"
        const val KEY_OFF_AFTER_RESTORE = "phone_weather_off_after_restore"

        private val SHOWN_REFUSALS = setOf(
            PhoneWeatherRefusal.WrongSender,
            PhoneWeatherRefusal.Unattested,
            PhoneWeatherRefusal.BadExtras,
            PhoneWeatherRefusal.NoData,
            PhoneWeatherRefusal.TooLarge,
            PhoneWeatherRefusal.BadData,
            PhoneWeatherRefusal.NoUsablePlace,
        )
    }
}
