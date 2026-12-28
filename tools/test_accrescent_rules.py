"""Tests of the Accrescent rules with made-up manifests and files; no Android tools required."""
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import accrescent_rules as rules
from check_apk import WEBVIEW_META_DATA, Node


def tree(application=None, sdk=36, permissions=(), service_action=None):
    manifest = Node("manifest")

    def add(parent, tag, **attrs):
        node = Node(tag)
        node.attrs = attrs
        parent.children.append(node)
        return node
    add(manifest, "uses-sdk", minSdkVersion="26", targetSdkVersion=str(sdk))
    for name in permissions:
        add(manifest, "uses-permission", name=name)
    app = add(manifest, "application", **(application or {}))
    app.values = {0x01010624: "2", 0x01010625: "true"}  # memtagMode="sync" and nativeHeapZeroInitialized="true"
    for name, value in WEBVIEW_META_DATA.items():
        add(app, "meta-data", name=name, value=value)
    if service_action:
        add(add(add(app, "service", name="S"), "intent-filter"), "action", name=service_action)
    return manifest


class ManifestTest(unittest.TestCase):
    def test_orbs_manifest_passes(self):
        permissions = ["android.permission." + name for name in rules.EXPLAINED_PERMISSIONS]
        self.assertEqual([], rules.check_manifest(tree(
            {"debuggable": "false"}, permissions=permissions + ["android.permission.INTERNET"],
            service_action="android.service.notification.NotificationListenerService")))

    def test_the_document_explains_these_permissions(self):
        document = (Path(__file__).parent.parent / "docs" / "accrescent.md").read_text()
        rows = [line.split("|")[1] for line in document.splitlines() if line.startswith("| `")]
        explained = {name for row in rows for name in re.findall(r"`([A-Z_]+)`", row)}
        self.assertEqual(rules.EXPLAINED_PERMISSIONS, explained & rules.REVIEWED_PERMISSIONS)

    def test_debuggable_and_test_only_fail(self):
        for attribute in ("debuggable", "testOnly"):
            with self.subTest(attribute):
                self.assertEqual(1, len(rules.check_manifest(tree({attribute: "true"}))))

    def test_old_target_sdk_fails(self):
        self.assertEqual(1, len(rules.check_manifest(tree(sdk=35))))

    def test_only_a_part_of_a_set_may_leave_out_the_target_sdk(self):
        manifest = tree()
        del manifest.children[0].attrs["targetSdkVersion"]
        self.assertEqual(1, len(rules.check_manifest(manifest)))
        manifest.attrs["split"] = "config.arm64_v8a"
        document = Node("#document")
        document.children.append(manifest)
        self.assertEqual([], rules.check_manifest(document))

    def test_a_new_reviewed_permission_fails(self):
        for name in ("REQUEST_INSTALL_PACKAGES", "QUERY_ALL_PACKAGES", "CAMERA"):
            with self.subTest(name):
                self.assertEqual(1, len(rules.check_manifest(tree(permissions=["android.permission." + name]))))

    def test_reviewed_services_fail(self):
        for action in rules.REVIEWED_SERVICES:
            with self.subTest(action):
                self.assertEqual(1, len(rules.check_manifest(tree(service_action=action))))


class NativeCodeTest(unittest.TestCase):
    def test_both_sizes_or_only_64_bit_pass(self):
        self.assertEqual([], rules.check_native_code(["lib/arm64-v8a/liba.so", "lib/armeabi-v7a/liba.so"]))
        self.assertEqual([], rules.check_native_code(["lib/arm64-v8a/liba.so", "assets/lib/x86/a"]))
        self.assertEqual([], rules.check_native_code(["classes.dex"]))

    def test_32_bit_alone_fails_for_each_library(self):
        self.assertEqual(1, len(rules.check_native_code(["lib/armeabi-v7a/liba.so"])))
        self.assertEqual(1, len(rules.check_native_code(
            ["lib/arm64-v8a/liba.so", "lib/armeabi-v7a/liba.so", "lib/armeabi-v7a/libb.so"])))
        self.assertEqual(1, len(rules.check_native_code(["lib/x86/liba.so", "lib/arm64-v8a/liba.so"])))

    def test_unsupported_architecture_alone_fails(self):
        self.assertEqual(1, len(rules.check_native_code(["lib/riscv64/liba.so"])))


