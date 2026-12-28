@file:Suppress("INVISIBLE_MEMBER", "INVISIBLE_REFERENCE")

package coredevices.coreapp

import PlatformUiContext
import android.app.Activity
import android.app.Instrumentation
import android.content.Context
import android.content.Intent
import android.os.ParcelFileDescriptor
import android.os.Process
import android.system.Os
import android.webkit.WebView
import androidx.test.platform.app.InstrumentationRegistry
import coredevices.pebble.config.ConfigPageProfile
import coredevices.pebble.config.WebSignInRequest
import coredevices.pebble.config.performWebSignIn
import coredevices.pebble.config.webSignInSupported
import io.rebble.libpebblecommon.js.applyOrbSettings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Before
import org.junit.Test
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.uuid.ExperimentalUuidApi
import kotlin.uuid.Uuid

/**
 * Opens a sign-in page next to a script's WebView and a settings page and looks at the processes.
 *
 * It needs a device or an emulator and no network: a page that can't be reached is drawn by a renderer
 * process as well. The device must be unlocked. Grant Orb's permissions first (`adb install -g`), so that
 * no question of Android's covers the page.
 */
@OptIn(ExperimentalUuidApi::class)
class WebSignInProcessDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context: Context = instrumentation.targetContext
    private val scope = CoroutineScope(Dispatchers.Default)
    private val request = WebSignInRequest("https://signin.invalid/", listOf("sid"), "signin.invalid")
    private lateinit var orb: Activity

    /** Held here: a WebView that is collected takes its renderer with it. */
    private val views = mutableListOf<WebView>()

    private fun shell(command: String): String =
        ParcelFileDescriptor.AutoCloseInputStream(instrumentation.uiAutomation.executeShellCommand(command)).bufferedReader().readText()

    private fun <T : Any> waitFor(what: String, seconds: Int = 30, look: () -> T?): T {
        repeat(seconds * 4) {
            look()?.let { return it }
            Thread.sleep(250)
        }
        error("no $what after $seconds seconds")
    }

    /** The process of sign-in pages, or null. */
    private fun signInProcess(): Int? = shell("ps -A -o PID,NAME").lines().map { it.trim().split(Regex("\\s+")) }
        .firstOrNull { it.last() == "${context.packageName}:signin" }?.first()?.toInt()

    /** The renderer processes of WebView, by the process they work for. */
    private fun renderers(): Map<Int, Set<Int>> = buildMap<Int, Set<Int>> {
        val process = Regex("""ProcessRecord\{\w+ (\d+):""")
        for (service in shell("dumpsys activity services").split("* ServiceRecord{").filter { "SandboxedProcessService" in it.lineSequence().first() }) {
            val renderer = Regex("""\bapp=ProcessRecord\{\w+ (\d+):""").find(service)?.groupValues?.get(1)?.toInt() ?: continue
            for (line in service.lines().filter { "AppBindRecord{" in it }) {
                val client = process.find(line)?.groupValues?.get(1)?.toInt() ?: continue
                put(client, get(client).orEmpty() + renderer)
            }
        }
    }

    /** What a process has open in Orb's data folder, from there. Android has two names for that folder. */
    private fun openFiles(pid: Int): List<String> =
        File("/proc/$pid/fd").listFiles().orEmpty().mapNotNull { runCatching { Os.readlink(it.path) }.getOrNull() }
            .mapNotNull { Regex("""^/data/(?:data|user/\d+)/${Regex.escape(context.packageName)}/(.+)""").find(it)?.groupValues?.get(1) }

    private fun signInAsync(): Deferred<Map<String, String>?> = scope.async { performWebSignIn(PlatformUiContext(orb), request) }

    private fun <T> resultOf(signIn: Deferred<T>): T = runBlocking { withTimeout(20_000) { signIn.await() } }

    /** The page is up once a renderer works for its process. */
    private fun waitForPage(): Int = waitFor("sign-in page") { signInProcess()?.takeIf { !renderers()[it].isNullOrEmpty() } }

    /** What is on the disk under the name of the sign-in's process, wherever WebView puts it. */
    private fun folders(): Set<String> = context.dataDir.walkTopDown()
        .filter { it.isDirectory && it.name.endsWith("signin", ignoreCase = true) }.map { it.relativeTo(context.dataDir).path }.toSet()

    private val preferences = File(context.dataDir, "shared_prefs")

    /** The preferences of its process. WebView writes a list of visited sites there. */
    private fun ownPreferences(): Set<String> = preferences.list().orEmpty().filter { it.startsWith("webview_signin_") }.toSet()

    /** The files WebView keeps in the preferences of Orb's own process, with their contents. */
    private fun webViewPreferencesOfOrb(): Map<String, String> = preferences.listFiles().orEmpty()
        .filter { it.name.startsWith("Aw") || it.name.startsWith("WebView") }.associate { it.name to it.readText() }

    private fun waitForEnd() {
        waitFor("end of the sign-in's process") { if (signInProcess() == null) true else null }
        waitFor("deletion of its folders") { if (folders().isEmpty() && ownPreferences().isEmpty()) true else null }
        // Orb's process forgets it too, and with it the cookies it was answered with.
        val previous = Class.forName("coredevices.pebble.config.WebSignInProcessKt").getDeclaredField("previous").apply { isAccessible = true }
        waitFor("Orb to forget the sign-in") { if (previous.get(null) == null) true else null }
    }

    @Before fun start() {
        val monitor = Instrumentation.ActivityMonitor(MainActivity::class.java.name, null, false)
        instrumentation.addMonitor(monitor)
        context.startActivity(Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        orb = assertNotNull(instrumentation.waitForMonitorWithTimeout(monitor, 60_000), "Orb did not open")
        instrumentation.removeMonitor(monitor)
        assertTrue(webSignInSupported(), "this WebView has no profiles")
    }

    @After fun end() {
        scope.cancel()
        instrumentation.runOnMainSync {
            views.forEach { it.destroy() }
            orb.finish()
        }
        waitForEnd()
    }

    @Test fun aSignInPageSharesNoProcessWithScriptsAndSettingsPages() {
        instrumentation.runOnMainSync {
            views += WebView(context).apply {
                applyOrbSettings()
                loadDataWithBaseURL("https://script.invalid/", "script", "text/html", null, null)
            }
            views += WebView(orb).apply {
                ConfigPageProfile.openFor(this, Uuid.random())
                applyOrbSettings()
                loadDataWithBaseURL("https://settings.invalid/", "settings", "text/html", null, null)
            }
        }
        val result = signInAsync()
        val signIn = waitForPage()

        assertNotEquals(Process.myPid(), signIn)
        // Both at one moment: WebView can replace a renderer while a page loads.
        val (forOrb, forSignIn) = waitFor("renderers for both processes") {
            val all = renderers()
            all[Process.myPid()]?.let { orbs -> all[signIn]?.let { orbs to it } }
        }
        println("Orb ${Process.myPid()} uses $forOrb, the sign-in $signIn uses $forSignIn")
        assertTrue(forOrb.isNotEmpty() && forSignIn.isNotEmpty())
        assertEquals(emptySet(), forOrb intersect forSignIn, "one renderer draws both")

        // Orb has not started a second time in there, and WebView has a folder of its own.
        val folders = folders()
        assertEquals(2, folders.size, "one for data and one for the cache: $folders")
        val (own, others) = openFiles(signIn).partition { file ->
            folders.any { file.startsWith("$it/") } || file.startsWith("shared_prefs/webview_signin_")
        }
        assertTrue(own.isNotEmpty(), "WebView has nothing open in $folders")
        assertEquals(emptyList(), others)
        val ofOrb = openFiles(Process.myPid())
        assertTrue(ofOrb.any { it.startsWith("databases/") } && ofOrb.any { it.startsWith("app_webview/") }, "$ofOrb")

        shell("input keyevent KEYCODE_BACK")
        assertNull(resultOf(result))
        waitForEnd()
    }

    @Test fun aSignInWhoseProcessDiesIsCancelledAndTheNextOneOpens() {
        val result = signInAsync()
        val first = waitForPage()
        Process.killProcess(first)
        assertNull(resultOf(result))
        waitForEnd()

        val next = signInAsync()
        assertNotEquals(first, waitForPage())
        shell("input keyevent KEYCODE_BACK")
        assertNull(resultOf(next))
        // Right after the last one, whose process may still be there.
        val third = signInAsync()
        waitForPage()
        waitFor("sign-in page in front") { if (inFront() == SIGN_IN) true else null }
        shell("input keyevent KEYCODE_BACK")
        assertNull(resultOf(third))
    }

    @Test fun whoeverComesBackToOrbComesBackToThePage() {
        val result = signInAsync()
        val process = waitForPage()
        shell("input keyevent KEYCODE_HOME")
        waitFor("home screen") { if (inFront() != SIGN_IN) true else null }
        shell("am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n ${context.packageName}/${MainActivity::class.java.name}")
        waitFor("sign-in page in front") { if (inFront() == SIGN_IN) true else null }
        assertEquals(process, signInProcess())
        assertTrue(result.isActive)
        shell("input keyevent KEYCODE_BACK")
        assertNull(resultOf(result))
    }

    /** Orb's preferences are in Android's backups, and WebView writes there whatever folder it has. */
    @Test fun theSitesOfASignInAreNotInOrbsPreferences() {
        val before = webViewPreferencesOfOrb()
        val result = signInAsync()
        waitForPage()
        waitFor("WebView's list of visited sites") { ownPreferences().takeIf { "webview_signin_AwOriginVisitLoggerPrefs.xml" in it } }
        shell("input keyevent KEYCODE_BACK")
        assertNull(resultOf(result))
        waitForEnd()
        assertEquals(before, webViewPreferencesOfOrb())
    }

    /** As when the settings page that asked is closed. */
    @Test fun aSignInThatIsNoLongerWantedCloses() {
        val result = signInAsync()
        waitForPage()
        result.cancel()
        waitForEnd()
        assertNotEquals(SIGN_IN, inFront())
    }

    /** What Android does after it has killed the process behind Orb's back: nobody waits for this page. */
    @Test fun aPageNobodyAskedForClosesAtOnce() {
        instrumentation.runOnMainSync {
            orb.startActivity(Intent().setClassName(context, SIGN_IN))
        }
        Thread.sleep(3_000)
        waitForEnd()
        assertNotEquals(SIGN_IN, inFront())
    }

    private fun inFront(): String? =
        Regex("""topResumedActivity=ActivityRecord\{\S+ u\d+ [^/]+/(\S+)""").find(shell("dumpsys activity activities"))?.groupValues?.get(1)

    private companion object {
        const val SIGN_IN = "coredevices.pebble.config.WebSignInActivity"
    }
}
