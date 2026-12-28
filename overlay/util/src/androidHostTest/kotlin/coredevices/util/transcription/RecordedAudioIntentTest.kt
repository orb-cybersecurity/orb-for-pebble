package coredevices.util.transcription

import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * What a recognizer needs to take a recording instead of the microphone. Transcribro refuses audio
 * that isn't 16-bit mono at 16 kHz, which is what the watch sends.
 */
class RecordedAudioIntentTest {
    private val source =
        File("src/androidMain/kotlin/coredevices/util/transcription/PlatformSpeechRecognizer.android.kt").readText()
    private val intent = source.substringAfter("private fun recognitionIntent(").substringBefore("\n    }\n")

    @Test fun theRecordingAndItsFormatAreNamed() {
        for (extra in listOf(
            "EXTRA_AUDIO_SOURCE, audio",
            "EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1",
            "EXTRA_AUDIO_SOURCE_ENCODING, AudioFormat.ENCODING_PCM_16BIT",
            "EXTRA_AUDIO_SOURCE_SAMPLING_RATE, sampleRate",
        )) assertTrue("putExtra(RecognizerIntent.$extra)" in intent, extra)
    }

    // Transcribro reads the length with getLongExtra, which ignores an Int.
    @Test fun aPauseDoesNotEndTheRecording() =
        assertTrue("putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 10_000L)" in intent)

    @Test fun theRecognizerSeesTheEndOfTheRecording() =
        assertTrue("ParcelFileDescriptor.AutoCloseOutputStream(writeEnd).use { it.write(pcm) }" in source)
}