def report(v2="true", v3="true", signers=1, name="CN=Orb", certificates=("a" * 64,)):
    return "\n".join([
        "Verifies", "Verified using v1 scheme (JAR signing): false",
        f"Verified using v2 scheme (APK Signature Scheme v2): {v2}",
        f"Verified using v3 scheme (APK Signature Scheme v3): {v3}",
        "Verified using v3.1 scheme (APK Signature Scheme v3.1): false",
        f"Number of signers: {signers}",
        *(line for number, certificate in enumerate(certificates, 1) for line in (
            f"Signer #{number} certificate DN: {name}",
            f"Signer #{number} certificate SHA-256 digest: {certificate}"))]) + "\n"


class SignatureTest(unittest.TestCase):
    def test_one_signer_with_v2_or_v3_passes(self):
        for text in (report(), report(v2="false"), report(v3="false")):
            self.assertEqual(([], "a" * 64), rules.check_signature_report(text))

    def test_v1_alone_two_signers_and_the_debug_key_fail(self):
        self.assertEqual(1, len(rules.check_signature_report(report(v2="false", v3="false"))[0]))
        self.assertEqual(1, len(rules.check_signature_report(
            report(signers=2, certificates=("a" * 64, "b" * 64)))[0]))
        self.assertEqual(1, len(rules.check_signature_report(report(name="C=US, O=Android, CN=Android Debug"))[0]))


