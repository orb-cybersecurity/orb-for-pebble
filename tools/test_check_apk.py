"""Regression tests for the release manifest surface check; no Android tools required."""
import contextlib
import copy
import json
import os
import re
import struct
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from check_apk import (Node, check_64_bit_libraries, check_exported_components, check_component_classes, check_classes,
                       check_hosts, check_manifest, check_memory_protections, check_removed_protocol,
                       check_repeated_attributes, check_sign_in_process, check_weather_receiver, check_webview_debugging,
                       check_webview_manifest,
                       main, aapt2, dex_strings, string_resources, xmltree)
from check_apk import FORBIDDEN_LIBRARIES, NOTICES, check_decoder_calls, check_native_library


def link(test, folder, name: str, manifest: str) -> Node:
    """The manifest of a real APK that aapt2 links from this source. Skips the test without an Android SDK."""
    sdk = Path(os.environ.get("ANDROID_HOME", Path.home() / "Android" / "Sdk"))
    platforms = sorted(sdk.glob("platforms/*/android.jar"),
                       key=lambda jar: [int(number) for number in re.findall(r"\d+", jar.parent.name)])
    if not platforms or not (os.environ.get("AAPT2") or list(sdk.glob("build-tools/*/aapt2"))):
        test.skipTest("no Android SDK")
    source, apk = Path(folder, f"{name}.xml"), Path(folder, f"{name}.apk")
    source.write_text(manifest)
    subprocess.run([aapt2(), "link", "-o", str(apk), "-I", str(platforms[-1]), "--manifest", str(source)],
                   check=True, capture_output=True)
    return xmltree(str(apk), "AndroidManifest.xml")


class ExportedComponentsTest(unittest.TestCase):
    def setUp(self):
        self.manifest = Node('manifest')
        self.app = Node('application')
        self.manifest.children.append(self.app)
        for row in json.loads(Path(__file__).with_name('exported_components.json').read_text()):
            node = Node(row['kind'])
            node.attrs = {key: value for key, value in row.items() if key != 'kind'}
            node.attrs['exported'] = 'true'
            if node.attrs['enabled'].startswith('@bool/'):
                node.attrs['enabled'] = '@0x123'
            self.app.children.append(node)
        self.names = {'0x123': 'bool/enable_system_job_service_default'}

    def test_reviewed_surface_passes(self):
        self.assertEqual([], check_exported_components(self.manifest, self.app, self.names))

    def test_every_component_kind_is_checked_even_when_disabled(self):
        for kind in ('activity', 'activity-alias', 'provider', 'service', 'receiver'):
            with self.subTest(kind=kind):
                manifest, app = copy.deepcopy((self.manifest, self.app))
                node = Node(kind)
                node.attrs = {'name': 'new.Component', 'exported': 'true', 'enabled': 'false'}
                app.children.append(node)
                self.assertTrue(check_exported_components(manifest, app, self.names))

    def test_weakened_required_permission_is_rejected(self):
        node = next(n for n in self.app.children if n.attrs['permission'])
        node.attrs['permission'] = ''
        self.assertTrue(check_exported_components(self.manifest, self.app, self.names))

    def test_alias_target_changes_are_rejected(self):
        node = next(n for n in self.app.children if n.tag == 'activity-alias')
        node.attrs['targetActivity'] = 'another.Activity'
        self.assertTrue(check_exported_components(self.manifest, self.app, self.names))

    def test_provider_read_permission_changes_are_rejected(self):
        node = next(n for n in self.app.children if n.tag == 'provider')
        node.attrs['readPermission'] = 'changed.permission'
        self.assertTrue(check_exported_components(self.manifest, self.app, self.names))


class WeatherReceiverTest(unittest.TestCase):
    NAME = "coredevices.pebble.weather.phone.PhoneWeatherReceiver"

    def manifest(self, action="nodomain.freeyourgadget.gadgetbridge.ACTION_GENERIC_WEATHER", **attrs):
        root, receiver, intents, hears = [Node(tag) for tag in ("manifest", "receiver", "intent-filter", "action")]
        receiver.attrs = {"name": self.NAME, "enabled": "false", "intentMatchingFlags": "0x00000002", **attrs}
        hears.attrs = {"name": action}
        root.children, receiver.children, intents.children = [receiver], [intents], [hears]
        return root

    def test_a_receiver_that_is_off_and_hears_only_weather_passes(self):
        self.assertEqual([], check_weather_receiver(self.manifest()))

    def test_one_that_is_on_or_hears_more_is_refused(self):
        for manifest in (self.manifest(enabled="true"), self.manifest(enabled="@0x1"), self.manifest(intentMatchingFlags="0x00000001"),
                         self.manifest(intentMatchingFlags=""), self.manifest(action="other"), Node("manifest")):
            self.assertEqual(1, len(check_weather_receiver(manifest)))

    def test_the_manifest_of_a_real_apk_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            tree = link(self, folder, "weather", f"""<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="orb.test">
                <application><receiver android:name="{self.NAME}" android:enabled="false" android:exported="true"
                android:intentMatchingFlags="enforceIntentFilter"><intent-filter>
                <action android:name="nodomain.freeyourgadget.gadgetbridge.ACTION_GENERIC_WEATHER"/></intent-filter></receiver>
                </application></manifest>""")
        self.assertEqual([], check_weather_receiver(tree))


