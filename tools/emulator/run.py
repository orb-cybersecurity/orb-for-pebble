#!/usr/bin/env python3
"""Runs Orb on an Android emulator, with an emulated watch, and writes down what came of it.

Usage: python3 tools/emulator/run.py --new new.apk --link link.apk --old old.apk --out DIR [--serial emulator-5554]
       [--only watch,weather]

docs/emulator-run.md says how the APKs are made and what the run covers. It deletes Orb and its data
on the emulator again and again, so it refuses a serial that is not an emulator.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import android_tools  # noqa: E402
import server as test_server  # noqa: E402
import watch as watches  # noqa: E402
import watchapps  # noqa: E402
from device import PACKAGE, Device, NotShown  # noqa: E402
from watch import BLOB, BLOB_APP, BLOB_NOTIFICATION, BLOB_PIN, CLEAR, INSERT  # noqa: E402

DATA = f"/data/data/{PACKAGE}"
WEATHER_APPS = {"Breezy Weather": "org.breezyweather", "QuickWeather": "com.ominous.quickweather"}
RECOGNIZER = "orb.test.recognizer"
SPEEX = HERE.parent.parent / "overlay/orb/speex/test-data"

# Text that the run puts into Orb. None of it may be in Android's log or in Orb's own.
# The last two numbers are where the emulator says it is.
POSITION = ("13.40512", "52.52034")  # longitude and latitude
PRIVATE = re.compile(r"canary|Secondville|Elsewhere|(?<![\d:])47\.12|(?<![\d:])8\.65|text-of-the-weather-app|heard \d+ samples|"
                     r"(?<![\d:.])52\.520|(?<![\d:.])13\.405", re.I)
CRASH = re.compile(rf"FATAL EXCEPTION|ANR in {PACKAGE}|Fatal signal|am_crash.*{PACKAGE}|am_anr.*{PACKAGE}|"
                   r"UncaughtException|JNI DETECTED ERROR|StrictMode policy violation")

STEPS = []


def step(title):
    def add(function):
        STEPS.append((function.__name__, title, function))
        return function
    return add


class Run:
    def __init__(self, options):
        self.options = options
        self.out = Path(options.out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        adb = os.environ.get("ADB") or str(android_tools.SDK / "platform-tools/adb")
        self.device = Device(adb, options.serial)
        self.checks, self.title = [], ""
        self.key = android_tools.throwaway_key(self.out / "key")
        self.server = self.watch = self.relay = None
        self.apks = {name: self.signed(name) for name in ("new", "old", "link") if getattr(options, name)}
        self.watchapps = {}

    def signed(self, name):
        """All of them with one throwaway key, or Android would not update one with another."""
        return android_tools.sign(Path(getattr(self.options, name)), self.out / f"{name}-signed.apk", self.key)

    # results

    def check(self, name, ok, detail=""):
        detail = "" if detail in ("", None) else str(detail)
        self.checks.append({"step": self.title, "check": name, "ok": bool(ok), "detail": detail[:600]})
        print(f"  {'pass' if ok else 'FAIL'}  {name}{'  ' + detail[:200] if detail else ''}", flush=True)
        return ok

    def picture(self, name):
        folder = self.out / "pictures"
        folder.mkdir(exist_ok=True)
        self.device.screenshot(folder / f"{re.sub('[^a-z0-9]+', '-', name.lower()).strip('-')}.png")

    def run(self, only):
        for name, title, function in STEPS:
            if only and name not in only:
                continue
            self.title = title
            print(title, flush=True)
            self.device.shell("logcat -b all -c")
            try:
                function(self)
            except Exception as error:  # one step that fails must not hide the ones after it
                self.check("the step came to its end", False, f"{type(error).__name__}: {error}")
                (self.out / f"{name}-error.txt").write_text(traceback.format_exc())
                self.picture(f"error {name}")
            self.read_logs(name)

    def read_logs(self, name):
        folder = self.out / "logs"
        folder.mkdir(exist_ok=True)
        if self.relay:
            (folder / f"{name}-watch.txt").write_text("".join(
                f"{datetime.datetime.fromtimestamp(at):%H:%M:%S.%f} {way} {endpoint} {len(body)} {body[:60].hex()}\n"
                for at, way, endpoint, body in list(self.relay.messages)))
        log = self.device.adb("logcat", "-b", "all", "-d").decode(errors="replace")
        (folder / f"{name}.txt").write_text(log)
        crashes = [line for line in log.splitlines() if CRASH.search(line)]
        self.check("no crash, no hang", not crashes, " | ".join(crashes[:3]))
        uid = re.search(r"userId=(\d+)|appId=(\d+)", self.device.shell(f"dumpsys package {PACKAGE}"))
        own = ""
        if uid:
            own = self.device.adb("logcat", "-b", "all", "-d", f"--uid={uid.group(1) or uid.group(2)}").decode(errors="replace")
        files = self.device.adb("exec-out", f"cd {DATA}/cache/logs 2>/dev/null && cat *.log; for f in *.gz; do zcat $f; done 2>/dev/null").decode(errors="replace")
        (folder / f"{name}-orb.txt").write_text(files)
        # All of Android's log: other parts of it can name what Orb hands them, such as an address to open.
        told = [line for line in (log + files).splitlines() if PRIVATE.search(line) and "OrbHelper" not in line]
        read = len(own.splitlines()) > 5 and len(files.splitlines()) > 50
        self.check("nothing private in the log", read and not told, " | ".join(line[-200:] for line in told[:3])
                   or ("" if read else "the logs could not be read"))

    # Orb

    def fresh(self, apk):
        self.device.adb("uninstall", PACKAGE)
        self.device.install(self.apks[apk])

    def sql(self, database, statement):
        """While Orb is stopped, or for reading."""
        file = f"{DATA}/databases/{database}.db"
        out = self.device.adb("shell", f"sqlite3 {file}", data=statement.encode()).decode(errors="replace").strip()
        return [line.split("|") for line in out.splitlines()]

    def own_files(self):
        """What root wrote belongs to Orb again."""
        self.device.shell(f"chown -R $(stat -c %u:%g {DATA}) {DATA}/databases {DATA}/shared_prefs; restorecon -RF {DATA}")

    def preferences(self):
        text = self.device.pull_text(f"{DATA}/shared_prefs/{PACKAGE}_preferences.xml")
        import xml.etree.ElementTree as ET
        return {e.get("name"): e.text if e.tag == "string" else e.get("value") for e in ET.fromstring(text)}

    def setting(self, section):
        self.device.first_page("Settings")
        self.device.scroll_to("About", up=True)
        node = self.device.scroll_to(section)
        self.device.tap_at(*node.middle)
        time.sleep(1.2)

    def places(self):
        return [row[0] for row in self.sql("coreapp", "select name from WeatherLocationEntity order by orderIndex;")]

    def weather_text(self, *words, seconds=12):
        """Whether the weather settings say it."""
        end = time.time() + seconds
        while True:
            text = " ".join(self.device.texts())
            self.last_text = text
            if all(w in text for w in words):
                return True
            if time.time() > end:
                return False
            time.sleep(0.7)

    # the weather app

    def install_helpers(self):
        for package in (*WEATHER_APPS.values(), RECOGNIZER):
            apk = self.out / f"{package}.apk"
            if not apk.exists():
                android_tools.build_helper(package, self.out, self.key)
            if not self.device.shell(f"pm path {package}"):
                self.device.install(apk)

    def send_weather(self, package, form, data, named=True, times=1):
        data = data if isinstance(data, bytes) else json.dumps(data).encode()
        number = f"{time.time_ns():x}"
        self.device.adb("shell", f"run-as {package} sh -c 'mkdir -p files; cat > files/weather'", data=data)
        self.device.shell(f"am broadcast -n {package}/orb.test.SendWeather --es form {form} --ez named {str(named).lower()} "
                          f"--ei times {times} --es id {number}")
        for _ in range(20):
            if f"sent {number} as {package}" in self.device.shell("logcat -d -s OrbHelper:I"):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(f"{package} did not send its weather")
        time.sleep(1.5)

    def choose_weather_app(self, label):
        """In the open weather settings: the switch, or the line with the app that is chosen now."""
        switch = [n for n in self.device.nodes() if n.checkable][0]
        if switch.checked:
            self.device.tap("Weather app")
        else:
            self.device.tap_at(*switch.middle)
            time.sleep(1)
        self.device.tap(label)
        time.sleep(1)

    # the watch

    def start_watch(self):
        """The emulated watch, and the server that the test watchapps talk to."""
        sdk = watches.find_sdk()
        assert sdk, "no Pebble SDK: set PEBBLE_SDK_HOME"
        if not self.watchapps:
            for file in watchapps.main(self.out / "watchapps"):
                self.watchapps[file.stem] = file
        hosts = [watchapps.HOST, watchapps.OTHER_HOST, "api.openweathermap.org", "query.yahooapis.com"]
        if self.server is None:
            self.ca = test_server.make_certificates(self.out / "ca", hosts)
            self.server = test_server.Server(self.out / "ca", self.options.port + 5)
        self.device.use_test_server(self.out / "ca/ca.pem", self.ca, hosts, self.options.port + 5)
        self.stop_watch()
        self.watch = watches.Watch(sdk, self.out / "watch", port=self.options.port)
        self.watch.start()
        self.relay = watches.Relay(self.options.port + 10, self.options.port)

    def stop_watch(self):
        if self.relay:
            self.relay.close()
        if self.watch:
            self.watch.stop()
        self.relay = self.watch = None

    def connect_watch(self):
        """Orb takes some 30 s until it gives up on the sync of a watch that says it is new, wipes it and
        writes everything again. That ends a watchapp, so nothing is started before it is over."""
        relay, start = self.relay, len(self.relay.messages)
        self.device.shell(f"am broadcast -n {PACKAGE}/coredevices.coreapp.OrbTestWatchReceiver "
                          f"--es address 10.0.2.2:{self.options.port + 10}")
        relay.wait_for(relay.TO_WATCH, BLOB, lambda b: b[:1] == bytes([CLEAR]), 45, start)
        seen, quiet = -1, 0
        while quiet < 3:
            quiet = quiet + 1 if seen == len(relay.messages) else 0
            seen = len(relay.messages)
            time.sleep(1.5)

    def written(self, database, command=INSERT, after=0):
        """What Orb wrote into one of the watch's databases."""
        return [b for _, way, endpoint, b in self.relay.messages[after:]
                if way == self.relay.TO_WATCH and endpoint == BLOB and len(b) > 3 and b[0] == command and b[3] == database]

    def watch_picture(self, name):
        folder = self.out / "pictures"
        folder.mkdir(exist_ok=True)
        self.watch.screenshot(folder / f"watch-{name}.ppm")

    def ask(self, app, order, answer, seconds):
        """Gives a test watchapp an order. Returns its results up to the last one."""
        start = len(self.server.results)
        self.server.order(app, order)
        end = self.server.wait_for(app, answer, seconds, start)
        return end, [r for r in self.server.results[start:] if r["app"] == app and r["what"] not in ("ready", answer)]

    def take_results(self, results, expected=()):
        for result in results:
            self.check(result["what"], result["ok"], "" if result.get("detail") is None else json.dumps(result["detail"], ensure_ascii=False))
        missing = [name for name in expected if name not in [r["what"] for r in results]]
        if missing:
            self.check("all checks of the watchapp ran", False, ", ".join(missing))

    def start_watchapp(self, title, app):
        start = len(self.server.results)
        self.device.watchapp_page(title)
        if self.device.shown("Running On Watch"):
            return True
        self.device.tap("Start App")
        return self.server.wait_for(app, "ready", 25, start)

    def weather_on(self):
        """From Breezy Weather, whatever was before."""
        self.install_helpers()
        self.setting("Weather")
        if not [n for n in self.device.nodes() if n.checkable][0].checked:
            self.choose_weather_app("Breezy Weather")
        self.send_weather(WEATHER_APPS["Breezy Weather"], "json", place())
        return self.weather_text("1 place", "Sent by Breezy Weather.")


