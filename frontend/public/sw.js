/* Krikbuzz Live app-shell service worker.
 * - Caches the app shell for offline reload.
 * - NEVER caches /api/* (auth, chat, predictions, ask, etc.), /ws, or any non-GET request.
 * - Uses network-first so a new deploy replaces old cached files with no stale app.
 */

const CACHE_NAME = "krikbuzz-shell-v6";
const APP_SHELL_URLS = [
  "/",
  "/index.html",
  "/manifest.webmanifest",
  "/theme-bootstrap.js",
  "/icons/krikbuzz.svg",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
];

function shouldCacheRequest(url, method) {
  if (method !== "GET") return false;
  if (url.origin !== self.location.origin) return false;
  // Never cache API endpoints (auth, chat, predictions, ask, matches, balls) or WebSocket routes.
  if (url.pathname === "/api" || url.pathname.startsWith("/api/")) return false;
  if (url.pathname === "/ws" || url.pathname.startsWith("/ws/")) return false;
  // Never cache the service worker script itself.
  if (url.pathname === "/sw.js") return false;
  return true;
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(APP_SHELL_URLS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);

  if (!shouldCacheRequest(url, request.method)) {
    return;
  }

  // Navigation requests: network-first so deploys serve the latest index.html immediately.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            void caches.open(CACHE_NAME).then((cache) => cache.put("/index.html", copy));
          }
          return response;
        })
        .catch(async () => {
          const cached = await caches.match("/index.html");
          return cached || new Response("Offline", { status: 503, statusText: "Offline" });
        })
    );
    return;
  }

  // Static app shell & hashed assets: network-first, updating cache, falling back offline.
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          void caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(async () => {
        const cached = await caches.match(request);
        if (cached) return cached;
        return new Response("Offline", { status: 503, statusText: "Offline" });
      })
  );
});
