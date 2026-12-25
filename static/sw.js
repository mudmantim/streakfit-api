const CACHE = 'streakfit-v1021';
// Executable/style assets (app.js, rickie-roam.js, style.css) are intentionally
// NOT precached here: the document now requests them with a content-hash query
// (`?v=...`, see app.py), so they are cache-first at runtime under version-tied
// URLs and can never be served stale against newer HTML (D49). Only the stable,
// unversioned icons are precached.
const STATIC = [
  '/static/icons/icon.svg',
  '/static/icons/icon-180.png',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
];

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(CACHE).then(function (c) { return c.addAll(STATIC); })
  );
  self.skipWaiting();
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(
        keys.filter(function (k) { return k !== CACHE; })
            .map(function (k) { return caches.delete(k); })
      );
    }).then(function () { return clients.claim(); })
  );
});

self.addEventListener('fetch', function (e) {
  var url = new URL(e.request.url);

  // Always go to network for API and HTML — never serve stale auth/data.
  // /privacy too: a cached copy of a policy page is an out-of-date promise.
  if (url.pathname.startsWith('/api/') || url.pathname === '/'
      || url.pathname === '/privacy') {
    e.respondWith(fetch(e.request));
    return;
  }

  // Kids mode (/kids) keeps working offline: the page is fetched fresh when
  // there is a network and the last copy is used when there is not. It holds
  // only the day's moves and lines -- nothing about anybody -- and its own
  // scripts are cached below under their versioned URLs.
  if (url.pathname === '/kids') {
    e.respondWith(
      fetch(e.request).then(function (response) {
        if (response.ok) {
          var copy = response.clone();
          caches.open(CACHE).then(function (c) { c.put(e.request, copy); });
        }
        return response;
      }).catch(function () {
        return caches.match(e.request).then(function (cached) {
          return cached || Response.error();
        });
      })
    );
    return;
  }

  // Cache-first for static assets, fall back to network
  e.respondWith(
    caches.match(e.request).then(function (cached) {
      return cached || fetch(e.request).then(function (response) {
        if (response.ok) {
          var clone = response.clone();
          caches.open(CACHE).then(function (c) { c.put(e.request, clone); });
        }
        return response;
      });
    })
  );
});

// ── Push Notifications ─────────────────────────────────────────────────────────

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var destUrl = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
      for (var i = 0; i < list.length; i++) {
        var c = list[i];
        if (c.url.indexOf(self.location.origin) === 0 && 'focus' in c) {
          return c.focus();
        }
      }
      if (clients.openWindow) return clients.openWindow(destUrl);
    })
  );
});
