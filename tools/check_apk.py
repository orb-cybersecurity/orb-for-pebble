#!/usr/bin/env python3
"""Fail if an APK contains, or refers to, code Orb for Pebble must not ship.

Usage: python3 tools/check_apk.py path/to/app.apk

Reads the class names straight from the APK's dex files, and the manifest and the resources it
names through aapt2, so the result describes the artifact and not the build scripts: a library
merged into the manifest can't change what Orb backs up, let plain HTTP back in or drop the opt-ins
to memory tagging and a zeroed native heap unnoticed.
accrescent_rules.py adds the rules of the Accrescent app store.

It also fails when the APK could not run with the strict per-app settings of GrapheneOS, which
switch off code loading from memory, code loading from storage and native debugging. The rules
are listed at "Strict settings" below. They read the dex code, the native libraries and the way
the libraries are stored in the APK.

aapt2 is taken from $AAPT2, else from the newest build-tools in $ANDROID_HOME (default
~/Android/Sdk).
"""

import os
import json
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import NamedTuple

import accrescent_rules

FORBIDDEN_CLASSES = {
    "Lio/rebble/libpebblecommon/pebblekit/classic/": "removed companion API",
    "Lcom/google/firebase/": "Firebase SDK",
    "Lcom/google/android/gms/": "Google Play services",
    "Lcom/google/android/play/": "Google Play Core",
    "Lcom/google/android/libraries/identity/": "Google identity",
    "Lcom/google/android/datatransport/": "Google data transport",
    "Lcom/crashlytics/": "Crashlytics",
    "Lcom/mixpanel/": "Mixpanel",
    "Lcom/wtlp/": "Index 01 radio library (binary only)",
}

# The names the manifest uses for the same code, and those of Google services that have no class of
# their own in an app. Matched anywhere in a value, as in "backend:com.google.android.datatransport".
FORBIDDEN_NAMES = {
    **{prefix[1:].rstrip("/").replace("/", "."): what for prefix, what in FORBIDDEN_CLASSES.items()},
    "com.google.android.c2dm": "Google push messaging",
    "com.google.android.finsky": "Google Play",
    "com.android.vending": "Google Play",
}

# The rest of what the manifest calls Google's apps, services and settings, among them keys without a
# package name. Only the names Orb is known to need pass.
GOOGLE_NAME = re.compile(r"(?<![\w.])(?:com\.google\.|com\.android\.vending|play\.google\.com|market:"
                         r"|(?:firebase|crashlytics|google_analytics|google_app|google_api|gcm|fcm)_)[\w.]*")
ALLOWED_GOOGLE_NAMES = {"com.google.android.apps.healthdata"}  # Health Connect before Android 14


def google_service(attribute: str, text: str) -> str | None:
    """What a manifest value has to do with Google's services, or None."""
    for name, what in FORBIDDEN_NAMES.items():
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            return what
    if attribute == "scheme" and text.lower() == "market":
        return "Google Play"
    found = set(GOOGLE_NAME.findall(text)) - ALLOWED_GOOGLE_NAMES
    return "a Google app or service" if found else None


# Where Core's app and the removed libraries send usage data, crash reports, watch diagnostics and
# the places of the user's weather.
FORBIDDEN_HOSTS = {
    "events.cluster.repebble.com": "Core's usage analytics",
    "mixpanel.com": "Mixpanel",
    "memfault.com": "Memfault watch diagnostics",
    "nenya.repebble.com": "Core account services",
    "weather-api.repebble.com": "Core's weather service",
    "crashlytics.com": "Crashlytics",
    "app-measurement.com": "Google Analytics",
    "googleapis.com": "Firebase and Google services",
    "firebaseio.com": "Firebase",
}

FORBIDDEN_LIBRARIES = {
    "libcactus_engine.so": "Cactus engine (binary only)",
    "libhaversinesatellitelibrary.so": "Index 01 radio library (binary only)",
    "libppcommon.so": "Index 01 radio library (binary only)",
    "libcrashlytics": "Crashlytics NDK",
}


# Orb builds no native code. These libraries come from AndroidX, inside its AARs.
NATIVE_LIBRARIES = {"libandroidx.graphics.path.so", "libsqliteJni.so"}

# The voice audio of a watch is decoded in Kotlin (overlay/orb/speex). These are the marks of the C
# decoder that did it before: the name in its symbols and texts, its library and the class that called it.
C_DECODER = b"speex"
C_DECODER_CALLS = ("speex_codec", "coredevices/speex/SpeexNative")


def check_native_library(name: str, data: bytes) -> list[str]:
    """What shows that a library in the APK is not one of AndroidX's, or holds the C voice decoder."""
    problems = []
    if name.rsplit("/", 1)[-1] not in NATIVE_LIBRARIES:
        problems.append(f"native library {name}: not from AndroidX, and Orb builds no native code")
    if C_DECODER in (name.encode() + data).lower():
        problems.append(f"native library {name}: holds a Speex decoder in C")
    return problems


def check_decoder_calls(strings: list[str]) -> list[str]:
    """Code that loads or calls a native voice decoder."""
    return [f"the code refers to the native voice decoder: {value}"
            for value in strings if any(mark in value for mark in C_DECODER_CALLS)]


# The decoder follows libspeex, whose BSD licence asks for its text in every copy.
NOTICES = tuple(f"META-INF/orb-notices/{name}" for name in ("kotlin-speex-LICENSE.txt", "speex-COPYING.txt"))


def check_notices(names: list[str]) -> list[str]:
    return [f"the licence text {name} is missing" for name in NOTICES if name not in names]


