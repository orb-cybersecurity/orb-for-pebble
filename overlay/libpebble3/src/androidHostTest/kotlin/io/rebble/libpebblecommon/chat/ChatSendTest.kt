package io.rebble.libpebblecommon.chat

import com.russhwolf.settings.MapSettings
import io.rebble.libpebblecommon.LibPebbleConfig
import io.rebble.libpebblecommon.LibPebbleConfigFlow
import io.rebble.libpebblecommon.LibPebbleStrings
import io.rebble.libpebblecommon.LibPebbleStringsFlow
import io.rebble.libpebblecommon.database.entity.AppPrefsEntryDao
import io.rebble.libpebblecommon.database.dao.ChatContactRealDao
import io.rebble.libpebblecommon.database.dao.NotificationAppRealDao
import io.rebble.libpebblecommon.database.dao.TimelineNotificationRealDao
import io.rebble.libpebblecommon.database.entity.ChatContact
import io.rebble.libpebblecommon.database.entity.ChatRepliesEntryDao
import io.rebble.libpebblecommon.di.LibPebbleCoroutineScope
import io.rebble.libpebblecommon.packets.blobdb.TimelineAttribute
import io.rebble.libpebblecommon.packets.blobdb.TimelineItem
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import java.lang.reflect.Proxy
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.uuid.Uuid

/** Text messages cost money: they go only to chosen contacts, and only once Chat is set up. */
class ChatSendTest {
    private val sent = mutableListOf<Pair<String, String>>()
    private val stored = mutableListOf<ChatContact>()
    private var starredRead = false
    private val platform = object : ChatPlatform {
        override val availability = MutableStateFlow(ChatAvailability.Ready)
        override suspend fun send(number: String, text: String): Boolean = sent.add(number to text)
        override suspend fun starredContacts(): List<Pair<String, String>> {
            starredRead = true
            return listOf("Bob" to "+15550002")
        }
    }

    private inline fun <reified T> fake(crossinline answer: (String, Array<Any?>) -> Any? = { name, _ -> error(name) }): T =
        Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, args ->
            answer(method.name, args ?: emptyArray())
        } as T

    @Suppress("UNCHECKED_CAST")
    private fun TestScope.manager() = ChatManager(
        contactDao = fake<ChatContactRealDao> { name, args ->
            when (name) {
                "getAllFlow" -> emptyFlow<List<ChatContact>>()
                "getAll" -> stored.toList()
                "insertOrReplace" -> { stored += args[0] as List<ChatContact> }
                else -> error(name)
            }
        },
        repliesDao = fake<ChatRepliesEntryDao>(),
        appPrefsDao = fake<AppPrefsEntryDao>(),
        notificationAppDao = fake<NotificationAppRealDao>(),
        timelineNotificationDao = fake<TimelineNotificationRealDao>(),
        platform = platform,
        config = LibPebbleConfigFlow(MutableStateFlow(LibPebbleConfig())),
        strings = LibPebbleStringsFlow(MutableStateFlow(LibPebbleStrings())),
        settings = MapSettings(),
        scope = LibPebbleCoroutineScope((backgroundScope as CoroutineScope).coroutineContext),
    )

    private fun message(number: String, text: String) = listOf(
        TimelineItem.Attribute(TimelineAttribute.Title.id, text.encodeToByteArray().toUByteArray()),
        TimelineItem.Attribute(TimelineAttribute.Sender.id, number.encodeToByteArray().toUByteArray()),
    )

    @Test fun onlyAChosenContactGetsAMessage() = runTest {
        stored += ChatContact(Uuid.random(), "Ann", "+15550001", 0)
        val chat = manager()
        assertFalse(chat.sendFromWatch(message("+19005550000", "hi")).success)
        assertEquals(emptyList(), sent)
        assertTrue(chat.sendFromWatch(message("+15550001", "hi")).success)
        assertEquals(listOf("+15550001" to "hi"), sent)
    }

    @Test fun nothingIsSentOrCopiedBeforeChatIsSetUp() = runTest {
        platform.availability.value = ChatAvailability.NeedsPermission
        val chat = manager()
        chat.handlePermissionsGranted()
        runCurrent()
        assertFalse(starredRead)
        stored += ChatContact(Uuid.random(), "Ann", "+15550001", 0)
        assertFalse(chat.sendFromWatch(message("+15550001", "hi")).success)
        assertEquals(emptyList(), sent)

        stored.clear()
        platform.availability.value = ChatAvailability.Ready
        chat.handlePermissionsGranted()
        runCurrent()
        assertEquals(listOf("+15550002"), stored.map { it.number })
    }
}
