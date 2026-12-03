// Caches the app shell only. API responses and the family hub are never cached by the service worker.
const SHELL = "agent-shell-v11";
const FILES = ["/", "/static/manifest.webmanifest"];

self.addEventListener("install", (e) => e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES))));
self.addEventListener("activate", (e) =>
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== SHELL).map((k) => caches.delete(k))))));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return;
  if (url.pathname === "/hub" || url.pathname.startsWith("/static/hub.")) return;   // hub: always live
  e.respondWith(
    fetch(e.request, { cache: "no-cache" }).then((r) => { caches.open(SHELL).then((c) => c.put(e.request, r.clone())); return r; })
      .catch(() => caches.match(e.request)),
  );
});

// Bruce's notifications (sent by the Mac mini). The payload is {title, body, tag, url}.
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = { body: e.data && e.data.text() }; }
  e.waitUntil(self.registration.showNotification(d.title || "Bruce", {
    body: d.body || "",
    tag: d.tag || undefined,
    icon: "/static/icon-180.png",
    badge: "/static/icon-180.png",
    data: { url: d.url || "/" },
  }));
});

// Tapping one opens the app (or brings it forward) on the right tab.
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || "/", self.location.origin).href;
  const tab = new URL(url).searchParams.get("tab");
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const w of wins) {
      if (new URL(w.url).origin === self.location.origin) {
        if (tab) w.postMessage({ type: "open-tab", tab });
        return w.focus();
      }
    }
    return self.clients.openWindow(url);
  })());
});
