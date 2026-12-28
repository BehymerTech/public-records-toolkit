// Find in page. An app opened from the Home Screen of an iPhone or iPad has no "Find on Page" and ignores Cmd+F, and a page cannot turn either on, so
// the site brings its own: a button in the header and Cmd+F / Ctrl+F. Where the browser has its own find, that one is left alone.
import { h } from "/app.js";
import { icon } from "/icons.js";

const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "TEXTAREA", "SELECT", "SVG", "IFRAME", "INPUT", "BUTTON"]);
const MAX = 2000;                                 // matches marked at most; the count then says "2000+"
const root = () => document.getElementById("page");
export const needsFind = () => navigator.standalone === true || (matchMedia("(display-mode: standalone)").matches && matchMedia("(pointer: coarse)").matches);

// Letters compared without case, accents or curly quotes. One character in, one out, so places in the folded text are places in the page.
function fold(s) {
  let out = "";
  for (const c of s) {
    const f = /\s/.test(c) ? " " : /[\u2018\u2019]/.test(c) ? "'" : /[\u201c\u201d]/.test(c) ? '"' : /[\u2010-\u2015]/.test(c) ? "-" : c.normalize("NFD")[0].toLowerCase();
    out += f.length === c.length ? f : c;
  }
  return out;
}
// The page's text as one string, with where each piece came from. A block's end is a line break, so a match never runs from one cell or paragraph into the next.
function readPage() {
  let text = "";
  const parts = [], frames = root().querySelectorAll("iframe").length;
  (function walk(el) {
    for (const n of el.childNodes) {
      if (n.nodeType === 3) { if (n.data) { parts.push({ node: n, at: text.length }); text += fold(n.data); } continue; }
      if (n.nodeType !== 1 || n.hidden || (SKIP.has(n.tagName.toUpperCase()) && !(n.tagName === "BUTTON" && n.textContent.length > 3))) continue;
      const d = getComputedStyle(n).display;
      if (d === "none") continue;
      const block = !d.startsWith("inline") && d !== "contents";
      if (block || n.tagName === "BR") text += "\n";
      walk(n);
      if (block) text += "\n";
    }
  })(root());
  return { text, parts, frames };
}
function search(words) {
  const { text, parts, frames } = readPage(), q = fold(words).replace(/ +/g, " ").trim(), found = [];
  if (!q) return { found, frames };
  const rx = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/ /g, " +"), "g");
  let p = 0, m;
  while (found.length < MAX && (m = rx.exec(text))) {
    const a = m.index, b = a + m[0].length;
    while (p + 1 < parts.length && parts[p + 1].at <= a) p++;
    let e = p;
    while (e + 1 < parts.length && parts[e + 1].at < b) e++;
    const r = document.createRange();
    r.setStart(parts[p].node, a - parts[p].at); r.setEnd(parts[e].node, b - parts[e].at);
    found.push(r);
  }
  return { found, frames };
}

let bar = null, box, count, found = [], now = -1, timer, watch;
const marks = () => globalThis.CSS?.highlights && globalThis.Highlight;
function paint() {
  if (marks()) {
    CSS.highlights.set("find", new Highlight(...found));
    CSS.highlights.set("find-now", new Highlight(...(found[now] ? [found[now]] : [])));
  } else if (found[now]) { const s = getSelection(); s.removeAllRanges(); s.addRange(found[now]); }       // older iOS: the current match is selected instead
}
// Bring a match into view: open whatever is folded around it, then scroll each box it sits in, then the page (the header and bar cover the top).
function reveal(r) {
  const start = r.startContainer.parentElement;
  for (let e = start; e && e !== root(); e = e.parentElement) if (e.tagName === "DETAILS" && !e.open && !start.closest("summary")?.parentElement?.isSameNode(e)) e.open = true;
  for (let e = start; e && e !== root().parentElement; e = e.parentElement) {
    const o = getComputedStyle(e), a = r.getBoundingClientRect(), b = e.getBoundingClientRect();
    if (/auto|scroll/.test(o.overflowY) && e.scrollHeight > e.clientHeight + 1) e.scrollTop += a.top - b.top - e.clientHeight / 2;
    if (/auto|scroll/.test(o.overflowX) && e.scrollWidth > e.clientWidth + 1 && (a.left < b.left || a.right > b.right)) e.scrollLeft += a.left - b.left - 40;
  }
  const a = r.getBoundingClientRect(), top = bar.getBoundingClientRect().bottom + 20;
  if (a.top < top || a.bottom > innerHeight * 0.55) scrollBy(0, a.top - Math.max(top, innerHeight * 0.3));            // the upper part of the screen: the keyboard covers the rest
}
function say(frames) {
  const n = found.length;
  count.textContent = !box.value.trim() ? "" : (n ? `${now + 1} of ${n}${n >= MAX ? "+" : ""}` : "No matches") + (frames ? " (the document in the frame is not searched)" : "");
}
function run(keep) {
  const old = now, r = search(box.value);
  found = r.found; now = found.length ? (keep ? Math.min(Math.max(old, 0), found.length - 1) : Math.max(0, found.findIndex((x) => x.getBoundingClientRect().bottom > bar.getBoundingClientRect().bottom))) : -1;
  paint(); say(r.frames);
  if (!keep && found[now]) { reveal(found[now]); paint(); }
}
function step(d) {
  if (!found.length) return;
  now = (now + d + found.length) % found.length;
  reveal(found[now]); paint(); say(root().querySelectorAll("iframe").length);
}
export function closeFind() {
  if (!bar) return;
  watch.disconnect(); clearTimeout(timer); bar.remove(); bar = null; found = []; now = -1;
  if (marks()) { CSS.highlights.delete("find"); CSS.highlights.delete("find-now"); }
  document.getElementById("findbtn")?.focus();
}
export function openFind() {
  if (bar) { box.focus(); box.select(); return; }
  const b = (name, label, fn) => { const x = h("button", { class: "secondary", type: "button", "aria-label": label, title: label }, icon(name, 18)); x.addEventListener("click", fn); return x; };
  box = h("input", { type: "search", id: "find-q", placeholder: "Find in this page", "aria-label": "Find in this page", autocomplete: "off", autocapitalize: "none", spellcheck: "false", enterkeyhint: "search" });
  count = h("span", { class: "small", role: "status" });
  bar = h("div", { class: "findbar", role: "search", "aria-label": "Find in this page" }, box, count, b("up", "Previous match", () => step(-1)), b("down", "Next match", () => step(1)), b("close", "Close find", closeFind));
  box.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => run(false), 200); });
  bar.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target === box) { e.preventDefault(); clearTimeout(timer); found.length ? step(e.shiftKey ? -1 : 1) : run(false); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeFind(); }
  });
  document.querySelector("header").append(bar);
  watch = new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(() => run(true), 300); });       // the page changed (a list loaded, another page opened): search again
  watch.observe(root(), { childList: true, subtree: true, characterData: true });
  box.focus();
}
export function startFind(always = false) {
  if (!always && !needsFind()) return;
  const slot = document.getElementById("bell");
  const btn = h("button", { type: "button", id: "findbtn", class: "hicon", "aria-label": "Find in this page", title: "Find in this page" }, icon("find", 20));
  btn.addEventListener("click", () => (bar ? closeFind() : openFind()));                          // straight from the press: iPhones open the keyboard only then
  slot.before(btn);
  addEventListener("keydown", (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === "f" && !e.shiftKey) { e.preventDefault(); openFind(); }
    if (k === "g" && bar) { e.preventDefault(); step(e.shiftKey ? -1 : 1); }
  });
}
