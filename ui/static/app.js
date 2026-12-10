// Tiny hash router: #page or #page/arg. Pages are ES modules listed in pages.json; each exports render(root, api, arg).
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k.startsWith("aria-") && typeof v === "boolean") el.setAttribute(k, String(v));
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) el.append(kid instanceof Node ? kid : document.createTextNode(kid ?? ""));
  return el;
}

export function qs(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== "" && v != null) u.set(k, v);
  const s = u.toString();
  return s ? "?" + s : "";
}

export const api = {
  async get(path) { return parse(await fetch(path)); },
  async post(path, body) {
    return parse(await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
  },
  async put(path, body) {
    return parse(await fetch(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
  },
};
async function parse(r) {
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

import { mountThemePicker } from "/theme.js";

async function main() {
  mountThemePicker(document.getElementById("theme-slot"), h);
  const pages = await (await fetch("/pages.json")).json();
  const nav = document.getElementById("nav");
  const root = document.getElementById("page");
  async function show() {
    const [id, arg] = (location.hash.slice(1) || pages[0].id).split("/");
    const page = pages.find((p) => p.id === id) || pages[0];
    nav.replaceChildren(...pages.map((p) => h("a", { href: "#" + p.id, "aria-current": p.id === page.id ? "page" : false }, p.title)));
    root.replaceChildren(h("p", { class: "small" }, "Loading…"));
    try {
      const mod = await import(page.module);
      root.replaceChildren();
      await mod.render(root, api, arg ? decodeURIComponent(arg) : "");
    } catch (e) {
      root.replaceChildren(h("p", { class: "msg err" }, "Could not load this page: " + e.message));
    }
  }
  addEventListener("hashchange", show);
  show();
}
main();
