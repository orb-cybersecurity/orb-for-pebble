#!/usr/bin/env python3
"""Accrescent's automated checks, and the parts of its review that an APK can show.

Usage: python3 tools/accrescent_rules.py path/to/orb.apks

Checks an APK set from tools/accrescent_apks.sh, signed or not. tools/check_apk.py applies the same
rules to a single APK. The rules are those of https://accrescent.app/docs/guide/appendix/requirements/
Orb adds rules of its own. Each APK of a set has to follow the strict settings rules of
tools/check_apk.py. The set opts in to the memory protections that check_apk.py wants of the
release APK, and it opts out of the same WebView services.
"""

import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

# https://developer.android.com/google/play/requirements/target-sdk for new apps, which Accrescent follows.
MIN_TARGET_SDK = 36
MAX_SET_SIZE = 1 << 30
ABIS_32_TO_64 = {"armeabi-v7a": "arm64-v8a", "x86": "x86_64"}
DEBUG_CERTIFICATE = "CN=Android Debug"

# Accrescent reviews each app that has one of these.
REVIEWED_PERMISSIONS = {
    "ACCESS_BACKGROUND_LOCATION", "ACCESS_COARSE_LOCATION", "ACCESS_FINE_LOCATION", "BLUETOOTH_SCAN", "CAMERA",
    "MANAGE_EXTERNAL_STORAGE", "NEARBY_WIFI_DEVICES", "PROCESS_OUTGOING_CALLS", "QUERY_ALL_PACKAGES",
    "READ_CALL_LOG", "READ_CONTACTS", "READ_EXTERNAL_STORAGE", "READ_MEDIA_AUDIO", "READ_MEDIA_IMAGES",
    "READ_MEDIA_VIDEO", "READ_PHONE_NUMBERS", "READ_PHONE_STATE", "READ_SMS", "RECEIVE_MMS", "RECEIVE_SMS",
    "RECEIVE_WAP_PUSH", "RECORD_AUDIO", "REQUEST_INSTALL_PACKAGES", "SEND_SMS", "WRITE_CALL_LOG",
    "WRITE_CONTACTS", "SYSTEM_ALERT_WINDOW",
}
# Those Orb has. docs/accrescent.md says what each is for, so a new one needs a row there first.
EXPLAINED_PERMISSIONS = {
    "ACCESS_BACKGROUND_LOCATION", "ACCESS_COARSE_LOCATION", "ACCESS_FINE_LOCATION", "BLUETOOTH_SCAN",
    "READ_CALL_LOG", "READ_CONTACTS", "READ_PHONE_STATE", "RECORD_AUDIO", "SEND_SMS",
}
REVIEWED_SERVICES = {"android.accessibilityservice.AccessibilityService", "android.net.VpnService",
                     "android.view.InputMethod"}


def is_part(manifest) -> bool:
    """True for an APK of a set that is not its base-master APK. It names the part it is."""
    return any(node.attrs.get("split") for node in manifest.find("manifest"))


def check_manifest(manifest) -> list[str]:
    """`manifest` is the tree that check_apk.xmltree reads."""
    problems = []
    for application in manifest.find("application"):
        for attribute in ("debuggable", "testOnly"):
            if application.attrs.get(attribute, "false") != "false":
                problems.append(f"Accrescent takes no app with android:{attribute}")
    for sdk in manifest.find("uses-sdk"):
        if is_part(manifest) and "targetSdkVersion" not in sdk.attrs:  # only the base-master APK has it
            continue
        target = int(sdk.attrs.get("targetSdkVersion", "0"))
        if target < MIN_TARGET_SDK:
            problems.append(f"target SDK is {target}, Accrescent wants {MIN_TARGET_SDK} or newer")
    for kind in ("uses-permission", "uses-permission-sdk-23"):
        for node in manifest.find(kind):
            name = node.attrs.get("name", "").removeprefix("android.permission.")
            if name in REVIEWED_PERMISSIONS - EXPLAINED_PERMISSIONS:
                problems.append(f"Accrescent reviews the permission {name}, and docs/accrescent.md does not explain it")
    for service in manifest.find("service"):
        for action in service.find("action"):
            if action.attrs.get("name") in REVIEWED_SERVICES:
                problems.append(f"Accrescent reviews this service: {action.attrs['name']}")
    return problems


