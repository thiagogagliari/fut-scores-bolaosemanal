/* FUTSCORES PWA: cache only a fixed, public offline screen and its assets.
   All API calls, account data, scores and mutations remain online-only. */
"use strict";

const CACHE_PREFIX = "futscores-pwa-public-";
const CACHE_NAME = CACHE_PREFIX + "v1";
const OFFLINE_SCREEN = "/pwa-offline";
const OFFLINE_ASSETS = [
  OFFLINE_SCREEN,
  "/static/pwa.css?v=pwa-v1",
  "/static/pwa.js?v=pwa-v1",
  "/static/pwa-icon-192.png",
  "/static/pwa-icon-512.png",
  "/static/pwa-icon-180.png",
  "/static/pwa-icon-maskable.png",
  "/static/SofascoreSans-Bold.ttf",
];
const OFFLINE_ASSET_URLS = new Set(OFFLINE_ASSETS.filter(path => path !== OFFLINE_SCREEN));

self.addEventListener("install", event => {
  // No skipWaiting: don't replace an active worker in the middle of a session.
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(
    OFFLINE_ASSETS.map(path => new Request(new URL(path, self.location.origin), {
      cache: "reload", credentials: "omit",
    }))
  )));
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;

  // Navigation never uses a cached account screen, authentication page, public
  // standings or any other live document. Only a network failure yields the
  // neutral offline screen. HTTP error responses remain the server's response.
  if (request.mode === "navigate" && ["/", "/institucional", OFFLINE_SCREEN].includes(url.pathname)) {
    event.respondWith(fetch(request).catch(async () => {
      const cache = await caches.open(CACHE_NAME);
      return (await cache.match(OFFLINE_SCREEN)) || new Response(
        "FUTSCORES está sem conexão. Conecte-se à internet e tente novamente.",
        {status: 503, headers: {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"}}
      );
    }));
    return;
  }

  // Only these exact public asset URLs may use the offline cache. Normal
  // app.js/style.css, API responses and external resources bypass the worker.
  if (request.destination === "document" || !OFFLINE_ASSET_URLS.has(url.pathname + url.search)) return;
  event.respondWith(fetch(request).catch(async () => {
    const cache = await caches.open(CACHE_NAME);
    return (await cache.match(request)) || Response.error();
  }));
});