class SignInProcessTest(unittest.TestCase):
    PAGE = "coredevices.pebble.config.WebSignInActivity"
    SERVICE = "coredevices.pebble.config.WebSignInService"

    def manifest(self, page=None, service=None, more=()):
        """Changes to the page and the service, and more components. A value of None takes an attribute away."""
        root, app = Node("manifest"), Node("application")
        root.children = [app]
        parts = [("activity", {"name": self.PAGE, "process": ":signin", "exported": "false", **(page or {})}),
                 ("service", {"name": self.SERVICE, "exported": "false", **(service or {})}),
                 ("activity", {"name": "coredevices.coreapp.MainActivity", "exported": "true"})]
        for tag, attrs in (*parts, *more):
            node = Node(tag)
            node.attrs = {key: value for key, value in attrs.items() if value is not None}
            app.children.append(node)
        return root

    def test_the_page_in_its_process_passes(self):
        self.assertEqual([], check_sign_in_process(self.manifest()))

    def test_a_page_without_its_process_is_refused(self):
        for process in (None, "", ":other", "signin"):
            with self.subTest(process):
                self.assertEqual(1, len(check_sign_in_process(self.manifest(page={"process": process}))))

    def test_a_page_or_service_that_other_apps_reach_is_refused(self):
        for exported in ("true", None):
            for part in ("page", "service"):
                with self.subTest(part=part, exported=exported):
                    self.assertEqual(1, len(check_sign_in_process(self.manifest(**{part: {"exported": exported}}))))
        alias = {"name": "Alias", "targetActivity": self.PAGE}
        self.assertEqual(1, len(check_sign_in_process(self.manifest(more=[("activity-alias", alias)]))))

    def test_nothing_else_runs_in_a_second_process(self):
        self.assertEqual(1, len(check_sign_in_process(self.manifest(service={"process": ":signin"}))))
        for kind in ("activity", "service", "receiver", "provider"):
            with self.subTest(kind):
                self.assertEqual(1, len(check_sign_in_process(self.manifest(more=[(kind, {"name": "x", "process": ":signin"})]))))
        self.assertEqual(1, len(check_sign_in_process(self.manifest(more=[("provider", {"name": "x", "multiprocess": "true"})]))))
        self.assertEqual(0, len(check_sign_in_process(self.manifest(more=[("provider", {"name": "x", "multiprocess": "false"})]))))
        self.assertEqual(1, len(check_sign_in_process(self.manifest(more=[("service", {"name": "x", "isolatedProcess": "true"})]))))
        self.assertEqual(0, len(check_sign_in_process(self.manifest(more=[("service", {"name": "x", "isolatedProcess": "false"})]))))
        whole_app = self.manifest()
        whole_app.children[0].attrs["process"] = ":signin"
        self.assertEqual(1, len(check_sign_in_process(whole_app)))

    def test_a_missing_or_second_page_is_refused(self):
        self.assertEqual(2, len(check_sign_in_process(Node("manifest"))))
        self.assertTrue(check_sign_in_process(self.manifest(more=[("activity", {"name": self.PAGE, "process": ":signin", "exported": "false"})])))

    def test_the_manifest_of_a_real_apk_is_read(self):
        for process, problems in (('android:process=":signin"', 0), ("", 1)):
            with self.subTest(process), tempfile.TemporaryDirectory() as folder:
                tree = link(self, folder, "signin", f"""<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="orb.test">
                    <application><activity android:name="{self.PAGE}" {process} android:exported="false"/>
                    <service android:name="{self.SERVICE}" android:exported="false"/></application></manifest>""")
                self.assertEqual(problems, len(check_sign_in_process(tree)))


class ComponentClassesTest(unittest.TestCase):
    def manifest(self, kind="activity", **attrs):
        root, manifest, app, activity = [Node(tag) for tag in ("#document", "manifest", "application", kind)]
        manifest.attrs["package"] = "orb.test"
        activity.attrs = {"name": ".MainActivity", "exported": "true", **attrs}
        root.children.append(manifest)
        manifest.children.append(app)
        app.children.append(activity)
        return root

    def test_present_exported_activity_passes(self):
        self.assertEqual([], check_component_classes(self.manifest(), {"Lorb/test/MainActivity;"}))

    def test_absent_exported_activity_fails(self):
        self.assertTrue(check_component_classes(self.manifest(), set()))

    def test_disabled_exported_alias_requires_target_class(self):
        manifest = self.manifest("activity-alias", targetActivity=".MainActivity", enabled="false")
        self.assertTrue(check_component_classes(manifest, set()))
        self.assertEqual([], check_component_classes(manifest, {"Lorb/test/MainActivity;"}))

    def test_preview_tooling_is_rejected_even_if_private_and_present(self):
        for name in ("androidx.compose.ui.tooling.PreviewActivity",
                     "org.jetbrains.androidx.compose.ui.tooling.PreviewActivity",
                     "example.preview.OtherActivity"):
            with self.subTest(name=name):
                self.assertTrue(check_component_classes(self.manifest(name=name, exported="false"),
                                                       {"L" + name.replace(".", "/") + ";"}))

    def test_every_kind_of_component_needs_its_class_even_if_private(self):
        for kind in ("activity", "service", "receiver", "provider"):
            with self.subTest(kind=kind):
                manifest = self.manifest(kind, name="orb.test.Part", exported="false")
                self.assertTrue(check_component_classes(manifest, set()))
                self.assertEqual([], check_component_classes(manifest, {"Lorb/test/Part;"}))

    def test_application_classes_are_checked(self):
        for attribute in ("name", "appComponentFactory", "backupAgent", "zygotePreloadName", "manageSpaceActivity"):
            with self.subTest(attribute=attribute):
                manifest = self.manifest()
                manifest.find("application")[0].attrs[attribute] = "orb.test.Part"
                self.assertTrue(check_component_classes(manifest, {"Lorb/test/MainActivity;"}))
                self.assertEqual([], check_component_classes(manifest, {"Lorb/test/MainActivity;", "Lorb/test/Part;"}))

    def test_forbidden_component_is_rejected_with_and_without_its_class(self):
        name = "com.google.firebase.messaging.FirebaseMessagingService"
        manifest = self.manifest("service", name=name, exported="false")
        for defined in (set(), {"L" + name.replace(".", "/") + ";"}):
            with self.subTest(defined=defined):
                self.assertTrue(any("Firebase SDK" in p for p in check_component_classes(manifest, defined)))

    def test_forbidden_name_anywhere_in_the_manifest_is_rejected(self):
        manifest = self.manifest()
        entry = Node("meta-data")
        entry.attrs = {"name": "com.google.android.gms.version"}
        manifest.find("application")[0].children.append(entry)
        self.assertTrue(check_component_classes(manifest, {"Lorb/test/MainActivity;"}))

    def test_parent_activity_and_instrumentation_are_checked(self):
        main = "Lorb/test/MainActivity;"
        self.assertTrue(check_component_classes(self.manifest(parentActivityName=".Parent"), {main}))
        manifest = self.manifest()
        entry = Node("instrumentation")
        entry.attrs = {"name": "orb.test.Runner"}
        manifest.find("manifest")[0].children.append(entry)
        self.assertTrue(check_component_classes(manifest, {main}))
        self.assertEqual([], check_component_classes(manifest, {main, "Lorb/test/Runner;"}))

    def test_startup_initializers_need_their_class(self):
        main, strings = "Lorb/test/MainActivity;", {"0x7f01": {"androidx.startup"}}
        for value in ("androidx.startup", "@0x7f01"):
            with self.subTest(value=value):
                manifest = self.with_entry("meta-data", name="lib.Initializer", value=value)
                self.assertEqual(["startup initializer class absent from dex: lib.Initializer"],
                                 check_component_classes(manifest, {main}, strings))
                self.assertEqual([], check_component_classes(manifest, {main, "Llib/Initializer;"}, strings))

    def test_forbidden_values_without_a_class_are_rejected(self):
        for tag, attrs in (
            ("package", {"name": "com.google.android.gms"}),
            ("package", {"name": "com.android.vending"}),
            ("uses-permission", {"name": "com.google.android.c2dm.permission.RECEIVE"}),
            ("action", {"name": "com.google.android.c2dm.intent.RECEIVE"}),
            ("uses-permission", {"name": "com.android.vending.BILLING"}),
            ("uses-permission", {"name": "com.google.android.finsky.permission.BIND_GET_INSTALL_REFERRER_SERVICE"}),
            ("path-permission", {"permission": "com.google.android.gms.permission.X"}),
            ("meta-data", {"name": "registrar", "value": "com.google.firebase.components.ComponentRegistrar"}),
            ("meta-data", {"name": "backend:com.google.android.datatransport.cct.CctBackendFactory", "value": "cct"}),
            ("meta-data", {"name": "service", "value": "@0x7f02"}),
        ):
            with self.subTest(tag=tag, attrs=attrs):
                problems = check_component_classes(self.with_entry(tag, **attrs), {"Lorb/test/MainActivity;"},
                                                   {"0x7f02": {"harmless", "com.google.firebase.Service"}})
                self.assertEqual(1, len(problems), problems)

    def test_other_google_names_are_rejected(self):
        for tag, attrs in (
            ("package", {"name": "com.google.android.apps.fitness"}),
            ("package", {"name": "com.google.android.apps.healthdata.other"}),
            ("uses-library", {"name": "com.google.android.maps"}),
            ("uses-permission", {"name": "com.google.android.providers.gsf.permission.READ_GSERVICES"}),
            ("meta-data", {"name": "com.google.android.geo.API_KEY"}),
            ("meta-data", {"name": "com.google.mlkit.vision.DEPENDENCIES", "value": "barcode"}),
            ("action", {"name": "com.google.android.youtube.api.service.START"}),
            ("data", {"scheme": "market"}),
            ("data", {"scheme": "https", "host": "play.google.com"}),
            ("meta-data", {"name": "link", "value": "market://details?id=x"}),
            ("meta-data", {"name": "firebase_analytics_collection_enabled", "value": "false"}),
            ("meta-data", {"name": "firebase_crashlytics_collection_enabled", "value": "false"}),
            ("meta-data", {"name": "google_analytics_adid_collection_enabled", "value": "false"}),
            ("meta-data", {"name": "google_app_id", "value": "1"}),
            ("meta-data", {"name": "gcm_defaultSenderId", "value": "1"}),
        ):
            with self.subTest(tag=tag, attrs=attrs):
                problems = check_component_classes(self.with_entry(tag, **attrs), {"Lorb/test/MainActivity;"})
                self.assertEqual(1, len(problems), problems)

    def test_other_names_that_only_look_alike_pass(self):
        for name in ("com.google.android.apps.healthdata", "notcom.google.firebase", "my.market", "org.firebase",
                     "supermarket", "display.google.common"):
            with self.subTest(name=name):
                self.assertEqual([], check_component_classes(self.with_entry("package", name=name),
                                                             {"Lorb/test/MainActivity;"}))

    def with_entry(self, tag, **attrs):
        manifest, entry = self.manifest(), Node(tag)
        entry.attrs = attrs
        manifest.find("application")[0].children.append(entry)
        return manifest

    def test_implicit_exported_activity_is_checked(self):
        manifest = self.manifest()
        activity = manifest.find("activity")[0]
        del activity.attrs["exported"]
        activity.children.append(Node("intent-filter"))
        self.assertTrue(check_component_classes(manifest, set()))


