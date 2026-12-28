package coredevices.coreapp

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequest
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import co.touchlab.kermit.Logger
import coredevices.pebble.weather.WeatherFetcher
import coredevices.util.CoreConfig
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.GlobalScope
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import org.koin.core.component.KoinComponent
import org.koin.core.component.get
import kotlin.time.Duration
import kotlin.time.toJavaDuration

private val logger = Logger.withTag("WeatherWorker")
private const val WORK_NAME = "phone_weather"

/**
 * Moves the weather on the watch along with the clock: the present hour, the date, and off the watch
 * when it is too old. It works from what Orb has stored.
 */
class WeatherWorker(appContext: Context, workerParams: WorkerParameters) :
    CoroutineWorker(appContext, workerParams), KoinComponent {
    override suspend fun doWork(): Result = try {
        get<WeatherFetcher>().update()
        Result.success()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        logger.e { "Weather was not updated: ${e::class.simpleName}" }
        Result.failure()
    }
}

/** No network constraint, unlike the sync job: the weather is on the phone already. */
internal fun weatherWorkRequest(interval: Duration): PeriodicWorkRequest =
    PeriodicWorkRequestBuilder<WeatherWorker>(repeatInterval = interval.toJavaDuration()).build()

/** The interval at which the job runs, or null while weather is off and it does not run at all. */
internal fun weatherWorkInterval(config: CoreConfig): Duration? = config.weatherSyncInterval.takeIf { config.phoneWeather }

internal fun keepWeatherCurrent(context: Context, config: Flow<CoreConfig>) {
    GlobalScope.launch(Dispatchers.IO) {
        config.map(::weatherWorkInterval).distinctUntilChanged().collect { interval ->
            try {
                val work = WorkManager.getInstance(context)
                if (interval == null) {
                    work.cancelUniqueWork(WORK_NAME)
                } else {
                    work.enqueueUniquePeriodicWork(WORK_NAME, ExistingPeriodicWorkPolicy.UPDATE, weatherWorkRequest(interval))
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                // See scheduleBackgroundJob: some phones cannot start WorkManager.
                logger.e { "Weather job not scheduled: ${e::class.simpleName}" }
            }
        }
    }
}
