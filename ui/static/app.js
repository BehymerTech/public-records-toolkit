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

// A confidence level as a lozenge filled with the Traffic Light Protocol colours (dark capitals, the same in every theme):
// high = TLP green, medium = TLP amber, low = TLP red. Anything else is shown as plain text.
const TLP = { high: ["High", "green"], medium: ["Med", "amber"], med: ["Med", "amber"], low: ["Low", "red"] };
export function confidenceTag(level) {
  const t = TLP[String(level || "").toLowerCase()];
  if (!t) return h("span", {}, level ? `${level} confidence` : "");
  return h("span", { class: "tlp tlp-" + t[1], title: `${t[0] === "Med" ? "Medium" : t[0]} confidence`, "aria-label": `${t[0] === "Med" ? "Medium" : t[0]} confidence` }, t[0]);
}

// Turn EV-NNNN mentions in text into links to the Evidence page. Returns an array of nodes/strings for h().
export function evLinks(text) {
  return String(text ?? "").split(/(EV-\d{4})/).map((part) => /^EV-\d{4}$/.test(part) ? h("a", { href: "#evidence/" + part }, part) : part);
}

// Clickable column headers. cols: [{label, key?, cls?}]; a column without key is not sortable. state.sort / state.dir are
// sent to the server (?sort=&dir=); clicking toggles ascending, descending, then back to the default order.
export function sortHead(cols, state, reload) {
  const ths = cols.map((c) => {
    const th = h("th", { class: c.cls || "" });
    if (!c.key) { th.append(c.label); return th; }
    const btn = h("button", { class: "sortbtn", type: "button" }, c.label, h("span", { class: "arrow", "aria-hidden": "true" }));
    btn.addEventListener("click", () => {
      if (state.sort !== c.key) { state.sort = c.key; state.dir = "asc"; }
      else if (state.dir === "asc") state.dir = "desc";
      else { state.sort = ""; state.dir = ""; }
      if ("offset" in state) state.offset = 0;
      paint(); reload();
    });
    th.append(btn);
    return th;
  });
  function paint() {
    cols.forEach((c, i) => {
      if (!c.key) return;
      const on = state.sort === c.key;
      ths[i].setAttribute("aria-sort", on ? (state.dir === "desc" ? "descending" : "ascending") : "none");
      ths[i].querySelector(".arrow").textContent = on ? (state.dir === "desc" ? " ▼" : " ▲") : "";
    });
  }
  paint();
  return h("thead", {}, h("tr", {}, ths));
}

export function pager(host, state, total, size, reload) {
  const prev = h("button", { class: "secondary", disabled: state.offset === 0 }, "Previous");
  const next = h("button", { class: "secondary", disabled: state.offset + size >= total }, "Next");
  prev.addEventListener("click", () => { state.offset = Math.max(0, state.offset - size); reload(); });
  next.addEventListener("click", () => { state.offset += size; reload(); });
  host.replaceChildren(prev, next, total ? `${state.offset + 1}-${Math.min(state.offset + size, total)} of ${total}` : "");
}

export function qs(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== "" && v != null) u.set(k, v);
  const s = u.toString();
  return s ? "?" + s : "";
}

