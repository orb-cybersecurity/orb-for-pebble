package coredevices.util

import android.content.Context
import androidx.sqlite.SQLiteConnection
import androidx.sqlite.driver.bundled.BundledSQLiteDriver
import androidx.sqlite.execSQL
import co.touchlab.kermit.Logger
import java.io.File
import java.io.IOException
import java.nio.file.FileVisitResult
import java.nio.file.Files
import java.nio.file.LinkOption
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes

private val logger = Logger.withTag("WebPageLeftovers")

/** Filesystem operations whose failures must leave cleanup eligible for another attempt. */
internal class WebPageFileAccess(
    val delete: (Path) -> Boolean = Files::deleteIfExists,
    val list: (File) -> Array<File>? = { it.listFiles() },
)

private val systemFiles = WebPageFileAccess()

/**
 * Whether this start of Orb deleted the folders of all profiles. If not, a page could get the data
 * another app's page left, so none may open before a later start has done it.
 */
@Volatile
var webPageProfilesDeleted = false
    private set

/**
 * Deletes what web pages left on the disk before this start of Orb. To be called before anything in
 * the process uses WebView, which holds these files open.
 */
fun deleteWebPageLeftovers(context: Context) {
    deleteWebSignInLeftovers(context)
    deleteVisitedSites(context.dataDir)
    webPageProfilesDeleted = deleteWebPageLeftovers(
        data = File(context.dataDir, "app_webview"),
        cache = File(context.cacheDir, "WebView"),
        done = File(context.noBackupFilesDir, "orb-web-page-leftovers-deleted"),
        openQuota = { BundledSQLiteDriver().open(it.path) },
    )
}

/** The suffix WebView used for the removed sign-in process. */
const val WEB_SIGN_IN_FOLDER = "signin"

/** The preferences prefix of the removed sign-in process. */
const val WEB_SIGN_IN_PREFERENCES = "webview_signin_"

/**
 * WebView's list of the sites it was at lately, as hashes. WebView 133 keeps it in the app's
 * preferences and not in its folder, and Android's backup copies those.
 */
private const val VISITED_SITES = "AwOriginVisitLoggerPrefs"

/**
 * Deletes everything an earlier version's sign-in page left on the disk. Its folders and
 * preferences belonged only to that process. Returns whether all is gone.
 */
fun deleteWebSignInLeftovers(context: Context): Boolean = deleteWebSignInLeftovers(context.dataDir, context.cacheDir)

/** The list of Orb's own process. Older versions of Orb showed sign-ins there, and settings pages still are. */
internal fun deleteVisitedSites(data: File) = runCatching {
    File(data, "shared_prefs").children { it.startsWith("$VISITED_SITES.xml") }.forEach { it.deleteWithoutFollowingLinks() }
}.onFailure { logger.w(it) { "Couldn't delete WebView's list of visited sites" } }

/** WebView 133 calls them `app_webview_signin` and `cache/webview_signin`, the latter unlike its usual `WebView`. */
internal fun deleteWebSignInLeftovers(data: File, cache: File, files: WebPageFileAccess = systemFiles): Boolean = runCatching {
    val left = data.children(files) { it.equals("app_webview_$WEB_SIGN_IN_FOLDER", ignoreCase = true) } +
        cache.children(files) { it.equals("webview_$WEB_SIGN_IN_FOLDER", ignoreCase = true) } +
        File(data, "shared_prefs").children(files) { it.startsWith(WEB_SIGN_IN_PREFERENCES) }
    left.map { it.deleteWithoutFollowingLinks(files) }.all { it }
}.getOrDefault(false).also { if (!it) logger.w { "Couldn't delete all data of a sign-in" } }

/**
 * [done] marks that the default profile is clean. Without it, the next start tries again. Returns
 * whether all other profiles are gone.
 */
internal fun deleteWebPageLeftovers(
    data: File,
    cache: File,
    done: File,
    openQuota: (File) -> SQLiteConnection,
    files: WebPageFileAccess = systemFiles,
): Boolean {
    val profilesDeleted = runCatching { deleteWebPageProfiles(data, cache, files) }
        .onFailure { logger.w(it) { "Couldn't delete the data of settings pages" } }.getOrDefault(false)
    if (done.exists()) return profilesDeleted
    runCatching { if (deleteWebPagesFromDefaultProfile(File(data, "Default"), File(cache, "Default"), openQuota, files)) done.createNewFile() }
        .onFailure { logger.w(it) { "Couldn't delete the data of earlier settings pages" } }
    return profilesDeleted
}

/**
 * Deletes the folders of all profiles but the default one. Settings pages use those profiles,
 * and older releases also used them for sign-in. Returns whether all are gone.
 */
