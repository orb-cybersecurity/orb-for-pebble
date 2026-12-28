package io.rebble.libpebblecommon.web

import io.rebble.libpebblecommon.disk.pbz.DiskUtil
import io.rebble.libpebblecommon.metadata.pbz.manifest.PbzManifestWrapper
import io.rebble.libpebblecommon.util.crc32
import kotlinx.io.RawSource
import kotlinx.io.buffered
import kotlinx.io.files.Path

/** Why the PebbleOS bundle at [path] isn't release [tag] for [board], undamaged, or null if it is. */
public fun firmwareManifestProblem(path: Path, board: String, tag: String): String? {
    val manifests = try {
        DiskUtil.requirePbzManifests(path)
    } catch (e: Exception) {
        return "unreadable bundle: ${e.message}"
    }
    return manifests.firstNotNullOfOrNull { manifestProblem(it, board, tag) }
}

private fun manifestProblem(wrapper: PbzManifestWrapper, board: String, tag: String): String? {
    val firmware = wrapper.manifest.firmware
    val resources = wrapper.manifest.resources
    return when {
        firmware.type != "normal" -> "firmware type ${firmware.type}"
        firmware.hwRev.revision != board -> "built for ${firmware.hwRev.revision}"
        firmware.versionTag?.removePrefix("v") != tag.removePrefix("v") -> "bundle says ${firmware.versionTag}"
        firmware.size <= 0 || firmware.crc <= 0 -> "firmware size or CRC missing"
        resources != null && (resources.size <= 0 || resources.crc <= 0) -> "resources size or CRC missing"
        !crcMatches(wrapper.getFirmware(), firmware.size, firmware.crc) -> "firmware CRC mismatch"
        resources != null && !crcMatches(wrapper.getResources()!!, resources.size, resources.crc) ->
            "resources CRC mismatch"
        else -> null
    }
}

private fun crcMatches(source: RawSource, size: Long, crc: Long): Boolean =
    source.buffered().use { it.crc32(size) } == crc.toUInt()
