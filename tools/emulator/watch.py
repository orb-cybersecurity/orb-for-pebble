"""Runs PebbleOS in the QEMU that comes with the Pebble SDK, as the watch of the emulator run."""
import bz2
import os
import signal
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

# Protocol numbers of the emulated serial link, src/fw/drivers/qemu/qemu_serial.h in PebbleOS.
SPP, TAP, BLUETOOTH, BUTTON, MICROPHONE = 1, 2, 3, 8, 14
WATCH_VERSION, CAPABILITIES = 16, 142  # the endpoint, and where its answer has the watch's features
BLOB, BLOB_PIN, BLOB_APP, BLOB_NOTIFICATION, BLOB_WEATHER = 0xB1DB, 1, 2, 4, 5  # the endpoint for its databases
INSERT, DELETE, CLEAR = 1, 4, 5
PING = 2001
BUTTONS = {"back": 1, "up": 2, "select": 4, "down": 8}
MACHINES = {"emery": ("pebble-emery", "cortex-m33"), "gabbro": ("pebble-gabbro", "cortex-m33"),
            "flint": ("pebble-flint", "cortex-m4")}


def find_sdk():
    home = Path(os.environ.get("PEBBLE_SDK_HOME", Path.home() / ".local/share/pebble-sdk"))
    sdks = sorted((p for p in (home / "SDKs").glob("*") if (p / "sdk-core/pebble").is_dir()
                   and not p.is_symlink()), key=lambda p: [int(n) for n in p.name.split(".") if n.isdigit()])
    return sdks[-1] if sdks else None


class Watch:
    """One emulated watch. Its serial link listens on `port` of this machine's loopback only."""

    def __init__(self, sdk, folder, platform="emery", port=12390):
        self.sdk, self.folder, self.platform, self.port = Path(sdk), Path(folder), platform, port
        self.console_port, self.monitor_port = port + 1, port + 2
        self.process = None
        self.console = b""

    def start(self, seconds=90):
        for port in (self.port, self.console_port, self.monitor_port):
            # Another watch would answer there, with data of its own, and this one would end without a word.
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(("127.0.0.1", port))
        images = self.sdk / "sdk-core/pebble" / self.platform / "qemu"
        self.folder.mkdir(parents=True, exist_ok=True)
        flash = self.folder / "flash.bin"
        flash.write_bytes(bz2.decompress((images / "qemu_spi_flash.bin.bz2").read_bytes()))
        machine, cpu = MACHINES[self.platform]
        serial = "tcp:127.0.0.1:{},server=on,wait=off"
        command = [str(self.sdk / "toolchain/bin/qemu-pebble"), "-rtc", "base=localtime",
                   "-serial", "null", "-serial", serial.format(self.port),
                   "-serial", serial.format(self.console_port),
                   "-kernel", str(images / "qemu_micro_flash.bin"),
                   "-monitor", serial.format(self.monitor_port),
                   "-machine", machine, "-cpu", cpu, "-drive", f"if=mtd,format=raw,file={flash}",
                   "-display", "none"]
        if self.platform != "gabbro":
            command += ["-audio", "driver=none,id=audio0"]
        self.log = open(self.folder / "qemu.log", "wb")
        self.process = subprocess.Popen(command, stdout=self.log, stderr=self.log, stdin=subprocess.DEVNULL,
                                        start_new_session=True)
        end = time.time() + seconds
        while time.time() < end:
            if self.process.poll() is not None:
                raise RuntimeError("the watch did not start: " + (self.folder / "qemu.log").read_text()[-600:])
            try:
                self.serial = socket.create_connection(("127.0.0.1", self.console_port), 1)
                break
            except OSError:
                time.sleep(0.2)
        threading.Thread(target=self._read_console, daemon=True).start()
        while time.time() < end:
            # The firmware of the SDK says nothing on its console, so its screen has to tell.
            if self.screen_colours() > 1:
                time.sleep(2)
                return
            time.sleep(0.5)
        raise RuntimeError("the watch did not boot")

    def screen_colours(self):
        picture = self.folder / "screen.ppm"
        self.monitor(f"screendump {picture}")
        if not picture.exists():
            return 0
        data = picture.read_bytes().split(b"\n", 3)[-1]
        return len({data[i:i + 3] for i in range(0, len(data) - 2, 3)})

    def _read_console(self):
        with open(self.folder / "console.bin", "wb") as copy:
            while True:
                try:
                    data = self.serial.recv(4096)
                except OSError:
                    return
                if not data:
                    return
                copy.write(data)
                copy.flush()
                self.console += data

    def monitor(self, command):
        with socket.create_connection(("127.0.0.1", self.monitor_port), 5) as link:
            link.settimeout(3)
            out = b""
            try:
                while b"(qemu)" not in out:
                    out += link.recv(4096)
                link.sendall(command.encode() + b"\n")
                out = b""
                while b"(qemu)" not in out:
                    out += link.recv(4096)
            except socket.timeout:
                pass
            return out.decode(errors="replace")

    def screenshot(self, path):
        self.monitor(f"screendump {path}")

    def stop(self):
        if self.process and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGTERM)
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
        self.process = None


