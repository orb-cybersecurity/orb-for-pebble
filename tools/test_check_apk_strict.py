"""Tests for the strict settings rules of check_apk.py.

Every rule gets an APK, a library, a dex file or a manifest that breaks that rule and nothing else,
next to one that breaks none. The inputs are built here, byte by byte, so no Android tool is needed.

With ORB_APK set to a release APK the last class also breaks that APK, one rule at a time, and runs
the whole check on each copy. That part needs aapt2.
"""
import contextlib
import io
import os
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

import accrescent_rules
import check_apk
from check_apk import (NOTICES, ALLOWED_CALLS, ALLOWED_IMPORTS, ALLOWED_SYSTEM_LIBRARIES, DEX_LOADERS, EXTENSION,
                       FORBIDDEN_CALLS, FORBIDDEN_IMPORTS, LIBRARY_PROPERTIES, SQLITE_CONNECTION, SQLITE_DRIVER,
                       SQLITE_LOADER, SQLITE_NATIVE, WEBVIEW_META_DATA, Elf, Node, check_code_loading, check_dex_code,
                       check_elf, check_manifest, check_packaging, check_strict_manifest, dex_code, dex_strings, main)

RX, RW, RWX = 5, 6, 7
PAGE = 0x4000


def make_elf(wide=True, imports=("malloc", "free"), exports=("JNI_OnLoad",), stack=RW, code=RX, data=RW,
             textrel=None, gnu_hash=False, kind=3, align=PAGE, paths=()):
    """A shared library with program headers, a dynamic section, symbols and a hash table."""
    header, phdr = (64, 56) if wide else (52, 32)
    segments = 3 + (stack is not None)
    names = b"\x00"
    symbols = [(0, 0)]  # (offset of the name, section), section 0 for an import
    for section, group in ((0, imports), (7, exports)):
        for name in group:
            symbols.append((len(names), section))
            names += name.encode() + b"\x00"
    links = [(Elf.DT_NEEDED, "libc.so"), *paths]  # (tag, library or folder)
    texts = {}
    for _, value in links:
        texts[value] = len(names)
        names += value.encode() + b"\x00"
    if gnu_hash:
        first = 1 + len(imports)
        chain = [2 * index for index in range(len(exports))]
        if chain:
            chain[-1] |= 1
        table = struct.pack("<IIII", 1, first, 1, 0) + bytes(8 if wide else 4)
        table += struct.pack("<I", first if exports else 0) + b"".join(struct.pack("<I", c) for c in chain)
    else:
        table = struct.pack("<II", 1, len(symbols)) + bytes(4 * (1 + len(symbols)))
    packed = b"".join(struct.pack("<IBBHQQ", name, 0x12, 0, section, 0, 0) if wide
                      else struct.pack("<IIIBBH", name, 0, 0, 0x12, 0, section) for name, section in symbols)
    hash_at = header + phdr * segments
    symbols_at = hash_at + len(table)
    names_at = symbols_at + len(packed)
    dynamic_at = names_at + len(names)
    entries = [(Elf.DT_GNU_HASH if gnu_hash else Elf.DT_HASH, hash_at), (Elf.DT_STRTAB, names_at),
               (Elf.DT_SYMTAB, symbols_at), (10, len(names)), (11, 24 if wide else 16),
               (Elf.DT_FLAGS, 8 | (Elf.DF_TEXTREL if textrel == "flag" else 0))]
    entries += [(tag, texts[value]) for tag, value in links]
    if textrel == "tag":
        entries.append((Elf.DT_TEXTREL, 0))
    dynamic = b"".join(struct.pack("<QQ" if wide else "<II", *entry) for entry in entries + [(0, 0)])
    end = dynamic_at + len(dynamic)

    def segment(kind, flags, offset, address, size, alignment):
        if wide:
            return struct.pack("<IIQQQQQQ", kind, flags, offset, address, address, size, size, alignment)
        return struct.pack("<IIIIIIII", kind, offset, address, address, size, size, flags, alignment)

    # The second segment is loaded one page above its place in the file, as a linker lays it out.
    table_of_segments = segment(Elf.LOAD, code, 0, 0, dynamic_at, align)
    table_of_segments += segment(Elf.LOAD, data, dynamic_at, dynamic_at + align, len(dynamic), align)
    table_of_segments += segment(Elf.DYNAMIC, RW, dynamic_at, dynamic_at + align, len(dynamic), 8)
    if stack is not None:
        table_of_segments += segment(Elf.GNU_STACK, stack, 0, 0, 0, 0)
    ident = b"\x7fELF" + bytes([2 if wide else 1, 1, 1]) + bytes(9)
    if wide:
        start = ident + struct.pack("<HHIQQQIHHHHHH", kind, 183, 1, 0, header, 0, 0, header, phdr, segments, 64, 0, 0)
    else:
        start = ident + struct.pack("<HHIIIIIHHHHHH", kind, 40, 1, 0, header, 0, 0, header, phdr, segments, 40, 0, 0)
    image = start + table_of_segments + table + packed + names + dynamic
    assert len(image) == end
    return image


def uleb(value):
    out = bytearray()
    while True:
        out.append(value & 0x7F | (0x80 if value > 0x7F else 0))
        value >>= 7
        if not value:
            return bytes(out)


def call(owner, name, opcode=0x71):
    """An invoke instruction, to be placed in a method body of make_dex."""
    return ("call", owner, name, opcode)


def text(value, opcode=0x1A):
    """An instruction that loads a string, to be placed in a method body of make_dex."""
    return ("text", value, opcode)


def make_dex(classes, strings=(), handles=(), virtual=()):
    """A dex file with the parts check_apk.py reads.

    `classes` maps a class to its methods, and a method to its body. A body is a list of 16-bit code
    units, call() and text() entries, or None for a native method. `handles` lists the (kind, class,
    method) of the method handles, `virtual` the names of the methods that go into the list of
    virtual methods. The others are direct methods.
    """
    methods, pool = [(owner, name) for _, owner, name in handles], set(strings)
    for owner, members in classes.items():
        for name, body in members.items():
            methods.append((owner, name))
            for item in body or ():
                if isinstance(item, tuple) and item[0] == "call":
                    methods.append((item[1], item[2]))
                elif isinstance(item, tuple):
                    pool.add(item[1])
    methods = sorted(set(methods))
    types = sorted({owner for owner, _ in methods})
    pool |= set(types) | {name for _, name in methods}
    pool = sorted(pool)
    strings_at = 0x70
    types_at = strings_at + 4 * len(pool)
    methods_at = types_at + 4 * len(types)
    classes_at = methods_at + 8 * len(methods)
    data = bytearray(classes_at + 32 * len(classes))
    data[:8] = b"dex\n039\x00"
    struct.pack_into("<II", data, 0x38, len(pool), strings_at)
    struct.pack_into("<II", data, 0x40, len(types), types_at)
    struct.pack_into("<II", data, 0x58, len(methods), methods_at)
    struct.pack_into("<II", data, 0x60, len(classes), classes_at)
    for index, text in enumerate(pool):
        struct.pack_into("<I", data, strings_at + 4 * index, len(data))
        data += uleb(len(text)) + text.encode() + b"\x00"
    for index, name in enumerate(types):
        struct.pack_into("<I", data, types_at + 4 * index, pool.index(name))
    for index, (owner, name) in enumerate(methods):
        struct.pack_into("<HHI", data, methods_at + 8 * index, types.index(owner), 0, pool.index(name))
    for index, (owner, members) in enumerate(classes.items()):
        rows = []
        for name, body in members.items():
            offset = 0
            if body is not None:
                units = []
                for item in body:
                    if isinstance(item, tuple) and item[0] == "text":
                        units += [item[2], pool.index(item[1])] + [0] * (item[2] - 0x1A)
                    elif isinstance(item, tuple):
                        size = 4 if item[3] in (0xFA, 0xFB) else 3
                        units += [item[3], methods.index((item[1], item[2]))] + [0] * (size - 2)
                    else:
                        units.append(item)
                units.append(0x000E)  # return-void
                data += bytes(-len(data) % 4)
                offset = len(data)
                data += struct.pack("<HHHHII", 1, 0, 1, 0, 0, len(units)) + struct.pack(f"<{len(units)}H", *units)
            rows.append((name in virtual, methods.index((owner, name)), offset))
        rows.sort()
        struct.pack_into("<IIIIIIII", data, classes_at + 32 * index, types.index(owner), 1, 0xFFFFFFFF, 0,
                         0xFFFFFFFF, 0, len(data), 0)
        lists = [[row[1:] for row in rows if row[0] == kind] for kind in (False, True)]
        data += uleb(0) + uleb(0) + uleb(len(lists[0])) + uleb(len(lists[1]))
        for methods_of_a_kind in lists:
            previous = 0
            for method, offset in methods_of_a_kind:
                data += uleb(method - previous) + uleb(0x9) + uleb(offset)
                previous = method
    data += bytes(-len(data) % 4)
    handles_at = len(data)
    for kind, owner, name in handles:
        data += struct.pack("<HHHH", kind, 0, methods.index((owner, name)), 0)
    struct.pack_into("<I", data, 0x34, len(data))
    items = [(0x0000, 1, 0), (0x0005, len(methods), methods_at)] + [(0x0008, len(handles), handles_at)] * bool(handles)
    data += struct.pack("<I", len(items)) + b"".join(struct.pack("<HHII", kind, 0, size, at) for kind, size, at in items)
    struct.pack_into("<I", data, 0x20, len(data))
    return bytes(data)


