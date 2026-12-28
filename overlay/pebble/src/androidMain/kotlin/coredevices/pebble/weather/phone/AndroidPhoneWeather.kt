package coredevices.pebble.weather.phone

import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import java.io.File
import java.io.IOException
import java.security.MessageDigest

class AndroidPhoneWeather(private val context: Context) : PhoneWeatherPlatform {
    override val supported: Boolean = Build.VERSION.SDK_INT >= PHONE_WEATHER_ANDROID_VERSION

    override fun setReceiverEnabled(enabled: Boolean) {
        val receiver = ComponentName(context, PhoneWeatherReceiver::class.java)
        val state = if (enabled && supported) {
            PackageManager.COMPONENT_ENABLED_STATE_ENABLED
        } else {
            PackageManager.COMPONENT_ENABLED_STATE_DISABLED
        }
        if (context.packageManager.getComponentEnabledSetting(receiver) == state) return
        context.packageManager.setComponentEnabledSetting(receiver, state, PackageManager.DONT_KILL_APP)
    }

    override fun isInstalled(packageName: String): Boolean = try {
        context.packageManager.getPackageInfo(packageName, 0) != null
    } catch (_: PackageManager.NameNotFoundException) {
        false
    }

    override fun certificateOf(packageName: String): String? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return null
        return try {
            context.packageManager.getPackageInfo(packageName, PackageManager.GET_SIGNING_CERTIFICATES)
                .signingInfo?.apkContentsSigners?.singleOrNull()?.toByteArray()
                ?.let { MessageDigest.getInstance("SHA-256").digest(it).toHexString() }
        } catch (_: PackageManager.NameNotFoundException) {
            null
        }
    }

    override fun isSignedBy(packageName: String, certificate: String): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return false
        return try {
            context.packageManager.hasSigningCertificate(packageName, certificate.hexToByteArray(), PackageManager.CERT_INPUT_SHA256)
        } catch (_: IllegalArgumentException) {
            false
        }
    }

    override fun gunzip(data: ByteArray, limit: Int): ByteArray? = boundedGunzip(data, limit)

    // Android puts nothing from here into a backup, whatever the backup rules say.
    private fun file(name: String) = File(context.noBackupFilesDir, name)

    override fun readFile(name: String): String? = file(name).takeIf { it.isFile }?.readText()

    override fun writeFile(name: String, text: String) {
        val new = file("$name.new")
        new.writeText(text)
        if (!new.renameTo(file(name))) throw IOException("rename failed")
    }

    override fun deleteFile(name: String) {
        file("$name.new").delete()
        file(name).delete()
    }
}
