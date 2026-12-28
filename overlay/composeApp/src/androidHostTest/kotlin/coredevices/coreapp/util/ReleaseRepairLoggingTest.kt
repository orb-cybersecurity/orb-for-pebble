package coredevices.coreapp.util

import android.content.Context
import co.touchlab.kermit.LogWriter
import co.touchlab.kermit.Logger
import co.touchlab.kermit.Severity
import java.io.File
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.koin.core.context.startKoin
import org.koin.core.context.stopKoin
import org.koin.dsl.module
import org.mockito.Mockito
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ReleaseRepairLoggingTest {
    @Test
    fun releaseLoggingStartsAtWarnings() {
        val source = File("src/commonMain/kotlin/coredevices/coreapp/util/logging.kt").readText()
        val init = source.substringAfter("fun initLogging() {").substringBefore("\n}")
        val minimum = init.indexOf("Logger.setMinSeverity(Severity.Warn)")
        val fileWriter = init.indexOf("Logger.addLogWriter(")
        assertTrue(minimum >= 0 && minimum < fileWriter, "Release logging must filter routine details before adding writers")
    }

    @Test
    fun theApplicationSetsTheThresholdBeforeStartingServices() {
        val source = File("src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt").readText()
        val startup = source.substringAfter("override fun onCreate() {").substringBefore("koinStarted = true")
        val minimum = startup.indexOf("Logger.setMinSeverity(Severity.Warn)")
        assertTrue(minimum >= 0 && minimum < startup.indexOf("startKoin {"))
    }

    @Test
    fun routineDetailsReachNeitherLogWritersNorTheLocalLogFile() = runBlocking {
        val directory = kotlin.io.path.createTempDirectory("orb-log-test-").toFile()
        val context = Mockito.mock(Context::class.java)
        Mockito.`when`(context.applicationContext).thenReturn(context)
        Mockito.`when`(context.cacheDir).thenReturn(directory)
        val previousWriters = Logger.config.logWriterList
        val previousMinimum = Logger.config.minSeverity
        val captured = mutableListOf<String>()
        var writer: FileLogWriter? = null
        startKoin { modules(module {
            single<Context> { context }
            single { FileLogWriter() }
        }) }
        try {
            Logger.setLogWriters(object : LogWriter() {
                override fun log(severity: Severity, message: String, tag: String, throwable: Throwable?) {
                    captured += message + tag + throwable?.stackTraceToString().orEmpty()
                }
            })
            Logger.setMinSeverity(Severity.Verbose)
            initLogging()
            val fileWriter = org.koin.mp.KoinPlatform.getKoin().get<FileLogWriter>()
            writer = fileWriter
            assertEquals(Severity.Warn, Logger.config.minSeverity)
            val log = File(directory, "logs/latest.log")
            withTimeout(5_000) { while (!log.isFile) delay(10) }
            Logger.v { "routine-verbose" }
            Logger.d { "routine-debug" }
            Logger.i { "routine-info" }
            fileWriter.log(Severity.Debug, "routine-direct-debug", "test", null)
            fileWriter.logBlockingAndFlush(Severity.Info, "routine-direct-info", "test", null)
            Logger.w(IllegalArgumentException("private-marker-exception")) { "private-marker-warning" }
            Logger.e { "private-marker-error" }
            fileWriter.logBlockingAndFlush(Severity.Warn, "private-marker-direct", "test", null)
            withTimeout(5_000) {
                while (true) {
                    fileWriter.logBlockingAndFlush(Severity.Warn, "flush", "test", null)
                    if (log.length() > 0) break
                    delay(10)
                }
            }
            assertFalse(captured.any { "private-marker" in it }, captured.toString())
            val text = log.readText()
            assertFalse("routine-" in text)
            assertFalse("private-marker" in text, text)
        } finally {
            writer?.close()
            stopKoin()
            Logger.setLogWriters(previousWriters)
            Logger.setMinSeverity(previousMinimum)
            directory.deleteRecursively()
        }
    }
}
