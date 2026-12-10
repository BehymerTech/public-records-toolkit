// People page: search people, businesses and addresses; open one for its facts grouped by field, with sources.
import { h, qs, evLinks, pager, sortHead } from "/app.js";

const FLAGS = { "": "Any", state_id: "Has an official ID", no_id: "Person without an ID", ambiguous: "Ambiguous-name bucket" };
const PAGE = 50;

export async function render(root, api, arg = "") {
  if (/^[0-9a-f-]{36}$/.test(arg)) return detail(root, api, arg);
  const f = { q: "", type: "", flag: FLAGS[arg] !== undefined ? arg : "", offset: 0, sort: "", dir: "" };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  let timer;
  const type = h("select", { id: "p-type", "aria-label": "Type" }, [["", "Any"], ["Person", "Person"], ["Business", "Business"], ["Address", "Address"]].map(([v, t]) => h("option", { value: v }, t)));
  const flag = h("select", { id: "p-flag", "aria-label": "Filter" }, Object.entries(FLAGS).map(([v, t]) => h("option", { value: v, selected: v === f.flag }, t)));
  const search = h("input", { id: "p-q", type: "search", placeholder: "name, alias or official ID", autocomplete: "off" });
  const go = () => { f.offset = 0; load(); };
  type.addEventListener("change", () => { f.type = type.value; go(); });
  flag.addEventListener("change", () => { f.flag = flag.value; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });
  root.append(h("h2", {}, "People"), summary,
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "p-type" }, "Type"), type), h("div", {}, h("label", { for: "p-flag" }, "Show"), flag), h("div", {}, h("label", { for: "p-q" }, "Search"), search)),
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "Name", key: "name" }, { label: "Type", key: "type" }, { label: "Official ID", key: "state_id" }, { label: "Facts", key: "facts" }, { label: "Sources", key: "sources" }, { label: "Updated", key: "updated" }], f, load), body)), pg);

  async function load() {
    const d = await api.get("/api/people" + qs({ ...f, limit: PAGE }));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 6, class: "empty" }, "No datastore in this case yet."))); return; }
    summary.textContent = `${d.total.toLocaleString()} match.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h("tr", {},
      h("td", {}, h("a", { href: "#people/" + r.id }, r.name), r.ambiguous ? h("span", { class: "badge new", title: "Same-name people are not merged by guess" }, "ambiguous") : ""),
      h("td", {}, r.type), h("td", {}, r.state_id || (r.type === "Person" ? h("span", { class: "guess" }, "name only") : "")),
      h("td", { class: "num" }, r.fact_count), h("td", {}, evLinks(r.source_evidence)), h("td", {}, r.updated || ""))) : [h("tr", {}, h("td", { colspan: 6, class: "empty" }, "Nobody matches."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}

async function detail(root, api, id, all = false) {
  const d = await api.get(`/api/people/${id}` + (all ? "?limit=5000" : ""));
  const e = d.entity;
  root.replaceChildren(h("a", { class: "back", href: "#people" }, "← People"), h("h2", {}, e.name, " ", h("span", { class: "badge pending" }, e.type)),
    e.description ? h("p", { class: "small" }, e.description) : "",
    h("dl", { class: "kv" }, h("dt", {}, "Sources"), h("dd", {}, evLinks(e.source_evidence)), h("dt", {}, "Last updated"), h("dd", {}, e.updated || "")));
  for (const [field, g] of Object.entries(d.facts)) {
    const block = h("div", { class: "fieldblock" }, h("h2", {}, `${field} (${g.count})`),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Value", "Note", "Date", "Evidence", "Tier", "Matched by"].map((c) => h("th", {}, c)))),
        h("tbody", {}, g.rows.map((r) => h("tr", {}, h("td", { class: "cell-title" }, r.related_entity_id ? h("a", { href: "#people/" + r.related_entity_id }, r.related_name || r.value) : r.value),
          h("td", { class: "cell-title" }, r.note), h("td", {}, r.date || ""), h("td", {}, evLinks(r.source_evidence)), h("td", {}, r.tier), h("td", {}, r.match_basis)))))));
    if (g.shown < g.count) {
      const more = h("button", { class: "secondary" }, `Show all ${g.count}`);
      more.addEventListener("click", async () => { root.replaceChildren(); await detail(root, api, id, true); });
      block.append(more);
    }
    root.append(block);
  }
  const list = (title, rows, link) => rows.length ? h("div", { class: "fieldblock" }, h("h2", {}, title), h("ul", { class: "runs" }, rows.map(link))) : "";
  root.append(
    list("Referenced by", d.incoming, (r) => h("li", {}, `${r.field}: `, h("a", { href: "#people/" + r.id }, r.name), ` (${r.type})`)),
    list("Actions", d.actions, (r) => h("li", {}, h("a", { href: "#actions" }, r.ref), `: ${r.title} `, h("span", { class: "badge " + r.status }, r.status))),
    list("Board notes", d.board_notes, (r) => h("li", {}, `${r.meeting_date} ${r.kind}: ${r.title}`)));
}
