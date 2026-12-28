// Case rules: the investigator's standing handling rules for particular records (internal only, counsel first, ask first, rumor, withheld words and
// kinds of fact). They are kept in the case database and enforced when anything leaves the case (Share, packets). See datastore/caserules.py.
import { h, qs } from "/app.js";

const KIND = { internal_only: "Internal only", counsel_first: "Counsel first", ask_first: "Ask first", rumor: "Rumor", withhold_term: "Withhold words", withhold_field: "Withhold a kind of fact", reference_only: "Reference only" };
const TARGET_FOR = { internal_only: ["entity", "evidence", "link", "finding", "table"], counsel_first: ["entity", "evidence", "link", "finding", "field"], ask_first: ["entity", "evidence", "link", "finding", "field"],
  rumor: ["entity", "evidence", "link", "finding"], withhold_term: ["term"], withhold_field: ["field"], reference_only: ["evidence"] };
const TNAME = { entity: "a person or organization", evidence: "an evidence item", link: "a connection", finding: "a finding", table: "a data table", term: "words", field: "a fact field" };

export async function render(root, api) {
  const msg = h("p", { class: "msg", role: "status" }), list = h("div");
  const fail = (e) => { msg.className = "msg err"; msg.textContent = e.message; };
  const showAll = h("input", { type: "checkbox", id: "cr-all" });
  showAll.addEventListener("change", draw);
  // Find a rule: words match the record, the label and why, who made it and the rule's kind; every word must match. Filters the loaded list, no reload.
  const find = h("input", { id: "cr-find", type: "search", size: 30, placeholder: "name, EV id, label, why…", autocomplete: "off" });
  const only = h("select", { id: "cr-only" }, h("option", { value: "" }, "every kind"), Object.entries(KIND).map(([k, t]) => h("option", { value: k }, t)));
  const count = h("p", { class: "small", role: "status" });
  let data = { rules: [], kinds: {} }, findTimer, editing = "";
  find.addEventListener("input", () => { clearTimeout(findTimer); findTimer = setTimeout(paint, 150); });
  only.addEventListener("change", paint);
  const hay = (r) => [KIND[r.kind], r.kind, r.target_name, r.target_id, r.target_type, r.label, r.note, r.actor, r.created].join(" ").toLowerCase();

  async function draw() {
    data = await api.get("/api/caserules" + qs({ all: showAll.checked ? "1" : "" }));
    paint();
  }
  function paint() {
    const d = data, words = find.value.toLowerCase().split(/\s+/).filter(Boolean);
    const rules = d.rules.filter((r) => (!only.value || r.kind === only.value) && words.every((w) => hay(r).includes(w)));
    count.textContent = words.length || only.value ? `${rules.length} of ${d.rules.length} rules match.` : `${d.rules.length} rules.`;
    list.replaceChildren(rules.length ? h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Rule", "About", "Label and why", "Made", ""].map((c) => h("th", { scope: "col" }, c)))),
      h("tbody", {}, rules.map((r) => {
        if (r.id === editing) return editRow(r);
        const tog = h("button", { class: "link", type: "button" }, r.active ? "turn off" : "turn on");
        const ed = h("button", { class: "link", type: "button", "aria-label": `Edit the ${KIND[r.kind]} rule on ${r.target_name}` }, "edit");
        ed.addEventListener("click", () => { editing = r.id; paint(); document.getElementById("cre-kind")?.focus(); });
        tog.addEventListener("click", async () => { try { await api.put("/api/caserules/" + r.id, { active: !r.active }); draw(); } catch (e) { fail(e); } });
        const href = { entity: "#entities/", evidence: "#evidence/", finding: "#findings/", table: "#documents/tables/" }[r.target_type];
        return h("tr", { class: r.active ? "" : "muted" }, h("td", {}, h("span", { class: "badge " + (r.kind === "internal_only" ? "new" : r.kind === "rumor" ? "pending" : "") }, KIND[r.kind]), h("div", { class: "small" }, d.kinds[r.kind])),
          h("td", { class: "cell-title" }, href ? h("a", { href: href + r.target_id }, r.target_name) : r.target_name, h("div", { class: "small" }, r.target_type)),
          h("td", {}, r.label, r.note ? h("div", { class: "small" }, r.note) : "",
            r.history.length > 1 ? h("details", { class: "small" }, h("summary", {}, `History (${r.history.length})`), h("ul", {}, r.history.map((x) => h("li", {}, `${x.at} ${x.what}${x.detail ? ": " + x.detail : ""}${x.actor ? ` (${x.actor})` : ""}`)))) : ""),
          h("td", { class: "small nowrap" }, r.created.slice(0, 10), r.actor ? h("div", {}, r.actor) : ""), h("td", { class: "nowrap" }, ed, " · ", tog));
      })))) : h("p", { class: "small" }, d.rules.length ? "No rule matches." : "No case rules yet."));
  }

  // Edit a rule in place: its kind (only the kinds that fit what it is about), its label and why, and for a rule on words or a fact field the words
  // themselves. The record a rule is about stays: to move a rule to another record, turn it off and add a new one. Each change goes in its History.
  function editRow(r) {
    const kinds = Object.keys(KIND).filter((k) => TARGET_FOR[k].includes(r.target_type));
    const k = h("select", { id: "cre-kind" }, kinds.map((x) => h("option", { value: x, selected: x === r.kind }, KIND[x])));
    const words = ["term", "field"].includes(r.target_type) ? h("input", { id: "cre-target", size: 30, value: r.target_id }) : null;
    const lab = h("input", { id: "cre-label", size: 30, value: r.label || "" }), why = h("input", { id: "cre-note", size: 50, value: r.note || "" });
    const err = h("p", { class: "msg err", role: "alert" });
    const save = h("button", { class: "primary", type: "button" }, "Save"), cancel = h("button", { class: "secondary", type: "button" }, "Cancel");
    cancel.addEventListener("click", () => { editing = ""; paint(); });
    save.addEventListener("click", async () => {
      const body = { kind: k.value, label: lab.value, note: why.value };
      if (words) body.target_id = words.value;
      try { await api.put("/api/caserules/" + r.id, body); editing = ""; msg.className = "msg"; msg.textContent = "Rule changed."; draw(); }
      catch (e) { err.textContent = e.message; }
    });
    const about = { entity: "#entities/", evidence: "#evidence/", finding: "#findings/", table: "#documents/tables/" }[r.target_type];
    return h("tr", { class: "editing" }, h("td", { colspan: 5 },
      h("div", { class: "form" },
        h("span", {}, "About"), h("div", {}, about ? h("a", { href: about + r.target_id }, r.target_name) : (words ? "" : r.target_name), h("div", { class: "small" }, r.target_type + (words ? "" : ": stays the same"))),
        h("label", { for: "cre-kind" }, "Rule"), k,
        ...(words ? [h("label", { for: "cre-target" }, r.target_type === "term" ? "Words" : "Fact field"), words] : []),
        h("label", { for: "cre-label" }, "Label"), lab, h("label", { for: "cre-note" }, "Why"), why),
      h("div", { class: "btnrow" }, save, cancel), err));
  }

  // ---- add a rule ----
  const kind = h("select", { id: "cr-kind" }, Object.entries(KIND).map(([k, t]) => h("option", { value: k }, t)));
  const ttype = h("select", { id: "cr-type" }), target = h("input", { id: "cr-target", size: 40, autocomplete: "off" }), pick = h("div", { class: "small" });
  const label = h("input", { id: "cr-label", size: 30, placeholder: "short label, e.g. possibly sealed" }), note = h("input", { id: "cr-note", size: 50, placeholder: "why, and who decided" });
  let chosen = "";
  const hint = { entity: "type a name", evidence: "EV-0123", link: "type a name, then choose the connection", finding: "type words from the finding", table: "the table's name", term: "the words to withhold, e.g. a minor's name", field: "e.g. birth_date or home_address" };
  function types() { ttype.replaceChildren(...TARGET_FOR[kind.value].map((t) => h("option", { value: t }, TNAME[t]))); target.value = ""; chosen = ""; pick.replaceChildren(); target.placeholder = hint[ttype.value]; }
  kind.addEventListener("change", types); ttype.addEventListener("change", () => { target.value = ""; chosen = ""; pick.replaceChildren(); target.placeholder = hint[ttype.value]; });
  let timer;
  target.addEventListener("input", () => {
    chosen = ""; clearTimeout(timer);
    const t = ttype.value, v = target.value.trim();
    if (!["entity", "link", "finding"].includes(t) || v.length < 2) { pick.replaceChildren(); return; }
    timer = setTimeout(async () => {
      if (t === "finding") {
        const d = await api.get("/api/findings" + qs({ q: v, limit: 10 })).catch(() => ({ rows: [] }));
        const rows = d.rows || d.findings || [];
        pick.replaceChildren(...rows.slice(0, 10).map((f) => { const b = h("button", { class: "link", type: "button" }, f.issue || f.title || f.id); b.addEventListener("click", () => { chosen = f.id; target.value = b.textContent; pick.replaceChildren(); }); return h("div", {}, b); }));
        return;
      }
      const d = await api.get("/api/entities" + qs({ q: v, limit: 8 })).catch(() => ({ rows: [] }));
      pick.replaceChildren(...(d.rows || []).slice(0, 8).map((e) => {
        const b = h("button", { class: "link", type: "button" }, `${e.name} (${e.type})`);
        b.addEventListener("click", async () => {
          if (t === "entity") { chosen = e.id; target.value = e.name; pick.replaceChildren(); return; }
          const det = await api.get("/api/entities/" + e.id);
          const links = det.connections || [];
          pick.replaceChildren(links.length ? h("p", {}, `Connections of ${e.name}:`) : h("p", {}, `${e.name} has no connections.`), ...links.map((l) => {
            const c = h("button", { class: "link", type: "button" }, `${e.name} — ${l.other_name}: ${l.kind} (${l.status})`);
            c.addEventListener("click", () => { chosen = l.id; target.value = c.textContent; pick.replaceChildren(); });
            return h("div", {}, c);
          }));
        });
        return h("div", {}, b);
      }));
    }, 250);
  });
  const add = h("button", { class: "primary", type: "button" }, "Add rule");
  add.addEventListener("click", async () => {
    const t = ttype.value, id = ["entity", "link", "finding"].includes(t) ? chosen : target.value.trim();
    if (!id) { fail(new Error(t === "link" ? "choose the connection from the list" : `choose ${TNAME[t]} from the list`)); return; }
    try { await api.post("/api/caserules", { kind: kind.value, target_type: t, target_id: id, label: label.value, note: note.value }); msg.className = "msg"; msg.textContent = "Rule added."; target.value = ""; label.value = ""; note.value = ""; chosen = ""; draw(); }
    catch (e) { fail(e); }
  });
  types();

  root.append(h("h2", {}, "Case rules"),
    h("p", { class: "small" }, "Standing handling rules for particular records. They show on the record's page and are enforced whenever anything leaves the case: a share or packet holding an internal-only record is refused; counsel-first and ask-first records go only with a sign-off a person types (logged here and printed in the share); rumors are labelled every time; withheld words become [withheld], and an original whose text holds them stays behind; withheld kinds of fact are left out."),
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "cr-find" }, "Find"), find), h("div", {}, h("label", { for: "cr-only" }, "Rule"), only),
      h("label", { class: "check", for: "cr-all" }, showAll, "show rules that are turned off")), count, list, msg,
    h("details", { class: "gap", open: true }, h("summary", {}, "Add a rule"),
      h("div", { class: "form" }, h("label", { for: "cr-kind" }, "Rule"), kind, h("label", { for: "cr-type" }, "About"), ttype, h("label", { for: "cr-target" }, "Which"), h("div", {}, target, pick),
        h("label", { for: "cr-label" }, "Label"), label, h("label", { for: "cr-note" }, "Why"), note), h("div", {}, add)));
  await draw();
}
