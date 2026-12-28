"""Require an answer before replacing installed watch content."""


def apply(parent) -> None:
    replace = parent.replace_literal
    lib = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/"
    pebble = "pebble/src/commonMain/kotlin/coredevices/pebble/"
    locker = lib + "locker/Locker.kt"

    replace(lib + "database/dao/LockerEntryDao.kt", "    @Transaction\n    suspend fun insertOrReplaceAndOrder(entry: LockerEntry, syncLimit: Int) {", """\
    @Transaction
    suspend fun installUpdate(entry: LockerEntry, syncLimit: Int, recordPermissions: suspend () -> Unit) {
        recordPermissions()
        insertOrReplaceAndOrder(entry, syncLimit)
    }

    @Transaction
    suspend fun insertOrReplaceAndOrder(entry: LockerEntry, syncLimit: Int) {""")

    replace(lib + "di/LibPebbleModule.kt", "import io.rebble.libpebblecommon.locker.StaticLockerPBWCache\n", """\
import io.rebble.libpebblecommon.locker.StaticLockerPBWCache
import io.rebble.libpebblecommon.locker.AppUpdateFiles
import io.rebble.libpebblecommon.updates.UpdateConsent
""")
    replace(lib + "di/LibPebbleModule.kt", "                singleOf(::Locker)\n", """\
                singleOf(::UpdateConsent)
                singleOf(::AppUpdateFiles)
                singleOf(::Locker)
""")
    replace(locker, "import kotlinx.coroutines.Dispatchers\n", """\
import io.rebble.libpebblecommon.updates.PendingUpdate
import io.rebble.libpebblecommon.updates.UpdateConsent
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.Dispatchers
""")
    replace(locker, "    private val pluginFileAccess: PluginFileAccess,\n", """\
    private val pluginFileAccess: PluginFileAccess,
    override val updateConsent: UpdateConsent,
    private val updateFiles: AppUpdateFiles,
""")
    replace(locker, ") : LockerApi, AppFileReader {\n", """\
) : LockerApi, AppFileReader {
    private val appUpdateLock = Mutex()

    private suspend fun offerAppUpdate(existing: LockerEntry?, candidate: LockerEntry,
                                       storePermissions: suspend () -> Unit = {}): Boolean {
        val request = appUpdateRequest(existing, candidate)?.copy(
            retryPayload = Json.encodeToString(StoreUpdatePayload(requireNotNull(existing), candidate)),
        ) ?: return false
        updateConsent.offer(request) { installStoreUpdate(requireNotNull(existing), candidate, request, storePermissions) }
        return true
    }

    private suspend fun installStoreUpdate(previous: LockerEntry, candidate: LockerEntry, request: PendingUpdate,
                                           storePermissions: suspend () -> Unit = {}) {
        lockerPBWCache.prepareAcceptedUpdate(candidate, this, request.fileDigest?.let { updateFiles.path(it) }, request.fileDigest) { fetched ->
            appUpdateLock.withLock {
                val current = lockerEntryDao.getEntry(candidate.id) ?: error("Watchapp was removed")
                check(updateConsent.isApproved(request)) {
                    "Watchapp update is no longer approved"
                }
                val approved = candidate.copy(orderIndex = current.orderIndex, active = current.active,
                    grantedPermissions = current.grantedPermissions, watchPermissions = current.watchPermissions,
                    hiddenInLauncher = current.hiddenInLauncher)
                val pbw = PbwApp(fetched)
                val entry = takeAppInfoFromPbw(approved, pbw, publish = false)
                // The last one is this update itself, stored by an attempt that was interrupted.
                check(appUpdateFingerprint(current) in listOf(previous, candidate, entry).map(::appUpdateFingerprint)) {
                    "Installed watchapp changed"
                }
                val requested = pbw.requestedPermissions(companionsOf = entry)
                val oldDigest = acceptedAppDigest(entry)
                try {
                    rememberAppDigest(entry, fetched)
                    lockerPBWCache.cacheUpdate(entry, fetched) {
                        lockerEntryDao.installUpdate(entry, config.value.lockerSyncLimitV2) {
                            storePermissions()
                            permissions.recordRequested(entry.id, requested)
                        }
                    }
                } catch (failure: Throwable) {
                    // Pin a new version's first download for retry. Never repoint the installed version.
                    if (entry.version == current.version) {
                        if (oldDigest == null) settings.remove(digestKey(entry))
                        else settings.putString(digestKey(entry), oldDigest)
                    }
                    throw failure
                }
                updateConsent.installed(request)
            }
        }
    }

    private fun digestKey(app: LockerEntry) = "orb.accepted_app.${app.id}.${app.version}"

    internal fun acceptedAppDigest(app: LockerEntry): String? = settings.getStringOrNull(digestKey(app))

    internal fun rememberAppDigest(app: LockerEntry, path: Path) {
        settings.putString(digestKey(app), appFileDigest(PbwApp(path)))
    }

    internal suspend fun validateDownloadedApp(id: Uuid, version: String, path: Path, expected: String) {
        val selected = lockerEntryDao.getEntry(id) ?: error("Watchapp no longer selected")
        selectedAppFingerprint(selected, version, expected)
        checkDownloadedApp(selected, path)
        rememberAppDigest(selected, path)
    }

    internal suspend fun checkDownloadedApp(app: LockerEntry, path: Path, approvedDigest: String? = null) {
        val pbw = PbwApp(path)
        check(Uuid.parse(pbw.info.uuid) == app.id) { "The downloaded file belongs to a different watchapp" }
        val digest = approvedDigest ?: acceptedAppDigest(app)
        if (!downloadedAppMatches(app, pbw, digest)) {
            offerChangedDownload(app, path)
            error("The file changed. Review the update in Orb. If the accepted file is unavailable, install the app again.")
        }
    }

    internal suspend fun offerChangedDownload(candidate: LockerEntry, path: Path) {
        val previous = lockerEntryDao.getEntry(candidate.id) ?: error("Watchapp was removed")
        val (digest, _) = updateFiles.stage(PbwApp(path))
        val question = requireNotNull(appUpdateRequest(previous, candidate, digest)).copy(
            retryPayload = Json.encodeToString(StoreUpdatePayload(previous, candidate)),
            reinstall = lockerPBWCache.cachedPBWFileForApp(previous.id, previous.version)?.let {
                downloadedAppMatches(previous, PbwApp(it), acceptedAppDigest(previous))
            } != true,
        )
        updateConsent.offer(question) { installStoreUpdate(previous, candidate, question) }
    }

    internal suspend fun checkAppVersion(id: Uuid, version: String, expected: String? = null): String =
        selectedAppFingerprint(lockerEntryDao.getEntry(id), version, expected)

    internal suspend fun publishAppFile(id: Uuid, version: String, expected: String, publish: () -> Unit): Unit =
        appUpdateLock.withLock {
            checkAppVersion(id, version, expected)
            publish()
        }

    private suspend fun resumePendingFileUpdates() {
        for (pending in updateConsent.pending.value.filter { it.target.startsWith("app:") }) {
            val saved = pending.retryPayload?.let { Json.decodeFromString<StoreUpdatePayload>(it) }
            if (saved != null) {
                // After an interruption nobody can say how far it got. Try again repeats all of it.
                updateConsent.rebind(pending) { installStoreUpdate(saved.previous, saved.candidate, pending) }
            } else if (pending.fileDigest != null && pending.installOptions != null) {
                val path = updateFiles.path(pending.fileDigest)
                val options = updateFiles.options(pending)
                updateConsent.rebind(pending) {
                    check(SystemFileSystem.exists(path)) { "The app must be installed again" }
                    val pbw = PbwApp(path)
                    check(appFileDigest(pbw) == pending.fileDigest) { "Watchapp file changed" }
                    check(sideloadApp(pbw, options.loadOnWatch, options.granted, updateConfirmed = true,
                        decisionTime = options.decidedAtMs)) { "Watchapp installation failed" }
                    updateConsent.installed(pending)
                }
            }
        }
        updateFiles.prune(updateConsent.unfinishedFiles())
    }

""")
    replace(locker, "private suspend fun takeAppInfoFromPbw(entry: LockerEntry, pbw: PbwApp): LockerEntry",
            "private suspend fun takeAppInfoFromPbw(entry: LockerEntry, pbw: PbwApp, publish: Boolean = true): LockerEntry")
    replace(locker, "if (patched != entry) lockerEntryDao.insertOrReplaceAndOrder(patched, config.value.lockerSyncLimitV2)",
            "if (publish && patched != entry) lockerEntryDao.insertOrReplaceAndOrder(patched, config.value.lockerSyncLimitV2)")
    replace(locker, "        lockerPBWCache.deleteApp(id)\n        if (!lockerEntry.sideloaded)",
            "        if (!lockerEntry.sideloaded)")
    replace(locker, "        lockerEntryDao.markForDeletion(id)\n", """\
        appUpdateLock.withLock {
            updateConsent.forget("app:$id")
            lockerPBWCache.deleteApp(id)
            lockerEntryDao.markForDeletion(id)
        }
""")
    replace(locker, """\
        if (lockerEntryDao.getEntry(id) == null) {
            deleteAppData(listOf(id))
        } else {
            logger.i { "removeApp: $id was reinstalled while being removed; keeping its data" }
        }
""", """\
        appUpdateLock.withLock {
            if (lockerEntryDao.getEntry(id) == null) {
                deleteAppData(listOf(id))
            } else {
                logger.i { "removeApp: $id was reinstalled while being removed; keeping its data" }
            }
        }
""")
    replace(locker, """\
    internal suspend fun recordAppInfo(appId: Uuid, version: String, pbwPath: Path) {
        val pbw = PbwApp(pbwPath)
        val entry = lockerEntryDao.getEntry(appId)
            ?.let { if (it.version == version) takeAppInfoFromPbw(it, pbw) else it }
        permissions.recordRequested(appId, pbw.requestedPermissions(companionsOf = entry))
    }
""", """\
    internal suspend fun recordAppInfo(appId: Uuid, version: String, pbwPath: Path,
                                       expected: String? = null): Unit = appUpdateLock.withLock {
        val current = lockerEntryDao.getEntry(appId) ?: return@withLock
        if (current.version != version || (expected != null && appUpdateFingerprint(current) != expected)) return@withLock
        val pbw = PbwApp(pbwPath)
        val entry = takeAppInfoFromPbw(current, pbw)
        permissions.recordRequested(appId, pbw.requestedPermissions(companionsOf = entry))
    }
""")
    replace(locker, "override suspend fun addAppToLocker(app: io.rebble.libpebblecommon.web.LockerEntry, granted: Map<String, Boolean?>) {", "override suspend fun addAppToLocker(app: io.rebble.libpebblecommon.web.LockerEntry, granted: Map<String, Boolean?>): Unit = appUpdateLock.withLock {")
    replace(locker, """\
        lockerEntryDao.insertOrReplaceAndOrder(app.asEntity(orderIndex), config.value.lockerSyncLimitV2)
        recordRequestedPermissions(listOf(app), changed = setOf(Uuid.parse(app.uuid)))
""", """\
        val candidate = app.asEntity(orderIndex)
        val existing = lockerEntryDao.getEntry(candidate.id)
        val decisionTime = clock.now().toEpochMilliseconds()
        if (offerAppUpdate(existing, candidate) {
                app.requestedPermissions()?.let { permissions.recordRequested(candidate.id, it) }
                permissions.mergePermissionDecisions(candidate.id, updatePermissionAnswers(granted, decisionTime))
            }) return@withLock
        lockerEntryDao.insertOrReplaceAndOrder(candidate, config.value.lockerSyncLimitV2)
        appUpdateRequest(existing, candidate)?.let { updateConsent.installed(it) }
        recordRequestedPermissions(listOf(app), changed = setOf(Uuid.parse(app.uuid)))
""")
    replace(locker, """\
        // Before the apps exist, so none starts without the answers the user already gave.
        mergeDecisions(permissions)
        lockerEntryDao.insertOrReplaceAndOrder(apps.map { app ->
            val orderIndex = orderIndexForInsert(AppType.fromString(app.type) ?: AppType.Watchface)
            app.asEntity(orderIndex)
        }, config.value.lockerSyncLimitV2)
        recordRequestedPermissions(apps, changed = apps.map { Uuid.parse(it.uuid) }.toSet())
""", """\
        for (app in apps) appUpdateLock.withLock {
            val candidate = app.asEntity(orderIndexForInsert(AppType.fromString(app.type) ?: AppType.Watchface))
            val existing = lockerEntryDao.getEntry(candidate.id)
            if (offerAppUpdate(existing, candidate) {
                    permissions[candidate.id]?.let { this.permissions.mergePermissionDecisions(candidate.id, it) }
                    app.requestedPermissions()?.let { this.permissions.recordRequested(candidate.id, it) }
                }) return@withLock
            permissions[candidate.id]?.let { this.permissions.mergePermissionDecisions(candidate.id, it) }
            lockerEntryDao.insertOrReplaceAndOrder(candidate, config.value.lockerSyncLimitV2)
            appUpdateRequest(existing, candidate)?.let { updateConsent.installed(it) }
            recordRequestedPermissions(listOf(app), changed = setOf(candidate.id))
        }
""")
    replace(locker, "    suspend fun update(locker: LockerModelWrapper) {", "    suspend fun update(locker: LockerModelWrapper): Unit = appUpdateLock.withLock {")
    replace(locker, "        mergeDecisions(locker.permissions)\n", "        val deferredUpdates = mutableSetOf<Uuid>()\n")
    replace(locker, """\
                if (newWithExistingLocalProps != existing && !existing.sideloaded) {
                    newWithExistingLocalProps
""", """\
                if (newWithExistingLocalProps != existing && !existing.sideloaded) {
                    if (offerAppUpdate(existing, newWithExistingLocalProps)) {
                        deferredUpdates += existing.id
                        null
                    } else {
                        appUpdateRequest(existing, newWithExistingLocalProps)?.let { updateConsent.installed(it) }
                        newWithExistingLocalProps
                    }
""")
    replace(locker, "        lockerEntryDao.insertOrReplaceAndOrder(toInsert, config.value.lockerSyncLimitV2)\n", """\
        mergeDecisions(locker.permissions.filterKeys { it !in deferredUpdates })
        lockerEntryDao.insertOrReplaceAndOrder(toInsert, config.value.lockerSyncLimitV2)
""")
    replace(locker, "id !in sideloaded && id !in locker.failedToFetchUuids", "id !in sideloaded && id !in locker.failedToFetchUuids && id !in deferredUpdates")
    replace(locker, "            appPermissionDao.deleteByAppUuid(id)\n", """\
            updateConsent.forget("app:$id")
            updateFiles.prune(updateConsent.unfinishedFiles())
            appPermissionDao.deleteByAppUuid(id)
""")
    replace(locker, """\
        val entries = lockerEntryDao.getAllBasicInfo()
        lockerPBWCache.cleanupCache(entries)
""", """\
        val waiting = updateConsent.pending.value.map { it.target }.toSet()
        val entries = lockerEntryDao.getAllBasicInfo().filterNot { "app:${it.id}" in waiting }
        lockerPBWCache.cleanupCache(entries)
""")

    replace(lib + "connection/LibPebble.kt", "public interface LockerApi {\n", "public interface LockerApi {\n    public val updateConsent: io.rebble.libpebblecommon.updates.UpdateConsent\n")
    replace(lib + "connection/FakeLibPebble.kt", "public class FakeLibPebble : LibPebble {\n", """\
public class FakeLibPebble : LibPebble {
    override val updateConsent: io.rebble.libpebblecommon.updates.UpdateConsent by lazy {
        io.rebble.libpebblecommon.updates.UpdateConsent(com.russhwolf.settings.Settings())
    }
""")
    replace(pebble + "watchModule.kt", "    single<Weather> { get<LibPebble>() }\n", """\
    single<Weather> { get<LibPebble>() }
    single { get<LibPebble>().updateConsent }
""")
    replace(lib + "connection/LibPebble.kt", "granted: Map<String, Boolean?> = emptyMap()): Boolean", "granted: Map<String, Boolean?> = emptyMap(), updateConfirmed: Boolean = false): Boolean")
    replace(lib + "connection/FakeLibPebble.kt", "override suspend fun sideloadApp(pbwPath: Path, loadOnWatch: Boolean, granted: Map<String, Boolean?>): Boolean", "override suspend fun sideloadApp(pbwPath: Path, loadOnWatch: Boolean, granted: Map<String, Boolean?>, updateConfirmed: Boolean): Boolean")
    replace(locker, "override suspend fun sideloadApp(pbwPath: Path, loadOnWatch: Boolean, granted: Map<String, Boolean?>): Boolean", "override suspend fun sideloadApp(pbwPath: Path, loadOnWatch: Boolean, granted: Map<String, Boolean?>, updateConfirmed: Boolean): Boolean")
    replace(locker, "sideloadApp(pbwApp = PbwApp(pbwPath), loadOnWatch = loadOnWatch, granted = granted)", "sideloadApp(pbwApp = PbwApp(pbwPath), loadOnWatch = loadOnWatch, granted = granted, updateConfirmed = updateConfirmed)")
    replace(locker, "internal suspend fun sideloadApp(pbwApp: PbwApp, loadOnWatch: Boolean, granted: Map<String, Boolean?> = emptyMap()): Boolean {", "internal suspend fun sideloadApp(pbwApp: PbwApp, loadOnWatch: Boolean, granted: Map<String, Boolean?> = emptyMap(), updateConfirmed: Boolean = false, decisionTime: Long = clock.now().toEpochMilliseconds()): Boolean = appUpdateLock.withLock {")
    replace(locker, "        lockerPBWCache.deleteApp(lockerEntry.id)  // Clear old version(s) if re-sideloading\n", """\
        val installed = lockerEntryDao.getEntry(lockerEntry.id)
        if (installed != null && acceptedAppDigest(installed) == null) {
            lockerPBWCache.cachedPBWFileForApp(installed.id, installed.version)?.let { rememberAppDigest(installed, it) }
        }
        var installFile = pbwApp
        if (installed != null && !installed.systemApp && !updateConfirmed &&\n            acceptedAppDigest(installed) != appFileDigest(pbwApp)) {
            val (digest, staged) = updateFiles.stage(pbwApp)
            installFile = PbwApp(staged)
            check(installFile.info.uuid == pbwApp.info.uuid && installFile.info.versionLabel == pbwApp.info.versionLabel)
            val request = requireNotNull(appUpdateRequest(installed, lockerEntry, digest,
                Json.encodeToString(SideloadUpdateOptions(loadOnWatch, granted, decisionTime))))
            updateConsent.offer(request) {
                check(appFileDigest(PbwApp(staged)) == digest) { "Watchapp file changed" }
                check(sideloadApp(PbwApp(staged), loadOnWatch, granted, updateConfirmed = true,
                    decisionTime = decisionTime)) { "Watchapp installation failed" }
                updateConsent.installed(request)
            }
            updateFiles.prune(updateConsent.unfinishedFiles())
            return@withLock true
        }
""")
    replace(locker, "        pbwApp.source().buffered().use {\n", "        installFile.source().buffered().use {\n")
    replace(locker, "        permissions.setDecisions(lockerEntry.id, granted)\n", """\
        if (installed == null) permissions.setDecisions(lockerEntry.id, granted)
        else permissions.mergePermissionDecisions(lockerEntry.id, updatePermissionAnswers(granted, decisionTime))
        updateFiles.prune(updateConsent.unfinishedFiles())
""")
    replace(locker, "        return try {\n            withTimeout(40.seconds)", "        return@withLock try {\n            withTimeout(40.seconds)")
    replace(locker, "            lockerPBWCache.init()\n", "            lockerPBWCache.init()\n            resumePendingFileUpdates()\n")
    replace(locker, """\
    suspend fun getPBWFileForApp(appId: Uuid, version: String, locker: Locker): Path {
        val pbwPath = pathForApp(appId, version)
""", """\
    suspend fun getPBWFileForApp(appId: Uuid, version: String, locker: Locker): Path {
        val selectedFingerprint = locker.checkAppVersion(appId, version)
        val pbwPath = pathForApp(appId, version)
""")
    replace(locker, """\
            // Delete any other cached versions for this app
            deleteApp(appId)
            val fetched = handleCacheMiss(appId, version, locker) ?: error("Failed to find PBW file for app $appId")
""", """\
            val fetched = handleCacheMiss(appId, version, locker) ?: error("Failed to find PBW file for app $appId")
            try {
                locker.publishAppFile(appId, version, selectedFingerprint) {
                    SystemFileSystem.atomicMove(fetched, pbwPath)
                    deleteOtherVersions(appId, version)
                }
""")
    replace(locker, "locker.recordAppInfo(appId, version, fetched)", "locker.recordAppInfo(appId, version, pbwPath, selectedFingerprint)")
    replace(locker, """\
            fetched
        }
    }

    fun cachedPBWFileForApp""", """\
                pbwPath
            } finally {
                SystemFileSystem.delete(fetched, mustExist = false)
            }
        }
    }

    fun cachedPBWFileForApp""")
    replace(locker, "    fun cachedPBWFileForApp(appId: Uuid, version: String): Path? =\n", """\
    private fun deleteOtherVersions(appId: Uuid, version: String) {
        val keep = pathForApp(appId, version)
        SystemFileSystem.list(cacheDir).filter { it.name.startsWith("${appId}_") && it != keep }.forEach {
            SystemFileSystem.delete(it, mustExist = false)
        }
        SystemFileSystem.delete(pkjsPathForApp(appId), mustExist = false)
    }

    fun cachedPBWFileForApp(appId: Uuid, version: String): Path? =
""")
    replace(locker, """\
        logger.d { "handleCacheMiss: $appId" }
        val pbwPath = pathForApp(appId, version)
        val pbwUrl = locker.getApp(appId)?.appstoreData?.pbwLink ?: return null
""", """\
        logger.d { "handleCacheMiss: $appId" }
        val pbwPath = temporaryPbwPath()
        val app = locker.getApp(appId)?.takeIf { it.version == version } ?: return null
        val pbwUrl = app.appstoreData?.pbwLink ?: return null
        var complete = false
""")
    replace(locker, """\
                logger.d { "Successfully fetched pbw to: $pbwPath" }
                pbwPath
""", """\
                logger.d { "Successfully fetched pbw to: $pbwPath" }
                complete = true
                pbwPath
""")
    replace(locker, """\
            logger.w { "Timeout fetching pbw" }
            null
        }
""", """\
            logger.w { "Timeout fetching pbw" }
            null
        } finally {
            if (!complete) SystemFileSystem.delete(pbwPath, mustExist = false)
        }
""")
    replace(locker, "    protected fun pathForApp(appId: Uuid, version: String): Path {\n", """\
    protected fun temporaryPbwPath(): Path {
        SystemFileSystem.createDirectories(cacheDir, false)
        return Path(cacheDir, "download-${Uuid.random()}.pbw")
    }

    protected fun pathForApp(appId: Uuid, version: String): Path {
""")

    screen = pebble + "ui/LockerScreen.kt"
    replace(screen, "fun install(path: Path, granted: Map<String, Boolean?>) =\n            GlobalScope.launch { libPebble.sideloadApp(path, granted = granted) }", "fun install(path: Path, granted: Map<String, Boolean?>, updateConfirmed: Boolean = false) =\n            GlobalScope.launch { libPebble.sideloadApp(path, granted = granted, updateConfirmed = updateConfirmed) }")
    replace(screen, "suspend fun reviewAndInstall(path: Path) {", "suspend fun reviewAndInstall(path: Path, updateConfirmed: Boolean = false) {")
    replace(screen, "if (review == null) install(path, emptyMap()) else sideloadReview = PendingSideload(path, review)", "if (review == null) install(path, emptyMap(), updateConfirmed) else sideloadReview = PendingSideload(path, review, updateConfirmed)")
    replace(screen, "fun sideload(path: Path) {", "fun sideload(path: Path, updateConfirmed: Boolean = false) {")
    replace(screen, "if (replaced == null) reviewAndInstall(path) else sideloadReplacing = path to replaced", "if (replaced == null) reviewAndInstall(path, updateConfirmed) else sideloadReplacing = path to replaced")
    replace(screen, "if (granted != null) install(pending.path, granted)", "if (granted != null) install(pending.path, granted, pending.updateConfirmed)")
    replace(screen, "if (deepLinks.consumePendingAppSideload(path)) sideload(path)", "if (deepLinks.consumePendingAppSideload(path)) sideload(path, updateConfirmed = true)")
    replace(screen, "private data class PendingSideload(val path: Path, val review: InstallReview)", "private data class PendingSideload(val path: Path, val review: InstallReview, val updateConfirmed: Boolean = false)")

    repository = pebble + "services/LanguagePackRepository.kt"
    replace(repository, "    private val coreConfig: coredevices.util.CoreConfigFlow,\n", "    private val coreConfig: coredevices.util.CoreConfigFlow,\n    private val updateConsent: io.rebble.libpebblecommon.updates.UpdateConsent,\n")
    replace(repository, "LanguagePackUpdates(origin, { coreConfig.value.autoUpdateLanguagePacks }, ::prepareDownload)", "LanguagePackUpdates(origin, { coreConfig.value.autoUpdateLanguagePacks }, ::prepareDownload, updateConsent::offer, updateConsent::installed)")
    strings = "pebble/src/commonMain/composeResources/values/strings.xml"
    replace(strings, ">Update Language Packs Automatically</string>", ">Check for Language Pack Updates</string>")
    replace(strings, ">Install new versions of packs you chose from the list. Installing a pack from a file ends this for the watch.</string>", ">Offer new versions of packs from the list. Each update needs your approval.</string>")

    replace(lib + "database/entity/LockerEntry.kt", "    val sideloadeTimestamp: MillisecondInstant? = null,", "    @kotlinx.serialization.Transient val sideloadeTimestamp: MillisecondInstant? = null,")
    replace(lib + "database/entity/LockerEntry.kt", "internal data class LockerEntry(", "@Serializable\ninternal data class LockerEntry(")
    replace(lib + "database/entity/LockerEntry.kt", "internal data class LockerEntryAppstoreData internal constructor(", "@Serializable\ninternal data class LockerEntryAppstoreData internal constructor(")
    replace(locker, "        // A plugin-only pbw never reaches the watch.", "        lockerPBWCache.cachedPBWFileForApp(lockerEntry.id, lockerEntry.version)?.let { rememberAppDigest(lockerEntry, it) }\n        // A plugin-only pbw never reaches the watch.")
    replace(locker, "            pbwPath\n        } else {\n            val fetched = handleCacheMiss", "            locker.validateDownloadedApp(appId, version, pbwPath, selectedFingerprint)\n            pbwPath\n        } else {\n            val fetched = handleCacheMiss")
    replace(locker, "                locker.publishAppFile(appId, version, selectedFingerprint) {", "                locker.validateDownloadedApp(appId, version, fetched, selectedFingerprint)\n                locker.publishAppFile(appId, version, selectedFingerprint) {")
    replace(locker, "        val pbwUrl = app.appstoreData?.pbwLink ?: return null", "        return download(app, pbwPath)\n    }\n\n    override suspend fun download(app: LockerEntry, pbwPath: Path): Path? {\n        val pbwUrl = app.appstoreData?.pbwLink ?: return null")
    replace(locker, "    protected abstract suspend fun handleCacheMiss", """    protected open suspend fun download(app: LockerEntry, pbwPath: Path): Path? = null

    suspend fun prepareAcceptedUpdate(app: LockerEntry, locker: Locker, staged: Path? = null, digest: String? = null,
        publish: suspend (Path) -> Unit = { path ->
            locker.rememberAppDigest(app, path)
            cacheUpdate(app, path) {}
        }) {
        val temporary = temporaryPbwPath()
        try {
            if (staged == null) {
                download(app, temporary) ?: error("Watchapp download failed")
            } else {
                // Keep the approved file available for another attempt until publication succeeds.
                SystemFileSystem.source(staged).buffered().use { source ->
                    SystemFileSystem.sink(temporary).use { sink -> source.transferTo(sink) }
                }
            }
            locker.checkDownloadedApp(app, temporary, digest)
            publish(temporary)
        } finally {
            discardTemporaryPbw(temporary)
        }
    }

    private fun discardTemporaryPbw(path: Path) {
        try {
            SystemFileSystem.delete(path, mustExist = false)
        } catch (_: IOException) {
            // Cleanup cannot undo a committed update.
        }
    }

    suspend fun cacheUpdate(app: LockerEntry, fetched: Path, commit: suspend () -> Unit) {
        val target = pathForApp(app.id, app.version)
        // A different PBW can share the installed version and hence its cache path.
        val backup = if (SystemFileSystem.metadataOrNull(target)?.isRegularFile == true) temporaryPbwPath() else null
        if (backup != null) SystemFileSystem.source(target).buffered().use { source ->
            // A copy: the installed file stays in its place until the new one replaces it in one step.
            SystemFileSystem.sink(backup).use { sink -> source.transferTo(sink) }
        }
        try {
            SystemFileSystem.delete(pkjsPathForApp(app.id), mustExist = false)
            SystemFileSystem.atomicMove(fetched, target)
            withContext(kotlinx.coroutines.NonCancellable) { commit() }
        } catch (failure: Throwable) {
            if (backup != null) SystemFileSystem.atomicMove(backup, target)
            else if (!SystemFileSystem.exists(fetched)) SystemFileSystem.delete(target, mustExist = false)
            throw failure
        }
        if (backup != null) discardTemporaryPbw(backup)
    }

    protected abstract suspend fun handleCacheMiss""")
    replace(locker, """        SystemFileSystem.sink(targetPath).use { sink ->
            source.transferTo(sink)
        }""", """        val temporary = temporaryPbwPath()
        try {
            SystemFileSystem.sink(temporary).use { sink -> source.transferTo(sink) }
            SystemFileSystem.atomicMove(temporary, targetPath)
            SystemFileSystem.delete(pkjsPathForApp(appId), mustExist = false)
        } finally {
            SystemFileSystem.delete(temporary, mustExist = false)
        }""")
