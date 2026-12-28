package io.rebble.libpebblecommon.connection.bt

import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.connection.PebbleIdentifier
import kotlinx.coroutines.delay

internal expect fun phoneHasBond(identifier: PebbleIdentifier): Boolean?

internal suspend fun confirmPhoneBond(query: suspend () -> Boolean?): Boolean? {
    repeat(2) {
        val answer = query()
        if (answer != false) return answer
        delay(1000)
    }
    return query()
}

internal expect suspend fun watchPairingFailures(identifier: PebbleIdentifier, context: AppContext,
    bondRestored: () -> Unit = {}, disconnect: () -> Unit)