def place(name="Canaryville", now=None, **changes):
    """One place as Breezy Weather sends it."""
    now = int(now or time.time())
    morning = now - now % 86400 + 6 * 3600
    return {
        "timestamp": now, "location": name, "currentTemp": 283, "currentConditionCode": 500,
        "currentCondition": "text-of-the-weather-app", "currentHumidity": 71, "windSpeed": 18.4, "windDirection": 270,
        "uvIndex": 2.4, "todayMaxTemp": 286, "todayMinTemp": 278, "feelsLikeTemp": 281, "precipProbability": 40,
        "sunRise": morning, "sunSet": morning + 12 * 3600, "latitude": 47.123456, "longitude": 8.654321, "isCurrentLocation": 0,
        "forecasts": [{"conditionCode": 800, "maxTemp": 286 + d, "minTemp": 276 + d, "humidity": 50, "windSpeed": 10.0,
                       "windDirection": 90, "uvIndex": 3.5, "precipProbability": 5, "sunRise": morning + d * 86400,
                       "sunSet": morning + d * 86400 + 12 * 3600} for d in range(1, 8)],
        "hourly": [{"timestamp": now - now % 3600 + h * 3600, "temp": 280 + h % 5, "conditionCode": 804, "humidity": 50,
                    "windSpeed": 11.0, "windDirection": 180, "uvIndex": 1.5, "precipProbability": 12} for h in range(-12, 61)],
        **changes}


