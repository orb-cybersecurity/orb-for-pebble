package coredevices.pebble.services

import co.touchlab.kermit.Logger
import com.russhwolf.settings.Settings
import io.rebble.libpebblecommon.connection.ConnectedPebble
import io.rebble.libpebblecommon.connection.PebbleIdentifier
import io.rebble.libpebblecommon.connection.endpointmanager.LanguagePackInstallState
import io.rebble.libpebblecommon.updates.PendingUpdate
import io.rebble.libpebblecommon.updates.UpdateKind
import io.rebble.libpebblecommon.updates.updateIdentity
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.dropWhile
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.io.files.Path
import kotlinx.io.files.SystemFileSystem
import kotlin.time.Duration.Companion.minutes

/**
 * Remembers which language packs on a watch Orb installed from its list.
 *
 * A watch reports only the locale and the version of a pack, not where it came from. So Orb notes
 * every pack it installs from the list, and only a noted pack counts as one. A pack from a file,
 * from another app or from an Orb version without these notes has none.
 */
class LanguagePackOrigin(private val settings: Settings) {
    private val mutex = Mutex()

    /**
     * To be called once the watch has confirmed the install. If the install fails or never starts,
     * or Orb is gone before the answer, there is no note and Orb leaves the pack alone.
     */
    suspend fun installedFromList(watch: PebbleIdentifier, pack: LanguagePack, severalPacks: Boolean): Unit =
        mutex.withLock {
            val note = note(pack.isoLocal, pack.version)
            // On a watch for one pack, the new one has replaced whatever was noted before.
            val notes = if (severalPacks) notes(watch) - note + note else listOf(note)
            settings.putString(key(watch), notes.takeLast(MAX_NOTES).joinToString(SEPARATOR))
        }

    /**
     * Which pack a file holds is unknown here, so from now on no pack on the watch counts as noted.
     * To be called before the install, which can end after Orb is gone, and again after it, because
     * an install from the list can have ended in between.
     */
    suspend fun installedFromFile(watch: PebbleIdentifier): Unit = mutex.withLock {
        settings.remove(key(watch))
    }

    suspend fun isFromList(watch: PebbleIdentifier, locale: String, version: Int): Boolean =
        mutex.withLock { note(locale, version) in notes(watch) }

    private fun notes(watch: PebbleIdentifier): List<String> =
        settings.getStringOrNull(key(watch))?.split(SEPARATOR).orEmpty()

    private fun note(locale: String, version: Int) = "${canonicalLocale(locale)} $version"

    private fun key(watch: PebbleIdentifier) = "orb.language_packs_from_list.${watch.asString}"

    private companion object {
        const val SEPARATOR = "\n"
        const val MAX_NOTES = 64
    }
}

/**
 * Offers updates only for packs that Orb installed from its list. An answer is needed before
 * a download, a removal or an install. The origin and setting are checked again after the download.
 */
