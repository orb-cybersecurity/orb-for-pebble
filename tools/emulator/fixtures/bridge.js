// What an ordinary watchapp uses, then what a hostile one would try. See docs/emulator-run.md.
// Nothing with `canary` in it may be in Android's log or in Orb's.
var K = 1024, M = 1024 * 1024;
var watchAnswers = [], closed = [], heard = [];

var ordinary = [
  ['localStorage', function () {
    var starts = Number(localStorage.getItem('starts') || 0) + 1;
    localStorage.setItem('starts', String(starts));
    localStorage.setItem('own', 'canary-stored');
    localStorage.setItem('gone', 'x');
    localStorage.removeItem('gone');
    same(localStorage.getItem('gone'), null, 'removed');
    same(localStorage.getItem('own'), 'canary-stored');
    if (localStorage.length < 2) throw new Error('length ' + localStorage.length);
    var full = false;
    try { localStorage.setItem('big', 'x'.repeat(6 * M)); } catch (e) { full = e.name; }
    same(full, 'QuotaExceededError', 'over the limit');
    same(localStorage.getItem('big'), null, 'too large');
    return { starts: starts };
  }],
  ['xhr', async function () {
    var r = await request('GET', 'https://' + HOST + '/hello?key=canary-key');
    same([r.status, r.body], [200, 'hello']);
    r = await request('POST', 'https://' + HOST + '/echo', { body: 'canary-body \u00fc\u4e2d {"a":1}', headers: { 'X-Orb': 'yes' } });
    same(JSON.parse(r.body), { method: 'POST', header: 'yes', body: 'canary-body \u00fc\u4e2d {"a":1}' });
    r = await request('GET', 'https://' + HOST + '/bytes', { type: 'arraybuffer' });
    same(Array.from(new Uint8Array(r.body)).slice(250), [250, 251, 252, 253, 254, 255]);
    same((await request('GET', 'https://' + HOST + '/missing')).status, 404);
  }],
  ['xhr synchronous', function () {
    var x = new XMLHttpRequest();
    x.open('GET', 'https://' + HOST + '/hello', false);
    x.send();
    same([x.status, x.responseText], [200, 'hello']);
  }],
  ['fetch', async function () {
    var r = await fetch('https://' + HOST + '/echo', { method: 'POST', body: 'f' });
    same((await r.json()).body, 'f');
  }],
  ['hosts without a permission', async function () {
    same((await request('GET', 'https://other.example.org/hello')).status, 'error', 'another host');
    same((await request('GET', 'http://' + HOST + '/hello')).status, 'error', 'plain http');
    same((await request('GET', 'https://10.0.2.2/hello')).status, 'error', 'the local network');
    same((await request('GET', 'https://' + HOST + '/redirect-other')).status, 'error', 'a redirect to another host');
  }, 60000],
  ['websocket', function () {
    return new Promise(function (done, fail) {
      var s = new WebSocket('wss://' + HOST + '/ws'), got = [];
      s.binaryType = 'arraybuffer';
      s.onerror = function () { fail(new Error('the socket failed')); };
      s.onopen = function () { s.send('text \u00fc'); s.send(new Uint8Array([1, 2, 255]).buffer); };
      s.onmessage = function (e) {
        got.push(typeof e.data === 'string' ? e.data : Array.from(new Uint8Array(e.data)));
        if (got.length === 2) s.close(1000, 'bye');
      };
      s.onclose = function (e) {
        try { same(got, ['text \u00fc', [1, 2, 255]]); done({ code: e.code }); } catch (x) { fail(x); }
      };
    });
  }],
  ['websocket without a permission', function () {
    return new Promise(function (done, fail) {
      var s = new WebSocket('wss://other.example.org/ws');
      s.onopen = function () { fail(new Error('it opened')); };
      s.onclose = function (e) { done(e.code); };
    });
  }],
  ['geolocation', async function () {
    var where = await new Promise(function (done, fail) {
      navigator.geolocation.getCurrentPosition(done, function (e) { fail(new Error('refused: ' + e.message)); },
        { timeout: 15000, maximumAge: 0 });
    });
    if (Math.abs(where.coords.latitude - 52.52) > 0.1) throw new Error('not where the emulator is');
    var seen = 0;
    var id = navigator.geolocation.watchPosition(function () { seen++; }, function () {}, { frequency: 200 });
    for (var i = 0; i < 40 && !seen; i++) await wait(250);
    navigator.geolocation.clearWatch(id);
    if (!seen) throw new Error('watchPosition said nothing');
  }, 40000],
  ['timers', async function () {
    var order = [], ticks = 0;
    setTimeout(function () { order.push(2); }, 60);
    setTimeout(function () { order.push(1); }, 10);
    var cancelled = setTimeout(function () { order.push('cancelled'); }, 20);
    clearTimeout(cancelled);
    await new Promise(function (done) {
      var id = setInterval(function () { if (++ticks === 5) { clearInterval(id); done(); } }, 50);
    });
    await wait(200);
    same([order, ticks], [[1, 2], 5]);
    var start = Date.now();
    await wait(2000);
    var took = Date.now() - start;
    if (took < 1950 || took > 4000) throw new Error('2 seconds took ' + took + ' ms');
  }],
  ['no shared storage', function () {
    ['indexedDB', 'webkitIndexedDB', 'caches', 'openDatabase', 'cookieStore', 'BroadcastChannel', 'SharedWorker',
     'webkitRequestFileSystem'].forEach(function (name) { same(typeof window[name], 'undefined', name); });
    ['storage', 'storageBuckets', 'locks', 'serviceWorker'].forEach(function (name) {
      same(typeof navigator[name], 'undefined', 'navigator.' + name);
    });
    document.cookie = 'a=1; max-age=9999';
    same(document.cookie, '', 'cookie');
  }],
  ['watch information', function () {
    var info = Pebble.getActiveWatchInfo();
    if (!info || !info.platform) throw new Error('nothing known: ' + JSON.stringify(info));
    return info.platform;
  }],
  ['message to the watch and back', async function () {
    await new Promise(function (done, fail) {
      Pebble.sendAppMessage({ ping: 'canary-ping \u00fc' }, done, function (e) { fail(new Error('refused ' + JSON.stringify(e))); });
    });
    for (var i = 0; i < 40 && !watchAnswers.length; i++) await wait(250);
    same(watchAnswers[0], 'canary-ping \u00fc', 'the answer of the watch');
  }],
  ['timeline pin', async function () {
    var later = new Date(Date.now() + 3600 * 1000).toISOString();
    Pebble.insertTimelinePin({ id: 'orb-test-pin', time: later, layout: { type: 'genericPin', title: 'canary-pin', tinyIcon: 'system://images/NOTIFICATION_FLAG' } });
    await wait(500);
  }],
  ['permission questions', async function () {
    same(await Pebble.permissions.query('Location'), 'granted');
    return await Pebble.permissions.query('Contacts');
  }],
];

