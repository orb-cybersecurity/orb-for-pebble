package coredevices.pebble.weather.phone

/** What the phone does for weather from another app. */
interface PhoneWeatherPlatform {
    /** False where Orb cannot take weather from another app at all. */
    val supported: Boolean

    /** Whether other apps can find and reach the receiver. */
    fun setReceiverEnabled(enabled: Boolean)

    fun isInstalled(packageName: String): Boolean

    /** SHA-256 of the certificate that [packageName] is signed with now, in hex. */
    fun certificateOf(packageName: String): String?

    /** Whether [packageName] is installed and signed by [certificate], counting key rotation. */
    fun isSignedBy(packageName: String, certificate: String): Boolean

    /** Null when [data] is no gzip or unpacks to more than [limit] bytes. Reads no further than that. */
    fun gunzip(data: ByteArray, limit: Int): ByteArray?

    /** Small files that Android leaves out of the backup. */
    fun readFile(name: String): String?
    fun writeFile(name: String, text: String)
    fun deleteFile(name: String)
}

/** iOS has no such broadcast. */
object NoPhoneWeather : PhoneWeatherPlatform {
    override val supported = false
    override fun setReceiverEnabled(enabled: Boolean) {}
    override fun isInstalled(packageName: String) = false
    override fun certificateOf(packageName: String): String? = null
    override fun isSignedBy(packageName: String, certificate: String) = false
    override fun gunzip(data: ByteArray, limit: Int): ByteArray? = null
    override fun readFile(name: String): String? = null
    override fun writeFile(name: String, text: String) {}
    override fun deleteFile(name: String) {}
}
