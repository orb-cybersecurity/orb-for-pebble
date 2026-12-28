package coredevices.util

import androidx.sqlite.SQLiteConnection
import androidx.sqlite.driver.bundled.BundledSQLiteDriver
import androidx.sqlite.execSQL
import java.io.File
import java.nio.file.AccessDeniedException
import java.nio.file.Files
import java.security.MessageDigest
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The file names are those WebView 133 wrote for two settings pages and a watchapp's script. */
class WebPageLeftoversTest {
    private val dir = Files.createTempDirectory("webview").toFile()
    private val profile = File(dir, "app_webview/Default")
    private val cache = File(dir, "cache/WebView/Default")

    private val done = File(dir, "no_backup/done")

    @AfterTest fun cleanUp() {
        dir.deleteRecursively()
    }

    private fun sha1(text: String) = MessageDigest.getInstance("SHA-1").digest(text.toByteArray()).joinToString("") { "%02x".format(it) }

    private val scripts = listOf(
        "IndexedDB/file__0.indexeddb.leveldb/000003.log", "IndexedDB/file__0.indexeddb.blob/1/00/1",
        "Service Worker/CacheStorage/${sha1("file__0")}/index.txt", "databases/file__0/1", "databases/Databases.db",
        "WebStorage/3/IndexedDB/indexeddb.leveldb/000003.log",
    )
    private val unknown = listOf("Web Data", "shared_proto_db/000003.log", "Something New/1")
    private val pages = listOf(
        "IndexedDB/https_shared.example.com_0.indexeddb.leveldb/000003.log",
        "IndexedDB/https_shared.example.com_0.indexeddb.blob/1/00/1",
        "Service Worker/CacheStorage/${sha1("https_shared.example.com_0")}/index.txt",
        "Service Worker/Database/000003.log", "Service Worker/ScriptCache/index", "databases/https_shared.example.com_0/1",
        "WebStorage/5/IndexedDB/indexeddb.leveldb/000003.log", "Local Storage/leveldb/000003.log",
        "Session Storage/000003.log", "Cookies", "Cookies-journal", "File System/000/t/00/00000001",
        "Shared Dictionary/db", "DIPS", "DIPS-wal", "DIPS-shm",
    )

    private fun fill() {
        for (name in scripts + unknown + pages) File(profile, name).apply { parentFile!!.mkdirs(); writeText(name) }
        File(cache, "HTTP Cache/1_0").apply { parentFile!!.mkdirs(); writeText("page") }
        done.parentFile!!.mkdirs()
        // The table as WebView 133 creates it.
        open(quota).use { db ->
            db.execSQL("CREATE TABLE buckets(id INTEGER PRIMARY KEY AUTOINCREMENT, storage_key TEXT NOT NULL, " +
                "host TEXT NOT NULL, type INTEGER NOT NULL, name TEXT NOT NULL, use_count INTEGER NOT NULL, " +
                "last_accessed INTEGER NOT NULL, last_modified INTEGER NOT NULL, expiration INTEGER NOT NULL, " +
                "quota INTEGER NOT NULL, persistent INTEGER NOT NULL, durability INTEGER NOT NULL) STRICT")
            for ((id, key) in listOf(3 to "file:///", 5 to "https://shared.example.com/", 9 to "https://a.example/^0https://b.example"))
                db.execSQL("INSERT INTO buckets VALUES($id, '$key', '', 0, '_default', 1, 0, 0, 0, 0, 0, 0)")
        }
    }

    private val quota = File(profile, "WebStorage/QuotaManager")
    private fun open(file: File): SQLiteConnection = BundledSQLiteDriver().open(file.path)

    private fun files() = profile.walk().filter { it.isFile && !it.name.startsWith("QuotaManager") }
        .map { it.relativeTo(profile).path }.toSet()

    private fun buckets() = open(quota).use { db ->
        db.prepare("SELECT id FROM buckets ORDER BY id").use { buildList { while (it.step()) add(it.getLong(0).toInt()) } }
    }

    private fun start(files: WebPageFileAccess = WebPageFileAccess(), open: (File) -> SQLiteConnection = ::open) =
        deleteWebPageLeftovers(File(dir, "app_webview"), File(dir, "cache/WebView"), done, open, files)

    private fun refusingDeletesIn(folder: File) = WebPageFileAccess(delete = { path ->
        if (path.parent == folder.toPath()) throw AccessDeniedException(path.toString())
        Files.deleteIfExists(path)
    })

