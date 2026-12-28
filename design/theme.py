#!/usr/bin/env python3
"""Generate Orb's Material 3 roles from its teal source colour #0D8070.

Uses materialyoucolor 3.0.4 and the original Material Theme Builder scheme.
Primary chroma is max(48, source), secondary 16, tertiary 24 at hue +60,
and neutrals 4 and 8. Every palette is generated without published overrides.
Run with --write to update Theme.kt, or without arguments to print its roles.
"""
from materialyoucolor.hct import Hct
from materialyoucolor.palettes.tonal_palette import TonalPalette as TP

SOURCE = 0xFF0D8070
src = Hct.from_int(SOURCE)
a1 = TP.from_hue_and_chroma(src.hue, max(48, src.chroma))
a2 = TP.from_hue_and_chroma(src.hue, 16)
a3 = TP.from_hue_and_chroma((src.hue + 60) % 360, 24)
n1 = TP.from_hue_and_chroma(src.hue, 4)
n2 = TP.from_hue_and_chroma(src.hue, 8)
er = TP.from_hue_and_chroma(25, 84)

TONES = {  # role: (palette, light tone, dark tone)
    "primary": (a1, 40, 80), "onPrimary": (a1, 100, 20),
    "primaryContainer": (a1, 90, 30), "onPrimaryContainer": (a1, 10, 90),
    "secondary": (a2, 40, 80), "onSecondary": (a2, 100, 20),
    "secondaryContainer": (a2, 90, 30), "onSecondaryContainer": (a2, 10, 90),
    "tertiary": (a3, 40, 80), "onTertiary": (a3, 100, 20),
    "tertiaryContainer": (a3, 90, 30), "onTertiaryContainer": (a3, 10, 90),
    "error": (er, 40, 80), "onError": (er, 100, 20),
    "errorContainer": (er, 90, 30), "onErrorContainer": (er, 10, 90),
    "background": (n1, 99, 10), "onBackground": (n1, 10, 90),
    "surface": (n1, 99, 10), "onSurface": (n1, 10, 90),
    "surfaceVariant": (n2, 90, 30), "onSurfaceVariant": (n2, 30, 80),
    "outline": (n2, 50, 60), "outlineVariant": (n2, 80, 30),
    "inverseSurface": (n1, 20, 90), "inverseOnSurface": (n1, 95, 20),
    "inversePrimary": (a1, 80, 40), "scrim": (n1, 0, 0),
    "surfaceDim": (n1, 87, 6), "surfaceBright": (n1, 98, 24),
    "surfaceContainerLowest": (n1, 100, 4), "surfaceContainerLow": (n1, 96, 10),
    "surfaceContainer": (n1, 94, 12), "surfaceContainerHigh": (n1, 92, 17),
    "surfaceContainerHighest": (n1, 90, 22),
}
TONES["surfaceTint"] = (a1, 40, 80)
for family, palette in (("primary", a1), ("secondary", a2), ("tertiary", a3)):
    TONES[family + "Fixed"] = (palette, 90, 90)
    TONES[family + "FixedDim"] = (palette, 80, 80)
    TONES["on" + family.title() + "Fixed"] = (palette, 10, 10)
    TONES["on" + family.title() + "FixedVariant"] = (palette, 30, 30)


def colours(mode):
    index = {"light": 1, "dark": 2}[mode]
    return {role: spec[0].tone(spec[index]) for role, spec in TONES.items()}


def render(mode):
    return "\n".join(f"    {role} = Color(0x{value:08X})," for role, value in colours(mode).items())


def write_theme():
    import re
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "overlay/util/src/commonMain/kotlin/theme/Theme.kt"
    text = path.read_text()
    for name, mode in (("lightScheme", "light"), ("greyScheme", "dark")):
        text, count = re.subn(rf"val {name} = \w+ColorScheme\(.*?\n\)",
                             f"val {name} = {mode}ColorScheme(\n{render(mode)}\n)", text, flags=re.S)
        assert count == 1, name
    values = {"orbSource": SOURCE, "orbAccent": colours("light")["primary"],
              "coreGrey": colours("dark")["surface"],
              "coreDarkGrey": colours("dark")["surfaceContainerHighest"]}
    for name, value in values.items():
        text, count = re.subn(rf"val {name} = Color\(0x[0-9A-Fa-f]+\)",
                             f"val {name} = Color(0x{value:08X})", text)
        assert count == 1, name
    text = re.sub(r"(val lightExtendedColors = ExtendedColors\(\n    primary20 = )Color\(0x[0-9A-Fa-f]+\)",
                  lambda m: m[1] + f"Color(0x{a1.tone(20):08X})", text)
    text = re.sub(r"(val darkExtendedColors = ExtendedColors\(\n    primary20 = )Color\(0x[0-9A-Fa-f]+\),\n    onPrimary20 = Color\(0x[0-9A-Fa-f]+\)",
                  lambda m: m[1] + f"Color(0x{a1.tone(80):08X}),\n    onPrimary20 = Color(0x{a1.tone(20):08X})", text)
    path.write_text(text)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write:
        write_theme()
    else:
        for mode in ("light", "dark"):
            print(f"// {mode}\n{render(mode)}")