def frame(protocol, payload):
    return struct.pack(">HHH", 0xFEED, protocol, len(payload)) + payload + struct.pack(">H", 0xBEEF)


class Relay:
    """Stands between Orb and the watch. It keeps every message, and can add some of its own."""

    TO_WATCH, TO_PHONE = "to the watch", "to the phone"

    def __init__(self, port, watch_port):
        self.messages = []
        self.holding = None  # a function: True for a message to the watch that is kept back
        # The firmware in the SDK has no weather app and says so, and Orb then sends it no weather. The relay
        # says that there is one, and keeps the watch's weather database itself.
        self.weather = {}
        self._phone = None
        # One for each direction. With one for both, a full buffer to the watch would also stop the
        # reading from it, and neither would go on.
        self._locks = {True: threading.Lock(), False: threading.Lock()}
        self._watch = socket.create_connection(("127.0.0.1", watch_port), 10)
        self._watch.settimeout(None)
        self._listener = socket.create_server(("127.0.0.1", port))
        threading.Thread(target=self._from_watch, daemon=True).start()
        threading.Thread(target=self._from_phones, daemon=True).start()

    @property
    def connected(self):
        return self._phone is not None

    @staticmethod
    def _frames(link):
        data = b""
        while True:
            try:
                new = link.recv(65536)
            except OSError:
                return
            if not new:
                return
            data += new
            while len(data) >= 6:
                if data[:2] != b"\xfe\xed":
                    data = data[1:]
                    continue
                protocol, length = struct.unpack(">HH", data[2:6])
                if len(data) < length + 8:
                    break
                yield protocol, data[6:6 + length]
                data = data[length + 8:]

    @staticmethod
    def _split(data):
        """Whole Pebble Protocol messages, and what is left."""
        messages = []
        while len(data) >= 4:
            length, endpoint = struct.unpack(">HH", data[:4])
            if len(data) < length + 4:
                break
            messages.append((endpoint, data[4:4 + length]))
            data = data[4 + length:]
        return messages, data

    def _send(self, link, endpoint, payload):
        data = struct.pack(">HH", len(payload), endpoint) + payload
        with self._locks[link is self._watch]:
            for i in range(0, len(data), 2048):
                link.sendall(frame(SPP, data[i:i + 2048]))

    def _from_watch(self):
        rest = b""
        for protocol, payload in self._frames(self._watch):
            if protocol != SPP:
                continue
            messages, rest = self._split(rest + payload)
            for endpoint, body in messages:
                if endpoint == WATCH_VERSION and len(body) > CAPABILITIES + 8:
                    body = bytearray(body)
                    body[CAPABILITIES + 1] |= 1 << 3
                    body = bytes(body)
                self.messages.append((time.time(), self.TO_PHONE, endpoint, body))
                if self._phone:
                    try:
                        self._send(self._phone, endpoint, body)
                    except OSError:
                        pass

    def _from_phones(self):
        while True:
            try:
                phone, _ = self._listener.accept()
            except OSError:
                return
            self._phone = phone
            self._watch.sendall(frame(BLUETOOTH, b"\x01"))
            rest = b""
            for protocol, payload in self._frames(phone):
                if protocol != SPP:
                    continue
                messages, rest = self._split(rest + payload)
                for endpoint, body in messages:
                    self.messages.append((time.time(), self.TO_WATCH, endpoint, body))
                    if endpoint == BLOB and len(body) > 3 and body[3] == BLOB_WEATHER and body[0] in (INSERT, DELETE, CLEAR):
                        self._keep_weather(body)
                    elif not (self.holding and self.holding(endpoint, body)):
                        self._send(self._watch, endpoint, body)
            self._phone = None
            phone.close()
            try:
                self._watch.sendall(frame(BLUETOOTH, b"\x00"))
            except OSError:
                return  # closed

    def answers(self):
        """The firmware replies to a ping, and not to Orb: tells a watch that hangs from an app that does."""
        after = len(self.messages)
        self._send(self._watch, PING, bytes([0, 1, 2, 3, 4]))
        return self.wait_for(self.TO_PHONE, PING, seconds=10, after=after) is not None

    def _keep_weather(self, body):
        if body[0] == CLEAR:
            self.weather.clear()
        else:
            key, rest = body[5:5 + body[4]], body[5 + body[4]:]
            if body[0] == INSERT:
                self.weather[key] = rest[2:]
            else:
                self.weather.pop(key, None)
        self._send(self._phone, BLOB, body[1:3] + b"\x01")

    def to_phone(self, endpoint, payload):
        """A message as if the watch had sent it."""
        self._send(self._phone, endpoint, payload)

    def press(self, button, seconds=0.1):
        self._watch.sendall(frame(BUTTON, bytes([BUTTONS[button]])))
        time.sleep(seconds)
        self._watch.sendall(frame(BUTTON, b"\x00"))
        time.sleep(0.4)

    def raw(self, protocol, payload):
        """Something for the emulated hardware, such as sound for its microphone."""
        with self._locks[True]:
            self._watch.sendall(frame(protocol, payload))

    def wait_for(self, direction, endpoint, test=lambda body: True, seconds=20, after=0):
        end = time.time() + seconds
        while time.time() < end:
            for at, way, number, body in list(self.messages)[after:]:
                if way == direction and number == endpoint and test(body):
                    return body
            time.sleep(0.2)
        return None

    def close(self):
        for link in (self._listener, self._phone, self._watch):
            if link:
                try:
                    link.shutdown(socket.SHUT_RDWR)  # wakes the thread that waits on it
                except OSError:
                    pass
                link.close()

    # Voice. The watch sends Speex frames; the emulated one makes them from the sound for its microphone.

    VOICE, AUDIO = 11000, 10000

    def speak(self, pcm, seconds=20):
        """Plays 16 kHz mono sound to the microphone, once the watch listens."""
        for i in range(0, len(pcm), 640):
            self.raw(MICROPHONE, pcm[i:i + 640])
            time.sleep(0.02)

    def send_recorded_voice(self, frames, session=77):
        """A dictation with given Speex frames, as if this watch had recorded them. The answers of the
        phone are kept from the watch, which knows nothing of the session. Returns the result message."""
        start = len(self.messages)
        self.holding = lambda endpoint, body: endpoint in (self.VOICE, self.AUDIO)
        try:
            info = b"1.2rc1".ljust(20, b"\0") + struct.pack("<IHBH", 16000, 12800, 4, 320)
            self.to_phone(self.VOICE, struct.pack("<BIBHB", 1, 0, 1, session, 1) + struct.pack("<BH", 1, len(info)) + info)
            ready = self.wait_for(self.TO_WATCH, self.VOICE, seconds=10, after=start)
            if ready is None:
                return None
            for part in frames:
                self.to_phone(self.AUDIO, struct.pack("<BHB", 2, session, 1) + part)
                time.sleep(0.01)
            self.to_phone(self.AUDIO, struct.pack("<BH", 3, session))
            return self.wait_for(self.TO_WATCH, self.VOICE, lambda body: body[:1] == b"\x02", 25, start)
        finally:
            self.holding = None


def recorded_frames(path):
    """The frames in a file of the speex module's tests, each with its length byte, as the watch sends them."""
    data, frames = path.read_bytes(), []
    while data:
        frames.append(data[:1 + data[0]])
        data = data[1 + data[0]:]
    return frames
