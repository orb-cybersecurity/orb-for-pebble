"""Integration checks on the applied release sources."""
from pathlib import Path
import unittest
from test_theme import schemes, contrast

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / 'mobileapp/libpebble3/src'

class ReleaseRepairsTest(unittest.TestCase):
    def test_download_checks_actual_content(self):
        source = (LIB / 'commonMain/kotlin/io/rebble/libpebblecommon/locker/Locker.kt').read_text()
        self.assertIn('validateDownloadedApp', source)
        self.assertIn('pbwPath, selectedFingerprint', source)

    def test_calendar_uses_readable_roles(self):
        source = (ROOT / 'mobileapp/pebble/src/commonMain/kotlin/coredevices/pebble/ui/CalendarScreen.kt').read_text()
        self.assertNotIn('colorScheme.onPrimary', source)
        self.assertNotIn('orbAccent', source)
        for name, colors in schemes().items():
            if name == "onboardingScheme": continue
            for background, foreground in [('errorContainer', 'onErrorContainer'), ('background', 'primary')]:
                with self.subTest(scheme=name, foreground=foreground):
                    self.assertGreaterEqual(contrast(colors[background], colors[foreground]), 4.5)

if __name__ == '__main__':
    unittest.main()
