package coredevices.pebble.ui

import CommonRoutes
import NextBugReportContext
import PlatformShareLauncher
import PlatformUiContext
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Battery0Bar
import androidx.compose.material.icons.filled.Battery1Bar
import androidx.compose.material.icons.filled.Battery2Bar
import androidx.compose.material.icons.filled.Battery3Bar
import androidx.compose.material.icons.filled.Battery4Bar
import androidx.compose.material.icons.filled.Battery5Bar
import androidx.compose.material.icons.filled.Battery6Bar
import androidx.compose.material.icons.filled.BatteryFull
import androidx.compose.material.icons.filled.BluetoothDisabled
import androidx.compose.material.icons.filled.BugReport
import androidx.compose.material.icons.filled.Cancel
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Error
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.NetworkPing
import androidx.compose.material.icons.filled.NotificationAdd
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.SystemUpdateAlt
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material.icons.filled.Watch
import androidx.compose.material.icons.outlined.Autorenew
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.DeveloperBoard
import androidx.compose.material.icons.outlined.DriveFileRenameOutline
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.FloatingActionButtonMenu
import androidx.compose.material3.FloatingActionButtonMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextField
import androidx.compose.material3.ToggleFloatingActionButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import co.touchlab.kermit.Logger
import com.russhwolf.settings.ExperimentalSettingsApi
import com.russhwolf.settings.Settings
import com.russhwolf.settings.serialization.decodeValue
import com.russhwolf.settings.serialization.encodeValue
import coreapp.pebble.generated.resources.Res
import coreapp.pebble.generated.resources.devices
import coreapp.pebble.generated.resources.watches_about_item
import coreapp.pebble.generated.resources.watches_add_classic_watch
import coreapp.pebble.generated.resources.watches_add_pebble
import coreapp.pebble.generated.resources.watches_add_watch
import coreapp.pebble.generated.resources.watches_are_you_sure
import coreapp.pebble.generated.resources.watches_battery
import coreapp.pebble.generated.resources.watches_bluetooth_disabled
import coreapp.pebble.generated.resources.watches_bug_report
import coreapp.pebble.generated.resources.watches_cant_connect_body
import coreapp.pebble.generated.resources.watches_cant_connect_title
import coreapp.pebble.generated.resources.watches_cant_find_watch
import coreapp.pebble.generated.resources.watches_cant_find_watch_body
import coreapp.pebble.generated.resources.watches_cdm_crash_hint
import coreapp.pebble.generated.resources.watches_check_updates
import coreapp.pebble.generated.resources.watches_checking_updates
import coreapp.pebble.generated.resources.watches_classic_watch
import coreapp.pebble.generated.resources.watches_connection_failing
import coreapp.pebble.generated.resources.watches_dev_connection
import coreapp.pebble.generated.resources.watches_dev_connection_active
import coreapp.pebble.generated.resources.watches_dev_connection_failed
import coreapp.pebble.generated.resources.watches_enable_background_access
import coreapp.pebble.generated.resources.watches_enable_bluetooth_banner
import coreapp.pebble.generated.resources.watches_enable_bluetooth_snackbar
import coreapp.pebble.generated.resources.watches_error_pairing
import coreapp.pebble.generated.resources.watches_error_pairing_body
import coreapp.pebble.generated.resources.watches_error_restart_button
import coreapp.pebble.generated.resources.watches_fab_classic_watch_info
import coreapp.pebble.generated.resources.watches_fab_watch_info
import coreapp.pebble.generated.resources.watches_fw_error_download
import coreapp.pebble.generated.resources.watches_fw_error_parse
import coreapp.pebble.generated.resources.watches_install_pebbleos
import coreapp.pebble.generated.resources.watches_language
import coreapp.pebble.generated.resources.watches_language_installed
import coreapp.pebble.generated.resources.watches_more_options
import coreapp.pebble.generated.resources.watches_found_tap_to_connect
import coreapp.pebble.generated.resources.watches_no_watches_found
import coreapp.pebble.generated.resources.watches_open_bt_settings
import coreapp.pebble.generated.resources.watches_other_apps_installed
import coreapp.pebble.generated.resources.watches_remove_device_title
import coreapp.pebble.generated.resources.watches_remove_nickname
import coreapp.pebble.generated.resources.watches_rename
import coreapp.pebble.generated.resources.watches_restart_body
import coreapp.pebble.generated.resources.watches_restart_title
import coreapp.pebble.generated.resources.watches_scan_again
import coreapp.pebble.generated.resources.watches_screenshot
import coreapp.pebble.generated.resources.watches_serial
import coreapp.pebble.generated.resources.watches_share
import coreapp.pebble.generated.resources.watches_state_connected
import coreapp.pebble.generated.resources.watches_state_connected_factory
import coreapp.pebble.generated.resources.watches_state_connecting
import coreapp.pebble.generated.resources.watches_state_detail
import coreapp.pebble.generated.resources.watches_state_disconnected
import coreapp.pebble.generated.resources.watches_state_disconnecting
import coreapp.pebble.generated.resources.watches_state_downloading_language
import coreapp.pebble.generated.resources.watches_state_error_starting
import coreapp.pebble.generated.resources.watches_state_installing_language
import coreapp.pebble.generated.resources.watches_state_negotiating
import coreapp.pebble.generated.resources.watches_state_rebooting_after_update
import coreapp.pebble.generated.resources.watches_state_rebooting_finish
import coreapp.pebble.generated.resources.watches_state_rebooting_recovery_install
import coreapp.pebble.generated.resources.watches_state_rebooting_recovery_update
import coreapp.pebble.generated.resources.watches_state_updating
import coreapp.pebble.generated.resources.watches_state_updating_progress
import coreapp.pebble.generated.resources.watches_state_waiting
import coreapp.pebble.generated.resources.watches_stop_scanning
import coreapp.pebble.generated.resources.watches_uninstall_other_apps
import coreapp.pebble.generated.resources.watches_unpair_other_phones
import coreapp.pebble.generated.resources.watches_update_pebbleos
import coreapp.pebble.generated.resources.watches_watch
import coreapp.util.generated.resources.Res as UtilRes
import coreapp.util.generated.resources.back
import coreapp.util.generated.resources.cancel
import coreapp.util.generated.resources.close
import coreapp.util.generated.resources.connect
import coreapp.util.generated.resources.disconnect
import coreapp.util.generated.resources.install
import coreapp.util.generated.resources.ok
import coreapp.util.generated.resources.remove
import coreapp.util.generated.resources.save
import io.rebble.libpebblecommon.image.PebbleBitmap
import org.jetbrains.compose.resources.StringResource
import coredevices.firestore.UsersDao
import coredevices.pebble.PebbleFeatures
import coredevices.pebble.account.PebbleAccount
import coredevices.pebble.firmware.FirmwareUpdateUiTracker
import coredevices.pebble.rememberLibPebble
import coredevices.pebble.rememberWatches
import coredevices.pebble.services.LanguagePackRepository
import coredevices.pebble.services.displayName
import coredevices.ui.ConfirmDialog
import coredevices.ui.CoreLinearProgressIndicator
import coredevices.ui.M3Dialog
import coredevices.ui.PebbleElevatedButton
import coredevices.util.CompanionDevice
import coredevices.util.CoreConfig
import coredevices.util.CoreConfigFlow
import coredevices.util.Permission
import coredevices.util.PermissionRequester
import coredevices.util.PermissionResult
import coredevices.util.rememberUiContext
import io.rebble.libpebblecommon.connection.ActiveDevice
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.BleDiscoveredPebbleDevice
import io.rebble.libpebblecommon.connection.CommonConnectedDevice
import io.rebble.libpebblecommon.connection.ConnectedPebble
import io.rebble.libpebblecommon.connection.ConnectedPebbleDevice
import io.rebble.libpebblecommon.connection.ConnectedPebbleDeviceInRecovery
import io.rebble.libpebblecommon.connection.ConnectingPebbleDevice
import io.rebble.libpebblecommon.connection.ConnectionFailureReason
import io.rebble.libpebblecommon.connection.PERIPHERAL_NOT_FOUND_MAX_ATTEMPTS
import io.rebble.libpebblecommon.connection.DisconnectingPebbleDevice
import io.rebble.libpebblecommon.connection.DiscoveredPebbleDevice
import io.rebble.libpebblecommon.connection.FirmwareUpdateCheckResult
import io.rebble.libpebblecommon.connection.KnownPebbleDevice
import io.rebble.libpebblecommon.connection.PebbleDevice
import io.rebble.libpebblecommon.connection.bt.BluetoothState
import io.rebble.libpebblecommon.connection.bt.ble.pebble.ReversePpogVersion
import io.rebble.libpebblecommon.connection.color
import io.rebble.libpebblecommon.connection.endpointmanager.FirmwareUpdateErrorStarting
import io.rebble.libpebblecommon.connection.endpointmanager.FirmwareUpdateTrigger
import io.rebble.libpebblecommon.connection.endpointmanager.FirmwareUpdater
import io.rebble.libpebblecommon.connection.endpointmanager.LanguagePackInstallState
import io.rebble.libpebblecommon.database.entity.buildTimelineNotification
import io.rebble.libpebblecommon.packets.blobdb.TimelineActionType
import io.rebble.libpebblecommon.packets.blobdb.TimelineIcon
import io.rebble.libpebblecommon.packets.blobdb.TimelineItemLayout
import io.rebble.libpebblecommon.services.blobdb.TimelineActionResult
import io.rebble.libpebblecommon.timeline.TimelineColor
import io.rebble.libpebblecommon.timeline.toPebbleColor
import io.rebble.libpebblecommon.util.getTempFilePath
import io.rebble.libpebblecommon.metadata.WatchColor
import io.rebble.libpebblecommon.metadata.WatchType
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.io.buffered
import kotlinx.io.files.SystemFileSystem
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.Serializable
import org.jetbrains.compose.resources.pluralStringResource
import org.jetbrains.compose.resources.stringResource
import org.jetbrains.compose.ui.tooling.preview.Preview
import org.koin.compose.koinInject
import kotlin.time.Clock
import kotlin.time.Duration.Companion.milliseconds
import kotlin.uuid.Uuid