// Comments on any record: <commentsPanel(api, "action", id)> returns a section to append to a page.
// `tail` (optional) is shown after the last comment and before the comment box, so a result still waiting for review is the end of the conversation the box replies to.
export function commentsPanel(api, type, id, tail) {
  const box = h("section", { class: "comments" }), list = h("ul", { class: "runs" });
  const text = richPaste(h("textarea", { rows: 6, class: "commentbox", "aria-label": "New comment", placeholder: "Add a comment (Markdown works; formatted text is pasted as Markdown). Paste or drop an image to add it with its text read by OCR." }));
  const who = h("input", { size: 14, "aria-label": "Your name (optional)", placeholder: "your name (optional)", value: localStorage.getItem("prt-author") || "", hidden: !!window.PRT_USER });
  const msg = h("p", { class: "msg", role: "status" }), add = addBtn("Add comment", "primary");
  const pick = h("input", { type: "file", accept: "image/jpeg,image/png,image/gif,image/webp", hidden: true, "aria-label": "Add an image" });
  const addImg = addBtn("Add image");
  const title = h("h2", { class: "gap" }, "Comments");
  // The image and the text read from it: the text is the image's alt text, shown under it with a camera icon, and can be corrected.
  function imageBlock(c) {
    const src = `/api/comments/${c.id}/image`;
    const img = h("img", { src, alt: c.image_alt || "Image with no readable text", loading: "lazy", class: "commentimg" });
    const ocr = h("details", { class: "ocrtext", open: !!c.image_alt }, h("summary", {}, icon("camera"), ` Text in the image (${c.image_ocr || "read by OCR"})`),
      c.image_alt ? h("pre", { class: "ocr" }, c.image_alt) : h("p", { class: "small" }, c.image_ocr === "no OCR tool" ? "Not read: OCR (tesseract) is not installed on the server." : "No text was found in the image."));
    const fix = h("button", { class: "link", type: "button" }, "correct the text");
    fix.addEventListener("click", () => {
      const t = h("textarea", { rows: 8, class: "commentbox", "aria-label": "Text in the image" }, c.image_alt || ""), save = h("button", { class: "primary" }, "Save text");
      save.addEventListener("click", async () => { try { await api.put(`/api/comments/${c.id}/image-text`, { text: t.value }); await load(); } catch (e) { msg.className = "msg err"; msg.textContent = e.message; } });
      ocr.open = true; ocr.replaceChildren(ocr.firstChild, t, " ", save);
    });
    return h("div", { class: "commentimage" }, h("a", { href: src, target: "_blank", rel: "noopener" }, img), ocr, h("div", { class: "small" }, fix));
  }
  async function load() {
    const rows = await api.get("/api/comments" + qs({ type, id }));
    title.textContent = `Comments (${rows.length})`;
    list.replaceChildren(...rows.map((c) => {
      const edit = h("button", { class: "link" }, "edit"), del = h("button", { class: "link" }, "delete");
      const body = h("div", { class: "commentbody" }, c.body ? md(c.body) : "");
      edit.addEventListener("click", () => {
        const t = richPaste(h("textarea", { rows: 8, class: "commentbox", "aria-label": "Edit comment" }, c.body)), save = h("button", { class: "primary" }, "Save");
        save.addEventListener("click", async () => { try { await api.put("/api/comments/" + c.id, { body: t.value }); await load(); } catch (e) { msg.className = "msg err"; msg.textContent = e.message; } });
        body.replaceChildren(growable(t), save);
      });
      del.addEventListener("click", async () => { if (!c.image || await ask("Delete this comment and its image?", { ok: "Delete", tone: "no" })) { await api.del("/api/comments/" + c.id); await load(); } });
      const ai = c.kind === "ai";
      const said = [c.body || "", c.image_alt ? "Text in the image: " + c.image_alt : ""].filter(Boolean).join("\n\n");     // what the speaker reads: the comment, then any text read from its image
      const speak = said.trim() ? [speakButton(() => said, `${ai ? "AI comment" : "Comment"}${c.author && !ai ? " by " + c.author : ""}, ${c.created}`, "Read this comment aloud"), " "] : "";
      return h("li", { class: ai ? "aicomment" : c.image ? "imagecomment" : "" }, h("div", { class: "small" }, speak, ai ? [icon("robot"), " AI pass · "] : c.image ? [icon("camera"), " Image · "] : "", `${c.created}${c.updated ? " (edited " + c.updated + ")" : ""}${!ai && c.author ? " · " + c.author : ""} `, ai ? "" : [edit, " ", del]), body, c.image ? imageBlock(c) : "");
    }));
  }
  async function sendImage(file) {
    msg.className = "msg"; msg.textContent = "Adding the image and reading its text…";
    try {
      const r = await fetch("/api/comments/image" + qs({ type, id, caption: text.value.trim(), author: who.value }), { method: "POST", headers: { "Content-Type": file.type || "application/octet-stream", "X-Filename": encodeURIComponent(file.name || "pasted image") }, body: file });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || r.statusText);
      text.value = ""; msg.textContent = d.ocr === "read by OCR" ? "Image added; its text was read and is searchable." : `Image added (${d.ocr}).`; await load();
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  }
  addImg.addEventListener("click", () => pick.click());
  pick.addEventListener("change", () => { if (pick.files[0]) sendImage(pick.files[0]); pick.value = ""; });
  text.addEventListener("paste", (ev) => { const f = [...(ev.clipboardData?.files || [])].find((x) => x.type.startsWith("image/")); if (f) { ev.preventDefault(); sendImage(f); } });
  text.addEventListener("dragover", (ev) => { if ([...(ev.dataTransfer?.items || [])].some((x) => x.kind === "file")) ev.preventDefault(); });
  text.addEventListener("drop", (ev) => { const f = [...(ev.dataTransfer?.files || [])].find((x) => x.type.startsWith("image/")); if (f) { ev.preventDefault(); sendImage(f); } });
  add.addEventListener("click", async () => {
    try { await api.post("/api/comments", { target_type: type, target_id: id, body: text.value, author: who.value }); localStorage.setItem("prt-author", who.value); text.value = ""; msg.textContent = ""; await load(); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  box.append(title, list, tail || "", growable(text), h("div", {}, who, " ", add, " ", addImg, pick), msg);
  load();
  return box;
}

// Same, collapsed: loads the comments only when opened (for rows in a list).
export function commentsToggle(api, type, id) {
  const d = h("details", {}, h("summary", {}, "comments"));
  d.addEventListener("toggle", () => { if (d.open && !d.dataset.mounted) { d.dataset.mounted = "1"; d.append(commentsPanel(api, type, id)); } });
  return d;
}

// Sub-page tabs under a page: items are [segment, label]; "" is the page itself.
// The two kinds of material under Documents: the case's reports, and its CSV tables.
export const docTabs = (cur) => tabs("#documents", [["", "Documents"], ["tables", "Tables"]], cur, "Documents sections");

export function tabs(base, items, cur, label = "Sections") {
  if (SECTIONS.some((sec) => sec.tabs.some(([href]) => href === base))) return "";      // the frame's section tabs (sections.json) already show these
  return h("nav", { class: "tabs", "aria-label": label }, items.map(([k, t]) => h("a", { href: base + (k ? "/" + k : ""), "aria-current": k === cur ? "page" : false }, t)));
}

// Give each table's columns room in proportion to how much their content needs: long text gets wide columns, ids, dates and counts stay narrow.
// Runs on every table in the page, again whenever rows change. A table opts out with data-noauto.
const textLen = (cell) => {
  const c = cell.cloneNode(true);
  c.querySelectorAll("option, script, style, svg").forEach((x) => x.remove());
  let n = c.textContent.replace(/\s+/g, " ").trim().length;
  n -= [...c.querySelectorAll("select")].reduce((a, x) => a + x.textContent.replace(/\s+/g, " ").trim().length, 0);        // option lists are not content
  n -= 0.5 * [...c.querySelectorAll(".small")].reduce((a, x) => a + x.textContent.replace(/\s+/g, " ").trim().length, 0);        // secondary lines (notes, hints) count half: they should not take room from the main text
  return n + (cell.querySelector("select, textarea, input:not([type=checkbox])") ? 16 : 0) + (cell.querySelector("input[type=checkbox]") && !n ? 2 : 0);
};
const words = (cell) => Math.min(24, Math.max(0, ...cell.textContent.split(/\s+/).map((w) => w.length)));
const SAVED = "prt-cols:";
const keyOf = (t, head) => SAVED + location.hash.slice(1).split("/")[0] + ":" + head.map((th) => th.textContent.trim().slice(0, 20)).join("|");
// On a phone a wide table becomes a list of cards: one card per row, each value under its column's name (taken from the heading). Tables marked
// data-nostack, heat maps and tables without a heading stay tables (they scroll sideways).
const PHONE = matchMedia("(max-width: 700px)");
function stack(t, head) {
  t.classList.add("stack"); t.classList.remove("autosized"); t.style.minWidth = ""; t.style.tableLayout = "";
  t.querySelector(":scope > colgroup[data-auto]")?.remove(); t.dataset.autosig = "";
  const names = head.map((th) => (th.firstChild?.nodeType === 3 ? th.firstChild.textContent : th.textContent).replace(/[▲▼↑↓]/g, "").trim());
  for (const body of t.tBodies) for (const r of body.rows) {
    if (r.cells.length !== head.length) { r.classList.add("full"); continue; }
    [...r.cells].forEach((c, i) => { if (names[i]) c.dataset.label = names[i]; else c.removeAttribute("data-label"); });
  }
}
export function autoSizeTables(scope, redo = false) {
  for (const t of scope.querySelectorAll("table")) {
    if (!t.tHead || !t.tBodies.length) continue;
    const head = [...t.tHead.rows[t.tHead.rows.length - 1].cells];
    if (PHONE.matches && head.length > 2 && !t.hasAttribute("data-nostack") && !t.classList.contains("heatmap")) { stack(t, head); continue; }
    if (t.classList.contains("stack")) { t.classList.remove("stack"); redo = true; }
    if (redo) t.dataset.autosig = "";
    if (t.hasAttribute("data-noauto")) continue;
    const rows = [...t.tBodies[0].rows].slice(0, 80);
    if (head.length < 2 || !rows.length || rows.some((r) => r.cells.length !== head.length)) { if (head.length > 1 && rows.length) addGrips(t, head); continue; }    // unequal rows (colspans, empty-state rows): sized by the browser, still resizable
    const sig = rows.length + ":" + rows.reduce((a, r) => a + r.textContent.length, 0) + ":" + head.length;
    if (t.dataset.autosig !== sig) {
      t.dataset.autosig = sig;
      let saved = null;
      try { saved = JSON.parse(localStorage.getItem(keyOf(t, head)) || "null"); } catch {}
      let w;
      if (saved && saved.length === head.length) w = saved;                                                            // widths the person chose win
      else {
        w = head.map((th, i) => {
          const cells = rows.map((r) => r.cells[i]), lens = cells.map(textLen).sort((a, b) => a - b);
          const eff = Math.max(lens[Math.floor(lens.length * 0.75)] || 0, 0.5 * (lens[lens.length - 1] || 0), Math.min(textLen(th), 14));      // typical length, but a column with a few long values still gets room
          const floor = Math.max(5, Math.max(...cells.map(words), words(th)) + 1);                                          // never narrower than its longest word (no mid-word breaks)
          return Math.max(floor, Math.min(60, Math.pow(Math.max(eff, 1), 0.75) * 1.6));                                      // long text is wider, but not in proportion: a 150-character title is not 15 times an id
        });
        const sum = w.reduce((a, b) => a + b, 0); w = w.map((x) => 100 * x / sum);
        w = headingRoom(t, head, w);
      }
      setCols(t, w);
    }
    addGrips(t, head);
  }
}
// Each heading's words on one line: measure the heading as drawn (upper case, letter spacing, sort mark, padding) and give a column at least that, taken from the widest.
function headingRoom(t, head, pct) {
  const total = (t.parentElement || t).getBoundingClientRect().width || t.getBoundingClientRect().width;
  if (!total) return pct;
  const need = head.map((th) => {
    const probe = document.createElement("span"); probe.style.cssText = "position:absolute;visibility:hidden;white-space:nowrap;";
    probe.textContent = th.textContent.trim().split(/\s+/).sort((a, b) => b.length - a.length)[0] || "";          // the longest word must fit; several words may wrap between them
    th.append(probe); const px = probe.getBoundingClientRect().width; probe.remove();
    const cs = getComputedStyle(th);
    return 100 * (px + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight) + 16) / total;                      // 16: the sort mark and a little air
  });
  const out = [...pct];
  for (let i = 0; i < out.length; i++) {
    const short = need[i] - out[i];
    if (short <= 0) continue;
    const j = out.reduce((best, x, k) => (x - need[k] > out[best] - need[best] ? k : best), 0);                      // the column with the most room to spare
    const give = Math.min(short, Math.max(0, out[j] - need[j]));
    out[i] += give; out[j] -= give;
  }
  return out;
}
function setCols(t, pct) {
  let col = t.querySelector(":scope > colgroup[data-auto]");
  if (!col) { col = document.createElement("colgroup"); col.dataset.auto = "1"; t.prepend(col); }
  col.replaceChildren(...pct.map((x) => { const c = document.createElement("col"); c.style.width = x.toFixed(2) + "%"; return c; }));
  t.style.minWidth = pct.length * 72 + "px";
  t.classList.add("autosized");
}
// Drag the right edge of a column heading to resize it on the fly (the next column gives or takes the room). The choice is remembered per page and table;
// double-click an edge to go back to automatic widths.
function addGrips(t, head) {
  head.forEach((th, i) => {
    if (i === head.length - 1 || th.querySelector(":scope > .colgrip")) return;
    th.classList.add("rz");
    const g = document.createElement("span"); g.className = "colgrip"; g.title = "Drag to resize this column; double-click for automatic widths"; g.setAttribute("aria-hidden", "true");
    g.addEventListener("pointerdown", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      if (!t.querySelector(":scope > colgroup[data-auto]")) { t.style.tableLayout = "fixed"; setCols(t, head.map((h) => 100 * h.getBoundingClientRect().width / t.getBoundingClientRect().width)); }
      const cols = [...t.querySelectorAll(":scope > colgroup[data-auto] > col")], total = t.getBoundingClientRect().width;
      const start = cols.map((c) => parseFloat(c.style.width)), x0 = ev.clientX, minPct = 100 * 40 / total, pair = start[i] + start[i + 1];
      g.setPointerCapture(ev.pointerId); g.classList.add("on");
      const move = (e) => { const left = Math.min(pair - minPct, Math.max(minPct, start[i] + 100 * (e.clientX - x0) / total)); cols[i].style.width = left.toFixed(2) + "%"; cols[i + 1].style.width = (pair - left).toFixed(2) + "%"; };
      const up = () => {
        g.classList.remove("on"); g.removeEventListener("pointermove", move); g.removeEventListener("pointerup", up);
        try { localStorage.setItem(keyOf(t, head), JSON.stringify(cols.map((c) => parseFloat(c.style.width)))); } catch {}
      };
      g.addEventListener("pointermove", move); g.addEventListener("pointerup", up);
    });
    g.addEventListener("dblclick", () => { try { localStorage.removeItem(keyOf(t, head)); } catch {} t.dataset.autosig = ""; autoSizeTables(t.parentElement); });
    th.append(g);
  });
}
// Small screens: the menu (pages, theme, sign out) folds into a tray behind a menu button; it closes on a page change, the shade, or Escape.
const NARROW = matchMedia("(max-width: 820px)");
function closeTray() {
  const b = document.getElementById("navtoggle");
  if (!b) return;
  document.body.classList.remove("navopen"); b.setAttribute("aria-expanded", "false"); b.setAttribute("aria-label", "Open the menu");
  b.replaceChildren(icon("menu", 22)); document.getElementById("navshade").hidden = true;
}
function navTray() {
  const b = document.getElementById("navtoggle"), shade = document.getElementById("navshade");
  if (!b) return;
  b.replaceChildren(icon("menu", 22));
  b.addEventListener("click", () => {
    if (document.body.classList.contains("navopen")) { closeTray(); return; }
    document.body.classList.add("navopen"); b.setAttribute("aria-expanded", "true"); b.setAttribute("aria-label", "Close the menu");
    b.replaceChildren(icon("close", 22)); shade.hidden = false;
    document.querySelector('#nav a[aria-current="page"]')?.focus();
  });
  shade.addEventListener("click", closeTray);
  addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("navopen")) { closeTray(); b.focus(); } });
  NARROW.addEventListener("change", () => { closeTray(); autoSizeTables(document.getElementById("page"), true); });
}