@step("First start on a fresh install")
def first(run):
    run.fresh("new")
    took = run.device.start()
    run.check("it starts", run.device.shown("Get Started", 20), f"{took} ms")
    run.device.onboard()
    run.check("the first start leads to Devices", run.device.shown("Add Watch", 5))
    run.picture("devices")
    run.device.stop()
    run.device.start()
    run.check("the second start asks nothing again", run.device.shown("Add Watch", 20))
    packages = run.device.shell(f"dumpsys package {PACKAGE}")
    run.check("it is the release code: not debuggable", "DEBUGGABLE" not in packages)
    run.check("weather receiver is disabled", "PhoneWeatherReceiver" not in packages.split("enabledComponents:")[-1]
              or "enabledComponents:" not in packages)


SECTIONS = ["About", "Get Help", "General", "Appearance", "Apps", "Plugins", "Calendar", "Chat", "Health",
            "Speech Recognition", "Weather", "Notifications", "Connectivity", "Music", "Diagnostics", "Debug"]


@step("Every main screen")
def screens(run):
    device = run.device
    device.start()
    pid = device.pid()
    for tab in ("Apps", "Devices", "Notifications", "Settings"):
        device.tab(tab)
        run.picture(f"tab {tab}")
        run.check(f"tab {tab}", len(device.texts()) > 5)
    device.tab("Apps")
    for kind in ("Faces", "Apps", "Plugins"):
        node = [n for n in device.nodes() if n.text == kind and n.box[1] < 500][-1]
        device.tap_at(*node.middle)
        time.sleep(1.5)
        run.picture(f"apps {kind}")
        run.check(f"Apps: {kind}", len(device.texts()) > 8)
    for section in SECTIONS:
        try:
            run.setting(section)
        except NotShown as error:
            run.check(f"Settings: {section}", False, error)
            continue
        texts, seen = [], None
        for _ in range(12):  # to the end of the screen
            now = device.texts()
            texts += [t for t in now if t not in texts]
            if now == seen:
                break
            seen = now
            device.shell("input swipe 540 1700 540 700 300")
            time.sleep(0.7)
        run.picture(f"settings {section}")
        run.check(f"Settings: {section}", len(texts) > 5 and device.pid() == pid, f"{len(texts)} texts")
    device.first_page("Settings")
    device.start()
    try:
        # With Orb in front: from the home screen, which stays upright, Android does not turn it.
        device.shell("cmd window user-rotation lock 1")
        time.sleep(3)
        for tab in ("Apps", "Devices", "Notifications", "Settings"):
            shown = [n for n in device.nodes() if n.package == PACKAGE and n.text == tab]
            if shown:
                device.tap_at(*max(shown, key=lambda n: n.box[1]).middle)
                time.sleep(1.5)
            width, height = device.orb_size()
            run.check(f"turned to landscape: {tab}", shown and width > height and len(device.texts()) > 5, f"{width}x{height}")
            run.picture(f"landscape {tab}")
    finally:
        device.shell("cmd window user-rotation lock 0")
    time.sleep(2)
    width, height = device.orb_size()
    run.check("and back", width < height, f"{width}x{height}")
    light = device.brightness()
    device.shell("cmd uimode night yes")
    time.sleep(2)
    dark = device.brightness()
    run.check("dark theme", device.texts() and dark < 90 < 160 < light, f"brightness {light}, then {dark} of 255")
    run.picture("dark")
    device.shell("cmd uimode night no")

    def line():
        device.first_page("Settings")
        box = device.scroll_to("Appearance", up=True).box
        return box[3] - box[1]
    normal = line()
    device.shell("settings put system font_scale 1.6")
    time.sleep(2)
    large = line()
    run.check("large text", large > normal * 1.2, f"a line of {normal} pixels, then {large}")
    run.picture("large text")
    device.shell("settings put system font_scale 1.0")
    time.sleep(1)
    run.check("one process all the time", device.pid() == pid)


