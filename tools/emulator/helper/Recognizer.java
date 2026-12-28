package orb.test;

import android.content.Intent;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import android.speech.RecognitionService;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Collections;

/** Keeps the audio that Orb hands over in a file and answers with the number of samples. */
public class Recognizer extends RecognitionService {
    @Override
    protected void onStartListening(Intent intent, Callback callback) {
        ParcelFileDescriptor audio = intent.getParcelableExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, ParcelFileDescriptor.class);
        new Thread(() -> {
            try {
                if (audio == null) {
                    callback.error(SpeechRecognizer.ERROR_AUDIO);
                    return;
                }
                long bytes = 0;
                try (InputStream in = new ParcelFileDescriptor.AutoCloseInputStream(audio);
                     FileOutputStream out = new FileOutputStream(new File(getFilesDir(), "heard.pcm"))) {
                    byte[] buffer = new byte[8192];
                    for (int n; (n = in.read(buffer)) > 0; bytes += n) out.write(buffer, 0, n);
                }
                Bundle results = new Bundle();
                results.putStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION,
                        new ArrayList<>(Collections.singletonList("heard " + bytes / 2 + " samples")));
                Log.i("OrbHelper", "heard " + bytes + " bytes");
                callback.results(results);
            } catch (Exception e) {
                Log.e("OrbHelper", "not heard", e);
            }
        }).start();
    }

    @Override
    protected void onCancel(Callback callback) {}

    @Override
    protected void onStopListening(Callback callback) {}
}