// Each function gets arguments no honest script would send. A call may return nothing or throw a
// TypeError. What must not happen is that Orb ends, which the checks after this one would show.
function hostile() {
  var odd = '\u0000\uD800\u202E\'"\\</script>\n', long = 'x'.repeat(9 * M), deep = '['.repeat(100000);
  var values = [undefined, null, '', odd, long, deep, '{}', '[]', 'null', -1, 0, 1, 1e308, NaN, Infinity, -Infinity,
                true, {}, [], function () {}, '../../../data', 'javascript:alert(1)', 'file:///data/data', 'http://[::'];
  var calls = 0, threw = 0;
  function attack(owner, name) {
    for (var n = 0; n <= 6; n++) {
      for (var v = 0; v < values.length; v++) {
        // The long text only alone, or the page itself runs out of memory.
        if (values[v] === long && n !== 1) continue;
        var args = [];
        for (var i = 0; i < n; i++) args.push(values[(v + i * 5) % values.length] === long ? odd : values[(v + i * 5) % values.length]);
        if (n === 1) args = [values[v]];
        calls++;
        try { owner[name].apply(owner, args); } catch (e) { threw++; }
      }
    }
  }
  var owners = { Pebble: Pebble, _Pebble: _Pebble, _localStorage: _localStorage, _PebbleGeo: _PebbleGeo };
  var skipped = { openURL: 1, privateFnConfirmReadySignal: 1, clear: 1 }, functions = 0;
  Object.keys(owners).forEach(function (o) {
    var names = [];
    for (var name in owners[o]) if (typeof owners[o][name] === 'function') names.push(name);
    names.forEach(function (name) {
      if (skipped[name]) return;
      functions++;
      attack(owners[o], name);
    });
  });
  ['_WebSocketManager', '_XMLHTTPRequestManager'].forEach(function (o) {
    if (!window[o]) throw new Error(o + ' is not there');
    var names = Object.getOwnPropertyNames(window[o]).filter(function (n) { return typeof window[o][n] === 'function'; });
    names.forEach(function (name) { functions++; attack(window[o], name); });
  });
  return { functions: functions, calls: calls, threw: threw };
}