def code_problems(dex):
    strings = dex_strings(dex)
    return check_code_loading(strings, dex_code(dex, strings))


def write_zip(path, entries):
    """Write (name, data, options) entries. Options: deflate, align, shift (bytes past the alignment)."""
    out, central = bytearray(), []
    for name, data, *rest in entries:
        options = rest[0] if rest else {}
        raw = name.encode()
        method, body = 0, data
        if options.get("deflate"):
            packer = zlib.compressobj(1, zlib.DEFLATED, -15)
            method, body = 8, packer.compress(data) + packer.flush()
        pad = -(len(out) + 30 + len(raw)) % options.get("align", 1) + options.get("shift", 0)
        crc = zlib.crc32(data)
        central.append(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, method, 0, 0x21, crc, len(body),
                                   len(data), len(raw), 0, 0, 0, 0, 0, len(out)) + raw)
        out += struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, method, 0, 0x21, crc, len(body), len(data),
                           len(raw), pad) + raw + bytes(pad) + body
    start = len(out)
    out += b"".join(central)
    out += struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(central), len(central), len(out) - start, start, 0)
    Path(path).write_bytes(out)


LOADER = {"Lorb/Codec;": {"<clinit>": [call("Ljava/lang/System;", "loadLibrary")]}}
STORED = {"align": PAGE}


def clean_entries():
    return [("AndroidManifest.xml", b"\x03\x00\x08\x00"),
            ("classes.dex", make_dex(LOADER), {"deflate": True}),
            ("assets/startup.js", b"// script\n", {"deflate": True}),
            ("lib/arm64-v8a/libsqliteJni.so", make_elf(gnu_hash=True), STORED),
            ("lib/armeabi-v7a/libsqliteJni.so", make_elf(wide=False, align=0x1000), STORED),
            *((name, b"licence") for name in NOTICES)]


