package coredevices.pebble.weather.phone

import kotlinx.serialization.Serializable

/** Why a payload was not used. A log line names one of these and nothing from the payload. */
enum class PhoneWeatherRefusal {
    OldAndroid,
    WrongAction,
    Off,
    WrongSender,
    Unattested,
    RateLimited,
    SourceMissing,
    BadExtras,
    NoData,
    TooLarge,
    BadData,
    NoUsablePlace,
}

/** The weather apps Orb knows. Any other one can be used as well, but Orb cannot tie itself to it. */
enum class KnownWeatherApp(val packageName: String, val label: String) {
    BreezyWeather("org.breezyweather", "Breezy Weather"),
    QuickWeather("com.ominous.quickweather", "QuickWeather"),
    ;

    companion object {
        fun of(packageName: String?): KnownWeatherApp? = entries.firstOrNull { it.packageName == packageName }
    }
}

/**
 * Shows that weather was turned on on this phone, and holds the app the user chose. It is a file
 * outside the backup, so a restored setting alone cannot open the receiver on another phone.
 */
@Serializable
data class PhoneWeatherMarker(
    /** Null for "another app": then any sender is taken. */
    val packageName: String? = null,
    /** SHA-256 of its signing certificate, in hex. */
    val certificate: String? = null,
    /** Android has named the chosen app as the sender at least once. */
    val attested: Boolean = false,
)

/** What is known of a broadcast before anything in it is opened. */
data class PhoneWeatherBroadcast(
    val androidVersion: Int,
    val action: String?,
    /** The sender by Android's own record. Only there from Android 14 on, and if the sender agreed. */
    val sender: String?,
)

const val ACTION_GENERIC_WEATHER = "nodomain.freeyourgadget.gadgetbridge.ACTION_GENERIC_WEATHER"

/**
 * Before Android 13 the first look at one extra builds them all, whatever another app put in, and
 * this process holds the link to the watch.
 */
const val PHONE_WEATHER_ANDROID_VERSION = 33

internal const val MAX_GZIP_BYTES = 1_000_000
internal const val MAX_UNPACKED_BYTES = 2 * 1024 * 1024
internal const val MAX_JSON_LENGTH = 256 * 1024

/** The checks in front of a payload, in order. Null lets it through. */
internal fun refusalOf(
    broadcast: PhoneWeatherBroadcast,
    on: Boolean,
    marker: PhoneWeatherMarker?,
    limit: PhoneWeatherRateLimit,
): PhoneWeatherRefusal? = when {
    broadcast.androidVersion < PHONE_WEATHER_ANDROID_VERSION -> PhoneWeatherRefusal.OldAndroid
    broadcast.action != ACTION_GENERIC_WEATHER -> PhoneWeatherRefusal.WrongAction
    !on || marker == null -> PhoneWeatherRefusal.Off
    marker.packageName != null && broadcast.sender != null && broadcast.sender != marker.packageName ->
        PhoneWeatherRefusal.WrongSender
    // Once the chosen app names itself, someone who does not is someone else.
    marker.packageName != null && broadcast.sender == null && marker.attested -> PhoneWeatherRefusal.Unattested
    // Last, so that what is refused above uses nothing of it.
    !limit.take() -> PhoneWeatherRefusal.RateLimited
    else -> null
}

/** Six payloads at once, and one more each minute. */
internal class PhoneWeatherRateLimit(private val nowSeconds: () -> Long) {
    private var tokens = BURST
    private var countedFrom = nowSeconds()

    fun take(): Boolean {
        val now = nowSeconds()
        // The phone's clock was set back.
        if (now < countedFrom) countedFrom = now
        val refill = (now - countedFrom) / REFILL_SECONDS
        if (refill > 0) {
            tokens = minOf(BURST.toLong(), tokens + minOf(refill, BURST.toLong())).toInt()
            countedFrom += refill * REFILL_SECONDS
        }
        if (tokens == 0) return false
        tokens--
        return true
    }

    private companion object {
        const val BURST = 6
        const val REFILL_SECONDS = 60L
    }
}
