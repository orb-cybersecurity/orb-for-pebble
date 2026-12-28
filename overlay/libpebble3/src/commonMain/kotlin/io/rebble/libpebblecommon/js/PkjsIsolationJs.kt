package io.rebble.libpebblecommon.js

/**
 * Evaluated before a watchapp's own script. Every watchapp's page has the same origin and the same
 * WebView profile, so what the browser itself keeps or passes on for that origin would be shared by
 * all of them. It goes; a watchapp keeps its data in `localStorage`, which Orb holds for each app.
 *
 * The page's frames, which would bring their own copies, are removed by realm_guard.js.
 * tools/test_pkjs_isolation.py runs this in Chromium.
 */
internal const val PKJS_ISOLATION_JS = """
(function () {
  'use strict';
  function fix(object, name, value) {
    if (!object) return;
    try { delete object[name]; } catch (e) { /* defined over instead */ }
    Object.defineProperty(object, name, { value: value, writable: false, configurable: false, enumerable: false });
  }
  ['indexedDB', 'webkitIndexedDB', 'IDBFactory', 'caches', 'Cache', 'CacheStorage', 'openDatabase', 'cookieStore',
   'CookieStore', 'sharedStorage', 'BroadcastChannel', 'requestFileSystem', 'webkitRequestFileSystem',
   'webkitResolveLocalFileSystemURL', 'StorageManager', 'StorageBucketManager', 'LockManager', 'SharedWorker',
   'ServiceWorkerContainer'].forEach(function (name) { fix(window, name, undefined); });
  ['storage', 'storageBuckets', 'locks', 'serviceWorker', 'webkitTemporaryStorage', 'webkitPersistentStorage']
    .forEach(function (name) { fix(Navigator.prototype, name, undefined); fix(navigator, name, undefined); });
  Object.defineProperty(Document.prototype, 'cookie', {
    get: function () { return ''; }, set: function () {}, configurable: false, enumerable: false,
  });
})();
"""
