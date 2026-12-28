package coredevices.pebble.config

import android.os.IBinder
import java.io.File
import java.lang.reflect.Proxy
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * How Orb's process hands out a sign-in and takes its answer, and that the code around it keeps sign-in
 * pages in their own process. tools/check_apk.py checks the process in the APK, and
 * WebSignInProcessDeviceTest looks at the running processes.
 */
class WebSignInProcessTest {
    private val root = File("..")
    private val config = "pebble/src/androidMain/kotlin/coredevices/pebble/config"
    private val code: Map<String, String> = listOf("libpebble3", "pebble", "util", "composeApp", "androidApp")
        .flatMap { module -> File(root, "$module/src").listFiles().orEmpty().toList() }
        .filter { it.isDirectory && !it.name.startsWith("ios") && !it.name.endsWith("Test") }
        .flatMap { set -> set.walkTopDown().filter { it.isFile && it.extension in setOf("kt", "java", "xml") }.toList() }
        .associate { it.relativeTo(root).invariantSeparatorsPath to it.readText() }
    private val view = code.getValue("$config/WebSignIn.android.kt")
    private val process = code.getValue("$config/WebSignInProcess.kt")
    private val application = code.getValue("composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt")

    private var deaths = mutableListOf<IBinder.DeathRecipient>()
    private var deletions = 0

    /** The binder of a page that is alive. */
    private fun page() = Proxy.newProxyInstance(javaClass.classLoader, arrayOf(IBinder::class.java)) { self, method, args ->
        when (method.name) {
            "linkToDeath" -> { deaths += args[0] as IBinder.DeathRecipient; null }
            "equals" -> self === args[0]
            "hashCode" -> System.identityHashCode(self)
            else -> error("not expected: ${method.name}")
        }
    } as IBinder

    private fun signIn() = OpenWebSignIn(
        WebSignInRequest("https://example.com/login", listOf("sid", "csrf"), "example.com"), "Title", "Cancel",
    ) { deletions++ }

    private val cookies = mapOf("sid" to "1", "csrf" to "2")

    @Test fun onlyTheFirstPageGetsTheSignInAndCanAnswerIt() {
        val signIn = signIn()
        val first = page()
        val second = page()
        signIn.answer(first, cookies)
        assertFalse(signIn.answer.isCompleted, "a page that never asked")
        assertTrue(signIn.claim(first, 7))
        assertEquals(7, signIn.pid)
        assertFalse(signIn.claim(second, 8))
        signIn.answer(second, cookies)
        assertFalse(signIn.answer.isCompleted)
        signIn.answer(first, cookies)
        assertEquals(cookies, signIn.answer.getCompleted())
        assertFalse(signIn.gone.isCompleted, "its process is still there")
    }

    @Test fun anAnswerHasExactlyTheCookiesAskedFor() {
        for (wrong in listOf(null, emptyMap(), cookies - "sid", cookies + ("more" to "3"))) {
            val page = page()
            val signIn = signIn().apply { claim(page, 7) }
            signIn.answer(page, wrong)
            assertNull(signIn.answer.getCompleted())
        }
    }

    @Test fun aSignInWhoseProcessDiesIsCancelledAndItsDataDeleted() {
        val signIn = signIn()
        signIn.claim(page(), 7)
        deaths.single().binderDied()
        assertNull(signIn.answer.getCompleted())
        assertTrue(signIn.gone.isCompleted)
        assertEquals(1, deletions)
        assertFalse(signIn.claim(page(), 8), "a page that Android restores later")
    }

    @Test fun aDeathAfterTheAnswerDoesNotChangeIt() {
        val signIn = signIn()
        val page = page()
        signIn.claim(page, 7)
        signIn.answer(page, cookies)
        deaths.single().binderDied()
        assertEquals(cookies, signIn.answer.getCompleted())
        assertEquals(1, deletions)
    }

    @Test fun aClosedSignInIsNotGivenToAPage() {
        val signIn = signIn()
        signIn.close()
        assertFalse(signIn.claim(page(), 7))
    }

    @Test fun theProcessIsKnownByItsName() {
        assertTrue(isWebSignInProcess("com.orbcybersecurity.orb:signin"))
        assertFalse(isWebSignInProcess("com.orbcybersecurity.orb"))
        assertFalse(isWebSignInProcess(""))
        assertTrue("android:process=\"$WEB_SIGN_IN_PROCESS\"" in code.getValue("pebble/src/androidMain/AndroidManifest.xml"))
    }

