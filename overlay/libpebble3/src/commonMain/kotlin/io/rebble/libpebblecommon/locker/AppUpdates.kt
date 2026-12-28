package io.rebble.libpebblecommon.locker

import io.rebble.libpebblecommon.connection.AppContext
import io.rebble.libpebblecommon.database.entity.LockerEntry
import io.rebble.libpebblecommon.disk.pbw.PbwApp
import io.rebble.libpebblecommon.permissions.PermissionDecisionRecord
import io.rebble.libpebblecommon.updates.PendingUpdate
import io.rebble.libpebblecommon.updates.UpdateKind
import io.rebble.libpebblecommon.updates.updateIdentity
import kotlinx.io.buffered
import kotlinx.io.files.Path
import kotlinx.io.files.SystemFileSystem
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okio.HashingSink
import okio.blackholeSink
import okio.buffer
import kotlin.uuid.Uuid

internal fun appUpdateFingerprint(app: LockerEntry): String = updateIdentity(
    app.id.toString(), app.title, app.version, app.pbwVersionCode, app.appstoreData?.pbwLink.orEmpty(),
    app.appstoreData?.sourceLink.orEmpty(), app.appstoreData?.storeId.orEmpty(),
    app.sideloaded.toString(), app.type, app.manifestVersion.toString(), app.pluginManifest.orEmpty(),
    app.configPage.orEmpty(), Json.encodeToString(app.capabilities.orEmpty().sorted()),
    Json.encodeToString(app.androidCompanion), Json.encodeToString(app.iosCompanion),
    Json.encodeToString(app.platforms.sortedBy { it.name }.map {
        listOf(it.name, it.sdkVersion, it.processInfoFlags.toString(), it.pbwIconResourceId.toString())
    }),
)

internal fun selectedAppFingerprint(app: LockerEntry?, version: String, expected: String? = null): String {
    check(app != null && app.version == version) { "Watchapp version is no longer selected" }
    val fingerprint = appUpdateFingerprint(app)
    check(expected == null || fingerprint == expected) { "Watchapp update changed during download" }
    return fingerprint
}

internal fun appUpdateRequest(existing: LockerEntry?, candidate: LockerEntry, digest: String? = null,
                              options: String? = null): PendingUpdate? {
    if (existing == null || existing.systemApp) return null
    if (digest == null && appUpdateFingerprint(existing) == appUpdateFingerprint(candidate)) return null
    val optionIdentity = options?.let {
        Json.encodeToString(Json.decodeFromString<SideloadUpdateOptions>(it).copy(decidedAtMs = 0))
    }.orEmpty()
    return PendingUpdate(
        id = updateIdentity("app", appUpdateFingerprint(existing), appUpdateFingerprint(candidate), digest.orEmpty(), optionIdentity),
        target = "app:${candidate.id}", name = candidate.title.take(120), version = candidate.version.take(80),
        kind = if (candidate.type == "watchface") UpdateKind.Watchface else UpdateKind.Watchapp,
        fileDigest = digest, installOptions = options,
    )
}

@Serializable
internal data class SideloadUpdateOptions(val loadOnWatch: Boolean, val granted: Map<String, Boolean?>, val decidedAtMs: Long)

internal fun updatePermissionAnswers(granted: Map<String, Boolean?>, decidedAtMs: Long): Map<String, PermissionDecisionRecord> =
    granted.mapNotNull { (key, answer) -> answer?.let { key to PermissionDecisionRecord(it, decidedAtMs) } }.toMap()

/** Files waiting for an answer live outside the ordinary, replaceable PBW cache. */
internal class AppUpdateFiles(context: AppContext) {
    private val directory = Path(getLockerPBWCacheDirectory(context), "updates")

    fun path(digest: String): Path {
        require(digest.matches(Regex("[0-9a-f]{64}")))
        return Path(directory, "$digest.pbw")
    }

    fun stage(pbw: PbwApp): Pair<String, Path> {
        SystemFileSystem.createDirectories(directory)
        val temporary = Path(directory, "${Uuid.random()}.tmp")
        val hashing = HashingSink.sha256(blackholeSink())
        try {
            hashing.buffer().use { hash ->
                SystemFileSystem.sink(temporary).buffered().use { target ->
                    pbw.source().buffered().use { source ->
                        val bytes = ByteArray(8192)
                        var size = 0L
                        while (true) {
                            val count = source.readAtMostTo(bytes)
                            if (count < 0) break
                            size += count
                            require(size <= MAX_FILE_BYTES) { "Watchapp file is too large" }
                            hash.write(bytes, 0, count)
                            target.write(bytes, 0, count)
                        }
                    }
                }
            }
            val digest = hashing.hash.hex()
            val target = path(digest)
            SystemFileSystem.atomicMove(temporary, target)
            return digest to target
        } finally {
            SystemFileSystem.delete(temporary, mustExist = false)
        }
    }

    fun prune(pending: List<PendingUpdate>) {
        if (!SystemFileSystem.exists(directory)) return
        val keep = pending.mapNotNull { it.fileDigest }.map { "$it.pbw" }.toSet()
        SystemFileSystem.list(directory).filter { it.name !in keep }.forEach {
            SystemFileSystem.delete(it, mustExist = false)
        }
    }

    fun options(pending: PendingUpdate): SideloadUpdateOptions =
        Json.decodeFromString(requireNotNull(pending.installOptions))

    private companion object { const val MAX_FILE_BYTES = 32L * 1024 * 1024 }
}


/** A store's display metadata is independent of the PBW metadata. */
internal fun downloadedAppMatches(app: LockerEntry, pbw: PbwApp, digest: String? = null): Boolean =
    Uuid.parse(pbw.info.uuid) == app.id && (digest == null || appFileDigest(pbw) == digest)

internal fun appFileDigest(pbw: PbwApp): String {
    val hashing = HashingSink.sha256(blackholeSink())
    hashing.buffer().use { sink ->
        pbw.source().buffered().use { source ->
            val bytes = ByteArray(8192)
            while (true) {
                val count = source.readAtMostTo(bytes)
                if (count < 0) break
                sink.write(bytes, 0, count)
            }
        }
    }
    return hashing.hash.hex()
}

@Serializable
internal data class StoreUpdatePayload(val previous: LockerEntry, val candidate: LockerEntry)