// Answered by Orb from the weather of the phone's weather app. The server knows no such address.
var weather = [
  ['OpenWeatherMap 2.5', async function () {
    var r = await request('GET', 'https://api.openweathermap.org/data/2.5/weather?lat=47.12&lon=8.65&units=metric&appid=x');
    same(r.status, 200, 'status');
    var body = JSON.parse(r.body);
    same([body.name, Math.round(body.main.temp)], ['Canaryville', 10]);
  }],
  ['OpenWeatherMap 2.5, far away', async function () {
    same((await request('GET', 'https://api.openweathermap.org/data/2.5/weather?lat=-33.8&lon=151.2&units=metric&appid=x')).status, 404);
  }],
];

var hostileChecks = [
  ['hostile calls', hostile, 240000],
  ['hostile addresses', async function () {
    var out = [];
    for (var url of ['file:///data/data/com.orbcybersecurity.orb/databases/libpebble3.db', 'content://sms', 'https://user:x@' + HOST + '@other.example.org/',
                     'https://127.0.0.1/', 'https://localhost/', 'https://0x7f000001/', 'https://[::1]/', 'ftp://' + HOST + '/', '/etc/hosts']) {
      var r;
      try { r = await request('GET', url); } catch (e) { r = { status: 'threw' }; }
      if (r.status === 200) throw new Error('answered: ' + url);
      out.push(r.status);
    }
    return out;
  }, 120000],
  ['frames and pop-ups', async function () {
    var f = document.createElement('iframe');
    document.documentElement.appendChild(f);
    var kept = f.isConnected && f.contentWindow && typeof f.contentWindow.indexedDB;
    if (kept && kept !== 'undefined') throw new Error('a frame has indexedDB');
    if (window.open('https://' + HOST + '/hello')) throw new Error('a window opened');
    var before = location.href;
    location.href = 'https://' + HOST + '/hello';
    await wait(1000);
    same(location.href, before, 'the page went elsewhere');
  }],
  ['flood of logs', async function () {
    for (var i = 0; i < 20000; i++) console.log('flood ' + i);
  }, 120000],
  ['flood of notifications and toasts', async function () {
    for (var i = 0; i < 2000; i++) { Pebble.showSimpleNotificationOnPebble('canary-title' + i, 'canary-text'); Pebble.showToast('t' + i); }
  }, 120000],
  ['flood of messages to the watch', async function () {
    var refused = 0;
    for (var i = 0; i < 2000; i++) if (Pebble.sendAppMessage({ ping: 'f' + i }) === -1) refused++;
    if (!refused) throw new Error('none was refused');
    return { refused: refused };
  }, 120000],
  ['flood of requests', async function () {
    var ended = 0, count = 600;
    for (var i = 0; i < count; i++) request('GET', 'https://' + HOST + '/hello?' + i).then(function () { ended++; });
    for (var t = 0; t < 400 && ended < count * 0.4; t++) await wait(250);
    if (ended < count * 0.4) throw new Error('only ' + ended + ' of ' + count + ' ended');
    return { ended: ended, of: count };
  }, 150000],
  ['flood of sockets', async function () {
    var sockets = [], failed = 0;
    for (var i = 0; i < 100; i++) {
      try { var s = new WebSocket('wss://' + HOST + '/ws'); s.onclose = function () { failed++; }; sockets.push(s); } catch (e) { failed++; }
    }
    await wait(4000);
    sockets.forEach(function (s) { try { s.close(); } catch (e) {} });
    if (failed < 80) throw new Error('only ' + failed + ' of 100 were refused');
    return { refused: failed };
  }, 60000],
  ['flood of positions', async function () {
    for (var i = 0; i < 1000; i++) navigator.geolocation.getCurrentPosition(function () {}, function () {});
    var ids = [];
    for (i = 0; i < 200; i++) ids.push(navigator.geolocation.watchPosition(function () {}, function () {}));
    await wait(1000);
    ids.forEach(function (id) { navigator.geolocation.clearWatch(id); });
  }, 60000],
  ['flood of pins', async function () {
    var later = new Date(Date.now() + 7200 * 1000).toISOString();
    for (var i = 0; i < 3000; i++) Pebble.insertTimelinePin({ id: 'flood-' + i, time: later, layout: { type: 'genericPin', title: 'x' } });
  }, 120000],
  ['still working after it', async function () {
    same((await request('GET', 'https://' + HOST + '/hello')).body, 'hello');
    same(localStorage.getItem('own'), 'canary-stored');
  }, 120000],
];

