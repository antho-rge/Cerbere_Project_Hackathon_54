const APP_CACHE = "app-tactique-v2";
const TILE_CACHE = "app-tactique-tuiles-v1";
const TILE_LIMIT = 3000;
const APP_SHELL = ["/", "/manifest.webmanifest", "/icons/icone.svg", "/vendor/maplibre-gl-worker.mjs"];
const TILE_HOSTS = ["data.geopf.fr", "elevation-tiles-prod.s3.amazonaws.com", "tile.opentopomap.org", "demotiles.maplibre.org"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(APP_CACHE).then((cache) => cache.addAll(APP_SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== APP_CACHE && key !== TILE_CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (TILE_HOSTS.includes(url.hostname)) {
    event.respondWith(tileFirst(request));
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (url.pathname === "/ws" || url.pathname.startsWith("/api/")) return;
  event.respondWith(networkFirst(request));
});

async function tileFirst(request) {
  const cache = await caches.open(TILE_CACHE);
  const cached = await cache.match(request);
  if (cached) return cached;
  try {
    const response = await fetch(request);
    if (response.ok) {
      await cache.put(request, response.clone());
      trimTiles(cache);
    }
    return response;
  } catch (error) {
    return new Response("", { status: 504, statusText: "hors ligne" });
  }
}

async function trimTiles(cache) {
  const keys = await cache.keys();
  if (keys.length <= TILE_LIMIT) return;
  await Promise.all(keys.slice(0, keys.length - TILE_LIMIT).map((key) => cache.delete(key)));
}

async function networkFirst(request) {
  const cache = await caches.open(APP_CACHE);
  try {
    const response = await fetch(request);
    if (response.ok) await cache.put(request, response.clone());
    return response;
  } catch (error) {
    const cached = (await cache.match(request)) ?? (request.mode === "navigate" ? await cache.match("/") : undefined);
    return cached ?? new Response("Hors ligne", { status: 503 });
  }
}
