package coredevices.pebble.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import coredevices.pebble.orbDisplayName
import io.rebble.libpebblecommon.updates.PendingUpdate
import io.rebble.libpebblecommon.updates.UpdateConsent
import io.rebble.libpebblecommon.updates.UpdateKind
import kotlinx.coroutines.launch
import org.koin.compose.koinInject
import kotlin.coroutines.cancellation.CancellationException

@Composable
fun UpdateConsentButton() {
    val consent = koinInject<UpdateConsent>()
    val updates by consent.pending.collectAsState()
    val approved by consent.approved.collectAsState()
    val scope = rememberCoroutineScope()
    var showList by remember { mutableStateOf(false) }
    var selected by remember { mutableStateOf<PendingUpdate?>(null) }
    var error by remember { mutableStateOf(false) }
    if (updates.isNotEmpty()) {
        TextButton(onClick = { showList = true }) { Text("Updates (${updates.size})") }
    }
    if (showList && selected == null) {
        AlertDialog(
            onDismissRequest = { showList = false },
            title = { Text("Updates") },
            text = {
                LazyColumn {
                    items(updates, key = { it.id }) { update ->
                        TextButton(onClick = { selected = update }) {
                            Column {
                                Text(orbDisplayName(update.name))
                                Text("Version ${orbDisplayName(update.version)}")
                                if (update.id in approved) Text("Try again")
                            }
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { showList = false }) { Text("Close") } },
        )
    }
    selected?.let { update ->
        fun defer() {
            scope.launch { consent.defer(update) }
            selected = null
            showList = false
        }
        AlertDialog(
            onDismissRequest = ::defer,
            title = { Text("Update ${orbDisplayName(update.name)}?") },
            text = {
                val kind = when (update.kind) {
                    UpdateKind.Watchapp -> "watchapp"
                    UpdateKind.Watchface -> "watchface"
                    UpdateKind.LanguagePack -> "language pack"
                }
                Text(if (update.reinstall) "The accepted file is unavailable. This $kind must be installed again. Install this file?"
                    else "Install version ${orbDisplayName(update.version)} of this $kind?")
            },
            confirmButton = {
                TextButton(onClick = {
                    selected = null
                    showList = false
                    scope.launch {
                        try {
                            if (!consent.approve(update)) error = true
                        } catch (e: CancellationException) {
                            throw e
                        } catch (_: Exception) {
                            error = true
                        }
                    }
                }) { Text(if (update.id in approved) "Try again" else if (update.reinstall) "Install again" else "Install update") }
            },
            dismissButton = { TextButton(onClick = ::defer) { Text("Not now") } },
        )
    }
    if (error) {
        AlertDialog(
            onDismissRequest = { error = false },
            title = { Text("Update could not be installed") },
            text = { Text("Try again after checking the connection.") },
            confirmButton = { TextButton(onClick = { error = false }) { Text("OK") } },
        )
    }
}
