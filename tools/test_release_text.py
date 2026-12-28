"""Release text must be ready before the release script can sign anything."""
import tempfile
import unittest
from pathlib import Path
from check_release_text import check_text

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTextTest(unittest.TestCase):
    def test_any_named_placeholder_blocks_release(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "notice.md"
            for name in ("SECURITY_ADDRESS", "CONTACT", "RELEASE_2"):
                path.write_text("Contact " + "@" + name + "@" + " for help.\n")
                self.assertEqual(1, len(check_text([path], root)))
            path.write_text("Contact security@example.org for help.\n")
            self.assertEqual([], check_text([path], root))

    def test_release_checks_text_before_building_or_signing(self):
        script = (ROOT / "tools/release_build.sh").read_text()
        check = script.index("python3 tools/check_release_text.py")
        self.assertLess(check, script.index("python3 apply.py --reset"))
        self.assertLess(check, script.index('bash tools/release_sign.sh "$UNSIGNED"'))

    def test_publication_checks_text_before_contacting_the_service(self):
        script = (ROOT / "tools/github_release.sh").read_text()
        self.assertLess(script.index("python3 tools/check_release_text.py"), script.index("gh auth status"))


if __name__ == "__main__":
    unittest.main()