@step("Weather from a phone app")
def weather(run):
    device, breezy, quick = run.device, WEATHER_APPS["Breezy Weather"], WEATHER_APPS["QuickWeather"]
    run.install_helpers()

    def places():
        return [row[0] for row in run.sql("coreapp", "select name from WeatherLocationEntity order by orderIndex;")]

    def restart():
        """Also fills the rate limit again, which is kept in memory."""
        device.stop()
        device.start()
        time.sleep(2)
        run.setting("Weather")
    restart()
    run.send_weather(breezy, "json", place())
    run.check("off: nothing is taken", places() == [] and run.weather_text("Off."))
    run.choose_weather_app("Breezy Weather")
    run.check("switched on by tapping", run.weather_text("No weather received yet"))
    run.check("the setting names the risks", run.weather_text("any app on this phone can send weather", "can use them up"), getattr(run, "last_text", ""))
    run.picture("weather on")
    run.send_weather(breezy, "json", place())
    run.check("plain broadcast", run.weather_text("1 place", "Sent by Breezy Weather."))
    run.picture("weather received")
    run.send_weather(breezy, "gzip", [place(), place("Secondville")])
    run.check("gzip broadcast", run.weather_text("2 places") and places() == ["Canaryville", "Secondville"], places())
    run.check("no coordinates in the list of places",
              run.sql("coreapp", "select count(*) from WeatherLocationEntity where latitude is not null or longitude is not null;") == [["0"]])
    run.send_weather(quick, "json", place("Elsewhere"))
    run.check("another app that names itself is refused", run.weather_text("did not come from the app you chose") and "Elsewhere" not in places())
    run.send_weather(quick, "json", place("Elsewhere"), named=False, times=20)
    run.check("another app without a name is refused", "Elsewhere" not in places())
    run.send_weather(breezy, "gzip", [place()])
    run.check("and that used nothing of the limit", run.weather_text("1 place", "Sent by Breezy Weather."))

    restart()
    pid = device.pid()
    bomb = subprocess.run(["gzip", "-9"], input=b"[" * (200 << 20), capture_output=True, check=True).stdout
    run.send_weather(breezy, "raw", bomb)
    run.check(f"gzip bomb, {len(bomb) >> 10} KiB for 200 MiB", run.weather_text("could not be read"))
    run.send_weather(breezy, "gzip", b"[" * 200_000)
    run.send_weather(breezy, "json", b"\xff\xfe not json")
    run.send_weather(breezy, "raw", os.urandom(5000))
    run.check("nonsense is refused", run.weather_text("could not be read") and places() == ["Canaryville"])
    run.send_weather(breezy, "json", place(currentTemp=9999))
    run.send_weather(breezy, "json", place(timestamp=int(time.time()) - 5 * 86400))
    run.check("impossible and old weather is refused", places() == ["Canaryville"] and device.pid() == pid)

    restart()
    run.choose_weather_app("Another app")
    run.send_weather(quick, "json", place("Elsewhere"))
    run.check("with Another app, any app is taken", run.weather_text("Sender not verified.") and places() == ["Elsewhere"], places())
    run.send_weather(quick, "json", place("Elsewhere"), times=20)
    run.send_weather(breezy, "json", place())
    run.check("with Another app, another app can use up the limit, as the setting says", places() == ["Elsewhere"], places())

    switch = [n for n in device.nodes() if n.checkable][0]
    device.tap_at(*switch.middle)
    run.check("switched off by tapping", run.weather_text("Off."))
    run.check("switching off removes the places", places() == [])
    run.check("and what the app sent", "phone_weather" not in device.shell(f"ls {DATA}/no_backup"))
    # Canary: the switch really closes the receiver, not only the setting.
    enabled = device.shell(f"dumpsys package {PACKAGE}").split("enabledComponents:")
    run.check("and closes the receiver", len(enabled) == 1 or "PhoneWeatherReceiver" not in enabled[1].split("Components:")[0])


