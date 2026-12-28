// Shared by the test watchapps: runs named checks one after another and sends what came of them to
// the test server, through the same XMLHttpRequest that any watchapp has.
var HOST = '%HOST%', APP = '%APP%';

function post(what, body) {
  return new Promise(function (done) {
    var x = new XMLHttpRequest();
    x.open('POST', 'https://' + HOST + '/result?app=' + APP + '&what=' + encodeURIComponent(what));
    x.setRequestHeader('Content-Type', 'application/json');
    x.onloadend = function () { done(x.status); };
    x.send(JSON.stringify(body === undefined ? null : body));
  });
}

function wait(ms) { return new Promise(function (done) { setTimeout(done, ms); }); }

function within(ms, promise) {
  return Promise.race([promise, wait(ms).then(function () { throw new Error('no answer in ' + ms + ' ms'); })]);
}

function same(got, want, what) {
  if (JSON.stringify(got) !== JSON.stringify(want)) {
    throw new Error((what || 'value') + ': ' + JSON.stringify(got) + ' and not ' + JSON.stringify(want));
  }
}

function request(method, url, options) {
  options = options || {};
  return new Promise(function (done) {
    var x = new XMLHttpRequest();
    x.open(method, url);
    if (options.type) x.responseType = options.type;
    Object.keys(options.headers || {}).forEach(function (h) { x.setRequestHeader(h, options.headers[h]); });
    x.onload = function () { done({ status: x.status, body: options.type ? x.response : x.responseText, x: x }); };
    x.onerror = x.ontimeout = function () { done({ status: 'error' }); };
    x.send(options.body);
  });
}

async function run(checks) {
  var failed = 0;
  for (var i = 0; i < checks.length; i++) {
    var name = checks[i][0], ok = true, detail;
    try {
      detail = await within(checks[i][2] || 20000, Promise.resolve().then(checks[i][1]));
    } catch (e) {
      ok = false; failed++;
      detail = String(e && e.message || e);
    }
    await post(name, { ok: ok, detail: detail });
  }
  return failed;
}
