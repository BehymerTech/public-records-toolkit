// Entities > Duplicates: possible duplicate records grouped by partner. Join a group into one record, or say its records are not duplicates.
import { h } from "/app.js";

const CAREER = { "lines up": "pay histories line up", consistent: "pay histories consistent", separate: "pay lines suggest two people", "no overlap": "" };
const WHY = { "same-name": "same name", "same-entity-number": "same entity number", "one-letter": "one letter differs", "middle-name": "middle name or initial", swapped: "first and last name swapped" };

export async function render(root, api) {
  const state = { conf: "", type: "", q: "", career: "" };
  const list = h("div", { class: "dupgroups" }), summary = h("p", { class: "small", role: "status" });
  let groups = [];
  const back = h("a", { href: "#entities" }, "← Entities");
  const conf = h("select", { "aria-label": "Match strength" }, [["", "Any strength"], ["high", "Strong matches"], ["possible", "Possible matches"]].map(([v, t]) => h("option", { value: v }, t)));
  const type = h("select", { "aria-label": "Type" }, [["", "Any type"], ["Person", "People"], ["Business", "Businesses"], ["Address", "Addresses"]].map(([v, t]) => h("option", { value: v }, t)));
  const q = h("input", { type: "search", placeholder: "filter by name", size: 28, "aria-label": "Filter by name" });
  const career = h("select", { "aria-label": "Pay history" }, [["", "Any pay history"], ["lines up", "Pay histories line up"], ["consistent", "Pay histories consistent"], ["separate", "Pay lines suggest two people"]].map(([v, t]) => h("option", { value: v }, t)));
  career.addEventListener("change", () => { state.career = career.value; draw(); });
  const alignBtn = h("button", { type: "button", class: "secondary", title: "Join groups where every pair has the same pay line under both names or several continuing lines, and nothing blocks the join" }, "Join groups whose pay histories line up…"), alignMsg = h("span", { class: "small", role: "status" });
  alignBtn.addEventListener("click", async () => {
    alignBtn.disabled = true;
    try {
      const n = (await api.post("/api/entities/duplicates/join-aligned", { dry_run: true })).groups;
      if (!n) { alignMsg.textContent = "No groups qualify."; alignBtn.disabled = false; return; }
      const go = h("button", { type: "button", class: "primary" }, `Join ${n} group(s)`), cancel = h("button", { type: "button", class: "link" }, "cancel");
      alignMsg.replaceChildren(`${n} group(s) qualify. Each join is logged and can be undone. `, go, " ", cancel);
      cancel.addEventListener("click", () => { alignMsg.textContent = ""; alignBtn.disabled = false; });
      go.addEventListener("click", async () => { go.disabled = true; try { const r = await api.post("/api/entities/duplicates/join-aligned", {}); alignMsg.textContent = `Joined ${r.groups} group(s).`; await load(); } catch (e) { alignMsg.textContent = "Not joined: " + e.message; } alignBtn.disabled = false; });
    } catch (e) { alignMsg.textContent = e.message; alignBtn.disabled = false; }
  });
  const refresh = h("button", { type: "button", class: "secondary" }, "Refresh");
  conf.addEventListener("change", () => { state.conf = conf.value; draw(); });
  type.addEventListener("change", () => { state.type = type.value; draw(); });
  q.addEventListener("input", () => { state.q = q.value.trim().toLowerCase(); draw(); });
  refresh.addEventListener("click", load);

  function card(g) {
    const names = Object.fromEntries(g.members.map((m) => [m.id, m.name]));
    const keep = g.members[0].id, picked = new Set(g.members.map((m) => m.id));
    const msg = h("p", { class: "small", role: "status" });
    const radios = g.members.map((m) => h("input", { type: "radio", name: "keep-" + g.id, value: m.id, checked: m.id === keep, "aria-label": "Keep " + m.name }));
    const checks = g.members.map((m) => { const c = h("input", { type: "checkbox", checked: true, "aria-label": "Include " + m.name }); c.addEventListener("change", () => { c.checked ? picked.add(m.id) : picked.delete(m.id); }); return c; });
    const rows = g.members.map((m, i) => h("tr", {}, h("td", {}, checks[i]), h("td", {}, radios[i]),
      h("td", {}, h("a", { href: "#entities/" + m.id }, m.name), m.raw_name && m.raw_name !== m.name ? h("div", { class: "small" }, m.raw_name) : ""),
      h("td", {}, m.state_ids.join(", ") || "—"), h("td", {}, m.birth_years.join(", ") || "—"), h("td", { class: "num" }, String(m.facts)), h("td", {}, m.tag === "suppressed" ? "marked not a duplicate" : "")));
    const join = h("button", { type: "button", class: "primary" }, "Join selected into the kept record");
    const no = h("button", { type: "button", class: "secondary" }, "Not duplicates");
    join.addEventListener("click", async () => {
      const ids = g.members.map((m) => m.id).filter((i) => picked.has(i)), k = radios.find((r) => r.checked)?.value;
      if (ids.length < 2 || !ids.includes(k)) { msg.textContent = "Choose at least two records, one of them the one to keep."; return; }
      join.disabled = true;
      try { const r = await api.post("/api/entities/merge", { ids, keep: k }); msg.textContent = `Joined ${r.merged} into one record (${r.facts_moved} facts moved). Undo it under Merge history on Entities.`; setTimeout(load, 900); }
      catch (e) { msg.textContent = "Not joined: " + e.message; join.disabled = false; }
    });
    no.addEventListener("click", async () => {
      const ids = g.members.map((m) => m.id).filter((i) => picked.has(i));
      if (!ids.length) { msg.textContent = "Choose the records you are sure are different."; return; }
      no.disabled = true;
      try { const r = await api.post("/api/entities/duplicates/dismiss", { ids }); msg.textContent = `Marked ${r.cleared} record(s) as not duplicates.`; setTimeout(load, 700); }
      catch (e) { msg.textContent = "Not saved: " + e.message; no.disabled = false; }
    });
    return h("section", { class: "dupcard" },
      h("h3", {}, g.members.map((m) => m.name).filter((n, i, a) => a.indexOf(n) === i).join("  ·  "), " ", h("span", { class: "badge " + (g.confidence === "high" ? "new" : "pending") }, g.confidence === "high" ? "strong" : "possible"), " ", h("span", { class: "badge" }, g.type), g.career !== "no overlap" ? [" ", h("span", { class: "badge " + (g.career === "separate" ? "new" : "ok"), title: "Compared the pay_event lines of the records" }, CAREER[g.career])] : ""),
      h("ul", { class: "small duppairs" }, g.pairs.map((p) => h("li", {}, `${p.a} ↔ ${p.b}: ${WHY[p.reason] || p.reason} (${p.confidence})${p.career !== "no overlap" ? ". Pay history: " + p.career_why : ""}`))),
      h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ["Join", "Keep", "Record", "State ID", "Born", "Facts", ""].map((t) => h("th", {}, t)))), h("tbody", {}, rows)),
      g.pay.length ? h("details", { class: "paysum" }, h("summary", {}, `Pay summary (${g.pay.length}${g.pay_more ? "+" : ""} lines, oldest first)`),
        h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ["Date", "Assigned to", "Action", "Job · place", "Pay", "Document"].map((t) => h("th", {}, t)))),
          h("tbody", {}, g.pay.map((r) => h("tr", {}, h("td", {}, r.date || "—"), h("td", {}, names[r.entity] || ""), h("td", {}, r.action || "—"), h("td", { title: r.note }, [r.cat, r.place].filter(Boolean).join(" · ") || r.note), h("td", { class: "num" }, r.rate || ""), h("td", { class: "small" }, r.src))))),
        g.pay_more ? h("p", { class: "small" }, `${g.pay_more} more line(s) not shown.`) : "") : h("p", { class: "small" }, "No pay history recorded for these records."),
      g.conflicts.length ? h("p", { class: "msg err" }, "A join would be blocked: " + g.conflicts.join(" ")) : (g.warnings.length ? h("p", { class: "small" }, g.warnings.join(" ")) : ""),
      h("div", {}, join, " ", no), msg);
  }

  function draw() {
    const shown = groups.filter((g) => (!state.conf || g.confidence === state.conf) && (!state.type || g.type === state.type) && (!state.career || g.career === state.career) && (!state.q || g.members.some((m) => m.name.toLowerCase().includes(state.q))));
    summary.textContent = `${shown.length} group(s) of possible duplicates${shown.length !== groups.length ? ` (of ${groups.length})` : ""}, ${shown.reduce((n, g) => n + g.members.length, 0)} records. Each group is records linked by a possible-duplicate match.`;
    list.replaceChildren(...(shown.length ? shown.slice(0, 100).map(card) : [h("p", { class: "empty" }, "Nothing to review.")]), ...(shown.length > 100 ? [h("p", { class: "small" }, `Showing the first 100 of ${shown.length}; resolve some or filter to see the rest.`)] : []));
  }

  async function load() { groups = (await api.get("/api/entities/duplicate-groups")).groups; draw(); }
  root.append(h("h2", {}, "Duplicates"), h("p", { class: "small" }, back), h("div", { class: "filters" }, conf, " ", type, " ", career, " ", q, " ", refresh), h("p", {}, alignBtn, " ", alignMsg), summary, list);
  await load();
}
