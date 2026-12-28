package coredevices.pebble.services

import com.algolia.client.model.search.SearchParams
import com.russhwolf.settings.MapSettings
import coredevices.pebble.account.BootConfig
import coredevices.pebble.account.PebbleAccount
import coredevices.pebble.account.RealBootConfigProvider
import coredevices.pebble.firmware.Cohorts
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.client.request.HttpRequestData
import io.ktor.http.HttpHeaders
import io.ktor.http.Url
import io.ktor.http.headersOf
import io.ktor.serialization.kotlinx.json.json
import io.rebble.libpebblecommon.connection.FirmwareUpdateCheckResult
import io.rebble.libpebblecommon.metadata.WatchColor
import io.rebble.libpebblecommon.metadata.WatchHardwarePlatform
import io.rebble.libpebblecommon.services.FirmwareVersion
import io.rebble.libpebblecommon.services.WatchInfo
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.time.Instant

/** What Orb's own requests may carry; docs/accrescent.md lists it for each host. */
class RequestFieldsTest {
    private val signedIn = object : PebbleAccountProvider {
        override fun get() = object : PebbleAccount {
            override val loggedIn = MutableStateFlow<String?>("TOKEN")
            override val devToken = MutableStateFlow<String?>(null)
            override suspend fun setToken(token: String?, bootUrl: String?) = Unit
            override suspend fun setDevPortalId() = Unit
        }
    }

    private fun version(tag: String) = FirmwareVersion.from(
        tag = tag, isRecovery = false, gitHash = "abcdef0", timestamp = Instant.fromEpochSeconds(0),
        isDualSlot = false, isSlot0 = false,
    )!!

    private val watch = WatchInfo(
        runningFwVersion = version("v4.4.2"),
        recoveryFwVersion = null,
        platform = WatchHardwarePlatform.PEBBLE_SILK,
        bootloaderTimestamp = Instant.fromEpochSeconds(0),
        board = "BOARD",
        serial = "SERIAL",
        btAddress = "11:22:33:44:55:66",
        resourceCrc = 0,
        resourceTimestamp = Instant.fromEpochSeconds(0),
        language = "de_CH",
        languageVersion = 1,
        capabilities = emptySet(),
        isUnfaithful = false,
        healthInsightsVersion = null,
        javascriptVersion = null,
        color = WatchColor.entries.first(),
    )

    @Test
    fun rebblesFirmwareServiceLearnsOnlyTheBoard() = runTest {
        val requests = mutableListOf<HttpRequestData>()
        val client = HttpClient(MockEngine {
            requests += it
            respond(
                """{"fw":{"normal":{"url":"https://binaries.rebble.io/fw/a.pbz","sha-256":"${"0".repeat(64)}",""" +
                    """"friendlyVersion":"v4.4.3","timestamp":1}}}""",
                headers = headersOf(HttpHeaders.ContentType, "application/json"),
            )
        }) {
            install(ContentNegotiation) { json(Json { ignoreUnknownKeys = true }) }
        }
        val result = Cohorts(PebbleHttpClient(signedIn, client, lazy { error("not used") })).getLatestFirmware(watch)
        assertIs<FirmwareUpdateCheckResult.FoundUpdate>(result)
        val request = requests.single()
        assertEquals("https://cohorts.rebble.io/cohort?select=fw&hardware=silk", request.url.toString())
        assertNull(request.headers[HttpHeaders.Authorization])
    }

    @Test
    fun bootConfigurationIsAskedForWithoutThePhonesLanguage() = runTest {
        val urls = mutableListOf<String>()
        val provider = RealBootConfigProvider(MapSettings(), object : PebbleBootConfigService {
            override suspend fun getBootConfig(url: String): BootConfig? = null.also { urls += url }
        })
        provider.setUrl("https://boot.rebble.io/api/stage2/")
        assertEquals(setOf("app_version"), Url(urls.single()).parameters.names())
        assertEquals("v9.9.9", Url(urls.single()).parameters["app_version"])
    }

    @Test
    fun storeSearchesAskForNoStatistics() {
        for (search in listOf(storeSearchParams("uuid"), storeSearchParams("snow", page = 1, hitsPerPage = 20))) {
            val sent = Json { explicitNulls = false }.encodeToJsonElement<SearchParams>(search).jsonObject
            assertEquals(JsonPrimitive(false), sent["analytics"])
            assertEquals(JsonPrimitive(false), sent["clickAnalytics"])
            assertNull(sent["userToken"])
        }
    }
}
