#!/usr/bin/env python3
"""Execute the shipped WebView shims with an in-memory native transport; no sockets are used."""
import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "mobileapp"
JS = APP / "libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js"


def script(path):
    return re.search(r'"""(.*?)"""', path.read_text(), re.S)[1].replace("${'$'}", "$")


XHR_HOST = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
let next = 0, permitted = true, calls = [], aborts = 0, pending = new Map();
const browserFetch = globalThis.fetch;
let localFetches = 0;
globalThis.fetch = request => {
  assert.match(request.url, /^(data|blob):/i, 'native fetch escaped');
  localFetches++;
  return browserFetch(request);
};
globalThis._XMLHTTPRequestManager = {
  getXHRInstanceID() { const id = ++next; pending.set(id, { headers: {} }); return id; },
  open(id, method, url) { Object.assign(pending.get(id), { method, url }); },
  setRequestHeader(id, name, value) { pending.get(id).headers[name.toLowerCase()] = value; },
  abort(id) {
    aborts++;
    const xhr = XMLHttpRequest._instances.get(id);
    if (xhr) { xhr.readyState = 4; xhr._dispatchEvent('abort', {}); }
    pending.delete(id);
  },
  send(id, type, data, binary) {
    const call = pending.get(id);
    call.body = data === null ? null : binary ? Buffer.from(data, 'base64') : data;
    calls.push(call);
    queueMicrotask(() => {
      const xhr = XMLHttpRequest._instances.get(id);
      if (!xhr) return;
      if (!permitted) {
        xhr._notAllowed = true; xhr.readyState = 4; xhr._dispatchEvent('error', {}); return;
      }
      const status = call.url.includes('/missing') ? 404 : call.method === 'HEAD' ? 204 : 200;
      xhr._onResponseComplete({ 'content-type': 'application/json', 'x-result': 'checked' },
        status, 'OK', Buffer.from('{"city":"Tromsø"}').toString('base64'));
      xhr.readyState = 4;
      xhr._dispatchEvent('load', {}); xhr._dispatchEvent('loadend', {});
    });
  },
};
"""


# A WebView with one storage for each origin that outlives the visits, as if the profiles weren't there.
STORAGE_HOST = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
class Storage {
  constructor() { Object.defineProperty(this, 'map', { value: new Map() }); }
  get length() { return this.map.size; }
  key(i) { return [...this.map.keys()][i] ?? null; }
  getItem(k) { return this.map.has(k) ? this.map.get(k) : null; }
  setItem(k, v) { this.map.set(String(k), String(v)); }
  removeItem(k) { this.map.delete(k); }
  clear() { this.map.clear(); }
}
const disks = new Map();
function disk(origin) {
  if (!disks.has(origin)) disks.set(origin, new Storage());
  return disks.get(origin);
}
// `native` is the browser's own storage, which a page can always get hold of. `early` is the page's
// own script when it comes a second time from evaluateJavascript, which can win against the others.
function load(app, visit, origin, framed, early) {
  const writes = [];
  const page = { location: { origin }, localStorage: disk(origin), native: disk(origin),
    _OrbConfigStorage: { postMessage: m => writes.push(JSON.parse(m)) } };
  page.window = page; page.top = framed ? {} : page;
  vm.createContext(page);
  for (const text of early ? [scripts[app][1], ...scripts[app]] : scripts[app]) vm.runInContext(text.replaceAll('<this visit>', JSON.stringify(visit)), page);
  return { page, writes, run: code => vm.runInContext(code, page) };
}
"""