def check_native_code(names) -> list[str]:
    """32-bit code needs the same libraries as 64-bit code. `names` are those of the APK or the whole set."""
    libraries: dict[str, set[str]] = {}
    for name in names:
        if match := re.fullmatch(r"lib/([^/]+)/([^/]+)", name):
            libraries.setdefault(match[1], set()).add(match[2])
    problems = []
    if libraries and not set(libraries) & {*ABIS_32_TO_64, *ABIS_32_TO_64.values()}:
        problems.append(f"native code only for {sorted(libraries)}, which Accrescent does not support")
    for narrow, wide in ABIS_32_TO_64.items():
        for library in sorted(libraries.get(narrow, set()) - libraries.get(wide, set())):
            problems.append(f"lib/{narrow}/{library} has no {wide} counterpart")
    return problems


def has_signature(path) -> bool:
    """True if the file holds an APK Signing Block or a v1 signature."""
    with zipfile.ZipFile(path) as apk:
        if any(re.fullmatch(r"META-INF/[^/]+\.(SF|RSA|DSA|EC)", name) for name in apk.namelist()):
            return True
        directory = apk.start_dir
    with open(path, "rb") as file:
        file.seek(max(0, directory - 16))
        return file.read(16) == b"APK Sig Block 42"


def check_signature_report(report: str) -> tuple[list[str], str | None]:
    """Problems in the output of `apksigner verify -v --print-certs`, and the certificate's SHA-256."""
    problems = []
    if not re.search(r"^Verified using v(2|3|3\.1) scheme .*: true$", report, re.MULTILINE):
        problems.append("not signed with APK signature scheme v2, v3 or v3.1")
    # Named once per signature scheme and Android version, always with the certificate.
    digests = set(re.findall(r"certificate SHA-256 digest: ([0-9a-f]{64})", report))
    signers = re.search(r"^Number of signers: (\d+)$", report, re.MULTILINE)
    if len(digests) != 1 or not signers or signers[1] != "1":
        problems.append(f"needs exactly one signer, has {len(digests)} certificates")
    if DEBUG_CERTIFICATE.lower() in report.lower():
        problems.append("signed with a debug certificate")
    return problems, digests.pop() if len(digests) == 1 else None


def check_signature(path, aapt2) -> tuple[list[str], str | None]:
    result = subprocess.run([str(Path(aapt2()).with_name("apksigner")), "verify", "-v", "--print-certs", str(path)],
                            capture_output=True, text=True)
    if result.returncode:
        return ["the signature does not verify: " + (result.stdout + result.stderr).strip()[:300]], None
    return check_signature_report(result.stdout)


def check_apk(path, aapt2) -> list[str]:
    """What check_apk.py adds for a single APK besides the manifest. An unsigned one passes.

    `aapt2` returns the path of that tool. apksigner stands beside it.
    """
    with zipfile.ZipFile(path) as apk:
        problems = check_native_code(apk.namelist())
    return problems + (check_signature(path, aapt2)[0] if has_signature(path) else [])


def check_set(path: str) -> tuple[list[str], int]:
    """Check every APK of a set and the set as a whole. Returns the problems and the number of APKs."""
    import check_apk as single
    problems, names, certificates, unsigned = [], [], set(), 0
    if Path(path).stat().st_size > MAX_SET_SIZE:
        problems.append("the set is larger than 1 GiB")
    with zipfile.ZipFile(path) as apks, tempfile.TemporaryDirectory() as directory:
        entries = [n for n in apks.namelist() if n.endswith(".apk")]
        if "toc.pb" not in apks.namelist() or not entries:
            return problems + ["not an APK set from bundletool"], len(entries)
        if not any("base-master" in entry for entry in entries):
            problems.append("the set has no base-master APK")
        for entry in entries:
            file = Path(directory) / "part.apk"
            file.write_bytes(apks.read(entry))
            with zipfile.ZipFile(file) as apk:
                names += apk.namelist()
            manifest = single.xmltree(str(file), "AndroidManifest.xml")
            found = check_manifest(manifest) + single.check_code(str(file))
            if not is_part(manifest):  # Android takes the settings of the app from here
                found += single.check_memory_protections(manifest)
                for application in manifest.find("application"):
                    found += single.check_strict_manifest(manifest, application)
                    found += single.check_webview_manifest(application)
            if has_signature(file):
                signature, certificate = check_signature(file, single.aapt2)
                found += signature
                certificates.add(certificate)
            else:
                unsigned += 1
            problems += [f"{entry}: {problem}" for problem in found]
        if unsigned not in (0, len(entries)):
            problems.append(f"{unsigned} of {len(entries)} APKs are not signed")
        if len(certificates) > 1:
            problems.append("the APKs are signed with different certificates")
    return problems + check_native_code(names), len(entries)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    problems, count = check_set(sys.argv[1])
    print(f"{sys.argv[1]}: {count} APKs")
    for problem in problems:
        print("  " + problem)
    print("FAIL" if problems else "OK: the set follows Accrescent's automated rules and the strict settings rules")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
