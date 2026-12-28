package io.rebble.libpebblecommon.connection.bt

import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.content.Intent
import io.rebble.libpebblecommon.connection.*
import io.rebble.libpebblecommon.di.ConnectionCoroutineScope
import kotlinx.coroutines.test.*
import kotlinx.coroutines.launch
import org.mockito.Mockito.*
import kotlin.test.*

class PhoneBondTest {
    private val address = "AA:BB:CC:DD:EE:FF"

    @Test fun registrationRecognizesABondRestoredBetweenAttempts() = runTest {
        val adapter = mock(BluetoothAdapter::class.java)
        val device = mock(BluetoothDevice::class.java)
        val context = mock(android.content.Context::class.java)
        mockConstruction(android.content.IntentFilter::class.java).use {
            mockStatic(BluetoothAdapter::class.java).use { platform ->
                platform.`when`<BluetoothAdapter> { BluetoothAdapter.getDefaultAdapter() }.thenReturn(adapter)
                `when`(adapter.isEnabled).thenReturn(true)
                `when`(adapter.getRemoteDevice(address)).thenReturn(device)
                `when`(adapter.bondedDevices).thenReturn(emptySet())
                `when`(device.bondState).thenReturn(BluetoothDevice.BOND_BONDED, BluetoothDevice.BOND_NONE)
                    .thenThrow(SecurityException())
                for (expected in listOf(1, 0, 0)) {
                    var restorations = 0
                    val job = backgroundScope.launch(start = kotlinx.coroutines.CoroutineStart.UNDISPATCHED) {
                        watchPairingFailures(address.asPebbleBleIdentifier(), AppContext(context),
                            bondRestored = { restorations++ }) { fail("Registration must not disconnect") }
                    }
                    try {
                        assertEquals(expected, restorations)
                    } finally {
                        job.cancel()
                        runCurrent()
                        assertTrue(job.isCompleted)
                    }
                }
                verify(device, times(3)).bondState
                verify(context, times(3)).unregisterReceiver(any())
            }
        }
    }

    @Test fun phoneBondAndCoreFallbackBothAllowExistingPairings() {
        val adapter = mock(BluetoothAdapter::class.java)
        val device = mock(BluetoothDevice::class.java)
        mockStatic(BluetoothAdapter::class.java).use { platform ->
            platform.`when`<BluetoothAdapter> { BluetoothAdapter.getDefaultAdapter() }.thenReturn(adapter)
            `when`(adapter.isEnabled).thenReturn(true)
            `when`(adapter.getRemoteDevice(address)).thenReturn(device)
            `when`(device.address).thenReturn(address)
            `when`(device.bondState).thenReturn(BluetoothDevice.BOND_BONDED)
            assertEquals(true, phoneHasBond(address.asPebbleBleIdentifier()))
            `when`(device.bondState).thenReturn(BluetoothDevice.BOND_NONE)
            `when`(adapter.bondedDevices).thenReturn(setOf(device))
            assertTrue(isBonded(address.asPebbleBleIdentifier()))
            assertTrue(isBondedClassic(address.asPebbleBtClassicIdentifier()))
            assertEquals(true, phoneHasBond(address.asPebbleBleIdentifier()))
            `when`(adapter.bondedDevices).thenReturn(emptySet())
            assertEquals(false, phoneHasBond(address.asPebbleBleIdentifier()))
            `when`(device.bondState).thenThrow(SecurityException())
            assertNull(phoneHasBond(address.asPebbleBleIdentifier()))
            `when`(adapter.isEnabled).thenReturn(false)
            assertNull(phoneHasBond(address.asPebbleBleIdentifier()))
        }
    }