    /** The page's view is made in one place, the activity that the manifest puts into the process. */
    @Test fun theViewIsMadeInThatProcessOnly() {
        val made = code.mapValues { Regex("""(?<!class )\bWebSignInView\(""").findAll(it.value).count() }.filterValues { it > 0 }
        assertEquals(mapOf("$config/WebSignInProcess.kt" to 1), made)
        val start = process.substringAfter("    private fun start(service: IBinder) {\n").substringBefore("\n    }\n")
        assertTrue(start.indexOf("if (request == null || !mayShowPage) return end(null)\n") in 0 until start.indexOf("WebSignInView("))
        assertEquals(1, process.split("mayShowPage = true").size - 1)
        val started = process.substringAfter("fun startedForWebSignIn(").substringBefore("\n}\n")
        assertTrue("    if (!isWebSignInProcess(processName())) return false\n" in started)
        // The page opens only if nothing of an earlier sign-in is left, also of one whose end Orb didn't see.
        assertTrue("    if (deleteWebSignInLeftovers(application) && hasOwnWebViewFolder(application)) {\n" in started)
        assertTrue("setDataDirectorySuffix(application, WEB_SIGN_IN_FOLDER))\n        mayShowPage = true\n" in started)
    }

    /** Android runs the application class in every process of the app. */
    @Test fun orbDoesNotStartInThatProcess() {
        val create = application.substringAfter("    override fun onCreate() {\n").substringBefore("\n    }\n").lines().map { it.trim() }
        assertEquals(listOf("super.onCreate()", "if (coredevices.pebble.config.startedForWebSignIn(this)) return"), create.take(2))
        for (call in listOf("onLowMemory", "onTerminate")) {
            assertTrue("        super.$call()\n        if (!koinStarted) return\n" in application, call)
        }
        // A provider runs in the main process unless it says otherwise.
        assertEquals(emptySet(), code.filterValues { "android:multiprocess" in it }.keys)
    }

    /** WebView keeps a list of visited sites in the app's preferences, which backups have. */
    @Test fun thatProcessHasPreferencesOfItsOwn() {
        assertEquals("AwOriginVisitLoggerPrefs", preferencesOfThisProcess("AwOriginVisitLoggerPrefs"), "Orb's process")
        assertTrue("        super.getSharedPreferences(coredevices.pebble.config.preferencesOfThisProcess(name), mode)\n" in application)
        val started = process.substringAfter("fun startedForWebSignIn(").substringBefore("\n}\n")
        assertTrue("return false\n    isSignInProcess = true\n" in started)
        assertTrue("= if (isSignInProcess) WEB_SIGN_IN_PREFERENCES + name else name\n" in process)
    }

    @Test fun cookiesGoIntoNoIntentAndNoLog() {
        for (source in listOf(view, process)) {
            for (way in listOf("putExtra", "Extras(", "setResult(", "sendBroadcast", "Logger", "Log.", "println")) assertFalse(way in source, way)
        }
        assertTrue("override fun onConsoleMessage(message: ConsoleMessage?) = true " in view)
        // Both ends of the binder answer Orb's own processes only.
        assertEquals(2, process.split("if (getCallingUid() != Process.myUid()) return false\n").size - 1)
    }

    @Test fun theProcessEndsWithItsPage() {
        val destroyed = process.substringAfter("    override fun onDestroy() {\n").substringBefore("\n    }\n")
        assertTrue(destroyed.trimEnd().endsWith("Process.killProcess(Process.myPid())"))
        // Also when the sign-in is no longer wanted, and when Orb's process is gone.
        assertTrue("    @Synchronized fun close() {\n        answer.complete(null)\n        page?.call(CLOSE, IBinder.FLAG_ONEWAY)\n" in process)
        assertTrue("override fun onServiceDisconnected(name: ComponentName) = finishAndRemoveTask()\n" in process)
    }

    /** One that still runs is ended first. If it stays, no page opens in it. */
    @Test fun everySignInHasANewProcess() {
        val open = process.substringAfter("internal suspend fun signInInOwnProcess(").substringBefore("\n}\n")
        val end = "    previous?.takeIf { it.page != null && !it.gone.isCompleted }?.let {\n        Process.killProcess(it.pid)\n" +
            "        withTimeoutOrNull(END_TIMEOUT_MS) { it.gone.await() } ?: return null\n    }\n"
        assertTrue(open.indexOf(end) in 0 until open.indexOf("        show()\n        signIn.answer.await()\n"))
        // After its end nothing is left, on the disk or in Orb's memory.
        assertTrue("        deleteWebSignInLeftovers(application)\n        if (previous === signIn) previous = null\n    }\n" in open)
    }

    /** Up to 2.0.0-orb2 the sign-in's profile was one of Orb's process. */
    @Test fun theProfileOfAnOlderOrbIsForgotten() {
        assertEquals("web-sign-in", SIGN_IN_PROFILE)
        assertTrue("deleteEarlier { it.startsWith(PREFIX) && it !in used || it == SIGN_IN_PROFILE }" in code.getValue("$config/ConfigPageProfile.kt"))
    }
}
