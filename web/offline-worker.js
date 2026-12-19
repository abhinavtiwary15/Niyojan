/* The production build replaces SHELL with its entry point and hashed assets. */
const SHELL = __NIYOJAN_OFFLINE_SHELL__;
const cachePrefix = 'niyojan-shell-';
const cacheName = cachePrefix + SHELL.version;
const entryUrl = new URL('index.html', self.registration.scope);
const scopeUrl = new URL(self.registration.scope);
const assets = new Set(SHELL.assets.map((path) => new URL(path, scopeUrl).href));

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll([entryUrl.href, ...assets].map((url) => new Request(url, { cache: 'reload' })));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    await Promise.all((await caches.keys())
      .filter((key) => key.startsWith(cachePrefix) && key !== cacheName)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== scopeUrl.origin) return;
  if (url.pathname.startsWith('/v1/')) return;

  if (request.mode === 'navigate' &&
      (url.pathname === scopeUrl.pathname || url.pathname === entryUrl.pathname)) {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response.status < 500) return response;
        return (await caches.match(entryUrl.href, { cacheName })) ?? response;
      } catch {
        return (await caches.match(entryUrl.href, { cacheName })) ?? Response.error();
      }
    })());
  } else if (assets.has(url.href)) {
    event.respondWith((async () => (
      (await caches.match(url.href, { cacheName, ignoreVary: true })) ?? fetch(request)
    ))());
  }
});
