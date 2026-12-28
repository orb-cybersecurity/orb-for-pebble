package io.rebble.libpebblecommon.updates

import com.russhwolf.settings.Settings
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okio.ByteString.Companion.encodeUtf8

@Serializable
public enum class UpdateKind { Watchapp, Watchface, LanguagePack }

@Serializable
public data class PendingUpdate(
    public val id: String,
    public val target: String,
    public val name: String,
    public val version: String,
    public val kind: UpdateKind,
    public val fileDigest: String? = null,
    public val installOptions: String? = null,
    public val retryPayload: String? = null,
    public val reinstall: Boolean = false,
)

public fun updateIdentity(vararg parts: String): String =
    Json.encodeToString(parts.toList()).encodeUtf8().sha256().hex()

/** Decisions belong to an exact candidate and survive a restart. */
public class UpdateConsent(private val settings: Settings) {
    private val mutex = Mutex()
    private var records = load()
    private val actions = mutableMapOf<String, suspend () -> Unit>()
    private val running = mutableSetOf<String>()
    private val _pending = MutableStateFlow(waiting())
    public val pending: StateFlow<List<PendingUpdate>> = _pending.asStateFlow()
    private val _approved = MutableStateFlow(approvedIds())
    public val approved: StateFlow<Set<String>> = _approved.asStateFlow()

    private fun approvedIds() = records.filter { it.answer == Answer.Approved }.map { it.update.id }.toSet()

    internal suspend fun isApproved(update: PendingUpdate): Boolean = mutex.withLock {
        records.any { it.answer == Answer.Approved && it.update.sameCandidate(update) }
    }

    public suspend fun rebind(update: PendingUpdate, install: suspend () -> Unit): Unit = mutex.withLock {
        if (records.any { it.update == update && it.answer != Answer.Installed }) actions[update.id] = install
    }

    /** Returns true only when this exact update has an answer allowing it. */
    public suspend fun offer(update: PendingUpdate, install: suspend () -> Unit): Boolean = mutex.withLock {
        val saved = records.firstOrNull { it.update.id == update.id }
        actions[update.id] = install
        if (saved != null && saved.update.sameCandidate(update) && saved.answer == Answer.Approved) return@withLock true
        records = records.filterNot { it.update.target == update.target && it.update.id != update.id && it.answer != Answer.Installed }
        actions.keys.retainAll(records.map { it.update.id }.toSet())
        if (saved == null || saved.update != update) {
            if (records.size >= MAX_RECORDS) {
                records = records.filterNot { it.answer == Answer.Installed }.takeLast(MAX_RECORDS - 1)
            }
            records = records.filterNot { it.update.id == update.id } + Record(update,
                saved?.takeIf { it.update.sameCandidate(update) }?.answer ?: Answer.Waiting)
        }
        actions[update.id] = install
        save()
        false
    }

    /** A button must answer the same candidate that it displayed. */
    public suspend fun approve(expected: PendingUpdate): Boolean {
        val action = mutex.withLock {
            val record = records.firstOrNull { it.update == expected } ?: return false
            if (record.answer == Answer.Installed || !running.add(expected.id)) return false
            records = records.map { if (it.update == expected) it.copy(answer = Answer.Approved) else it }
            save()
            actions[expected.id]
        }
        try {
            if (action == null) return false
            action.invoke()
        } finally {
            mutex.withLock { running.remove(expected.id) }
        }
        return true
    }

    public suspend fun defer(expected: PendingUpdate): Unit = mutex.withLock {
        records = records.map {
            if (it.update == expected && it.answer != Answer.Approved && it.answer != Answer.Installed) {
                it.copy(answer = Answer.Deferred)
            } else it
        }
        save()
    }

    public suspend fun installed(update: PendingUpdate): Unit = mutex.withLock {
        records = records.filterNot { it.update.sameCandidate(update) && it.answer == Answer.Approved }
        actions.remove(update.id)
        save()
    }

    public suspend fun forget(target: String): Unit = mutex.withLock {
        val removed = records.filter { it.update.target == target }.map { it.update.id }.toSet()
        records = records.filterNot { it.update.target == target }
        actions.keys.removeAll(removed)
        save()
    }

    public suspend fun unfinishedFiles(): List<PendingUpdate> = mutex.withLock {
        records.filter { it.answer != Answer.Installed && it.update.fileDigest != null }.map { it.update }
    }

    private fun waiting(): List<PendingUpdate> = records.filter {
        it.answer != Answer.Installed && !(it.update.kind == UpdateKind.LanguagePack && it.answer == Answer.Deferred)
    }.map { it.update }

    private fun PendingUpdate.sameCandidate(other: PendingUpdate): Boolean =
        id == other.id && target == other.target && kind == other.kind &&
            fileDigest == other.fileDigest

    private fun save() {
        settings.putString(KEY, Json.encodeToString(records.filter { it.update.kind != UpdateKind.LanguagePack || it.answer == Answer.Deferred }))
        _pending.value = waiting()
        _approved.value = approvedIds()
    }

    private fun load(): List<Record> = runCatching {
        val text = settings.getStringOrNull(KEY) ?: return emptyList()
        require(text.length <= MAX_STORED_CHARS)
        Json.decodeFromString<List<Record>>(text).filter { it.answer != Answer.Installed &&
            (it.update.kind != UpdateKind.LanguagePack || it.answer == Answer.Deferred) }.takeLast(MAX_RECORDS)
    }.getOrDefault(emptyList())

    @Serializable private data class Record(val update: PendingUpdate, val answer: Answer = Answer.Waiting)
    @Serializable private enum class Answer { Waiting, Deferred, Approved, Installed }

    private companion object {
        const val KEY = "orb.update_decisions"
        const val MAX_RECORDS = 512
        const val MAX_STORED_CHARS = 1_048_576
    }
}