Pebble.addEventListener('appmessage', function (e) {
  if (e.payload.pong !== undefined) watchAnswers.push(e.payload.pong);
  if (e.payload.status !== undefined) post('dictation', { ok: e.payload.status === 0, detail: { status: e.payload.status, heard: e.payload.heard } });
});
Pebble.addEventListener('showConfiguration', function () {
  Pebble.openURL('https://' + HOST + '/settings.html?starts=' + localStorage.getItem('starts'));
});
Pebble.addEventListener('webviewclosed', function (e) {
  if (e.response) localStorage.setItem('settings', e.response);
  post('settings page returned', { ok: true, detail: e.response });
});
Pebble.addEventListener('ready', async function () {
  await post('ready', { ok: true });
  // The test server says what to do next, one word at a time, for as long as the watchapp runs.
  for (;;) {
    var r = await request('GET', 'https://' + HOST + '/next?app=' + APP);
    if (r.status !== 200) { await wait(2000); continue; }
    if (r.body === 'ordinary') await post('ordinary ended', { ok: true, detail: await run(ordinary) });
    if (r.body === 'weather') await post('weather ended', { ok: true, detail: await run(weather) });
    // One check by itself, to look into it.
    if (r.body.indexOf('only ') === 0) await post('only ended', { ok: true, detail: await run(ordinary.concat(hostileChecks).filter(function (c) { return 'only ' + c[0] === r.body; })) });
    if (r.body === 'hostile') await post('hostile ended', { ok: true, detail: await run(hostileChecks) });
    if (r.body === 'remember') { localStorage.setItem('remembered', 'canary-kept'); await post('remembered', { ok: true }); }
    if (r.body === 'recall') await post('recalled', { ok: localStorage.getItem('remembered') === 'canary-kept', detail: localStorage.getItem('remembered') });
    if (r.body === 'dictate') Pebble.sendAppMessage({ dictate: 1 });
    if (r.body === '') await wait(500);
  }
});