class SetTest(unittest.TestCase):
    def check(self, apks, toc=True, signed=(), manifests=None):
        """`manifests` are those of the APKs in their order. Without them each APK has a complete one."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "orb.apks"
            with zipfile.ZipFile(path, "w") as out:
                if toc:
                    out.writestr("toc.pb", b"")
                for name, files in apks.items():
                    part = Path(directory) / "part"
                    with zipfile.ZipFile(part, "w") as apk:
                        for file in files:
                            apk.writestr(file, b"")
                        if name in signed:
                            apk.writestr("META-INF/A.RSA", b"")
                    out.write(part, name)
            with mock.patch("check_apk.xmltree", side_effect=manifests or [tree() for _ in apks]), \
                    mock.patch.object(rules, "check_signature", side_effect=[([], c) for c in signed.values()]
                                      if signed else None):
                return rules.check_set(str(path))[0]

    MASTER, ARM64, ARM = "splits/base-master.apk", "splits/base-arm64_v8a.apk", "splits/base-armeabi_v7a.apk"

    def test_native_code_is_compared_across_the_set(self):
        both = {self.MASTER: ["classes.dex"], self.ARM64: ["lib/arm64-v8a/a.so"], self.ARM: ["lib/armeabi-v7a/a.so"]}
        self.assertEqual([], self.check(both))
        del both[self.ARM64]
        self.assertEqual(1, len(self.check(both)))

    def test_what_is_no_set_fails(self):
        self.assertEqual(1, len(self.check({self.MASTER: []}, toc=False)))
        self.assertEqual(1, len(self.check({})))
        self.assertEqual(1, len(self.check({"universal.apk": []})))

    def test_the_set_opts_in_to_the_memory_protections(self):
        def manifest(values, split=None):
            document, root = Node("#document"), tree()
            document.children.append(root)
            root.find("application")[0].values = values
            root.attrs = {"split": split} if split else {}
            return document
        both = tree().find("application")[0].values
        # One base-master APK for each group of Android versions, and the parts, which have no say in it.
        apks = {self.MASTER: [], "splits/base-master_2.apk": [], self.ARM64: ["lib/arm64-v8a/a.so"]}
        part = manifest({}, "config.arm64_v8a")
        self.assertEqual([], self.check(apks, manifests=[manifest(both), manifest(both), part]))
        for resource_id, value in ((0x01010624, "0"), (0x01010624, "1"), (0x01010625, "false")):
            with self.subTest(resource_id=resource_id, value=value):
                problems = self.check(apks, manifests=[manifest(both), manifest({**both, resource_id: value}), part])
                self.assertEqual(1, len(problems), problems)
                self.assertTrue(problems[0].startswith("splits/base-master_2.apk: the manifest does not opt in to"))
        self.assertEqual(2, len(self.check(apks, manifests=[manifest({}), manifest(both), part])))

    def test_the_set_opts_out_of_webview_metrics_and_safe_browsing(self):
        def manifest(without=(), split=None):
            document, root = Node("#document"), tree()
            document.children.append(root)
            application = root.find("application")[0]
            application.children = [n for n in application.children if n.attrs.get("name") not in without]
            root.attrs = {"split": split} if split else {}
            return document
        # One base-master APK for each group of Android versions, and the parts, which have no say in it.
        apks = {self.MASTER: [], "splits/base-master_2.apk": [], self.ARM64: ["lib/arm64-v8a/a.so"]}
        part = manifest(WEBVIEW_META_DATA, "config.arm64_v8a")
        self.assertEqual([], self.check(apks, manifests=[manifest(), manifest(), part]))
        for name in WEBVIEW_META_DATA:
            with self.subTest(name):
                problems = self.check(apks, manifests=[manifest(), manifest([name]), part])
                self.assertEqual(1, len(problems), problems)
                self.assertTrue(problems[0].startswith("splits/base-master_2.apk: "), problems)
                self.assertIn(name, problems[0])
        self.assertEqual(2, len(self.check(apks, manifests=[manifest(WEBVIEW_META_DATA), manifest(), part])))

    def test_all_or_none_are_signed_with_one_key(self):
        apks = {self.MASTER: [], self.ARM64: ["lib/arm64-v8a/a.so"]}
        self.assertEqual([], self.check(apks, signed={self.MASTER: "a", self.ARM64: "a"}))
        self.assertEqual(1, len(self.check(apks, signed={self.MASTER: "a", self.ARM64: "b"})))
        self.assertEqual(1, len(self.check(apks, signed={self.MASTER: "a"})))

    def test_a_signature_with_a_problem_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            part, path = Path(directory, "part"), Path(directory, "orb.apks")
            with zipfile.ZipFile(part, "w") as apk:
                apk.writestr("META-INF/A.RSA", b"")
            with zipfile.ZipFile(path, "w") as out:
                out.writestr("toc.pb", b"")
                out.write(part, self.MASTER)
            with mock.patch("check_apk.xmltree", return_value=tree()), \
                    mock.patch.object(rules, "check_signature", return_value=(["not verified"], "a")):
                self.assertEqual([f"{self.MASTER}: not verified"], rules.check_set(str(path))[0])

    def test_the_exit_code_says_whether_the_set_passed(self):
        for problems, code, last in (([], 0, "OK"), (["one", "two"], 1, "FAIL")):
            with mock.patch.object(rules, "check_set", return_value=(problems, 3)), \
                    mock.patch("sys.argv", ["accrescent_rules.py", "orb.apks"]), mock.patch("builtins.print") as out:
                self.assertEqual(code, rules.main())
            printed = [str(call.args[0]) for call in out.call_args_list]
            self.assertTrue(printed[-1].startswith(last), printed)
            self.assertEqual(["  " + problem for problem in problems], printed[1:-1])

    def setUp(self):
        # test_check_apk_strict.py runs these rules on a set. The files here are empty.
        for rule in ("check_code", "check_strict_manifest"):
            patch = mock.patch("check_apk." + rule, return_value=[])
            patch.start()
            self.addCleanup(patch.stop)


if __name__ == "__main__":
    unittest.main()
