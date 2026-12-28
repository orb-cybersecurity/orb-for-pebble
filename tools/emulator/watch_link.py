#!/usr/bin/env python3
"""Add a link to an emulated watch to an applied tree. For the emulator run, never for a release.

Usage: python3 tools/emulator/watch_link.py TREE     TREE is a copy of this repository after apply.py

Orb has no way to attach a watch that is not on Bluetooth, and a release must not get one. Core's app
has one for tests. This puts Core's own transport back, taken from the pinned commit, with a receiver
that only adb can reach. It changes nothing else, so all other code is what a release has.

tools/check_apk.py refuses an APK with this in it, because the receiver is not on its list of exported
components. tools/test_emulator_tools.py checks that.
"""
import re
import subprocess
import sys
from pathlib import Path

LIB = "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon"
RECEIVER = "coredevices.coreapp.OrbTestWatchReceiver"


def once(text, old, new):
    if new in text:
        return text  # done before
    assert text.count(old) == 1, (text.count(old), old)
    return text.replace(old, new)


def main(root):
    app = Path(root).resolve() / "mobileapp"
    if not (app / "orb/.applied").is_file():
        sys.exit("run apply.py in that tree first")

    def core(path):
        return subprocess.run(["git", "-C", str(app), "show", f"HEAD:{path}"], check=True,
                              capture_output=True, text=True).stdout

    def change(path, *pairs):
        text = (app / path).read_text()
        for old, new in pairs:
            text = once(text, old, new)
        (app / path).write_text(text)

    for name in ("QemuTransport", "QemuFraming"):
        file = app / LIB / "connection/qemu" / f"{name}.kt"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(core(f"{LIB}/connection/qemu/{name}.kt"))

    change(f"{LIB}/di/LibPebbleModule.kt",
           ("                            is PebbleBtClassicIdentifier -> get<PebbleBtClassic>()\n",
            "                            is PebbleBtClassicIdentifier -> get<PebbleBtClassic>()\n"
            "                            is io.rebble.libpebblecommon.connection.PebbleSocketIdentifier ->\n"
            "                                get<io.rebble.libpebblecommon.connection.qemu.QemuTransport>()\n"),
           ("                    scopedOf(::PebbleBtClassic)\n",
            "                    scopedOf(::PebbleBtClassic)\n"
            "                    scoped {\n"
            "                        io.rebble.libpebblecommon.connection.qemu.QemuTransport(\n"
            "                            get<ConnectionScopeProperties>().identifier as\n"
            "                                io.rebble.libpebblecommon.connection.PebbleSocketIdentifier,\n"
            "                            get(), get(),\n"
            "                        )\n"
            "                    }\n"))

    core_scanning = core(f"{LIB}/connection/Scanning.kt")
    block = re.search(r"^    override fun addQemuWatch\(.*?^    \}\n", core_scanning, re.S | re.M).group(0)
    block = once(block, "identifier.displayName()", '"Test watch"')
    change(f"{LIB}/connection/Scanning.kt",
           ("    override fun stopClassicScan() {\n", block + "\n    override fun stopClassicScan() {\n"))
    # The word `public` is new since 2.0.0-orb2, whose data the run updates.
    public = "public " if "    public fun stopClassicScan()" in (app / LIB / "connection/LibPebble.kt").read_text() else ""
    change(f"{LIB}/connection/LibPebble.kt",
           (f"    {public}fun stopClassicScan()\n",
            f"    {public}fun stopClassicScan()\n"
            f"    {public}fun addQemuWatch(address: String, connect: Boolean = false)\n"))
    fake = app / LIB / "connection/FakeLibPebble.kt"
    if "addQemuWatch" not in fake.read_text():
        fake.write_text(re.sub(r"^(    override fun stopClassicScan\(\))",
                               r"    override fun addQemuWatch(address: String, connect: Boolean) {}\n\n\1",
                               fake.read_text(), count=1, flags=re.M))

    (app / "composeApp/src/androidMain/kotlin/coredevices/coreapp/OrbTestWatchReceiver.kt").write_text('''\
package coredevices.coreapp

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.rebble.libpebblecommon.connection.LibPebble
import org.koin.core.component.KoinComponent
import org.koin.core.component.inject

/** Attaches the emulated watch of tools/emulator. Not in a release. */
class OrbTestWatchReceiver : BroadcastReceiver(), KoinComponent {
    private val libPebble: LibPebble by inject()

    override fun onReceive(context: Context, intent: Intent) {
        libPebble.addQemuWatch(intent.getStringExtra("address")!!, connect = true)
    }
}
''')
    change("androidApp/src/main/AndroidManifest.xml",
           ("    </application>\n",
            f'        <receiver android:name="{RECEIVER}" android:exported="true"\n'
            '            android:permission="android.permission.DUMP" />\n    </application>\n'))
    print("The emulated watch can be attached to a build of this tree. Do not release it.")


if __name__ == "__main__":
    main(sys.argv[1])
