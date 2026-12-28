package io.rebble.libpebblecommon.js

import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.rebble.libpebblecommon.permissions.DataUsageRecorder
import io.rebble.libpebblecommon.permissions.FakePermissionDao
import io.rebble.libpebblecommon.permissions.NetworkAccess
import io.rebble.libpebblecommon.permissions.installedAs
import io.rebble.libpebblecommon.permissions.permissions
import io.rebble.libpebblecommon.permissions.subject
import io.rebble.libpebblecommon.plugin.PluginNetworkVerdict
import io.rebble.libpebblecommon.plugin.PluginPermissions
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.uuid.Uuid

private const val WEATHER = "https://api.openweathermap.org/data/2.5/weather?lat=52.5&lon=13.4"

/** The order of the checks in front of an answer from the weather on the phone. */
class PlaceAnswerTest {
    private val requests = mutableListOf<String>()
    private val client = HttpClient(MockEngine { request ->
        requests += request.url.toString()
        respond("from the network")
    })
    private val recorder = DataUsageRecorder { _, _, _, _, _ -> }

    private class Interceptor(private val answer: String, private val takes: (String) -> Boolean) : HttpInterceptor {
        var asked = 0
        override val servedLocally = true
        override fun shouldIntercept(url: String): Boolean { asked++; return takes(url) }
        override suspend fun onIntercepted(url: String, method: String, body: String?, appUuid: Uuid) = InterceptResponse(answer, 200)
    }

    private val weather = Interceptor("from the phone") { "openweathermap" in it }
    private val timeline = Interceptor("a pin") { "timeline" in it }

    private fun manager(location: Boolean) = HttpInterceptorManager(listOf(timeline), recorder, listOf(weather)) { location }

    private fun TestScope.request(url: String, internet: Boolean = true, location: Boolean = true) =
        request(manager(location), url, internet)

    private fun TestScope.request(manager: HttpInterceptorManager, url: String, internet: Boolean): String {
        val access = NetworkAccess { _, _ -> if (internet) PluginNetworkVerdict.Allowed else PluginNetworkVerdict.Denied("not allowed") }
        val xhr = XMLHTTPRequestManager(this, {}, manager, Uuid.random(), client, access, recorder)
        val id = (xhr.dispatch("getXHRInstanceID", emptyList()) as Int).toDouble()
        xhr.dispatch("open", listOf(id, "GET", url, false, "", ""))
        return xhr.dispatch("send", listOf(id, "", null, false)) as String
    }

    @Test
    fun withBothPermissionsThePhoneAnswers() = runTest {
        assertTrue("from the phone" in request(WEATHER))
        assertEquals(emptyList(), requests)
    }

    @Test
    fun withoutInternetTheRequestIsRefusedAndNobodyAsked() = runTest {
        assertFalse("from the phone" in request(WEATHER, internet = false))
        assertEquals(0, weather.asked)
        assertEquals(emptyList(), requests)
    }

    @Test
    fun withoutLocationItIsAnOrdinaryRequestWhateverThePhoneHolds() = runTest {
        assertTrue("from the network" in request(WEATHER, location = false))
        assertEquals(0, weather.asked)
        assertEquals(listOf(WEATHER), requests)
    }

    @Test
    fun whatThePhoneCannotAnswerIsAnOrdinaryRequest() = runTest {
        assertTrue("from the network" in request("https://api.example.com/x"))
        assertEquals(1, requests.size)
    }

    @Test
    fun theTimelineStillNeedsNoInternetPermission() = runTest {
        assertTrue("a pin" in request("https://timeline.example/v1", internet = false, location = false))
    }

    /** A page script can call these two by itself, past the checks of a request. */
    @Test
    fun theScriptInterfaceHasNoWeather() = runTest {
        val manager = manager(location = true)
        assertFalse(manager.shouldIntercept(WEATHER))
        assertEquals(InterceptResponse.ERROR, manager.onIntercepted(WEATHER, "GET", null, Uuid.random()))
        assertTrue(manager.shouldIntercept("https://timeline.example/v1"))
        assertEquals(0, weather.asked)
    }

    /** The app builds the manager this way. */
    @Test
    fun whatTheAppAddsIsAskedOnlyAfterTheChecks() = runTest {
        val manager = HttpInterceptorManager(timeline, InjectedPKJSHttpInterceptors(listOf(weather)), recorder, permissions(FakePermissionDao()))
        assertFalse(manager.shouldIntercept(WEATHER))
        assertFalse("from the phone" in request(manager, WEATHER, internet = false))
        assertTrue("from the network" in request(manager, WEATHER, internet = true), "no location permission")
        assertEquals(0, weather.asked)
    }

    @Test
    fun onlyAnAnswerTheUserGaveCounts() = runTest {
        val app = Uuid.parse("00000000-0000-0000-0000-00000000a001")
        val dao = FakePermissionDao()
        // Every watchapp that asks these old services is one of the old kind.
        val permissions = permissions(dao, installed = installedAs(subject(legacy = true)))
        assertFalse(permissions.mayUseLocation(app))
        permissions.setDecisions(app, mapOf(PluginPermissions.LOCATION to true))
        assertTrue(permissions.mayUseLocation(app))
        assertNull(dao.rows.value.values.single().lastUsedAtMs)
        permissions.setDecisions(app, mapOf(PluginPermissions.LOCATION to false))
        assertFalse(permissions.mayUseLocation(app))
        assertFalse(permissions.mayUseLocation(Uuid.random()))
    }
}
