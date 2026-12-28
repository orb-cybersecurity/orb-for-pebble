package coredevices.coreapp.util

import co.touchlab.kermit.LogWriter
import co.touchlab.kermit.Severity

internal fun safeReleaseMessage(message: String): String =
    if (message in releaseLogMessages) message else "Application diagnostic"

internal class SafeReleaseLogWriter(private val writer: LogWriter) : LogWriter() {
    override fun log(severity: Severity, message: String, tag: String, throwable: Throwable?) {
        if (severity >= Severity.Warn) writer.log(severity, safeReleaseMessage(message), "Orb", null)
    }
}
