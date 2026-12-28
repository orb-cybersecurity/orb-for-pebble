package coredevices.pebble.config

import android.webkit.WebView
import androidx.webkit.Profile
import androidx.webkit.ProfileStore
import androidx.webkit.WebStorageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import co.touchlab.kermit.Logger
import coredevices.util.webPageProfilesDeleted
import kotlin.uuid.Uuid

private val logger = Logger.withTag("ConfigPageProfile")

/**
 * Takes profiles from before Orb's last start out of WebView's list. That start has deleted their
 * files, so WebView would go on listing a profile that isn't on the disk.
 */
private fun ProfileStore.deleteEarlier(isEarlier: (String) -> Boolean) =
    allProfileNames.filter(isEarlier).forEach { left ->
        runCatching { deleteProfile(left) }
            .onFailure { logger.w(it) { "Couldn't delete the profile of an earlier visit" } }
    }

private var signedIn = false

/**
 * The profile for web sign-ins. They have a process of their own with its own list of profiles. Before
 * they had one, this profile was in the list of Orb's process, and is taken out there like the others.
 */
internal const val SIGN_IN_PROFILE = "web-sign-in"

/** The one profile for the web sign-ins of plugins, in their process. Main thread only. */
internal fun signInProfile(name: String): Profile = ProfileStore.getInstance().run {
    if (!signedIn) deleteEarlier { it == name }
    signedIn = true
    getOrCreateProfile(name)
}

/**
 * The WebView profile of a watchapp's settings page.
 *
 * A WebView keeps what a page leaves behind by web origin: localStorage, cookies, databases and
 * caches. The settings pages of different watchapps are often on one origin, so no two apps ever
 * get the same profile.
 *
 * A visit starts with an empty profile: a new one, or the app's last one once WebView reports that
 * it has deleted everything in it. WebView can't let go of a profile before Orb's process ends, so
 * a new one for each visit would take more memory every time.
 *
 * If Orb is killed with a page open, its data stays until Orb starts again, which deletes the
 * folders of all profiles (`deleteWebPageLeftovers`). The separation depends on that: WebView notes a
 * new profile's folder some time after making it, and a folder it hasn't noted goes to the next new
 * profile with everything in it.
 *
 * Main thread only.
 */
internal class ConfigPageProfile private constructor(private val app: Uuid, private val profile: Profile) {
    /** Ends the visit: destroys the page's [webView] and takes its data off the disk. */
    fun destroy(webView: WebView) {
        val deletesAll = WebViewFeature.isFeatureSupported(WebViewFeature.DELETE_BROWSING_DATA)
        if (!deletesAll) webView.clearCache(true)
        webView.destroy()
        if (deletesAll) {
            WebStorageCompat.deleteBrowsingData(profile.webStorage) { empty[app] = profile.name }
        } else {
            profile.webStorage.deleteAllData()
            profile.cookieManager.removeAllCookies(null)
        }
    }

    companion object {
        private const val PREFIX = "orb-settings-page-"
        private val used = mutableSetOf<String>()
        private val empty = mutableMapOf<Uuid, String>()

        /** False on a WebView without profiles, and if an old one is left. No settings page may open then. */
        val supported get() = webPageProfilesDeleted && WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)

        /** Must be the first call on a new [webView]. */
        fun openFor(webView: WebView, app: Uuid): ConfigPageProfile {
            ProfileStore.getInstance().deleteEarlier { it.startsWith(PREFIX) && it !in used || it == SIGN_IN_PROFILE }
            val name = empty.remove(app) ?: (PREFIX + Uuid.random())
            used += name
            WebViewCompat.setProfile(webView, name)
            return ConfigPageProfile(app, WebViewCompat.getProfile(webView))
        }
    }
}