@step("Backup and restore")
def backup(run):
    device = run.device
    device.start()
    if not run.watchapps:
        for file in watchapps.main(run.out / "watchapps"):
            run.watchapps[file.stem] = file
    device.install_watchapp(run.watchapps["neighbour"])
    run.check("weather is on before the backup", run.weather_on())

    def state():
        return {"locker": run.sql("libpebble3", "select id, title, version from LockerEntryEntity order by id;"),
                "permissions": run.sql("libpebble3", "select * from AppPermission order by 1, 2;"),
                "sources": run.sql("coreapp", "select count(*) from AppstoreSource;"),
                "files": device.shell(f"ls {DATA}/files/pbw"),
                "settings": run.preferences().get("libpebble.settings")}
    before = state()
    device.shell("bmgr enable true; bmgr transport com.android.localtransport/.LocalTransport")
    parameters = "settings put secure backup_local_transport_parameters"
    try:
        device.shell(f"{parameters} fake_encryption_flag=true")
        out = device.shell(f"bmgr backupnow {PACKAGE}")
        log = device.shell("logcat -d -s FullBackup_native LocalTransport PFTBT")
        run.check("a cloud backup without encryption copies nothing", "-1002" in log or "Success" not in out.split(PACKAGE)[-1], out[-200:])
        device.shell("logcat -c")
        device.shell(f"{parameters} fake_encryption_flag=true,is_device_transfer=true")
        device.start()
        out = device.shell(f"bmgr backupnow {PACKAGE}")
        run.check("a device transfer backs up", f"Package {PACKAGE} with result: Success" in out, out[-200:])
        measured = re.findall(rf"measured \[/data/(?:user/0|data)/{PACKAGE}/([^/\]]+)", device.shell("logcat -d -s FullBackup_native"))
        run.check("only databases, settings and watchapps are in it", set(measured) <= {"databases", "shared_prefs", "files"} and measured, sorted(set(measured)))
        device.shell(f"pm clear {PACKAGE}")
        run.check("everything is gone before the restore", not device.shell(f"ls {DATA}/databases 2>/dev/null"))
        token = re.search(r"^\s*([0-9a-f]+) :", device.shell("bmgr list sets"), re.M).group(1)
        out = device.shell(f"bmgr restore {token} {PACKAGE}", timeout=180)
        run.check("restore", "restoreFinished: 0" in out, out[-200:])
    finally:
        device.shell("settings delete secure backup_local_transport_parameters; bmgr enable false")
    device.start()
    run.check("it opens without the first start", device.shown("Weather is off on this phone", 30) or device.shown("Add Watch", 5))
    after = state()
    for what, value in before.items():
        run.check(f"restored: {what}", after[what] == value, "" if after[what] == value else f"{str(value)[:200]} | {str(after[what])[:200]}")
    card = device.shown("Weather is off on this phone", 5)
    run.picture("after restore")
    run.check("weather is off after the restore, and Orb says so", card)
    run.setting("Weather")
    run.check("and in the settings", run.weather_text("Weather is off on this phone."))


@step("Start without a network")
def offline(run):
    device = run.device
    run.fresh("new")
    device.shell("cmd connectivity airplane-mode enable")
    try:
        time.sleep(3)
        device.start()
        device.onboard()
        # Airplane mode takes Bluetooth away too.
        run.check("first start", device.shown("Enable bluetooth", 5))
        for tab in ("Apps", "Notifications", "Settings", "Devices"):
            device.tab(tab)
            time.sleep(1)
            run.check(f"tab {tab}", len(device.texts()) > 5)
            run.picture(f"offline {tab}")
        if run.watchapps:
            device.install_watchapp(run.watchapps["old"])
            run.check("a watchapp from a file", ["Orb Old App"] in run.sql("libpebble3", "select title from LockerEntryEntity;"))
        device.stop()
        device.start()
        run.check("second start", device.shown("Enable bluetooth", 20))
    finally:
        device.shell("cmd connectivity airplane-mode disable")
    time.sleep(8)
    device.tab("Apps")
    run.check("the network comes back", device.pid())


@step("The released version, with data")
def released(run):
    device = run.device
    run.start_watch()
    run.fresh("old")
    device.start()
    device.onboard()
    run.connect_watch()
    device.install_watchapp(run.watchapps["bridge"])
    run.check("its watchapp runs", run.server.wait_for("bridge", "ready", 30))
    end, _ = run.ask("bridge", "remember", "remembered", 20)
    run.check("the watchapp stores something", end)
    device.start()
    device.install_watchapp(run.watchapps["old"])
    run.setting("Weather")
    # 2.0.0 asked a service for the weather. Since 2.2.0.5-orb1 it comes from an app on the phone.
    run.service_weather = run.weather_text("Fetch weather for the current location")
    if run.service_weather:
        run.check("weather from a service is on", True)
    else:
        run.check("weather from a phone app is on", run.weather_on())
    device.tap("Automatic")
    device.tap("°C")
    pins = [n for n in device.nodes() if n.checkable][1]
    device.tap_at(*pins.middle)
    time.sleep(1)
    run.check("a setting is changed", not [n for n in device.nodes() if n.checkable][1].checked)
    device.stop()
    if not run.service_weather:
        run.own_files()
        run.check("its data is there", run.places() == ["Canaryville"], run.places())
        return
    # Places come from a search on a server, so these are written into its database instead.
    run.sql("coreapp", "insert into WeatherLocationEntity values('0a1b0002-0000-4000-8000-000000000001',1,'Canaryville',47.123456,8.654321,0,1);")
    run.sql("libpebble3", """insert or replace into WeatherAppEntryEntity (recordHashcode, deleted, sync, key, currentTemp,
        currentWeatherType, todayHighTemp, todayLowTemp, tomorrowWeatherType, tomorrowHighTemp, tomorrowLowTemp,
        lastUpdateTimeUtcSecs, isCurrentLocation, locationName, forecastShort, latitude, longitude) values
        (1, 0, 1, '0a1b0002-0000-4000-8000-000000000001', 10, 1, 13, 5, 1, 14, 6, strftime('%s','now'), 0, 'Canaryville', 'x', 47.123456, 8.654321);""")
    # The choice of a plugin as the provider needs a plugin that serves weather.
    file = f"{DATA}/shared_prefs/{PACKAGE}_preferences.xml"
    choice = '    <string name="preferred_source_plugins">{&quot;weather/location&quot;:&quot;0a1b0001-0000-4000-8000-000000000001&quot;}</string>\n</map>'
    device.adb("shell", f"cat > {file}", data=device.pull_text(file).replace("</map>", choice).encode())
    run.own_files()
    run.check("its data is there", len(run.sql("coreapp", "select * from WeatherLocationEntity;")) == 2)