class ManifestFromApkTest(unittest.TestCase):
    """check_manifest on aapt2's own output format, with a stand-in for aapt2."""
    ANDROID = "http://schemas.android.com/apk/res/android:"
    MANIFEST = f"""N: android=http://schemas.android.com/apk/res/android (line=2)
  E: manifest (line=2)
    A: package="orb.test" (Raw: "orb.test")
      E: application (line=20)
        A: {ANDROID}name(0x01010003)="orb.test.App" (Raw: "orb.test.App")
        A: {ANDROID}zygotePreloadName(0x01010599)="orb.test.Preload" (Raw: "orb.test.Preload")
          E: service (line=30)
            A: {ANDROID}name(0x01010003)="orb.test.Part" (Raw: "orb.test.Part")
            A: {ANDROID}exported(0x01010010)=false
          E: provider (line=40)
            A: {ANDROID}name(0x01010003)="orb.test.Startup" (Raw: "orb.test.Startup")
            A: {ANDROID}exported(0x01010010)=false
              E: meta-data (line=42)
                A: {ANDROID}name(0x01010003)="lib.Initializer" (Raw: "lib.Initializer")
                A: {ANDROID}value(0x01010024)=@0x7f0d001d
              E: meta-data (line=45)
                A: {ANDROID}name(0x01010003)="lib.service" (Raw: "lib.service")
                A: {ANDROID}value(0x01010024)=@0x7f0d001e
"""
    RESOURCES = """Binary APK
Package name=orb.test id=7f
  type string id=0d entryCount=2
    resource 0x7f0d001d string/androidx_startup
      () "androidx.startup"
    resource 0x7f0d001e string/service
      () "none"
      (de) "com.google.android.gms.service"
  type xml id=10 entryCount=1
    resource 0x7f100000 xml/paths
      () (file) res/xml/paths.xml type=XML
"""

    def problems(self, *classes):
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder, "aapt2")
            Path(folder, "xmltree").write_text(self.MANIFEST)
            Path(folder, "resources").write_text(self.RESOURCES)
            tool.write_text('#!/bin/sh\ncat "$(dirname "$0")/$2"\n')
            tool.chmod(0o755)
            with mock.patch.dict(os.environ, {"AAPT2": str(tool)}):
                return check_manifest("app.apk", {f"L{name.replace('.', '/')};" for name in classes})

    def test_classes_named_in_the_manifest_are_looked_up(self):
        names = {"application": "orb.test.Preload", "service": "orb.test.Part", "startup initializer": "lib.Initializer"}
        everything = {"orb.test.App", "orb.test.Startup", *names.values()}
        self.assertFalse([p for p in self.problems(*everything) if "absent from dex" in p])
        for kind, name in names.items():
            with self.subTest(name=name):
                self.assertIn(f"{kind} class absent from dex: {name}", self.problems(*(everything - {name})))

    def test_forbidden_names_are_found_in_string_resources(self):
        self.assertIn("<meta-data value> of Google Play services in the manifest: com.google.android.gms.service",
                      self.problems())

    def test_missing_memory_protections_are_reported(self):
        self.assertEqual(2, len([p for p in self.problems() if "does not opt in to" in p]))

    def test_only_strings_count_as_texts(self):
        self.assertEqual({"0x7f0d001d": {"androidx.startup"}, "0x7f0d001e": {"none", "com.google.android.gms.service"}},
                         string_resources(self.RESOURCES))


