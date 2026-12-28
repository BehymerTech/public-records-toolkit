// Notifications in the page: the bell with its count, the service worker, and turning push on or off for this device.
import { h } from "/app.js";
import { icon } from "/icons.js";

const MINE = "prt-push-for";                     // this device receives push for this account (kept in the browser)
const me = () => window.PRT_USER?.username || "";
let refresh = async () => {};
export const refreshBell = () => refresh();

export const isApple = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const installed = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
// Why this browser cannot receive push here ("" when it can): secure | install | browser | denied
export function pushBlock() {
  if (!window.isSecureContext) return "secure";
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return isApple() && !installed() ? "install" : "browser";
  return Notification.permission === "denied" ? "denied" : "";
}
const ready = () => navigator.serviceWorker.getRegistration().then((r) => r || navigator.serviceWorker.register("/sw.js")).then(() => navigator.serviceWorker.ready);
const bytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
export async function currentSub() { return pushBlock() ? null : (await ready()).pushManager.getSubscription(); }
function deviceName() {
  const u = navigator.userAgent, os = /iPhone/.test(u) ? "iPhone" : isApple() ? "iPad" : /Android/.test(u) ? "Android" : /Windows/.test(u) ? "Windows" : /Mac/.test(u) ? "Mac" : /Linux/.test(u) ? "Linux" : "Device";
  return os + (isApple() ? "" : /Edg\//.test(u) ? ", Edge" : /Firefox\//.test(u) ? ", Firefox" : /Chrome\//.test(u) ? ", Chrome" : /Safari\//.test(u) ? ", Safari" : "");
}
// Call straight from a button press: iPhones refuse to ask otherwise.
export async function enableHere(api, key) {
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("This device did not allow notifications.");
  const pm = (await ready()).pushManager;
  let s = await pm.getSubscription();
  if (s && s.options?.applicationServerKey && btoa(String.fromCharCode(...new Uint8Array(s.options.applicationServerKey))) !== btoa(String.fromCharCode(...bytes(key)))) { await s.unsubscribe(); s = null; }     // made for another server key
  s = s || await pm.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
  const d = await api.post("/api/notifications/devices", { subscription: s.toJSON(), label: deviceName() });
  localStorage.setItem(MINE, me() || "-");
  return d;
}
export async function stopThisDevice(api) {
  try {
    if (!localStorage.getItem(MINE)) return;
    localStorage.removeItem(MINE);
    const s = await currentSub();
    if (s) { await api.post("/api/notifications/devices/remove", { endpoint: s.endpoint }); await s.unsubscribe(); }
  } catch { /* signing out must not fail because of this */ }
}

export function startNotifications(api) {
  const slot = document.getElementById("bell");
  if (!slot) return;
  const count = h("span", { class: "count", hidden: true }), a = h("a", { class: "hicon bell", href: "#notifications", title: "Notifications", "aria-label": "Notifications" }, icon("bell", 20), count);
  slot.replaceChildren(a);
  refresh = async () => {
    const r = await fetch("/api/notifications?count=1").catch(() => null);
    if (!r?.ok) return;
    const n = (await r.json()).unread;
    count.hidden = !n; count.textContent = n > 99 ? "99+" : n;
    a.setAttribute("aria-label", n ? `Notifications, ${n} unread` : "Notifications");
    try { await (n ? navigator.setAppBadge?.(n) : navigator.clearAppBadge?.()); } catch { /* no badge here */ }
  };
  refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 30000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  if (!window.isSecureContext || !("serviceWorker" in navigator)) return;
  navigator.serviceWorker.addEventListener("message", (e) => { if (/^#/.test(e.data?.go || "")) location.hash = e.data.go; });
  navigator.serviceWorker.register("/sw.js").then(async () => {
    // a push address can change by itself: hand the current one to the server again on each visit, for the account that turned it on
    if (pushBlock() || Notification.permission !== "granted" || localStorage.getItem(MINE) !== (me() || "-")) return;
    const s = await currentSub();
    if (s) await api.post("/api/notifications/devices", { subscription: s.toJSON(), label: deviceName() });
  }).catch(() => {});
}
