package coredevices.pebble.config

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ConfigStorageWiringTest {
    private val screen = File("src/androidMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.android.kt").readText()

    @Test fun configAndPkjsStorageNeverBlocksOnTheMainThread() {
        val runner = File("../libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJsRunner.kt").readText()
        for (source in listOf(screen, runner)) {
            assertFalse(Regex("runBlocking\\s*\\(Dispatchers\\.Main").containsMatchIn(source))
        }
    }

    @Test fun savedSettingsReachThePageOnlyThroughTheCheckedListener() {
        assertFalse("addJavascriptInterface" in screen)
        assertFalse("INSTALL_JS" in screen)
        val listener = screen.substringAfter("coredevices.pebble.config.CONFIG_STORAGE_NAMESPACE, origins)").substringBefore("\n    }")
        assertTrue("if (accepts(origin, main) && message.type == androidx.webkit.WebMessageCompat.TYPE_STRING)" in listener)
        assertTrue("message.data?.let(configStore::write)" in listener)
    }

    @Test fun everyAppHasAProfileOfItsOwnThatIsEmptyForEachVisit() {
        // WebView refuses a profile once anything else was done with the view.
        assertTrue("defaultWebViewFactory(params).apply {\n    val profile = coredevices.pebble.config.ConfigPageProfile.openFor(this, uuid)\n" in screen)
        assertTrue("coredevices.pebble.config.ConfigPageProfile.supported" in screen.substringAfter("actual val enforced =").substringBefore("\n}"))
        assertTrue("store.profile.destroy(webView)" in screen.substringAfter("actual fun closeConfigPageNetwork(").substringBefore("\n}"))
        val common = File("src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt").readText()
        assertTrue("onDispose = { closeConfigPageNetwork(it) }" in common)
        val profile = File("src/androidMain/kotlin/coredevices/pebble/config/ConfigPageProfile.kt").readText()
        assertTrue("val name = empty.remove(app) ?: (PREFIX + Uuid.random())" in profile)
        // Only once everything in it is gone, and only for the same app.
        assertTrue("WebStorageCompat.deleteBrowsingData(profile.webStorage) { empty[app] = profile.name }" in profile)
        assertEquals(1, profile.split("empty[").size - 1)
    }

    @Test fun noPageOpensWhileAnOldProfileIsLeft() {
        val profile = File("src/androidMain/kotlin/coredevices/pebble/config/ConfigPageProfile.kt").readText()
        assertTrue("val supported get() = webPageProfilesDeleted && " in profile)
        val signIn = File("src/androidMain/kotlin/coredevices/pebble/config/WebSignIn.android.kt").readText()
        assertTrue("internal actual fun webSignInSupported(): Boolean =\n    ConfigPageProfile.supported &&\n" in signIn)
        val common = File("src/commonMain/kotlin/coredevices/pebble/ui/WatchappSettingsScreen.kt").readText()
        assertTrue("if (!pageNetwork.enforced) {" in common)
        assertTrue("if (pageNetwork.oldPageLeft) Res.string.orb_settings_page_left" in common)
        assertTrue("actual val oldPageLeft get() = !coredevices.util.webPageProfilesDeleted" in screen)
    }

    @Test fun aSignInAfterAStartGetsANewProfile() {
        val signIn = File("src/androidMain/kotlin/coredevices/pebble/config/WebSignIn.android.kt").readText()
        assertTrue("private val profile = signInProfile(PROFILE)\n" in signIn)
        assertFalse("ProfileStore" in signIn)
        val profile = File("src/androidMain/kotlin/coredevices/pebble/config/ConfigPageProfile.kt").readText()
        assertTrue("if (!signedIn) deleteEarlier { it == name }\n    signedIn = true\n    getOrCreateProfile(name)" in profile)
    }
}