class WebNetworkTests(unittest.TestCase):
    def node(self, source):
        result = subprocess.run(["node", "-"], input=source, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def fetch(self, test):
        xhr = script(JS / "XmlHttpRequestJs.kt")
        fetch = script(APP / "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/PkjsFetchJs.kt")
        self.node(XHR_HOST + "\nvm.runInThisContext(" + json.dumps("{" + xhr + "}") + ");\n" +
                  "vm.runInThisContext(" + json.dumps(fetch) + ");\n" +
                  "(async () => {\n" + test + "\n})().catch(e => { console.error(e); process.exitCode = 1; });")

    def test_allowed_fetch_uses_xhr_without_cors_and_preserves_request_response_and_bytes(self):
        self.fetch(r"""
const request = new Request('https://api.example/weather', {
  method: 'POST', headers: { 'content-type': 'application/json', authorization: 'Bearer test' },
  body: JSON.stringify({ city: 'Tromsø' }),
});
const response = await fetch(request);
assert.equal(calls.length, 1);
assert.equal(calls[0].method, 'POST');
assert.equal(calls[0].url, request.url);
assert.equal(calls[0].headers.authorization, 'Bearer test');
assert.deepEqual(JSON.parse(calls[0].body.toString('utf8')), { city: 'Tromsø' });
assert.equal(response.headers.get('x-result'), 'checked');
assert.equal(response.url, request.url);
assert.equal(response.ok, true);
assert.deepEqual(await response.clone().json(), { city: 'Tromsø' });
assert.equal(new TextDecoder().decode(await response.arrayBuffer()), '{"city":"Tromsø"}');
const bytes = new Uint8Array([0, 128, 255]);
await fetch('https://api.example/binary', { method: 'POST', body: bytes });
assert.deepEqual([...calls[1].body], [...bytes]);
const missing = await fetch('https://api.example/missing');
assert.equal(missing.status, 404); assert.equal(missing.ok, false);
const head = await fetch('https://api.example/head', { method: 'HEAD' });
assert.equal(await head.text(), '');
""")

    def test_local_fetch_uses_browser_bytes_without_native_network_transport(self):
        self.fetch(r"""
assert.equal(await (await fetch('DATA:text/plain,hello%20world')).text(), 'hello world');
const bytes = new Uint8Array([0, 128, 255]);
const url = URL.createObjectURL(new Blob([bytes]));
assert.deepEqual([...new Uint8Array(await (await fetch(url)).arrayBuffer())], [...bytes]);
URL.revokeObjectURL(url);
assert.equal(localFetches, 2);
assert.equal(calls.length, 0);
await fetch('https://api.example/data');
assert.equal(localFetches, 2);
assert.equal(calls.length, 1);
""")

    def test_revocation_rejects_fetch_and_xhr_uses_the_same_transport(self):
        self.fetch(r"""
await fetch('https://api.example/allowed');
permitted = false;
await assert.rejects(fetch('https://api.example/revoked'), TypeError);
const xhr = new XMLHttpRequest();
xhr.open('GET', 'https://api.example/revoked');
const refused = new Promise(resolve => { xhr.onerror = resolve; });
xhr.send(null); await refused;
assert.equal(xhr._notAllowed, true);
assert.equal(calls.length, 3);
""")

    def test_abort_and_unsupported_redirect_modes_never_fall_back_to_native_fetch(self):
        self.fetch(r"""
const controller = new AbortController(); controller.abort();
await assert.rejects(fetch('https://api.example/data', { signal: controller.signal }), { name: 'AbortError' });
assert.equal(calls.length, 0); assert.equal(aborts, 1);
await assert.rejects(fetch('https://api.example/data', { redirect: 'manual' }), TypeError);
await assert.rejects(fetch('https://api.example/data', { redirect: 'error' }), TypeError);
assert.equal(calls.length, 0);
""")

    def test_config_socket_adapter_uses_message_bridge_and_preserves_relative_urls_and_events(self):
        adapter = script(JS / "ConfigPageWebSocketJs.kt") + script(JS / "WebSocketJs.kt")
        self.node(r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const commands = [];
globalThis.location = { href: 'https://config.example/settings' };
globalThis.__pebbleConfig = { socket(command) {
  commands.push(command); return Promise.resolve(null);
} };
""" + "vm.runInThisContext(" + json.dumps(adapter) + ");\n" + r"""
const ws = new WebSocket('/socket', ['chat']);
assert.equal(commands.length, 1);
assert.equal(commands[0].method, 'createInstance');
assert.equal(commands[0].args[0], 'wss://config.example/socket');
assert.equal(commands[0].args[1], 'chat');
assert.equal(commands[0].document, __orbSocketDocument);
assert.equal(WebSocket._instances.get(commands[0].args[3]), ws);
let message;
ws.onmessage = event => { message = event.data; };
ws._onOpen('chat'); ws.send('hello'); ws._onMessage('reply', false);
assert.equal(message, 'reply');
assert.equal(commands[1].method, 'send');
ws.close(); assert.equal(commands[2].method, 'close');
delete globalThis.__pebbleConfig;
assert.throws(() => new WebSocket('wss://api.example/socket'), { name: 'SecurityError' });
""")

    def storage_scripts(self, origin, saved):
        """The scripts of ConfigPageStorage.kt with <this visit> left to fill in: for every origin, for the page's own."""
        source = (APP / "pebble/src/commonMain/kotlin/coredevices/pebble/config/ConfigPageStorage.kt").read_text()
        proxy = script(APP / "libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js/WebViewJSLocalStorageInterface.kt")
        guard, install = [re.search(name + r'\(.*?"""(.*?)"""', source, re.S)[1]
                          for name in ("configStorageGuardScript", "configStorageInstallScript")]
        guard = guard.replace("${Json.encodeToString(visit)}", "<this visit>")
        for name, value in {
            "Json.encodeToString(origin)": json.dumps(origin),
            "Json.encodeToString(visit)": "<this visit>",
            "Json.encodeToString(Json.encodeToString(saved.toList().map { listOf(it.first, it.second) }))": json.dumps(json.dumps(saved)),
        }.items():
            self.assertEqual(install.count("${" + name + "}"), 1)
            install = install.replace("${" + name + "}", value)
        install = install.replace("$CONFIG_STORAGE_NAMESPACE", "_OrbConfigStorage").replace("$proxyJs", proxy)
        for text in (guard, install):
            self.assertNotIn("$", text)
        return guard, install

    def storage_test(self, scripts, test):
        self.node(STORAGE_HOST + "\nconst scripts = " + json.dumps(scripts) + ";\n" + test)

    def test_settings_page_storage_is_saved_at_once_and_only_for_its_own_origin(self):
        scripts = self.storage_scripts("https://config.example", [["city", "Tromsø"], ["length", "x\u2028\"</script>"]])
        self.storage_test({"app": scripts}, r"""
const own = 'https://config.example';
disk(own).setItem('stale', 'left by an earlier page');
let a = load('app', 'first', own);
assert.equal(a.run('localStorage.getItem("city")'), 'Tromsø');
assert.equal(a.run('localStorage.getItem("length")'), 'x\u2028"</script>');
assert.equal(a.run('localStorage.length'), 2);
assert.equal(a.run('localStorage.getItem("stale")'), null);
assert.deepEqual([...a.run('Object.keys(localStorage)')], ['city', 'length']);
assert.deepEqual(a.writes, []);
a.run('localStorage.city = "Bodø"; localStorage.setItem("units", 1); localStorage.removeItem("length")');
assert.deepEqual(a.writes, [['set', 'city', 'Bodø'], ['set', 'units', '1'], ['remove', 'length']]);
// The next page of the same visit keeps what the first one wrote; a new visit starts from the saved settings.
let b = load('app', 'first', own);
assert.equal(b.run('localStorage.city'), 'Bodø');
b.run('localStorage.clear()');
assert.deepEqual(b.writes, [['clear']]);
assert.equal(b.run('localStorage.length'), 0);
assert.equal(load('app', 'first', own).run('localStorage.length'), 0);
assert.equal(load('app', 'second', own).run('localStorage.city'), 'Tromsø');
// The scripts can also run in the other order, and nothing saved may go then.
let c = load('app', 'third', own, false, true);
assert.equal(c.run('localStorage.city'), 'Tromsø');
assert.deepEqual(c.writes, []);
// Another origin and a frame of the page's own origin keep the browser's storage and can't write to the app's.
disks.clear();
for (const other of [load('app', 'first', 'https://other.example'), load('app', 'first', own, true)]) {
  assert.equal(other.run('localStorage.getItem("city")'), null);
  other.run('localStorage.setItem("city", "x")');
  assert.deepEqual(other.writes, []);
}
""")

    def test_settings_of_one_app_never_reach_another_app_on_a_shared_host(self):
        shared, own = "https://shared.example", "https://b.example"
        scripts = {"a": self.storage_scripts(shared, [["apiKey", "secret-of-a"]]), "b": self.storage_scripts(own, [["theme", "dark"]]),
                   "page": self.storage_scripts("https://none.example", [])}
        self.storage_test(scripts, r"""
const shared = 'https://shared.example', own = 'https://b.example';
const all = '[...Array(localStorage.length).keys()].map(i => localStorage.getItem(localStorage.key(i))).join()';
// A leaves its page in each way it can: as it is, without the mark of its visit, with a forged one.
for (const leave of ['', 'native.removeItem("__orb_config_visit")', 'native.setItem("__orb_config_visit", "visit of b")']) {
  const a = load('a', 'visit of a', shared);
  assert.equal(a.run('localStorage.getItem("apiKey")'), 'secret-of-a');
  a.run(leave);
  assert.equal(disk(shared).getItem('apiKey'), 'secret-of-a');
  // B opens on a host of its own and then goes to its page on the shared one.
  const visit = 'visit of b ' + leave.length;
  assert.equal(load('b', visit, own).run('localStorage.getItem("theme")'), 'dark');
  const b = load('b', visit, shared);
  assert.equal(b.run('localStorage.getItem("apiKey")'), null);
  assert.ok(!b.run(all).includes('secret'));
  // What B keeps there itself lasts for its visit and no longer.
  b.run('localStorage.setItem("note", "of b")');
  assert.equal(load('b', visit, shared).run('localStorage.getItem("note")'), 'of b');
  assert.ok(!load('page', 'visit of a third app', shared).run(all).includes('of b'));
  // A's own settings are there again when its page opens again.
  assert.equal(load('a', 'next visit of a' + leave.length, shared).run('localStorage.getItem("apiKey")'), 'secret-of-a');
  assert.equal(load('b', 'next visit of b' + leave.length, own).run('localStorage.getItem("theme")'), 'dark');
}
""")


if __name__ == "__main__":
    unittest.main()
