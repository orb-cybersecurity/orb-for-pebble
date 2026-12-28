"""tools/fdroid_scan.sh must fail on a finding. This runs it with a stand-in for `fdroid` that prints and
ends the way fdroidserver 2.4.6 does. A run with the real one needs network and is in the build workflow."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANNING = "INFO: Processing com.orbcybersecurity.orb\nINFO: ...scanning version 2.2.0.5-orb1\n"


class FdroidScanTest(unittest.TestCase):
    def scan(self, output, status=0):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "tmp").mkdir()
            (folder / "said").write_text(output)
            fdroid = folder / "fdroid"
            fdroid.write_text(f'#!/bin/sh\ncp metadata/*.yml {folder}/seen.yml\nprintf "%s\\n" "$@" > {folder}/args\n'
                              f'cat {folder}/said\nexit {status}\n')
            fdroid.chmod(0o700)
            done = subprocess.run([str(ROOT / "tools/fdroid_scan.sh")], capture_output=True, text=True,
                                  env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "TMPDIR": str(folder / "tmp")})
            self.assertEqual([], list((folder / "tmp").iterdir()), "the working folder is left behind")
            self.assertIn(output, done.stdout)
            self.recipe = (folder / "seen.yml").read_text()
            self.args = (folder / "args").read_text().splitlines()
            return done.returncode

    def test_no_finding_passes_and_the_given_commit_is_scanned(self):
        self.assertEqual(0, self.scan(SCANNING + "INFO: Finished\n0 problems found\n"))
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        version = subprocess.check_output(["git", "-C", str(ROOT), "show", "HEAD:version.properties"], text=True)
        code = next(line.split("=")[1] for line in version.splitlines()
                    if line.startswith("versionCode="))
        self.assertIn(f"com.orbcybersecurity.orb:{code}", self.args)
        self.assertIn(f"\n    versionCode: {code}\n    commit: {head.stdout.strip()}\n", self.recipe)
        self.assertEqual(1, self.recipe.count(f"\n    commit: {head.stdout.strip()}\n"))
        self.assertIn(f"\nRepo: file://{ROOT}\n", self.recipe)

    def test_a_finding_fails_although_the_scanner_ends_with_0(self):
        for count in (1, 10, 100):
            with self.subTest(count=count):
                self.assertNotEqual(0, self.scan(SCANNING + "ERROR: Found JAR file at libs/x.jar\nINFO: Finished\n"
                                                 f"{count} problems found\n"))

    def test_a_scan_of_nothing_fails(self):
        self.assertNotEqual(0, self.scan("INFO: Skipping com.orbcybersecurity.orb: disabled\nINFO: Finished\n0 problems found\n"))
        self.assertNotEqual(0, self.scan(SCANNING))

    def test_an_error_of_the_scanner_fails(self):
        self.assertNotEqual(0, self.scan(SCANNING + "0 problems found\n", status=1))


if __name__ == "__main__":
    unittest.main()
