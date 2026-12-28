"""Drives one Android emulator through adb. Used by run.py."""
import re
import subprocess
import time
import xml.etree.ElementTree as ET

PACKAGE = "com.orbcybersecurity.orb"
ACTIVITY = f"{PACKAGE}/coredevices.coreapp.MainActivity"


class NotShown(AssertionError):
    pass


class Node:
    def __init__(self, element):
        self.text = element.get("text") or element.get("content-desc") or ""
        self.checkable = element.get("checkable") == "true"
        self.checked = element.get("checked") == "true"
        self.enabled = element.get("enabled") == "true"
        self.package = element.get("package") or ""
        self.kind = element.get("class") or ""
        self.box = [int(n) for n in re.findall(r"-?\d+", element.get("bounds") or "0 0 0 0")]

    @property
    def middle(self):
        return (self.box[0] + self.box[2]) // 2, (self.box[1] + self.box[3]) // 2

    def __repr__(self):
        return f"{self.text!r}{self.box}{'' if not self.checkable else ' on' if self.checked else ' off'}"


class Device:
    def __init__(self, adb, serial):
        self.adb_path, self.serial = adb, serial

    # adb

    def adb(self, *args, timeout=120, data=None, check=False):
        done = subprocess.run([self.adb_path, "-s", self.serial, *args], input=data,
                              capture_output=True, timeout=timeout)
        if check and done.returncode:
            raise RuntimeError(f"adb {args[0]}: {done.stderr.decode(errors='replace')[-500:]}")
        return done.stdout

    def shell(self, command, timeout=120):
        return self.adb("shell", command, timeout=timeout).decode(errors="replace").strip()

    def pull_text(self, path):
        return self.adb("exec-out", "cat", path).decode(errors="replace")

    # screen

    def nodes(self):
        for _ in range(6):
            self.shell("rm -f /data/local/tmp/u.xml; uiautomator dump /data/local/tmp/u.xml")
            try:
                return [Node(e) for e in ET.fromstring(self.pull_text("/data/local/tmp/u.xml")).iter("node")]
            except ET.ParseError:
                time.sleep(1)
        return []

    def texts(self):
        return [n.text for n in self.nodes() if n.text]

    @staticmethod
    def match(nodes, text):
        exact = [n for n in nodes if n.text == text]
        return exact or [n for n in nodes if text.lower() in n.text.lower()]

    def wait(self, text, seconds=15):
        end = time.time() + seconds
        while True:
            nodes = self.nodes()
            found = self.match(nodes, text)
            if found:
                return found[0]
            if time.time() > end:
                raise NotShown(f"{text!r} is not on the screen: {[n.text for n in nodes if n.text][:40]}")
            time.sleep(0.7)

    def shown(self, text, seconds=0):
        try:
            return self.wait(text, seconds)
        except NotShown:
            return None

    def tap_at(self, x, y):
        self.shell(f"input tap {x} {y}")

    def tap(self, text, seconds=15, index=0):
        self.wait(text, seconds)
        found = self.match(self.nodes(), text)
        node = found[min(index, len(found) - 1)] if found else self.wait(text, 2)
        self.tap_at(*node.middle)
        time.sleep(1)
        return node

    def scroll_to(self, text, tries=12, up=False):
        last = None
        for _ in range(tries):
            nodes = self.nodes()
            found = [n for n in self.match(nodes, text) if n.box[3] - n.box[1] > 4 and n.box[1] < 2150]
            if found:
                return found[0]
            now = [(n.text, n.box) for n in nodes]
            if now == last:
                break
            last = now
            a, b = (700, 1700) if up else (1700, 700)
            self.shell(f"input swipe 540 {a} 540 {b} 400")
            time.sleep(0.8)
        raise NotShown(f"{text!r} was not found by scrolling")

    def back(self, times=1):
        for _ in range(times):
            self.shell("input keyevent BACK")
            time.sleep(1)

    def screenshot(self, path):
        with open(path, "wb") as file:
            file.write(self.adb("exec-out", "screencap", "-p"))

    def orb_size(self):
        """Width and height of what Orb shows, or 0 and 0."""
        boxes = [n.box for n in self.nodes() if n.package == PACKAGE]
        return (max(b[2] for b in boxes), max(b[3] for b in boxes)) if boxes else (0, 0)

    def brightness(self):
        """Of the screen on average, 0 is black and 255 white."""
        sample = self.adb("exec-out", "screencap")[16:]  # after its header, 4 bytes a pixel
        sample = [b for i in range(0, len(sample) - 3, 4 * 997) for b in sample[i:i + 3]]
        return sum(sample) // max(len(sample), 1)

    # the app

    def install(self, apk, *flags):
        out = self.adb("install", *flags, str(apk), timeout=300).decode(errors="replace")
        if "Success" not in out:
            raise RuntimeError(f"install of {apk}: {out[-400:]}")

    def pid(self):
        return self.shell(f"pidof {PACKAGE}")

    def start(self):
        out = self.shell(f"am start -W -n {ACTIVITY}")
        assert "Status: ok" in out, out
        return int(re.search(r"TotalTime: (\d+)", out).group(1)) if "TotalTime" in out else 0

    def stop(self):
        self.shell(f"am force-stop {PACKAGE}")

    # what only an emulator with root allows

    def root(self):
        self.adb("root")
        time.sleep(2)
        self.adb("wait-for-device", timeout=60)

    def use_test_server(self, ca, ca_hash, hosts, port):
        """Leads the names in `hosts` to the test server on this machine, with a certificate that Android
        trusts like any other. Orb itself is not changed for it. Gone after a restart of the emulator."""
        lines = ["127.0.0.1 localhost", "::1 ip6-localhost", *(f"10.0.2.2 {h}" for h in hosts)]
        self.adb("shell", "cat > /data/local/tmp/hosts", data=("\n".join(lines) + "\n").encode())
        self.adb("push", str(ca), f"/data/local/tmp/{ca_hash}.0", check=True)
        self.adb("shell", "sh", data=f"""
iptables -t nat -N ORB_TEST 2>/dev/null || iptables -t nat -F ORB_TEST
iptables -t nat -C OUTPUT -j ORB_TEST 2>/dev/null || iptables -t nat -A OUTPUT -j ORB_TEST
iptables -t nat -A ORB_TEST -d 10.0.2.2 -p tcp --dport 443 -j DNAT --to 10.0.2.2:{port}
S=/system/etc/security/cacerts; T=/data/local/tmp/cacerts
if ! grep -q " $S tmpfs" /proc/mounts; then
  rm -rf $T; mkdir -p $T; cp /apex/com.android.conscrypt/cacerts/* $T/
  mount -t tmpfs tmpfs $S; cp $T/* $S/
fi
cp /data/local/tmp/{ca_hash}.0 $S/
chown root:root $S/* /data/local/tmp/hosts; chmod 644 $S/* /data/local/tmp/hosts
chcon u:object_r:system_file:s0 $S/* /data/local/tmp/hosts
umount /system/etc/hosts 2>/dev/null; mount --bind /data/local/tmp/hosts /system/etc/hosts
for p in 1 $(pidof zygote64) $(pidof zygote) $(pidof netd); do
  # Once only: these places share their mounts, so one more of them doubles the number each time.
  grep -q " /apex/com.android.conscrypt/cacerts tmpfs" /proc/$p/mounts ||
    nsenter --mount=/proc/$p/ns/mnt -- mount --bind $S /apex/com.android.conscrypt/cacerts
done
""".encode(), timeout=60)
        found = self.shell(f"ls /apex/com.android.conscrypt/cacerts/{ca_hash}.0; grep -c 10.0.2.2 /system/etc/hosts")
        assert ca_hash in found and found.endswith(str(len(hosts))), found
        assert int(self.shell("grep -c cacerts /proc/mounts")) < 20, "the certificates are mounted too often"

    def open_file(self, path):
        """Opens a watchapp the way a file manager does."""
        name = path.name
        self.adb("push", str(path), f"/sdcard/Download/{name}", check=True)
        self.shell(f"content call --uri content://media/ --method scan_file --arg /sdcard/Download/{name}")
        rows = self.shell("content query --uri content://media/external/file --projection _id:_display_name")
        ids = re.findall(rf"_id=(\d+), _display_name={re.escape(name)}\b", rows)
        assert ids, f"{name} is not in Android's list of files"
        # As the shell's own user: root has no files of its own that it could share.
        self.shell(f"su shell am start -a android.intent.action.VIEW -d content://media/external/file/{ids[-1]} "
                   f"-t application/octet-stream --grant-read-uri-permission {PACKAGE}")
        time.sleep(3)

    def install_watchapp(self, path, allow=True):
        """Opens the file, agrees to the install and answers the permission sheet. Returns what the sheet listed."""
        self.open_file(path)
        self.tap("Install")
        time.sleep(2)
        asked = []
        if any(re.fullmatch(r"Install .*\?", t) for t in self.texts()):
            asked = [n.text for n in self.nodes() if n.text]
            if allow and "Allow all" in asked:
                self.tap("Allow all")
            self.tap("Install")
        time.sleep(1)
        return asked

    def tab(self, name):
        """One of the tabs at the bottom, whatever screen is open."""
        for _ in range(6):
            tabs = [n for n in self.nodes() if n.text == name and n.box[1] > 2100]
            if tabs:
                self.tap_at(*tabs[0].middle)
                time.sleep(1.5)
                return
            self.back()
            if not self.shell("dumpsys activity activities | grep -m1 topResumedActivity").count(PACKAGE):
                self.start()
        raise NotShown(f"the tab {name}")

    def first_page(self, name):
        """The first page of a tab."""
        self.tab(name)
        for _ in range(4):
            if "Back" not in self.texts():
                return
            self.tap("Back")

    def watchapp_page(self, title):
        self.first_page("Apps")
        kinds = [n for n in self.nodes() if n.text == "Apps" and 280 < n.box[1] < 500]
        self.tap_at(*kinds[-1].middle)
        time.sleep(1)
        self.tap(title)
        self.wait("Permissions")

    def watchapp_settings(self):
        """On the page of a watchapp that runs. Returns what the test settings page says about itself."""
        gear = [n for n in self.nodes() if n.text == "Settings" and n.box[1] < 2100]
        self.tap_at(*gear[0].middle)
        return self.wait("Visit ", 20).text

    def onboard(self, seconds=60):
        """Taps through the first start: Orb's own page, then what Android asks."""
        end = time.time() + seconds
        while time.time() < end:
            nodes = self.nodes()
            texts = [n.text for n in nodes]
            if any(t == "Devices" and n.box[1] > 2100 for t, n in zip(texts, nodes)):
                return
            for word in ("Get Started", "While using the app", "Allow", "OK", "Connect a Pebble!", "Finished"):
                found = [n for n in nodes if n.text.lower() == word.lower()]
                if found:
                    self.tap_at(*found[0].middle)
                    break
            else:
                # Android's own settings page for the position in the background.
                always = self.match(nodes, "Allow all the time")
                if always:
                    self.tap_at(*always[0].middle)
                    time.sleep(1)
                    self.back()
            time.sleep(1.5)
        raise NotShown(f"the first start did not end: {self.texts()[:20]}")