// On a phone a page's filter bar folds behind one button, so the list starts on the first screen. The button says how many filters are set.
function foldFilters(root) {
  for (const f of root.querySelectorAll(".filters:not(.nofold)")) {
    if (f.previousElementSibling?.classList.contains("filtertoggle")) continue;
    const b = document.createElement("button");
    b.type = "button"; b.className = "secondary filtertoggle"; b.setAttribute("aria-expanded", "false");
    const fields = () => [...f.querySelectorAll("select, input")].filter((x) => x.type !== "button" && x.type !== "submit");
    const val = (x) => (x.type === "checkbox" || x.type === "radio" ? x.checked : x.value);
    const start = new Map(fields().map((x) => [x, val(x)]));                // the page's own starting filters do not count as "set"
    const label = () => {
      const set = fields().filter((x) => start.has(x) && val(x) !== start.get(x)).length;
      b.textContent = (f.classList.contains("unfolded") ? "Hide filters" : "Filters") + (set ? ` (${set} changed)` : "");
    };
    b.addEventListener("click", () => { const open = f.classList.toggle("unfolded"); b.setAttribute("aria-expanded", String(open)); label(); });
    f.addEventListener("change", label);
    f.before(b); label();
  }
}
function watchTables(root) {
  let timer;
  new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(() => { autoSizeTables(root); foldFilters(root); }, 60); }).observe(root, { childList: true, subtree: true });
}

