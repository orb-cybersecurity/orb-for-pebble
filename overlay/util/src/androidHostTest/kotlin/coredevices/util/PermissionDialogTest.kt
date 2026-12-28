package coredevices.util

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/** The times are the ones Android 16 needed on an emulator. */
class PermissionDialogTest {
    private val sms = "android.permission.SEND_SMS"

    private var hints = 0

    private fun answer(granted: Boolean, before: Boolean, after: Boolean, took: Int) =
        Permission.SendSms.resultFor(mapOf(sms to granted)) { after }.unlessDialogWasShown(before, took.milliseconds) { hints++ }

    @Test fun closingTheFirstDialogWithoutAnAnswerIsNoRefusalForGood() {
        assertEquals(PermissionResult.Rejected, answer(granted = false, before = false, after = false, took = 2033))
        assertEquals(1, hints)
    }

    @Test fun aSlowRefusalWithoutADialogIsNotSilent() {
        assertEquals(PermissionResult.Rejected, answer(granted = false, before = false, after = false, took = 500))
        assertEquals(1, hints)
    }

    @Test fun neitherOfTwoRefusalsOpensTheSettings() {
        assertEquals(PermissionResult.Rejected, answer(granted = false, before = false, after = true, took = 3987))
        assertEquals(PermissionResult.Rejected, answer(granted = false, before = true, after = false, took = 3991))
        assertEquals(PermissionResult.Rejected, answer(granted = false, before = true, after = false, took = 100))
        assertEquals(0, hints)
    }

    @Test fun aTapWithoutADialogDoes() {
        // With Android's permission app running, and right after its process was gone.
        for (took in listOf(17, 66, 338)) {
            assertEquals(PermissionResult.RejectedForever, answer(granted = false, before = false, after = false, took = took))
        }
        assertEquals(0, hints)
    }

    @Test fun otherResultsStay() {
        for (result in PermissionResult.entries - PermissionResult.RejectedForever) {
            assertEquals(result, result.unlessDialogWasShown(true, 5.seconds) { hints++ })
            assertEquals(result, result.unlessDialogWasShown(false, 5.seconds) { hints++ })
        }
        assertEquals(0, hints)
    }

    @Test fun everyRuntimePermissionRequestUsesTheRule() {
        val requester = File("src/androidMain/kotlin/coredevices/util/AndroidPermissionRequester.kt").readText()
        val request = requester.substringAfter("private suspend fun requestAndroidRuntimePermissions(").substringBefore("\n    }\n")
        // Asked before the launch, because the dialog changes the answer.
        assertTrue(request.indexOf("val refusedBefore = ") in 0 until request.indexOf("launcher.launch("))
        assertTrue("}.unlessDialogWasShown(refusedBefore, asked.elapsedNow()) { hintAtAndroidSettings(activity) }" in request)
        assertEquals(1, request.split("resultFor(").size - 1)
    }
}
