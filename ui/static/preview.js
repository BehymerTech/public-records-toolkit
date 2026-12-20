// In-page file preview: PDFs and images in the page, audio and video in the browser's own player (the server streams them, so seeking works), CSV/TSV as a table, Markdown rendered, other text and JSON as plain text.
// HTML is never rendered (a saved web page could run scripts); it is shown as text. Everything is built with DOM calls, never innerHTML.
import { h } from "/app.js";
import { render as markdown } from "/markdown.js";

const ROWS = 500, CHARS = 400000;
const ext = (n) => ((String(n).match(/\.([a-z0-9]+)$/i) || [])[1] || "").toLowerCase();
const KIND = { pdf: "pdf", png: "image", jpg: "image", jpeg: "image", gif: "image", webp: "image", csv: "table", tsv: "table", md: "markdown", markdown: "markdown",
               txt: "text", json: "json", vtt: "text", log: "text", html: "text", htm: "text", xml: "text",
               mp3: "audio", m4a: "audio", aac: "audio", wav: "audio", ogg: "audio", oga: "audio", opus: "audio", flac: "audio", weba: "audio",
               mp4: "video", m4v: "video", mov: "video", webm: "video", ogv: "video" };
export const canPreview = (name) => ext(name) in KIND;
export const isMedia = (name) => KIND[ext(name)] === "audio" || KIND[ext(name)] === "video";

// A player for one audio or video file. preload "metadata" fetches only the start (length, first frame), not the whole recording.
export function player(url, name) {
  const kind = KIND[ext(name)];
  const el = h(kind === "video" ? "video" : "audio", { class: kind === "video" ? "videoframe" : "audioframe", controls: "", preload: "metadata", src: url, title: name });
  const box = h("div", { class: "filepreview" }, el);
  el.addEventListener("error", () => box.append(h("p", { class: "msg err" }, "This browser cannot play this file's format. ",
    h("a", { href: url + (url.includes("?") ? "&" : "?") + "download=1", download: "" }, "Download it"), " and open it in a media player.")));
  return box;
}

export function parseDelimited(text, delim = ",") {
  const rows = []; let row = [], cell = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += c; }
    else if (c === '"' && cell === "") q = true;
    else if (c === delim) { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); cell = ""; if (row.length > 1 || row[0] !== "") rows.push(row); row = []; if (rows.length > ROWS + 1) return rows; }
    else cell += c;
  }
  if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

// Returns an element; its content fills in when the file has loaded. `url` serves the file bytes, `name` decides how it is shown.
export function preview(url, name) {
  const box = h("div", { class: "filepreview" });
  const kind = KIND[ext(name)];
  const note = (t, cls = "small") => box.replaceChildren(h("p", { class: cls }, t));
  if (kind === "pdf") {
    box.append(h("iframe", { class: "pdfframe", src: url + (url.includes("?") ? "&" : "?") + "preview=1", title: "Preview of " + name }),
               h("p", { class: "small" }, "If the PDF does not show, ", h("a", { href: url, target: "_blank", rel: "noopener" }, "open it in a new tab"), "."));
    return box;
  }
  if (kind === "audio" || kind === "video") return player(url, name);
  if (kind === "image") { box.append(h("img", { class: "imgframe", src: url, alt: name })); return box; }
  if (!kind) { note("No preview for this kind of file; use open or download."); return box; }
  note("Loading…");
  fetch(url).then(async (r) => {
    if (!r.ok) { note((await r.json().catch(() => ({}))).error || `Could not load (${r.status}).`, "msg err"); return; }
    let text = await r.text(); const cut = text.length > CHARS; if (cut) text = text.slice(0, CHARS);
    const tail = cut ? h("p", { class: "small" }, `Showing the first ${Math.round(CHARS / 1000)}K characters; open the file for the rest.`) : "";
    if (kind === "table") {
      const rows = parseDelimited(text, ext(name) === "tsv" ? "\t" : ",");
      const more = rows.length > ROWS + 1; const shown = rows.slice(0, ROWS + 1);
      const width = Math.max(...shown.map((x) => x.length));
      const pad = (x) => Array.from({ length: width }, (_, i) => x[i] ?? "");
      box.replaceChildren(h("div", { class: "tablewrap" }, h("table", { class: "csvpreview" },
        h("thead", {}, h("tr", {}, pad(shown[0] || []).map((c) => h("th", {}, c)))),
        h("tbody", {}, shown.slice(1).map((x) => h("tr", {}, pad(x).map((c) => h("td", {}, c))))))),
        h("p", { class: "small" }, `${Math.min(rows.length - 1, ROWS).toLocaleString()} row(s) shown${more || cut ? "; the file has more" : ""}.`), tail);
    } else if (kind === "markdown") {
      box.replaceChildren(h("div", { class: "markdown" }, markdown(text)), tail);
    } else if (kind === "json") {
      let pretty = text; try { pretty = JSON.stringify(JSON.parse(text), null, 2); } catch (e) { /* not valid JSON: show as saved */ }
      box.replaceChildren(h("pre", {}, pretty), tail);
    } else {
      box.replaceChildren(h("pre", {}, text), tail);
    }
  }).catch((e) => note("Could not load: " + e.message, "msg err"));
  return box;
}
