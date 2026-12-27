// The service worker: shows pushed notifications, opens what they point to, and says so when the server cannot be reached.
// It keeps NO case records on the device: the only thing stored is the offline page.
const CACHE = "prt-shell-1";
self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.add(new Request("/offline.html", { cache: "reload" })))); self.skipWaiting(); });
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== CACHE) await caches.delete(k);
  await self.clients.claim();
})()));
self.addEventListener("fetch", (e) => {
  if (e.request.mode === "navigate" && new URL(e.request.url).pathname === "/") e.respondWith(fetch(e.request).catch(() => caches.match("/offline.html")));
});
// Every push shows a notification: iPhones withdraw the permission from an app that receives one silently.
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data.json(); } catch { /* shown with the words below */ }
  e.waitUntil((async () => {
    await self.registration.showNotification(d.title || "Public Records Toolkit", { body: d.body || "Something new in the case.", icon: "/icons/icon-192.png", tag: "prt", renotify: true, data: { link: d.link } });
    try { if (d.unread) await self.navigator.setAppBadge(d.unread); } catch { /* no badge on this device */ }
  })());
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const link = /^#[\w/:.~-]*$/.test(e.notification.data?.link || "") ? e.notification.data.link : "#notifications";
  e.waitUntil((async () => {
    const open = (await self.clients.matchAll({ type: "window", includeUncontrolled: true }))[0];
    if (open) { open.postMessage({ go: link }); return open.focus(); }
    return self.clients.openWindow("/" + link);
  })());
});