export const api = {
  async get(path) { return parse(await fetch(path)); },
  async post(path, body) {
    return parse(await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
  },
  async del(path) { return parse(await fetch(path, { method: "DELETE" })); },
  async put(path, body) {
    return parse(await fetch(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
  },
};
async function parse(r) {
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && data.login_required) { location.reload(); return data; }                                  // the session ended: back to the sign-in page
  if (!r.ok) { const e = new Error(data.error || `HTTP ${r.status}`); e.data = data; throw e; }
  return data;
}

import { render as renderMd } from "/markdown.js";
import { richPaste, growable } from "/htmlmd.js";
import { speakButton } from "/speak.js";                                  // circular with speak.js, safe: both only call each other at run time
export { richPaste, growable };
// Free text that people or the AI write as Markdown: built from DOM nodes (never innerHTML), links open in a new tab, nothing else can inject markup.
export function md(text, cls = "") { const d = h("div", { class: ("md " + cls).trim() }); d.append(renderMd(String(text ?? ""), { resolve: (href) => /^https?:/i.test(href) ? { href, external: true } : null })); return d; }
import { mountThemePicker } from "/theme.js";
import { startNotifications, stopThisDevice } from "/notify.js";

// ---- sections: the menu (sections.json). Each section is a set of tabs, and each tab is an existing page address, so no address changed.
let SECTIONS = [];
const segs = (hash) => hash.replace(/^#/, "").split("/").filter(Boolean);
// The tab an address belongs to: the tab whose address is the longest leading part of it (#entities/<id> is under Entities, #documents/tables/x under Tables).
export function placeOf(hash) {
  const a = segs(hash);
  let best = null;
  for (const sec of SECTIONS) for (const [href, label] of sec.tabs) {
    const b = segs(href);
    if (b.length <= a.length && b.every((x, i) => x === a[i]) && (!best || b.length > best.depth)) best = { sec, href, label, depth: b.length };
  }
  return best && { ...best, deeper: a.length > best.depth && best.sec.id !== "search" && !(best.sec.id === "triage" && a.length === 2 && !/^[0-9a-f-]{36}$/.test(a[1]) && !a[1].startsWith("ref:")) };
}
function sectionBar(place) {
  const bar = document.getElementById("sectionbar");
  if (!bar) return;
  if (!place) { bar.replaceChildren(); return; }
  const { sec, href, label, deeper } = place;
  const crumbs = deeper ? h("p", { class: "crumbs small" }, h("a", { href: sec.tabs[0][0] }, sec.title), " › ", h("a", { href }, label), " ›") : "";
  bar.replaceChildren(sec.tabs.length > 1 ? h("nav", { class: "tabs sectiontabs", "aria-label": sec.title + " sections" },
    sec.tabs.map(([t, l]) => h("a", { href: t, "aria-current": t === href ? "page" : false }, l))) : "", crumbs);
  const row = bar.querySelector(".sectiontabs"), on = row?.querySelector('[aria-current="page"]');
  if (on) row.scrollLeft = on.offsetLeft - (row.clientWidth - on.offsetWidth) / 2;                  // on a phone the tab you are on is always in view
}
// The search box in the header: Enter searches the case's text; while typing it offers records to jump to (entities, evidence, Triage tasks).
function headerSearch() {
  const slot = document.getElementById("headsearch");
  if (!slot) return;
  const q = h("input", { type: "search", id: "hs-q", placeholder: "Search the case", "aria-label": "Search the case", autocomplete: "off", role: "combobox", "aria-expanded": "false", "aria-controls": "hs-list", "aria-autocomplete": "list" });
  const list = h("ul", { id: "hs-list", class: "hslist", role: "listbox", hidden: true });
  const form = h("form", { class: "headsearch", role: "search" }, icon("search", 16), q, list);
  let timer, seq = 0, active = -1;
  const close = () => { list.hidden = true; q.setAttribute("aria-expanded", "false"); active = -1; };
  const items = () => [...list.querySelectorAll("a")];
  const mark = () => items().forEach((a, i) => { a.setAttribute("aria-selected", String(i === active)); if (i === active) q.setAttribute("aria-activedescendant", a.id); });
  async function suggest() {
    const v = q.value.trim(), me = ++seq;
    if (v.length < 2) { close(); return; }
    const evId = /^ev-?\d{1,4}$/i.test(v) ? "EV-" + v.replace(/\D/g, "").padStart(4, "0") : "";
    // records first, people before businesses before social accounts; each looked up on its own (best match first: sort=match) so a big list of people cannot crowd out the others
    const ent = (type, n) => api.get("/api/entities" + qs({ q: v, type, limit: 25, sort: "match" })).then((d) => (d.rows || []).slice(0, n)).catch(() => []);
    const [people, biz, social, places, acts, evs] = await Promise.all([ent("Person", 5), ent("Business", 3), ent("Social", 3), ent("Address", 2),
      api.get("/api/actions" + qs({ q: v })).catch(() => ({})), api.get("/api/evidence" + qs({ q: v, limit: 3 })).catch(() => ({}))]);
    if (me !== seq) return;
    const groups = [];
    const entRow = (e) => ["#entities/" + e.id, e.name, [e.state_id, e.same_name > 1 && !e.state_id ? "same name as another" : ""].filter(Boolean).join(" · ")];
    if (evId) groups.push(["Evidence", [["#evidence/" + evId, evId, "open this item"]]]);
    for (const [label, rows] of [["People", people], ["Businesses", biz], ["Social accounts", social]]) if (rows.length) groups.push([label, rows.map(entRow)]);
    const ev = (evs.rows || []).filter((e) => e.ev_id !== evId).map((e) => ["#evidence/" + e.ev_id, `${e.ev_id}: ${e.title}`, ""]);
    if (ev.length) groups.push(["Evidence", ev]);
    const tasks = (acts.rows || []).slice(0, 3).map((a) => ["#triage/" + a.id, `${a.ref}: ${a.title}`, a.status || ""]);
    if (tasks.length) groups.push(["Triage", tasks]);
    if (places.length) groups.push(["Addresses", places.map(entRow)]);
    groups.push(["", [["#search/" + encodeURIComponent(v), `Search all text for "${v}"`, "evidence and comments"]]]);
    let i = 0;
    list.replaceChildren(...groups.flatMap(([label, rows]) => [label ? h("li", { role: "presentation", class: "hsgroup" }, label) : "",
      ...rows.map(([href, text, kind]) => h("li", { role: "presentation" }, h("a", { href, id: "hs-" + i++, role: "option", "aria-selected": "false" }, h("span", {}, text), kind ? h("span", { class: "small" }, kind) : "")))]));
    list.hidden = false; q.setAttribute("aria-expanded", "true"); active = -1;
    keepOnScreen();
  }
  // the list hangs from the right edge of the box; on a narrow window it is moved right so it never runs off the left side of the page
  function keepOnScreen() {
    list.style.transform = "";
    const r = list.getBoundingClientRect();
    if (r.left < 8) list.style.transform = `translateX(${8 - r.left}px)`;
  }
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(suggest, 250); });
  q.addEventListener("keydown", (e) => {
    const n = items().length;
    if (e.key === "ArrowDown" && n) { e.preventDefault(); active = (active + 1) % n; mark(); }
    else if (e.key === "ArrowUp" && n) { e.preventDefault(); active = (active - 1 + n) % n; mark(); }
    else if (e.key === "Escape") close();
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const pick = items()[active], v = q.value.trim();
    if (pick) location.hash = pick.getAttribute("href"); else if (v) location.hash = "#search/" + encodeURIComponent(v);
    close(); q.blur();
  });
  list.addEventListener("click", () => { close(); q.value = ""; });
  form.addEventListener("focusout", (e) => { if (!form.contains(e.relatedTarget)) setTimeout(close, 150); });
  slot.replaceChildren(form);
}
import { icon } from "/icons.js";
import { ask } from "/ask.js";
import { startFind } from "/find.js";
import { addBtn, addPanel } from "/add.js";                                 // circular with add.js, safe for the same reason

// The account button (a person) in the header: who is signed in, the theme, sign out. In the phone's menu its contents are simply listed.
function accountMenu() {
  const box = document.getElementById("account"), b = document.getElementById("acctbtn");
  if (!b) return;
  b.replaceChildren(icon("person", 20));
  const set = (on) => { box.classList.toggle("open", on); b.setAttribute("aria-expanded", String(on)); };
  b.addEventListener("click", () => set(!box.classList.contains("open")));
  document.addEventListener("click", (e) => { if (!box.contains(e.target)) set(false); });
  box.addEventListener("keydown", (e) => { if (e.key === "Escape" && box.classList.contains("open")) { set(false); b.focus(); } });
}

async function gate() {
  // Who is signed in? With no accounts the app is open (and offers to set one up); with accounts, nothing loads until someone signs in.
  const me = await fetch("/api/auth/me").then((r) => r.json()).catch(() => ({}));
  window.PRT_USER = me.user || null;
  if (me.user || (!me.login_required && !me.setup_needed) || (me.setup_needed && sessionStorage.getItem("prt-no-login"))) return me;
  const page = document.getElementById("page"); document.getElementById("nav").replaceChildren();
  const setup = !!me.setup_needed;
  const user = h("input", { id: "lg-user", autocomplete: "username", autofocus: true }), pass = h("input", { id: "lg-pass", type: "password", autocomplete: setup ? "new-password" : "current-password" });
  const disp = h("input", { id: "lg-disp", autocomplete: "name" }), msg = h("p", { class: "msg", role: "status" });
  const go = h("button", { class: "primary", type: "submit" }, setup ? "Create the first account" : "Sign in");
  const form = h("form", { class: "card login" }, h("h2", {}, setup ? "Set up login" : "Sign in"),
    setup ? h("p", { class: "small" }, "No one can sign in yet, so the app is open to anyone who can reach it. Create the first account (an administrator). Comments and history written so far will be attributed to it. Passwords are at least 10 characters.") : "",
    h("label", { for: "lg-user" }, "Username"), user, setup ? [h("label", { for: "lg-disp" }, "Name shown"), disp] : "", h("label", { for: "lg-pass" }, "Password"), pass, h("div", {}, go), msg);
  if (setup) { const skip = h("button", { type: "button", class: "link" }, "Continue without login for now"); skip.addEventListener("click", () => { sessionStorage.setItem("prt-no-login", "1"); location.reload(); }); form.append(skip); }
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); go.disabled = true; msg.className = "msg"; msg.textContent = "";
    const r = await fetch(setup ? "/api/auth/setup" : "/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: user.value, password: pass.value, display: disp.value }) });
    const d = await r.json().catch(() => ({}));
    if (r.ok) { location.reload(); return; }
    go.disabled = false; msg.className = "msg err"; msg.textContent = d.error || "could not sign in";
  });
  page.replaceChildren(form);
  return null;
}