    private fun event(action: String, bond: Int? = null, status: Int? = null, enabled: Boolean? = null,
                      target: String = address, previous: Int = BluetoothDevice.BOND_BONDED,
                      transport: Int? = null): Intent {
        val intent = mock(Intent::class.java)
        val device = mock(BluetoothDevice::class.java)
        `when`(device.address).thenReturn(target)
        `when`(intent.getParcelableExtra<BluetoothDevice>(BluetoothDevice.EXTRA_DEVICE)).thenReturn(device)
        `when`(intent.action).thenReturn(action)
        `when`(intent.hasExtra(BluetoothDevice.EXTRA_TRANSPORT)).thenReturn(transport != null)
        `when`(intent.getIntExtra(BluetoothDevice.EXTRA_TRANSPORT, BluetoothDevice.TRANSPORT_AUTO)).thenReturn(transport ?: BluetoothDevice.TRANSPORT_AUTO)
        `when`(intent.getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, -1)).thenReturn(bond ?: -1)
        `when`(intent.getIntExtra(BluetoothDevice.EXTRA_PREVIOUS_BOND_STATE, -1)).thenReturn(previous)
        `when`(intent.hasExtra(BluetoothDevice.EXTRA_ENCRYPTION_STATUS)).thenReturn(status != null)
        `when`(intent.getIntExtra(BluetoothDevice.EXTRA_ENCRYPTION_STATUS, 0)).thenReturn(status ?: 0)
        `when`(intent.hasExtra(BluetoothDevice.EXTRA_ENCRYPTION_ENABLED)).thenReturn(enabled != null)
        `when`(intent.getBooleanExtra(BluetoothDevice.EXTRA_ENCRYPTION_ENABLED, true)).thenReturn(enabled ?: true)
        return intent
    }

    @Test fun pairingEventsIgnoreTheOtherTransportInBothDirections() = runTest {
        // The stub library has no working IntentFilter; Android 16 adds two more actions to it.
        mockConstruction(android.content.IntentFilter::class.java).use { for (api in listOf(32, 33, 36)) withApi(api) {
            for ((identifier, active, other) in listOf(
                Triple(address.asPebbleBleIdentifier(), BluetoothDevice.TRANSPORT_LE, BluetoothDevice.TRANSPORT_BREDR),
                Triple(address.asPebbleBtClassicIdentifier(), BluetoothDevice.TRANSPORT_BREDR, BluetoothDevice.TRANSPORT_LE),
            )) {
                val context = mock(android.content.Context::class.java)
                var receiver: android.content.BroadcastReceiver? = null
                doAnswer { call -> receiver = call.getArgument(0); null }.`when`(context)
                    .registerReceiver(any(android.content.BroadcastReceiver::class.java), any(android.content.IntentFilter::class.java))
                doAnswer { call -> receiver = call.getArgument(0); null }.`when`(context)
                    .registerReceiver(any(android.content.BroadcastReceiver::class.java), any(android.content.IntentFilter::class.java), anyInt())
                var disconnects = 0
                val job = backgroundScope.launch(start = kotlinx.coroutines.CoroutineStart.UNDISPATCHED) {
                    watchPairingFailures(identifier, AppContext(context)) { disconnects++ }
                }
                fun failure(transport: Int? = null) = event(
                    if (api >= 36) BluetoothDevice.ACTION_ENCRYPTION_CHANGE else BluetoothDevice.ACTION_BOND_STATE_CHANGED,
                    bond = BluetoothDevice.BOND_NONE, enabled = false, transport = transport)
                try {
                    var expected = if (api >= 33) 0 else 1
                    assertNotNull(receiver).onReceive(context, failure(other))
                    assertEquals(expected, disconnects, "Transport filtering for $identifier on API $api")
                    receiver!!.onReceive(context, failure(active))
                    assertEquals(++expected, disconnects)
                    receiver!!.onReceive(context, failure())
                    assertEquals(++expected, disconnects, "Unspecified transport keeps the ordinary behavior")
                    receiver!!.onReceive(context, failure(BluetoothDevice.TRANSPORT_AUTO))
                    assertEquals(++expected, disconnects, "Automatic transport keeps the ordinary behavior")
                } finally { job.cancel(); job.join() }
                verify(context).unregisterReceiver(receiver)
            }
        } }
    }

    private suspend fun withApi(api: Int, block: suspend () -> Unit) {
        val unsafe = sun.misc.Unsafe::class.java.getDeclaredField("theUnsafe").apply { isAccessible = true }.get(null) as sun.misc.Unsafe
        val field = android.os.Build.VERSION::class.java.getDeclaredField("SDK_INT")
        val base = unsafe.staticFieldBase(field)
        val offset = unsafe.staticFieldOffset(field)
        val previous = unsafe.getInt(base, offset)
        unsafe.putInt(base, offset, api)
        try { block() } finally { unsafe.putInt(base, offset, previous) }
    }
    @Test fun onlyPositiveFailuresForThisDeviceDisconnect() {
        val rows = listOf(
            event(BluetoothDevice.ACTION_KEY_MISSING) to true,
            event(BluetoothDevice.ACTION_KEY_MISSING, target = "other") to false,
            event(BluetoothDevice.ACTION_ENCRYPTION_CHANGE, status = 1) to true,
            event(BluetoothDevice.ACTION_ENCRYPTION_CHANGE, enabled = false) to true,
            event(BluetoothDevice.ACTION_ENCRYPTION_CHANGE, status = 0, enabled = true) to false,
            event(BluetoothDevice.ACTION_ENCRYPTION_CHANGE) to false,
            event(BluetoothDevice.ACTION_BOND_STATE_CHANGED, bond = BluetoothDevice.BOND_NONE) to true,
            event(BluetoothDevice.ACTION_BOND_STATE_CHANGED, bond = BluetoothDevice.BOND_NONE,
                previous = BluetoothDevice.BOND_BONDING) to false,
            event(BluetoothDevice.ACTION_BOND_STATE_CHANGED, bond = BluetoothDevice.BOND_BONDING) to false,
            event(BluetoothDevice.ACTION_BOND_STATE_CHANGED, bond = BluetoothDevice.BOND_BONDED) to false,
            event(BluetoothDevice.ACTION_ACL_DISCONNECTED) to false,
            event(BluetoothAdapter.ACTION_STATE_CHANGED) to false,
        )
        for ((intent, failure) in rows) assertEquals(failure, intent.isPairingFailure(address, 36))
        assertFalse(event(BluetoothDevice.ACTION_KEY_MISSING).isPairingFailure(address, 35))
        assertFalse(event(BluetoothDevice.ACTION_ENCRYPTION_CHANGE, enabled = false).isPairingFailure(address, 35))
        assertTrue(event(BluetoothDevice.ACTION_BOND_STATE_CHANGED, bond = BluetoothDevice.BOND_NONE).isPairingFailure(address, 26))
    }

    @Test fun receiverRequestsDisconnectWithoutCancellingAndUnregistersAtCleanup() = runTest {
        val context = mock(android.content.Context::class.java)
        var receiver: android.content.BroadcastReceiver? = null
        doAnswer { call -> receiver = call.getArgument(0); null }.`when`(context)
            .registerReceiver(any(android.content.BroadcastReceiver::class.java), any(android.content.IntentFilter::class.java))
        var disconnects = 0
        val job = backgroundScope.launch(start = kotlinx.coroutines.CoroutineStart.UNDISPATCHED) {
            watchPairingFailures(address.asPebbleBleIdentifier(), AppContext(context)) { disconnects++ }
        }
        assertNotNull(receiver).onReceive(context, event(BluetoothDevice.ACTION_BOND_STATE_CHANGED, bond = BluetoothDevice.BOND_NONE))
        assertEquals(1, disconnects)
        assertTrue(job.isActive)
        job.cancel()
        job.join()
        verify(context).unregisterReceiver(receiver)
    }

    @Test fun ordinaryDisconnectCallsTransportWhileItsScopeIsAlive() = runTest {
        val scope = ConnectionCoroutineScope(backgroundScope.coroutineContext)
        val transport = mock(TransportConnector::class.java)
        val connector = mock(RealPebbleConnector::class.java, CALLS_REAL_METHODS)
        for ((field, value) in listOf("scope" to scope, "transportConnector" to transport)) {
            RealPebbleConnector::class.java.getDeclaredField(field).apply { isAccessible = true }.set(connector, value)
        }
        connector.disconnect()
        runCurrent()
        verify(transport).disconnect()
        assertTrue(scope.coroutineContext[kotlinx.coroutines.Job]!!.isActive)
    }
}
