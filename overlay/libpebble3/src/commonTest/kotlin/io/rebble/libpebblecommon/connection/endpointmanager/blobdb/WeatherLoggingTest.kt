package io.rebble.libpebblecommon.connection.endpointmanager.blobdb

import coredev.BlobDatabase
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class WeatherLoggingTest {
    /** Also with "Show sensitive content in phone logs" on: a record has the name and the coordinates of a place. */
    @Test
    fun weatherRecordsStayOutOfTheLog() {
        assertTrue(hidesContent(BlobDatabase.Weather, obfuscate = false))
        assertTrue(hidesContent(BlobDatabase.Weather, obfuscate = true))
        assertTrue(hidesContent(BlobDatabase.Pin, obfuscate = true))
        assertFalse(hidesContent(BlobDatabase.Pin, obfuscate = false))
    }
}
