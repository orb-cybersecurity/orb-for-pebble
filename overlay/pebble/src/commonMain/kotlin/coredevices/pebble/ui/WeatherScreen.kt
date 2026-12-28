package coredevices.pebble.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import coreapp.pebble.generated.resources.Res
import coreapp.pebble.generated.resources.weather_title
import coredevices.pebble.weather.phone.PhoneWeather
import coredevices.pebble.weather.phone.placeText
import kotlinx.coroutines.delay
import kotlinx.datetime.TimeZone
import org.jetbrains.compose.resources.getString
import org.koin.compose.koinInject
import kotlin.time.Clock
import kotlin.time.Duration.Companion.minutes

/** The places of the weather app on this phone, as Orb last received them. They are set in that app. */
@Composable
fun WeatherScreen(navBarNav: NavBarNav, topBarParams: TopBarParams) {
    LaunchedEffect(Unit) {
        topBarParams.searchAvailable(null)
        topBarParams.actions {}
        topBarParams.title(getString(Res.string.weather_title))
    }
    val phoneWeather: PhoneWeather = koinInject()
    val weather by phoneWeather.weather.collectAsState()
    val now by produceState(Clock.System.now().epochSeconds) {
        while (true) {
            value = Clock.System.now().epochSeconds
            delay(1.minutes)
        }
    }
    Box(modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
        LazyColumn {
            item {
                Text(
                    "These are the places of your weather app. Add, remove and sort them there.",
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(16.dp),
                )
            }
            val received = weather ?: return@LazyColumn
            items(received.places, key = { it.key.toString() }) { stored ->
                ListItem(
                    headlineContent = { Text(stored.place.name) },
                    supportingContent = {
                        Text(placeText(stored.place, received, now, TimeZone.currentSystemDefault()))
                    },
                )
            }
        }
    }
}