def kept(run):
    return {"watchapps": run.sql("libpebble3", "select id, title, version, sideloaded from LockerEntryEntity where systemApp=0 order by id;"),
            "their permissions": run.sql("libpebble3", "select * from AppPermission order by 1, 2;"),
            "notification rules": run.sql("libpebble3", "select count(*) from NotificationAppItemEntity where deleted=0;"),
            "settings of the watch": run.sql("libpebble3", "select id, value from WatchPrefItemEntity where deleted=0 order by id;"),
            "stores": run.sql("coreapp", "select count(*) from AppstoreSource;"),
            "their files": run.device.shell(f"ls {DATA}/files/pbw | grep pbw$")}


@step("Update over the released version")
def update(run):
    device = run.device
    before, preferences = kept(run), run.preferences()
    device.install(run.apks["new"], "-r")
    device.start()
    if run.service_weather:
        card = device.shown("Your places were", 30)
        run.check("Orb says where weather comes from now", card, card and card.text[-120:])
        run.check("with the old places", card and "Canaryville" in card.text)
    else:
        device.wait("Add Watch", 30)
        run.check("no note about another source of weather", not device.shown("Your places were"))
    run.picture("after update")
    time.sleep(3)
    after = kept(run)
    for what, value in before.items():
        run.check(f"kept: {what}", value and after[what] == value, "" if after[what] == value else f"{str(value)[:250]} | {str(after[what])[:250]}")
    now = run.preferences()
    for name in ("coreapp.config", "libpebble.settings"):
        old, new = json.loads(preferences.get(name) or "{}"), json.loads(now.get(name) or "{}")
        lost = {k: v for k, v in old.items() if new.get(k) != v}
        run.check(f"kept: {name}", not lost, lost or f"{len(old)} values")
    if not run.service_weather:
        run.check("kept: the place of the weather app", run.places() == ["Canaryville"], run.places())
        run.setting("Weather")
        run.check("weather is still on", run.weather_text("1 place", "Sent by Breezy Weather."), run.last_text)
        run.check("kept: the temperature in °C", run.weather_text("°C"))
        run.check("weather works after the update", run.weather_on())
        return
    run.check("the old places are gone", run.sql("coreapp", "select * from WeatherLocationEntity;") == [])
    left = run.sql("libpebble3", "select count(*) from WeatherAppEntryEntity where deleted=0 or latitude is not null or longitude is not null;")
    run.check("and their coordinates", left == [["0"]], left)
    device.tap("Close")
    device.stop()
    device.start()
    device.wait("Add Watch", 20)
    run.check("the note is shown once", not device.shown("Your places were"))
    run.setting("Weather")
    run.check("weather is off", run.weather_text("Off."))
    run.check("kept: the temperature in °C", run.weather_text("°C"))
    run.check("weather works after the update", run.weather_on())


ORDINARY = re.findall(r"^  \['([^']+)'", (HERE / "fixtures/bridge.js").read_text().split("var ordinary")[1].split("\n];")[0], re.M)
HOSTILE = re.findall(r"^  \['([^']+)'", (HERE / "fixtures/bridge.js").read_text().split("var hostileChecks")[1].split("\n];")[0], re.M)