    @Test fun onlyWhatPagesLeftIsDeleted() {
        fill()
        start()
        assertTrue(done.exists())
        assertEquals((scripts + unknown).toSet(), files())
        assertEquals(listOf(3), buckets())
        assertFalse(cache.exists())
        assertTrue(File(profile, "IndexedDB").list()!!.none { it.startsWith("http") })
    }

    @Test fun anUnreadableListOfOriginsIsReadAgainAtTheNextStart() {
        fill()
        start { error("other format") }
        assertFalse(done.exists())
        assertEquals((scripts + unknown).toSet() + "WebStorage/5/IndexedDB/indexeddb.leveldb/000003.log", files())
        start()
        assertTrue(done.exists())
        assertEquals((scripts + unknown).toSet(), files())
    }

    @Test fun aBucketStaysListedUntilItsFolderIsGone() {
        fill()
        val stuck = File(profile, "WebStorage/5/IndexedDB/indexeddb.leveldb")
        start(refusingDeletesIn(stuck))
        assertFalse(done.exists())
        assertEquals(listOf(3, 5), buckets())
        assertTrue(File(stuck, "000003.log").exists())
        start()
        assertTrue(done.exists())
        assertEquals(listOf(3), buckets())
        assertEquals((scripts + unknown).toSet(), files())
    }

    @Test fun anyFileThatStaysMeansAnotherTry() {
        fill()
        val stuck = File(profile, "Local Storage/leveldb")
        start(refusingDeletesIn(stuck))
        assertFalse(done.exists())
        assertTrue(File(stuck, "000003.log").exists())
        start()
        assertTrue(done.exists())
        assertFalse(stuck.exists())
    }

    @Test fun theDefaultProfileIsCleanedOnce() {
        fill()
        start()
        File(profile, "Cookies").writeText("later")
        start { error("not called") }
        assertTrue(File(profile, "Cookies").exists())
    }

    @Test fun aNewInstallHasNothingToDelete() {
        done.parentFile!!.mkdirs()
        start { error("not called") }
        assertTrue(done.exists())
        assertFalse(profile.exists())
    }

    @Test fun profilesOfSettingsPagesGoAndTheDefaultOneStays() {
        fill()
        for (name in listOf("app_webview/Profile 1/Cookies", "app_webview/Profile 12/IndexedDB/x/1", "cache/WebView/Profile 1/HTTP Cache/1_0")) {
            File(dir, name).apply { parentFile!!.mkdirs(); writeText("page") }
        }
        File(dir, "app_webview/pref_store").writeText("{}")
        assertTrue(deleteWebPageProfiles(File(dir, "app_webview"), File(dir, "cache/WebView")))
        assertEquals(setOf("Default", "pref_store"), File(dir, "app_webview").list()!!.toSet())
        assertEquals(setOf("Default"), File(dir, "cache/WebView").list()!!.toSet())
        assertEquals((scripts + unknown + pages).toSet(), files())
        assertTrue(deleteWebPageProfiles(File(dir, "missing"), File(dir, "missing")))
    }

    @Test fun aProfileThatStaysIsReported() {
        fill()
        for (name in listOf("app_webview/Profile 1", "cache/WebView/Profile 2", "app_webview")) {
            File(dir, "app_webview/Profile 1/Cookies").apply { parentFile!!.mkdirs(); writeText("page") }
            File(dir, "cache/WebView/Profile 2/x").apply { parentFile!!.mkdirs(); writeText("page") }
            val stuck = File(dir, name)
            assertFalse(start(refusingDeletesIn(stuck)), name)
            assertTrue(stuck.exists(), name)
            assertTrue(start(), name)
            assertFalse(File(dir, "app_webview/Profile 1").exists(), name)
            assertFalse(File(dir, "cache/WebView/Profile 2").exists(), name)
        }
    }

    @Test fun whatALinkPointsToStays() {
        fill()
        val other = File(dir, "databases/orb").apply { parentFile!!.mkdirs(); writeText("Orb's own") }
        val links = listOf(
            "app_webview/Profile 1/link", "app_webview/Profile 2", "app_webview/Default/File System/link",
            "app_webview/Default/IndexedDB/https_x_0.indexeddb.leveldb", "app_webview/Default/WebStorage/9",
        ).map { File(dir, it).toPath() }
        for (link in links) Files.createSymbolicLink(link.apply { Files.createDirectories(parent) }, other.parentFile!!.toPath())
        assertTrue(start())
        assertTrue(done.exists())
        for (link in links) assertFalse(Files.isSymbolicLink(link), "$link")
        assertEquals("Orb's own", other.readText())
    }

