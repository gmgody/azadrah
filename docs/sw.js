/* آزادراه — offline-first: the shop opens even with no internet at all. */
const CACHE = 'azadrah-v3';   /* bumped on every publish */
const CORE = ["./", "./index.html", "./deliver/index.json", "./deliver/G100D1.json", "./deliver/G100D15.json", "./deliver/G100D30.json", "./deliver/G100D7.json", "./deliver/G10D1.json", "./deliver/G10D15.json", "./deliver/G10D30.json", "./deliver/G10D7.json", "./deliver/G20D1.json", "./deliver/G20D15.json", "./deliver/G20D30.json", "./deliver/G20D7.json", "./deliver/G2D1.json", "./deliver/G2D15.json", "./deliver/G2D30.json", "./deliver/G2D7.json", "./deliver/G30D1.json", "./deliver/G30D15.json", "./deliver/G30D30.json", "./deliver/G30D7.json", "./deliver/G50D1.json", "./deliver/G50D15.json", "./deliver/G50D30.json", "./deliver/G50D7.json", "./deliver/G5D1.json", "./deliver/G5D15.json", "./deliver/G5D30.json", "./deliver/G5D7.json"];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(CORE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);

  // plan files never change once published: cache them the first time they are used
  if (url.pathname.indexOf('/deliver/') > -1 || url.pathname.endsWith('/index.html') ||
      url.pathname.endsWith('/')) {
    event.respondWith(
      caches.match(request).then((hit) => hit || fetch(request).then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
        return response;
      }).catch(() => caches.match('./index.html')))
    );
    return;
  }

  event.respondWith(
    fetch(request).then((response) => {
      const copy = response.clone();
      caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
      return response;
    }).catch(() => caches.match(request))
  );
});
