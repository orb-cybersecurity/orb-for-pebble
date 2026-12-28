package io.rebble.libpebblecommon.connection.bt.ble.pebble

import io.rebble.libpebblecommon.LibPebbleConfig
import io.rebble.libpebblecommon.LibPebbleConfigFlow
import io.rebble.libpebblecommon.connection.*
import io.rebble.libpebblecommon.connection.bt.ble.ppog.*
import io.rebble.libpebblecommon.connection.bt.ble.transport.*
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.flowOf
import io.rebble.libpebblecommon.metadata.WatchHardwarePlatform
import kotlinx.coroutines.test.*
import org.mockito.Mockito.*
import kotlin.test.*

class PhoneConnectionTest {
    @Test fun bondedReversedWatchNeedsNoEncryptionBroadcast() = runTest { checkConnection(true, ReversePpogVersion.V2) }
    @Test fun forwardOnlyFirmwareNeedsNoEncryptionBroadcast() = runTest { checkConnection(true, null) }
    @Test fun reversedFailureUsesTheOrdinaryForwardFallback() = runTest { checkConnection(true, null, fallback = true) }
    @Test fun watchPairedClaimCannotReplaceThePhonesBond() = runTest { checkConnection(false, null) }
    @Test fun unavailableBondAnswerDoesNotAddAFailure() = runTest { checkConnection(null, ReversePpogVersion.V2) }
    @Test fun bluetoothRestartAndAppRestartCanRepeatTheSameConnection() = runTest {
        repeat(3) { checkConnection(true, ReversePpogVersion.V2) }
    }
    @Test fun transientUnbondedAnswerConnectsOnTheNextCheck() = runTest {
        checkConnection(true, ReversePpogVersion.V2, answers = listOf(false, true))
    }
    @Test fun unbondedAnswerIsCheckedTwiceMoreWithoutBlocking() = runTest {
        checkConnection(false, null, answers = listOf(false, false, false))
    }
    @Test fun pairAgainThenGatt147StillScansOnRetry() = runTest {
        val id = "AA:BB:CC:DD:EE:FF".asPebbleBleIdentifier()
        val type = Class.forName("io.rebble.libpebblecommon.connection.Watch")
        val watch = mock(type, CALLS_REAL_METHODS)
        val fields = mapOf("identifier" to id, "name" to "Watch", "scanResult" to mock(PebbleScanResult::class.java),
            "firmwareUpdateAvailable" to FirmwareUpdateCheckState(false, null),
            "lastFirmwareUpdateState" to io.rebble.libpebblecommon.connection.endpointmanager.FirmwareUpdater.FirmwareUpdateStatus.NotInProgress.Idle())
        fields.forEach { (name, value) -> type.getDeclaredField(name).apply { isAccessible = true }.set(watch, value) }
        val manager = mock(WatchManager::class.java, CALLS_REAL_METHODS)
        val watches = MutableStateFlow(mapOf(id as PebbleIdentifier to watch))
        WatchManager::class.java.getDeclaredField("allWatches").apply { isAccessible = true }.set(manager, watches)
        val update = WatchManager::class.java.getDeclaredMethod("updateFailureReason", type, ConnectionFailureReason::class.java).apply { isAccessible = true }
        val failure = type.getDeclaredField("connectionFailureInfo").apply { isAccessible = true }
        update.invoke(manager, watches.value[id], ConnectionFailureReason.PairAgain)
        update.invoke(manager, watches.value[id], ConnectionFailureReason.GattErrorUnknown147)
        val recorded = (failure.get(watches.value[id]) as ConnectionFailureInfo).reason
        assertEquals(ConnectionFailureReason.GattErrorUnknown147, recorded)
        assertEquals(true, type.getDeclaredField("pairingRequired").apply { isAccessible = true }.get(watches.value[id]))
        checkConnection(true, ReversePpogVersion.V2, lastError = recorded)
    }
    private suspend fun TestScope.checkConnection(bond: Boolean?, reversed: ReversePpogVersion?, fallback: Boolean = false,
        answers: List<Boolean?> = listOf(bond), lastError: ConnectionFailureReason? = null) {
        val id = "AA:BB:CC:DD:EE:FF".asPebbleBleIdentifier()
        var queries = 0
        val peer = mock(ConnectedGattClient::class.java) { invocation ->
            if (invocation.method.name == "phoneBondForSession") answers[minOf(queries++, answers.lastIndex)] else RETURNS_DEFAULTS.answer(invocation)
        }
        `when`(peer.isBonded()).thenReturn(bond != false)
        `when`(peer.discoverServices()).thenReturn(true)
        `when`(peer.services).thenReturn(if (reversed != null || fallback)
            listOf(GattService(LEConstants.UUIDs.PPOGATT_WATCH_SERVER_V2_SERVICE, emptyList())) else emptyList())
        val gatt = mock(GattConnector::class.java)
        `when`(gatt.connect()).thenReturn(GattConnectionResult.Success(peer))
        `when`(gatt.disconnected).thenReturn(CompletableDeferred())
        val ppog = mock(PPoG::class.java)
        val sender = mock(PpogPacketSenderProxy::class.java)
        if (fallback) doThrow(IllegalStateException("stale services")).`when`(sender).configureReversed(peer, PpogClientConfig(LEConstants.UUIDs.PPOGATT_WATCH_SERVER_V2_SERVICE, LEConstants.UUIDs.PPOGATT_WATCH_SERVER_V2_DATA, LEConstants.UUIDs.PPOGATT_WATCH_SERVER_V2_DATA_WR, ReversePpogVersion.V2))
        val mtu = mock(Mtu::class.java)
        `when`(mtu.mtu).thenReturn(MutableStateFlow(339))
        `when`(mtu.update(peer, LEConstants.TARGET_MTU)).thenReturn(PebbleConnectionResult.Success(null))
        val connectivity = mock(ConnectivityWatcher::class.java)
        `when`(connectivity.subscribe(peer)).thenReturn(true)
        `when`(connectivity.status).thenReturn(MutableStateFlow(ConnectivityStatus(byteArrayOf(7, 0, 0, 0))))
        val stream = PPoGStream()
        val server = mock(GattServerManager::class.java) { invocation ->
            if (invocation.method.name == "registerDevice") true else RETURNS_DEFAULTS.answer(invocation)
        }
        val params = mock(ConnectionParams::class.java)
        `when`(params.subscribeAndConfigure(peer)).thenReturn(true)
        val pairing = mock(PebblePairing::class.java)
        val radio = mock(BleScanner::class.java)
        val advertisement = mock(BleScanResult::class.java)
        `when`(advertisement.identifier).thenReturn(id)
        `when`(radio.scan()).thenReturn(flowOf(advertisement))
        val scanner = PreConnectScanner(radio, id)
        val properties = KnownWatchProperties("Watch", null, "1", "serial", null,
            WatchHardwarePlatform.PEBBLE_SNOWY_DVT, null, emptySet())
        val ble = PebbleBle(id, ConnectionCoroutineScope(backgroundScope.coroutineContext), gatt, ppog, sender,
            stream, params, mtu, connectivity, pairing, server,
            mock(BatteryWatcher::class.java), scanner, LibPebbleConfigFlow(MutableStateFlow(LibPebbleConfig())))
        val started = testScheduler.currentTime
        val result = ble.connect(properties, lastError)
        val expectedQueries = if (bond == false) 3 else answers.size
        assertEquals(expectedQueries, queries)
        assertEquals(started + (expectedQueries - 1) * 1000L, testScheduler.currentTime)
        if (lastError == ConnectionFailureReason.GattErrorUnknown147) verify(radio).scan()
        if (bond == false) {
            assertEquals("PairAgain", (result as PebbleConnectionResult.Failed).reason.name)
            verify(ppog, never()).run(anyBoolean())
        } else {
            assertEquals(reversed, (result as PebbleConnectionResult.Success).reversePpogVersion)
            assertEquals(reversed != null, mockingDetails(ppog).invocations.single { it.method.name == "run" }.arguments.first())
        }
        ble.disconnect()
        verify(ppog).close()
        verify(gatt).disconnect()
        verify(server).unregisterDevice(id)
    }
}
