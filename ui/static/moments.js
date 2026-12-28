// Moments in a recording: citations of a time ("EV-0001 at 1:05:12") become links that open the recording there, and a timed transcript is shown line by line,
// each time a button that plays from it. The address is #evidence/EV-0001@1:05:12, with ~<file id or part of its name> when the item holds several recordings.
import { h } from "/app.js";

const LEAD = 3;                       // seconds of run-up: a transcript's time is the start of a passage, and machine times are a little late or early
// "EV-0001 at 1:05:12", "EV-0001@1:05", "EV-0001, 1:05:12", "EV-0001 (1:05:12)", and with the recording named: "EV-0001 [part of the file name] at 1:05:12". Never a time of day (3:00 p.m.).
const CITE = /EV-\d{4}(?:\s?\[([^\]\n]{1,120})\])?(?:(?:\s+at\s+(?:about\s+)?|\s?@\s?)(\d{1,2}(?::\d{2}){1,2})|(?:,\s*|\s*\()(\d{1,2}:\d{2}:\d{2}))(?!\s?[ap]\.?m\b)(?![\d:])|EV-\d{4}/gi;
const LINE = /^\[(\d{1,2}(?::\d{2}){1,2})\]\s?(.*)$/;

export const seconds = (t) => String(t).split(":").reduce((n, x) => n * 60 + Number(x), 0);
export const clock = (s) => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };
export const momentHref = (ev, at, file = "") => `#evidence/${ev}@${at}${file ? "~" + encodeURIComponent(file) : ""}`;
export function parseArg(arg) {       // the part of the address after #evidence/
  const m = String(arg).match(/^(EV-\d{4})(?:@(\d{1,2}(?::\d{2}){1,2}))?(?:~(.+))?$/);
  return m && { id: m[1], at: m[2] ? seconds(m[2]) : null, file: m[3] || "" };
}

// Text with its evidence citations as links: an array of nodes and strings for h().
export function cites(text) {
  const s = String(text ?? ""), out = []; let last = 0;
  for (const m of s.matchAll(CITE)) {
    if (m.index > last) out.push(s.slice(last, m.index));
    const ev = m[0].slice(0, 7).toUpperCase(), at = m[2] || m[3];
    let label = m[0]; const open = m[3] && label.includes("(");          // "EV-0001 (1:05:12)": the closing bracket stays outside, so keep both out of the link
    if (open) out.push(h("a", { href: "#evidence/" + ev }, ev), " (", h("a", { href: momentHref(ev, at, m[1]), title: "Open the recording at " + at }, at));
    else out.push(h("a", at ? { href: momentHref(ev, at, m[1]), title: "Open the recording at " + at } : { href: "#evidence/" + ev }, label));
    last = m.index + m[0].length;
  }
  if (last < s.length || !out.length) out.push(s.slice(last));
  return out;
}

// The same inside something already drawn (rendered Markdown): links, code and quoted source are left alone.
export function linkCites(root) {
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), found = [];
  while (walk.nextNode()) if (/EV-\d{4}/i.test(walk.currentNode.data) && !walk.currentNode.parentElement?.closest("a,code,pre")) found.push(walk.currentNode);
  for (const n of found) n.replaceWith(...cites(n.data));
  return root;
}

export async function copyText(text) {                // the site is often opened over plain http, where navigator.clipboard does not exist
  if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
  let done = false;
  const on = (ev) => { ev.clipboardData.setData("text/plain", text); ev.preventDefault(); done = true; };
  document.addEventListener("copy", on, { once: true });
  try { document.execCommand("copy"); } finally { document.removeEventListener("copy", on); }
  return done;
}

