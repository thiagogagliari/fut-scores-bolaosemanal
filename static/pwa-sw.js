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

// The push update can activate on request without reloading the active page.
// Only the fixed public offline assets are cached by either worker version.
self.addEventListener("message", event => {
  if (event.data?.type === "FUTSCORES_PUSH_CHECK") {
    event.ports[0]?.postMessage({type:"FUTSCORES_PUSH_READY",version:2});
  } else if (event.data?.type === "FUTSCORES_PUSH_ACTIVATE") {
    event.waitUntil(self.skipWaiting());
  }
});

const PUSH_COPY = Object.freeze({
  admin_support:"Nova mensagem no suporte. Consulte o FUTSCORES.",
  admin_deposit:"Novo pedido de depósito. Consulte a administração.",
  admin_withdrawal:"Novo pedido de saque. Consulte a administração.",
  admin_weekly:"Nova inscrição semanal aguardando confirmação.",
  admin_season:"Nova inscrição de temporada aguardando confirmação.",
  player_support:"O suporte respondeu. Consulte sua conversa no FUTSCORES.",
  player_wallet:"Há uma atualização na sua carteira. Consulte o FUTSCORES.",
  player_entry:"Sua inscrição foi atualizada. Consulte o FUTSCORES.",
  test:"Notificações do FUTSCORES funcionando neste dispositivo.",
});
self.addEventListener("push", event => {
  let kind, deliveryId;
  try { const payload = event.data?.json(); kind = payload?.event; deliveryId = payload?.deliveryId; } catch (_) {}
  const valid = typeof kind === "string" && Object.prototype.hasOwnProperty.call(PUSH_COPY,kind);
  // A fixed allowlist prevents arbitrary content, URLs, and private details on lock screens.
  // Separate new notices of the same category; retries reuse the same tag and do not
  // trigger a second sound/vibration if the first copy is still displayed.
  const unique = typeof deliveryId === "string" && /^[A-Za-z0-9_-]{16}$/.test(deliveryId) ? deliveryId : null;
  event.waitUntil(self.registration.showNotification("FUTSCORES", {
    body:valid ? PUSH_COPY[kind] : "Você tem uma nova atualização. Consulte o FUTSCORES.",
    icon:"/static/pwa-icon-192.png", badge:"/static/pwa-icon-192.png",
    tag:"futscores-"+(valid ? kind : "update")+(unique ? "-"+unique : ""),
  }));
});
self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({type:"window",includeUncontrolled:true});
    const existing = windows.find(client => {
      const url = new URL(client.url);
      return url.origin === self.location.origin && url.pathname === "/";
    });
    if (existing) { try { await existing.focus(); return; } catch (_) {} }
    await self.clients.openWindow("/");
  })());
});