    @Test fun nothingIsDeletedThroughALinkedFolder() {
        val other = File(dir, "elsewhere/5/x").apply { parentFile!!.mkdirs(); writeText("Orb's own") }
        for (name in listOf("WebStorage", "IndexedDB", "Service Worker", "databases")) {
            profile.deleteRecursively()
            fill()
            val folder = File(profile, name).apply { assertTrue(deleteRecursively()) }
            Files.createSymbolicLink(folder.toPath(), other.parentFile!!.parentFile!!.toPath())
            start()
            assertFalse(done.exists(), name)
            assertEquals("Orb's own", other.readText())
            Files.delete(folder.toPath())
        }
    }

    @Test fun profilesThatCannotBeListedAreReported() {
        fill()
        val folder = File(dir, "app_webview")
        val cookie = File(folder, "Profile 1/Cookies").apply { parentFile!!.mkdirs(); writeText("page") }
        assertFalse(start(WebPageFileAccess(list = { if (it == folder) null else it.listFiles() })))
        assertTrue(cookie.exists())
        assertTrue(start())
        assertFalse(cookie.exists())
    }

    @Test fun nothingOfASignInStaysAndNothingElseGoes() {
        fill()
        val cache = File(dir, "cache")
        val ofSignIn = listOf("app_webview_signin/Default/Cookies", "app_webview_signin/Profile 1/Cookies", "cache/webview_signin/Default/x", "cache/WebView_signin/Default/x",
            "shared_prefs/webview_signin_AwOriginVisitLoggerPrefs.xml", "shared_prefs/webview_signin_AwOriginVisitLoggerPrefs.xml.bak")
        val ofOrb = File(dir, "shared_prefs/com.orbcybersecurity.orb_preferences.xml").apply { parentFile!!.mkdirs(); writeText("orb") }
        for (name in ofSignIn) File(dir, name).apply { parentFile!!.mkdirs(); writeText("session") }
        assertTrue(deleteWebSignInLeftovers(dir, cache))
        assertEquals(emptyList(), dir.walk().filter { "signin" in it.name }.toList())
        assertTrue(ofOrb.delete())
        assertEquals((scripts + unknown + pages).toSet(), files())
        assertTrue(File(cache, "WebView/Default/HTTP Cache/1_0").exists())
        // A leftover is reported and the next cleanup tries again.
        for (name in ofSignIn) File(dir, name).apply { parentFile!!.mkdirs(); writeText("session") }
        val stuck = File(dir, "app_webview_signin/Default")
        assertFalse(deleteWebSignInLeftovers(dir, cache, refusingDeletesIn(stuck)))
        assertTrue(File(stuck, "Cookies").exists())
        assertTrue(deleteWebSignInLeftovers(dir, cache))
        assertEquals(emptyList(), dir.walk().filter { "signin" in it.name }.toList())
    }

    /** WebView writes it beside the preferences of the app, and backups have those. */
    @Test fun theListOfVisitedSitesGoesAndOrbsPreferencesStay() {
        val preferences = File(dir, "shared_prefs")
        deleteVisitedSites(dir)
        preferences.mkdirs()
        for (name in listOf("AwOriginVisitLoggerPrefs.xml", "AwOriginVisitLoggerPrefs.xml.bak", "com.orbcybersecurity.orb_preferences.xml", "WebViewChromiumPrefs.xml")) {
            File(preferences, name).writeText("x")
        }
        deleteVisitedSites(dir)
        assertEquals(setOf("com.orbcybersecurity.orb_preferences.xml", "WebViewChromiumPrefs.xml"), preferences.list()!!.toSet())
    }

    @Test fun orbDoesItBeforeAnythingUsesWebView() {
        val application = File("../composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt").readText()
        assertTrue("override fun onCreate() {\n        super.onCreate()\n        Logger.setLogWriters(Logger.config.logWriterList.map { coredevices.coreapp.util.SafeReleaseLogWriter(it) })\n        Logger.setMinSeverity(Severity.Warn)\n" +
            "        coredevices.util.deleteWebPageLeftovers(this)\n        startKoin {\n" in application)
        assertFalse("startedForWebSignIn" in application)
        // And with it what a sign-in left whose end Orb didn't see.
        val leftovers = File("src/androidMain/kotlin/coredevices/util/WebPageLeftovers.kt").readText()
        assertTrue("fun deleteWebPageLeftovers(context: Context) {\n    deleteWebSignInLeftovers(context)\n    deleteVisitedSites(context.dataDir)\n" in leftovers)
    }
}
