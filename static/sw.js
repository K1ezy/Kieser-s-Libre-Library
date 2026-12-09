/*
 * Libre Library service worker.
 *
 * Deliberately conservative: it caches versioned immutable NiceGUI framework
 * bundles (/_nicegui/*) with cache-first, and static assets (/static/*) plus
 * Google Fonts with stale-while-revalidate so repeat mobile/Ngrok loads skip
 * ~1.3 MB of redundant JS/CSS downloads. It never caches HTML pages, API
 * responses, WebSockets, private IDs, or book files.
 */
const CACHE = 'libre-static-v2';
const PRECACHE = [
  '/static/Libre-Library_icon.svg',
  '/static/Libre-Library_logo.svg',
  '/static/tars_icon.svg',
  '/manifest.webmanifest'
];
const NICEGUI_IMMUTABLE_EXT = /\.(?:js|css|woff2?|ttf|svg|png|ico)$/i;

self.addEventListener('install', (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(PRECACHE).catch(() => {}))
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  let url;
  try { url = new URL(req.url); } catch (e) { return; }

  const sameOrigin = url.origin === self.location.origin;
  const isNiceGuiAsset = sameOrigin &&
    url.pathname.startsWith('/_nicegui/') &&
    NICEGUI_IMMUTABLE_EXT.test(url.pathname);
  const isStatic = sameOrigin && url.pathname.startsWith('/static/');
  const isFont = url.origin === 'https://fonts.googleapis.com' || url.origin === 'https://fonts.gstatic.com';

  // Only intercept cacheable static assets; everything else goes straight to the network.
  if (!isNiceGuiAsset && !isStatic && !isFont) return;

  if (isNiceGuiAsset) {
    // Versioned /_nicegui/<version>/static/* bundles are immutable: serve cache-first.
    event.respondWith(
      caches.open(CACHE).then((cache) =>
        cache.match(req).then((cached) => {
          if (cached) return cached;
          return fetch(req).then((resp) => {
            if (resp && resp.status === 200) {
              cache.put(req, resp.clone()).catch(() => {});
            }
            return resp;
          });
        })
      )
    );
    return;
  }

  event.respondWith(
    caches.open(CACHE).then((cache) =>
      cache.match(req).then((cached) => {
        const network = fetch(req).then((resp) => {
          if (resp && (resp.status === 200 || resp.type === 'opaque')) {
            cache.put(req, resp.clone()).catch(() => {});
          }
          return resp;
        }).catch(() => cached);
        return cached || network;
      })
    )
  );
});
