package io.rebble.libpebblecommon.js

import io.rebble.libpebblecommon.LibPebbleConfig
import io.rebble.libpebblecommon.LibPebbleStrings
import io.rebble.libpebblecommon.LibPebbleStringsFlow
import io.rebble.libpebblecommon.WatchConfigFlow
import io.rebble.libpebblecommon.database.dao.TimelineNotificationRealDao
import io.rebble.libpebblecommon.database.dao.TimelinePinRealDao
import io.rebble.libpebblecommon.database.dao.TimelineReminderRealDao
import io.rebble.libpebblecommon.database.entity.TimelinePin
import io.rebble.libpebblecommon.permissions.APP
import io.rebble.libpebblecommon.permissions.FakePermissionDao
import io.rebble.libpebblecommon.permissions.permissions
import io.rebble.libpebblecommon.plugin.PluginPermissions
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import java.lang.reflect.Proxy
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.uuid.Uuid

/** Pins and notifications, however a script brings them: by a call, or as a request to the timeline's address. */
class TimelineLimitsTest {
    private val pins = mutableListOf<TimelinePin>()
    private val gone = mutableListOf<Uuid>()
    private var reminders = 0
    private var notifications = 0

    private inline fun <reified T> dao(crossinline answer: (String, Array<Any?>) -> Any?): T =
        Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, args -> answer(method.name, args ?: emptyArray()) } as T

    private suspend fun timeline(): RemoteTimelineEmulator {
        val permissions = permissions(FakePermissionDao())
        permissions.setDecisions(APP, mapOf(PluginPermissions.TIMELINE to true, PluginPermissions.SHOW_NOTIFICATIONS to true))
        return RemoteTimelineEmulator(
            WatchConfigFlow(MutableStateFlow(LibPebbleConfig())),
            Json { ignoreUnknownKeys = true },
            dao<TimelinePinRealDao> { method, args ->
                when (method) {
                    "getPinsForWatchapp" -> pins.toList()
                    "insertOrReplace" -> { pins += args[0] as TimelinePin; Unit }
                    "markForDeletionWithReminders" -> { gone += args[0] as Uuid; pins.removeAll { it.itemId == args[0] }; Unit }
                    else -> Unit
                }
            },
            dao<TimelineReminderRealDao> { method, _ -> if (method == "insertOrReplace") reminders++; Unit },
            dao<TimelineNotificationRealDao> { method, _ -> if (method == "insertOrReplace") notifications++; Unit },
            permissions,
            LibPebbleStringsFlow(MutableStateFlow(LibPebbleStrings())),
        )
    }

    private fun pin(id: String, minute: Int = 0, more: String = "") =
        """{"id":"$id","time":"2026-09-15T${(minute / 60).toString().padStart(2, '0')}:${(minute % 60).toString().padStart(2, '0')}:00Z","layout":{"type":"genericPin","title":"x"}$more}"""

    @Test fun anAppKeepsItsNewestPins() = runTest {
        val timeline = timeline()
        for (i in 0 until BridgeLimits.PINS_PER_APP + 2) timeline.insertPin(pin("p$i", minute = i), APP)
        assertEquals(BridgeLimits.PINS_PER_APP, pins.size)
        assertEquals(2, gone.size)
        assertTrue(pins.none { it.backingId == "p0" || it.backingId == "p1" })
        timeline.insertPin(pin("p5", minute = 6), APP)
        assertEquals(2, gone.size, "a change of one that is there needs no room")
    }

    /** The timeline's address is answered on the phone, so nothing else slows a script down. */
    @Test fun requestsToTheTimelinesAddressAreBounded() = runTest {
        val timeline = timeline()
        val most = BridgeRate.Pins.burst
        val answers = (1..most + 200).map { timeline.onIntercepted("https://timeline-api.rebble.io/v1/user/pins/p", "PUT", pin("p"), APP).status }
        assertEquals(List(most) { 200 }, answers.take(most))
        assertTrue(answers.count { it == 429 } > 100, "${answers.count { it == 429 }}")
        assertEquals(429, timeline.onIntercepted("https://timeline-api.rebble.io/v1/user/pins/p", "DELETE", "", APP).status)
    }

    @Test fun aPinBringsOnlySoManyReminders() = runTest {
        val reminder = """{"time":"2026-09-15T00:00:00Z","layout":{"type":"genericReminder","title":"x"}}"""
        timeline().insertPin(pin("p", more = ""","reminders":[${List(50) { reminder }.joinToString()}]"""), APP)
        assertEquals(BridgeLimits.REMINDERS_PER_PIN, reminders)
    }

    @Test fun aPinThatIsTooBigOrNoneIsNotTaken() = runTest {
        val timeline = timeline()
        for (bad in listOf(pin("x".repeat(BridgeLimits.SMALL)), "[".repeat(100_000), "", "{}", "null", """{"id":1,"time":"never","layout":[]}""")) timeline.insertPin(bad, APP)
        assertEquals(emptyList(), pins)
    }

    @Test fun notificationsAreBoundedHoweverTheyAreMade() = runTest {
        val timeline = timeline()
        val layout = """{"layout":{"type":"genericNotification","title":"x"}}"""
        repeat(100) {
            timeline.showSimpleNotification(APP, "a", "b")
            timeline.showNotification(APP, layout)
            timeline.insertPin(pin("p$it", more = ""","createNotification":$layout"""), APP)
        }
        assertTrue(notifications in BridgeRate.Notifications.burst..BridgeRate.Notifications.burst + 10, "$notifications")
    }
}
