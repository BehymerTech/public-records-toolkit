// One CSV file opened as a table, with search, sortable columns and paging. The list of tables is the Tables group on the Documents page.
import { staleNote } from "/pages/documents.js";
import { h, qs, evLinks, pager, sortHead, commentsPanel } from "/app.js";

const PAGE = 50;

export async function render(root, api, arg = "") {
  const first = await api.get(`/api/tables/${arg}?limit=1`);
  const f = { q: "", offset: 0, sort: "", dir: "" };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const search = h("input", { id: "tb-q", type: "search", placeholder: "search every column", autocomplete: "off" });
  let timer;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); f.offset = 0; load(); }, 250); });
  root.replaceChildren(h("a", { class: "back", href: "#documents/tables" }, "← Documents"), h("h2", {}, first.title), h("p", { class: "small" }, first.description, first.description ? " " : "", `Loaded from ${first.source_path} on ${first.loaded_at.slice(0, 10)}.`), staleNote(first), summary,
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
