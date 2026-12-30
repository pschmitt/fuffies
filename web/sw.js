// Keeps the app itself on the device, so it opens at once and without a network.
// Bank data is not handled here: app.js keeps the last answers until sign-out.
const SHELL = 'shell-__VERSION__';
const BASE = '/s/__VERSION__/';
const FILES = __FILES__;

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL);
    await cache.addAll([new Request('/', { cache: 'reload' }), ...FILES.map((name) => BASE + name)]);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter((name) => name.startsWith('shell-') && name !== SHELL).map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method === 'POST' && url.origin === location.origin && url.pathname === '/share') {
    event.respondWith((async () => { // files from another app; sources.js sends them on
      const files = (await request.formData()).getAll('files').filter((file) => file instanceof File && file.size <= 25 * 1024 * 1024);
      const cache = await caches.open('shared');
      await Promise.all(files.slice(0, 20).map((file, n) => cache.put(`/shared/${n}?name=${encodeURIComponent(file.name)}`, new Response(file))));
      return Response.redirect('/sources?shared', 303);
    })());
    return;
  }
  if (request.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.startsWith(BASE)) {
    event.respondWith(caches.match(request).then((hit) => hit || fetch(request)));
  } else if (request.mode === 'navigate' && !url.pathname.startsWith('/auth/') && !url.pathname.startsWith('/api/')) {
    event.respondWith(caches.match('/', { cacheName: SHELL }).then((hit) => hit || fetch(request)));
  }
});
