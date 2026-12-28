/* آزادراه — offline-first: the shop opens even with no internet at all. */
const CACHE = 'azadrah-v4';   /* bumped on every publish */
const CORE = ["./", "./index.html", "./deliver/index.json", "./deliver/G100D1.json", "./deliver/G100D15.json", "./deliver/G100D30.json", "./deliver/G100D7.json", "./deliver/G10D1.json", "./deliver/G10D15.json", "./deliver/G10D30.json", "./deliver/G10D7.json", "./deliver/G20D1.json", "./deliver/G20D15.json", "./deliver/G20D30.json", "./deliver/G20D7.json", "./deliver/G2D1.json", "./deliver/G2D15.json", "./deliver/G2D30.json", "./deliver/G2D7.json", "./deliver/G30D1.json", "./deliver/G30D15.json", "./deliver/G30D30.json", "./deliver/G30D7.json", "./deliver/G50D1.json", "./deliver/G50D15.json", "./deliver/G50D30.json", "./deliver/G50D7.json", "./deliver/G5D1.json", "./deliver/G5D15.json", "./deliver/G5D30.json", "./deliver/G5D7.json"];
const NET_TIMEOUT = 5000;

self.addEventListener('install', (event) => {
  /* one failed file must never kill the whole offline copy */
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => Promise.all(CORE.map((url) => cache.add(url).catch(() => null))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function withTimeout(promise) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('timeout')), NET_TIMEOUT);
    promise.then((value) => { clearTimeout(timer); resolve(value); },
                 (err) => { clearTimeout(timer); reject(err); });
  });
}

/* newest-first for the config files: a buyer always gets the freshest batch,
   and the copy saved on the device is used only when the network is gone */
async function freshFirst(request) {
  const cache = await caches.open(CACHE);
  try {
    const response = await withTimeout(fetch(request));
    if (response && response.ok) {
      cache.put(request, response.clone()).catch(() => {});
      return response;
    }
    throw new Error('bad response');
  } catch (err) {
    const hit = await caches.match(request, { ignoreSearch: true });
    if (hit) return markCached(hit);
    throw err;
  }
}

/* the page can then tell the buyer "you are seeing the copy saved on this phone" */
async function markCached(hit) {
  const headers = new Headers(hit.headers);
  headers.set('x-azd-source', 'cache');
  return new Response(await hit.blob(), { status: hit.status, statusText: hit.statusText, headers });
}

/* the page itself opens from the device instantly and updates in the background */
async function shell(request) {
  const cache = await caches.open(CACHE);
  const hit = await caches.match(request, { ignoreSearch: true });
  const network = fetch(request)
    .then((response) => { if (response && response.ok) cache.put(request, response.clone()).catch(() => {}); return response; })
    .catch(() => null);
  if (hit) return hit;
  const live = await network;
  if (live) return live;
  const saved = await caches.match('./index.html', { ignoreSearch: true });
  if (saved) return saved;
  return new Response('offline', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;   // never intercept config probes

  if (url.pathname.indexOf('/deliver/') > -1) {
    event.respondWith(freshFirst(request));
    return;
  }
  if (request.mode === 'navigate' || url.pathname.endsWith('/') ||
      url.pathname.endsWith('/index.html') || url.pathname.endsWith('/sw.js')) {
    event.respondWith(shell(request));
    return;
  }
  event.respondWith(
    caches.match(request, { ignoreSearch: true }).then((hit) => hit || fetch(request)
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
        return response;
      })
      .catch(() => hit))
  );
});