class Apk:
    """Test APKs in a folder that the test removes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def apk(self, entries, name="app.apk"):
        path = self.folder / name
        write_zip(path, entries)
        return str(path)

    def run_main(self, path):
        """The exit code and the output of the whole check, with a stand-in for the manifest part."""
        out = io.StringIO()
        with mock.patch("check_apk.check_manifest", return_value=[]), \
                mock.patch("sys.argv", ["check_apk.py", path]), contextlib.redirect_stdout(out):
            return main(), out.getvalue()


class NativeLibraryRulesTest(unittest.TestCase):
    def problems(self, name="lib/arm64-v8a/libsqliteJni.so", **changes):
        return check_elf(name, make_elf(**changes))[0]

    def test_clean_libraries_pass(self):
        for changes in ({}, {"wide": False}, {"gnu_hash": True}, {"wide": False, "gnu_hash": True},
                        {"gnu_hash": True, "exports": ()}, {"gnu_hash": True, "exports": (), "imports": ("free",)},
                        {"imports": ()}):
            with self.subTest(changes):
                self.assertEqual([], self.problems(**changes))

    def test_the_reader_finds_the_imports(self):
        for wide in (True, False):
            for gnu_hash in (True, False):
                with self.subTest(wide=wide, gnu_hash=gnu_hash):
                    elf = Elf(make_elf(wide=wide, gnu_hash=gnu_hash, imports=("malloc", "ptrace"),
                                       exports=("JNI_OnLoad", "Java_orb_decode", "mprotect")))
                    self.assertEqual({"malloc", "ptrace"}, elf.imports())
                    self.assertEqual(6, elf.symbol_count())
                    alone = Elf(make_elf(wide=wide, gnu_hash=gnu_hash, imports=("malloc", "ptrace"), exports=()))
                    self.assertEqual({"malloc", "ptrace"}, alone.imports())

    def test_text_relocations_fail(self):
        for wide in (True, False):
            for textrel in ("tag", "flag"):
                with self.subTest(wide=wide, textrel=textrel):
                    self.assertEqual(["native library lib/arm64-v8a/libsqliteJni.so: has text relocations"],
                                     self.problems(wide=wide, textrel=textrel))

    def test_an_executable_stack_fails(self):
        for wide in (True, False):
            with self.subTest(wide=wide):
                self.assertEqual(["native library lib/arm64-v8a/libsqliteJni.so: asks for an executable stack"],
                                 self.problems(wide=wide, stack=RWX))
                self.assertEqual(["native library lib/arm64-v8a/libsqliteJni.so: "
                                  "does not mark its stack as not executable"], self.problems(wide=wide, stack=None))

    def test_a_writable_and_executable_segment_fails(self):
        for wide in (True, False):
            for changes in ({"code": RWX}, {"data": RWX}):
                with self.subTest(wide=wide, changes=changes):
                    self.assertEqual(["native library lib/arm64-v8a/libsqliteJni.so: "
                                      "has a segment that is writable and executable"],
                                     self.problems(wide=wide, **changes))

    def test_every_forbidden_import_fails(self):
        self.assertEqual(set("ptrace mprotect pkey_mprotect memfd_create mmap mmap64 syscall dlopen android_dlopen_ext "
                             "dlsym dlvsym execl execle execlp execv execve execvp execvpe fexecve posix_spawn "
                             "posix_spawnp system popen".split()), FORBIDDEN_IMPORTS.keys())
        for symbol, what in FORBIDDEN_IMPORTS.items():
            for wide in (True, False):
                for gnu_hash in (True, False):
                    with self.subTest(symbol=symbol, wide=wide, gnu_hash=gnu_hash):
                        self.assertEqual(
                            [f"native library lib/arm64-v8a/libother.so: imports {symbol} ({what})"],
                            self.problems("lib/arm64-v8a/libother.so", wide=wide, gnu_hash=gnu_hash,
                                          imports=("malloc", symbol, "free")))

    def test_a_function_of_the_library_itself_with_such_a_name_passes(self):
        self.assertEqual([], self.problems(exports=("JNI_OnLoad", "system", "dlopen")))
        self.assertEqual([], self.problems(imports=("dlopen_helper", "my_ptrace", "mprotect2")))

    def test_an_exception_holds_for_the_named_library_and_import_only(self):
        self.assertEqual({"libsqliteJni.so": {"dlopen", "dlsym", "mmap", "mmap64"}},
                         {k: set(v) for k, v in ALLOWED_IMPORTS.items()})
        for library, symbols in ALLOWED_IMPORTS.items():
            self.assertEqual([], self.problems(f"lib/arm64-v8a/{library}", imports=tuple(symbols)))
            self.assertEqual(len(symbols), len(self.problems("lib/arm64-v8a/libother.so", imports=tuple(symbols))))
        self.assertEqual(1, len(self.problems("lib/arm64-v8a/libsqliteJni.so", imports=("syscall",))))
        self.assertEqual(5, len(self.problems("lib/arm64-v8a/libother.so",
                                              imports=("dlopen", "dlsym", "mmap", "mmap64", "syscall"))))
        self.assertEqual(["native library lib/arm64-v8a/libsqliteJni.so: imports ptrace (native debugging)"],
                         self.problems("lib/arm64-v8a/libsqliteJni.so", imports=("dlopen", "ptrace")))

    def test_a_library_that_brings_its_own_search_path_fails(self):
        self.assertEqual([], self.problems(paths=[(Elf.DT_NEEDED, "libm.so")]))
        for wide in (True, False):
            for tag, value in ((Elf.DT_RUNPATH, "/data/local/tmp"), (Elf.DT_RPATH, "$ORIGIN/../x"),
                               (Elf.DT_NEEDED, "/data/data/orb/files/libplugin.so")):
                with self.subTest(wide=wide, tag=tag):
                    self.assertEqual(["native library lib/arm64-v8a/libsqliteJni.so: takes libraries from a path, "
                                      f"not from the APK or the system: {value}"],
                                     self.problems(wide=wide, paths=[(tag, value)]))

    def test_an_empty_table_of_gnu_ld_does_not_hide_the_imports(self):
        image = bytearray(make_elf(gnu_hash=True, imports=("ptrace",), exports=()))
        table = next(value for tag, value in Elf(bytes(image)).dynamic if tag == Elf.DT_GNU_HASH)
        self.assertEqual(2, struct.unpack_from("<I", image, table + 4)[0])  # as lld writes it: past the imports
        struct.pack_into("<I", image, table + 4, 1)  # as GNU ld writes it
        self.assertEqual(["native library lib/x/liba.so: cannot be read "
                          "(its symbol hash table does not count the imports)"],
                         check_elf("lib/x/liba.so", bytes(image))[0])

    def test_several_problems_are_all_reported(self):
        self.assertEqual(4, len(self.problems(textrel="tag", stack=RWX, code=RWX, imports=("ptrace",))))

    def test_what_is_not_a_shared_library_fails(self):
        self.assertEqual(["native library lib/x/liba.so: is not a shared library"],
                         check_elf("lib/x/liba.so", make_elf(kind=2))[0])
        whole = make_elf()
        big_endian = whole[:5] + b"\x02" + whole[6:]
        for name, data in (("text", b"#!/system/bin/sh\n"), ("empty", b""), ("cut header", whole[:40]),
                           ("cut segments", whole[:100]), ("cut symbols", whole[:330]), ("big endian", big_endian)):
            with self.subTest(name):
                problems = check_elf("lib/x/liba.so", data)[0]
                self.assertEqual(1, len(problems))
                self.assertIn("cannot be read", problems[0])

    def test_a_library_whose_imports_cannot_be_counted_fails(self):
        image = bytearray(make_elf())
        elf = Elf(bytes(image))
        dynamic = next(offset for kind, _, offset, *_ in elf.segments if kind == Elf.DYNAMIC)
        struct.pack_into("<Q", image, dynamic, 0x70000000)  # the hash table entry becomes an unknown one
        problems = check_elf("lib/x/liba.so", bytes(image))[0]
        self.assertEqual(["native library lib/x/liba.so: cannot be read (no symbol hash table)"], problems)

    def test_page_size_is_taken_from_the_library(self):
        self.assertEqual(0x4000, check_elf("lib/x/liba.so", make_elf())[1])
        self.assertEqual(0x1000, check_elf("lib/x/liba.so", make_elf(align=0x1000))[1])
        self.assertEqual(0x1000, check_elf("lib/x/liba.so", make_elf(align=0x10))[1])
        self.assertEqual(0x10000, check_elf("lib/x/liba.so", make_elf(align=0x10000))[1])


OTHER_LIBRARY = "lib/arm64-v8a/libandroidx.graphics.path.so"


class PackagingRulesTest(Apk, unittest.TestCase):
    LIBRARY = "lib/arm64-v8a/libsqliteJni.so"

    def problems(self, change):
        entries = clean_entries()
        change(entries)
        return check_packaging(self.apk(entries))

    def replace(self, name, **options):
        def change(entries):
            index = next(i for i, entry in enumerate(entries) if entry[0] == name)
            entries[index] = (name, entries[index][1], options)
        return change

    def test_a_clean_apk_passes(self):
        self.assertEqual([], self.problems(lambda entries: None))
        self.assertEqual((0, True), (lambda code, out: (code, "OK" in out))(*self.run_main(self.apk(clean_entries()))))

    def test_a_compressed_library_fails(self):
        self.assertEqual([f"native library {self.LIBRARY}: is compressed, so it cannot be loaded from the APK"],
                         self.problems(self.replace(self.LIBRARY, deflate=True)))

    def test_a_library_that_is_not_page_aligned_fails(self):
        for options in ({"align": PAGE, "shift": 1}, {"align": PAGE, "shift": 4}, {"align": PAGE, "shift": 0x1000},
                        {"align": PAGE, "shift": 0x2000}, {"align": 4, "shift": 2}):
            with self.subTest(options):
                problems = self.problems(self.replace(self.LIBRARY, **options))
                self.assertEqual(1, len(problems), problems)
                self.assertRegex(problems[0], rf"^native library {self.LIBRARY}: starts at byte \d+ of the APK, "
                                              r"which is not a multiple of its page size 16384$")

    def test_alignment_follows_the_page_size_of_each_library(self):
        small = "lib/armeabi-v7a/libsqliteJni.so"  # linked for 4096-byte pages
        self.assertEqual([], self.problems(self.replace(small, align=PAGE, shift=0x1000)))
        self.assertEqual([], self.problems(self.replace(small, align=PAGE, shift=PAGE)))
        self.assertEqual(1, len(self.problems(self.replace(small, align=PAGE, shift=0x800))))

    def test_other_files_under_lib_fail(self):
        for name in ("lib/arm64-v8a/wrap.sh", "lib/arm64-v8a/gdbserver", "lib/arm64-v8a/lldb-server",
                     "lib/libsqliteJni.so", "lib/arm64-v8a/sub/libx.so", "lib/arm64-v8a/speex.so"):
            with self.subTest(name):
                self.assertEqual([f"{name}: a file under lib/ that is not a native library"],
                                 self.problems(lambda entries: entries.append((name, make_elf(), STORED))))

    def test_native_code_outside_lib_fails(self):
        for name in ("assets/libextra.so", "assets/payload.bin", "res/raw/tool", "libroot.so"):
            for options in ({}, {"deflate": True}):
                with self.subTest(name, options=options):
                    self.assertEqual([f"{name}: native code outside lib/"],
                                     self.problems(lambda entries: entries.append((name, make_elf(), options))))

    def test_dex_code_outside_classes_dex_fails(self):
        dex = make_dex(LOADER)
        for name in ("assets/extra.dex", "assets/plugin.bin", "res/raw/code", "classes-extra.dex", "sub/classes2.dex"):
            with self.subTest(name):
                self.assertEqual([f"{name}: dex code outside classes.dex"],
                                 self.problems(lambda entries: entries.append((name, dex, {"deflate": True}))))
        self.assertEqual([], self.problems(lambda entries: entries.append(("classes2.dex", dex))))
        self.assertEqual(["assets/c.bin: dex code outside classes.dex"],
                         self.problems(lambda entries: entries.append(("assets/c.bin", b"cdex001\x00"))))

    def test_a_broken_library_in_an_apk_fails(self):
        problems = self.problems(lambda entries: entries.append(
            ("lib/arm64-v8a/libbad.so", make_elf(imports=("ptrace",), stack=RWX), STORED)))
        self.assertEqual(["native library lib/arm64-v8a/libbad.so: asks for an executable stack",
                          "native library lib/arm64-v8a/libbad.so: imports ptrace (native debugging)"], problems)

    def test_the_whole_check_fails_on_each_kind_of_violation(self):
        violations = {
            "is compressed": self.replace(self.LIBRARY, deflate=True),
            "not a multiple of its page size": self.replace(self.LIBRARY, align=PAGE, shift=1),
            "has text relocations": lambda e: e.append((OTHER_LIBRARY, make_elf(textrel="flag"), STORED)),
            "executable stack": lambda e: e.append((OTHER_LIBRARY, make_elf(stack=RWX), STORED)),
            "writable and executable": lambda e: e.append((OTHER_LIBRARY, make_elf(code=RWX), STORED)),
            "imports ptrace": lambda e: e.append((OTHER_LIBRARY, make_elf(imports=("ptrace",)), STORED)),
            "imports mprotect": lambda e: e.append((OTHER_LIBRARY, make_elf(imports=("mprotect",)), STORED)),
            "imports memfd_create": lambda e: e.append(
                (OTHER_LIBRARY, make_elf(imports=("memfd_create",)), STORED)),
            "not from AndroidX, and Orb builds no native code": lambda e: e.append(
                ("lib/arm64-v8a/liborb.so", make_elf(), STORED)),
            "holds a Speex decoder in C": lambda e: e.append(
                (OTHER_LIBRARY, make_elf(exports=("speex_decode_int",)), STORED)),
            f"the licence text {NOTICES[1]} is missing": lambda e: e.remove((NOTICES[1], b"licence")),
            "the code refers to the native voice decoder": lambda e: e.append(
                ("classes2.dex", make_dex(LOADER, strings=["speex_codec"]))),
            "imports dlopen": lambda e: e.append((OTHER_LIBRARY, make_elf(imports=("dlopen",)), STORED)),
            "not a native library": lambda e: e.append(("lib/arm64-v8a/wrap.sh", b"#!/system/bin/sh\n")),
            "native code outside lib/": lambda e: e.append(("assets/tool", make_elf())),
            "dex code outside classes.dex": lambda e: e.append(("assets/more.dex", make_dex(LOADER))),
            "names the dex class loader dalvik.system.DexClassLoader": lambda e: e.append(
                ("classes2.dex", make_dex(LOADER, strings=["Ldalvik/system/DexClassLoader;"]))),
            "orb.Codec.<clinit> calls java.lang.System.load": lambda e: e.append(
                ("classes2.dex", make_dex({"Lorb/Codec;": {"<clinit>": [call("Ljava/lang/System;", "load")]}}))),
            "classes2.dex: its code cannot be read": lambda e: e.append(
                ("classes2.dex", make_dex({"Lorb/Codec;": {"<clinit>": [0x003E]}}))),
        }
        for text, change in violations.items():
            with self.subTest(text):
                entries = clean_entries()
                change(entries)
                code, out = self.run_main(self.apk(entries))
                self.assertEqual(1, code, out)
                self.assertIn("FAIL", out)
                self.assertIn(text, out)
                self.assertEqual(3, len(out.splitlines()), out)  # the heading, FAIL and this one problem


class CodeLoadingRulesTest(unittest.TestCase):
    def test_loading_a_library_of_the_apk_by_name_passes(self):
        self.assertEqual([], code_problems(make_dex(LOADER)))
        self.assertEqual([], code_problems(make_dex({
            "Lorb/Codec;": {"<clinit>": [call("Ljava/lang/System;", "loadLibrary"),
                                         call("Ljava/lang/Runtime;", "availableProcessors", 0x6E),
                                         call("Ljava/lang/ClassLoader;", "loadClass", 0x6E),
                                         call("Ljava/security/KeyStore;", "load", 0x6E),
                                         call("Ljava/util/ServiceLoader;", "load")],
                            "decode": None}}, strings=["Ljava/net/URLClassLoader;", "dalvik.system.CloseGuard",
                                                       "Ldalvik/annotation/Signature;", "MyDexFile"])))

    def test_every_dex_class_loader_fails_as_a_type_and_as_a_name(self):
        self.assertEqual({"DexClassLoader", "InMemoryDexClassLoader", "PathClassLoader", "BaseDexClassLoader",
                          "DelegateLastClassLoader", "DexFile", "DexPathList"}, set(DEX_LOADERS))
        for loader in DEX_LOADERS:
            for value in (f"Ldalvik/system/{loader};", f"dalvik.system.{loader}", f"[Ldalvik/system/{loader};",
                          f"class dalvik.system.{loader}"):
                with self.subTest(value):
                    self.assertEqual([f"names the dex class loader dalvik.system.{loader}: {value}"],
                                     code_problems(make_dex(LOADER, strings=[value])))

    def test_every_forbidden_call_fails(self):
        self.assertEqual({
            "System": {"load"}, "Runtime": {"load", "exec"}, "ProcessBuilder": {"start", "startPipeline"},
            "Os": {"execv", "execve", "memfd_create"}, "BundledSQLiteDriver": {"addExtension"},
            None: {"createPackageContext", "loadExtension$sqlite_bundled", "access$nativeLoadExtension",
                   "nativeLoadExtension"},
        }, {owner and owner[:-1].split("/")[-1]: {name for other, name in FORBIDDEN_CALLS if other == owner}
            for owner, _ in FORBIDDEN_CALLS})
        for (owner, name), what in FORBIDDEN_CALLS.items():
            owner = owner or "Landroid/content/ContextWrapper;"
            for opcode in (0x6E, 0x71, 0x74, 0x77, 0xFA, 0xFB):  # virtual, static, both /range, both polymorphic
                with self.subTest(owner=owner, name=name, opcode=opcode):
                    classes = {"Lorb/Loader;": {"run": [0x0012, call(owner, name, opcode), 0x0012]}}
                    if owner == SQLITE_DRIVER:
                        classes[SQLITE_DRIVER] = {"addExtension": [], "open": []}
                    target = f"{owner[1:-1].replace('/', '.')}.{name}"
                    self.assertEqual([f"orb.Loader.run calls {target}, which {what}"], code_problems(make_dex(classes)))

    def test_every_caller_is_named(self):
        dex = make_dex({"Lorb/A;": {"one": [call("Ljava/lang/Runtime;", "exec", 0x6E)], "two": []},
                        "Lorb/B;": {"three": [call("Ljava/lang/Runtime;", "exec", 0x6E)]}})
        self.assertEqual(["orb.A.one calls java.lang.Runtime.exec, which runs a program",
                          "orb.B.three calls java.lang.Runtime.exec, which runs a program"], code_problems(dex))

    def test_direct_and_virtual_methods_are_read(self):
        run = [call("Ljava/lang/Runtime;", "exec", 0x6E)]
        classes = {"Lorb/A;": {"a": [], "b": run, "c": [], "d": run}, "Lorb/B;": {"e": run}}
        for virtual in ((), ("a", "b"), ("c", "d"), ("d", "e"), ("a", "b", "c", "d", "e")):
            with self.subTest(virtual):
                self.assertEqual([f"orb.{method} calls java.lang.Runtime.exec, which runs a program"
                                  for method in ("A.b", "A.d", "B.e")], code_problems(make_dex(classes, virtual=virtual)))

    def test_the_one_allowed_load_passes_from_its_caller_only(self):
        self.assertEqual({
            (SQLITE_LOADER, "loadLibrary", "Ljava/lang/System;", "load"),
            (SQLITE_DRIVER, "open", SQLITE_CONNECTION, "loadExtension$sqlite_bundled"),
            (SQLITE_CONNECTION, "loadExtension$sqlite_bundled", SQLITE_NATIVE, "access$nativeLoadExtension"),
            (SQLITE_NATIVE, "access$nativeLoadExtension", SQLITE_NATIVE, "nativeLoadExtension"),
        }, ALLOWED_CALLS.keys())
        body = [call("Ljava/lang/System;", "load"), call("Ljava/lang/System;", "loadLibrary")]
        loader = SQLITE_LOADER
        self.assertEqual([], code_problems(make_dex({loader: {"loadLibrary": body}})))
        for owner, name in ((loader, "other"), ("Landroidx/sqlite/driver/bundled/Other;", "loadLibrary"),
                            ("La/a;", "a")):
            with self.subTest(owner=owner, name=name):
                problems = code_problems(make_dex({owner: {name: body}}))
                self.assertEqual(1, len(problems), problems)
                self.assertIn("calls java.lang.System.load, which loads a native library from a file path", problems[0])
        both = make_dex({loader: {"loadLibrary": body}, "La/a;": {"a": body}})
        self.assertEqual(["a.a.a calls java.lang.System.load, which loads a native library from a file path"],
                         code_problems(both))

    def test_a_reference_without_a_readable_call_fails(self):
        dex = bytearray(make_dex({"Lorb/Loader;": {"run": [call("Ljava/lang/System;", "load")]}}))
        position = dex.index(struct.pack("<H", 0x0071), dex.index(struct.pack("<HHHHII", 1, 0, 1, 0, 0, 4)))
        dex[position:position + 6] = struct.pack("<HHH", 0x00FC, 0, 0)  # invoke-custom, a call site
        self.assertEqual(["refers to java.lang.System.load, which loads a native library from a file path, "
                          "in a way this check cannot follow"], code_problems(bytes(dex)))

    def test_a_method_handle_fails_next_to_a_call_that_may_stay(self):
        loader = {SQLITE_LOADER: {"loadLibrary": [call("Ljava/lang/System;", "load")]}}
        self.assertEqual([], code_problems(make_dex(loader)))
        for kind in (4, 5, 7, 8):  # static, instance, direct, interface
            with self.subTest(kind=kind):
                self.assertEqual(["refers to java.lang.System.load, which loads a native library from a file path, "
                                  "in a way this check cannot follow"],
                                 code_problems(make_dex(loader, handles=[(kind, "Ljava/lang/System;", "load")])))
        self.assertEqual([], code_problems(make_dex(loader, handles=[(4, "Ljava/lang/System;", "loadLibrary")])))
        # A handle for a field holds a field index, which can equal the index of a forbidden method.
        self.assertEqual([], code_problems(make_dex(loader, handles=[(3, "Ljava/lang/System;", "load")])))

    def test_a_second_dex_in_one_file_fails(self):
        second = make_dex({"Lorb/Loader;": {"run": [call("Ljava/lang/Runtime;", "exec")]}})
        with self.assertRaisesRegex(ValueError, "more than one dex"):
            code_problems(make_dex(LOADER) + second)

    def test_data_that_looks_like_a_call_is_not_one_and_code_after_it_is_read(self):
        probe = make_dex({"Lorb/Loader;": {"run": [call("Ljava/lang/System;", "load")]}})
        strings = dex_strings(probe)
        methods = dex_code(probe, strings).methods
        index = methods.index(("Ljava/lang/System;", "load"))
        looks_like_a_call = [0x0071, index, 0x0000, 0x0000]
        for name, payload in (("array", [0x0300, 2, 4, 0] + looks_like_a_call),
                              ("packed switch", [0x0100, 2, 0, 0] + looks_like_a_call),
                              ("sparse switch", [0x0200, 1] + looks_like_a_call)):
            with self.subTest(name):
                quiet = make_dex({"Lorb/Loader;": {"run": [0x0028] + payload,
                                                   "keep": [call("Ljava/lang/System;", "loadLibrary")]},
                                  "Lorb/Other;": {"run": [call("Ljava/lang/System;", "load")]}})
                self.assertEqual(["orb.Other.run calls java.lang.System.load, "
                                  "which loads a native library from a file path"], code_problems(quiet))
                loud = make_dex({"Lorb/Loader;": {"run": [0x0028] + payload + [call("Ljava/lang/Runtime;", "exec")]}})
                self.assertEqual(["orb.Loader.run calls java.lang.Runtime.exec, which runs a program"],
                                 code_problems(loud))

    # Dalvik's instruction lengths in 16-bit units, by opcode, written out from the format of each.
    LENGTHS = {1: "00 01 04 07 0a-12 1d 1e 21 27 28 7b-8f b0-cf",
               2: "02 05 08 13 15 16 19 1a 1c 1f 20 22 23 29 2d-3d 44-6d 90-af d0-e2 fe ff",
               3: "03 06 09 14 17 1b 24-26 2a-2c 6e-72 74-78 fc fd", 4: "fa fb", 5: "18"}
    UNUSED = "3e-43 73 79 7a e3-f9"

    @staticmethod
    def opcodes(ranges):
        for part in ranges.split():
            first, _, last = part.partition("-")
            yield from range(int(first, 16), int(last or first, 16) + 1)

    def test_every_opcode_is_known_or_refused(self):
        seen = [op for ranges in (*self.LENGTHS.values(), self.UNUSED) for op in self.opcodes(ranges)]
        self.assertEqual(list(range(256)), sorted(seen))

    def test_every_instruction_is_stepped_over_by_its_own_length(self):
        # The operands are an opcode that is not in use, so a step that is too short is an error,
        # and a step that is too long swallows the call that follows.
        for length, ranges in self.LENGTHS.items():
            for opcode in self.opcodes(ranges):
                with self.subTest(opcode=hex(opcode)):
                    body = [opcode] + [0x003E] * (length - 1) + [call("Ljava/lang/Runtime;", "exec", 0x6E)]
                    self.assertEqual(["orb.Loader.run calls java.lang.Runtime.exec, which runs a program"],
                                     code_problems(make_dex({"Lorb/Loader;": {"run": body}})))

    def test_code_that_cannot_be_read_is_an_error(self):
        bodies = [("unused opcode", [opcode]) for opcode in self.opcodes(self.UNUSED)]
        bodies.append(("instruction longer than the code", [0x0012, 0x0018]))
        for name, body in bodies:
            with self.subTest(name, body=body):
                with self.assertRaises(ValueError):
                    code_problems(make_dex({"Lorb/Loader;": {"run": body}}))

    # androidx.sqlite's way from the driver to the native method.
    SQLITE = {SQLITE_DRIVER: {"addExtension": [0x0012],
                              "open": [call(SQLITE_CONNECTION, "loadExtension$sqlite_bundled", 0x6E)]},
              SQLITE_CONNECTION: {"loadExtension$sqlite_bundled": [call(SQLITE_NATIVE, "access$nativeLoadExtension")]},
              SQLITE_NATIVE: {"access$nativeLoadExtension": [call(SQLITE_NATIVE, "nativeLoadExtension")],
                              "nativeLoadExtension": None}}

    def test_sqlite_without_an_extension_passes(self):
        self.assertEqual([], check_dex_code({"classes.dex": make_dex(self.SQLITE)}))
        self.assertEqual([], check_dex_code({"classes.dex": make_dex({SQLITE_NATIVE: {"nativeOpen": None}})}))

    def test_adding_an_sqlite_extension_fails_at_every_step(self):
        for owner, name in ((SQLITE_DRIVER, "addExtension"), (SQLITE_CONNECTION, "loadExtension$sqlite_bundled"),
                            (SQLITE_NATIVE, "access$nativeLoadExtension"), (SQLITE_NATIVE, "nativeLoadExtension")):
            for caller, method in (("Lorb/Db;", "open"), (SQLITE_DRIVER, "close"), (SQLITE_LOADER, "loadLibrary")):
                with self.subTest(name=name, caller=caller):
                    classes = {**self.SQLITE, caller: {**self.SQLITE.get(caller, {}), method: [call(owner, name)]}}
                    self.assertEqual([f"{caller[1:-1].replace('/', '.')}.{method} calls "
                                      f"{owner[1:-1].replace('/', '.')}.{name}, which {EXTENSION}"],
                                     code_problems(make_dex(classes)))

    def test_a_renamed_sqlite_method_fails(self):
        renamed = {**self.SQLITE, SQLITE_DRIVER: {"a": [0x0012], "open": self.SQLITE[SQLITE_DRIVER]["open"]}}
        problems = check_dex_code({"classes.dex": make_dex(renamed)})
        self.assertEqual(1, len(problems), problems)
        self.assertIn("its addExtension method was not found", problems[0])

    def test_sqlite_in_two_dex_files_passes(self):
        driver = {SQLITE_DRIVER: self.SQLITE[SQLITE_DRIVER]}
        rest = {owner: members for owner, members in self.SQLITE.items() if owner != SQLITE_DRIVER}
        for files in ({"classes.dex": make_dex(driver), "classes2.dex": make_dex(rest)},
                      {"classes.dex": make_dex(rest), "classes2.dex": make_dex(driver)}):
            self.assertEqual([], check_dex_code(files))
        self.assertEqual(1, len(check_dex_code({"classes.dex": make_dex(rest), "classes2.dex": make_dex(LOADER)})))

    def test_only_the_sqlite_loader_may_name_its_library_properties(self):
        self.assertEqual({"androidx.sqlite.driver.bundled.path", "androidx.sqlite.driver.bundled.name"},
                         set(LIBRARY_PROPERTIES))
        for value in LIBRARY_PROPERTIES:
            for opcode in (0x1A, 0x1B):  # const-string, const-string/jumbo
                with self.subTest(value, opcode=opcode):
                    loader = {SQLITE_LOADER: {"loadLibrary": [text(value, opcode), call("Ljava/lang/System;", "load")]}}
                    self.assertEqual([], code_problems(make_dex(loader)))
                    setter = {"Lorb/App;": {"start": [text(value, opcode), call("Ljava/lang/System;", "setProperty")]}}
                    self.assertEqual(["orb.App.start names the JVM property that makes androidx.sqlite load a native "
                                      f"library from a file path: {value}"], code_problems(make_dex({**loader, **setter})))
        self.assertEqual([], code_problems(make_dex({"Lorb/App;": {"start": [text("androidx.sqlite.driver.bundled")]}})))

    def test_a_string_past_the_16_bit_indexes_is_read(self):
        code = struct.pack("<HHHHII", 1, 0, 0, 0, 0, 4) + struct.pack("<4H", 0x001B, 0x0002, 0x0001, 0x000E)
        self.assertEqual((set(), {0x10002}), check_apk._references(code, 0))


class ManifestRulesTest(unittest.TestCase):
    def manifest(self, **attrs):
        root, manifest, app = Node("#document"), Node("manifest"), Node("application")
        app.attrs = {"extractNativeLibs": "false", **attrs}
        root.children.append(manifest)
        manifest.children.append(app)
        return root, app

    def with_library(self, tag, **attrs):
        root, app = self.manifest()
        node = Node(tag)
        node.attrs = attrs
        app.children.append(node)
        return check_strict_manifest(root, app)

    def test_the_release_settings_pass(self):
        self.assertEqual([], check_strict_manifest(*self.manifest()))
        self.assertEqual([], check_strict_manifest(*self.manifest(debuggable="false")))
        for name in sorted(ALLOWED_SYSTEM_LIBRARIES):
            self.assertEqual([], self.with_library("uses-library", name=name, required="false"))

    def test_extracted_native_libraries_fail(self):
        for value in ("true", None, "@0x7f050000", "0xffffffff"):
            with self.subTest(value):
                root, app = self.manifest()
                if value is None:
                    del app.attrs["extractNativeLibs"]
                else:
                    app.attrs["extractNativeLibs"] = value
                self.assertEqual(["the manifest does not set extractNativeLibs to false: "
                                  "Android would copy the native libraries to storage"],
                                 check_strict_manifest(root, app))

    def test_a_debuggable_app_fails(self):
        for value in ("true", "@0x7f050000", "0xffffffff"):
            with self.subTest(value):
                self.assertEqual(["the manifest makes the app debuggable"],
                                 check_strict_manifest(*self.manifest(debuggable=value)))

    def test_code_of_other_packages_fails(self):
        self.assertEqual(["<uses-static-library> loads code from another package: com.example.shared"],
                         self.with_library("uses-static-library", name="com.example.shared"))
        self.assertEqual(["<uses-sdk-library> loads code from another package: com.example.sdk"],
                         self.with_library("uses-sdk-library", name="com.example.sdk"))

    def test_system_libraries_off_the_list_fail(self):
        for tag, attrs in (("uses-library", {"name": "org.apache.http.legacy", "required": "false"}),
                           ("uses-library", {"name": "androidx.window.extensions", "required": "true"}),
                           ("uses-library", {"name": "androidx.window.extensions"}),
                           ("uses-native-library", {"name": "libOpenCL.so", "required": "false"})):
            with self.subTest(tag=tag, attrs=attrs):
                self.assertEqual([f"<{tag}> loads a system library that is not on the reviewed list: {attrs['name']}"],
                                 self.with_library(tag, **attrs))

    ANDROID = "http://schemas.android.com/apk/res/android:"
    XMLTREE = f"""N: android=http://schemas.android.com/apk/res/android (line=2)
  E: manifest (line=2)
    A: package="orb.test" (Raw: "orb.test")
      E: application (line=20)
        A: {ANDROID}name(0x01010003)="orb.test.App" (Raw: "orb.test.App")
        A: {ANDROID}debuggable(0x0101000f)=DEBUGGABLE
        A: {ANDROID}extractNativeLibs(0x010104ea)=EXTRACT
          E: uses-library (line=30)
            A: {ANDROID}name(0x01010003)="LIBRARY" (Raw: "LIBRARY")
            A: {ANDROID}required(0x0101028e)=false
