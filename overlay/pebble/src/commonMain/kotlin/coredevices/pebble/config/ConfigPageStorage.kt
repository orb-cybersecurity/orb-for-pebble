package coredevices.pebble.config

import kotlinx.serialization.json.Json

/** The page's settings writes arrive here, origin and frame checked by the message listener. */
internal const val CONFIG_STORAGE_NAMESPACE = "_OrbConfigStorage"

internal fun configPageMayRestoreStorage(expectedOrigin: String?, currentUrl: String?, mainFrame: Boolean): Boolean =
    mainFrame && expectedOrigin != null && configPageOrigin(currentUrl.orEmpty()) == expectedOrigin

/** One change a settings page made to its `localStorage`. */
internal sealed interface ConfigStorageWrite {
    data class Set(val key: String, val value: String) : ConfigStorageWrite
    data class Remove(val key: String) : ConfigStorageWrite
    data object Clear : ConfigStorageWrite
}

/** Null for anything [configStorageInstallScript] doesn't send. */
internal fun parseConfigStorageWrite(message: String): ConfigStorageWrite? {
    val parts = runCatching { Json.decodeFromString<List<String>>(message) }.getOrNull() ?: return null
    return when {
        parts.size == 3 && parts[0] == "set" -> ConfigStorageWrite.Set(parts[1], parts[2])
        parts.size == 2 && parts[0] == "remove" -> ConfigStorageWrite.Remove(parts[1])
        parts.size == 1 && parts[0] == "clear" -> ConfigStorageWrite.Clear
        else -> null
    }
}

/**
 * Empties the `localStorage` of every host a page of this [visit] comes to, before the page's own
 * scripts run, unless this visit was there before. Whatever is in it then is from another visit.
 *
 * The second line behind the profile each app has for itself: what one app's page left on a host
 * can't reach another app's page there, even if the first one removed the mark of its visit.
 *
 * Nothing to do once [configStorageInstallScript] was here. It has emptied the storage itself, and
 * `localStorage` now stands for the saved settings, which must not go.
 */
internal fun configStorageGuardScript(visit: String): String = """
    (function() {
        if (window !== window.top || window.__localStorageShimmed) return;
        let real;
        try { real = window.localStorage; } catch (e) { return; }
        if (!real) return;
        const VISIT_KEY = '__orb_config_visit', visit = ${Json.encodeToString(visit)};
        const mark = real.getItem(VISIT_KEY);
        if (mark === visit || mark === visit + ' empty') return;
        real.clear();
        real.setItem(VISIT_KEY, visit + ' empty');
    })();
""".trimIndent()

/**
 * Gives the main document of [origin] its saved settings as `localStorage`, and saves each change
 * as the page makes it, so nothing is lost however the page closes.
 *
 * Reads are synchronous, which a message listener can't be, so the page works on the WebView's own
 * storage: filled from [saved] once per [visit], and again for no later page of that visit.
 * [proxyJs] is Core's `localStorage` over `window._localStorage`.
 */
internal fun configStorageInstallScript(origin: String, visit: String, saved: Map<String, String>, proxyJs: String): String = """
    (function() {
        if (window !== window.top || location.origin !== ${Json.encodeToString(origin)}) return;
        if (window.__localStorageShimmed) return;
        let real;
        try { real = window.localStorage; } catch (e) { return; }
        const port = window.$CONFIG_STORAGE_NAMESPACE;
        if (!real || !port) return;
        const VISIT_KEY = '__orb_config_visit', visit = ${Json.encodeToString(visit)};
        if (real.getItem(VISIT_KEY) !== visit) {
            real.clear();
            for (const [key, value] of JSON.parse(${Json.encodeToString(Json.encodeToString(saved.toList().map { listOf(it.first, it.second) }))})) {
                real.setItem(key, value);
            }
            real.setItem(VISIT_KEY, visit);
        }
        const keys = function() {
            const found = [];
            for (let i = 0; i < real.length; i++) {
                if (real.key(i) !== VISIT_KEY) found.push(real.key(i));
            }
            return found;
        };
        const save = function(write) { port.postMessage(JSON.stringify(write)); };
        window._localStorage = {
            getLength: function() { return keys().length; },
            key: function(index) { return keys()[index]; },
            getItem: function(key) { return JSON.stringify(key === VISIT_KEY ? null : real.getItem(key)); },
            setItem: function(key, value) {
                if (key === VISIT_KEY) return;
                real.setItem(key, value);
                save(['set', key, value]);
            },
            removeItem: function(key) {
                if (key === VISIT_KEY) return;
                real.removeItem(key);
                save(['remove', key]);
            },
            clear: function() {
                keys().forEach(function(key) { real.removeItem(key); });
                save(['clear']);
            },
        };
        $proxyJs
    })();
""".trimIndent()
