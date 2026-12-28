#!/usr/bin/env python3
"""Run the page's side of the bridge in Chromium.

Nothing that all watchapps' pages share is left to a script, and a script hears of a refused call.
"""
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'overlay/libpebble3/src/commonMain/kotlin/io/rebble/libpebblecommon/js/PkjsIsolationJs.kt'
ANDROID = ROOT / 'mobileapp/libpebble3/src/androidMain/kotlin/io/rebble/libpebblecommon/js'
GUARD = ROOT / 'mobileapp/libpebble3/src/androidMain/assets/realm_guard.js'
PROBE = r'''
(async () => {
  __pebbleGuardRealms(window, null, true); // As startup.js does.
  const names = ['indexedDB', 'webkitIndexedDB', 'IDBFactory', 'caches', 'CacheStorage', 'openDatabase', 'cookieStore',
    'sharedStorage', 'BroadcastChannel', 'requestFileSystem', 'webkitRequestFileSystem', 'webkitResolveLocalFileSystemURL',
    'StorageManager', 'LockManager', 'SharedWorker', 'ServiceWorkerContainer'];
  const own = ['storage', 'storageBuckets', 'locks', 'serviceWorker', 'webkitTemporaryStorage', 'webkitPersistentStorage'];
  const left = [];
  const has = (object, name) => { try { return object[name] !== undefined && object[name] !== null; } catch (e) { return false; } };
  const look = when => {
    for (const name of names) if (has(window, name) || has(Object.getPrototypeOf(window), name)) left.push(when + name);
    for (const name of own) if (has(navigator, name)) left.push(when + 'navigator.' + name);
  };
  look('');
  // A script tries to bring them back.
  for (const name of names) { try { delete window[name]; } catch (e) {} try { window[name] = 1; } catch (e) {}
    try { Object.defineProperty(window, name, {value: 1}); } catch (e) {} }
  for (const name of own) { try { delete navigator[name]; } catch (e) {} try { delete Navigator.prototype[name]; } catch (e) {} }
  look('restored ');
  document.cookie = 'seen=1';
  if (document.cookie !== '') left.push('cookie');
  delete document.cookie; delete Document.prototype.cookie; document.cookie = 'seen=1';
  if (document.cookie !== '') left.push('restored cookie');
  // A worker is a realm of its own, with all of it.
  try {
    const url = URL.createObjectURL(new Blob(['postMessage(typeof indexedDB + typeof caches + typeof BroadcastChannel)']));
    const worker = new Worker(url);
    const answer = await new Promise(done => { worker.onmessage = e => done(e.data); worker.onerror = () => done(''); setTimeout(() => done(''), 1000); });
    if (answer) left.push('worker ' + answer);
  } catch (e) {}
  const frame = document.createElement('iframe');
  document.body.appendChild(frame);
  if (frame.contentWindow && frame.contentWindow.indexedDB) left.push('frame');
  document.body.dataset.left = JSON.stringify(left);
})();
'''


class PkjsIsolationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = shutil.which('chromium-browser') or shutil.which('chromium')
        if not cls.browser or not shutil.which('unshare'):
            raise unittest.SkipTest('Chromium and unshare are required for the offline isolation probe')
        if subprocess.run(['unshare', '--user', '--map-root-user', '--net', 'true'], capture_output=True).returncode:
            raise unittest.SkipTest('Network namespace isolation is unavailable')

    def left(self, isolated):
        script = re.search(r'"""(.*?)"""', SOURCE.read_text(), re.S)[1] if isolated else ''
        return self.run_page({'guard.js': GUARD.read_text(), 'isolation.js': script, 'probe.js': PROBE})

    def run_page(self, scripts):
        # The page's own policy, so that a worker is refused here as it is there.
        startup = (GUARD.parent / 'webview_startup.html').read_text()
        policy = re.search(r'<meta http-equiv="Content-Security-Policy"[^>]*>', startup, re.S)[0]
        with tempfile.TemporaryDirectory(prefix='orb-isolation-') as directory:
            work = Path(directory)
            for name, text in scripts.items():
                (work / name).write_text(text)
            (work / 'test.html').write_text(
                f'<!DOCTYPE html><html><head>{policy}</head><body>'
                + ''.join(f'<script src="{(work / name).as_uri()}"></script>' for name in scripts)
                + '</body></html>')
            result = subprocess.run(['unshare', '--user', '--map-root-user', '--net', self.browser,
                '--headless', '--no-sandbox', '--disable-gpu', '--disable-background-networking',
                '--disable-dev-shm-usage', '--no-first-run', '--no-default-browser-check',
                f'--user-data-dir={work / "profile"}', '--virtual-time-budget=3000', '--dump-dom', (work / 'test.html').as_uri()],
                env={**os.environ, 'XDG_CONFIG_HOME': str(work / 'config'),
                     'XDG_CACHE_HOME': str(work / 'cache'), 'XDG_DATA_HOME': str(work / 'data')},
                text=True, capture_output=True, timeout=60)
        match = re.search(r'data-left="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, result.stdout + result.stderr)
        return json.loads(html.unescape(match[1]))

    def test_nothing_shared_is_left(self):
        self.assertEqual([], self.left(isolated=True))

    def test_a_full_store_throws_and_a_refused_call_throws(self):
        install = re.search(r'INSTALL_JS: String = """(.*?)"""', (ANDROID / 'WebViewJSLocalStorageInterface.kt').read_text(), re.S)[1]
        proxy = re.search(r'fun JsEngineInterface.proxyJs.*?"""(.*?)"""', (ANDROID / 'JsEngine.android.kt').read_text(), re.S)[1]
        for name, value in {'$methodList': "'open', 'send'", '$DISPATCH_NAMESPACE': 'native', '$name': '_Manager',
                            '${GuardedDispatch.REFUSED}': 'refused'}.items():
            self.assertIn(name, proxy)
            proxy = proxy.replace(name, value)
        self.assertNotIn('$', proxy)
        native = r'''
const kept = {};
window._localStorage = {
  getItem: k => JSON.stringify(k in kept ? kept[k] : null), getLength: () => Object.keys(kept).length, key: i => Object.keys(kept)[i],
  removeItem: k => { delete kept[k]; }, clear: () => {}, setItem: (k, v) => v.length > 5 ? false : (kept[k] = v, true) };
window.native = { dispatch: (name, method, args) => method === 'open' ? JSON.stringify('refused') : 'refused' };
'''
        probe = r'''
const seen = [];
const attempt = f => { try { seen.push(f()); } catch (e) { seen.push(e.name); } };
attempt(() => { localStorage.setItem('a', 'short'); return localStorage.a; });
attempt(() => localStorage.setItem('b', 'too long'));
attempt(() => { localStorage.b = 'too long'; });
attempt(() => localStorage.getItem('b'));
attempt(() => _Manager.open(1));
attempt(() => _Manager.send(1));
document.body.dataset.left = JSON.stringify(seen);
'''
        self.assertEqual(['short', 'QuotaExceededError', 'QuotaExceededError', None, 'refused', 'TypeError'],
                         self.run_page({'native.js': native, 'install.js': install, 'proxy.js': proxy, 'probe.js': probe}))

    def test_the_probe_finds_it_without_the_script(self):
        left = self.left(isolated=False)
        for name in ('indexedDB', 'caches', 'BroadcastChannel'):
            self.assertIn(name, left)


if __name__ == '__main__':
    unittest.main()