async function main() {
  mountThemePicker(document.getElementById("theme-slot"), h); accountMenu();
  if (!(await gate())) return;
  if (window.PRT_USER) {
    const slot = document.getElementById("theme-slot");
    const out = h("button", { class: "secondary", type: "button" }, "Sign out");
    out.addEventListener("click", async () => { await stopThisDevice(api); await fetch("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); location.reload(); });
    slot.before(h("div", { class: "whoami" }, h("strong", {}, window.PRT_USER.display || window.PRT_USER.username), h("span", { class: "small" }, window.PRT_USER.role))); slot.after(out);
  }
  watchTables(document.getElementById("page"));
  navTray();
  const pages = await (await fetch("/pages.json")).json();
  SECTIONS = await (await fetch("/sections.json")).json();
  headerSearch();
  startNotifications(api);
  startFind();
  const nav = document.getElementById("nav");
  const root = document.getElementById("page");
  async function show() {
    const [id0, ...restSeg] = (location.hash.slice(1) || pages[0].id).split("/"), arg = restSeg.join("/");
    if (id0 === "actions") { location.replace("#triage" + (arg ? "/" + arg : "")); return; }                           // the page was called Actions; old links still work
    if (id0 === "connectors") { location.replace("#workflows/connectors" + (arg ? "/" + arg : "")); return; }     // Connectors is a sub-page of Workflows
    if (id0 === "settings" && arg === "browser") { location.replace("#workflows/browser"); return; }                  // Browser capture moved to Workflows
    if (id0 === "activity" || (id0 === "settings" && arg === "activity")) { location.replace("#settings/logs"); return; }   // the Activity Log is now the Logs tab under Settings
    if (id0 === "tables") { location.replace("#documents/tables" + (arg ? "/" + arg : "")); return; }                  // Tables is a sub-page of Documents
    if (id0 === "board-notes") { location.replace("#boards/notes"); return; }                // Board notes now lives under Boards
    if (id0 === "people") { location.replace("#entities" + (arg ? "/" + arg : "")); return; }   // the page was called People; old links still work
    const page = pages.find((p) => p.id === id0) || pages[0];
    // the menu: the sections (sections.json), each a labeled link to its first tab; Help and Settings as icons at the end
    const place = placeOf(location.hash || "#" + page.id);
    const link = (sec) => h("a", { href: sec.tabs[0][0], "aria-current": place?.sec === sec ? "page" : false, title: sec.title, class: sec.menu === "utility" ? "hicon" : "" },
      icon(sec.icon, sec.menu === "utility" ? 20 : 18), h("span", { class: "navlabel" }, sec.title));
    nav.replaceChildren(...SECTIONS.filter((x) => x.menu !== false && x.menu !== "utility").map(link));
    document.getElementById("navutil").replaceChildren(...SECTIONS.filter((x) => x.menu === "utility").map(link));
    sectionBar(place);
    document.getElementById("navcurrent").replaceChildren(icon(place?.sec.icon || page.icon || page.id, 16), " " + (place ? place.sec.title : page.title));
    closeTray();
    root.replaceChildren(h("p", { class: "small" }, "Loading…"));
    try {
      const mod = await import(page.module);
      root.replaceChildren(); root.className = "";
      await mod.render(root, api, arg ? decodeURIComponent(arg) : "");
      // a page that is one tab of a section is titled by its tab (Tables, not Documents)
      const title = place && !place.deeper && place.sec.id !== "triage" && place.sec.tabs.length > 1 && root.querySelector(":scope > h2");
      if (title && !title.children.length) title.textContent = place.label;
    } catch (e) {
      root.replaceChildren(h("p", { class: "msg err" }, "Could not load this page: " + e.message));
    }
  }
  addEventListener("hashchange", show);
  show();
}
main();

// Case rules on one record (datastore/caserules.py): a notice under the record's title saying how it may be handled, and a way to add one.
// type: entity | evidence | finding | table. Rules are kept and changed on the Case rules page.
export function rulesBanner(api, type, id) {
  const box = h("div", { class: "caserules" });
  const KINDS = { entity: ["internal_only", "counsel_first", "ask_first", "rumor"], evidence: ["internal_only", "reference_only", "counsel_first", "ask_first", "rumor"], finding: ["internal_only", "counsel_first", "ask_first", "rumor"], table: ["internal_only"] }[type] || [];
  const NAMES = { internal_only: "internal only", reference_only: "reference only", counsel_first: "counsel first", ask_first: "ask first", rumor: "rumor" };
  async function draw() {
    const d = await api.get("/api/caserules/for" + qs({ type, id })).catch(() => ({ rules: [] }));
    const add = addPanel("Add a case rule");
    const kind = h("select", { "aria-label": "Rule" }, KINDS.map((k) => h("option", { value: k }, NAMES[k]))), label = h("input", { size: 24, placeholder: "short label, e.g. possibly sealed", "aria-label": "Label" }),
      note = h("input", { size: 36, placeholder: "why, and who decided", "aria-label": "Why" }), go = addBtn("Add rule"), msg = h("span", { class: "small", role: "status" });
    go.addEventListener("click", async () => { try { await api.post("/api/caserules", { kind: kind.value, target_type: type, target_id: id, label: label.value, note: note.value }); draw(); } catch (e) { msg.textContent = e.message; } });
    add.lastChild.append(h("div", { class: "bulkbar" }, kind, label, note, go, msg));
    box.replaceChildren(...d.rules.map((r) => h("p", { class: "notice rule-" + r.kind }, h("strong", {}, "Case rule: " + (r.label || NAMES[r.kind] || r.kind)), ` (${r.text}${r.via === "link" ? ", on a connection of this record" : ""})`, r.note ? h("span", { class: "small" }, " · " + r.note) : "", " ", h("a", { class: "small", href: "#caserules" }, "manage"))), KINDS.length ? add : "");
  }
  draw();
  return box;
}
