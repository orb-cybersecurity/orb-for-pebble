package io.rebble.libpebblecommon.fuzz

import kotlin.random.Random

/** Changes to a JSON text that mostly keep it JSON: other values, fields left out, deep nesting. */
object JsonChanges {
    private val VALUE = Regex(""""(?:[^"\\]++|\\.)*+"(?!\s*:)|-?\d+(?:\.\d+)?|true|false|null""")
    private val FIELD = Regex(""""[A-Za-z0-9]+"\s*:""")

    fun change(json: String, random: Random): String {
        var text = json
        repeat(1 + random.nextInt(3)) {
            text = when (random.nextInt(8)) {
                in 0..3 -> replaceOne(text, VALUE, random) { value(random) }
                4 -> replaceOne(text, FIELD, random) { "\"other\":" }
                5 -> replaceOne(text, FIELD, random) { "$it [${text.take(200)}], $it" }
                6 -> String(Fuzzer.mutate(text.encodeToByteArray(), random, emptyList()), Charsets.UTF_8)
                else -> replaceOne(text, VALUE, random) { nested(random) }
            }
        }
        return text
    }

    private fun replaceOne(text: String, pattern: Regex, random: Random, change: (String) -> String): String {
        val match = pattern.findAll(text).toList().randomOrNull(random) ?: return text
        return text.replaceRange(match.range, change(match.value))
    }

    private fun value(random: Random): String = when (random.nextInt(12)) {
        0 -> "null"
        1 -> "true"
        2 -> "[]"
        3 -> "{}"
        4 -> "-1"
        5 -> "1e999"
        6 -> "99999999999999999999999"
        7 -> Fuzzer.interesting(random).toString()
        8 -> "\"v99999999999.99999999999.1\""
        9 -> "\"../../${"a".repeat(random.nextInt(40))}\""
        10 -> "\"\\u0000\\ud83d\""
        else -> "\"${"x".repeat(random.nextInt(3_000))}\""
    }

    private fun nested(random: Random): String {
        val depth = if (random.nextInt(8) == 0) 100_000 else random.nextInt(50)
        return if (random.nextBoolean()) "[".repeat(depth) + "]".repeat(depth) else "{\"a\":".repeat(depth) + "1" + "}".repeat(depth)
    }
}
