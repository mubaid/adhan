const CACHE = 'adhan-shell-v1';
const SHELL = [
    '/',
    '/static/css/style.css',
    '/static/js/app.js',
    '/static/js/dashboard.js',
    '/static/manifest.webmanifest',
    '/static/icons/icon-192.png',
    '/static/icons/icon-512.png'
];

self.addEventListener('install', function(event) {
    event.waitUntil(
        caches.open(CACHE)
            .then(function(cache) { return cache.addAll(SHELL); })
            .then(function() { return self.skipWaiting(); })
    );
});

self.addEventListener('activate', function(event) {
    event.waitUntil(
        caches.keys().then(function(keys) {
            return Promise.all(keys.filter(function(k) { return k !== CACHE; })
                .map(function(k) { return caches.delete(k); }));
        }).then(function() { return self.clients.claim(); })
    );
});

self.addEventListener('fetch', function(event) {
    const req = event.request;
    if (req.method !== 'GET') return;
    const url = new URL(req.url);
    if (url.origin !== self.location.origin) return;

    if (url.pathname === '/api/times') {
        event.respondWith(
            fetch(req).then(function(res) {
                const copy = res.clone();
                caches.open(CACHE).then(function(cache) { cache.put(req, copy); });
                return res;
            }).catch(function() { return caches.match(req, {ignoreSearch: true}); })
        );
        return;
    }

    if (req.mode === 'navigate' || url.pathname === '/') {
        event.respondWith(
            fetch(req).catch(function() { return caches.match('/'); })
        );
        return;
    }

    if (url.pathname.indexOf('/static/') === 0) {
        event.respondWith(
            fetch(req).then(function(res) {
                const copy = res.clone();
                caches.open(CACHE).then(function(cache) { cache.put(req, copy); });
                return res;
            }).catch(function() { return caches.match(req, {ignoreSearch: true}); })
        );
    }
});