@step("Watch: connection, sync, watchapps and their scripts")
def watch(run):
    device = run.device
    device.install(run.apks["link"], "-r")
    device.shell(f"for p in ACCESS_FINE_LOCATION ACCESS_COARSE_LOCATION ACCESS_BACKGROUND_LOCATION RECORD_AUDIO; do pm grant {PACKAGE} android.permission.$p; done")
    device.adb("emu", "geo", "fix", *POSITION)
    run.start_watch()
    relay = run.relay
    device.start()
    run.check("weather is on", run.weather_on())
    run.connect_watch()
    device.tab("Devices")
    run.check("Orb shows the watch", device.shown("Connected", 10))
    run.picture("watch connected")
    apps = {str(uuid.UUID(bytes=bytes(b[5:21]))) for b in run.written(BLOB_APP)}
    run.check("Orb gives the watch the watchapps", {watchapps.APPS[a][0] for a in ("bridge", "old")} <= apps, len(apps))
    run.check("and the weather", [w for w in relay.weather.values() if b"Canaryville" in w], f"{len(relay.weather)} places")
    if not run.check("the watchapp from before the update starts", run.start_watchapp("Orb Bridge", "bridge")):
        return
    end, results = run.ask("bridge", "recall", "recalled", 20)
    run.check("and still has what it stored", end and end["ok"], end)
    end, results = run.ask("bridge", "ordinary", "ordinary ended", 240)
    run.take_results(results, ORDINARY)
    run.watch_picture("message")
    end, results = run.ask("bridge", "weather", "weather ended", 60)
    run.take_results(results, ["OpenWeatherMap 2.5"])
    run.check("the pin is on the watch", any(b"canary-pin" in b for b in run.written(BLOB_PIN)))

    def settings_page(app, title, visit):
        said = device.watchapp_settings()
        run.check(f"settings page of {title}, visit {visit}", said == f"Visit {visit}, cookie none, database none, set yes", said)
        start = len(run.server.results)
        device.tap("Save settings")
        back = run.server.wait_for(app, "settings page returned", 15, start)
        run.check("its answer reaches the script", back and json.loads(back["detail"]) == {"colour": "canary-blue", "visits": visit}, back)
        time.sleep(3)
    settings_page("bridge", "a watchapp", 1)
    run.picture("settings page returned")
    settings_page("bridge", "a watchapp", 2)

    start = len(run.server.results)
    device.start()
    asked = device.install_watchapp(run.watchapps["neighbour"])
    run.check("the install asks for the permissions", any(watchapps.HOST in t for t in asked), len(asked))
    run.server.wait_for("neighbour", "neighbour ended", 40, start)
    run.take_results([r for r in run.server.results[start:] if r["app"] == "neighbour" and r["what"] not in ("ready", "neighbour ended")],
                     ["own localStorage"])
    device.watchapp_page("Orb Neighbour")
    settings_page("neighbour", "another watchapp at the same address", 1)
    start = len(run.server.results)
    if run.server and "Orb Old App" in str(run.sql("libpebble3", "select title from LockerEntryEntity;")):
        run.device.watchapp_page("Orb Old App")
        run.device.tap("Start App")
        expected = ["request of an old watchapp", "localStorage of an old watchapp", "message of an old watchapp"]
        for what in expected:  # they come in any order
            run.server.wait_for("old", what, 25, start)
        run.take_results([r for r in run.server.results[start:] if r["app"] == "old"], expected)


@step("A hostile watchapp")
def hostile(run):
    device, relay = run.device, run.relay
    if not run.check("it starts", run.start_watchapp("Orb Bridge", "bridge")):
        return
    pid, start = device.pid(), len(relay.messages)
    end, results = run.ask("bridge", "hostile", "hostile ended", 1200)
    run.take_results(results, HOSTILE)
    run.check("Orb is the same process as before", device.pid() == pid and pid)
    notes, pins = len(run.written(BLOB_NOTIFICATION, after=start)), len(run.written(BLOB_PIN, after=start))
    run.check("the watch gets few of 2000 notifications", 0 < notes < 200, notes)
    run.check("and of 3000 pins a limited number", pins < 1100, pins)
    memory = re.search(r"TOTAL PSS:\s+(\d+)", device.shell(f"dumpsys meminfo {PACKAGE}"))
    run.check("memory after it", memory and int(memory.group(1)) < 700_000, memory and f"{int(memory.group(1)) >> 10} MiB")
    run.check("the watch is still connected", relay.connected)
    run.check("and answers", relay.answers())


