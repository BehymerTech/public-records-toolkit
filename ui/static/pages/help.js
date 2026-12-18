// Help: the README first, then the pages listed in docs/help/index.json (workflows, reference). Rendered from the Markdown files themselves.
import { h } from "/app.js";
import { render as md } from "/markdown.js";
import { speakButton } from "/speak.js";

export async function render(root, api, arg = "") {
  const pages = await api.get("/api/help");
  const cur = pages.find((p) => p.id === arg) || pages[0];
  const byPath = Object.fromEntries(pages.map((p) => [p.path, p]));
  const nav = h("nav", { class: "helpnav", "aria-label": "Help pages" });
  const groups = [...new Set(pages.map((p) => p.group || "More"))];
  for (const g of groups) {
    nav.append(h("h3", {}, g), h("ul", { class: "list" }, pages.filter((p) => (p.group || "More") === g).map((p) =>
      h("li", {}, h("a", { href: "#help/" + p.id, "aria-current": p.id === cur.id ? "page" : false, class: p.available ? "" : "muted" }, p.title, p.summary ? h("div", { class: "small" }, p.summary) : "")))));
  }
  const article = h("article", { class: "markdown" });
  root.append(h("div", { class: "helpwrap" }, nav, article));
  if (!cur.available) { article.append(h("p", { class: "small" }, "This page is listed but its file is missing.")); return; }
  const d = await api.get("/api/help/" + cur.id);
  const dir = d.path.includes("/") ? d.path.slice(0, d.path.lastIndexOf("/") + 1) : "";
  const norm = (href) => new URL(href, "http://x/" + dir).pathname.slice(1);
  const opts = {
    resolve(href) {
      if (/^(https?:)\/\//.test(href)) return { href, external: true };
      if (href.startsWith("#")) return { anchor: href.slice(1) };
      if (/^[a-z]+:/i.test(href)) return null;                                  // mailto:, javascript: and the like are dropped
      const [path, frag] = href.split("#");
      const target = byPath[norm(path)];
      return target ? { href: "#help/" + target.id } : null;                    // a file that is not a help page: shown as plain text
    },
    image(src) { const p = norm(src); return /^docs\/screenshots\/[A-Za-z0-9._-]+\.png$/.test(p) ? "/api/help-image/" + p.split("/").pop() : null; },
    jump(id) { const t = article.querySelector("#md-" + CSS.escape(id)); if (t) t.scrollIntoView({ block: "start" }); },
  };
  article.append(md(d.markdown, opts));
  article.prepend(h("p", { class: "small" }, speakButton(() => d.markdown, cur.title || "Help", "Read this page aloud"), ` From ${d.path}. Edit that file to change this page.`));
  if (cur.id === "sources-and-methods") article.append(await liveSources(api));
}

// The live part of Sources and methods: what this case holds right now, straight from the datastore.
async function liveSources(api) {
  const d = await api.get("/api/sources/stats");
  if (!d.datastore) return h("p", { class: "small" }, "No datastore in this case yet.");
  const mb = (n) => (n / 1048576 >= 1024 ? (n / 1073741824).toFixed(1) + " GB" : Math.round(n / 1048576).toLocaleString() + " MB");
  const table = (cols, rows) => h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, cols.map((c) => h("th", {}, c)))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c, i) => h("td", { class: typeof c === "number" ? "num" : "" }, typeof c === "number" ? c.toLocaleString() : c)))))));
  return h("div", {},
    h("p", {}, `${d.evidence.toLocaleString()} evidence items, ${d.files.toLocaleString()} files (${mb(d.bytes)}), ${d.entities.toLocaleString()} entities, ${d.facts.toLocaleString()} facts.`),
    diskBlock(d.disk, mb, table),
    h("h3", {}, "Evidence by kind"), table(["Kind", "Items"], d.evidence_types.map((t) => [t.type, t.count])),
    h("h3", {}, "Evidence by tier"), table(["Tier", "Items"], d.tiers.map((t) => [t.tier, t.count])),
    h("h3", {}, "Where the facts came from"), table(["Loaded from", "Facts", "Entities"], d.fact_sources.map((t) => [t.source, t.facts, t.entities])),
    d.tables.length ? [h("h3", {}, "Data tables"), table(["Table", "Rows", "File"], d.tables.map((t) => [t.title || t.name, t.rows, t.source]))] : "",
    d.recent_runs.length ? [h("h3", {}, "Recent connector runs"), table(["Config", "Status", "Finished"], d.recent_runs.map((t) => [t.config || "", t.status || "", t.finished || ""]))] : "");
}

// Everything in the evidence folder on disk, counted in the background every 30 minutes (datastore/diskcount.py):
// registered items plus the other collections beside them, with PDF pages.
function diskBlock(disk, mb, table) {
  if (!disk) return h("p", { class: "small" }, "Counting the files and pages on disk; reload in a minute or two.");
  const t = disk.total, pages = (n) => (disk.pages_known ? n.toLocaleString() : "unknown");
  return h("div", {},
    h("h3", {}, "On disk"),
    h("p", {}, `${pages(t.pdf_pages)} PDF pages in ${t.pdfs.toLocaleString()} PDFs; ${t.files.toLocaleString()} files, ${mb(t.bytes)} in all. Counted ${disk.counted.replace("T", " ")}; recounted every 30 minutes.`),
    table(["Folder", "Files", "Size", "PDFs", "PDF pages"],
      Object.entries(disk.folders).map(([k, f]) => [k, f.files, mb(f.bytes), f.pdfs, disk.pages_known ? f.pdf_pages : "unknown"])),
    h("p", { class: "small" }, `Everything under ${disk.root || "the evidence folder"}: the registered items, and the collections kept beside them (cached records, bulk downloads, lookups). Text extracted from a PDF is not counted as more pages.`));
}
