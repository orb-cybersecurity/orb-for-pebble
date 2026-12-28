#!/usr/bin/env python3
"""Make streams with libspeex that the tests of Orb's Speex decoder compare it with.

Usage: python3 tools/speex_reference/speex_reference.py SPEEX OUT [--seed N] [--rounds N]
       python3 tools/speex_reference/speex_reference.py SPEEX --speed

Orb decodes the voice audio of a watch in Kotlin (overlay/orb/speex) and builds no C code. This script
is for the maintainer. It compiles libspeex and speex_reference.c for this machine, encodes and damages
streams, and records what libspeex decodes them to. SPEEX is a checkout of
https://gitlab.xiph.org/xiph/speex.git at the commit below, the version Orb shipped before.

The file in the repository is seed 1, one round:

    python3 tools/speex_reference/speex_reference.py ../speex overlay/orb/speex/test-data/streams.dat

To compare many more streams, make a file with another seed and give it to the tests:

    python3 tools/speex_reference/speex_reference.py ../speex /tmp/more.dat --seed 1000 --rounds 300
    cd mobileapp && ./gradlew :speex:testAndroidHostTest --rerun -Porb.speex.streams=/tmp/more.dat

The C code adds signed numbers past the range of an int in loud streams, and then its result depends on
the compiler. The library in Orb's APK was built with the NDK's Clang, and Orb's decoder gives the samples
of that one. The option -fwrapv and one change to filters.c make other compilers give them too: the sum
of squares in compute_rms16() is shifted as an unsigned number. --as-is leaves both out, for a comparison
with a Clang named in $CC.
"""
import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORDING = HERE.parent.parent / "overlay" / "orb" / "speex" / "test-data" / "speex-frames.dat"
COMMIT = "05895229896dc942d453446eba6f9f5ddcf95422"
SOURCES = """bits cb_search exc_10_16_table exc_10_32_table exc_20_32_table exc_5_256_table exc_5_64_table
exc_8_128_table filters gain_table gain_table_lbr hexc_10_32_table hexc_table high_lsp_tables lpc lsp
lsp_tables_nb ltp modes modes_wb nb_celp quant_lsp sb_celp speex speex_callbacks stereo vbr vq window""".split()
SIGNED = "sum = ADD32(sum,SHR32(sum2,6));"
UNSIGNED = "sum = ADD32(sum,(spx_word32_t)((spx_uint32_t)sum2>>6));"
# What configure would write. The same types are in every build for Android.
TYPES = """#include <stdint.h>
typedef int16_t spx_int16_t;
typedef uint16_t spx_uint16_t;
typedef int32_t spx_int32_t;
typedef uint32_t spx_uint32_t;
"""


def build(speex: Path, work: Path, as_is: bool) -> Path:
    library = speex / "libspeex"
    head = subprocess.run(["git", "-C", str(speex), "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    if head.stdout.strip() != COMMIT:
        sys.exit(f"{speex} is at {head.stdout.strip()}, expected {COMMIT}")
    if subprocess.run(["git", "-C", str(speex), "diff", "--quiet", "HEAD"]).returncode:
        sys.exit(f"{speex} has changes")
    (work / "speex_config_types.h").write_text(TYPES)
    sources = [HERE / "speex_reference.c", *(library / f"{name}.c" for name in SOURCES if as_is or name != "filters")]
    options = []
    if not as_is:
        text = (library / "filters.c").read_text()
        if text.count(SIGNED) != 3:
            sys.exit("filters.c is not the expected one")
        # The first of the three is in compute_rms(), which only the encoder uses.
        (work / "filters.c").write_text(text.replace(SIGNED, UNSIGNED))
        sources.append(work / "filters.c")
        options = ["-fwrapv"]
    program = work / "speex_reference"
    subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-O2", *options, "-DFIXED_POINT", "-DDISABLE_NOTIFICATIONS",
                    "-DEXPORT=", "-I", str(work), "-I", str(speex / "include"), "-I", str(library),
                    *map(str, sources), "-lm", "-o", str(program)], check=True)
    return program


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("speex", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--speed", action="store_true", help="time the decoder instead")
    parser.add_argument("--as-is", action="store_true", help="compile libspeex without the two changes")
    arguments = parser.parse_args()
    if not arguments.speed and arguments.out is None:
        parser.error("OUT is missing")
    with tempfile.TemporaryDirectory(prefix="orb-speex.") as work:
        program = build(arguments.speex, Path(work), arguments.as_is)
        command = ([program, "speed", RECORDING, "300"] if arguments.speed else
                   [program, "streams", RECORDING, arguments.out, arguments.seed, arguments.rounds])
        return subprocess.run(list(map(str, command))).returncode


if __name__ == "__main__":
    sys.exit(main())
