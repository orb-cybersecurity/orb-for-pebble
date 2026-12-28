package io.rebble.libpebblecommon.connection.bt

import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.PebbleIdentifier
import io.rebble.libpebblecommon.connection.PebbleBleIdentifier
import io.rebble.libpebblecommon.connection.PebbleBtClassicIdentifier
import kotlinx.coroutines.awaitCancellation

@Suppress("DEPRECATION", "MissingPermission")
internal actual fun phoneHasBond(identifier: PebbleIdentifier): Boolean? = try {
    val adapter = BluetoothAdapter.getDefaultAdapter()
    if (adapter == null || !adapter.isEnabled) null else {
        val device = adapter.getRemoteDevice(identifier.asString)
        device.bondState == BluetoothDevice.BOND_BONDED ||
            adapter.bondedDevices.any { it.address == device.address }
    }
} catch (_: Exception) { null }

@Suppress("DEPRECATION", "MissingPermission")
private fun Intent.matchesConnection(address: String, api: Int, transport: Int): Boolean {
    val device = getParcelableExtra<BluetoothDevice>(BluetoothDevice.EXTRA_DEVICE) ?: return false
    if (device.address != address) return false
    if (api >= 33 && transport != BluetoothDevice.TRANSPORT_AUTO) {
        val reported = getIntExtra(BluetoothDevice.EXTRA_TRANSPORT, BluetoothDevice.TRANSPORT_AUTO)
        if (reported != BluetoothDevice.TRANSPORT_AUTO && reported != transport) return false
    }
    return true
}

internal fun Intent.isPairingFailure(address: String, api: Int, transport: Int = BluetoothDevice.TRANSPORT_AUTO): Boolean {
    if (!matchesConnection(address, api, transport)) return false
    return when (action) {
        BluetoothDevice.ACTION_BOND_STATE_CHANGED ->
            // A pairing attempt that failed also ends in BOND_NONE. The pairing procedure deals with that one.
            getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, -1) == BluetoothDevice.BOND_NONE &&
                getIntExtra(BluetoothDevice.EXTRA_PREVIOUS_BOND_STATE, -1) != BluetoothDevice.BOND_BONDING
        BluetoothDevice.ACTION_KEY_MISSING -> api >= 36
        BluetoothDevice.ACTION_ENCRYPTION_CHANGE -> api >= 36 && (
            (hasExtra(BluetoothDevice.EXTRA_ENCRYPTION_STATUS) && getIntExtra(BluetoothDevice.EXTRA_ENCRYPTION_STATUS, 0) != 0) ||
            (hasExtra(BluetoothDevice.EXTRA_ENCRYPTION_ENABLED) && !getBooleanExtra(BluetoothDevice.EXTRA_ENCRYPTION_ENABLED, true)))
        else -> false
    }
}

internal actual suspend fun watchPairingFailures(identifier: PebbleIdentifier, context: AppContext,
    bondRestored: () -> Unit, disconnect: () -> Unit) {
    if (identifier !is PebbleBleIdentifier && identifier !is PebbleBtClassicIdentifier) return
    val transport = if (identifier is PebbleBleIdentifier) BluetoothDevice.TRANSPORT_LE else BluetoothDevice.TRANSPORT_BREDR
    val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent == null || !intent.matchesConnection(identifier.asString, Build.VERSION.SDK_INT, transport)) return
            if (intent.isPairingFailure(identifier.asString, Build.VERSION.SDK_INT, transport)) disconnect()
            if (intent.action == BluetoothDevice.ACTION_BOND_STATE_CHANGED &&
                intent.getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, -1) == BluetoothDevice.BOND_BONDED) bondRestored()
        }
    }
    val filter = IntentFilter(BluetoothDevice.ACTION_BOND_STATE_CHANGED).apply {
        if (Build.VERSION.SDK_INT >= 36) {
            addAction(BluetoothDevice.ACTION_KEY_MISSING)
            addAction(BluetoothDevice.ACTION_ENCRYPTION_CHANGE)
        }
    }
    try {
        if (Build.VERSION.SDK_INT >= 33) context.context.registerReceiver(receiver, filter, Context.RECEIVER_EXPORTED)
        else context.context.registerReceiver(receiver, filter)
    } catch (_: Exception) { return }
    try {
        if (phoneHasBond(identifier) == true) bondRestored()
        awaitCancellation()
    } finally { runCatching { context.context.unregisterReceiver(receiver) } }
}
