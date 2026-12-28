"""Offline checks of release identity guards and stored source preservation."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMON = ROOT / 'tools/release_common.sh'


class ReleaseIdentityTest(unittest.TestCase):
    def certificate(self, output):
        with tempfile.TemporaryDirectory() as directory:
            sdk = Path(directory)
            tools = sdk / 'build-tools/1.0'
            tools.mkdir(parents=True)
            signer = tools / 'apksigner'
            signer.write_text('#!/bin/sh\ncat <<\'CERTIFICATE\'\n' + output + '\nCERTIFICATE\n')
            signer.chmod(0o700)
            return subprocess.run(['bash', '-c', 'source "$1"; orb_apk_certificate unused.apk',
                                   'test', str(COMMON)], env={**os.environ, 'ANDROID_HOME': str(sdk)},
                                  capture_output=True, text=True)

    def test_only_published_certificate_is_accepted(self):
        fingerprint = re.search(r'ORB_CERT_SHA256=([0-9a-f]+)', COMMON.read_text())[1]
        for value, expected in ((fingerprint, 0), (fingerprint.upper(), 0), ('0' * 64, 1), ('', 1)):
            with self.subTest(value=value):
                result = self.certificate('Signer #1 certificate SHA-256 digest: ' + value)
                self.assertEqual(expected, result.returncode, result.stderr)
        self.assertNotEqual(0, self.certificate(
            'Signer #1 certificate SHA-256 digest: ' + fingerprint + '\n'
            'Signer #2 certificate SHA-256 digest: ' + '0' * 64).returncode)

    def test_version_mismatch_stops_before_reading_apk_or_contacting_github(self):
        result = subprocess.run(['bash', str(ROOT / 'tools/github_release.sh'), '0.0.0-orb0'],
                                capture_output=True, text=True)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('differs from version.properties', result.stderr)


class SourcePreservationTest(unittest.TestCase):
    def test_source_initializer_does_not_rewrite_http_ownership_urls(self):
        dao = ROOT / 'mobileapp/util/src/commonMain/kotlin/coredevices/database/AppstoreSource.kt'
        initializer = ROOT / 'mobileapp/pebble/src/commonMain/kotlin/coredevices/pebble/services/AppstoreSources.kt'
        self.assertNotIn('upgradeHttpSources', dao.read_text() + initializer.read_text())
        self.assertNotRegex(dao.read_text(), r'UPDATE AppstoreSource SET url')
        web = ROOT / 'mobileapp/pebble/src/commonMain/kotlin/coredevices/pebble/services/PebbleWebServices.kt'
        self.assertIn('.filter { validSourceUrl(it.url) }', web.read_text())


class BuildCommitTest(unittest.TestCase):
    def test_post_build_guard_rejects_changed_head_and_dirty_sources(self):
        script = (ROOT / 'tools/release_build.sh').read_text()
        guards = script[script.index('# Verify the source identity again'):script.index('# All checks passed:')]
        self.assertLess(script.index(guards), script.index('cp "$APK"'))
        for head, dirty, ignored, expected in [('start', '', '', 0), ('changed', '', '', 1),
                ('start', ' M overlay/source', '', 1), ('start', '', 'overlay/ignored', 1)]:
            with self.subTest(head=head, dirty=dirty, ignored=ignored):
                harness = r'''die() { echo "$*" >&2; exit 1; }
git() {
  case "$1" in
    rev-parse) printf '%s' "$TEST_HEAD" ;;
    status) printf '%s' "$TEST_DIRTY" ;;
    ls-files) printf '%s' "$TEST_IGNORED" ;;
    *) exit 99 ;;
  esac
}
'''
                result = subprocess.run(['bash', '-c', harness + guards],
                    env={**os.environ, 'BUILD_COMMIT': 'start', 'TEST_HEAD': head,
                         'TEST_DIRTY': dirty, 'TEST_IGNORED': ignored}, capture_output=True, text=True)
                self.assertEqual(expected, result.returncode, result.stderr)

    def test_missing_or_different_build_commit_is_refused_before_network(self):
        script = (ROOT / 'tools/github_release.sh').read_text()
        guard = next(line for line in script.splitlines() if 'field commit' in line)
        self.assertLess(script.index(guard), script.index('gh auth status'))
        build = (ROOT / 'tools/release_build.sh').read_text()
        self.assertIn('echo "commit: $BUILD_COMMIT"', build)
        self.assertLess(build.index('BUILD_COMMIT=$(git rev-parse HEAD)'), build.index('python3 apply.py --reset'))
        for built, expected in [('', 1), ('old', 1), ('tag-commit', 0)]:
            with self.subTest(built=built):
                harness = 'field() { printf "%s" "$BUILT"; }; die() { echo "$*" >&2; exit 1; }; COMMIT=tag-commit; APK=test.apk\n'
                result = subprocess.run(['bash', '-c', harness + guard], env={**os.environ, 'BUILT': built},
                                        capture_output=True, text=True)
                self.assertEqual(expected, result.returncode)
                if expected: self.assertIn('built from another commit', result.stderr)


class SigningPinTest(unittest.TestCase):
    """A wrong PIN costs one of three tries, so only a possible PIN may reach the YubiKey."""

    def pin(self, **source):
        script = (ROOT / 'tools/release_sign.sh').read_text()
        step = script[script.index('# Take the PIN.'):script.index('printf \'name = YubiKey')]
        self.assertLess(script.index(step), script.index('"$BT_DIR/apksigner" sign'))
        with tempfile.TemporaryDirectory() as work:
            if 'ORB_PIN_FILE' in source:
                path = Path(work, 'source')
                if source['ORB_PIN_FILE'] is not None:
                    path.write_text(source['ORB_PIN_FILE'])
                source['ORB_PIN_FILE'] = str(path)
            harness = 'set -euo pipefail; die() { echo "$*" >&2; exit 1; }; WORK=$1\n'
            clean = {k: v for k, v in os.environ.items() if not k.startswith('ORB_PIN_')}
            result = subprocess.run(['bash', '-c', harness + step, 'test', work], env={**clean, **source},
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            stored = Path(work, 'pin')
            if result.returncode:
                self.assertFalse(stored.exists())
                return result.stderr
            self.assertEqual(0o600, stored.stat().st_mode & 0o777)
            self.assertEqual('', result.stdout + result.stderr)
            return stored.read_text()

    def test_pin_comes_from_the_file_then_the_command(self):
        self.assertEqual('12345678\n', self.pin(ORB_PIN_FILE='12345678'))
        self.assertEqual('12345678\n', self.pin(ORB_PIN_COMMAND='echo 12345678'))
        self.assertEqual('12345678\n', self.pin(ORB_PIN_FILE='12345678\n', ORB_PIN_COMMAND='echo 87654321'))
        self.assertIn('no PIN. Set', self.pin())

    def test_what_cannot_be_the_pin_is_refused(self):
        for text in ('', '\n', '1234567', '123456789', '1234 678', '1234567a', ' 12345678', 'locked',
                     'warning\n12345678', '12345678\n12345678'):
            with self.subTest(text=text):
                self.assertIn('no PIN was tried', self.pin(ORB_PIN_FILE=text))
                self.assertIn('no PIN was tried', self.pin(ORB_PIN_COMMAND='printf %s "$TEXT"', TEXT=text))

    def test_a_source_that_fails_is_refused(self):
        self.assertIn('no PIN was tried', self.pin(ORB_PIN_FILE=None))
        for command in ('false', 'echo 12345678; exit 1', 'no-such-program', 'kill $$', 'if'):
            with self.subTest(command=command):
                self.assertIn('ORB_PIN_COMMAND failed', self.pin(ORB_PIN_COMMAND=command))


if __name__ == '__main__':
    unittest.main()
