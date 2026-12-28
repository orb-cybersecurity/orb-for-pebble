package coredevices.util

import android.content.Context
import android.widget.Toast
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds

/**
 * A denial without a dialog comes back in well under half a second. That is too short for a person
 * to see a dialog and answer it.
 */
private val SHORTEST_ANSWER = 500.milliseconds

/**
 * Android doesn't tell whether it showed its dialog. After a denial without a rationale, it did not
 * show one if the user has refused for good earlier. It did if this was the second refusal
 * ([refusedBefore]: there was a rationale until now) or if the user closed the dialog without an
 * answer, which takes a while. Only without a dialog is there something left to do in Android's settings.
 *
 * A phone that is slow to refuse looks the same as a closed dialog. [unsure] is called for both, to
 * tell the user what to do if nothing appeared.
 */
internal fun PermissionResult.unlessDialogWasShown(refusedBefore: Boolean, took: Duration, unsure: () -> Unit): PermissionResult =
    when {
        this != PermissionResult.RejectedForever -> this
        refusedBefore -> PermissionResult.Rejected
        took >= SHORTEST_ANSWER -> PermissionResult.Rejected.also { unsure() }
        else -> this
    }

internal fun hintAtAndroidSettings(context: Context) = Toast.makeText(
    context, "Not allowed. If Android didn't ask, allow it in Android's settings for Orb.", Toast.LENGTH_LONG,
).show()
