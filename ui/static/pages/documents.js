// Documents: the case's own reports, profiles and visualizations. List, search, and open.
import { h, qs, pager, sortHead, commentsPanel, docTabs } from "/app.js";

const PAGE = 50;
const size = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");

export async function render(root, api, arg = "") {
  if (arg === "tables" || arg.startsWith("tables/")) return (await import("/pages/tables.js")).render(root, api, arg.slice(7));
  return arg ? open(root, api, arg) : list(root, api);
}

async function list(root, api) {
  const f = { q: "", group: "", kind: "", offset: 0, sort: "", dir: "" };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const grp = h("select", { id: "d-grp" }, [h("option", { value: "" }, "Any")]), kind = h("select", { id: "d-kind" }, ["", "md", "html", "pdf", "image", "text", "other"].map((k) => h("option", { value: k }, k || "Any")));
  const search = h("input", { id: "d-q", type: "search", placeholder: "title, file name or full text", autocomplete: "off" });
  let timer, facets = false;
  const go = () => { f.offset = 0; load(); };
  grp.addEventListener("change", () => { f.group = grp.value; go(); }); kind.addEventListener("change", () => { f.kind = kind.value; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });
  root.append(h("h2", {}, "Documents"), docTabs(""), summary,
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "d-grp" }, "Group"), grp), h("div", {}, h("label", { for: "d-kind" }, "Type"), kind), h("div", {}, h("label", { for: "d-q" }, "Search"), search)),
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "Title", key: "title" }, { label: "Group", key: "group" }, { label: "Type", key: "kind" }, { label: "Modified", key: "modified" }, { label: "Size", key: "size", cls: "num" }], f, load), body)), pg);
  async function load() {
    const d = await api.get("/api/documents" + qs({ ...f, limit: PAGE }));
    if (!d.datastore || (!d.total && !f.q && !f.group && !f.kind)) { summary.textContent = "No documents catalogued. List folders in config/documents.yaml in the case folder and run: python3 -m datastore.documents <case folder>"; body.replaceChildren(); return; }
    if (!facets) { grp.append(...Object.entries(d.groups).map(([k, n]) => h("option", { value: k }, `${k || "(none)"} (${n})`))); facets = true; }
    summary.textContent = `${d.total.toLocaleString()} documents.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h("tr", {}, h("td", { class: "cell-title" }, h("a", { href: "#documents/" + r.id }, r.title), h("div", { class: "small" }, r.path)), h("td", {}, r.grp), h("td", {}, r.kind), h("td", {}, r.modified || ""), h("td", { class: "num" }, size(r.size_bytes))))
      : [h("tr", {}, h("td", { colspan: 5, class: "empty" }, "No documents match."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}

async function open(root, api, id) {
  const d = await api.get("/api/documents/" + id);
  const raw = `/api/documents/${id}/raw`;
  root.append(h("a", { class: "back", href: "#documents" }, "← Documents"), h("h2", {}, d.title), h("p", { class: "small" }, `${d.path} · ${d.kind} · ${size(d.size_bytes)} · modified ${d.modified || "unknown"} · `, h("a", { href: raw, target: "_blank", rel: "noopener" }, "open the file ↗")));
  if (d.kind === "md" || d.kind === "text") root.append(h("pre", { class: "doctext" }, d.text));
  else if (d.kind === "html") root.append(h("iframe", { class: "frame", src: raw, title: d.title, sandbox: "allow-scripts" }));
  else if (d.kind === "image") root.append(h("img", { src: raw, alt: d.title, class: "docimg" }));
  else if (d.kind === "pdf") root.append(h("iframe", { class: "frame", src: raw, title: d.title }));
  else root.append(h("p", { class: "small" }, "This type opens only as a download."));
  root.append(commentsPanel(api, "document", id));
}