expect fun scanPermission(): Permission?

expect fun getIPAddress(): Pair<String?, String?>

private val logger = Logger.withTag("WatchesScreen")

sealed interface ScanningStatus {
    object NotScanning : ScanningStatus
    sealed interface ScanningWatch : ScanningStatus
    object ScanningWatchClassic : ScanningWatch
    object ScanningWatchBle : ScanningWatch
}

@Composable
fun WatchesScreen(navBarNav: NavBarNav, topBarParams: TopBarParams) {
    val libPebble = rememberLibPebble()
    val pebbleFeatures = koinInject<PebbleFeatures>()
    val scanningStatus by combine(
        libPebble.isScanningBle,
        libPebble.isScanningClassic,
    ) { scanningBle, scanningClassic ->
        when {
            scanningBle -> ScanningStatus.ScanningWatchBle
            scanningClassic -> ScanningStatus.ScanningWatchClassic
            else -> ScanningStatus.NotScanning
        }
    }.collectAsState(ScanningStatus.NotScanning)
    val scope = rememberCoroutineScope()
    val permissionRequester: PermissionRequester = koinInject()
    val requiredScanPermission = remember { scanPermission() }

    val bluetoothEnabled by libPebble.bluetoothEnabled.collectAsState()
    var addFabExpanded by remember { mutableStateOf(false) }
    var fabInfoDialog by remember { mutableStateOf<FabInfo?>(null) }
    var discoveryScan by remember { mutableStateOf<DiscoveryScan?>(null) }

    suspend fun ensureScanPermission(uiContext: PlatformUiContext): Boolean {
        if (requiredScanPermission != null && permissionRequester.missingPermissions.value.contains(
                requiredScanPermission
            )
        ) {
            val result = permissionRequester.requestPermission(requiredScanPermission, uiContext)
            if (result != PermissionResult.Granted) {
                logger.w { "Failed to grant scan permission" }
                return false
            }
        }
        return true
    }

    fun scan(uiContext: PlatformUiContext) {
        scope.launch {
            if (!ensureScanPermission(uiContext)) return@launch
            discoveryScan = DiscoveryScan.Ble
            libPebble.startBleScan()
        }
    }

    fun scanClassic(uiContext: PlatformUiContext) {
        scope.launch {
            if (!ensureScanPermission(uiContext)) return@launch
            discoveryScan = DiscoveryScan.Classic
            libPebble.startClassicScan()
        }
    }

    val enableBluetoothMessage = stringResource(Res.string.watches_enable_bluetooth_snackbar)
    Scaffold(
        floatingActionButton = {
            if (!bluetoothEnabled.enabled()) {
                FloatingActionButton(
                    onClick = { topBarParams.showSnackbar(enableBluetoothMessage) }
                ) {
                    Icon(Icons.Filled.BluetoothDisabled, stringResource(Res.string.watches_bluetooth_disabled))
                }
            } else if (scanningStatus != ScanningStatus.NotScanning) {
                FloatingActionButton(
                    onClick = {
                        libPebble.stopBleScan()
                        libPebble.stopClassicScan()
                    }
                ) {
                    Icon(Icons.Filled.Stop, stringResource(Res.string.watches_stop_scanning))
                }
            } else {
                FloatingActionButtonMenu(
//                    modifier = Modifier.padding(16.dp),
                    expanded = addFabExpanded,
                    button = {
                        ToggleFloatingActionButton(
                            checked = addFabExpanded,
                            onCheckedChange = { addFabExpanded = !addFabExpanded },
                        ) {
                            Icon(
                                imageVector = if (addFabExpanded) Icons.Filled.Close else Icons.Filled.Add,
                                contentDescription = stringResource(Res.string.watches_add_pebble),
                                tint = Color.White,
                            )
                        }
                    },
                ) {
                    val uiContext = rememberUiContext()
                    FloatingActionButtonMenuItem(
                        onClick = {
                            addFabExpanded = false
                            if (uiContext != null) {
                                scan(uiContext)
                            }
                        },
                        icon = { Icon(Icons.Default.Watch, contentDescription = stringResource(Res.string.watches_watch)) },
                        text = {
                            FabMenuItemLabel(
                                text = stringResource(Res.string.watches_add_watch),
                                onInfoClick = { fabInfoDialog = FabInfo.Watch },
                            )
                        },
                    )
                    if (pebbleFeatures.supportsBtClassic()) {
                        FloatingActionButtonMenuItem(
                            onClick = {
                                addFabExpanded = false
                                if (uiContext != null) {
                                    scanClassic(uiContext)
                                }
                            },
                            icon = { Icon(Icons.Default.Watch, contentDescription = stringResource(Res.string.watches_classic_watch)) },
                            text = {
                                FabMenuItemLabel(
                                    text = stringResource(Res.string.watches_add_classic_watch),
                                    onInfoClick = { fabInfoDialog = FabInfo.ClassicWatch },
                                )
                            },
                        )
                    }
                }
            }
        },
    ) {
        Box(modifier = Modifier.background(MaterialTheme.colorScheme.background)) {
            val firmwareUpdateUiTracker = koinInject<FirmwareUpdateUiTracker>()
            val otherPebbleAppsInstalledFlow =
                remember { libPebble.otherPebbleCompanionAppsInstalled() }
            val otherPebbleAppsInstalled by otherPebbleAppsInstalledFlow.collectAsState()
            val coreConfigFlow = koinInject<CoreConfigFlow>()
            val coreConfig by coreConfigFlow.flow.collectAsState()
            val showOtherPebbleAppsWarningAndPreventConnection =
                otherPebbleAppsInstalled.isNotEmpty() && !coreConfig.ignoreOtherPebbleApps
            val companionDevice: CompanionDevice = koinInject()
            val companionDevicePreviouslyCrashed =
                remember { companionDevice.cdmPreviouslyCrashed() }

            val title = stringResource(Res.string.devices)
            val listState = rememberLazyListState()

            LaunchedEffect(Unit) {
                topBarParams.searchAvailable(null)
                topBarParams.title(title)
                topBarParams.actions {}
                launch {
                    topBarParams.scrollToTop.collect {
                        listState.animateScrollToItem(0)
                    }
                }
                if (libPebble.watches.first().none { it.isFullyConnected() }) {
                    addFabExpanded = true
                }

                if (firmwareUpdateUiTracker.shouldUiUpdateCheck()) {
                    firmwareUpdateUiTracker.didFirmwareUpdateCheckFromUi()
                    libPebble.checkForFirmwareUpdates(false)
                }
            }

            val watchesFlow = remember {
                libPebble.watches
                    .map { it.sortedWith(PebbleDeviceComparator) }
            }
            val unsortedWatches = rememberWatches() ?: return@Box
            val watches = remember(unsortedWatches) { unsortedWatches.sortedWith(PebbleDeviceComparator) }
            val entriesFlow = remember {
                watchesFlow.map { sortedWatches -> sortedWatches.filter { it !is DiscoveredPebbleDevice }.map { DeviceListEntry.Watch(it) } }
            }
            val entries by entriesFlow.collectAsState(initial = emptyList())

            Column {
                PhoneWeatherCard()
                if (!bluetoothEnabled.enabled()) {
                    Card(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 8.dp),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.errorContainer
                        )
                    ) {
                        Text(
                            text = stringResource(Res.string.watches_enable_bluetooth_banner),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onErrorContainer,
                            modifier = Modifier.padding(15.dp)
                        )
                    }
                }
                if (pebbleFeatures.supportsDetectingOtherPebbleApps() && showOtherPebbleAppsWarningAndPreventConnection) {
                    Card(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 8.dp),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.errorContainer
                        )
                    ) {
                        val otherAppNames = otherPebbleAppsInstalled.joinToString { it.name }
                        Text(
                            text = stringResource(Res.string.watches_other_apps_installed, otherAppNames),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onErrorContainer,
                            modifier = Modifier.padding(15.dp)
                        )
                    }
                }
                if (companionDevicePreviouslyCrashed) {
                    Card(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 8.dp),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.errorContainer
                        )
                    ) {
                        Text(
                            text = stringResource(Res.string.watches_cdm_crash_hint),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onErrorContainer,
                            modifier = Modifier.padding(15.dp)
                        )
                    }
                }
                if (watches.isEmpty()) {
                    if (!pebbleFeatures.supportsDetectingOtherPebbleApps()) {
                        Card(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 16.dp, vertical = 8.dp),
                            colors = CardDefaults.cardColors(
                                containerColor = MaterialTheme.colorScheme.errorContainer
                            )
                        ) {
                            Text(
                                text = stringResource(Res.string.watches_uninstall_other_apps),
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onErrorContainer,
                                modifier = Modifier.padding(15.dp)
                            )
                        }
                    }
                }
                LazyColumn(
                    modifier = Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    // Reserve space so the last device rows can scroll clear of the floating
                    // add-device FAB (Scaffold does not reserve content padding for the FAB).
                    contentPadding = PaddingValues(bottom = 88.dp),
                    state = listState,
                ) {
                    itemsIndexed(
                        items = entries,
                        key = { _, entry -> entry.key }
                    ) { index, entry ->
                        when (entry) {
                            is DeviceListEntry.Watch -> WatchItem(
                                watch = entry.device,
                                bluetoothState = bluetoothEnabled,
                                allowedToConnect = !showOtherPebbleAppsWarningAndPreventConnection,
                                navBarNav = navBarNav,
                            )
                        }
                        if (index < entries.lastIndex) {
                            HorizontalDivider(
                                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.1f)
                            )
                        }
                    }
                }
            }
            discoveryScan?.let { scanType ->
                val uiContext = rememberUiContext()
                fun close() {
                    discoveryScan = null
                    libPebble.stopBleScan()
                    libPebble.stopClassicScan()
                }
                DiscoveredWatchesDialog(
                    watches = watches.filterIsInstance<DiscoveredPebbleDevice>(),
                    scanning = scanningStatus == ScanningStatus.ScanningWatchBle ||
                            scanningStatus == ScanningStatus.ScanningWatchClassic,
                    connectEnabled = bluetoothEnabled.enabled() && !showOtherPebbleAppsWarningAndPreventConnection,
                    onConnect = { watch ->
                        close()
                        if (uiContext != null) {
                            scope.launch {
                                companionDevice.registerDevice(watch.identifier, uiContext)
                                watch.connect()
                            }
                        }
                    },
                    onScanAgain = {
                        if (uiContext != null) {
                            when (scanType) {
                                DiscoveryScan.Ble -> scan(uiContext)
                                DiscoveryScan.Classic -> scanClassic(uiContext)
                            }
                        }
                    },
                    onDismiss = ::close,
                )
            }
        }
    }

    fabInfoDialog?.let { info ->
        M3Dialog(
            onDismissRequest = { fabInfoDialog = null },
            title = { Text(stringResource(info.title)) },
            buttons = {
                TextButton(onClick = { fabInfoDialog = null }) { Text(stringResource(UtilRes.string.close)) }
            },
        ) {
            Text(stringResource(info.body))
        }
    }
}