class MemoryProtectionsTest(unittest.TestCase):
    """The APK has to opt in to memory tagging in sync mode and to a zeroed native heap."""
    MEMTAG, ZERO = ("memtagMode", 0x01010624), ("nativeHeapZeroInitialized", 0x01010625)

    def manifest(self, memtag="2", zero="true", processes=()):
        root, manifest, app, group = [Node(tag) for tag in ("#document", "manifest", "application", "processes")]
        root.children.append(manifest)
        manifest.children.append(app)
        app.children.append(group)
        for (name, resource_id), value in ((self.MEMTAG, memtag), (self.ZERO, zero)):
            if value is not None:
                app.attrs[name], app.values[resource_id] = value, value
        for attrs in processes:
            process = Node("process")
            process.attrs = {"process": ":web", **attrs}
            process.values = {dict((self.MEMTAG, self.ZERO))[name]: value for name, value in attrs.items()}
            group.children.append(process)
        return root

    def test_both_opt_ins_pass(self):
        self.assertEqual([], check_memory_protections(self.manifest()))

    def test_each_missing_attribute_fails_on_its_own(self):
        self.assertEqual(["the manifest does not opt in to memory tagging in sync mode: "
                          "no android:memtagMode on <application>"],
                         check_memory_protections(self.manifest(memtag=None)))
        self.assertEqual(["the manifest does not opt in to zeroed native heap allocations: "
                          "no android:nativeHeapZeroInitialized on <application>"],
                         check_memory_protections(self.manifest(zero=None)))
        self.assertEqual(2, len(check_memory_protections(self.manifest(memtag=None, zero=None))))

    def test_a_manifest_without_an_application_fails(self):
        root = Node("#document")
        root.children.append(Node("manifest"))
        self.assertEqual(2, len(check_memory_protections(root)))

    def test_other_values_fail(self):
        for memtag in ("0", "1", "-1", "0xffffffff", "sync", "@0x7f010000"):
            with self.subTest(memtag=memtag):
                self.assertEqual(1, len(check_memory_protections(self.manifest(memtag=memtag))))
        for zero in ("false", "0", "@0x7f010000"):
            with self.subTest(zero=zero):
                self.assertEqual(1, len(check_memory_protections(self.manifest(zero=zero))))

    def test_an_attribute_android_does_not_read_fails(self):
        # The right name and value without Android's resource ID, as written without the android: prefix.
        for name, resource_id in (self.MEMTAG, self.ZERO):
            with self.subTest(name=name):
                manifest = self.manifest()
                del manifest.find("application")[0].values[resource_id]
                self.assertEqual(1, len(check_memory_protections(manifest)))
        # The right name and value under the resource ID of another attribute.
        manifest = self.manifest()
        application = manifest.find("application")[0]
        application.values[0x01010001] = application.values.pop(0x01010624)
        self.assertEqual(1, len(check_memory_protections(manifest)))

    def test_the_value_android_reads_counts_when_a_name_stands_twice(self):
        # android:memtagMode="off" with a second memtagMode="2" that Android does not read, and the like.
        for (name, resource_id), read, unread in ((self.MEMTAG, "0", "2"), (self.MEMTAG, "1", "2"),
                                                  (self.ZERO, "false", "true")):
            with self.subTest(name=name, read=read):
                manifest = self.manifest()
                application = manifest.find("application")[0]
                application.values[resource_id], application.attrs[name] = read, unread
                self.assertEqual(1, len(check_memory_protections(manifest)))
                application.values[resource_id], application.attrs[name] = unread, read
                self.assertEqual([], check_memory_protections(manifest))
        process = [{"memtagMode": "0"}]
        manifest = self.manifest(processes=process)
        manifest.find("process")[0].attrs["memtagMode"] = "2"
        self.assertEqual(1, len(check_memory_protections(manifest)))
        manifest = self.manifest(processes=process)
        manifest.find("process")[0].values.clear()
        self.assertEqual([], check_memory_protections(manifest))

    def test_a_process_may_not_weaken_either(self):
        for attrs in ({"memtagMode": "0"}, {"memtagMode": "1"}, {"nativeHeapZeroInitialized": "false"}):
            with self.subTest(attrs=attrs):
                problems = check_memory_protections(self.manifest(processes=[{}, attrs]))
                self.assertEqual(1, len(problems), problems)
                self.assertIn("process :web is without", problems[0])

    def test_a_process_that_sets_nothing_or_the_same_passes(self):
        processes = [{}, {"memtagMode": "2", "nativeHeapZeroInitialized": "true"}]
        self.assertEqual([], check_memory_protections(self.manifest(processes=processes)))

    def test_a_process_may_take_the_mode_of_the_application(self):
        # android:memtagMode="default" on a process is -1, and the process then runs as <application> says.
        self.assertEqual([], check_memory_protections(self.manifest(processes=[{"memtagMode": "-1"}])))
        problems = check_memory_protections(self.manifest(memtag="1", processes=[{"memtagMode": "-1"}]))
        self.assertEqual(["the manifest does not opt in to memory tagging in sync mode: android:memtagMode is 1"],
                         problems)
        self.assertEqual(1, len(check_memory_protections(self.manifest(memtag="-1"))))
        self.assertEqual(1, len(check_memory_protections(
            self.manifest(processes=[{"nativeHeapZeroInitialized": "-1"}]))))

    def test_a_32_bit_app_fails(self):
        # Memory tagging exists in 64-bit processes only.
        manifest = self.manifest()
        application = manifest.find("application")[0]
        application.values[0x01010515] = "true"
        self.assertEqual(["android:use32bitAbi on <application> lets Android run Orb as a 32-bit app, without memory tagging"],
                         check_memory_protections(manifest))
        application.values[0x01010515] = "false"
        self.assertEqual([], check_memory_protections(manifest))

    def test_32_bit_libraries_need_the_64_bit_ones(self):
        libraries = ["lib/{}/libandroidx.graphics.path.so", "lib/{}/libsqliteJni.so"]
        both = [name.format(abi) for abi in ("arm64-v8a", "armeabi-v7a") for name in libraries]
        for names in (both, both[:2], [], ["classes.dex", "lib/x86_64/libsqliteJni.so"], ["lib/readme"],
                      both + ["lib/x86_64/libsqliteJni.so"]):
            with self.subTest(names=names):
                self.assertEqual([], check_64_bit_libraries(names))
        for names in (both[2:], ["lib/armeabi/libsqliteJni.so"], both[2:] + ["lib/x86_64/libsqliteJni.so"],
                      both[2:] + ["lib/arm64-v8a"]):
            with self.subTest(names=names):
                problems = check_64_bit_libraries(names)
                self.assertEqual(1, len(problems), problems)
                self.assertIn("for 32-bit ARM only", problems[0])

    def test_an_apk_with_32_bit_libraries_only_fails(self):
        with tempfile.TemporaryDirectory() as work:
            apk = Path(work, "app.apk")
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("lib/armeabi-v7a/libsqliteJni.so", b"")
            with mock.patch("check_apk.check_manifest", return_value=[]), \
                    mock.patch("sys.argv", ["check_apk.py", str(apk)]), mock.patch("builtins.print") as out:
                self.assertEqual(1, main())
            self.assertIn("for 32-bit ARM only (armeabi-v7a)", str(out.call_args_list))
            with zipfile.ZipFile(apk, "a") as archive:
                archive.writestr("lib/arm64-v8a/libsqliteJni.so", b"")
            # The file names are all that counts here. The files are no libraries.
            with mock.patch("check_apk.check_manifest", return_value=[]), \
                    mock.patch("sys.argv", ["check_apk.py", str(apk)]), mock.patch("builtins.print") as out:
                main()
            self.assertNotIn("for 32-bit ARM only", str(out.call_args_list))

    # What aapt2 prints for a manifest with both attributes, and for one that has them without the
    # android: prefix.
    ANDROID = "http://schemas.android.com/apk/res/android:"
    DUMP = f"""N: android=http://schemas.android.com/apk/res/android (line=2)
  E: manifest (line=2)
    A: package="orb.test" (Raw: "orb.test")
      E: application (line=4)
        A: {ANDROID}label(0x01010001)="t" (Raw: "t")
        A: {ANDROID}memtagMode(0x01010624)=2
        A: {ANDROID}nativeHeapZeroInitialized(0x01010625)=true
"""
    UNREAD = """  E: manifest (line=2)
    A: package="orb.test" (Raw: "orb.test")
      E: application (line=4)
        A: memtagMode="2" (Raw: "2")
        A: nativeHeapZeroInitialized="true" (Raw: "true")
"""

    def parsed(self, dump):
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder, "aapt2")
            tool.write_text(f"#!/bin/sh\ncat <<'EOF'\n{dump}EOF\n")
            tool.chmod(0o755)
            with mock.patch.dict(os.environ, {"AAPT2": str(tool)}):
                return xmltree("app.apk", "AndroidManifest.xml")

    def test_the_form_aapt2_prints_is_read(self):
        self.assertEqual([], check_memory_protections(self.parsed(self.DUMP)))
        self.assertEqual(1, len(check_memory_protections(self.parsed(self.DUMP.replace("=2\n", "=1\n")))))
        self.assertEqual(1, len(check_memory_protections(self.parsed(self.DUMP.replace("=true", "=false")))))
        self.assertEqual(2, len(check_memory_protections(self.parsed(self.UNREAD))))

    def test_a_second_attribute_of_the_same_name_does_not_stand_in(self):
        # aapt2 prints the attributes Android reads first and those without a resource ID after them.
        unread = self.UNREAD.split("line=4)\n")[1]
        self.assertEqual(["the manifest does not opt in to memory tagging in sync mode: android:memtagMode is 0"],
                         check_memory_protections(self.parsed(self.DUMP.replace("=2\n", "=0\n") + unread)))
        self.assertEqual(["the manifest does not opt in to zeroed native heap allocations: "
                          "android:nativeHeapZeroInitialized is false"],
                         check_memory_protections(self.parsed(self.DUMP.replace("=true", "=false") + unread)))
        self.assertEqual([], check_memory_protections(self.parsed(self.DUMP + unread.replace("2", "0"))))

    def test_a_text_does_not_pass_for_an_attribute(self):
        text = "x:memtagMode(0x01010624)=2 x:nativeHeapZeroInitialized(0x01010625)=true x"
        label = 'label(0x01010001)="t" (Raw: "t")'
        application = self.DUMP.split("        A: ")[0]
        for value in (text, text.replace(" ", ""), f'x" {text}', f"x={text}"):
            with self.subTest(value=value):
                tree = self.parsed(f'{application}        A: {self.ANDROID}label(0x01010001)="{value}" (Raw: "{value}")\n')
                self.assertEqual({"label": value}, tree.find("application")[0].attrs)
                self.assertEqual(2, len(check_memory_protections(tree)))
        # aapt2 prints a line break in a value as it is, so the next line of the value starts like an attribute.
        value = f"x\n        A: {self.ANDROID}memtagMode(0x01010624)=2\n"
        with self.assertRaisesRegex(SystemExit, "can't read an attribute of <application>"):
            self.parsed(self.DUMP.replace(label, f'label(0x01010001)="{value}" (Raw: "{value}")'))

    def test_apks_linked_by_aapt2(self):
        """Real APKs, one per violation, where the Android SDK is installed."""
        both = 'android:memtagMode="sync" android:nativeHeapZeroInitialized="true"'
        zero = 'android:nativeHeapZeroInitialized="true"'
        process = '<processes><process android:process=":web" {} /></processes>'
        cases = (  # the attributes of <application>, what is inside it, and the problems to expect
            (both, "", 0),
            ("", "", 2),
            ('android:memtagMode="sync"', "", 1),
            ('android:nativeHeapZeroInitialized="true"', "", 1),
            (both.replace("sync", "async"), "", 1),
            (both.replace("sync", "off"), "", 1),
            (both.replace("true", "false"), "", 1),
            (both.replace("android:", ""), "", 2),
            (both, process.format('android:memtagMode="off"'), 1),
            (both, process.format('android:nativeHeapZeroInitialized="false"'), 1),
            (both, process.format(""), 0),
            (both, process.format('android:memtagMode="default"'), 0),
            (both, process.format('android:memtagMode="sync" android:nativeHeapZeroInitialized="true"'), 0),
            (both.replace("sync", "default"), "", 1),
            (both.replace("sync", "async"), process.format('android:memtagMode="default"'), 1),
            (both + ' android:use32bitAbi="true"', "", 1),
            (both + ' android:use32bitAbi="false"', "", 0),
            (both + ' use32bitAbi="true"', "", 0),
            # A second attribute of the same name that Android does not read.
            (f'android:memtagMode="off" memtagMode="2" {zero}', "", 1),
            (f'android:memtagMode="async" memtagMode="2" {zero}', "", 1),
            (f'memtagMode="2" android:memtagMode="off" {zero}', "", 1),
            ('android:memtagMode="sync" android:nativeHeapZeroInitialized="false" nativeHeapZeroInitialized="true"',
             "", 1),
            (both, process.format('android:memtagMode="off" memtagMode="2"'), 1),
            (both, process.format('android:nativeHeapZeroInitialized="false" nativeHeapZeroInitialized="true"'), 1),
            (both + ' memtagMode="0" nativeHeapZeroInitialized="false"', "", 0),
            (both, process.format('memtagMode="0" nativeHeapZeroInitialized="false"'), 0),
            # A text that looks like the attributes.
            ('android:label="x:memtagMode(0x01010624)=2 x" '
             'android:taskAffinity="x:nativeHeapZeroInitialized(0x01010625)=true x"', "", 2),
        )
        with tempfile.TemporaryDirectory() as folder:
            for number, (attributes, inside, expected) in enumerate(cases):
                with self.subTest(attributes=attributes, inside=inside):
                    tree = link(self, folder, str(number),
                                '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                                f'package="orb.test"><application {attributes}>{inside}</application></manifest>')
                    problems = check_memory_protections(tree)
                    self.assertEqual(expected, len(problems), problems)
            with self.assertRaises(SystemExit):
                link(self, folder, "break", '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                     'package="orb.test"><application android:label="x&#10;A: x:memtagMode(0x01010624)=2" /></manifest>')


class RepeatedAttributesTest(unittest.TestCase):
    """An attribute of the same name twice on one element, of which Android reads one."""
    ANDROID = "http://schemas.android.com/apk/res/android:"
    MANIFEST = f"""N: android=http://schemas.android.com/apk/res/android (line=2)
  E: manifest (line=2)
    A: package="orb.test" (Raw: "orb.test")
      E: application (line=4)
        A: {ANDROID}allowBackup(0x01010280)=true
        A: {ANDROID}networkSecurityConfig(0x01010527)=@0x7f100000
          E: activity (line=6)
            A: {ANDROID}name(0x01010003)="orb.test.Main" (Raw: "orb.test.Main")
            A: {ANDROID}exported(0x01010010)=false
"""
    NETWORK = f"""E: network-security-config (line=2)
  E: base-config (line=3)
    A: cleartextTrafficPermitted=false
      E: trust-anchors (line=4)
          E: certificates (line=5)
            A: src="system" (Raw: "system")
"""
    RESOURCES = """Binary APK
Package name=orb.test id=7f
  type xml id=10 entryCount=1
    resource 0x7f100000 xml/network_security_config
      () (file) res/xml/network_security_config.xml type=XML
"""

    def problems(self, manifest=MANIFEST, network=NETWORK):
        """What check_manifest says about these two files, with a stand-in for aapt2."""
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder, "aapt2")
            Path(folder, "AndroidManifest.xml").write_text(manifest)
            Path(folder, "network_security_config.xml").write_text(network)
            Path(folder, "resources").write_text(self.RESOURCES)
            tool.write_text('#!/bin/sh\ncd "$(dirname "$0")"\n'
                            'if [ "$2" = xmltree ]; then cat "$(basename "$4")"; else cat resources; fi\n')
            tool.chmod(0o755)
            with mock.patch.dict(os.environ, {"AAPT2": str(tool)}):
                return [p for p in check_manifest("app.apk", {"Lorb/test/Main;"}) if "more than once" in p]

    def test_single_attributes_pass(self):
        self.assertEqual([], self.problems())

    def test_a_second_attribute_in_the_manifest_fails(self):
        # Each pair is what Android reads and, after it, the same name without the android namespace.
        for first, second, tag in (("allowBackup(0x01010280)=true", "allowBackup=false", "application"),
                                   ("exported(0x01010010)=false", "exported=true", "activity"),
                                   ('name(0x01010003)="orb.test.Main" (Raw: "orb.test.Main")',
                                    'name="orb.test.Other" (Raw: "orb.test.Other")', "activity")):
            with self.subTest(second=second):
                indent = self.MANIFEST.split(f"A: {self.ANDROID}{first}")[0].rsplit("\n", 1)[1]
                manifest = self.MANIFEST.replace(f"{first}\n", f"{first}\n{indent}A: {second}\n")
                name = second.split("=")[0]
                self.assertEqual([f"<{tag}> in AndroidManifest.xml has the attribute {name} more than once"],
                                 self.problems(manifest=manifest))

    def test_a_second_attribute_in_a_file_the_manifest_names_fails(self):
        network = self.NETWORK.replace('A: src="system"', f'A: {self.ANDROID}src(0x01010119)="user" (Raw: "user")\n'
                                       '            A: src="system"')
        self.assertEqual(["<certificates> in res/xml/network_security_config.xml has the attribute src more than once"],
                         self.problems(network=network))

    def test_one_resource_id_under_two_names_fails(self):
        manifest = self.MANIFEST.replace("=true\n", f"=true\n        A: {self.ANDROID}other(0x01010280)=false\n")
        self.assertEqual(["<application> in AndroidManifest.xml has the attribute other more than once"],
                         self.problems(manifest=manifest))

    def test_the_same_name_on_two_elements_passes(self):
        root, first, second = Node("manifest"), Node("activity"), Node("activity")
        root.children += [first, second]
        first.attrs["name"], second.attrs["name"] = "a", "b"
        self.assertEqual([], check_repeated_attributes(root, "AndroidManifest.xml"))
        second.repeated.add("name")
        self.assertEqual(1, len(check_repeated_attributes(root, "AndroidManifest.xml")))

    def test_an_apk_linked_by_aapt2(self):
        """A real APK whose manifest allows backup, plain HTTP and an exported activity only by the unread name."""
        cases = (('android:allowBackup="true" android:usesCleartextTraffic="false"',
                  'android:exported="false"', []),
                 ('android:allowBackup="false" allowBackup="true" android:usesCleartextTraffic="true" '
                  'usesCleartextTraffic="false"', 'android:exported="true" exported="false"',
                  ["<activity> in AndroidManifest.xml has the attribute exported more than once",
                   "<application> in AndroidManifest.xml has the attribute allowBackup more than once",
                   "<application> in AndroidManifest.xml has the attribute usesCleartextTraffic more than once"]))
        with tempfile.TemporaryDirectory() as folder:
            for number, (application, activity, expected) in enumerate(cases):
                with self.subTest(application=application):
                    tree = link(self, folder, str(number),
                                '<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                                f'package="orb.test"><application {application}>'
                                f'<activity android:name=".Main" {activity} /></application></manifest>')
                    self.assertEqual(expected, sorted(check_repeated_attributes(tree, "AndroidManifest.xml")))


class WebViewManifestTest(unittest.TestCase):
    """The two WebView opt-outs, on aapt2's own output format with a stand-in for aapt2."""
    ANDROID = "http://schemas.android.com/apk/res/android:"
    METRICS = "android.webkit.WebView.MetricsOptOut"
    SAFE_BROWSING = "android.webkit.WebView.EnableSafeBrowsing"

    def entry(self, name, value, indent=8):
        pad = " " * indent
        return (f'{pad}E: meta-data (line=30)\n'
                f'{pad}  A: {self.ANDROID}name(0x01010003)="{name}" (Raw: "{name}")\n'
                f'{pad}  A: {self.ANDROID}value(0x01010024)={value}\n')

    def problems(self, *entries, elsewhere="", debuggable=None):
        manifest = (f"N: android=http://schemas.android.com/apk/res/android (line=2)\n"
                    f"  E: manifest (line=2)\n"
                    f'    A: package="orb.test" (Raw: "orb.test")\n'
                    f"      E: application (line=20)\n" +
                    (f"        A: {self.ANDROID}debuggable(0x0101000f)={debuggable}\n" if debuggable else "") +
                    "".join(entries) +
                    f"        E: activity (line=40)\n"
                    f'          A: {self.ANDROID}name(0x01010003)="orb.test.Main" (Raw: "orb.test.Main")\n'
                    f"          A: {self.ANDROID}exported(0x01010010)=false\n" + elsewhere)
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder, "aapt2")
            Path(folder, "xmltree").write_text(manifest)
            Path(folder, "resources").write_text("Binary APK\n")
            tool.write_text('#!/bin/sh\ncat "$(dirname "$0")/$2"\n')
            tool.chmod(0o755)
            with mock.patch.dict(os.environ, {"AAPT2": str(tool)}):
                return [p for p in check_manifest("app.apk", {"Lorb/test/Main;"})
                        if "android.webkit.WebView." in p or "debuggable" in p]

    def test_both_opt_outs_pass(self):
        self.assertEqual([], self.problems(self.entry(self.METRICS, "true"), self.entry(self.SAFE_BROWSING, "false")))

    def test_each_missing_opt_out_fails(self):
        self.assertEqual(2, len(self.problems()))
        missing_metrics = self.problems(self.entry(self.SAFE_BROWSING, "false"))
        self.assertEqual(1, len(missing_metrics))
        self.assertIn(self.METRICS, missing_metrics[0])
        missing_safe_browsing = self.problems(self.entry(self.METRICS, "true"))
        self.assertEqual(1, len(missing_safe_browsing))
        self.assertIn(self.SAFE_BROWSING, missing_safe_browsing[0])

    def test_each_reverted_opt_out_fails(self):
        self.assertEqual(1, len(self.problems(self.entry(self.METRICS, "false"), self.entry(self.SAFE_BROWSING, "false"))))
        self.assertEqual(1, len(self.problems(self.entry(self.METRICS, "true"), self.entry(self.SAFE_BROWSING, "true"))))

    def test_a_text_or_a_resource_is_not_a_boolean(self):
        for value in ('"true" (Raw: "true")', "@0x7f050001"):
            with self.subTest(value=value):
                self.assertEqual(1, len(self.problems(self.entry(self.METRICS, value),
                                                      self.entry(self.SAFE_BROWSING, "false"))))
        self.assertEqual(1, len(self.problems(self.entry(self.METRICS, "true"),
                                              self.entry(self.SAFE_BROWSING, '"false" (Raw: "false")'))))

    def test_an_entry_under_another_element_does_not_count(self):
        elsewhere = self.entry(self.METRICS, "true", indent=10) + self.entry(self.SAFE_BROWSING, "false", indent=10)
        self.assertEqual(2, len(self.problems(elsewhere=elsewhere)))

    def test_an_opt_out_given_twice_fails(self):
        self.assertEqual(1, len(self.problems(self.entry(self.METRICS, "true"), self.entry(self.METRICS, "false"),
                                              self.entry(self.SAFE_BROWSING, "false"))))

    def test_a_debuggable_app_fails(self):
        both = (self.entry(self.METRICS, "true"), self.entry(self.SAFE_BROWSING, "false"))
        message = "the app is debuggable: WebView then opens every page to a debugger"
        self.assertIn(message, self.problems(*both, debuggable="true"))
        self.assertIn(message, self.problems(*both, debuggable="@0x7f050001"))
        self.assertEqual([], self.problems(*both, debuggable="false"))
        self.assertEqual([], self.problems(*both))

    def test_the_check_reads_the_parsed_application(self):
        application = Node("application")
        self.assertEqual(2, len(check_webview_manifest(application)))


