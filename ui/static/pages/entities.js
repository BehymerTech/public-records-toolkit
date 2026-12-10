// Entities page (route #entities): search people, businesses and addresses; open one for its facts grouped by field, with sources.
import { h, qs, evLinks, pager, sortHead, commentsPanel } from "/app.js";

const FLAGS = { "": "Any", state_id: "Has an official ID", no_id: "Person without an ID", ambiguous: "Ambiguous-name bucket", dupes: "Possible duplicates (same name)" };
const PAGE = 50;

export async function render(root, api, arg = "") {
  if (/^[0-9a-f-]{36}$/.test(arg)) return detail(root, api, arg);
  const f = { q: "", type: "", flag: FLAGS[arg] !== undefined ? arg : "", offset: 0, sort: "", dir: "" };
  const picked = new Map();                                  // id -> name, kept while paging and filtering
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const bar = h("div", { class: "selbar", hidden: true }), panel = h("div", { class: "mergepanel", hidden: true });
  let timer;
  const type = h("select", { id: "p-type", "aria-label": "Type" }, [["", "Any"], ["Person", "Person"], ["Business", "Business"], ["Address", "Address"]].map(([v, t]) => h("option", { value: v }, t)));
  const flag = h("select", { id: "p-flag", "aria-label": "Filter" }, Object.entries(FLAGS).map(([v, t]) => h("option", { value: v, selected: v === f.flag }, t)));
  const search = h("input", { id: "p-q", type: "search", placeholder: "name, alias or official ID", autocomplete: "off" });
  const go = () => { f.offset = 0; load(); };
  type.addEventListener("change", () => { f.type = type.value; go(); });
  flag.addEventListener("change", () => { f.flag = flag.value; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });
  const hist = h("div");
  root.append(h("h2", {}, "Entities"), summary,
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "p-type" }, "Type"), type), h("div", {}, h("label", { for: "p-flag" }, "Show"), flag), h("div", {}, h("label", { for: "p-q" }, "Search"), search)),
    bar, panel,
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "" }, { label: "Name", key: "name" }, { label: "Type", key: "type" }, { label: "Official ID", key: "state_id" }, { label: "Born", key: "birth" }, { label: "Facts", key: "facts" }, { label: "Sources", key: "sources" }, { label: "Updated", key: "updated" }], f, load), body)), pg, hist);

  function paintBar() {
    bar.hidden = picked.size === 0;
    const merge = h("button", { class: "primary", disabled: picked.size < 2 }, picked.size < 2 ? "Select at least two entities to join" : `Join ${picked.size} selected…`);
    merge.addEventListener("click", () => openMerge());
    const clear = h("button", { class: "secondary" }, "Clear selection");
    clear.addEventListener("click", () => { picked.clear(); panel.hidden = true; paintBar(); body.querySelectorAll("input.pick").forEach((c) => { c.checked = false; }); });
    bar.replaceChildren(h("strong", {}, `${picked.size} selected`), " ", merge, " ", clear);
  }

  async function openMerge() {
    const ids = [...picked.keys()];
    let chk;
    try { chk = await api.post("/api/entities/merge-check", { ids }); } catch (e) { panel.replaceChildren(h("p", { class: "msg err" }, e.message)); panel.hidden = false; return; }
    const blocked = chk.conflicts.length > 0;
    const keep = chk.people.reduce((a, b) => (b.facts > a.facts ? b : a)).id;
    const radios = chk.people.map((p) => h("tr", {},
      h("td", {}, h("input", { type: "radio", name: "keep", value: p.id, checked: p.id === keep, "aria-label": "Keep " + p.name })),
      h("td", {}, h("a", { href: "#entities/" + p.id, target: "_blank" }, p.name), p.raw_name && p.raw_name !== p.name ? h("div", { class: "small" }, "written: " + p.raw_name) : ""),
      h("td", {}, p.state_ids.join(", ") || h("span", { class: "guess" }, "none")), h("td", {}, [...p.birth_dates, ...p.birth_years].join(", ") || h("span", { class: "guess" }, "none")),
      h("td", { class: "num" }, p.facts), h("td", { class: "num" }, p.actions), h("td", { class: "num" }, p.board_notes), h("td", {}, p.bucket ? h("span", { class: "badge new" }, "bucket") : "")));
    const msg = h("p", { class: "msg", role: "status" });
    const go = h("button", { class: "primary", disabled: blocked }, "Join into the selected entity");
    go.addEventListener("click", async () => {
      const k = panel.querySelector("input[name=keep]:checked").value;
      go.disabled = true;
      try {
        const r = await api.post("/api/entities/merge", { ids, keep: k });
        picked.clear(); panel.hidden = true; paintBar();
        summary.textContent = `Joined ${r.merged} into one entity (${r.facts_moved} facts moved). You can undo it under Merge history.`;
        await load(); await history();
      } catch (e) { msg.className = "msg err"; msg.textContent = e.message; go.disabled = false; }
    });
    const cancel = h("button", { class: "secondary" }, "Cancel");
    cancel.addEventListener("click", () => { panel.hidden = true; });
    panel.replaceChildren(h("h2", {}, "Join entities"),
      h("p", { class: "small" }, "Pick which one to keep. Everything the others have (facts, relationships, actions, board notes) moves to it, and any of their names that do not exactly match the kept name are saved as aliases of it (so loading the old spelling again lands on the kept person). This can be undone."),
      chk.conflicts.map((c) => h("p", { class: "msg err" }, "Cannot join: " + c)),
      chk.warnings.map((w) => h("p", { class: "msg warnflag" }, w)),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Keep", "Name", "Official ID", "Born", "Facts", "Actions", "Board notes", ""].map((c) => h("th", {}, c)))), h("tbody", {}, radios))),
      h("div", { class: "gap" }, go, " ", cancel), msg);
    panel.hidden = false; panel.scrollIntoView({ block: "nearest" });
  }

  async function history() {
    const rows = await api.get("/api/merges");
    if (!rows.length) { hist.replaceChildren(); return; }
    const det = h("details", {}, h("summary", {}, `Merge history (${rows.length})`),
      h("ul", { class: "runs" }, rows.map((m) => {
        const li = h("li", {}, `${m.merged_at.replace("T", " ")}: ${m.lost_name} joined into `, h("a", { href: "#entities/" + m.kept_id }, m.kept_name || "(person)"), ` (${m.how}) `);
        if (m.undone_at) li.append(h("span", { class: "guess" }, "undone"));
        else {
          const u = h("button", { class: "link" }, "undo");
          u.addEventListener("click", async () => {
            try { await api.post(`/api/merges/${m.id}/undo`, {}); await load(); await history(); } catch (e) { u.textContent = "cannot undo: " + e.message; }
          });
          li.append(u);
        }
        return li;
      })));
    hist.replaceChildren(det);
  }

  async function load() {
    const d = await api.get("/api/entities" + qs({ ...f, limit: PAGE }));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 8, class: "empty" }, "No datastore in this case yet."))); return; }
    summary.textContent = `${d.total.toLocaleString()} match.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => {
      const box = h("input", { type: "checkbox", class: "pick", "aria-label": "Select " + r.name, checked: picked.has(r.id), disabled: r.type !== "Person" });
      box.addEventListener("change", () => { if (box.checked) picked.set(r.id, r.name); else picked.delete(r.id); panel.hidden = true; paintBar(); });
      return h("tr", {}, h("td", {}, box),
        h("td", {}, h("a", { href: "#entities/" + r.id, title: r.raw_name && r.raw_name !== r.name ? "written as: " + r.raw_name : "" }, r.name),
          r.ambiguous ? h("span", { class: "badge new", title: "Same-name entities are not merged by guess" }, "ambiguous") : "",
          r.same_name > 1 ? h("span", { class: "badge pending", title: "Another entity has the same name" }, r.same_name + " same name") : ""),
        h("td", {}, r.type), h("td", {}, r.state_id || (r.type === "Person" ? h("span", { class: "guess" }, "name only") : "")), h("td", {}, r.birth || ""),
        h("td", { class: "num" }, r.fact_count), h("td", {}, evLinks(r.source_evidence)), h("td", {}, r.updated || ""));
    }) : [h("tr", {}, h("td", { colspan: 8, class: "empty" }, "Nobody matches."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  paintBar();
  await load();
  await history();
}

async function detail(root, api, id, all = false) {
  const d = await api.get(`/api/entities/${id}` + (all ? "?limit=5000" : ""));
  const e = d.entity;
  root.replaceChildren(h("a", { class: "back", href: "#entities" }, "← Entities"), h("h2", {}, e.name, " ", h("span", { class: "badge pending" }, e.type)),
    h("p", { class: "small" }, h("a", { href: "#timeline/" + id }, "Plot on timeline"), " · ", h("a", { href: "#connections/@" + id }, "Show connections"), " · ", h("a", { href: "#share/" + id }, "Share")),
    e.description ? h("p", { class: "small" }, e.description) : "",
    d.aliases.length ? h("p", { class: "small" }, "Also known as: ", d.aliases.map((a, i) => h("span", { title: (a.source === "merge" ? "from a joined duplicate" : "added by hand") + (a.created ? ", " + a.created : "") }, (i ? "; " : "") + a.alias))) : "",
    h("dl", { class: "kv" }, h("dt", {}, "Sources"), h("dd", {}, evLinks(e.source_evidence)), h("dt", {}, "Last updated"), h("dd", {}, e.updated || "")));
  for (const [field, g] of Object.entries(d.facts)) {
    const block = h("div", { class: "fieldblock" }, h("h2", {}, `${field} (${g.count})`),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Value", "Note", "Date", "Evidence", "Tier", "Matched by"].map((c) => h("th", {}, c)))),
        h("tbody", {}, g.rows.map((r) => h("tr", {}, h("td", { class: "cell-title" }, r.related_entity_id ? h("a", { href: "#entities/" + r.related_entity_id }, r.related_name || r.value) : r.value),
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
    list("Referenced by", d.incoming, (r) => h("li", {}, `${r.field}: `, h("a", { href: "#entities/" + r.id }, r.name), ` (${r.type})`)),
    list("Actions", d.actions, (r) => h("li", {}, h("a", { href: "#actions" }, r.ref), `: ${r.title} `, h("span", { class: "badge " + r.status }, r.status))),
    list("Board notes", d.board_notes, (r) => h("li", {}, `${r.meeting_date} ${r.kind}: ${r.title}`)),
    commentsPanel(api, "entity", id));
}