@step("Voice")
def voice(run):
    device, relay = run.device, run.relay
    run.install_helpers()
    device.shell(f"pm grant {RECOGNIZER} android.permission.RECORD_AUDIO; "
                 f"settings put secure voice_recognition_service {RECOGNIZER}/orb.test.Recognizer")
    frames, pcm = watches.recorded_frames(SPEEX / "speex-frames.dat"), (SPEEX / "audio-result.pcm").read_bytes()

    def answer(body):
        return "none" if body is None else f"result {body[7]}, {len(body)} bytes"
    result = relay.send_recorded_voice(frames)
    run.check("recorded frames of a watch are transcribed", result and result[7] == 0, answer(result))
    heard = device.adb("exec-out", "run-as", RECOGNIZER, "cat", "files/heard.pcm")
    run.check("the sound is the one libspeex makes, bit for bit", heard == pcm, f"{len(heard)} of {len(pcm)} bytes")
    pid = device.pid()
    result = relay.send_recorded_voice([b"\xff" + bytes(20)] * 5, 78)
    run.check("a frame with a false length is refused", result and result[7] != 0, answer(result))
    result = relay.send_recorded_voice([bytes([30]) + os.urandom(30) for _ in range(300)], 79)
    run.check("noise for frames does no harm", device.pid() == pid, answer(result))

    if not run.start_watchapp("Orb Bridge", "bridge"):
        return run.check("the watchapp starts", False)
    start, results = len(relay.messages), len(run.server.results)
    run.server.order("bridge", "dictate")
    run.check("a watchapp starts a dictation", relay.wait_for(relay.TO_PHONE, relay.VOICE, seconds=15, after=start))
    tone = b"".join(struct.pack("<h", int(9000 * math.sin(i * 0.1 * (1 + (i // 3200) % 5)))) for i in range(48000))
    relay.speak(tone)
    said = run.server.wait_for("bridge", "dictation", 30, results)
    run.watch_picture("dictation")
    run.check("the emulated watch records, Orb decodes, the watchapp gets the text",
              said and said["ok"] and re.match(r"heard \d+ samples", said["detail"]["heard"]), "" if said else "no answer")


@step("Old weather")
def old_weather(run):
    device = run.device
    run.check("weather is on", run.weather_on())
    time.sleep(3)
    run.check("the watch has it", any(b"Canaryville" in w for w in run.relay.weather.values()), len(run.relay.weather))
    device.stop()
    begin = time.time()
    automatic = device.shell("settings get global auto_time")
    device.shell("settings put global auto_time 0; toybox date @%d" % (begin + 40 * 3600))
    try:
        device.start()
        run.connect_watch()
        time.sleep(5)
        run.check("after 40 hours it is taken off the watch", not any(b"Canaryville" in w for w in run.relay.weather.values()), len(run.relay.weather))
        run.setting("Weather")
        run.check("and the settings say that nothing came", run.weather_text("hours ago"), getattr(run, "last_text", ""))
        run.picture("old weather")
    finally:
        device.shell("toybox date @%d; settings put global auto_time %s" % (time.time(), automatic))
    device.stop()
    device.start()
    run.connect_watch()


@step("Weather off with a watch")
def weather_off(run):
    device = run.device
    run.check("weather is received again", run.weather_on())
    time.sleep(3)
    before = len(run.relay.weather)
    run.setting("Weather")
    switch = [n for n in device.nodes() if n.checkable][0]
    run.check("weather is on", switch.checked)
    device.tap_at(*switch.middle)
    run.check("switched off", run.weather_text("Off."))
    time.sleep(3)
    run.check("the weather is taken off the watch", before and not run.relay.weather, f"{before} places before")
    left = run.sql("libpebble3", "select count(*) from WeatherAppEntryEntity where latitude is not null or longitude is not null;")
    run.check("no coordinates are left on the phone", left == [["0"]], left)


def with_steps_before(only):
    """The steps that `only` needs too. Most go on with what an earlier one left on the phone and the watch."""
    names, only = [name for name, _, _ in STEPS], set(only)
    if only & {"screens", "weather", "backup"}:
        only.add("first")  # or they would run on whatever Orb a run before this one has left
    if only & set(names[names.index("update"):]):
        only.add("released")
    if only & set(names[names.index("watch"):]):
        only.add("update")
    if only & set(names[names.index("watch") + 1:]):
        only.add("watch")
    return only


def report(run, names):
    failed = [c for c in run.checks if not c["ok"]]
    (run.out / "result.json").write_text(json.dumps(run.checks, indent=1, ensure_ascii=False))
    device = run.device
    lines = [f"# Emulator run, {datetime.date.today()}", "",
             f"Android {device.shell('getprop ro.build.version.release')} (API {device.shell('getprop ro.build.version.sdk')}), "
             f"{names}. {len(run.checks) - len(failed)} of {len(run.checks)} checks passed.", "",
             *(f"- {name}.apk: SHA-256 {hashlib.sha256(Path(getattr(run.options, name)).read_bytes()).hexdigest()}" for name in run.apks), ""]
    title = None
    for c in run.checks:
        if c["step"] != title:
            title = c["step"]
            lines += ["" if title else "", f"## {title}", ""]
        lines.append(f"- {'pass' if c['ok'] else '**FAIL**'}: {c['check']}{' (' + c['detail'][:160].replace(chr(10), ' ') + ')' if c['detail'] else ''}")
    (run.out / "result.md").write_text("\n".join(lines) + "\n")
    print(f"{len(failed)} of {len(run.checks)} checks failed. {run.out}/result.md")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--new", help="the release build, unsigned")
    parser.add_argument("--link", help="the same with watch_link.py")
    parser.add_argument("--old", help="the last released version with watch_link.py")
    parser.add_argument("--out", required=True)
    parser.add_argument("--serial", default="emulator-5554")
    parser.add_argument("--port", type=int, default=12390, help="the first of 11 free ports on this machine")
    parser.add_argument("--only", default="", help="steps: " + ",".join(name for name, _, _ in STEPS))
    options = parser.parse_args()
    if not re.fullmatch(r"emulator-\d+", options.serial):
        sys.exit("this deletes Orb with its data, so it runs only on an emulator")
    names = [name for name, _, _ in STEPS]
    only = {name for name in options.only.split(",") if name}
    if only - set(names):
        parser.error(f"no such step: {', '.join(sorted(only - set(names)))}")
    only = with_steps_before(only)
    run = Run(options)
    run.device.root()
    if run.device.shell("getprop ro.boot.qemu") != "1" or run.device.shell("id -u") != "0":
        sys.exit("an emulator that allows adb root is needed: an AOSP or Google APIs image")
    run.device.shell("settings put global window_animation_scale 0; settings put global transition_animation_scale 0; "
                     "settings put global animator_duration_scale 0; logcat -G 16M; svc power stayon true; wm dismiss-keyguard")
    try:
        run.run(only)
    finally:
        run.stop_watch()
    sys.exit(report(run, run.device.shell(f"dumpsys package {PACKAGE} | grep -m1 versionName").strip()))


if __name__ == "__main__":
    main()