class WebViewDebuggingTest(unittest.TestCase):
    def dex(self, text: bytes) -> bytes:
        """A dex file with nothing but this one string."""
        header = struct.pack("<II", 1, 0x70) + struct.pack("<IIIIIIII", 0, 0x70, 0, 0, 0, 0, 0, 0)
        dex = (b"dex\n039\0".ljust(0x38, b"\0") + header).ljust(0x70, b"\0")
        dex = bytearray(dex + struct.pack("<I", 0x74) + bytes([len(text)]) + text + b"\0")
        struct.pack_into("<I", dex, 0x34, len(dex))  # the map, which lists nothing
        dex += struct.pack("<I", 0)
        struct.pack_into("<I", dex, 0x20, len(dex))  # the size of the file
        return bytes(dex)

    def result(self, text: bytes):
        with tempfile.TemporaryDirectory() as work:
            apk = Path(work, "app.apk")
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("classes.dex", self.dex(b"onPageFinished"))
                archive.writestr("classes2.dex", self.dex(text))
                for name in NOTICES:
                    archive.writestr(name, b"")
            with mock.patch("check_apk.check_manifest", return_value=[]), \
                    mock.patch("sys.argv", ["check_apk.py", str(apk)]), mock.patch("builtins.print") as out:
                return main(), str(out.call_args_list)

    def test_the_call_is_refused_by_its_name(self):
        self.assertTrue(check_webview_debugging(["onPageFinished", "setWebContentsDebuggingEnabled"]))
        self.assertTrue(check_webview_debugging(["WebView.setWebContentsDebuggingEnabled(true)"]))

    def test_other_webview_calls_pass(self):
        self.assertEqual([], check_webview_debugging(["onRenderProcessGone", "setSafeBrowsingEnabled",
                                                      "setJavaScriptEnabled", "evaluateJavascript"]))

    def test_an_apk_that_names_the_call_in_any_dex_fails(self):
        code, output = self.result(b"setWebContentsDebuggingEnabled")
        self.assertEqual(1, code)
        self.assertIn("WebView debugging can be switched on", output)

    def test_an_apk_without_the_call_passes(self):
        code, output = self.result(b"setJavaScriptEnabled")
        self.assertEqual(0, code)
        self.assertNotIn("WebView debugging", output)