"""

    def from_aapt2(self, debuggable="false", extract="false", library="androidx.window.extensions"):
        """The strict settings problems that check_manifest reports for aapt2's own output format."""
        text = self.XMLTREE.replace("DEBUGGABLE", debuggable).replace("EXTRACT", extract).replace("LIBRARY", library)
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder, "aapt2")
            Path(folder, "xmltree").write_text(text)
            Path(folder, "resources").write_text("Binary APK\n")
            tool.write_text('#!/bin/sh\ncat "$(dirname "$0")/$2"\n')
            tool.chmod(0o755)
            with mock.patch.dict(os.environ, {"AAPT2": str(tool)}):
                problems = check_manifest("app.apk", {"Lorb/test/App;"})
        return [p for p in problems if "extractNativeLibs" in p or "app debuggable" in p or "library" in p]

    def test_the_manifest_check_reads_these_settings_from_aapt2_output(self):
        self.assertEqual([], self.from_aapt2())
        self.assertEqual(1, len(self.from_aapt2(extract="true")))
        self.assertEqual(["the manifest makes the app debuggable"], self.from_aapt2(debuggable="true"))
        self.assertEqual(["<uses-library> loads a system library that is not on the reviewed list: org.other"],
                         self.from_aapt2(library="org.other"))


class ApkSetTest(Apk, unittest.TestCase):
    """The same rules on the parts of an APK set, which accrescent_rules.py checks."""
    BASE, ARM64, ARM = "splits/base-master.apk", "splits/base-arm64_v8a.apk", "splits/base-armeabi_v7a.apk"
    NATIVE = "lib/arm64-v8a/libsqliteJni.so"

    def manifest(self, split, **attrs):
        root, manifest, sdk, application = Node("#document"), Node("manifest"), Node("uses-sdk"), Node("application")
        root.children.append(manifest)
        manifest.children += [sdk, application]
        sdk.attrs = {"targetSdkVersion": "36"}
        application.attrs = {"extractNativeLibs": "false", **attrs}
        application.values = {0x01010624: "2", 0x01010625: "true"}  # the opt-ins to the memory protections
        for name, value in WEBVIEW_META_DATA.items():
            entry = Node("meta-data")
            entry.attrs = {"name": name, "value": value}
            application.children.append(entry)
        if split:
            manifest.attrs, sdk.attrs, application.attrs = {"split": "config.abi"}, {}, {"hasCode": "false"}
        return root

    def problems(self, change=lambda parts: None, **attrs):
        manifest, dex, script, arm64, arm, *_ = clean_entries()
        parts = {self.BASE: [manifest, dex, script], self.ARM64: [manifest, arm64], self.ARM: [manifest, arm]}
        change(parts)
        entries = [("toc.pb", b"")]
        for name, content in parts.items():
            entries.append((name, Path(self.apk(content, "written.apk")).read_bytes()))

        def xmltree(path, _):
            with zipfile.ZipFile(path) as apk:
                return self.manifest(split="classes.dex" not in apk.namelist(), **attrs)
        with mock.patch("check_apk.xmltree", side_effect=xmltree):
            return accrescent_rules.check_set(self.apk(entries, "orb.apks"))

    def test_a_clean_set_passes(self):
        self.assertEqual(([], 3), self.problems())

    def test_each_part_is_checked(self):
        bad = {"Lorb/Codec;": {"<clinit>": [call("Ljava/lang/System;", "load")]}}
        for part, text, change in (
                (self.BASE, "calls java.lang.System.load", lambda p: p.append(("classes2.dex", make_dex(bad)))),
                (self.BASE, "native code outside lib/", lambda p: p.append(("assets/tool", make_elf()))),
                (self.ARM64, "is compressed", lambda p: p.__setitem__(1, (self.NATIVE, make_elf(), {"deflate": True}))),
                (self.ARM64, "not a multiple of its page size",
                 lambda p: p.__setitem__(1, (self.NATIVE, make_elf(), {"align": 4, "shift": 2}))),
                (self.ARM64, "imports ptrace",
                 lambda p: p.__setitem__(1, (self.NATIVE, make_elf(imports=("ptrace",)), STORED))),
                (self.ARM, "not a native library", lambda p: p.append(("lib/armeabi-v7a/wrap.sh", b"#!/bin/sh")))):
            with self.subTest(text):
                problems, _ = self.problems(lambda parts: change(parts[part]))
                found = [p for p in problems if text in p]
                self.assertEqual(1, len(found), problems)
                self.assertTrue(found[0].startswith(part + ": "), problems)

    def test_the_settings_of_the_base_apk_are_checked(self):
        self.assertEqual([f"{self.BASE}: the manifest does not set extractNativeLibs to false: "
                          "Android would copy the native libraries to storage"],
                         self.problems(extractNativeLibs="true")[0])


