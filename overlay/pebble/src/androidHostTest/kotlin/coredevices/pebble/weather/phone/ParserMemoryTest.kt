package coredevices.pebble.weather.phone

import java.lang.management.ManagementFactory
import kotlin.test.Test
import kotlin.test.assertTrue

/** What a payload within the size limit may cost while it is read. The process holds the link to the watch. */
class ParserMemoryTest {
    private fun megabytesFor(text: String): Long {
        val threads = ManagementFactory.getThreadMXBean() as com.sun.management.ThreadMXBean
        val id = Thread.currentThread().threadId()
        parsePhoneWeather("[]", list = true, receivedAt = NOW, timeZone = UTC)
        val before = threads.getThreadAllocatedBytes(id)
        parsePhoneWeather(text, list = true, receivedAt = NOW, timeZone = UTC)
        return (threads.getThreadAllocatedBytes(id) - before) / (1024 * 1024)
    }

    @Test
    fun manySmallValuesCostLittle() {
        val nested = "{\"\":".repeat(7) + "1" + "}".repeat(7) + ","
        for (value in listOf("1,", "{},", "[],", "{\"\":1},", nested)) {
            // As many as fit, and as many as are let through.
            for (count in listOf(MAX_UNPACKED_BYTES / value.length - 1, MAX_UNPACKED_BYTES / 10 / value.count { it in ",{[" } - 1)) {
                val text = "[" + value.repeat(count).dropLast(1) + "]"
                assertTrue(text.length <= MAX_UNPACKED_BYTES)
                val cost = megabytesFor(text)
                assertTrue(cost < 60, "$count of $value cost $cost MB")
            }
        }
    }

    /** Five places with sixteen days of hours each, which is the most that Breezy Weather sends for them. */
    @Test
    fun theLongestRealPayloadIsTaken() {
        val hour = """{"timestamp":${NOW},"temp":280,"conditionCode":804,"humidity":50,"windSpeed":11.5,"windDirection":180,
            "uvIndex":1.5,"precipProbability":12,"dewPoint":275,"pressure":1013.2,"cloudCover":90}"""
        val place = spec().toString().dropLast(1) + ",\"more\":[${List(384) { hour }.joinToString(",")}]}"
        val text = List(5) { place }.joinToString(",", "[", "]")
        assertTrue(text.length <= MAX_UNPACKED_BYTES)
        assertTrue(parsePhoneWeather(text, list = true, receivedAt = NOW, timeZone = UTC) is ParsedWeather.Places)
    }
}
