package orb.test;

import android.app.BroadcastOptions;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.zip.GZIPOutputStream;

/** Sends weather to Orb the way a weather app does. adb cannot send a byte array in a broadcast. */
public class SendWeather extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent order) {
        try {
            byte[] data = Files.readAllBytes(new File(context.getFilesDir(), "weather").toPath());
            String form = order.getStringExtra("form");
            Intent weather = new Intent("nodomain.freeyourgadget.gadgetbridge.ACTION_GENERIC_WEATHER");
            weather.setPackage("com.orbcybersecurity.orb");
            if (form.contains("json")) weather.putExtra("WeatherJson", new String(data, StandardCharsets.UTF_8));
            if (form.contains("gzip")) weather.putExtra("WeatherGz", gzip(data));
            if (form.contains("raw")) weather.putExtra("WeatherGz", data);
            BroadcastOptions options = BroadcastOptions.makeBasic();
            options.setShareIdentityEnabled(order.getBooleanExtra("named", false));
            for (int i = order.getIntExtra("times", 1); i > 0; i--) {
                context.sendBroadcast(weather, null, options.toBundle());
            }
            Log.i("OrbHelper", "sent " + order.getStringExtra("id") + " as " + context.getPackageName());
        } catch (Exception e) {
            Log.e("OrbHelper", "not sent", e);
        }
    }

    private static byte[] gzip(byte[] data) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (GZIPOutputStream gzip = new GZIPOutputStream(out)) {
            gzip.write(data);
        }
        return out.toByteArray();
    }
}