def program_headers(image):
    """(type, position of the flags field) for each program header of a library."""
    wide = image[4] == 2
    (start,) = struct.unpack_from("<Q", image, 0x20) if wide else struct.unpack_from("<I", image, 0x1C)
    size, count = struct.unpack_from("<HH", image, 0x36 if wide else 0x2A)
    return [(struct.unpack_from("<I", image, start + size * i)[0], start + size * i + (4 if wide else 24))
            for i in range(count)]


def set_segment_flag(image, kind, flag, where=lambda flags: True):
    image = bytearray(image)
    for found, position in program_headers(image):
        (flags,) = struct.unpack_from("<I", image, position)
        if found == kind and where(flags):
            struct.pack_into("<I", image, position, flags | flag)
            return bytes(image)
    raise AssertionError("no such segment")


def set_text_relocation_flag(image):
    elf, image = Elf(image), bytearray(image)
    offset = next(offset for kind, _, offset, *_ in elf.segments if kind == Elf.DYNAMIC)
    step, form = (16, "<QQ") if elf.wide else (8, "<II")
    while True:
        tag, value = struct.unpack_from(form, image, offset)
        if tag == Elf.DT_FLAGS:
            struct.pack_into(form, image, offset, tag, value | Elf.DF_TEXTREL)
            return bytes(image)
        assert tag, "no DT_FLAGS entry"
        offset += step


