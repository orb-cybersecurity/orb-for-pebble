package coredevices.pebble.services

import io.rebble.libpebblecommon.fuzz.Fuzzer
import io.rebble.libpebblecommon.fuzz.JsonChanges
import io.rebble.libpebblecommon.metadata.WatchHardwarePlatform
import kotlinx.serialization.json.Json
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertFailsWith

/**
 * The catalog of language packs, which Orb downloads. The packs themselves go to the watch as they
 * are after a check of their size and hash. Orb does not read them.
 */
class LanguageCatalogFuzzTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val hash = "0123456789abcdef".repeat(4)
    private val catalog = """
        {"schemaVersion": 1, "release": "packs-1", "languages": [{"locale": "de_DE", "name": "German", "nativeName": "Deutsch", "version": 3,
         "updatedAt": "2026-09-17T10:00:00Z", "url": "https://github.com/coredevices/pebbleos-translations/releases/download/packs-1/de_DE.pbl",
         "sha256": "$hash", "size": 1000, "translatedStrings": 700, "totalStrings": 777, "translationUrl": "https://translate.repebble.com/de"}],
         "legacyLanguages": [{"locale": "en_IL", "name": "English", "nativeName": "English", "version": 1, "hardware": "silk",
         "url": "https://example.com/en.pbl", "sha256": "$hash", "size": 5}]}
    """.trimIndent()

    @Test fun languageCatalog() {
        Fuzzer(
            name = "language-catalog",
            seeds = listOf(catalog.encodeToByteArray()),
            generate = { random: Random -> JsonChanges.change(catalog, random).encodeToByteArray() },
            maxSize = 1 shl 20,
            // The text and what it is decoded to. The limit for the text itself is 1 MiB.
            allocationLimit = { size -> (32L shl 20) + 512L * size },
            refusal = { it is IllegalArgumentException },
        ) { bytes ->
            val manifest = decodeLanguageManifest(json, bytes.decodeToString())
            val packs = selectLanguagePacks(manifest.legacyLanguages.map { it.asLanguagePack() }, manifest.languages, WatchHardwarePlatform.CORE_ASTERIX, "de-DE")
            packs.joinToString { "${it.displayName().isNotEmpty()} ${it.description().take(4)} ${it.published?.completionLabel()}" }
        }.run()
    }

    @Test fun catalogThatIsCutOffInANumberIsRefused() {
        assertFailsWith<IllegalArgumentException> { decodeLanguageManifest(json, """{"schemaVersion": "1""") }
    }
}
