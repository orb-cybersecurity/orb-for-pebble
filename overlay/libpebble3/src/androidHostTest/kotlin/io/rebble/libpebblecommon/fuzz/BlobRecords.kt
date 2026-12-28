package io.rebble.libpebblecommon.fuzz

import coredev.BlobDatabase
import io.rebble.libpebblecommon.LibPebbleConfig
import io.rebble.libpebblecommon.LibPebbleConfigFlow
import io.rebble.libpebblecommon.WatchConfig
import io.rebble.libpebblecommon.database.dao.HealthSettingsEntryRealDao
import io.rebble.libpebblecommon.database.dao.ValueParams
import io.rebble.libpebblecommon.database.entity.ActivityPrefsBlobItem
import io.rebble.libpebblecommon.database.entity.HealthSettingsEntryDao
import io.rebble.libpebblecommon.database.entity.HeartRatePreferencesBlobItem
import io.rebble.libpebblecommon.database.entity.HrmPreferencesBlobItem
import io.rebble.libpebblecommon.database.entity.NotificationAppBlobItem
import io.rebble.libpebblecommon.database.entity.WatchPref
import io.rebble.libpebblecommon.database.entity.asNotificationAppItem
import io.rebble.libpebblecommon.database.entity.asWatchPrefItem
import io.rebble.libpebblecommon.database.entity.watchHasPhoneOwnedParts
import io.rebble.libpebblecommon.metadata.WatchType
import io.rebble.libpebblecommon.packets.ProtocolCapsFlag
import io.rebble.libpebblecommon.packets.blobdb.BlobResponse
import io.rebble.libpebblecommon.services.FirmwareVersion
import io.rebble.libpebblecommon.services.blobdb.DbWrite
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import java.lang.reflect.ParameterizedType
import java.lang.reflect.Proxy
import java.lang.reflect.WildcardType
import kotlin.random.Random
import kotlin.time.Instant

/** A database table that is empty and takes every write. */
internal inline fun <reified T> empty(): T = empty(T::class.java) as T

internal fun empty(table: Class<*>): Any = Proxy.newProxyInstance(table.classLoader, arrayOf(table)) { _, method, _ ->
    val suspending = (method.genericParameterTypes.lastOrNull() as? ParameterizedType)?.takeIf { it.rawType.typeName == "kotlin.coroutines.Continuation" }
    val type = suspending?.actualTypeArguments?.first()?.let { (it as? WildcardType)?.lowerBounds?.firstOrNull() ?: it } ?: method.genericReturnType
    val raw = ((type as? ParameterizedType)?.rawType ?: type).typeName
    when {
        raw == Flow::class.java.name -> emptyFlow<Any>()
        raw == "java.util.List" -> emptyList<Any>()
        // A nullable result has the same type here, and 0 fits it too.
        raw == "java.lang.Integer" || raw == "int" -> 0
        raw == "java.lang.Long" || raw == "long" -> 0L
        raw == "java.lang.Double" -> 0.0
        raw == "java.lang.Boolean" || raw == "boolean" -> false
        else -> null
    }
}

/** What happens to a record that the watch writes into one of its databases. */
internal object BlobRecords {
    private class HealthSettings(table: HealthSettingsEntryDao) : HealthSettingsEntryRealDao, HealthSettingsEntryDao by table {
        override suspend fun handleWrite(write: DbWrite, transport: String, params: ValueParams): BlobResponse.BlobStatus =
            super<HealthSettingsEntryRealDao>.handleWrite(write, transport, params)
    }

    private val healthSettings = HealthSettings(empty())
    private val params = WatchType.entries.map { type ->
        ValueParams(
            platform = type,
            capabilities = ProtocolCapsFlag.entries.toSet(),
            firmwareVersion = FirmwareVersion.from("v4.9.99", isRecovery = false, gitHash = "", timestamp = Instant.DISTANT_PAST, isDualSlot = false, isSlot0 = false)!!,
            libPebbleConfigFlow = LibPebbleConfigFlow(MutableStateFlow(LibPebbleConfig(watchConfig = WatchConfig(enableWatchSettingsSync = true)))),
        )
    }

    /** Every reader gets every record: the key says which one takes it, and a watch picks the key. */
    fun read(write: DbWrite): String {
        val param = params[write.key.size % params.size]
        val app = write.asNotificationAppItem()
        app?.value(param)?.let { watchHasPhoneOwnedParts(it, write.value) }
        val pref = write.asWatchPrefItem(param)
        pref?.value(param)
        val health = runBlocking { healthSettings.handleWrite(write, "fuzz", param) }
        return "${app?.muteState} ${app?.muteExpiration != null} ${pref?.id} $health"
    }

    private val keys = WatchPref.enumeratePrefs().map { it.id } +
        listOf("activityPreferences", "unitsDistance", "hrmPreferences", "heartRatePreferences", "com.example.app", "weatherApp", "")

    fun record(random: Random): DbWrite = DbWrite(
        token = random.nextInt().toUShort(),
        database = BlobDatabase.entries.random(random),
        timestamp = if (random.nextInt(4) == 0) Fuzzer.interesting(random).toUInt() else random.nextInt().toUInt(),
        key = keys.random(random).encodeToByteArray().asUByteArray(),
        value = when (random.nextInt(6)) {
            0 -> random.nextBytes(random.nextInt(8))
            1 -> random.nextBytes(random.nextInt(64))
            2 -> PacketSamples.bytesOf(ActivityPrefsBlobItem(0u, 0u, false, false, false, 0, 0), random)
            3 -> PacketSamples.bytesOf(HeartRatePreferencesBlobItem(0u, 0u, 0u, 0u, 0u, 0u), random)
            4 -> PacketSamples.bytesOf(HrmPreferencesBlobItem(false, 0, true, false, true), random)
            else -> PacketSamples.bytesOf(NotificationAppBlobItem(), random)
        }.asUByteArray(),
        writeType = io.rebble.libpebblecommon.services.blobdb.WriteType.Write,
    )
}