def rename_import(image, new):
    """Give one imported function the name `new`, in place.

    When the name fits over that of no import, it goes over the name of an export, and an import is
    pointed at it.
    """
    elf, image = Elf(image), bytearray(image)
    table = dict(elf.dynamic)
    symbols, names = elf.offset(table[Elf.DT_SYMTAB]), elf.offset(table[Elf.DT_STRTAB])
    imports, exports = [], []  # (position of the symbol, position of its name)
    for index in range(1, elf.symbol_count()):
        symbol = symbols + (24 if elf.wide else 16) * index
        if elf.wide:
            name, _, _, section = struct.unpack_from("<IBBH", image, symbol)
        else:
            name, _, _, _, _, section = struct.unpack_from("<IIIBBH", image, symbol)
        (exports if section else imports).append((symbol, names + name))
    for symbol, name in imports + exports:
        if image.index(b"\x00", name) - name >= len(new):
            image[name:name + len(new) + 1] = new.encode() + b"\x00"
            if (symbol, name) in exports:
                struct.pack_into("<I", image, imports[0][0], name - names)
            return bytes(image)
    raise AssertionError("no symbol with a long enough name")


def rename_string(dex, old, new):
    """Replace one dex string by another of the same length, in place."""
    assert len(old) == len(new)
    dex = bytearray(dex)
    count, table = struct.unpack_from("<II", dex, 0x38)
    for index in range(count):
        _, start = check_apk.uleb128(dex, struct.unpack_from("<I", dex, table + 4 * index)[0])
        if dex[start:start + len(old) + 1] == old.encode() + b"\x00":
            dex[start:start + len(old)] = new.encode()
            return bytes(dex)
    raise AssertionError(f"no string {old}")


