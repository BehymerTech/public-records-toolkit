// Documents: the case's own reports, profiles and visualizations, and its CSV files as searchable tables (group Tables). List, search, and open.
import { h, qs, pager, sortHead, commentsPanel, md } from "/app.js";

const PAGE = 50;
const size = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");

export async function render(root, api, arg = "") {
  if (arg.startsWith("tables/")) return (await import("/pages/tables.js")).render(root, api, arg.slice(7));
  return arg && arg !== "tables" ? open(root, api, arg) : list(root, api, arg === "tables" ? "Tables" : "");         // #documents/tables: the list, on its Tables group
}

// A table is a copy of its file, reloaded when the file changes: say so when the two are out of step.
export const staleNote = (t) => (t.stale ? h("div", { class: "small warnflag" }, t.stale === "missing" ? "Its file is gone: this is the last copy loaded." : "Its file has changed since this copy was loaded, and could not be reloaded.") : "");

async function list(root, api, group) {
  const f = { q: "", group, kind: "", offset: 0, sort: "", dir: "" };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const grp = h("select", { id: "d-grp" }, [h("option", { value: "" }, "Any")]), kind = h("select", { id: "d-kind" }, ["", "md", "html", "pdf", "image", "text", "table", "other"].map((k) => h("option", { value: k }, k || "Any")));
  const search = h("input", { id: "d-q", type: "search", placeholder: "title, file name or full text", autocomplete: "off" });
  let timer, facets = false;
  const go = () => { f.offset = 0; load(); };
  grp.addEventListener("change", () => { f.group = grp.value; go(); }); kind.addEventListener("change", () => { f.kind = kind.value; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });
  root.append(h("h2", {}, "Documents"), h("p", { class: "small" }, "Reports, profiles and visualizations made for this case, and its spreadsheets (the Tables group), which open as tables you can search and sort."), summary,
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "d-grp" }, "Group"), grp), h("div", {}, h("label", { for: "d-kind" }, "Type"), kind), h("div", {}, h("label", { for: "d-q" }, "Search"), search)),
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "Title", key: "title" }, { label: "Group", key: "group" }, { label: "Type", key: "kind" }, { label: "Modified", key: "modified" }, { label: "Size", key: "size", cls: "num" }], f, load), body)), pg);
  async function load() {
    const d = await api.get("/api/documents" + qs({ ...f, limit: PAGE }));
    if (!d.datastore || (!d.total && !f.q && !f.group && !f.kind)) { summary.textContent = "No documents catalogued. List folders in config/documents.yaml in the case folder and run: python3 -m datastore.documents <case folder>"; body.replaceChildren(); return; }
    if (!facets) { grp.append(...Object.entries(d.groups).map(([k, n]) => h("option", { value: k, selected: k === f.group }, `${k || "(none)"} (${n})`))); facets = true; }
    summary.textContent = `${d.total.toLocaleString()} documents.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h("tr", {}, h("td", { class: "cell-title" }, h("a", { href: "#documents/" + r.id }, r.title), h("div", { class: "small" }, r.path), staleNote(r)), h("td", {}, r.grp), h("td", {}, r.kind), h("td", {}, r.modified || ""), h("td", { class: "num" }, r.kind === "table" ? `${r.rows.toLocaleString()} rows` : size(r.size_bytes))))
      : [h("tr", {}, h("td", { colspan: 5, class: "empty" }, "No documents match."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}

async function open(root, api, id) {
  const d = await api.get("/api/documents/" + id);
  const raw = `/api/documents/${id}/raw`;
  root.append(h("a", { class: "back", href: "#documents" }, "← Documents"), h("h2", {}, d.title), h("p", { class: "small" }, `${d.path} · ${d.kind} · ${size(d.size_bytes)} · modified ${d.modified || "unknown"} · `, h("a", { href: raw, target: "_blank", rel: "noopener" }, "open the file ↗")));
  if (d.kind === "md") root.append(mdViewer(d));
  else if (d.kind === "text") root.append(h("pre", { class: "doctext" }, d.text));
  else if (d.kind === "html") root.append(h("iframe", { class: "frame", src: raw, title: d.title, sandbox: "allow-scripts" }));
  else if (d.kind === "image") root.append(h("img", { src: raw, alt: d.title, class: "docimg" }));
  else if (d.kind === "pdf") root.append(h("iframe", { class: "frame", src: raw, title: d.title }));
  else root.append(h("p", { class: "small" }, "This type opens only as a download."));
  root.append(commentsPanel(api, "document", id));
}

// Markdown: shown formatted first, with a switch to the raw Markdown and a Copy button that copies the whole document.
// Formatted copy puts clean HTML (no page colours) and plain text on the clipboard, so it pastes into email, Word or Google Docs
// with headings, lists, bold and tables kept; Markdown copy puts the source text. Uses the copy event, which works on plain http too.
const VIEW_KEY = "documents.mdview";

function mdViewer(d) {
  let view = localStorage.getItem(VIEW_KEY) === "raw" ? "raw" : "formatted";
  const rendered = md(d.text, "docmd"), source = h("pre", { class: "doctext" }, d.text);
  const pane = h("div", { class: "mdpane" });
  const msg = h("span", { class: "small", role: "status" });
  const tab = (key, label) => { const b = h("button", { type: "button", class: "segbtn" }, label); b.addEventListener("click", () => { view = key; localStorage.setItem(VIEW_KEY, key); paint(); }); return b; };
  const bFmt = tab("formatted", "Formatted"), bRaw = tab("raw", "Markdown");
  const copy = h("button", { type: "button", class: "copybtn" }, "Copy");
  copy.addEventListener("click", () => {
    const ok = view === "raw" ? copyData({ "text/plain": d.text }) : copyData({ "text/html": cleanHtml(rendered), "text/plain": rendered.innerText });
    if (!ok) selectAll(view === "raw" ? source : rendered);                // fall back: the text is selected, ready for Ctrl+C
    msg.textContent = ok ? (view === "raw" ? "Markdown copied." : "Formatted text copied.") : "The browser blocked copying: the text is selected, press Ctrl+C.";
    clearTimeout(copy._t); copy._t = setTimeout(() => { msg.textContent = ""; }, 3000);
  });
  function paint() {
    bFmt.setAttribute("aria-pressed", String(view === "formatted")); bRaw.setAttribute("aria-pressed", String(view === "raw"));
    copy.textContent = view === "raw" ? "Copy Markdown" : "Copy formatted text";
    pane.replaceChildren(view === "raw" ? source : rendered);
  }
  paint();
  return h("div", { class: "mdviewer" }, h("div", { class: "mdbar" }, h("span", { class: "seg", role: "group", "aria-label": "View" }, bFmt, bRaw), copy, msg), pane);
}

function cleanHtml(node) {
  const c = node.cloneNode(true);
  c.querySelectorAll("*").forEach((e) => { e.removeAttribute("class"); e.removeAttribute("style"); });
  c.querySelectorAll("table").forEach((t) => { t.setAttribute("border", "1"); t.setAttribute("cellpadding", "4"); t.style.borderCollapse = "collapse"; });
  return `<div>${c.innerHTML}</div>`;
}

function selectAll(node) {
  const r = document.createRange(); r.selectNodeContents(node);
  const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
}

function copyData(types) {
  let done = false;
  const on = (ev) => { for (const [k, v] of Object.entries(types)) ev.clipboardData.setData(k, v); ev.preventDefault(); done = true; };
  document.addEventListener("copy", on);
  try { document.execCommand("copy"); } catch { done = false; }
  document.removeEventListener("copy", on);
  return done;
}
