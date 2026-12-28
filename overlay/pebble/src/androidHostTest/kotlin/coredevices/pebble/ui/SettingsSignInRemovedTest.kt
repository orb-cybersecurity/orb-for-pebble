package coredevices.pebble.ui

import coredevices.pebble.config.ConfigPageBridge
import coredevices.pebble.services.PEBBLE_FEED_URL
import coredevices.pebble.services.STOCKS_LISTING
import coredevices.pebble.services.StoreApplication
import coredevices.pebble.services.toLockerEntry
import io.rebble.libpebblecommon.locker.AppCapability
import io.rebble.libpebblecommon.locker.AppProperties
import io.rebble.libpebblecommon.locker.AppType
import io.rebble.libpebblecommon.locker.LockerWrapper
import kotlinx.serialization.json.Json
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.uuid.Uuid

class SettingsSignInRemovedTest {
    private val json = Json { ignoreUnknownKeys = true }

    private fun maySignIn(app: LockerWrapper): Boolean {
        val method = try {
            Class.forName("coredevices.pebble.ui.LockerUtilKt")
                .getDeclaredMethod("mayUseWebSignIn", LockerWrapper::class.java, java.lang.Boolean.TYPE)
        } catch (_: NoSuchMethodException) {
            return false
        }
        return method.invoke(null, app, false) as Boolean
    }

    private fun app(entry: io.rebble.libpebblecommon.web.LockerEntry, type: AppType) = LockerWrapper.NormalApp(
        properties = AppProperties(
            id = Uuid.parse(entry.uuid), type = type, title = entry.title, developerName = "Example",
            developerId = null, platforms = emptyList(), version = entry.version ?: "", hearts = null, category = null,
            iosCompanion = null, androidCompanion = null, order = 0, sourceLink = null, storeId = null,
            capabilities = AppCapability.fromString(entry.capabilities), pbwUrl = entry.pbw?.file,
        ),
        sideloaded = false, configurable = true, sync = false, hasPlugin = type == AppType.Plugin,
    )

    @Test
    fun aFeedCannotEnableSignInByNamingAStoreDownload() {
        val file = "$PEBBLE_FEED_URL/assets/pbw/0123456789abcdef01234567/1.0/example.pbw"
        val listing = STOCKS_LISTING
            .replace("\"capabilities\":[]", "\"capabilities\":[\"web_sign_in\",\"configurable\"]")
            .replace("https://store/stocks.pbw", file)
            .replace("\"type\":\"plugin\"", "\"type\":\"watchapp\"")
        val entry = json.decodeFromString(StoreApplication.serializer(), listing)
            .toLockerEntry(sourceUrl = "https://feed.example/api", timelineToken = null)!!
        assertEquals(file, entry.pbw?.file)
        assertEquals(listOf("web_sign_in", "configurable"), entry.capabilities)
        assertFalse(maySignIn(app(entry, AppType.Watchapp)))
    }

    @Test
    fun aFeedCannotEnableSignInForItsSettingsPage() {
        val listing = STOCKS_LISTING
            .replace("\"capabilities\":[]", "\"capabilities\":[\"web_sign_in\"]")
            .replace("https://store/stocks.pbw", "$PEBBLE_FEED_URL/assets/pbw/absent.pbw")
            .replace("\"title\":\"Stocks\",", "\"config_page\":\"https://feed.example/page\",\"title\":\"Stocks\",")
        val entry = json.decodeFromString(StoreApplication.serializer(), listing)
            .toLockerEntry(sourceUrl = "https://feed.example/api", timelineToken = null)!!
        assertEquals("https://feed.example/page", entry.configPage)
        assertFalse(maySignIn(app(entry, AppType.Plugin)))
    }

    @OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)
    @Test
    fun everySignInRequestGetsThePlainMessageAndNotifiesTheScreen() = runTest {
        val replies = mutableListOf<String>()
        var notices = 0
        val bridge = ConfigPageBridge(this)
        bridge.attach { replies += it }
        bridge.unsupportedSignIn = { notices++ }
        for (message in listOf("null", "{}", """{"url":"https://account.example/login","cookies":["session"],"domain":"account.example"}""")) {
            replies.clear()
            bridge.onCall("""{"id":1,"method":"webSignIn","message":$message}""")
            runCurrent()
            assertEquals(1, replies.size)
            assertTrue("Orb does not support sign-in to other sites." in replies.single())
            assertFalse("cookies" in replies.single())
        }
        assertEquals(3, notices)
    }

    @Test
    fun theSettingsScreenShowsTheUnsupportedMessage() {
        val source = File("src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt").readText()
        assertTrue("bridge.unsupportedSignIn = { showSignInNotice = true }" in source)
        assertTrue("if (showSignInNotice)" in source)
        assertTrue("Text(coredevices.pebble.config.UNSUPPORTED_SIGN_IN_MESSAGE)" in source)
    }
}