def rename_method(dex, owner, old, new):
    """Point the method reference owner.old at the name `new`, which the dex must already hold."""
    strings = dex_strings(dex)
    dex = bytearray(dex)
    type_count, type_off = struct.unpack_from("<II", dex, 0x40)
    count, table = struct.unpack_from("<II", dex, 0x58)
    for index in range(count):
        kind, _, name = struct.unpack_from("<HHI", dex, table + 8 * index)
        if strings[name] == old and strings[struct.unpack_from("<I", dex, type_off + 4 * kind)[0]] == owner:
            struct.pack_into("<I", dex, table + 8 * index + 4, strings.index(new))
            return bytes(dex)
    raise AssertionError(f"no method {owner}{old}")


def extract_native_libraries(manifest):
    """Set android:extractNativeLibs to true in a compiled manifest."""
    data, position, wanted, changed = bytearray(manifest), 8, None, 0
    while position < len(data):
        kind, header, size = struct.unpack_from("<HHI", data, position)
        if kind == 0x0180:  # the resource IDs of the attribute names
            wanted = struct.unpack_from(f"<{(size - header) // 4}I", data, position + header).index(0x010104EA)
        elif kind == 0x0102:  # an element
            start, each, count = struct.unpack_from("<HHH", data, position + header + 8)
            for index in range(count):
                attribute = position + header + start + each * index
                if struct.unpack_from("<I", data, attribute + 4)[0] == wanted:
                    struct.pack_into("<I", data, attribute + 16, 0xFFFFFFFF)
                    changed += 1
        position += size
    assert changed == 1
    return bytes(data)