internal class LanguagePackUpdates(
    private val origin: LanguagePackOrigin,
    private val enabled: () -> Boolean,
    private val download: suspend (LanguagePack) -> Path,
    private val authorize: suspend (PendingUpdate, suspend () -> Unit) -> Boolean = { _, _ -> false },
    private val completed: suspend (PendingUpdate) -> Unit = {},
) {
    private val logger = Logger.withTag("LanguagePackUpdates")
    private val attempts = mutableSetOf<String>()

    /** [connected] is the watch as it is now, or null once it is gone. */
    suspend fun update(
        watch: PebbleIdentifier,
        severalPacks: Boolean,
        available: List<LanguagePack>,
        connected: Flow<ConnectedPebble.Language?>,
    ) {
        val current = connected.first() ?: return
        if (!severalPacks) {
            if (!current.isAsItConnected()) return
            val installed = current.installedLanguagePack ?: return
            val update = updateFor(watch, available, installed.isoLocal, installed.version) ?: return
            val request = languageUpdateRequest(watch, installed.isoLocal, installed.version, update, severalPacks)
            if (!authorize(request) { this.update(watch, severalPacks, available, connected) }) return
            if (!attempts.add(request.id)) return
            val path = downloadFor(request, update)
            val now = connected.first()
            if (now == null || !now.isAsItConnected() || !allowed(watch, installed.isoLocal, installed.version)) {
                discard(path)
                attempts.remove(request.id)
                return
            }
            logger.i { "Updating ${installed.isoLocal} v${installed.version} to v${update.version}" }
            now.installLanguagePack(path, update.displayName()) {
                origin.installedFromList(watch, update, severalPacks)
                completed(request)
            }
            return
        }
        val packs = current.listLanguagePacks()
        for (pack in packs.filter { it.hasTranslation }) {
            // Two packs that look the same can't be told apart, and one may be from a file.
            if (packs.count { canonicalLocale(it.locale) == canonicalLocale(pack.locale) && it.version == pack.version } > 1) continue
            val update = updateFor(watch, available, pack.locale, pack.version) ?: continue
            val request = languageUpdateRequest(watch, pack.locale, pack.version, update, severalPacks)
            if (!authorize(request) { this.update(watch, severalPacks, available, connected) }) continue
            if (!attempts.add(request.id)) continue
            val path = downloadFor(request, update)
            val now = connected.first()
            if (now == null || !allowed(watch, pack.locale, pack.version) ||
                now.languagePackInstallState !is LanguagePackInstallState.Idle ||
                now.listLanguagePacks().none { it == pack }) {
                discard(path)
                attempts.remove(request.id)
                return
            }
            logger.i { "Updating ${pack.locale} v${pack.version} to v${update.version}" }
            // The watch adds a same-locale pack to a new slot.
            if (!now.removeLanguagePack(pack)) {
                logger.w { "Couldn't remove ${pack.locale} to update it" }
                discard(path)
                attempts.remove(request.id)
                continue
            }
            // Does nothing if an install the user started while the old pack went away is still running.
            now.installLanguagePack(path, update.displayName(), activate = pack.isActive) {
                origin.installedFromList(watch, update, severalPacks)
                completed(request)
            }
            val stillConnected = withTimeoutOrNull(5.minutes) {
                connected.dropWhile { it?.languagePackInstallState is LanguagePackInstallState.Idle }
                    .first { it == null || it.languagePackInstallState is LanguagePackInstallState.Idle }
            }
            if (stillConnected == null) return
        }
    }

    // Once per pack per process, so a version mismatch between list and pack can't reinstall on every connection.
    private suspend fun updateFor(watch: PebbleIdentifier, available: List<LanguagePack>, locale: String, version: Int) =
        languagePackUpdate(available, locale, version)
            ?.takeIf { allowed(watch, locale, version) }

    private suspend fun allowed(watch: PebbleIdentifier, locale: String, version: Int) =
        enabled() && origin.isFromList(watch, locale, version)

    private suspend fun downloadFor(request: PendingUpdate, pack: LanguagePack): Path = try {
        download(pack)
    } catch (e: Exception) {
        attempts.remove(request.id)
        throw e
    }

    /**
     * A watch for one pack says which one it has only when it connects. After an install in this
     * connection that is out of date, and the pack the user just chose must stay.
     */
    private fun ConnectedPebble.Language.isAsItConnected() =
        languagePackInstallState == LanguagePackInstallState.Idle()

    private fun discard(path: Path) = SystemFileSystem.delete(path, mustExist = false)
}

internal fun languageUpdateRequest(watch: PebbleIdentifier, locale: String, version: Int,
                                   update: LanguagePack, severalPacks: Boolean): PendingUpdate {
    val target = "language:${watch.asString}:${if (severalPacks) canonicalLocale(locale) else "single"}"
    return PendingUpdate(
        id = updateIdentity(target, canonicalLocale(locale), version.toString(), canonicalLocale(update.isoLocal), update.id,
            update.version.toString(), update.sha256),
        target = target, name = update.displayName().take(120), version = update.version.toString(),
        kind = UpdateKind.LanguagePack,
    )
}
