package coredevices.pebble.config

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ConfigPageStorageTest {
    @Test fun storageRestoresOnlyToTheExpectedMainFrameOrigin() {
        val origin = configPageOrigin("https://config.example.org:443/start")
        assertTrue(configPageMayRestoreStorage(origin, "https://config.example.org/next", true))
        assertFalse(configPageMayRestoreStorage(origin, "https://config.example.org/next", false))
        assertFalse(configPageMayRestoreStorage(origin, "https://other.example.org/", true))
        assertFalse(configPageMayRestoreStorage(origin, "http://config.example.org/", true))
        assertFalse(configPageMayRestoreStorage(origin, "https://config.example.org:444/", true))
        assertFalse(configPageMayRestoreStorage(origin, null, true))
        assertFalse(configPageMayRestoreStorage(null, "data:text/html,settings", true))
        assertFalse(configPageMayRestoreStorage(null, "https://other.example.org/", true))
    }

    @Test fun injectedScriptChecksTheDocumentBeforeAccessingSavedDataOrStorage() {
        val script = configStorageInstallScript("https://config.example.org", "visit-1", mapOf("token" to "saved-secret"), "PROXY();")
        val guard = script.indexOf("if (window !== window.top || location.origin !== \"https://config.example.org\") return;")
        assertTrue(guard >= 0)
        assertTrue(guard < script.indexOf("window.localStorage"))
        assertTrue(guard < script.indexOf("saved-secret"))
        assertTrue(script.indexOf("window._localStorage = {") < script.indexOf("PROXY();"))
    }

    @Test fun theScriptForEveryOriginHoldsNoSavedSettings() {
        val script = configStorageGuardScript("visit-1")
        assertTrue("visit = \"visit-1\"" in script)
        assertFalse("setItem" in script.substringBefore("real.clear();"))
        assertFalse("saved" in script)
    }

    @Test fun eachChangeIsReadBackAsWritten() {
        assertEquals(ConfigStorageWrite.Set("a\"b", "1\n2"), parseConfigStorageWrite("""["set","a\"b","1\n2"]"""))
        assertEquals(ConfigStorageWrite.Remove("a"), parseConfigStorageWrite("""["remove","a"]"""))
        assertEquals(ConfigStorageWrite.Clear, parseConfigStorageWrite("""["clear"]"""))
        for (bad in listOf("", "{}", "[]", """["set","a"]""", """["clear","a"]""", """["drop","a"]""", """["set","a",null]"""))
            assertNull(parseConfigStorageWrite(bad), bad)
    }
}
