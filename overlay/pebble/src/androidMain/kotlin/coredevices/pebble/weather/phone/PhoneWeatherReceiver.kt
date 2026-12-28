package coredevices.pebble.weather.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import co.touchlab.kermit.Logger
import org.koin.mp.KoinPlatformTools

/**
 * Where weather apps send weather, the way Gadgetbridge accepts it. The manifest has it disabled, and
 * [PhoneWeather] enables it while weather is on.
 *
 * Nothing the sender put in is opened here, and nothing is answered: an ordered broadcast comes back
 * as it was sent, whether or not the weather was used.
 */
class PhoneWeatherReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        try {
            if (intent == null) return
            // Android can start the process without starting the app, for a backup for example.
            val phoneWeather = KoinPlatformTools.defaultContext().getOrNull()?.getOrNull<PhoneWeather>() ?: return
            val sender = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) sentFromPackage else null
            phoneWeather.offer(PhoneWeatherBroadcast(Build.VERSION.SDK_INT, intent.action, sender), IntentExtras(intent))
        } catch (e: Throwable) {
            // This process holds the link to the watch, and any app can send here.
            Logger.withTag("PhoneWeatherReceiver").w { "Broadcast refused: ${e::class.simpleName}" }
        }
    }
}

/** Only these two extras are ever asked for, and only with these two getters. */
private class IntentExtras(private val intent: Intent) : PhoneWeatherExtras {
    override fun gzip(): ByteArray? = intent.getByteArrayExtra("WeatherGz")
    override fun json(): String? = intent.getStringExtra("WeatherJson")
}
