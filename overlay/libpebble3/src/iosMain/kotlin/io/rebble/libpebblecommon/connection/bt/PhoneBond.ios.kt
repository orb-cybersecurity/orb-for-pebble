package io.rebble.libpebblecommon.connection.bt

import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.PebbleIdentifier

internal actual fun phoneHasBond(identifier: PebbleIdentifier): Boolean? = null
internal actual suspend fun watchPairingFailures(identifier: PebbleIdentifier, context: AppContext,
    bondRestored: () -> Unit, disconnect: () -> Unit) {}