@unittest.skipUnless(os.environ.get("ORB_APK"), "set ORB_APK to a release APK to break a real one")
class ReleaseApkTest(Apk, unittest.TestCase):
    """The whole check, with the real aapt2, on a release APK and on copies that break one rule each."""

    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(os.environ["ORB_APK"]) as apk:
            cls.entries = [(info.filename, apk.read(info)) for info in apk.infolist()]
        cls.libraries = [name for name, _ in cls.entries if name.endswith("/libandroidx.graphics.path.so")]

    def check(self, changes=None, extra=()):
        """Exit code and output for a copy of the APK. `changes` maps a file to its new content or options."""
        entries = []
        for name, data in self.entries:
            options = {"align": PAGE} if name.startswith("lib/") else {}
            change = (changes or {}).get(name)
            if isinstance(change, dict):
                options = change
            elif change is not None:
                data = change(data)
            entries.append((name, data, options))
        out = io.StringIO()
        with mock.patch("sys.argv", ["check_apk.py", self.apk(entries + list(extra))]), contextlib.redirect_stdout(out):
            return main(), out.getvalue()

    def assert_fails(self, text, changes=None, extra=(), problems=1):
        code, out = self.check(changes, extra)
        self.assertEqual(1, code, out)
        lines = out.splitlines()  # the heading, FAIL and the problems
        self.assertEqual(1, lines.count("FAIL"), out)
        found = lines[lines.index("FAIL") + 1:]
        self.assertEqual(problems, len(found), out)
        for problem in found:  # nothing but the broken rule speaks up
            self.assertIn(text, problem)

    def test_the_release_passes_as_built_and_as_copied(self):
        out = io.StringIO()
        with mock.patch("sys.argv", ["check_apk.py", os.environ["ORB_APK"]]), contextlib.redirect_stdout(out):
            self.assertEqual(0, main(), out.getvalue())
        self.assertEqual(0, self.check()[0])
        self.assertTrue(self.libraries)

    def test_packaging_violations_fail(self):
        for library in self.libraries:
            with self.subTest(library):
                self.assert_fails("is compressed", {library: {"deflate": True}})
                self.assert_fails("not a multiple of its page size", {library: {"align": PAGE, "shift": 1}})
                self.assert_fails("not a multiple of its page size", {library: {"align": PAGE, "shift": 0x800}})
        folder = self.libraries[0].rsplit("/", 1)[0]
        self.assert_fails("not a native library", extra=[(f"{folder}/wrap.sh", b"#!/system/bin/sh\nexec \"$@\"\n")])
        library = dict(self.entries)[self.libraries[0]]
        self.assert_fails("assets/tool: native code outside lib/", extra=[("assets/tool", library)])
        self.assert_fails("assets/more.dex: dex code outside classes.dex",
                          extra=[("assets/more.dex", dict(self.entries)["classes.dex"][:112])])

    def test_native_library_violations_fail(self):
        for library in self.libraries:
            with self.subTest(library):
                self.assert_fails("asks for an executable stack",
                                  {library: lambda image: set_segment_flag(image, Elf.GNU_STACK, Elf.EXECUTE)})
                self.assert_fails("has a segment that is writable and executable", {
                    library: lambda image: set_segment_flag(image, Elf.LOAD, Elf.WRITE, lambda f: f & Elf.EXECUTE)})
                self.assert_fails("has a segment that is writable and executable", {
                    library: lambda image: set_segment_flag(image, Elf.LOAD, Elf.EXECUTE, lambda f: f & Elf.WRITE)})
                self.assert_fails("has text relocations", {library: set_text_relocation_flag})
                for symbol in ("ptrace", "mprotect", "memfd_create", "dlopen", "mmap", "dlsym"):
                    self.assert_fails(f"imports {symbol} (", {library: lambda image: rename_import(image, symbol)})

    def test_native_code_of_orb_fails(self):
        name = self.libraries[0]
        image = dict(self.entries)[name]
        self.assert_fails("liborb.so: not from AndroidX", extra=[(name.rsplit("/", 1)[0] + "/liborb.so", image, STORED)])
        self.assert_fails("holds a Speex decoder in C", {name: lambda data: rename_import(data, "speex_decode")})
        victim = next(s for s in dex_strings(dict(self.entries)["classes.dex"])
                      if len(s) == len("speex_codec") and s.isascii() and s[0] == " ")
        self.assert_fails("the code refers to the native voice decoder: speex_codec",
                          {"classes.dex": lambda dex: rename_string(dex, victim, "speex_codec")})

    def test_every_forbidden_import_fails_in_a_real_library(self):
        for name, image in self.entries:
            if name.startswith("lib/"):
                self.assertEqual([], check_elf(name, image)[0])
                allowed = ALLOWED_IMPORTS.get(name.rsplit("/", 1)[-1], {})
                for symbol, what in FORBIDDEN_IMPORTS.items():
                    if symbol in allowed:
                        continue
                    with self.subTest(name, symbol=symbol):
                        self.assertEqual([f"native library {name}: imports {symbol} ({what})"],
                                         check_elf(name, rename_import(image, symbol))[0])

    def test_code_loading_violations_fail(self):
        # The loader under another name: one call of System.load, and three strings with a property's name.
        self.assert_fails("androidx.sqlite.driver.bundled.NativeLibraryLoadeX.loadLibrary ",
                          {"classes.dex": lambda dex: rename_string(dex, SQLITE_LOADER, SQLITE_LOADER[:-2] + "X;")},
                          problems=4)
        self.assert_fails("its addExtension method was not found",
                          {"classes.dex": lambda dex: rename_string(dex, "addExtension", "addExtensioX")})
        dex = dict(self.entries)["classes.dex"]
        strings = dex_strings(dex)
        methods, _, callers, _, readers = dex_code(dex, strings)
        callers = {methods[c] for c in callers[methods.index(("Ljava/lang/Runtime;", "availableProcessors"))]}
        for name, what in (("load", "loads a native library from a file path"), ("nativeLoadExtension", EXTENSION)):
            self.assert_fails(f"calls java.lang.Runtime.{name}, which {what}",
                              {"classes.dex": lambda dex: rename_method(dex, "Ljava/lang/Runtime;",
                                                                        "availableProcessors", name)},
                              problems=len(callers))
        for name in LIBRARY_PROPERTIES:
            victim, users = next((strings[i], users) for i, users in sorted(readers.items())
                                 if len(strings[i]) == len(name) and strings[i].isascii() and strings[i] != name)
            self.assert_fails("names the JVM property that makes androidx.sqlite load a native library",
                              {"classes.dex": lambda dex: rename_string(dex, victim, name)},
                              problems=len({methods[user] for user in users}))
        for name in ("Ldalvik/system/DexClassLoader;", "dalvik.system.InMemoryDexClassLoader",
                     "dalvik.system.PathClassLoader", "Ldalvik/system/DexFile;"):
            victim = next(s for s in dex_strings(dict(self.entries)["classes.dex"])
                          if len(s) == len(name) and s.isascii() and s[0] == " ")
            with self.subTest(name):
                self.assert_fails("names the dex class loader",
                                  {"classes.dex": lambda dex: rename_string(dex, victim, name)})

    def test_extracted_libraries_fail(self):
        self.assert_fails("does not set extractNativeLibs to false", {"AndroidManifest.xml": extract_native_libraries})


if __name__ == "__main__":
    unittest.main()
