"""Contrast checks on the colours shipped in Theme.kt, without a rendering device."""
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THEME = ROOT / "overlay/util/src/commonMain/kotlin/theme/Theme.kt"


def luminance(argb):
    channels = [(argb >> shift & 255) / 255 for shift in (16, 8, 0)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
    return sum(v * weight for v, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(a, b):
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi + 0.05) / (lo + 0.05)


def schemes():
    text = THEME.read_text()
    values = {name: int(value, 16) for name, value in
              re.findall(r"val (\w+) = Color\(0x([0-9A-Fa-f]+)\)", text)}
    values.update({"Color.Black": 0xff000000, "Color.White": 0xffffffff})
    result = {}
    for name in ("greyScheme", "lightScheme", "blackScheme", "onboardingScheme"):
        base, body = re.search(rf"val {name} = (\w+(?:\.copy)?)\((.*?)\n\)", text, re.S).groups()
        result[name] = result[base[:-5]].copy() if base.endswith(".copy") else {}
        for role, value in re.findall(r"(\w+) = (Color\(0x[0-9A-Fa-f]+\)|[\w.]+),", body):
            result[name][role] = int(value[8:-1], 16) if value.startswith("Color(0x") else values[value]
    return result


def pairs(colours):
    for name in colours:
        if name.startswith("on"):
            role = name[2].lower() + name[3:]
            if name.endswith("FixedVariant"):
                role = role.removesuffix("Variant")
            yield role, name
            if role.endswith("Fixed"):
                yield role + "Dim", name
    yield "inverseSurface", "inverseOnSurface"
    yield "inverseSurface", "inversePrimary"
    for role in colours:
        if role.startswith("surfaceContainer") or role in ("surfaceDim", "surfaceBright"):
            yield role, "onSurface"
            yield role, "onSurfaceVariant"


class ThemeTest(unittest.TestCase):
    def test_source_is_orb_teal_without_published_overrides(self):
        source = (ROOT / "design/theme.py").read_text()
        self.assertIn("SOURCE = 0xFF0D8070", source)
        self.assertNotIn("PUBLISHED", source)
        self.assertNotIn("grapheneSource", THEME.read_text())

    def test_every_text_pair_has_at_least_four_point_five_contrast(self):
        checked = []
        for scheme, colours in schemes().items():
            for background, foreground in pairs(colours):
                with self.subTest(scheme=scheme, background=background, foreground=foreground):
                    ratio = contrast(colours[background], colours[foreground])
                    checked.append(ratio)
                    self.assertGreaterEqual(ratio, 4.5)
        print(f"Checked {len(checked)} text pairs; lowest contrast {min(checked):.3f}:1")

    def test_extended_text_pairs_have_at_least_four_point_five_contrast(self):
        text = THEME.read_text()
        palette = (ROOT / "mobileapp/util/src/commonMain/kotlin/theme/Color.kt").read_text()
        values = {name: int(value, 16) for name, value in
                  re.findall(r"val (\w+) = Color\(0x([0-9A-Fa-f]+)\)", palette)}
        for name, target in re.findall(r"val (\w+) = (\w+)\s*$", palette, re.M):
            values[name] = values[target]
        for mode in ("light", "dark"):
            body = re.search(rf"val {mode}ExtendedColors = ExtendedColors\((.*?)\n\)", text, re.S)[1]
            roles = {}
            for role, value in re.findall(r"(\w+) = (Color\(0x[0-9A-Fa-f]+\)|\w+),", body):
                roles[role] = int(value[8:-1], 16) if value.startswith("Color(0x") else values[value]
            for role in ("primary20", "warning", "success"):
                with self.subTest(mode=mode, role=role):
                    self.assertGreaterEqual(contrast(roles[role], roles["on" + role[0].upper() + role[1:]]), 4.5)

    @unittest.skipUnless(importlib.util.find_spec("materialyoucolor"), "install materialyoucolor to check regeneration")
    def test_shipped_roles_match_generator(self):
        spec = importlib.util.spec_from_file_location("orb_theme", ROOT / "design/theme.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for scheme, mode in (("lightScheme", "light"), ("greyScheme", "dark")):
            self.assertEqual(module.colours(mode), schemes()[scheme])


if __name__ == "__main__":
    unittest.main()
