// A watchapp from before Pebble had permissions for watchapps, the way many of them were written.
var x = new XMLHttpRequest();
x.open('GET', 'https://' + HOST + '/hello', true);
x.onload = function (e) {
  if (x.readyState == 4) {
    var ok = x.status == 200 && x.responseText == 'hello';
    post('request of an old watchapp', { ok: ok, detail: x.status });
  }
};
x.send(null);

Pebble.addEventListener('ready', function (e) {
  window.localStorage.setItem('0', JSON.stringify({ a: 1 }));
  var ok = JSON.parse(window.localStorage.getItem(0)).a === 1;
  localStorage['direct'] = 'yes';
  post('localStorage of an old watchapp', { ok: ok && localStorage['direct'] === 'yes' && localStorage.direct === 'yes' });
  Pebble.sendAppMessage({ 0: 'old' }, function () { post('message of an old watchapp', { ok: true }); },
    function () { post('message of an old watchapp', { ok: false }); });
});
Pebble.addEventListener('showConfiguration', function () {
  Pebble.openURL('data:text/html,<h1>Old settings</h1><a id=s href="pebblejs://close%23saved">Save</a>');
});
Pebble.addEventListener('webviewclosed', function (e) { post('old settings page returned', { ok: e.response === 'saved', detail: e.response }); });
