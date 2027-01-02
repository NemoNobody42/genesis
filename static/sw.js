// Shows notifications while Resonance is closed. It keeps nothing and handles no requests.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("push", (e) => {
  let m = {};
  try {
    m = e.data.json();
  } catch {}
  e.waitUntil(
    (async () => {
      // Whoever is looking at that very page already sees it.
      const pages = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      if (!m.tag?.startsWith("test") && pages.some((p) => p.focused && new URL(p.url).hash === "#" + m.place)) return;
      await self.registration.showNotification(m.title || "Resonance", { body: m.body || "", tag: m.tag || "genesis", renotify: true, icon: "/static/icon-192.png", data: m.place || "" });
    })(),
  );
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(
    (async () => {
      const at = "/#" + e.notification.data,
        page = (await self.clients.matchAll({ type: "window" }))[0];
      if (!page) return self.clients.openWindow(at);
      await page.focus();
      page.postMessage({ place: e.notification.data });
    })(),
  );
});
