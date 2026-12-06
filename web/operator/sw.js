// Minimal service worker: makes the app installable and keeps the shell available.
// Network first, so a deploy is visible immediately; cache is only a fallback.
const CACHE = "fixthings-shell-v2";
const SHELL = ["/", "/app.css", "/app.js", "/audio.js", "/capture-worklet.js", "/icon.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) =>
    Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) {
    return; // never cache API or calls
  }
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
