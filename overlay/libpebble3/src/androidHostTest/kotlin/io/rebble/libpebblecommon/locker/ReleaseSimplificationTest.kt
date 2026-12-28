package io.rebble.libpebblecommon.locker

import com.russhwolf.settings.MapSettings
import io.rebble.libpebblecommon.database.entity.LockerEntry
import io.rebble.libpebblecommon.disk.pbw.PbwApp
import io.rebble.libpebblecommon.updates.*
import kotlinx.coroutines.test.runTest
import kotlinx.io.files.Path
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.test.*
import kotlin.uuid.Uuid

class ReleaseSimplificationTest {
    private val id = Uuid.parse("00000000-0000-0000-0000-000000000001")
    @Test fun dialerFileAndStoreNamesNeedNotMatch() = checkFile("Dialer", "3.3", "Dialer for Pebble", "3.3")
    @Test fun versionLabelsNeedNotMatch() {
        for (version in listOf("1.0.0", "1.0-rbl1", "")) checkFile("Example", "1.0", "Example", version)
    }
    private fun checkFile(name: String, version: String, storeName: String, storeVersion: String) {
        val file = File.createTempFile("compatibility", ".pbw")
        try {
            ZipOutputStream(file.outputStream()).use {
                it.putNextEntry(ZipEntry("appinfo.json"))
                it.write("""{"uuid":"$id","shortName":"$name","longName":"$name","companyName":"Example","versionLabel":"$version","watchapp":{"watchface":false},"appKeys":{},"resources":{"media":[]}}""".toByteArray())
            }
            val app = LockerEntry(id, storeVersion, storeName, "watchapp", "Example", false, storeVersion, platforms = emptyList())
            assertTrue(downloadedAppMatches(app, PbwApp(Path(file.path))))
        } finally { file.delete() }
    }
    @Test fun successfulInstallConsumesApproval() = runTest {
        val settings = MapSettings()
        val consent = UpdateConsent(settings)
        val update = PendingUpdate("candidate", "app:$id", "Example", "2", UpdateKind.Watchapp)
        consent.offer(update) { consent.installed(update) }
        assertTrue(consent.approve(update))
        assertFalse(UpdateConsent(settings).offer(update) {})
    }
    @Test fun automaticLanguageQuestionsAreRediscoveredAfterRestart() = runTest {
        val settings = MapSettings()
        val consent = UpdateConsent(settings)
        consent.offer(PendingUpdate("pack", "language:watch:de", "German", "2", UpdateKind.LanguagePack)) {}
        assertTrue(UpdateConsent(settings).pending.value.isEmpty())
    }
}