internal fun deleteWebPageProfiles(data: File, cache: File, files: WebPageFileAccess = systemFiles): Boolean {
    val left = (data.children(files) { it.startsWith("Profile ") } + cache.children(files) { it.startsWith("Profile ") })
        .filterNot { it.deleteWithoutFollowingLinks(files) }
    if (left.isNotEmpty()) logger.w { "Couldn't delete all of ${left.map { it.name }}" }
    return left.isEmpty()
}

/**
 * The settings pages of watchapps ran in WebView's default profile up to Orb 2.0.0-orb1, and no web
 * page that can store anything does now, as the page of a plugin is sandboxed. The scripts of
 * watchapps still run there, and what they keep in databases and caches of their own is theirs. All
 * of it belongs to the origin `file://`, and none of theirs to a web origin. So this deletes the
 * files known to belong to web pages and leaves every other one.
 *
 * `Local Storage` holds nothing of the scripts: Orb keeps their `localStorage` in its own settings.
 *
 * WebView can delete everything, or the data of a site it is given the name of. It has no call to
 * list all sites, and none to spare one origin. Returns whether everything is gone.
 */
internal fun deleteWebPagesFromDefaultProfile(
    profile: File,
    cache: File,
    openQuota: (File) -> SQLiteConnection,
    files: WebPageFileAccess = systemFiles,
): Boolean {
    val buckets = File(profile, "WebStorage")
    val quota = File(buckets, "QuotaManager")
    for (inside in listOf(profile, buckets, quota, File(profile, "Service Worker"))) inside.requireNoLink()
    val bucketsGone = !quota.isFile || runCatching {
        openQuota(quota).use { it.deleteWebBuckets { id -> File(buckets, "$id").deleteWithoutFollowingLinks(files) } }
    }.onFailure { logger.w(it) { "Couldn't read WebView's list of origins" } }.getOrDefault(false)
    val ofWebPages = WEB_ONLY.map { File(profile, it) } + cache +
        File(profile, "IndexedDB").children(files) { it.startsWith("http") } +
        File(profile, "databases").children(files) { it.startsWith("http") } +
        File(profile, "Service Worker/CacheStorage").children(files) { it != FILE_ORIGIN_CACHES }
    return ofWebPages.fold(bucketsGone) { gone, file -> file.deleteWithoutFollowingLinks(files) && gone }
}

private fun File.requireNoLink() {
    if (Files.isSymbolicLink(toPath())) throw IOException("$name is a link")
}

private fun File.children(files: WebPageFileAccess = systemFiles, matching: (String) -> Boolean): List<File> {
    requireNoLink()
    return if (!exists()) emptyList() else (files.list(this) ?: throw IOException("Can't list $name")).filter { matching(it.name) }
}

/** Deletes a link itself and nothing of what it points to, unlike Kotlin's `deleteRecursively`. Returns whether all is gone. */
private fun File.deleteWithoutFollowingLinks(files: WebPageFileAccess = systemFiles): Boolean {
    var gone = true
    fun delete(path: Path) = try { files.delete(path) } catch (_: IOException) { gone = false }
    if (Files.exists(toPath(), LinkOption.NOFOLLOW_LINKS)) {
        Files.walkFileTree(toPath(), object : SimpleFileVisitor<Path>() {
            override fun visitFile(file: Path, attributes: BasicFileAttributes) = FileVisitResult.CONTINUE.also { delete(file) }
            override fun visitFileFailed(file: Path, e: IOException) = FileVisitResult.CONTINUE.also { gone = false }
            override fun postVisitDirectory(folder: Path, e: IOException?) = FileVisitResult.CONTINUE.also { delete(folder) }
        })
    }
    return gone
}

private val WEB_ONLY = listOf(
    "Local Storage", "Session Storage", "Cookies", "Cookies-journal", "File System", "Service Worker/Database",
    "Service Worker/ScriptCache", "Shared Dictionary", "DIPS", "DIPS-journal", "DIPS-wal", "DIPS-shm",
)

/** WebView names the caches of an origin with the SHA-1 of its identifier, here `file__0`. */
private const val FILE_ORIGIN_CACHES = "3e8ad32ef6e0ff2c8dfb0722a7a862f0a1038fb3"

/**
 * Deletes the storage buckets of web origins, first the folder and then the entry in WebView's list.
 * The entry is the only trace of whose folder it is, so it stays until the folder is gone. Returns
 * whether all are.
 */
private fun SQLiteConnection.deleteWebBuckets(deleteFolder: (Long) -> Boolean): Boolean {
    val ids = prepare("SELECT id FROM buckets WHERE storage_key LIKE 'http%'").use { rows ->
        buildList { while (rows.step()) add(rows.getLong(0)) }
    }
    val (gone, left) = ids.partition(deleteFolder)
    for (id in gone) execSQL("DELETE FROM buckets WHERE id = $id")
    return left.isEmpty()
}