class TelemetryHostsTest(unittest.TestCase):
    def test_every_telemetry_host_is_refused_wherever_it_stands(self):
        for value in ("https://events.cluster.repebble.com/v1/batch", "https://chunks.memfault.com/api/v0/chunks/",
                      "https://api-js.MIXPANEL.com", "nenya.repebble.com", "https://weather-api.repebble.com/api/v1",
                      "https://firebaseinstallations.googleapis.com/v1"):
            with self.subTest(value):
                self.assertTrue(check_hosts([value]))

    def test_the_hosts_orb_uses_pass(self):
        self.assertEqual([], check_hosts(["https://appstore-api.repebble.com/api",
                                          "https://api.github.com", "DROP TABLE `memfault_chunks`"]))

    def test_an_apk_with_such_a_host_fails(self):
        text = b"https://chunks.memfault.com"
        header = struct.pack("<II", 1, 0x70) + struct.pack("<IIIIIIII", 0, 0x70, 0, 0, 0, 0, 0, 0)
        dex = (b"dex\n039\0".ljust(0x38, b"\0") + header).ljust(0x70, b"\0")
        dex += struct.pack("<I", 0x74) + bytes([len(text)]) + text + b"\0"
        with tempfile.TemporaryDirectory() as work:
            apk = Path(work, "app.apk")
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("classes.dex", dex)
            with mock.patch("check_apk.check_manifest", return_value=[]), \
                    mock.patch("sys.argv", ["check_apk.py", str(apk)]), mock.patch("builtins.print") as out:
                self.assertEqual(1, main())
        self.assertIn("Memfault", str(out.call_args_list))