private enum class DiscoveryScan { Ble, Classic }

@Composable
private fun DiscoveredWatchesDialog(
    watches: List<DiscoveredPebbleDevice>,
    scanning: Boolean,
    connectEnabled: Boolean,
    onConnect: (DiscoveredPebbleDevice) -> Unit,
    onScanAgain: () -> Unit,
    onDismiss: () -> Unit,
) {
    var showResults by remember { mutableStateOf(false) }
    LaunchedEffect(scanning) {
        if (scanning) showResults = false
        delay(300.milliseconds)
        showResults = true
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(Res.string.watches_add_watch)) },
        text = {
            Column {
                Text(
                    stringResource(Res.string.watches_unpair_other_phones),
                    style = MaterialTheme.typography.bodySmall,
                )
                Spacer(Modifier.height(16.dp))
                if (scanning) {
                    CoreLinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                } else if (watches.isEmpty()) {
                    Text(stringResource(Res.string.watches_no_watches_found), modifier = Modifier.padding(vertical = 16.dp))
                }
                if (showResults && watches.isNotEmpty()) {
                    Text(
                        pluralStringResource(Res.plurals.watches_found_tap_to_connect, watches.size),
                        style = MaterialTheme.typography.titleSmall,
                        modifier = Modifier.padding(vertical = 12.dp),
                    )
                    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        items(watches, key = { it.identifier.asString }) { watch ->
                            Card(
                                onClick = { onConnect(watch) },
                                enabled = connectEnabled,
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    modifier = Modifier.padding(16.dp),
                                ) {
                                    WatchColorIndicator(watch.color())
                                    Spacer(Modifier.width(16.dp))
                                    Column {
                                        Text(watch.displayName(), style = MaterialTheme.typography.bodyLarge)
                                        watch.color()?.let {
                                            Text(
                                                it.uiDescription,
                                                style = MaterialTheme.typography.bodyMedium,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            if (!scanning) {
                TextButton(onClick = onScanAgain) { Text(stringResource(Res.string.watches_scan_again)) }
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text(stringResource(UtilRes.string.cancel)) }
        },
    )
}

private enum class FabInfo(val title: StringResource, val body: StringResource) {
    Watch(
        title = Res.string.watches_add_watch,
        body = Res.string.watches_fab_watch_info,
    ),
    ClassicWatch(
        title = Res.string.watches_add_classic_watch,
        body = Res.string.watches_fab_classic_watch_info,
    ),
}

@Composable
private fun FabMenuItemLabel(text: String, onInfoClick: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(text)
        IconButton(onClick = onInfoClick) {
            Icon(Icons.Outlined.Info, contentDescription = stringResource(Res.string.watches_about_item, text))
        }
    }
}

@Preview
@Composable
fun WatchesPreview() {
    PreviewWrapper {
        WatchesScreen(
            navBarNav = NoOpNavBarNav,
            topBarParams = WrapperTopBarParams,
        )
    }
}

sealed interface DeviceListEntry {
    val key: String

    data class Watch(val device: PebbleDevice) : DeviceListEntry {
        override val key get() = "watch-${device.identifier::class.simpleName}-${device.identifier.asString}"
    }
}

@Composable
private fun NicknameDialog(watch: KnownPebbleDevice, onDismissRequest: () -> Unit) {
    var nickname by remember { mutableStateOf(watch.nickname) }
    val focusRequester = remember { FocusRequester() }

    var textFieldValue by remember {
        mutableStateOf(TextFieldValue(nickname ?: watch.name))
    }

    // 1. Initial "Select All" logic when dialog opens
    LaunchedEffect(Unit) {
        textFieldValue = textFieldValue.copy(
            selection = TextRange(0, textFieldValue.text.length)
        )
        focusRequester.requestFocus()
    }

    // 2. Focus logic when nickname is cleared (via the button)
    LaunchedEffect(nickname) {
        // Only request focus if we aren't at the very start (Unit handle that)
        // This ensures the keyboard pops back up if the user hits "Cancel"
        focusRequester.requestFocus()
    }

    AlertDialog(
        onDismissRequest = onDismissRequest,
        title = { Text(stringResource(Res.string.watches_rename)) },
        text = {
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextField(
                        value = textFieldValue,
                        onValueChange = {
                            if (it.text.length <= 25) {
                                textFieldValue = it
                                nickname = if (it.text == watch.name) null else it.text
                            }
                        },
                        modifier = Modifier
                            .weight(1f)
                            .focusRequester(focusRequester), // Bind focus requester
                        singleLine = true,
                    )
                    if (nickname != null) {
                        IconButton(
                            onClick = {
                                nickname = null
                                textFieldValue = TextFieldValue(watch.name)
                            },
                        ) {
                            Icon(Icons.Default.Cancel, contentDescription = stringResource(Res.string.watches_remove_nickname))
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(
                onClick = {
                    watch.setNickname(nickname)
                    onDismissRequest()
                },
                enabled = nickname != watch.nickname
            ) {
                Text(stringResource(UtilRes.string.save))
            }
        },
        dismissButton = {
            TextButton(onClick = onDismissRequest) {
                Text(stringResource(UtilRes.string.back))
            }
        }
    )
}

object PebbleDeviceComparator : Comparator<PebbleDevice> {
    private fun getStateRank(device: PebbleDevice): Int {
        return when (device) {
            is ConnectedPebbleDevice -> 0
            is ConnectedPebbleDeviceInRecovery -> 1
            is ConnectingPebbleDevice -> 3
            is DisconnectingPebbleDevice -> 2
            is KnownPebbleDevice -> 4
            is DiscoveredPebbleDevice -> 5
            else -> Int.MAX_VALUE
        }
    }

    override fun compare(a: PebbleDevice, b: PebbleDevice): Int {
        val rankA = getStateRank(a)
        val rankB = getStateRank(b)
        return if (rankA != rankB) rankA.compareTo(rankB) else {
            // Sort by last connected if available
            val lastConnectedA =
                (a as? KnownPebbleDevice)?.lastConnected?.epochSeconds ?: Long.MIN_VALUE
            val lastConnectedB =
                (b as? KnownPebbleDevice)?.lastConnected?.epochSeconds ?: Long.MIN_VALUE
            if (lastConnectedA != lastConnectedB) {
                lastConnectedB.compareTo(lastConnectedA)
            } else {
                a.name.compareTo(b.name)
            }
        }
    }
}

fun FirmwareUpdateErrorStarting.message(): String = when (this) {
    FirmwareUpdateErrorStarting.ErrorDownloading -> "Failed to download firmware"
    FirmwareUpdateErrorStarting.ErrorParsingPbz -> "Failed to parse manifest"
}

@Composable
fun PebbleDevice.stateText(
    firmwareUpdateState: FirmwareUpdater.FirmwareUpdateStatus,
    languagePackInstallState: LanguagePackInstallState,
    coreConfig: CoreConfig,
): String {
    val installingState = when (firmwareUpdateState) {
        is FirmwareUpdater.FirmwareUpdateStatus.InProgress -> {
            val progress by firmwareUpdateState.progress.collectAsState()
            stringResource(Res.string.watches_state_updating_progress, firmwareUpdateState.update.version.stringVersion, (progress * 100).toInt())
        }

        is FirmwareUpdater.FirmwareUpdateStatus.NotInProgress.ErrorStarting -> {
            val error = when (firmwareUpdateState.error) {
                FirmwareUpdateErrorStarting.ErrorDownloading -> stringResource(Res.string.watches_fw_error_download)
                FirmwareUpdateErrorStarting.ErrorParsingPbz -> stringResource(Res.string.watches_fw_error_parse)
            }
            stringResource(Res.string.watches_state_error_starting, error)
        }
        is FirmwareUpdater.FirmwareUpdateStatus.NotInProgress.Idle -> when (languagePackInstallState) {
            is LanguagePackInstallState.Installing -> stringResource(Res.string.watches_state_installing_language, languagePackInstallState.language)
            is LanguagePackInstallState.Idle -> null
            is LanguagePackInstallState.Downloading -> stringResource(Res.string.watches_state_downloading_language, languagePackInstallState.language)
        }
        is FirmwareUpdater.FirmwareUpdateStatus.WaitingForReboot -> if (firmwareUpdateState.viaPrf) {
            stringResource(Res.string.watches_state_rebooting_recovery_install, firmwareUpdateState.update.version.stringVersion)
        } else {
            stringResource(Res.string.watches_state_rebooting_finish, firmwareUpdateState.update.version.stringVersion)
        }
        is FirmwareUpdater.FirmwareUpdateStatus.WaitingToStart -> stringResource(Res.string.watches_state_updating, firmwareUpdateState.update.version.stringVersion)
    }
    val reversePpogState = when {
        !coreConfig.showWatchConnectionDebugInfo -> ""
        reversePpogVersion() != null -> " (reverse PPOG: ${reversePpogVersion()})"
        else -> ""
    }
    val stateText = when (this) {
        is ConnectedPebbleDevice -> withDetail(stringResource(Res.string.watches_state_connected) + reversePpogState, installingState)
        is ConnectedPebbleDeviceInRecovery -> withDetail(stringResource(Res.string.watches_state_connected_factory) + reversePpogState, installingState)
        is ConnectingPebbleDevice -> {
            val reboot = rebootingForFirmwareUpdate
            val connectingState =
                when {
                reboot != null -> {
                    val rebooting = if (reboot.viaPrf) stringResource(Res.string.watches_state_rebooting_recovery_update) else stringResource(Res.string.watches_state_rebooting_after_update)
                    withDetail(rebooting, if (negotiating) stringResource(Res.string.watches_state_negotiating) else stringResource(Res.string.watches_state_waiting))
                }

                negotiating -> stringResource(Res.string.watches_state_negotiating)
                else -> stringResource(Res.string.watches_state_connecting)
            }
            "$connectingState$reversePpogState"
        }

        is KnownPebbleDevice, is DiscoveredPebbleDevice -> stringResource(Res.string.watches_state_disconnected)
        is DisconnectingPebbleDevice -> stringResource(Res.string.watches_state_disconnecting)
    }
    return stateText
}

@Composable
private fun withDetail(state: String, detail: String?): String =
    if (detail == null) state else stringResource(Res.string.watches_state_detail, state, detail)

private fun PebbleDevice.reversePpogVersion(): ReversePpogVersion? =
    when (this) {
        is ConnectedPebbleDevice -> reversePpogVersion
        is ConnectedPebbleDeviceInRecovery -> reversePpogVersion
        is ConnectingPebbleDevice -> reversePpogVersion
        else -> null
    }

private fun PebbleDevice.isActive(): Boolean = when (this) {
    is ConnectedPebbleDevice, is ConnectingPebbleDevice, is ConnectedPebbleDeviceInRecovery -> true
    else -> false
}

expect fun postTestNotification(appContext: AppContext)

expect fun openSystemBluetoothSettings(appContext: AppContext)

expect fun ImageBitmap.toPngBytes(): ByteArray

expect fun PebbleBitmap.toImageBitmap(): ImageBitmap

@Composable
fun WatchItem(
    watch: PebbleDevice,
    bluetoothState: BluetoothState,
    allowedToConnect: Boolean,
    navBarNav: NavBarNav,
) {
    ListItem(
        headlineContent = {
            WatchHeader(watch)
        },
        supportingContent = {
            Column {
                WatchDetails(
                    watch = watch,
                    bluetoothState = bluetoothState,
                    allowedToConnect = allowedToConnect,
                    navBarNav = navBarNav,
                )
            }
        },
    )
}

@Composable
fun WatchMenu(watch: PebbleDevice, navBarNav: NavBarNav) {
    var showMenu by remember { mutableStateOf(false) }
    var debugMenuExpanded by remember { mutableStateOf(false) }
    var showRenameDialog by remember { mutableStateOf(false) }
    var showScreenshotDialog by remember { mutableStateOf(false) }
    var showForgetDialog by remember { mutableStateOf(false) }
    var showLanguageDialog by remember { mutableStateOf(false) }
    var showNotificationDialog by remember { mutableStateOf(false) }
    val showConfirmCoreDumpDialog = remember { mutableStateOf(false) }
    val showConfirmResetIntoPrfDialog = remember { mutableStateOf(false) }
    val showConfirmFactoryResetDialog = remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    Box {
        IconButton(onClick = { showMenu = !showMenu }) {
            Icon(Icons.Default.MoreVert, contentDescription = stringResource(Res.string.watches_more_options))
        }
        DropdownMenu(
            expanded = showMenu,
            onDismissRequest = { showMenu = false },
            modifier = Modifier.widthIn(min = 250.dp),
        ) {
            val firmwareVersion = when {
                watch is KnownPebbleDevice -> watch.runningFwVersion
                watch is BleDiscoveredPebbleDevice -> {
                    val extInfo = watch.pebbleScanRecord.extendedInfo
                    if (extInfo != null) {
                        "v${extInfo.major}.${extInfo.minor}.${extInfo.patch}"
                    } else null
                }

                else -> null
            }
            if (firmwareVersion != null) {
                Box(
                    modifier = Modifier
                        .padding(horizontal = 12.dp, vertical = 12.dp)
                        .fillMaxWidth()
                ) {
                    Text(
                        text = "PebbleOS $firmwareVersion",
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
            }

            if (watch is ConnectedPebble.Firmware) {
                if (watch.firmwareUpdateAvailable.checkingForUpdates) {
                    val infiniteTransition =
                        rememberInfiniteTransition(label = "checkUpdateRotation")
                    val rotate by infiniteTransition.animateFloat(
                        initialValue = 0f,
                        targetValue = 360f,
                        animationSpec = infiniteRepeatable(
                            animation = tween(1000, easing = LinearEasing),
                            repeatMode = RepeatMode.Restart
                        ),
                        label = "rotate"
                    )

                    DropdownMenuItem(
                        text = { Text(stringResource(Res.string.watches_checking_updates)) },
                        leadingIcon = {
                            Icon(
                                Icons.Outlined.Autorenew,
                                contentDescription = null,
                                modifier = Modifier.graphicsLayer { rotationZ = rotate },
                            )
                        },
                        enabled = false,
                        onClick = {}
                    )
                } else {
                    DropdownMenuItem(
                        text = { Text(stringResource(Res.string.watches_check_updates)) },
                        leadingIcon = {
                            Icon(Icons.Outlined.Autorenew, contentDescription = null)
                        },
                        onClick = {
                            watch.checkforFirmwareUpdate(true)
                        }
                    )
                }
            }

            HorizontalDivider()

            if (watch is ConnectedPebbleDevice) {
                val languagePackRepository: LanguagePackRepository = koinInject()
                val languagePackInstalled = watch.languagePackInstalled(languagePackRepository)
                val languageText = when  {
                    languagePackInstalled.isNullOrBlank() -> stringResource(Res.string.watches_language)
                    else -> stringResource(Res.string.watches_language_installed, languagePackInstalled)
                }
                DropdownMenuItem(
                    text = { Text(languageText) },
                    leadingIcon = {
                        Icon(
                            Icons.Outlined.Language,
                            contentDescription = null
                        )
                    },
                    onClick = {
                        showMenu = false
                        showLanguageDialog = true
                    }
                )

                DropdownMenuItem(
                    text = { Text(stringResource(Res.string.watches_screenshot)) },
                    leadingIcon = {
                        Icon(
                            Icons.Outlined.Image,
                            contentDescription = null
                        )
                    },
                    onClick = {
                        showMenu = false
                        showScreenshotDialog = true
                    }
                )

                HorizontalDivider()
            }

            if (watch is KnownPebbleDevice) {
                DropdownMenuItem(
                    text = { Text(stringResource(Res.string.watches_rename)) },
                    leadingIcon = {
                        Icon(
                            Icons.Outlined.DriveFileRenameOutline,
                            contentDescription = null
                        )
                    },
                    onClick = {
                        showMenu = false
                        showRenameDialog = true
                    }
                )

                DropdownMenuItem(
                    text = { Text(stringResource(UtilRes.string.remove)) },
                    leadingIcon = { Icon(Icons.Outlined.Delete, contentDescription = null) },
                    onClick = {
                        showMenu = false
                        showForgetDialog = true
                    }
                )

                HorizontalDivider()
            }

            val libPebble = rememberLibPebble()
            if (watch is ConnectedPebble.DevConnection) {
                val config by libPebble.config.collectAsState()
                val usersDao: UsersDao = koinInject()
                val user by usersDao.user.collectAsState(null)
                val active by watch.devConnectionActive.collectAsState()
                val canUseDevConnection = user?.isAnonymousUser == false || config.watchConfig.lanDevConnection
                DropdownMenuItem(
                    text = { Text(stringResource(Res.string.watches_dev_connection)) },
                    leadingIcon = { Icon(Icons.Outlined.DeveloperBoard, contentDescription = null) },
                    trailingIcon = { Switch(
                        checked = active,
                        onCheckedChange = null,
                    ) },
                    enabled = canUseDevConnection,
                    onClick = {
                        scope.launch {
                            if (active) {
                                watch.stopDevConnection()
                            } else {
                                watch.startDevConnection()
                            }
                        }
                    }
                )

                val error by watch.devConnectionError.collectAsState()
                if (!active && error != null) {
                    Text(
                        text = stringResource(Res.string.watches_dev_connection_failed, error.toString()),
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.error,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 12.dp),
                    )
                }

                if (active) {
                    if (config.watchConfig.lanDevConnection) {
                        val (v4, v6) = remember { getIPAddress() }
                        v4?.let {
                            Box(
                                modifier = Modifier
                                    .padding(horizontal = 12.dp, vertical = 12.dp)
                                    .fillMaxWidth()
                            ) {
                                Text(
                                    text = "IPv4: $v4",
                                    style = MaterialTheme.typography.labelMedium,
                                )
                            }
                        }
                        v6?.let {
                            Box(
                                modifier = Modifier
                                    .padding(horizontal = 12.dp, vertical = 12.dp)
                                    .fillMaxWidth()
                            ) {
                                Text(
                                    text = "IPv6: $v6",
                                    style = MaterialTheme.typography.labelMedium,
                                )
                            }
                        }
                    }
                }
                HorizontalDivider()
            }

            val settings: Settings = koinInject()
            val showDebugOptions = settings.showDebugOptions()
            if (showDebugOptions && watch is CommonConnectedDevice) {
                Box {
                    DropdownMenuItem(
                        text = { Text("Debug") },
                        leadingIcon = { Icon(Icons.Default.Terminal, null) },
                        trailingIcon = { Icon(Icons.Default.ChevronRight, null) },
                        onClick = { debugMenuExpanded = true }
                    )

                    val debugMenuTheme = MaterialTheme.colorScheme.copy(
                        surface = MaterialTheme.colorScheme.primary,
                        onSurface = MaterialTheme.colorScheme.onPrimary
                    )
                    MaterialTheme(colorScheme = debugMenuTheme) {
                        DropdownMenu(
                            expanded = debugMenuExpanded,
                            onDismissRequest = { debugMenuExpanded = false },
                            containerColor = MaterialTheme.colorScheme.primary,
                        ) {
                            DropdownMenuItem(
                                text = { Text("Firmware Update Debug") },
                                leadingIcon = {
                                    Icon(
                                        Icons.Default.SystemUpdateAlt,
                                        contentDescription = null,
                                        tint = MaterialTheme.colorScheme.onPrimary,
                                    )
                                },
                                onClick = {
                                    showMenu = false
                                    debugMenuExpanded = false
                                    navBarNav.navigateTo(
                                        PebbleRoutes.FirmwareSideloadRoute(
                                            watch.identifier.asString,
                                        )
                                    )
                                }
                            )

                            HorizontalDivider(color = MaterialTheme.colorScheme.onPrimary.copy(alpha = 0.4f))

                            if (watch is ConnectedPebbleDevice) {
                                DropdownMenuItem(
                                    text = { Text("Ping Watch") },
                                    leadingIcon = {
                                        Icon(
                                            Icons.Default.NetworkPing,
                                            contentDescription = null,
                                            tint = MaterialTheme.colorScheme.onPrimary,
                                        )
                                    },
                                    onClick = {
                                        showMenu = false
                                        debugMenuExpanded = false
                                        scope.launch { watch.sendPing(1234u) }
                                    }
                                )

                                DropdownMenuItem(
                                    text = { Text("Write Notification") },
                                    leadingIcon = {
                                        Icon(
                                            Icons.Default.NotificationAdd,
                                            contentDescription = null,
                                            tint = MaterialTheme.colorScheme.onPrimary,
                                        )
                                    },
                                    onClick = {
                                        showMenu = false
                                        debugMenuExpanded = false
                                        scope.launch { showNotificationDialog = true }
                                    }
                                )

                                HorizontalDivider(color = MaterialTheme.colorScheme.onPrimary.copy(alpha = 0.4f))

                                DropdownMenuItem(
                                    text = { Text("Create a Core Dump") },
                                    leadingIcon = {
                                        Icon(
                                            Icons.Default.Warning,
                                            contentDescription = null,
                                            tint = MaterialTheme.colorScheme.onPrimary,
                                        )
                                    },
                                    onClick = {
                                        showMenu = false
                                        debugMenuExpanded = false
                                        showConfirmCoreDumpDialog.value = true
                                    }
                                )

                                if (watch.watchInfo.recoveryFwVersion != null) {
                                    DropdownMenuItem(
                                        text = { Text("Reset into PRF") },
                                        leadingIcon = {
                                            Icon(
                                                Icons.Default.Warning,
                                                contentDescription = null,
                                                tint = MaterialTheme.colorScheme.onPrimary,
                                            )
                                        },
                                        onClick = {
                                            showMenu = false
                                            debugMenuExpanded = false
                                            showConfirmResetIntoPrfDialog.value = true
                                        }
                                    )

                                    DropdownMenuItem(
                                        text = { Text("Factory reset") },
                                        leadingIcon = {
                                            Icon(
                                                Icons.Default.Warning,
                                                contentDescription = null,
                                                tint = MaterialTheme.colorScheme.onPrimary,
                                            )
                                        },
                                        onClick = {
                                            showMenu = false
                                            debugMenuExpanded = false
                                            showConfirmFactoryResetDialog.value = true
                                        }
                                    )
                                }
                            }
                        }
                    }
                }

                HorizontalDivider()
            }

            val serial = when (watch) {
                is KnownPebbleDevice -> watch.serial
                is BleDiscoveredPebbleDevice -> watch.pebbleScanRecord.serialNumber
                else -> null
            }
            if (serial != null) {
                Box(
                    modifier = Modifier
                        .padding(horizontal = 12.dp, vertical = 12.dp)
                        .fillMaxWidth()
                ) {
                    Text(
                        text = stringResource(Res.string.watches_serial, serial),
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
            }
        }
    }

    if (showRenameDialog && watch is KnownPebbleDevice) {
        NicknameDialog(watch, onDismissRequest = { showRenameDialog = false })
    }
    if (showScreenshotDialog && watch is ConnectedPebble.Screenshot) {
        ScreenshotDialog(watch, onDismissRequest = { showScreenshotDialog = false }, navBarNav)
    }
    if (showLanguageDialog && watch is ConnectedPebbleDevice) {
        LanguageDialog(watch, onDismissRequest = { showLanguageDialog = false })
    }
    if (showNotificationDialog && watch is ConnectedPebbleDevice) {
        NotificationDialog(
            onDismiss = { showNotificationDialog = false },
        )
    }
    if (watch is ConnectedPebbleDevice) {
        ConfirmDialog(
            show = showConfirmCoreDumpDialog,
            title = "Create a Core Dump?",
            text = "This will capture the current state of the watch - then the watch will reset. Send a bug report after reconnection to send us the core dump. Only use this if we asked you to!",
            onConfirm = {
                watch.createCoreDump()
            },
            confirmText = "OK",
        )
        ConfirmDialog(
            show = showConfirmResetIntoPrfDialog,
            title = "Reset into PRF?",
            text = "This will reset the watch into recovery mode. Not for general public use.",
            onConfirm = {
                if (watch.watchInfo.recoveryFwVersion != null) {
                    watch.resetIntoPrf()
                }
            },
            confirmText = "OK",
        )
        ConfirmDialog(
            show = showConfirmFactoryResetDialog,
            title = "Factory reset?",
            text = "This will wipe the watch completely",
            onConfirm = {
                if (watch.watchInfo.recoveryFwVersion != null) {
                    watch.factoryReset()
                }
            },
            confirmText = "OK",
        )
    }
    if (showForgetDialog && watch is KnownPebbleDevice) {
        AlertDialog(
            onDismissRequest = { showForgetDialog = false },
            title = { Text(stringResource(Res.string.watches_remove_device_title, watch.displayName())) },
            text = { Text(stringResource(Res.string.watches_are_you_sure)) },
            confirmButton = {
                TextButton(onClick = {
                    logger.d { "forget: ${watch.identifier}" }
                    watch.forget()
                    showForgetDialog = false
                }) { Text(stringResource(UtilRes.string.remove)) }
            },
            dismissButton = {
                TextButton(onClick = {
                    showForgetDialog = false
                }) { Text(stringResource(UtilRes.string.cancel)) }
            }
        )
    }
}

@Serializable
data class TestNotificationContent(
    val title: String = "Test Notification",
    val body: String = "This is a test notification",
    val icon: TimelineIcon? = TimelineIcon.GenericSms,
    val color: TimelineColor? = TimelineColor.Orange,
)

@Composable
fun ConnectedPebbleDevice.languagePackInstalled(repository: LanguagePackRepository): String? {
    val manifest by repository.manifest.collectAsState()
    val languagePackInstalledAtConnectionTime = installedLanguagePack
    val installedName = remember(languagePackInstalledAtConnectionTime, manifest) {
        languagePackInstalledAtConnectionTime?.let { repository.displayNameForInstalled(it) }
    }
    val languagePackRecentlyInstalledSinceConnection = (languagePackInstallState as? LanguagePackInstallState.Idle)?.activeLanguage
    return languagePackRecentlyInstalledSinceConnection ?: installedName
}

private const val CUSTOM_NOTIFICATION_CONTENT_KEY = "custom_notification_content"

@OptIn(ExperimentalSerializationApi::class, ExperimentalSettingsApi::class)
@Composable
private fun NotificationDialog(
    onDismiss: () -> Unit,
) {
    val settings: Settings = koinInject()
    var content by remember { mutableStateOf(settings.decodeValue(CUSTOM_NOTIFICATION_CONTENT_KEY, TestNotificationContent())) }
    val scope = rememberCoroutineScope()
    val libPebble = rememberLibPebble()

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Send Notification") },
        text = {
            Column {
                TextField(
                    value = content.title,
                    onValueChange = { content = content.copy(title = it) },
                    label = { Text("Title") },
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)
                )
                TextField(
                    value = content.body,
                    onValueChange = { content = content.copy(body = it) },
                    label = { Text("Body") },
                    modifier = Modifier.fillMaxWidth()
                )
                SelectColorOrNone(
                    currentColorName = content.color?.name,
                    onChangeColor = { color ->
                        content = content.copy(color = color)
                    },
                )
                SelectIconOrNone(
                    currentIcon = TimelineIcon.fromCode(content.icon?.code),
                    onChangeIcon = { icon ->
                        content = content.copy(icon = icon)
                    },
                )
            }
        },
        confirmButton = {
            TextButton(onClick = {
                settings.encodeValue(CUSTOM_NOTIFICATION_CONTENT_KEY, content)
                onDismiss()
                scope.launch {
                    val testActionId: UByte = 0u
                    val notif = buildTimelineNotification(
                        timestamp = Clock.System.now(),
                        parentId = Uuid.NIL,
                    ) {
                        layout = TimelineItemLayout.GenericNotification
                        attributes {
                            title { content.title }
                            body { content.body }
                            content.icon?.let { tinyIcon { it } }
                            content.color?.let { backgroundColor { it.toPebbleColor() } }
                        }
                        actions {
                            action(TimelineActionType.Generic) {
                                attributes {
                                    title { "Test" }
                                }
                            }
                        }
                    }
                    libPebble.sendNotification(
                        notif, mapOf(
                            testActionId to { _ ->
                                TimelineActionResult(
                                    success = true,
                                    icon = TimelineIcon.GenericConfirmation,
                                    title = "Test Success"
                                )
                            }
                        ))
                }
            }) {
                Text("Send")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(stringResource(UtilRes.string.cancel))
            }
        }
    )
}

@Composable
fun ScreenshotDialog(watch: ConnectedPebble.Screenshot, onDismissRequest: () -> Unit, navBarNav: NavBarNav) {
    var screenshot by remember { mutableStateOf<ImageBitmap?>(null) }
    val scope = rememberCoroutineScope()
    val nextBugReportContext: NextBugReportContext = koinInject()
    val appContext: AppContext = koinInject()

    suspend fun takeScreenshot() {
        screenshot = null
        screenshot = watch.takeScreenshot()?.toImageBitmap()
        logger.v { "screenshot = $screenshot" }
    }

    LaunchedEffect(Unit) {
        takeScreenshot()
    }

    AlertDialog(
        onDismissRequest = onDismissRequest,
        title = { Text(stringResource(Res.string.watches_screenshot)) },
        text = {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier.fillMaxWidth(),
            ) {
                val screenshot = screenshot
                if (screenshot == null) {
                    CircularProgressIndicator(modifier = Modifier.align(Alignment.CenterHorizontally))
                } else {
                    IconButton(onClick = { scope.launch { takeScreenshot() } }) {
                        Icon(Icons.Default.Refresh, contentDescription = null)
                    }

                    ElevatedCard(
                        shape = CutCornerShape(0.dp),
                        elevation = CardDefaults.cardElevation(
                            defaultElevation = 8.dp,
                        ),
                        modifier = Modifier.background(Color.Transparent).padding(bottom = 8.dp),
                    ) {
                        val height = 140.dp
                        val width = height / screenshot.height * screenshot.width
                        Image(
                            bitmap = screenshot,
                            contentDescription = stringResource(Res.string.watches_screenshot),
                            modifier = Modifier.height(height).width(width),
                        )
                    }

                    FlowRow(
                        horizontalArrangement = Arrangement.Center,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        PebbleElevatedButton(
                            text = stringResource(Res.string.watches_bug_report),
                            onClick = {
                                nextBugReportContext.nextContext = null
                                scope.launch {
                                    val tempScreenshotFile = withContext(Dispatchers.Default) {
                                        val file = getTempFilePath(
                                            appContext,
                                            "watch-screenshot.png"
                                        )
                                        SystemFileSystem.sink(file, append = false).buffered().use { sink ->
                                            sink.write(screenshot.toPngBytes())
                                        }
                                        file
                                    }
                                    navBarNav.navigateTo(
                                        CommonRoutes.BugReport(
                                            pebble = true,
                                            screenshotPath = tempScreenshotFile.toString(),
                                        )
                                    )
                                }
                            },
                            icon = Icons.Default.BugReport,
                            primaryColor = false,
                            modifier = Modifier.padding(5.dp),
                        )

                        val platformShareLauncher = koinInject<PlatformShareLauncher>()
                        PebbleElevatedButton(
                            text = stringResource(Res.string.watches_share),
                            onClick = {
                                platformShareLauncher.shareImage(
                                    screenshot,
                                    "pebble_screenshot.png"
                                )
                            },
                            icon = Icons.Default.Share,
                            primaryColor = false,
                            modifier = Modifier.padding(5.dp),
                        )
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismissRequest) {
                Text(stringResource(UtilRes.string.back))
            }
        },
    )
}


@Composable
private fun WatchColorIndicator(color: WatchColor?) {
    val round = color?.platform == WatchType.CHALK || color?.platform == WatchType.GABBRO
    val shape = if (round) CircleShape else RoundedCornerShape(6.dp)
    val modifier = if (round) Modifier.size(16.dp) else Modifier.size(width = 13.dp, height = 17.dp)
    val accent = color?.accentColor?.let { Color(it) }
    Box(
        modifier
            .background(color?.color?.let { Color(it) } ?: MaterialTheme.colorScheme.surfaceVariant, shape)
            .border(
                if (accent != null) 2.5.dp else 1.dp,
                accent ?: MaterialTheme.colorScheme.outline,
                shape,
            )
    )
}

@Composable
fun WatchHeader(watch: PebbleDevice) {
    Row {
        Text(
            text = watch.displayName(),
            fontSize = 23.sp,
            fontWeight = when {
                watch.isActive() -> FontWeight.Bold
                else -> FontWeight.Normal
            },
        )
    }
}

@Composable
fun WatchDetails(
    watch: PebbleDevice,
    bluetoothState: BluetoothState,
    allowedToConnect: Boolean,
    navBarNav: NavBarNav,
) {
    val appContext: AppContext = koinInject()
    val pebbleFeatures = koinInject<PebbleFeatures>()
    val coreConfigFlow = koinInject<CoreConfigFlow>()
    val coreConfig by coreConfigFlow.flow.collectAsState()
    val firmwareUpdateState = remember(watch) {
        if (watch is ConnectedPebble.Firmware) {
            watch.firmwareUpdateState
        } else {
            FirmwareUpdater.FirmwareUpdateStatus.NotInProgress.Idle()
        }
    }
    val firmwareUpdateInProgress =
        firmwareUpdateState !is FirmwareUpdater.FirmwareUpdateStatus.NotInProgress
    val languagePackInstallState = (watch as? ConnectedPebble.LanguageState)?.languagePackInstallState ?: LanguagePackInstallState.Idle()
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(
            text = watch.stateText(firmwareUpdateState, languagePackInstallState, coreConfig),
            fontWeight = when {
                watch.isActive() -> FontWeight.Bold
                else -> FontWeight.Normal
            },
            fontSize = 16.sp,
            modifier = Modifier.padding(vertical = 3.dp),
        )
    }
    if (firmwareUpdateInProgress) {
        if (firmwareUpdateState is FirmwareUpdater.FirmwareUpdateStatus.InProgress) {
            val progress by firmwareUpdateState.progress.collectAsState()
            CoreLinearProgressIndicator(
                progress = { progress },
                modifier = Modifier.fillMaxWidth().padding(vertical = 7.dp),
            )
        }
    } else if (languagePackInstallState is LanguagePackInstallState.Installing) {
        val progress by languagePackInstallState.progress.collectAsState()
        CoreLinearProgressIndicator(
            progress = { progress },
            modifier = Modifier.fillMaxWidth().padding(vertical = 7.dp),
        )
    }
    val watchColorText = remember(watch) {
        watch.color()?.uiDescription
    }
    FlowRow(verticalArrangement = Arrangement.Center) {
        if (watch is ConnectedPebble.DevConnection) {
            val devConnectionActive by watch.devConnectionActive.collectAsState()
            if (devConnectionActive) {
                Icon(
                    imageVector = Icons.Outlined.DeveloperBoard,
                    contentDescription = stringResource(Res.string.watches_dev_connection_active),
                    modifier = Modifier.size(18.dp).padding(end = 5.dp),
                    tint = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
        if (watchColorText != null) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.padding(end = 5.dp).align(Alignment.CenterVertically),
            ) {
                WatchColorIndicator(watch.color())
                Spacer(Modifier.width(6.dp))
                Text(
                    text = watchColorText,
                    fontSize = 12.sp,
                    lineHeight = 14.sp,
                )
            }
        }
        if (watch is ConnectedPebble.Battery) {
            val batteryLevel = watch.batteryLevel
            if (batteryLevel != null) {
                // Use a Row to keep Icon and Text together,
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.padding(end = 5.dp)
                ) {
                    Icon(
                        imageVector = batteryLevel.batteryIcon(),
                        contentDescription = stringResource(Res.string.watches_battery),
                        modifier = Modifier.size(18.dp),
                        tint = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Text(
                        text = "$batteryLevel%",
                        fontSize = 11.sp,
                        lineHeight = 12.sp,
                    )
                }
            }
        }
    }
    Spacer(modifier = Modifier.height(5.dp))
    val firmwareUpdateAvailable =
        (watch as? ConnectedPebble.Firmware)?.firmwareUpdateAvailable?.result
    val firmwareUpdater = watch as? ConnectedPebble.Firmware
    val scope = rememberCoroutineScope()
    val companionDevice: CompanionDevice = koinInject()
    val pebbleAccount = koinInject<PebbleAccount>()
    val loggedIn by pebbleAccount.loggedIn.collectAsState()
    val uriHandler = LocalUriHandler.current

    if (firmwareUpdateAvailable is FirmwareUpdateCheckResult.FoundUpdate && firmwareUpdater != null && !firmwareUpdateInProgress) {
        var showFirmwareUpdateConfirmDialog by remember { mutableStateOf(false) }
        if (showFirmwareUpdateConfirmDialog) {
            AlertDialog(
                onDismissRequest = { showFirmwareUpdateConfirmDialog = false },
                title = { Text(stringResource(Res.string.watches_install_pebbleos, firmwareUpdateAvailable.version.stringVersion)) },
                text = {
                    Column(Modifier.verticalScroll(rememberScrollState())) {
                        Text(firmwareUpdateAvailable.notes)
                    }
                },
                confirmButton = {
                    TextButton(onClick = {
                        showFirmwareUpdateConfirmDialog = false
                        firmwareUpdater.updateFirmware(firmwareUpdateAvailable, FirmwareUpdateTrigger.Ui)
                    }) { Text(stringResource(UtilRes.string.install)) }
                },
                dismissButton = { TextButton(onClick = { showFirmwareUpdateConfirmDialog = false }) { Text(stringResource(UtilRes.string.cancel)) } }
            )
        }
        PebbleElevatedButton(
            text = stringResource(Res.string.watches_update_pebbleos),
            onClick = {
                logger.d { "Starting firmware update from watches screen" }
                showFirmwareUpdateConfirmDialog = true
            },
            enabled = bluetoothState.enabled(),
            icon = Icons.Default.SystemUpdateAlt,
            contentDescription = stringResource(Res.string.watches_update_pebbleos),
            primaryColor = true,
            modifier = Modifier.padding(vertical = 5.dp),
        )
    } else if (firmwareUpdateAvailable is FirmwareUpdateCheckResult.UpdateCheckFailed) {
        Card(
            modifier = Modifier
//                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 8.dp),
            colors = CardDefaults.cardColors(
                containerColor = MaterialTheme.colorScheme.errorContainer
            )
        ) {
            Text(
                text = firmwareUpdateAvailable.error,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onErrorContainer,
                modifier = Modifier.padding(15.dp)
            )
        }
    }
    var companionApproved by remember(watch) { mutableStateOf(companionDevice.hasApprovedDevice(watch.identifier)) }
    if (watch is KnownPebbleDevice && !companionApproved && !coreConfig.disableCompanionDeviceManager) {
        val uiContext = rememberUiContext()
        PebbleElevatedButton(
            text = stringResource(Res.string.watches_enable_background_access),
            onClick = {
                if (uiContext == null) return@PebbleElevatedButton
                scope.launch {
                    // CDM can only find the watch while it's advertising, i.e. not connected
                    val wasActive = watch is ActiveDevice
                    if (watch is ActiveDevice) watch.disconnect()
                    try {
                        companionDevice.registerDevice(watch.identifier, uiContext)
                    } finally {
                        if (wasActive) watch.connect()
                    }
                    companionApproved = companionDevice.hasApprovedDevice(watch.identifier)
                }
            },
            enabled = bluetoothState.enabled(),
            primaryColor = true,
            modifier = Modifier.padding(vertical = 5.dp),
        )
    }
    val failureInfo = watch.connectionFailureInfo
    if (watch !is CommonConnectedDevice && failureInfo?.reason == ConnectionFailureReason.CreateBondFailed) {
        ConnectionFailureGuidanceButton(
            appContext = appContext,
            pebbleFeatures = pebbleFeatures,
            buttonText = stringResource(Res.string.watches_error_pairing),
            dialogTitle = stringResource(Res.string.watches_error_pairing),
            dialogText = stringResource(Res.string.watches_error_pairing_body),
        )
    }
    if (watch !is CommonConnectedDevice && failureInfo?.reason == ConnectionFailureReason.ClassicConnectionFailed && failureInfo.times >= 5) {
        ConnectionFailureGuidanceButton(
            appContext = appContext,
            pebbleFeatures = pebbleFeatures,
            buttonText = stringResource(Res.string.watches_connection_failing),
            dialogTitle = stringResource(Res.string.watches_cant_connect_title),
            dialogText = stringResource(Res.string.watches_cant_connect_body),
        )
    }
    if (watch !is CommonConnectedDevice && failureInfo?.reason == ConnectionFailureReason.PeripheralNotFound && failureInfo.times >= PERIPHERAL_NOT_FOUND_MAX_ATTEMPTS) {
        ConnectionFailureGuidanceButton(
            appContext = appContext,
            pebbleFeatures = pebbleFeatures,
            buttonText = stringResource(Res.string.watches_cant_find_watch),
            dialogTitle = stringResource(Res.string.watches_cant_find_watch),
            dialogText = stringResource(Res.string.watches_cant_find_watch_body),
        )
    }
    if (watch !is CommonConnectedDevice && failureInfo?.reason == ConnectionFailureReason.MalformedConnectivityStatus) {
        ConnectionFailureGuidanceButton(
            appContext = appContext,
            pebbleFeatures = pebbleFeatures,
            buttonText = stringResource(Res.string.watches_error_restart_button),
            dialogTitle = stringResource(Res.string.watches_restart_title),
            dialogText = stringResource(Res.string.watches_restart_body),
            showBluetoothSettingsLink = false,
        )
    }
    Row {
        Box(modifier = Modifier.weight(1f)) {
            if (watch is ActiveDevice) {
                PebbleElevatedButton(
                    text = stringResource(UtilRes.string.disconnect),
                    onClick = { watch.disconnect() },
                    enabled = bluetoothState.enabled() && !firmwareUpdateInProgress,
                    primaryColor = false,
                    modifier = Modifier.padding(vertical = 5.dp),
                )
            } else if (watch !is DisconnectingPebbleDevice) {
                val uiContext = rememberUiContext()
                if (uiContext != null) {
                    PebbleElevatedButton(
                        text = stringResource(UtilRes.string.connect),
                        onClick = {
                            scope.launch {
                                companionDevice.registerDevice(watch.identifier, uiContext)
                                watch.connect()
                            }
                        },
                        enabled = bluetoothState.enabled() && allowedToConnect,
                        primaryColor = false,
                        modifier = Modifier.padding(vertical = 5.dp),
                    )
                }
            }
        }
        WatchMenu(watch, navBarNav)
    }
}

@Composable
private fun ConnectionFailureGuidanceButton(
    appContext: AppContext,
    pebbleFeatures: PebbleFeatures,
    buttonText: String,
    dialogTitle: String,
    dialogText: String,
    showBluetoothSettingsLink: Boolean = true,
) {
    var showDialog by remember { mutableStateOf(false) }
    val canDeepLink = showBluetoothSettingsLink && pebbleFeatures.supportsLinkingToOsBtSettings()
    if (showDialog) {
        AlertDialog(
            onDismissRequest = { showDialog = false },
            title = { Text(dialogTitle) },
            text = { Text(dialogText) },
            confirmButton = {
                if (canDeepLink) {
                    TextButton(onClick = {
                        openSystemBluetoothSettings(appContext)
                        showDialog = false
                    }) { Text(stringResource(Res.string.watches_open_bt_settings)) }
                } else {
                    TextButton(onClick = { showDialog = false }) { Text(stringResource(UtilRes.string.ok)) }
                }
            },
            dismissButton = if (canDeepLink) {
                { TextButton(onClick = { showDialog = false }) { Text(stringResource(UtilRes.string.cancel)) } }
            } else null,
        )
    }
    PebbleElevatedButton(
        text = buttonText,
        icon = Icons.Default.Error,
        onClick = { showDialog = true },
        primaryColor = true,
        modifier = Modifier.padding(vertical = 5.dp),
    )
}

fun Int.batteryIcon() = when {
    this >= 98 -> Icons.Default.BatteryFull
    this >= 82 -> Icons.Default.Battery6Bar
    this >= 67 -> Icons.Default.Battery5Bar
    this >= 51 -> Icons.Default.Battery4Bar
    this >= 36 -> Icons.Default.Battery3Bar
    this >= 20 -> Icons.Default.Battery2Bar
    this >= 5 -> Icons.Default.Battery1Bar
    else -> Icons.Default.Battery0Bar
}
