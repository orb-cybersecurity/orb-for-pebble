"""The web server that the test watchapps talk to. HTTPS and WebSocket on this machine's loopback."""
import base64
import hashlib
import json
import ssl
import struct
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent


def make_certificates(folder, hosts):
    """A certificate authority for one run. Its key never leaves `folder`."""
    folder.mkdir(parents=True, exist_ok=True)

    def openssl(*args):
        subprocess.run(["openssl", *args], check=True, cwd=folder, capture_output=True)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "30",
            "-subj", "/CN=Orb emulator run", "-addext", "basicConstraints=critical,CA:TRUE")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.csr", "-subj", f"/CN={hosts[0]}")
    (folder / "names").write_text("subjectAltName=" + ",".join(f"DNS:{h}" for h in hosts))
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-out", "server.pem", "-days", "30", "-extfile", "names")
    name = subprocess.run(["openssl", "x509", "-subject_hash_old", "-noout", "-in", folder / "ca.pem"],
                          check=True, capture_output=True, text=True).stdout.strip()
    return name


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, code, body, kind="text/plain; charset=utf-8", **headers):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        self.server.seen(self.headers.get("Host"), "GET", url.path)
        if url.path == "/ws":
            return self.websocket()
        if url.path == "/hello":
            return self.answer(200, "hello", Set_Cookie="watchapp=1; Max-Age=9999; Secure")
        if url.path == "/cookies":
            return self.answer(200, self.headers.get("Cookie") or "none")
        if url.path == "/bytes":
            return self.answer(200, bytes(range(256)), "application/octet-stream")
        if url.path == "/redirect-other":
            return self.answer(302, "", Location="https://other.example.org/hello")
        if url.path == "/next":
            return self.answer(200, self.server.next_order(query.get("app")))
        page = HERE / "pages" / url.path.lstrip("/")
        if page.parent == HERE / "pages" and page.suffix == ".html" and page.is_file():
            return self.answer(200, page.read_text(), "text/html; charset=utf-8")
        self.answer(404, "nothing here")

    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8", "replace")
        if url.path == "/result":
            query = dict(urllib.parse.parse_qsl(url.query))
            self.server.add_result(query.get("app"), query.get("what"), json.loads(body))
            return self.answer(200, "ok")
        if url.path == "/echo":
            return self.answer(200, json.dumps({"method": "POST", "header": self.headers.get("X-Orb"), "body": body}))
        self.answer(404, "nothing here")

    def websocket(self):
        key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode()).digest()).decode())
        self.end_headers()
        self.close_connection = True
        while True:
            head = self.rfile.read(2)
            if len(head) < 2:
                return
            code, length = head[0] & 15, head[1] & 127
            if length == 126:
                length = struct.unpack(">H", self.rfile.read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self.rfile.read(8))[0]
            mask = self.rfile.read(4)
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(self.rfile.read(length)))
            reply = 10 if code == 9 else code
            size = bytes([len(data)]) if len(data) < 126 else b"\x7e" + struct.pack(">H", len(data))
            self.wfile.write(bytes([0x80 | reply]) + size + data)
            self.wfile.flush()
            if code == 8:
                return


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, folder, port):
        super().__init__(("127.0.0.1", port), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(folder / "server.pem", folder / "server.key")
        self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
        self.results, self.requests, self.orders = [], [], {}
        self.lock = threading.Lock()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, request, client_address):
        pass  # a client that went away

    def seen(self, host, method, path):
        with self.lock:
            self.requests.append((host, method, path))

    def add_result(self, app, what, body):
        with self.lock:
            self.results.append({"app": app, "what": what, **(body or {})})

    def order(self, app, word):
        with self.lock:
            self.orders.setdefault(app, []).append(word)

    def next_order(self, app):
        with self.lock:
            waiting = self.orders.get(app) or [""]
            return waiting.pop(0) if waiting[0] else ""

    def wait_for(self, app, what, seconds, after=0):
        """The result, or None. `after` is a position in `results`."""
        end = time.time() + seconds
        while time.time() < end:
            with self.lock:
                for result in self.results[after:]:
                    if result["app"] == app and result["what"] == what:
                        return result
            time.sleep(0.3)
        return None
