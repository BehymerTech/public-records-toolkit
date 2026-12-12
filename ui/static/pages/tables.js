// Tables page: CSV files loaded as data tables, with search, sortable columns and paging.
import { h, qs, evLinks, pager, sortHead , commentsPanel, docTabs } from "/app.js";

const PAGE = 50;

export async function render(root, api, arg = "") {
  const list = await api.get("/api/tables");
  root.append(h("h2", {}, "Documents"), docTabs("tables"));
  if (!list.length) {
    root.append(h("p", { class: "small" }, "No data tables loaded. List CSV files in config/tables.yaml in the case folder and run: python3 -m datastore.tables <case folder>"));
    return;
  }
  if (!arg) {
    root.append(h("p", { class: "small" }, `${list.length} tables loaded from CSV files.`),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Table", "Rows", "Columns", "Source file", "Loaded"].map((c) => h("th", {}, c)))),
        h("tbody", {}, list.map((t) => h("tr", {}, h("td", { class: "cell-title" }, h("a", { href: "#documents/tables/" + t.name }, t.title), t.description ? h("div", { class: "small" }, t.description) : ""),
          h("td", { class: "num" }, t.rows.toLocaleString()), h("td", { class: "num" }, t.columns.length), h("td", { class: "small" }, t.source_path), h("td", { class: "small" }, t.loaded_at.slice(0, 10))))))));
    return;
  }
  const first = await api.get(`/api/tables/${arg}?limit=1`);
  const f = { q: "", offset: 0, sort: "", dir: "" };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const search = h("input", { id: "tb-q", type: "search", placeholder: "search every column", autocomplete: "off" });
  let timer;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); f.offset = 0; load(); }, 250); });
  root.replaceChildren(h("a", { class: "back", href: "#documents/tables" }, "← Tables"), h("h2", {}, first.title), h("p", { class: "small" }, first.description, first.description ? " " : "", `Loaded from ${first.source_path}.`), summary,
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "tb-q" }, "Search"), search)),
    h("div", { class: "tablewrap" }, h("table", {}, sortHead(first.columns.map((c) => ({ label: c.label, key: c.name, cls: c.numeric ? "num" : "" })), f, load), body)), pg);

  async function load() {
    const d = await api.get(`/api/tables/${arg}` + qs({ ...f, limit: PAGE }));
    summary.textContent = `${d.total.toLocaleString()} of ${first.total.toLocaleString()} rows.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h("tr", {}, r.map((v, i) => h("td", { class: first.columns[i].numeric ? "num" : "cell-title" }, evLinks(v))))) : [h("tr", {}, h("td", { colspan: first.columns.length, class: "empty" }, "No rows match."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
  root.append(commentsPanel(api, "table", arg));
}