const stem = (p) => p.split("/").pop().replace(/\.[a-z0-9]+$/i, "");
// Pair each recording with its transcript, by file name (or the only one of each). Returns [{ media, text }]; either may be missing.
export function pairs(files, isMedia) {
  const media = files.filter((f) => f.role === "original" && isMedia(f.path)), texts = files.filter((f) => f.timed);
  const free = new Set(texts), out = media.map((m) => {
    const t = texts.find((x) => free.has(x) && (x.text_of === m.path || x.text_of === m.id || stem(x.path).replace(/-transcript$/, "") === stem(m.path)));
    if (t) free.delete(t);
    return { media: m, text: t || null };
  });
  if (out.length === 1 && !out[0].text && free.size === 1) { out[0].text = [...free][0]; free.clear(); }
  return [...out, ...[...free].map((text) => ({ media: null, text }))];
}
// Which pair an address means: by file id, or by part of a file's name; the only one when there is just one; null when it cannot be told.
export function pick(all, file) {
  if (!file) return all.length === 1 ? all[0] : null;
  const f = file.toLowerCase(), hit = all.filter((p) => [p.media, p.text].some((x) => x && (x.id === file || x.path.split("/").pop().toLowerCase().includes(f))));
  return hit.length === 1 ? hit[0] : null;
}

// The public page of a recording that is not on file, at a time. Only YouTube addresses take one.
export function onlineAt(url, s) {
  const m = String(url || "").match(/^https:\/\/(?:www\.|m\.)?(?:youtube\.com\/watch\?(?:[^#\s]*&)?v=|youtu\.be\/)([\w-]{11})(?![\w-])/);
  return m ? `https://www.youtube.com/watch?v=${m[1]}&t=${Math.max(0, Math.floor(s) - LEAD)}s` : "";
}

export function seek(el, s, play) {
  const go = () => { el.currentTime = Math.max(0, s - LEAD); if (play) el.play().catch(() => {}); };
  if (el.readyState >= 1) go(); else { el.addEventListener("loadedmetadata", go, { once: true }); el.preload = "metadata"; }
}

// A transcript line by line. el: the player it belongs to (null when the recording is not on file); url: where it can be watched online.
export function transcript(ev, file, text, { el = null, url = "", several = false } = {}) {
  const rows = [], head = [], msg = h("p", { class: "msg", role: "status" }), list = h("ol", { class: "transcript" });
  for (const line of String(text).split("\n")) {
    const m = line.match(LINE);
    if (m) rows.push({ s: seconds(m[1]), t: m[1], words: [m[2]] });
    else if (line.trim()) (rows.length ? rows[rows.length - 1].words : head).push(line.trim());
  }
  const at = (r) => momentHref(ev, clock(r.s), several ? file.id : "");
  let now = null;
  const mark = (r) => { if (now === r) return; now?.li.removeAttribute("aria-current"); now = r; r?.li.setAttribute("aria-current", "true"); };
  for (const r of rows) {
    const online = el ? "" : onlineAt(url, r.s);
    const time = el ? h("button", { type: "button", class: "link", title: "Play from " + r.t }, clock(r.s))
      : online ? h("a", { href: online, target: "_blank", rel: "noopener noreferrer", title: "Watch online from " + r.t }, clock(r.s)) : h("span", {}, clock(r.s));
    if (el) time.addEventListener("click", () => { mark(r); history.replaceState(null, "", at(r)); seek(el, r.s, true); });
    const copy = h("button", { type: "button", class: "link copy", "aria-label": "Copy a link to " + clock(r.s) }, "copy link");
    copy.addEventListener("click", async () => {
      const link = location.origin + location.pathname + at(r);
      const ok = await copyText(link).catch(() => false);
      msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = ok ? `Link to ${clock(r.s)} copied.` : "Could not copy. The link is " + link;
    });
    r.li = h("li", {}, time, h("span", { class: "words" }, r.words.join(" ")), copy);
    r.li.addEventListener("click", (e) => { if (!e.target.closest("button,a") && !String(getSelection())) mark(r); });
  }
  list.append(...rows.map((r) => r.li));
  const lineAt = (s) => { let hit = rows[0] || null; for (const r of rows) { if (r.s > s) break; hit = r; } return hit; };
  if (el) el.addEventListener("timeupdate", () => { if (!el.paused) mark(lineAt(el.currentTime)); });      // the line being spoken, while it plays
  const box = h("div", {}, head.length ? h("p", { class: "small" }, head.join(" ")) : "", msg, list);
  return { box, show(s) { const r = lineAt(s); if (!r) return; mark(r); list.scrollTop = r.li.offsetTop - list.offsetTop - list.clientHeight / 3; } };
}