class NoNativeCodeOfOrbTest(unittest.TestCase):
    ANDROIDX = b"\x7fELF\0Java_androidx_sqlite_driver_bundled_BundledSQLiteDriverKt_nativeOpen\0"
    DECODER = b"\x7fELF\0speex_decode_int\0"

    def test_the_libraries_of_androidx_pass(self):
        for name in ("libsqliteJni.so", "libandroidx.graphics.path.so"):
            self.assertEqual([], check_native_library(f"lib/arm64-v8a/{name}", self.ANDROIDX))

    def test_any_other_library_fails(self):
        for name in ("liborb.so", "libsqliteJni2.so", "libspeex.so"):
            problems = check_native_library(f"lib/arm64-v8a/{name}", self.ANDROIDX)
            self.assertEqual(f"native library lib/arm64-v8a/{name}: not from AndroidX, and Orb builds no native code",
                             problems[0])

    def test_the_c_decoder_fails_under_every_name(self):
        for name in ("libspeex_codec.so", "libsqliteJni.so"):
            self.assertIn(f"native library lib/arm64-v8a/{name}: holds a Speex decoder in C",
                          check_native_library(f"lib/arm64-v8a/{name}", self.DECODER))

    def test_code_that_calls_the_c_decoder_fails(self):
        for value in ("speex_codec", "Lcoredevices/speex/SpeexNative;"):
            self.assertEqual([f"the code refers to the native voice decoder: {value}"], check_decoder_calls(["a", value]))
        self.assertEqual([], check_decoder_calls(["Lcoredevices/speex/SpeexWideband;", "The Speex decoder is closed"]))

    def whole_check(self, text, libraries):
        dex = (b"dex\n039\0".ljust(0x38, b"\0") + struct.pack("<II", 1, 0x70)).ljust(0x70, b"\0")
        dex += struct.pack("<I", 0x74) + bytes([len(text)]) + text.encode() + b"\0"
        with tempfile.TemporaryDirectory() as work:
            apk = Path(work, "app.apk")
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("classes.dex", dex)
                for name in (*NOTICES, *libraries):
                    archive.writestr(name, self.ANDROIDX)
            with mock.patch("check_apk.check_manifest", return_value=[]), \
                    mock.patch("check_apk.check_code", return_value=[]), \
                    mock.patch("accrescent_rules.check_apk", return_value=[]), \
                    mock.patch("sys.argv", ["check_apk.py", str(apk)]), mock.patch("builtins.print") as out:
                return main(), "\n".join(str(call.args[0]) for call in out.call_args_list)

    def test_the_whole_check_looks_at_every_library_and_at_the_code(self):
        both = ("lib/arm64-v8a/libsqliteJni.so", "lib/armeabi-v7a/libsqliteJni.so")
        self.assertEqual(0, self.whole_check("sqliteJni", both)[0])
        for abi in ("arm64-v8a", "armeabi-v7a"):
            code, output = self.whole_check("sqliteJni", (*both, f"lib/{abi}/liborb.so"))
            self.assertEqual(1, code)
            self.assertIn(f"native library lib/{abi}/liborb.so: not from AndroidX", output)
        code, output = self.whole_check("speex_codec", both)
        self.assertEqual(1, code)
        self.assertIn("the code refers to the native voice decoder", output)


