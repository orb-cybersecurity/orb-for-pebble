"""Checks that tools/fuzz.sh notices each way in which a fuzz test did not pass, and that it is used."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = [Path('overlay', module, 'src/androidHostTest/kotlin') for module in ('libpebble3', 'pebble')]


class FuzzScriptTest(unittest.TestCase):
    def names(self):
        text = ''.join(path.read_text() for tests in TESTS for path in (ROOT / tests).rglob('*FuzzTest.kt'))
        self.assertEqual(text.count('Fuzzer('), len(re.findall(r'\bname = "[a-z-]+",\n', text)))
        return re.findall(r'\bname = "([a-z-]+)",\n', text)

    def run_script(self, reports, code=0, seconds='7', seed='5'):
        """Runs a copy of the script with a gradlew that only writes these reports."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'tools').mkdir()
            shutil.copy(ROOT / 'tools/fuzz.sh', root / 'tools')
            for tests in TESTS:
                for path in (ROOT / tests).rglob('*FuzzTest.kt'):
                    target = root / path.relative_to(ROOT)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(path, target)
            gradle = root / 'mobileapp/gradlew'
            gradle.parent.mkdir()
            lines = ''.join(f'echo "{text}" > "$ORB_FUZZ_REPORTS/{name}.txt"\n' for name, text in reports.items())
            gradle.write_text(f'#!/bin/sh\n[ "$ORB_FUZZ_SECONDS $ORB_FUZZ_SEED" = "{seconds} {seed}" ] || exit 9\n{lines}exit {code}\n')
            gradle.chmod(0o700)
            return subprocess.run(['bash', str(root / 'tools/fuzz.sh'), seconds, seed], capture_output=True, text=True)

    def test_a_run_passes_only_when_every_test_ran_for_its_time_without_a_finding(self):
        names = self.names()
        self.assertEqual(len(set(names)), len(names))
        good = {name: '7 5000 5 0' for name in names}
        result = self.run_script(good)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotEqual(0, self.run_script(good, code=1).returncode)
        for name in names:
            with self.subTest(name=name):
                self.assertIn(f'{name} did not run', self.run_script({k: v for k, v in good.items() if k != name}).stderr)
        for text in ('6 5000 5 0', '7 5000 4 0', '7 5000 5 1', '7 3 5 0'):
            with self.subTest(text=text):
                result = self.run_script({**good, names[0]: text})
                self.assertNotEqual(0, result.returncode)
                self.assertIn('is not a passed run', result.stderr)

    def test_arguments_are_numbers(self):
        for seconds, seed in (('0', '1'), ('x', '1'), ('5', 'x')):
            self.assertNotEqual(0, self.run_script({}, seconds=seconds, seed=seed).returncode)

    def test_the_release_and_the_workflows_run_it(self):
        release = (ROOT / 'tools/release_build.sh').read_text()
        step = 'bash tools/fuzz.sh 60 || die "a fuzz test failed"\n'
        self.assertEqual(1, release.count(step))
        self.assertLess(release.index(':androidApp:assembleRelease'), release.index(step))
        self.assertLess(release.index(step), release.index('bash tools/release_sign.sh'))
        for name in ('checks.yml', 'build.yml'):
            self.assertRegex((ROOT / '.github/workflows' / name).read_text(), r'(?m)^ +(?:- )?run: [^#\n]*tools/fuzz\.sh [1-9][0-9]*$')


if __name__ == '__main__':
    unittest.main()
