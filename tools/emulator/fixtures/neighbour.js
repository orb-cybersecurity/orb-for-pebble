// A second watchapp. It must see nothing of the first one, and its floods must not stop the first.
Pebble.addEventListener('ready', async function () {
  await post('ready', { ok: true });
  await post('neighbour ended', { ok: true, detail: await run([
    ['own localStorage', function () {
      same(localStorage.getItem('own'), null, 'the value of the other watchapp');
      for (var i = 0; i < localStorage.length; i++) {
        if (localStorage.key(i) !== 'mine') throw new Error('found ' + localStorage.key(i));
      }
      localStorage.setItem('mine', '1');
      localStorage.clear();
      same(localStorage.length, 0);
      localStorage.setItem('mine', '2');
    }],
    ['no cookies of the other watchapp', function () {
      return request('GET', 'https://' + HOST + '/cookies').then(function (r) { same(r.body, 'none'); });
    }],
    ['position without a permission', function () {
      return new Promise(function (done, fail) {
        navigator.geolocation.getCurrentPosition(function () { fail(new Error('it got a position')); }, function () { done(); });
      });
    }],
  ]) });
});
Pebble.addEventListener('showConfiguration', function () { Pebble.openURL('https://' + HOST + '/settings.html'); });
Pebble.addEventListener('webviewclosed', function (e) { post('settings page returned', { ok: true, detail: e.response }); });
