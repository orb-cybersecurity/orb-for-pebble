"""Checks of tools/emulator that need no emulator, and that the watch link of the test build cannot be released."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "emulator")]
import run  # noqa: E402
import watch  # noqa: E402
import watch_link  # noqa: E402
from check_apk import Node, check_exported_components  # noqa: E402


class EmulatorToolsTest(unittest.TestCase):
    def test_an_apk_with_the_watch_link_is_refused(self):
        manifest, application, receiver = Node("manifest"), Node("application"), Node("receiver")
        receiver.attrs = {"name": watch_link.RECEIVER, "exported": "true", "permission": "android.permission.DUMP"}
        application.children.append(receiver)
        manifest.children.append(application)
        problems = [p for p in check_exported_components(manifest, application, {}) if p.startswith("unexpected")]
        self.assertEqual(1, len(problems))
        self.assertIn(watch_link.RECEIVER, problems[0])

    def test_nothing_of_the_watch_link_is_in_the_overlay(self):
        """Orb takes Core's link to an emulated watch out, and only a test build gets it back."""
        root = HERE.parent
        named = [p for p in (root / "overlay").rglob("*") if p.is_file() and re.search(rb"OrbTestWatch|QemuTransport\(", p.read_bytes())]
        self.assertEqual([], named)
        self.assertNotIn("OrbTestWatch", (root / "apply.py").read_text())

    def test_it_runs_on_emulators_only(self):
        for serial in ("R5CT10ABCDE", "192.168.1.5:5555", "emulator-5554x"):
            with self.subTest(serial=serial):
                done = subprocess.run([sys.executable, HERE / "emulator/run.py", "--out", "/nonexistent", "--serial", serial],
                                      capture_output=True, text=True)
                self.assertNotEqual(0, done.returncode)
                self.assertIn("only on an emulator", done.stderr)

    def test_private_text_and_crashes_in_a_log_are_found(self):
        place = run.place()
        for text in (place["location"], str(place["latitude"]), str(place["longitude"]), place["currentCondition"], "canary-kept",
                     run.place("Elsewhere")["location"], "lat=52.5203433", "13.4051 E", *run.POSITION):
            self.assertRegex(f"I Tag: x {text} y", run.PRIVATE)
        for text in ("E AndroidRuntime: FATAL EXCEPTION: main", "E ActivityManager: ANR in com.orbcybersecurity.orb",
                     "F libc    : Fatal signal 11 (SIGSEGV)", "I am_crash: [1,0,com.orbcybersecurity.orb,1]"):
            self.assertRegex(text, run.CRASH)
        self.assertNotRegex("I PhoneWeather: Weather received: places=1", run.PRIVATE)
        self.assertNotRegex("12-27 09:13:13.405  534  534 I x: 09:52.520", run.PRIVATE)
        self.assertNotRegex("I am_crash: [1,0,com.example,1]", run.CRASH)

    def test_single_steps_bring_the_ones_that_they_need(self):
        """Without the first start, these would test whatever Orb is on the emulator, and not the given one."""
        for name in ("screens", "weather", "backup"):
            self.assertEqual({name, "first"}, run.with_steps_before({name}))
        self.assertEqual({"voice", "watch", "update", "released"}, run.with_steps_before({"voice"}))
        self.assertEqual({"offline"}, run.with_steps_before({"offline"}))
        self.assertEqual(set(), run.with_steps_before(set()))  # all of them

    def test_the_build_script_runs_in_the_bash_of_macos(self):
        """Bash 3.2 takes an empty array for an unbound variable, and on ARM there is no ABI to add."""
        script = (HERE / "emulator/build.sh").read_text()
        self.assertIn("ABI=()", script)
        self.assertNotRegex(script, r'(?<!\+)"\$\{ABI\[@\]\}"')

    def test_the_run_knows_the_checks_of_the_watchapp(self):
        self.assertIn("websocket", run.ORDINARY)
        self.assertIn("flood of requests", run.HOSTILE)
        self.assertGreater(len(run.ORDINARY), 12)
        self.assertGreater(len(run.HOSTILE), 10)

    def test_framing_for_the_emulated_watch(self):
        self.assertEqual(b"\xfe\xed\x00\x08\x00\x01\x04\xbe\xef", watch.frame(watch.BUTTON, b"\x04"))
        frames = watch.recorded_frames(run.SPEEX / "speex-frames.dat")
        self.assertEqual(333, len(frames))
        self.assertTrue(all(len(f) == f[0] + 1 for f in frames))
        self.assertEqual(333 * 640, (run.SPEEX / "audio-result.pcm").stat().st_size)


if __name__ == "__main__":
    unittest.main()