def uleb128(data: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if byte < 0x80:
            return result, pos
        shift += 7


def dex_strings(data: bytes) -> list[str]:
    """Read the dex string table, including dynamically registered intent actions."""
    if data[:4] != b"dex\n":
        raise ValueError("not a dex file")
    string_count, string_off = struct.unpack_from("<II", data, 0x38)
    strings = []
    for index in range(string_count):
        (offset,) = struct.unpack_from("<I", data, string_off + 4 * index)
        _, start = uleb128(data, offset)
        strings.append(data[start:data.index(b"\x00", start)].decode("utf-8", "replace"))
    return strings


def dex_classes(data: bytes) -> tuple[set[str], set[str]]:
    """Return (classes defined in this dex, every type descriptor it mentions)."""
    strings = dex_strings(data)
    type_count, type_off = struct.unpack_from("<II", data, 0x40)
    class_count, class_off = struct.unpack_from("<II", data, 0x60)
    types = [strings[struct.unpack_from("<I", data, type_off + 4 * i)[0]] for i in range(type_count)]
    defined = {
        types[struct.unpack_from("<I", data, class_off + 32 * i)[0]] for i in range(class_count)
    }
    return defined, set(types)


def check_classes(defined: set[str], mentioned: set[str]) -> list[str]:
    problems = []
    for prefix, what in FORBIDDEN_CLASSES.items():
        shipped = sorted(c for c in defined if c.startswith(prefix))
        referenced = sorted(c for c in mentioned - defined if c.startswith(prefix))
        if shipped:
            problems.append(f"{len(shipped)} classes of {what}, e.g. {shipped[0]}")
        if referenced:
            problems.append(f"{len(referenced)} references to missing {what} classes, e.g. {referenced[0]}")
    return problems


def check_removed_protocol(strings) -> list[str]:
    """Reject the retired provider authority and both static and dynamic broadcast actions."""
    return [f"removed companion protocol: {value}" for value in sorted(set(strings))
            if "com.getpebble.android.provider" in value or "com.getpebble.action" in value]


def check_webview_debugging(strings) -> list[str]:
    """Reject code that can open the WebViews of the app to a debugger.

    WebView.setWebContentsDebuggingEnabled switches it on for every WebView of the process. The
    method belongs to Android, so its name stays readable in the dex of whatever calls it.
    """
    return [f"WebView debugging can be switched on: the code names {value}" for value in sorted(set(strings))
            if "setwebcontentsdebuggingenabled" in value.lower()]


def check_hosts(strings) -> list[str]:
    return [f"address of {what}: {value}" for value in sorted(set(strings))
            for host, what in FORBIDDEN_HOSTS.items() if host in value.lower()]


# --- Strict settings -------------------------------------------------------------------------
# GrapheneOS lets the user switch off, for one app, code loading from memory, code loading from
# storage and native debugging. Orb has to keep working with all three switched off, so all of its
# code has to sit in the APK where Android loads it from. Each rule below fails on one way out of
# that. An exception names one library or one method and says why it is there.

# Classes that load dex code from a file or from memory. Matched in every dex string, so as a type
# and as a name passed to reflection.
DEX_LOADERS = ("DexClassLoader", "InMemoryDexClassLoader", "PathClassLoader", "BaseDexClassLoader",
               "DelegateLastClassLoader", "DexFile", "DexPathList")

SQLITE_DRIVER = "Landroidx/sqlite/driver/bundled/BundledSQLiteDriver;"
SQLITE_CONNECTION = "Landroidx/sqlite/driver/bundled/BundledSQLiteConnection;"
SQLITE_NATIVE = "Landroidx/sqlite/driver/bundled/BundledSQLiteConnectionKt;"
SQLITE_LOADER = "Landroidx/sqlite/driver/bundled/NativeLibraryLoader;"
EXTENSION = "makes SQLite load a native library from a file path"

# Calls that load or run code from outside the APK: (class or None for any class, method).
FORBIDDEN_CALLS = {
    ("Ljava/lang/System;", "load"): "loads a native library from a file path",
    ("Ljava/lang/Runtime;", "load"): "loads a native library from a file path",
    ("Ljava/lang/Runtime;", "exec"): "runs a program",
    ("Ljava/lang/ProcessBuilder;", "start"): "runs a program",
    ("Ljava/lang/ProcessBuilder;", "startPipeline"): "runs a program",
    ("Landroid/system/Os;", "execv"): "runs a program",
    ("Landroid/system/Os;", "execve"): "runs a program",
    ("Landroid/system/Os;", "memfd_create"): "makes a file in memory that code can be loaded from",
    (None, "createPackageContext"): "can load the code of another app",
    (SQLITE_DRIVER, "addExtension"): EXTENSION,
    (None, "loadExtension$sqlite_bundled"): EXTENSION,
    (None, "access$nativeLoadExtension"): EXTENSION,
    (None, "nativeLoadExtension"): EXTENSION,
}

# (calling class, calling method, called class, called method) -> why this one call may stay.
ALLOWED_CALLS = {
    (SQLITE_LOADER, "loadLibrary", "Ljava/lang/System;", "load"):
        "androidx.sqlite takes this branch only when two JVM properties name a library file, "
        "and no other code may hold the names of these, which LIBRARY_PROPERTIES checks",
    # The one way from addExtension to the native method. Without an extension added it loads none.
    (SQLITE_DRIVER, "open", SQLITE_CONNECTION, "loadExtension$sqlite_bundled"): "loads what addExtension was given",
    (SQLITE_CONNECTION, "loadExtension$sqlite_bundled", SQLITE_NATIVE, "access$nativeLoadExtension"): "the next step",
    (SQLITE_NATIVE, "access$nativeLoadExtension", SQLITE_NATIVE, "nativeLoadExtension"): "the last step",
}

# The JVM properties that send androidx.sqlite's loader to a library file. Only the loader may name them.
LIBRARY_PROPERTIES = ("androidx.sqlite.driver.bundled.path", "androidx.sqlite.driver.bundled.name")

# Functions a native library must not import, and what each would be used for.
FORBIDDEN_IMPORTS = {
    "ptrace": "native debugging",
    "mprotect": "making memory executable",
    "pkey_mprotect": "making memory executable",
    "memfd_create": "code loading from memory",
    "mmap": "mapping memory, which can be executable",
    "mmap64": "mapping memory, which can be executable",
    "dlopen": "code loading from a file",
    "android_dlopen_ext": "code loading from a file",
    "dlsym": "finding a function that is not imported",
    "dlvsym": "finding a function that is not imported",
    # Android has memfd_create since version 11. Code for older versions gets there through this.
    "syscall": "a system call that is not imported by name",
    **{name: "running a program" for name in (
        "execl", "execle", "execlp", "execv", "execve", "execvp", "execvpe", "fexecve",
        "posix_spawn", "posix_spawnp", "system", "popen")},
}

# Library file name -> {import: why it may stay}.
_EXTENSIONS = ("SQLite's extension loading is compiled into androidx.sqlite. Nothing reaches it while no code "
               "adds an extension, which FORBIDDEN_CALLS checks")
_DATABASE = "SQLite maps the database and the index of its log, for reading or for reading and writing"
ALLOWED_IMPORTS = {
    "libsqliteJni.so": {"dlopen": _EXTENSIONS, "dlsym": _EXTENSIONS, "mmap": _DATABASE, "mmap64": _DATABASE},
}

# Libraries of the system image that the manifest may ask Android to load, all of them optional.
ALLOWED_SYSTEM_LIBRARIES = {"androidx.window.extensions", "androidx.window.sidecar"}

LIBRARY_PATH = re.compile(r"lib/[^/]+/lib[^/]+\.so")
DEX_PATH = re.compile(r"classes\d*\.dex")
MIN_PAGE = 4096


def _opcode_units() -> list[int]:
    """Length of every dex instruction in 16-bit units; 0 marks an opcode that is not in use."""
    units = [0] * 256
    for first, last, size in (
            (0x00, 0x01, 1), (0x02, 0x02, 2), (0x03, 0x03, 3), (0x04, 0x04, 1), (0x05, 0x05, 2),
            (0x06, 0x06, 3), (0x07, 0x07, 1), (0x08, 0x08, 2), (0x09, 0x09, 3), (0x0a, 0x12, 1),
            (0x13, 0x13, 2), (0x14, 0x14, 3), (0x15, 0x16, 2), (0x17, 0x17, 3), (0x18, 0x18, 5),
            (0x19, 0x1a, 2), (0x1b, 0x1b, 3), (0x1c, 0x1c, 2), (0x1d, 0x1e, 1), (0x1f, 0x20, 2),
            (0x21, 0x21, 1), (0x22, 0x23, 2), (0x24, 0x26, 3), (0x27, 0x28, 1), (0x29, 0x29, 2),
            (0x2a, 0x2c, 3), (0x2d, 0x3d, 2), (0x44, 0x6d, 2), (0x6e, 0x72, 3), (0x74, 0x78, 3),
            (0x7b, 0x8f, 1), (0x90, 0xaf, 2), (0xb0, 0xcf, 1), (0xd0, 0xe2, 2), (0xfa, 0xfb, 4),
            (0xfc, 0xfd, 3), (0xfe, 0xff, 2)):
        units[first:last + 1] = [size] * (last + 1 - first)
    return units


OPCODE_UNITS = _opcode_units()
INVOKES = {*range(0x6e, 0x73), *range(0x74, 0x79), 0xfa, 0xfb}  # every invoke that names a method


class DexCode(NamedTuple):
    """What the code of a dex file refers to. Methods and strings are indexes into its tables."""
    methods: list[tuple[str, str]]  # the method table as (class, name)
    defined: set[int]  # the methods this dex defines
    callers: dict[int, set[int]]  # called method -> the methods that call it
    handles: set[int]  # the methods that a method handle names
    readers: dict[int, set[int]]  # string -> the methods that load it


def dex_code(data: bytes, strings: list[str]) -> DexCode:
    """Read the code of a dex file."""
    if struct.unpack_from("<I", data, 0x20)[0] != len(data):
        raise ValueError("the file holds more than one dex file")
    type_count, type_off = struct.unpack_from("<II", data, 0x40)
    types = [strings[struct.unpack_from("<I", data, type_off + 4 * i)[0]] for i in range(type_count)]
    method_count, method_off = struct.unpack_from("<II", data, 0x58)
    methods = []
    for index in range(method_count):
        owner, _, name = struct.unpack_from("<HHI", data, method_off + 8 * index)
        methods.append((types[owner], strings[name]))
    class_count, class_off = struct.unpack_from("<II", data, 0x60)
    defined: set[int] = set()
    callers: dict[int, set[int]] = {}
    readers: dict[int, set[int]] = {}
    for index in range(class_count):
        (pos,) = struct.unpack_from("<I", data, class_off + 32 * index + 24)
        if not pos:
            continue  # an interface or class without fields and methods
        counts = []
        for _ in range(4):
            count, pos = uleb128(data, pos)
            counts.append(count)
        for _ in range(2 * (counts[0] + counts[1])):  # fields: index and access flags
            _, pos = uleb128(data, pos)
        for count in counts[2:]:  # direct methods, then virtual methods
            method = 0
            for _ in range(count):
                step, pos = uleb128(data, pos)
                _, pos = uleb128(data, pos)
                code, pos = uleb128(data, pos)
                method += step
                defined.add(method)
                if code:
                    called, loaded = _references(data, code)
                    for callee in called:
                        callers.setdefault(callee, set()).add(method)
                    for string in loaded:
                        readers.setdefault(string, set()).add(method)
    return DexCode(methods, defined, callers, _method_handles(data), readers)


def _method_handles(data: bytes) -> set[int]:
    """Method indexes that a method handle names. Such a method can be called without an invoke that names it."""
    (pos,) = struct.unpack_from("<I", data, 0x34)
    (count,) = struct.unpack_from("<I", data, pos)
    found = set()
    for item in range(pos + 4, pos + 4 + 12 * count, 12):
        kind, _, size, offset = struct.unpack_from("<HHII", data, item)
        if kind == 0x0008:
            for handle in range(offset, offset + 8 * size, 8):
                access, _, target = struct.unpack_from("<HHH", data, handle)
                if access >= 4:  # the kinds below read or write a field
                    found.add(target)
    return found


def _references(data: bytes, code: int) -> tuple[set[int], set[int]]:
    """Indexes of the methods that the code item at this offset invokes, and of the strings it loads."""
    (size,) = struct.unpack_from("<I", data, code + 12)
    units = struct.unpack_from(f"<{size}H", data, code + 16)
    called, loaded, pc = set(), set(), 0
    while pc < size:
        unit = units[pc]
        opcode = unit & 0xFF
        if unit == 0x0100:  # packed-switch data
            length = units[pc + 1] * 2 + 4
        elif unit == 0x0200:  # sparse-switch data
            length = units[pc + 1] * 4 + 2
        elif unit == 0x0300:  # array data
            length = (units[pc + 1] * (units[pc + 2] | units[pc + 3] << 16) + 1) // 2 + 4
        else:
            length = OPCODE_UNITS[opcode]
            if not length:
                raise ValueError(f"unknown instruction {opcode:#04x}")
            if opcode in INVOKES:
                called.add(units[pc + 1])
            elif opcode == 0x1a:  # const-string
                loaded.add(units[pc + 1])
            elif opcode == 0x1b:  # const-string/jumbo
                loaded.add(units[pc + 1] | units[pc + 2] << 16)
        pc += length
    if pc != size:
        raise ValueError("code ends inside an instruction")
    return called, loaded


def check_code_loading(strings: list[str], code: DexCode) -> list[str]:
    """Dex code must not load dex code, load a library from a path or run a program."""
    methods, defined, callers, handles, readers = code
    problems = []
    for value in sorted(set(strings)):
        for loader in DEX_LOADERS:
            if re.search(rf"dalvik[./]system[./]{loader}(?!\w)", value):
                problems.append(f"names the dex class loader dalvik.system.{loader}: {value}")
    for index, (owner, name) in enumerate(methods):
        what = FORBIDDEN_CALLS.get((owner, name)) or FORBIDDEN_CALLS.get((None, name))
        if not what:
            continue
        target = f"{owner[1:-1].replace('/', '.')}.{name}"
        sites = sorted({methods[caller] for caller in callers.get(index, ())})
        for caller in sites:
            if caller + (owner, name) not in ALLOWED_CALLS:
                problems.append(f"{caller[0][1:-1].replace('/', '.')}.{caller[1]} calls {target}, which {what}")
        if index in handles or (not sites and index not in defined):
            # A method handle, or a call site the reader above does not follow.
            problems.append(f"refers to {target}, which {what}, in a way this check cannot follow")
    for index, value in enumerate(strings):
        if any(name in value for name in LIBRARY_PROPERTIES):
            for owner, name in sorted({methods[reader] for reader in readers.get(index, ())}):
                if (owner, name) != (SQLITE_LOADER, "loadLibrary"):
                    problems.append(f"{owner[1:-1].replace('/', '.')}.{name} names the JVM property that makes "
                                    f"androidx.sqlite load a native library from a file path: {value}")
    return problems


def check_dex_code(files: dict[str, bytes]) -> list[str]:
    """The rules for dex code on every dex file of an APK."""
    problems, methods = [], set()
    for file, data in files.items():
        try:
            strings = dex_strings(data)
            code = dex_code(data, strings)
        except (ValueError, IndexError, struct.error) as error:
            problems.append(f"{file}: its code cannot be read ({error})")
            continue
        problems += [f"{file}: {problem}" for problem in check_code_loading(strings, code)]
        methods |= set(code.methods)
    if any(name == "nativeLoadExtension" for _, name in methods) and (SQLITE_DRIVER, "addExtension") not in methods:
        # JNI fixes the first name, nothing fixes the second. Without it the rule for it is blind.
        problems.append("the SQLite driver can load extensions but its addExtension method was not found "
                        "under that name; review FORBIDDEN_CALLS")
    return problems


class Elf:
    """The parts of a little-endian ELF file that the dynamic linker reads."""
    LOAD, DYNAMIC, GNU_STACK = 1, 2, 0x6474E551
    EXECUTE, WRITE = 1, 2
    DT_NEEDED, DT_HASH, DT_STRTAB, DT_SYMTAB, DT_RPATH = 1, 4, 5, 6, 15
    DT_TEXTREL, DT_RUNPATH, DT_FLAGS, DT_GNU_HASH = 22, 29, 30, 0x6FFFFEF5
    DF_TEXTREL = 4

    def __init__(self, data: bytes):
        if data[:4] != b"\x7fELF" or data[4] not in (1, 2) or data[5] != 1:
            raise ValueError("not a little-endian ELF file")
        self.data, self.wide = data, data[4] == 2
        (self.type,) = struct.unpack_from("<H", data, 16)
        (start,) = struct.unpack_from("<Q", data, 0x20) if self.wide else struct.unpack_from("<I", data, 0x1C)
        size, count = struct.unpack_from("<HH", data, 0x36 if self.wide else 0x2A)
        self.segments = []  # (type, flags, offset, address, size in the file, alignment)
        for position in range(start, start + size * count, size):
            if self.wide:
                kind, flags, offset, address, _, filesz, _, align = struct.unpack_from("<IIQQQQQQ", data, position)
            else:
                kind, offset, address, _, filesz, _, flags, align = struct.unpack_from("<IIIIIIII", data, position)
            self.segments.append((kind, flags, offset, address, filesz, align))
        self.dynamic = self._dynamic()

    def offset(self, address: int) -> int:
        """Where the byte that is loaded at this address sits in the file."""
        for kind, _, offset, start, size, _ in self.segments:
            if kind == self.LOAD and start <= address < start + size:
                return offset + address - start
        raise ValueError(f"address {address:#x} is in no loaded segment")

    def _dynamic(self) -> list[tuple[int, int]]:
        entries = []
        for kind, _, offset, _, size, _ in self.segments:
            if kind == self.DYNAMIC:
                step = 16 if self.wide else 8
                for pos in range(offset, offset + size, step):
                    tag, value = struct.unpack_from("<QQ" if self.wide else "<II", self.data, pos)
                    if tag == 0:
                        break
                    entries.append((tag, value))
        return entries

    def page_size(self) -> int:
        return max([MIN_PAGE] + [align for kind, *_, align in self.segments if kind == self.LOAD])

    def has_text_relocations(self) -> bool:
        return any(tag == self.DT_TEXTREL or (tag == self.DT_FLAGS and value & self.DF_TEXTREL)
                   for tag, value in self.dynamic)

    def symbol_count(self) -> int:
        table = dict(self.dynamic)
        if self.DT_HASH in table:
            return struct.unpack_from("<II", self.data, self.offset(table[self.DT_HASH]))[1]
        if self.DT_GNU_HASH not in table:
            raise ValueError("no symbol hash table")
        pos = self.offset(table[self.DT_GNU_HASH])
        buckets, first, bloom, _ = struct.unpack_from("<IIII", self.data, pos)
        pos += 16 + bloom * (8 if self.wide else 4)
        last = max(struct.unpack_from(f"<{buckets}I", self.data, pos), default=0)
        if last < first:  # no symbol is exported
            if first < 2:  # GNU ld then writes a table that says nothing about the imports
                raise ValueError("its symbol hash table does not count the imports")
            return first
        chains = pos + 4 * buckets
        while not struct.unpack_from("<I", self.data, chains + 4 * (last - first))[0] & 1:
            last += 1
        return last + 1

    def text(self, position: int) -> str:
        return self.data[position:self.data.index(b"\x00", position)].decode("utf-8", "replace")

    def library_paths(self) -> list[str]:
        """Folders and files this library tells the linker to take other libraries from."""
        names = self.offset(dict(self.dynamic)[self.DT_STRTAB])
        needed = [self.text(names + value) for tag, value in self.dynamic if tag == self.DT_NEEDED]
        return [self.text(names + value) for tag, value in self.dynamic if tag in (self.DT_RPATH, self.DT_RUNPATH)] \
            + [name for name in needed if "/" in name]

    def imports(self) -> set[str]:
        """Names of the functions and data this library takes from other libraries."""
        table = dict(self.dynamic)
        if self.DT_SYMTAB not in table or self.DT_STRTAB not in table:
            raise ValueError("no dynamic symbol table")
        symbols, names = self.offset(table[self.DT_SYMTAB]), self.offset(table[self.DT_STRTAB])
        found = set()
        for index in range(self.symbol_count()):
            if self.wide:
                name, _, _, section = struct.unpack_from("<IBBH", self.data, symbols + 24 * index)
            else:
                name, _, _, _, _, section = struct.unpack_from("<IIIBBH", self.data, symbols + 16 * index)
            if section == 0 and name:
                found.add(self.text(names + name))
        return found


def check_elf(name: str, data: bytes) -> tuple[list[str], int]:
    """Problems of one native library, and the page size it was linked for."""
    try:
        elf = Elf(data)
        imports, paths = elf.imports(), elf.library_paths()
    except (ValueError, IndexError, struct.error) as error:
        return [f"native library {name}: cannot be read ({error})"], MIN_PAGE
    problems = []
    if elf.type != 3:
        problems.append("is not a shared library")
    if elf.has_text_relocations():
        problems.append("has text relocations")
    stacks = [flags for kind, flags, *_ in elf.segments if kind == Elf.GNU_STACK]
    if not stacks:
        problems.append("does not mark its stack as not executable")
    elif any(flags & Elf.EXECUTE for flags in stacks):
        problems.append("asks for an executable stack")
    if any(kind == Elf.LOAD and flags & Elf.WRITE and flags & Elf.EXECUTE for kind, flags, *_ in elf.segments):
        problems.append("has a segment that is writable and executable")
    problems += [f"takes libraries from a path, not from the APK or the system: {path}" for path in paths]
    allowed = ALLOWED_IMPORTS.get(name.rsplit("/", 1)[-1], {})
    for symbol in sorted(imports & FORBIDDEN_IMPORTS.keys() - allowed.keys()):
        problems.append(f"imports {symbol} ({FORBIDDEN_IMPORTS[symbol]})")
    return [f"native library {name}: {problem}" for problem in problems], elf.page_size()


def check_packaging(path: str) -> list[str]:
    """Native code sits only in lib/, uncompressed and page aligned, and dex code only in classes*.dex.

    Android maps such libraries straight from the APK. A compressed or misplaced one would have to be
    copied to storage first, or could not be loaded at all.
    """
    problems = []
    with zipfile.ZipFile(path) as apk, open(path, "rb") as raw:
        for entry in apk.infolist():
            name = entry.filename
            if entry.is_dir():
                continue
            if not name.startswith("lib/"):
                with apk.open(entry) as stream:
                    magic = stream.read(4)
                if magic == b"\x7fELF":
                    problems.append(f"{name}: native code outside lib/")
                if magic in (b"dex\n", b"cdex") and not DEX_PATH.fullmatch(name):
                    problems.append(f"{name}: dex code outside classes.dex")
                continue
            if not LIBRARY_PATH.fullmatch(name):
                problems.append(f"{name}: a file under lib/ that is not a native library")
                continue
            found, page = check_elf(name, apk.read(entry))
            problems += found
            if entry.compress_type != zipfile.ZIP_STORED:
                problems.append(f"native library {name}: is compressed, so it cannot be loaded from the APK")
                continue
            raw.seek(entry.header_offset + 26)
            start = entry.header_offset + 30 + sum(struct.unpack("<HH", raw.read(4)))
            if start % page:
                problems.append(f"native library {name}: starts at byte {start} of the APK, "
                                f"which is not a multiple of its page size {page}")
    return problems


def check_code(path: str) -> list[str]:
    """The strict settings rules for the dex code and the native code of one APK."""
    with zipfile.ZipFile(path) as apk:
        dex = {name: apk.read(name) for name in apk.namelist() if name.startswith("classes") and name.endswith(".dex")}
    return check_dex_code(dex) + check_packaging(path)


def check_strict_manifest(manifest: Node, application: Node) -> list[str]:
    """Manifest settings that would extract native libraries, allow debugging or bring in other code."""
    problems = []
    if application.attrs.get("extractNativeLibs") != "false":
        problems.append("the manifest does not set extractNativeLibs to false: "
                        "Android would copy the native libraries to storage")
    if application.attrs.get("debuggable") not in (None, "false"):
        problems.append("the manifest makes the app debuggable")
    for kind in ("uses-static-library", "uses-sdk-library"):
        for library in manifest.find(kind):
            problems.append(f"<{kind}> loads code from another package: {library.attrs.get('name', '')}")
    for library in manifest.find("uses-library") + manifest.find("uses-native-library"):
        if library.attrs.get("name") not in ALLOWED_SYSTEM_LIBRARIES or library.attrs.get("required") != "false":
            problems.append(f"<{library.tag}> loads a system library that is not on the reviewed list: "
                            f"{library.attrs.get('name', '')}")
    return problems


# What Android's backup must copy for a restored phone to have Orb as it was (see
# overlay/androidApp/src/main/res/xml/data_extraction_rules.xml), and nothing else.
BACKUP_INCLUDES = {("database", "."), ("sharedpref", "."), ("file", "pbw/")}


def aapt2() -> str:
    if os.environ.get("AAPT2"):
        return os.environ["AAPT2"]
    sdk = Path(os.environ.get("ANDROID_HOME", Path.home() / "Android" / "Sdk"))
    tools = sorted(sdk.glob("build-tools/*/aapt2"), key=lambda p: [int(n) if n.isdigit() else n for n in re.split(r"[.-]", p.parent.name)])
    if not tools:
        raise SystemExit(f"check_apk: no aapt2 under {sdk}; set AAPT2 or ANDROID_HOME")
    return str(tools[-1])


class Node:
    def __init__(self, tag: str):
        self.tag, self.attrs, self.children = tag, {}, []
        self.values = {}  # Android's resource ID of an attribute -> its value, which is how Android reads a manifest
        self.repeated = set()  # the attribute names, and the names of the resource IDs, that stand more than once
        self.quoted = set()  # the attributes whose value is a text and not a number, boolean or reference

    def find(self, tag: str) -> list["Node"]:
        found = [c for c in self.children if c.tag == tag]
        for child in self.children:
            found += child.find(tag)
        return found


# An attribute as aapt2 prints it. It escapes nothing in a text and prints it again as Raw. The namespace
# ends before the name, so that no part of a value with a colon in it can pass for the name.
ATTR = re.compile(r'^A: (?:[^\s"=(]+:)?([\w.-]+)(?:\((0x[0-9a-f]+)\))?='
                  r'(?:"(.*?)"(?: \(Raw: ".*"\))?$|([^\s"]\S*))')


def xmltree(apk: str, path: str) -> Node:
    """Parse `aapt2 dump xmltree` output into a tree of elements and their attributes."""
    out = subprocess.run([aapt2(), "dump", "xmltree", "--file", path, apk],
                         check=True, capture_output=True, text=True).stdout
    root, stack = Node("#document"), []
    for line in out.splitlines():
        depth = len(line) - len(line.lstrip())
        text = line.strip()
        if text.startswith("E: "):
            node = Node(text[3:].split(" ")[0])
            while stack and stack[-1][0] >= depth:
                stack.pop()
            (stack[-1][1] if stack else root).children.append(node)
            stack.append((depth, node))
        elif text.startswith("A: ") and stack:
            node, m = stack[-1][1], ATTR.match(text)
            if not m:
                # A value with a line break, for one. Its next line could pass for an attribute.
                raise SystemExit(f"check_apk: can't read an attribute of <{node.tag}> in {path}: {text}")
            name, resource_id, quoted, bare = m.groups()
            resource_id = resource_id and int(resource_id, 16)
            if name in node.attrs or resource_id in node.values:
                node.repeated.add(name)
            node.attrs[name] = quoted if quoted is not None else bare
            if quoted is not None:
                node.quoted.add(name)
            if resource_id:
                node.values[resource_id] = node.attrs[name]
    return root


def resource_files(apk: str) -> dict[str, tuple[str, str]]:
    """Resource ID (0x7f...) -> (type/name, file in the APK), for file resources."""
    out = subprocess.run([aapt2(), "dump", "resources", apk], check=True, capture_output=True, text=True).stdout
    files, current = {}, None
    for line in out.splitlines():
        m = re.match(r"\s*resource (0x[0-9a-f]+) (\S+)", line)
        if m:
            current = m.groups()
            continue
        m = re.match(r"\s*\(\) \(file\) (\S+)", line)
        if m and current:
            files[current[0]] = (current[1], m.group(1))
    return files


def string_resources(dump: str) -> dict[str, set[str]]:
    """Resource ID (0x7f...) -> its texts in all languages, from `aapt2 dump resources` output."""
    strings, current = {}, None
    for line in dump.splitlines():
        m = re.match(r"\s*resource (0x[0-9a-f]+) (\w+)/", line)
        if m:
            current = m.group(1) if m.group(2) == "string" else None
            continue
        m = re.match(r'\s*\([^)]*\) "(.*)"$', line)
        if m and current:
            strings.setdefault(current, set()).add(m.group(1))
    return strings


def exported_components(manifest: Node, application: Node, resource_names: dict[str, str]) -> list[dict[str, str]]:
    """Release surface, including disabled aliases and system-bound services."""
    actual = []
    app_permission = application.attrs.get("permission", "")
    for kind in ("activity", "activity-alias", "service", "receiver", "provider"):
        for component in manifest.find(kind):
            attrs = component.attrs
            exported = attrs.get("exported", "true" if kind != "provider" and component.find("intent-filter") else "false")
            if exported != "true":
                continue
            inherited = app_permission
            if kind == "activity-alias":
                target = attrs.get("targetActivity")
                inherited = next((n.attrs.get("permission", app_permission) for n in manifest.find("activity")
                                  if n.attrs.get("name") == target), app_permission)
            permission = attrs.get("permission", inherited)
            enabled = attrs.get("enabled", "true")
            if enabled.startswith("@"):
                enabled = "@" + resource_names.get(enabled.lstrip("@"), "unknown-resource")
            row = dict(kind=kind, name=attrs.get("name", ""), permission=permission,
                       readPermission=attrs.get("readPermission", permission),
                       writePermission=attrs.get("writePermission", permission), enabled=enabled)
            if kind == "activity-alias":
                row["targetActivity"] = attrs.get("targetActivity", "")
            if kind == "provider":
                row["authorities"] = attrs.get("authorities", "")
            actual.append(row)
    return actual


def check_exported_components(manifest: Node, application: Node, resource_names: dict[str, str]) -> list[str]:
    allowed = json.loads((Path(__file__).with_name("exported_components.json")).read_text())
    actual = exported_components(manifest, application, resource_names)
    problems = []
    for component in actual:
        if component not in allowed:
            problems.append("unexpected exported component or permissions: " + json.dumps(component, sort_keys=True))
    for component in allowed:
        if component not in actual:
            problems.append("missing or changed exported component: " + component["name"])
    return problems


WEATHER_RECEIVER = "coredevices.pebble.weather.phone.PhoneWeatherReceiver"
WEATHER_ACTION = "nodomain.freeyourgadget.gadgetbridge.ACTION_GENERIC_WEATHER"


def check_weather_receiver(manifest: Node) -> list[str]:
    """The receiver that any app can reach is off until the user turns weather on, and hears one action."""
    found = [r for r in manifest.find("receiver") if r.attrs.get("name") == WEATHER_RECEIVER]
    if len(found) != 1:
        return [f"{len(found)} weather receivers in the manifest"]
    receiver, problems = found[0], []
    if receiver.attrs.get("enabled") != "false":
        problems.append("the weather receiver is enabled before weather is turned on")
    # aapt2 writes the value of the flag enforceIntentFilter. The one for "none" is 1.
    if receiver.attrs.get("intentMatchingFlags") != "0x00000002":
        problems.append("the weather receiver takes intents that its filter does not match")
    if [a.attrs.get("name") for a in receiver.find("action")] != [WEATHER_ACTION]:
        problems.append("the weather receiver hears something else than the weather action")
    return problems


SIGN_IN_PAGE = "coredevices.pebble.config.WebSignInActivity"
SIGN_IN_SERVICE = "coredevices.pebble.config.WebSignInService"
SIGN_IN_PROCESS = ":signin"


def check_sign_in_process(manifest: Node) -> list[str]:
    """The sign-in page has a process of its own, and nothing else runs outside the app's main process.

    Without the process, one renderer of WebView can draw the sign-in and run watchapp scripts. Any
    other component in a second process would find that Orb has not started there, or start it twice.
    A service with isolatedProcess has a process of its own without naming one.
    """
    problems = []
    kinds = ("activity", "service", "receiver", "provider")
    components = [node for kind in kinds for node in manifest.find(kind)]
    for name, process in ((SIGN_IN_PAGE, SIGN_IN_PROCESS), (SIGN_IN_SERVICE, None)):
        found = [node for node in components if node.attrs.get("name") == name]
        if len(found) != 1:
            problems.append(f"{len(found)} components called {name} in the manifest")
        for node in found:
            if node.attrs.get("process") != process:
                problems.append(f"{name} runs in {node.attrs.get('process') or 'the main process'}, "
                                f"not in {process or 'the main process'}")
            if node.attrs.get("exported") != "false":
                problems.append(f"{name} can be opened by other apps")
    for node in [*manifest.find("application"), *components]:
        if node.attrs.get("name") in (SIGN_IN_PAGE, SIGN_IN_SERVICE):
            continue
        if "process" in node.attrs or any(node.attrs.get(flag, "false") != "false" for flag in ("multiprocess", "isolatedProcess")):
            problems.append(f"{node.tag} {node.attrs.get('name')} runs in a process of its own")
    problems += [f"{node.attrs.get('name')} opens the sign-in page" for node in manifest.find("activity-alias")
                 if node.attrs.get("targetActivity") == SIGN_IN_PAGE]
    return problems


# Attributes that name a class Android creates, by element.
CLASS_ATTRIBUTES = {
    "application": ("name", "appComponentFactory", "backupAgent", "zygotePreloadName", "manageSpaceActivity"),
    "activity": ("name", "parentActivityName"), "activity-alias": ("targetActivity",),
    "service": ("name",), "receiver": ("name",), "provider": ("name",), "instrumentation": ("name",),
}


def check_component_classes(manifest: Node, defined: set[str],
                            strings: dict[str, set[str]] | None = None) -> list[str]:
    """Every class the manifest names must be in the APK, and no value may name code Orb must not ship.

    A library's manifest can declare a component whose class is gone. It does nothing on the phone,
    but the APK then still names the service it was for. `strings` holds the texts of the string
    resources that a value can refer to.
    """
    problems = []
    package = manifest.find("manifest")[0].attrs.get("package", "")

    def classname(name: str) -> str:
        if name.startswith("."):
            return package + name
        return name if "." in name else package + "." + name

    def descriptor(name: str) -> str:
        return "L" + name.replace(".", "/") + ";"

    def texts(value: str) -> set[str]:
        return (strings or {}).get(value[1:], set()) if value.startswith("@") else {value}

    named = [(kind, component.attrs[a]) for kind, attributes in CLASS_ATTRIBUTES.items()
             for component in manifest.find(kind) for a in attributes if component.attrs.get(a)]
    # androidx.startup creates each of these when the app starts, and a missing one crashes it.
    named += [("startup initializer", node.attrs.get("name", "")) for node in manifest.find("meta-data")
              if "androidx.startup" in texts(node.attrs.get("value", ""))]
    for kind, name in named:
        if descriptor(classname(name)) not in defined:
            problems.append(f"{kind} class absent from dex: {classname(name)}")

    # Every value, so also permissions, intent actions, queried packages, authorities and meta-data.
    nodes = [manifest]
    while nodes:
        node = nodes.pop()
        nodes.extend(node.children)
        for attribute, value in node.attrs.items():
            for text in sorted(texts(value)):
                if what := google_service(attribute, text):
                    problems.append(f"<{node.tag} {attribute}> of {what} in the manifest: {text}")

    for kind in ("activity", "activity-alias"):
        for activity in manifest.find(kind):
            names = [classname(activity.attrs[a]) for a in ("name", "targetActivity") if activity.attrs.get(a)]
            if any("tooling" in n.lower() or "preview" in n.lower() for n in names):
                problems.append(f"tooling/preview activity in release manifest: {names[0]}")
    return problems


# The memory protections Orb asks Android for: the attribute, Android's resource ID for it, the value
# as aapt2 prints it, what that value means, and the values with which a <process> entry takes over
# what <application> says. android:memtagMode is -1 for default, 0 for off, 1 for async and 2 for
# sync. With the default on <application> the phone decides whether Orb runs with memory tagging.
MEMORY_PROTECTIONS = (
    ("memtagMode", 0x01010624, "2", "memory tagging in sync mode", ("-1",)),
    ("nativeHeapZeroInitialized", 0x01010625, "true", "zeroed native heap allocations", ()),
)


USE_32_BIT_ABI = 0x01010515  # android:use32bitAbi


def check_64_bit_libraries(names) -> list[str]:
    """Native libraries for 32-bit ARM must come with the same for 64-bit ARM.

    Memory tagging exists in 64-bit processes only. Android runs an app as a 32-bit process when its
    native libraries are there for 32-bit ARM alone.
    """
    abis = {name.split("/")[1] for name in names if name.startswith("lib/") and name.count("/") > 1}
    if abis & {"armeabi", "armeabi-v7a"} and "arm64-v8a" not in abis:
        return [f"native libraries for 32-bit ARM only ({', '.join(sorted(abis))}): "
                "Orb would run as a 32-bit app, without memory tagging"]
    return []


def check_memory_protections(manifest: Node) -> list[str]:
    """The APK opts in to memory tagging and to a zeroed native heap, for every process.

    Android reads both attributes by their resource ID, so only the value that stands with that ID
    counts. The same name without the android namespace has no ID, and Android does not read it. A
    <process> entry can set both again for one process and must not weaken them. With
    android:use32bitAbi Android can run the app as a 32-bit process, which has no memory tagging.
    """
    problems = []
    applications = manifest.find("application")
    application = applications[0] if len(applications) == 1 else Node("application")
    if application.values.get(USE_32_BIT_ABI, "false") != "false":
        problems.append("android:use32bitAbi on <application> lets Android run Orb as a 32-bit app, without memory tagging")
    for name, resource_id, wanted, what, inherited in MEMORY_PROTECTIONS:
        value = application.values.get(resource_id)
        if value is None:
            problems.append(f"the manifest does not opt in to {what}: no android:{name} on <application>")
        elif value != wanted:
            problems.append(f"the manifest does not opt in to {what}: android:{name} is {value}")
        for process in manifest.find("process"):
            value = process.values.get(resource_id, wanted)
            if value != wanted and value not in inherited:
                problems.append(f"process {process.attrs.get('process', '')} is without {what}: "
                                f"android:{name} is {value}")
    return problems


def check_repeated_attributes(root: Node, file: str) -> list[str]:
    """No element may carry an attribute of the same name twice.

    With and without the android namespace an element can have two attributes of one name, and
    Android reads one of them. Most checks here look an attribute up by its name alone, so with
    two of them a check could read the one that Android does not.
    """
    problems, nodes = [], [root]
    while nodes:
        node = nodes.pop()
        nodes.extend(node.children)
        problems += [f"<{node.tag}> in {file} has the attribute {name} more than once"
                     for name in sorted(node.repeated)]
    return problems


# What the manifest tells the system WebView for the whole app: send no usage metrics, and look no
# address up with Safe Browsing.
WEBVIEW_META_DATA = {
    "android.webkit.WebView.MetricsOptOut": "true",
    "android.webkit.WebView.EnableSafeBrowsing": "false",
}


def check_webview_manifest(application: Node) -> list[str]:
    """Both WebView opt-outs must stand in <application>, each once and as a boolean.

    WebView reads them as booleans from the application's meta-data, so an entry under another
    element, a text and a reference to a resource do not count.

    WebView also opens its pages to a debugger by itself in an app that is debuggable, so the
    APK must not be. On a development build of Android it does so in every app, and no APK can
    change that.
    """
    problems = []
    if application.attrs.get("debuggable") not in (None, "false"):
        problems.append("the app is debuggable: WebView then opens every page to a debugger")
    for name, wanted in WEBVIEW_META_DATA.items():
        entries = [n for n in application.children if n.tag == "meta-data" and n.attrs.get("name") == name]
        got = [("text " if "value" in n.quoted else "") + str(n.attrs.get("value")) for n in entries]
        if got != [wanted]:
            problems.append(f"<application> needs one <meta-data> {name} with the boolean {wanted}, "
                            f"found {', '.join(got) or 'none'}")
    return problems


def check_manifest(apk: str, defined: set[str]) -> list[str]:
    problems = []
    manifest = xmltree(apk, "AndroidManifest.xml")
    problems += check_repeated_attributes(manifest, "AndroidManifest.xml")
    application = manifest.find("application")[0]
    files = resource_files(apk)
    resource_dump = subprocess.run([aapt2(), "dump", "resources", apk], check=True,
                                   capture_output=True, text=True).stdout
    resource_names = dict(re.findall(r"^\s*resource (0x[0-9a-f]+) (\S+)", resource_dump, re.MULTILINE))
    problems += check_exported_components(manifest, application, resource_names)
    problems += check_strict_manifest(manifest, application)
    problems += check_weather_receiver(manifest)
    problems += check_sign_in_process(manifest)
    problems += check_component_classes(manifest, defined, string_resources(resource_dump))
    problems += check_memory_protections(manifest)
    problems += accrescent_rules.check_manifest(manifest)
    problems += check_webview_manifest(application)
    nodes = [manifest]
    while nodes:
        node = nodes.pop()
        problems += check_removed_protocol(node.attrs.values())
        nodes.extend(node.children)

    def rules(attr: str, name: str) -> Node | None:
        ref = application.attrs.get(attr, "").lstrip("@")
        resource, path = files.get(ref, (None, None))
        if resource != name:
            problems.append(f"manifest {attr} is {resource or 'unset'}, not Orb's {name}")
            return None
        tree = xmltree(apk, path)
        problems.extend(check_repeated_attributes(tree, path))
        return tree

    if application.attrs.get("allowBackup") != "true":
        problems.append("backup is not allowed: a restore can't bring Orb's data back")
    if application.attrs.get("usesCleartextTraffic") not in (None, "false"):
        problems.append("the manifest allows plain HTTP (usesCleartextTraffic)")

    extraction = rules("dataExtractionRules", "xml/data_extraction_rules")
    if extraction:
        for kind in ("cloud-backup", "device-transfer"):
            sections = extraction.find(kind)
            if len(sections) != 1:
                problems.append(f"data extraction rules have {len(sections)} <{kind}> sections")
                continue
            got = {(n.attrs.get("domain"), n.attrs.get("path")) for n in sections[0].find("include")}
            if got != BACKUP_INCLUDES or sections[0].find("exclude"):
                problems.append(f"<{kind}> copies {sorted(got)}, expected {sorted(BACKUP_INCLUDES)}")
        cloud = extraction.find("cloud-backup")
        if cloud and cloud[0].attrs.get("disableIfNoEncryptionCapabilities") != "true":
            problems.append("cloud backup is not limited to services that encrypt on the phone")
    full = rules("fullBackupContent", "xml/backup_rules")
    if full:
        includes = full.find("include")
        got = {(n.attrs.get("domain"), n.attrs.get("path")) for n in includes}
        if got != BACKUP_INCLUDES or full.find("exclude"):
            problems.append(f"backup rules copy {sorted(got)}, expected {sorted(BACKUP_INCLUDES)}")
        if any("clientSideEncryption" not in n.attrs.get("requireFlags", "") for n in includes):
            problems.append("backup rules copy data without requiring client-side encryption")

    network = rules("networkSecurityConfig", "xml/network_security_config")
    if network:
        for config in network.find("base-config") + network.find("domain-config"):
            if config.attrs.get("cleartextTrafficPermitted") not in (None, "false"):
                problems.append(f"the network security config allows plain HTTP in <{config.tag}>")

        anchors = network.find("certificates")
        if not anchors or any(n.attrs.get("src") != "system" for n in anchors):
            problems.append("network trust anchors must be system CAs only")

    for component in manifest.find("receiver") + manifest.find("activity") + manifest.find("service"):
        if component.attrs.get("name", "").startswith("coredevices.coreapp.debug."):
            problems.append(f"debug component {component.attrs['name']} is in the manifest")
    return problems


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    defined: set[str] = set()
    mentioned: set[str] = set()
    problems: list[str] = []
    with zipfile.ZipFile(sys.argv[1]) as apk:
        names = apk.namelist()
        problems += check_64_bit_libraries(names) + check_notices(names)
        for name in names:
            if name.startswith("classes") and name.endswith(".dex"):
                data = apk.read(name)
                strings = dex_strings(data)
                problems += check_removed_protocol(strings) + check_hosts(strings)
                problems += check_webview_debugging(strings) + check_decoder_calls(strings)
                d, m = dex_classes(data)
                defined |= d
                mentioned |= m
        for name in names:
            for needle, what in FORBIDDEN_LIBRARIES.items():
                if name.startswith("lib/") and needle in name:
                    problems.append(f"native library {name}: {what}")
            if name.startswith("lib/") and name.endswith(".so"):
                problems += check_native_library(name, apk.read(name))

    problems += check_classes(defined, mentioned)
    problems += check_code(sys.argv[1])

    problems += check_manifest(sys.argv[1], defined)
    problems += accrescent_rules.check_apk(sys.argv[1], aapt2)

    print(f"{sys.argv[1]}: {len(defined)} classes in {sum(n.endswith('.dex') for n in names)} dex files")
    if problems:
        print("FAIL")
        for problem in problems:
            print("  " + problem)
        return 1
    print("OK: no forbidden classes, hosts or native libraries, and no native code of Orb's own;\n"
          "    backup rules, HTTPS-only and manifest as expected;\n"
          "    no code loading from memory or storage, no native debugging, native libraries loadable from the APK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
