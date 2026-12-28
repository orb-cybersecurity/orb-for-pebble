package coredevices.pebble.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import coredevices.pebble.weather.phone.KnownWeatherApp
import coredevices.pebble.weather.phone.PhoneWeather
import coredevices.pebble.weather.phone.PhoneWeatherState
import coredevices.pebble.weather.phone.phoneWeatherText
import coredevices.ui.M3Dialog
import coredevices.util.CoreConfigFlow
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.datetime.TimeZone
import org.koin.compose.koinInject
import kotlin.time.Clock
import kotlin.time.Duration.Companion.minutes

private const val TITLE = "Weather from a phone app"

/** Orb: the switch for weather from a weather app on this phone, the choice of that app and what came of it. */
internal fun phoneWeatherSetting(): SettingsItem = SettingsItem(
    title = SettingsText(TITLE),
    topLevelType = TopLevelType.Phone,
    section = Section.Weather,
    keywords = "weather forecast breezy quickweather gadgetbridge",
    isDebugSetting = false,
    item = { PhoneWeatherItem() },
)

@Composable
private fun PhoneWeatherItem() {
    val phoneWeather: PhoneWeather = koinInject()
    val config by koinInject<CoreConfigFlow>().flow.collectAsState()
    val marker by phoneWeather.marker.collectAsState()
    val scope = rememberCoroutineScope()
    var choosing by remember { mutableStateOf(false) }
    val on = config.phoneWeather
    val chosen = KnownWeatherApp.of(marker?.packageName)
    ListItem(
        headlineContent = { Text(TITLE) },
        supportingContent = {
            Column {
                Text("Orb takes weather from a weather app on this phone. Orb contacts no weather service.")
                Text(phoneWeatherStatus(phoneWeather, on), modifier = Modifier.padding(top = 8.dp))
            }
        },
        trailingContent = {
            Switch(
                checked = on,
                enabled = phoneWeather.supported,
                onCheckedChange = { if (it) choosing = true else scope.launch { phoneWeather.turnOff() } },
            )
        },
    )
    if (on) {
        ListItem(
            headlineContent = { Text("Weather app") },
            supportingContent = { Text(chosen?.label ?: "Another app") },
            modifier = Modifier.clickable { choosing = true },
        )
        Text(
            NOTE,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(start = 16.dp, end = 16.dp, bottom = 12.dp),
        )
    }
    if (choosing) ChooseWeatherApp(phoneWeather, onDone = { choosing = false })
}

private const val NOTE = "While this is on, any app on this phone can send weather to Orb. Orb checks the values and " +
    "cannot tell which app sent them. Orb takes few updates in a row. Another app that keeps sending can use them up, " +
    "and weather from your app is then left out."

@Composable
private fun ChooseWeatherApp(phoneWeather: PhoneWeather, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    val installed = remember { phoneWeather.installedApps() }
    var failed by remember { mutableStateOf(false) }
    fun choose(app: KnownWeatherApp?) {
        scope.launch { if (phoneWeather.turnOn(app)) onDone() else failed = true }
    }
    M3Dialog(
        onDismissRequest = onDone,
        title = { Text("Choose your weather app") },
        buttons = { TextButton(onClick = onDone) { Text("Cancel") } },
        scrollableContent = true,
    ) {
        Column {
            if (installed.isEmpty()) {
                Text(
                    "Breezy Weather and QuickWeather are not installed. Install one of them first, or choose Another app if " +
                        "yours shares weather with Gadgetbridge."
                )
            }
            if (failed) Text("Orb could not read the signature of this app. Weather is unchanged.")
            installed.forEach { app ->
                ListItem(headlineContent = { Text(app.label) }, modifier = Modifier.clickable { choose(app) })
            }
            ListItem(
                headlineContent = { Text("Another app") },
                supportingContent = { Text("Orb then takes weather from whichever app sends it.") },
                modifier = Modifier.clickable { choose(null) },
            )
            Text(NOTE, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
        }
    }
}

@Composable
private fun phoneWeatherStatus(phoneWeather: PhoneWeather, on: Boolean): String {
    val marker by phoneWeather.marker.collectAsState()
    val weather by phoneWeather.weather.collectAsState()
    val refusal by phoneWeather.lastRefusal.collectAsState()
    val offAfterRestore by phoneWeather.offAfterRestore.collectAsState()
    val now by produceState(Clock.System.now().epochSeconds) {
        while (true) {
            value = Clock.System.now().epochSeconds
            delay(1.minutes)
        }
    }
    // Android looks these up, so not while the screen is drawn.
    val apps by produceState(emptyList<KnownWeatherApp>() to false, marker, now) {
        value = withContext(Dispatchers.Default) { phoneWeather.installedApps() to phoneWeather.isSourceMissing() }
    }
    return phoneWeatherText(
        PhoneWeatherState(
            supported = phoneWeather.supported,
            on = on,
            offAfterRestore = offAfterRestore,
            sourceMissing = apps.second,
            marker = marker,
            installed = apps.first,
            refusal = refusal,
            weather = weather,
        ),
        now,
        TimeZone.currentSystemDefault(),
    )
}

/** Shown on the first screen until it is closed: after the update that took Core's weather service out, and after a restore. */
@Composable
internal fun PhoneWeatherCard() {
    val phoneWeather: PhoneWeather = koinInject()
    val places by phoneWeather.oldPlaces.collectAsState()
    val offAfterRestore by phoneWeather.offAfterRestore.collectAsState()
    var choosing by remember { mutableStateOf(false) }
    fun close() {
        phoneWeather.closeOldPlaces()
        phoneWeather.noticeRestore()
    }
    val text = when {
        offAfterRestore -> "Weather is off on this phone. Turn it on here and choose your weather app."
        places != null -> oldPlacesText(places.orEmpty(), phoneWeather.supported)
        else -> return
    }
    Card(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)) {
        Column(modifier = Modifier.padding(15.dp)) {
            Text("Weather", style = MaterialTheme.typography.titleMedium)
            Text(text, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp))
            if (phoneWeather.supported) TextButton(onClick = { choosing = true }) { Text("Choose a weather app") }
            TextButton(onClick = ::close) { Text("Close") }
        }
    }
    if (choosing) {
        ChooseWeatherApp(phoneWeather, onDone = {
            choosing = false
            if (phoneWeather.marker.value != null) close()
        })
    }
}

internal fun oldPlacesText(places: List<String>, supported: Boolean): String {
    val source = if (supported) {
        "Weather now comes from a weather app on this phone, such as Breezy Weather or QuickWeather, and Orb contacts no " +
            "weather service any more. Until you choose an app, the watch shows no weather."
    } else {
        "Orb contacts no weather service any more. Weather now comes from a weather app on the phone, and that needs " +
            "Android 13 or later, so the watch shows no weather."
    }
    return if (places.isEmpty()) source else "$source Your places were: ${places.joinToString(", ")}."
}