class RemovedCompanionProtocolTest(unittest.TestCase):
    def test_removed_classes_and_references_fail(self):
        descriptor = "Lio/rebble/libpebblecommon/pebblekit/classic/PebbleKitClassic;"
        self.assertTrue(check_classes({descriptor}, {descriptor}))
        self.assertTrue(check_classes(set(), {descriptor}))

    def test_retained_companion_and_bluetooth_classes_pass(self):
        descriptors = {"Lio/rebble/libpebblecommon/pebblekit/two/PebbleKit2;",
                       "Lio/rebble/libpebblecommon/connection/bt/classic/transport/AndroidClassicScanner;"}
        self.assertEqual([], check_classes(descriptors, descriptors))

    def test_retired_authorities_and_intents_fail(self):
        for value in ("com.getpebble.android.provider.basalt",
                      "content://com.getpebble.android.provider.basalt/state",
                      "com.getpebble.action.app.START", "com.getpebble.action.app.STOP",
                      "com.getpebble.action.app.SEND", "com.getpebble.action.app.RECEIVE"):
            with self.subTest(value=value):
                self.assertTrue(check_removed_protocol([value]))

    def test_dynamic_intent_in_dex_is_rejected(self):
        action = b"com.getpebble.action.app.SEND"
        data = bytearray(0x74)
        data[:4] = b"dex\n"
        struct.pack_into("<II", data, 0x38, 1, 0x70)
        struct.pack_into("<I", data, 0x70, len(data))
        data += bytes([len(action)]) + action + b"\x00"
        self.assertTrue(check_removed_protocol(dex_strings(data)))

    def test_retained_protocol_and_old_app_package_pass(self):
        self.assertEqual([], check_removed_protocol([
            "com.orbcybersecurity.orb.pebblekit", "com.getpebble.android.basalt",
            "io.rebble.libpebblecommon.pebblekit.two.PebbleKitProvider"]))


class EveryPartIsCalledTest(unittest.TestCase):
    """What one part of the check finds must reach the result. The parts have tests of their own."""

    def result(self, broken=None, files=()):
        parts = ("check_apk.check_classes", "check_apk.check_code", "check_apk.check_manifest", "accrescent_rules.check_apk")
        with tempfile.TemporaryDirectory() as work, contextlib.ExitStack() as patches:
            apk = Path(work, "app.apk")
            with zipfile.ZipFile(apk, "w") as archive:
                for file in (*NOTICES, *files):
                    archive.writestr(file, b"")
            for part in parts:
                patches.enter_context(mock.patch(part, return_value=["found"] if part == broken else []))
            patches.enter_context(mock.patch("sys.argv", ["check_apk.py", str(apk)]))
            out = patches.enter_context(mock.patch("builtins.print"))
            return main(), [str(call.args[0]) for call in out.call_args_list], parts

    def test_the_whole_check_reports_what_each_part_finds(self):
        code, output, parts = self.result()
        self.assertEqual(0, code)
        self.assertNotIn("FAIL", output)
        for part in parts:
            with self.subTest(part):
                code, output, _ = self.result(part)
                self.assertEqual((1, ["FAIL", "  found"]), (code, output[-2:]))

    def test_the_whole_check_refuses_each_forbidden_library(self):
        for library, what in (("libcactus_engine.so", FORBIDDEN_LIBRARIES["libcactus_engine.so"]),
                              ("libhaversinesatellitelibrary.so", FORBIDDEN_LIBRARIES["libhaversinesatellitelibrary.so"]),
                              ("libppcommon.so", FORBIDDEN_LIBRARIES["libppcommon.so"]),
                              ("libcrashlytics-common.so", FORBIDDEN_LIBRARIES["libcrashlytics"])):
            with self.subTest(library):
                code, output, _ = self.result(files=[f"lib/arm64-v8a/{library}"])
                self.assertEqual(1, code)
                # Known libraries are named for what they are, and then as one more that is not expected.
                self.assertEqual(["FAIL", f"  native library lib/arm64-v8a/{library}: {what}"], output[-3:-1])

    def test_the_manifest_check_reports_what_each_rule_finds(self):
        root = Node("#document")
        root.children.append(Node("manifest"))
        root.children[0].children.append(Node("application"))
        rules = ("check_apk.check_repeated_attributes", "check_apk.check_exported_components", "check_apk.check_strict_manifest",
                 "check_apk.check_component_classes", "check_apk.check_memory_protections", "accrescent_rules.check_manifest",
                 "check_apk.check_webview_manifest", "check_apk.check_removed_protocol", "check_apk.check_weather_receiver",
                 "check_apk.check_sign_in_process")
        for broken in (None, *rules):
            with self.subTest(broken), contextlib.ExitStack() as patches:
                patches.enter_context(mock.patch("check_apk.aapt2", return_value="aapt2"))
                patches.enter_context(mock.patch("check_apk.xmltree", return_value=root))
                patches.enter_context(mock.patch("check_apk.resource_files", return_value={}))
                patches.enter_context(mock.patch("check_apk.subprocess.run", return_value=mock.Mock(stdout="")))
                for rule in rules:
                    patches.enter_context(mock.patch(rule, return_value=["found"] if rule == broken else []))
                self.assertEqual(broken is not None, "found" in check_manifest("app.apk", set()))


if __name__ == '__main__':
    unittest.main()
