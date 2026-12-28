package io.rebble.libpebblecommon.js

import android.webkit.WebView

/**
 * What every WebView in Orb is set to before it loads anything, whatever it shows. Each place that
 * creates a WebView calls this, so that none of them rests on what the installed WebView or a
 * library takes as its default.
 *
 * Web content can open no `file:` and no `content:` address, so it can't reach the files on the
 * phone or a content provider by itself. What ships in the APK under `file:///android_asset/` stays
 * readable; the start page of the script runner is there. A file the user picks for a settings page
 * or a plugin still reaches it, because Android's file picker and Orb hand it over.
 *
 * No address goes to Safe Browsing. The manifest says so for the whole app, and a value set on one
 * view counts for more than the manifest, so each view says it too.
 */
@Suppress("DEPRECATION")
public fun WebView.applyOrbSettings() {
    settings.allowFileAccess = false
    settings.allowContentAccess = false
    settings.allowFileAccessFromFileURLs = false
    settings.allowUniversalAccessFromFileURLs = false
    settings.safeBrowsingEnabled = false
}
