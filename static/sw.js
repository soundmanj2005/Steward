/* Steward's service worker: lets the app install on a phone and open instantly.
   Only the app's own files are cached. Your financial data (/api/...) is never stored
   by the service worker: it always comes fresh from your server, or not at all. */
"use strict";
const VERSION = "steward-v28";
const SHELL = ["/static/app.js", "/static/events.js", "/static/funds.js", "/static/ledger.js", "/static/w2.js", "/static/peers.js", "/static/reset.js", "/static/login.js", "/static/recovery.js", "/static/styles.css", "/static/vendor/chart.umd.js",
               "/static/icons/icon-192.png", "/static/icons/icon-512.png", "/manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/")) {
    // Network only. Offline gets a clear message instead of stale numbers.
    e.respondWith(fetch(e.request).catch(() => new Response(JSON.stringify({ message: "You're offline. Steward needs a connection to your server." }),
      { status: 503, headers: { "Content-Type": "application/json" } })));
    return;
  }
  if (e.request.mode === "navigate") {
    // The page itself: always try the server first (so sign-in still applies), fall back to the cached shell
    e.respondWith(fetch(e.request).then((r) => {
      if (r.ok && !r.redirected && url.pathname === "/") { const copy = r.clone(); caches.open(VERSION).then((c) => c.put("/", copy)); }
      return r;
    }).catch(() => caches.match(url.pathname === "/login" ? "/login" : "/").then((r) => r || Response.error())));
    return;
  }
  // App files: ask the server first so an update shows up on the very next load (serving the
  // cached copy first meant a fix only appeared after a second reload). The cache is the
  // fallback when the server can't be reached.
  e.respondWith(caches.open(VERSION).then((c) => fetch(e.request).then((r) => {
    if (r.ok) c.put(e.request, r.clone());
    return r;
  }).catch(() => c.match(e.request).then((hit) => hit || Response.error()))));
});
