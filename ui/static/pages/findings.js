// Findings: one list of what is known, or said, about the people and organizations in the case, with how sure it is and what it rests on.
import { h, qs, evLinks, pager, sortHead, commentsToggle, md } from "/app.js";
import { ask } from "/ask.js";
import { addBtn, addPanel, entityPicker } from "/add.js";

const PAGE = 50, COLS = 8;
// Each status, what it means (shown under the page's description and as a tooltip) and its badge colour.
const STATUS = {
  tip: ["heard, but nothing yet shows it", "said"], open: ["shown by evidence, still needs work", "pending"], supported: ["checked, with a basis and evidence", "complete"],
  disputed: ["the evidence disagrees", "new"], retracted: ["wrong, kept for the record", "off"], closed: ["dealt with, or background", "off"], cleared: ["checked, no problem found", "complete"],
};
const CONF = ["unrated", "low", "medium", "high"];
export const statusBadge = (s) => h("span", { class: "badge " + (STATUS[s]?.[1] || ""), title: STATUS[s]?.[0] || "" }, s || "no status");

// Pick findings by searching: returns {el, ids()} ; `initial` is [{id, label}], `self` the finding being edited. onChange fires after each add or remove.
function findingPicker(api, initial = [], self = "", onChange = () => {}) {
  const chosen = new Map(initial.map((x) => [x.id, x.label]));
  const chips = h("ul", { class: "runs" }), hits = h("ul", { class: "runs" });
  const q = h("input", { type: "search", size: 30, placeholder: "find a finding: person, issue, detail", "aria-label": "Find a finding to link", autocomplete: "off" });
  const drawChips = () => chips.replaceChildren(...[...chosen].map(([id, label]) => {
    const rm = h("button", { class: "link", "aria-label": "Remove link to " + label }, "remove");
    rm.addEventListener("click", () => { chosen.delete(id); drawChips(); onChange(); });
    return h("li", {}, label || "(finding)", " ", rm);
  }));
  let timer;
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!q.value.trim()) { hits.replaceChildren(); return; }
      const d = await api.get("/api/findings" + qs({ q: q.value.trim(), limit: 8 }));
      hits.replaceChildren(...d.rows.filter((r) => !chosen.has(r.id) && r.id !== self).map((r) => {
        const label = (r.name ? r.name + ": " : "") + r.issue, b = addBtn("Add", "link");
        b.addEventListener("click", () => { chosen.set(r.id, label); hits.replaceChildren(); q.value = ""; drawChips(); onChange(); });
        return h("li", {}, label, " ", b);
      }));
    }, 250);
  });
  drawChips();
  return { el: h("div", {}, chips, q, hits), ids: () => [...chosen.keys()] };
}

export async function render(root, api, arg = "") {
  const old = arg.startsWith("claims/") ? decodeURIComponent(arg.slice(7)) : "";           // links made when claims were a separate list: #findings/claims/C-0001, #findings/claims
  const f = { q: "", category: "", status: arg === "claims" ? "tip" : "", confidence: "", ref: old, id: /^[0-9a-f-]{36}$/.test(arg) ? arg : "", offset: 0, sort: "", dir: "" };
  const one = !!(f.id || f.ref);
  f.view = one || f.status ? "" : localStorage.getItem("prt-findings-view") ?? "work";                 // work: tip, open and disputed; settled: the rest; "": all
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const picked = new Set();                                     // finding ids ticked for a group change; kept while you page and filter
  let statuses = Object.keys(STATUS), shown = [], facets = false, timer;
  const go = () => { f.offset = 0; load(); };

  // ticking several, to change their status together
  const selAll = h("input", { type: "checkbox", "aria-label": "Select every finding on this page" });
  const bulkMsg = h("span", { class: "small", role: "status" }), bulkSel = h("select", { id: "b-status", "aria-label": "New status for the selected findings" }, statuses.map((k) => h("option", { value: k }, k)));
  const bulkGo = h("button", { class: "primary", type: "button" }, "Apply"), bulkClear = h("button", { class: "secondary", type: "button" }, "Clear selection");
  const bulk = h("div", { class: "filters nofold", hidden: true }, h("strong", {}, ""), h("div", {}, h("label", { for: "b-status" }, "Set status to"), bulkSel), bulkGo, bulkClear, bulkMsg);
  const paintBulk = () => {
    bulk.hidden = picked.size === 0; bulk.firstChild.textContent = `${picked.size} selected`;
    selAll.checked = shown.length > 0 && shown.every((r) => picked.has(r.id)); selAll.indeterminate = !selAll.checked && shown.some((r) => picked.has(r.id));
    bulkGo.textContent = `Apply to ${picked.size}`;
  };
  selAll.addEventListener("change", () => { shown.forEach((r) => (selAll.checked ? picked.add(r.id) : picked.delete(r.id))); body.querySelectorAll("input.pick").forEach((b) => { b.checked = selAll.checked; }); paintBulk(); });
  bulkClear.addEventListener("click", () => { picked.clear(); body.querySelectorAll("input.pick").forEach((b) => { b.checked = false; }); paintBulk(); });
  bulkGo.addEventListener("click", async () => {
    if (!picked.size) return;
    try {
      const r = await api.post("/api/findings/status", { ids: [...picked], status: bulkSel.value });
      const said = `${r.changed} changed to ${bulkSel.value}` + (r.unchanged ? `, ${r.unchanged} already were` : "") + (r.refused.length ? `, ${r.refused.length} left alone (supported needs a basis and evidence)` : "") + (r.missing.length ? `, ${r.missing.length} not found` : "") + ".";
      picked.clear(); await load(); summary.append(" " + said);
    } catch (e) { bulkMsg.textContent = "could not save: " + e.message; }
  });

  const pick = (id, key, list) => { const s = h("select", { id }, h("option", { value: "" }, "Any"), (list || []).map((v) => h("option", { value: v, selected: v === f[key] }, v))); s.addEventListener("change", () => { f[key] = s.value; go(); }); return s; };
  const st = pick("f-st", "status"), cat = pick("f-cat", "category"), cf = pick("f-cf", "confidence", CONF);
  const views = [["work", "Needs work"], ["settled", "Settled"], ["", "All"]].map(([v, t]) => {
    const b = h("button", { type: "button", class: "segbtn", "data-view": v }, t);
    b.addEventListener("click", () => { f.view = v; f.status = st.value = ""; localStorage.setItem("prt-findings-view", v); go(); });
    return b;
  });
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Which findings" }, views);
  const search = h("input", { id: "f-q", type: "search", placeholder: "person, finding, number", autocomplete: "off" });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });

  const form = findingForm(api, null), msg = h("p", { class: "msg", role: "status" }), add = addBtn("Add finding", "primary"), panel = addPanel("Add a finding or tip");
  add.addEventListener("click", async () => {
    add.disabled = true;
    try { const r = await api.post("/api/findings", form.value()); form.reset(); msg.className = "msg ok"; msg.textContent = `Added as ${r.ref}.`; go(); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
    add.disabled = false;
  });
  panel.lastChild.append(form.el, h("div", { class: "btnrow" }, add), msg);

  root.append(h("h2", {}, "Findings"),
    h("p", { class: "small" }, "A finding is something known, or said, about a person or organization that matters to the case: a gap, a conflict, a discipline record, a tip, or a check that cleared someone. Its status says how far it has been shown. A finding is a point to act on or check, not proof of wrongdoing. The list opens on those that still need work; settled ones stay on the record they are about."),
    h("details", {}, h("summary", {}, "What each status means"), h("ul", { class: "runs" }, Object.entries(STATUS).map(([k, [t]]) => h("li", {}, statusBadge(k), " ", t)))));
  if (one) root.append(h("p", { class: "notice" }, "Showing one finding. ", h("a", { href: "#findings" }, "Show all")));
  else root.append(panel, seg, h("div", { class: "filters" }, h("div", {}, h("label", { for: "f-st" }, "Status"), st), h("div", {}, h("label", { for: "f-cat" }, "Category"), cat), h("div", {}, h("label", { for: "f-cf" }, "Confidence"), cf),
    h("div", {}, h("label", { for: "f-q" }, "Search"), search)));
  root.append(summary, bulk, h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: selAll }, { label: "Finding", key: "issue" }, { label: "About", key: "name" }, { label: "Category", key: "category" }, { label: "Status", key: "status" }, { label: "Confidence", key: "confidence" }, { label: "Evidence", key: "evidence" }, { label: "Date", key: "updated" }], f, load), body)), pg);

  async function load() {
    const d = await api.get("/api/findings" + qs({ ...f, limit: PAGE }));
    const none = (t) => body.replaceChildren(h("tr", {}, h("td", { colspan: COLS, class: "empty" }, t)));
    if (!d.datastore) return none("No datastore in this case yet.");
    if (!facets) {
      const n = (k) => (v) => h("option", { value: v, selected: v === f[k] }, `${v || "(none)"} (${d.facets[k][v]})`);
      st.append(...d.statuses.filter((v) => d.facets.status[v]).map(n("status"))); cat.append(...Object.keys(d.facets.category).filter(Boolean).map(n("category")));
      facets = true;
    }
    statuses = d.statuses; shown = d.rows;
    summary.textContent = `${d.total.toLocaleString()} finding${d.total === 1 ? "" : "s"}` + ".";
    const n = { work: d.work_count, settled: d.settled_count, "": d.work_count + d.settled_count };
    views.forEach((b) => { const v = b.dataset.view; b.setAttribute("aria-pressed", String(!f.status && v === f.view)); b.textContent = `${{ work: "Needs work", settled: "Settled", "": "All" }[v]} (${n[v].toLocaleString()})`; });
    if (d.rows.length) body.replaceChildren(...d.rows.map(line)); else none(f.q || f.status || f.category || f.confidence ? "No findings match." : "No findings yet. Add one above.");
    paintBulk(); pager(pg, f, d.total, PAGE, load);
  }

  function line(r) {
    const name = (r.name || "finding") + ": " + r.issue.slice(0, 80), note = h("div", { class: "small", role: "status" });
    const box = h("input", { type: "checkbox", class: "pick", "aria-label": "Select " + name, checked: picked.has(r.id) });
    box.addEventListener("change", () => { box.checked ? picked.add(r.id) : picked.delete(r.id); paintBulk(); });
    const sel = (key, list, what) => {
      const s = h("select", { "aria-label": `${what} of ${name}` }, list.map((v) => h("option", { value: v, selected: v === r[key], title: STATUS[v]?.[0] || "" }, v)));
      s.addEventListener("change", async () => {
        try { await api.put("/api/findings/" + r.id, { [key]: s.value }); r[key] = s.value; note.className = "small"; note.textContent = "saved"; }
        catch (e) { s.value = r[key]; note.className = "small warnflag"; note.textContent = e.message; }
      });
      return s;
    };
    const rests = (list, title) => list.length ? h("div", { class: "small" }, title, list.map((x, i) => [i ? ", " : "", h("a", { href: "#findings/" + x.id, title: x.label }, x.ref)])) : "";
    const more = h("details", { open: one }, h("summary", {}, "detail"), r.detail ? h("p", { class: "small" }, evLinks(r.detail)) : "", r.role ? h("p", { class: "small" }, "Role: " + r.role) : "",
      r.basis ? [h("div", { class: "small" }, h("strong", {}, "Basis")), md(r.basis, "small")] : h("p", { class: "small guess" }, "No basis recorded."), r.result ? md("**Result:** " + r.result, "small") : "", r.notified ? h("p", { class: "small" }, "Told: " + r.notified) : "",
      h("p", { class: "small" }, r.ref + (r.created ? ", added " + r.created : "")));
    const edit = h("button", { class: "secondary", type: "button", "aria-label": "Edit " + r.ref }, "Edit");
    const row = h("tr", {}, h("td", {}, box),
      h("td", { class: "cell-title" }, r.issue, r.needs ? h("div", { class: "small" }, h("strong", {}, "Needs: "), r.needs) : "", rests(r.rests_on, "Rests on "), rests(r.supports, "Supports "), more, editHistory(api, r.id), commentsToggle(api, "finding", r.id)), aboutCell(r),
      h("td", {}, r.category ? h("span", { class: "badge" }, r.category) : ""), h("td", {}, sel("status", statuses, "Status"), r.status_note ? h("div", { class: "small", title: "The status word this finding came with" }, "was: " + r.status_note) : "", note),
      h("td", {}, sel("confidence", CONF, "Confidence")), h("td", {}, evLinks(r.source_evidence)), h("td", { class: "small" }, r.updated || r.created || "", h("div", {}, edit)));
    edit.addEventListener("click", () => row.replaceWith(editRow(r, row)));
    return row;
  }

  // Who a finding is about, set right in the table: a link with "change", or an Add button when there is nobody.
  function aboutCell(r) {
    const cell = h("td", {}), err = h("div", { class: "msg err", role: "status" });
    const draw = () => {
      const open = r.entity_id ? h("button", { class: "link", type: "button", "aria-label": "Change who " + r.ref + " is about" }, "change") : addBtn("Add", "link", { "aria-label": "Add who " + r.ref + " is about" });
      open.addEventListener("click", () => {
        const pick = entityPicker(api, { label: "About", create: true, initial: r.entity_id ? { id: r.entity_id, name: r.name } : null, onChange: async (x) => {
          try { await api.put("/api/findings/" + r.id, { entity_id: x ? x.id : "" }); r.entity_id = x ? x.id : null; r.name = x ? x.name : ""; draw(); }
          catch (e) { err.textContent = e.message; }
        } });
        const cancel = h("button", { class: "link", type: "button" }, "cancel"); cancel.addEventListener("click", draw);
        cell.replaceChildren(pick.el, cancel, err); pick.el.querySelector("input").focus();
      });
      err.textContent = "";
      cell.replaceChildren(r.entity_id ? h("a", { href: "#entities/" + r.entity_id }, r.name) : "", " ", open);
    };
    draw();
    return cell;
  }

  // Every part of a finding in one form, across the row it replaces.
  function editRow(r, row) {
    const form = findingForm(api, r), msg = h("p", { class: "msg", role: "status" });
    const save = h("button", { class: "go", type: "button" }, "Save"), cancel = h("button", { class: "stop", type: "button" }, "Cancel");
    const tr = h("tr", { class: "full" }, h("td", { colspan: COLS }, h("h3", {}, "Edit " + r.ref),
      r.status === "supported" ? h("p", { class: "small" }, "This finding is marked supported. If you change what it says, check that the basis and evidence still show it, or change its status.") : "", form.el, h("div", { class: "btnrow" }, save, cancel), msg));
    cancel.addEventListener("click", async () => { if (!form.changed() || await ask(`Discard your changes to ${r.ref}?`, { ok: "Discard", tone: "no", cancel: "Keep editing" })) tr.replaceWith(row); });
    save.addEventListener("click", async () => {
      save.disabled = true;
      try { await api.put("/api/findings/" + r.id, form.value()); await load(); }
      catch (e) { save.disabled = false; msg.className = "msg err"; msg.textContent = e.message; }
    });
    return tr;
  }
  await load();
}

// The fields of a finding, for adding one (r null) and for editing: {el, value(), changed(), reset()}.
let forms = 0;
function findingForm(api, r) {
  const id = "fd" + ++forms + "-", opt = (list, v) => list.map((x) => h("option", { value: x, selected: x === v }, x));
  const area = (key, rows, placeholder) => h("textarea", { id: id + key, rows, placeholder }, r?.[key] || "");
  const text = area("issue", 3, "One precise sentence: who, what, when"), detail = area("detail", 3, "why it matters, what to check (optional)");
  const basis = area("basis", 3, "how it is known: the document, or the check that was run"), result = area("result", 2, "what that showed (optional)"), needs = area("needs", 2, "what would settle it: the next check or document (optional)");
  const st = h("select", { id: id + "st" }, Object.keys(STATUS).map((x) => h("option", { value: x, selected: x === (r?.status || "tip") }, `${x}: ${STATUS[x][0]}`))), cf = h("select", { id: id + "cf" }, opt(CONF, r?.confidence));
  const cat = h("input", { id: id + "cat", placeholder: "credential-gap, conflict-of-interest, note…", value: r?.category || "" }), role = h("input", { id: id + "role", placeholder: "their role in it (optional)", value: r?.role || "" });
  const ev = h("input", { id: id + "ev", placeholder: "EV-0001; EV-0002", value: r?.source_evidence || "" });
  const slotA = h("div"), slotF = h("div");
  let about, finds;
  const pickers = () => {
    about = entityPicker(api, { label: "About", create: true, initial: r?.entity_id ? { id: r.entity_id, name: r.name } : null }); slotA.replaceChildren(about.el);
    finds = findingPicker(api, r?.rests_on || [], r?.id); slotF.replaceChildren(finds.el);
  };
  pickers();
  const value = () => ({ issue: text.value.trim(), detail: detail.value.trim(), entity_id: about.get()?.id || "", category: cat.value.trim(), role: role.value.trim(), status: st.value, confidence: cf.value, basis: basis.value.trim(), result: result.value.trim(), needs: needs.value.trim(),
    source_evidence: ev.value.trim(), rests_on: finds.ids() });
  const start = JSON.stringify(value());
  const el = h("div", { class: "form findingform" }, h("label", { for: id + "issue" }, "Finding"), text, h("label", {}, "About"), slotA, h("label", { for: id + "st" }, "Status"), st, h("label", { for: id + "cf" }, "Confidence"), cf,
    h("label", { for: id + "ev" }, "Evidence"), ev, h("label", { for: id + "basis" }, "Basis"), basis, h("label", { for: id + "result" }, "Result"), result, h("label", { for: id + "needs" }, "Needs"), needs, h("label", { for: id + "detail" }, "Detail"), detail,
    h("label", { for: id + "cat" }, "Category"), cat, h("label", { for: id + "role" }, "Role"), role, h("label", {}, "Rests on"), slotF);
  return { el, value, changed: () => JSON.stringify(value()) !== start, reset: () => { [text, detail, basis, result, needs, ev, cat, role].forEach((x) => { x.value = ""; }); st.value = "tip"; cf.value = "unrated"; pickers(); } };
}

// What people changed on a finding, newest first; loaded when opened.
function editHistory(api, id) {
  const list = h("ul", { class: "runs" }), d = h("details", {}, h("summary", {}, "history"), list);
  const cut = (t) => { t = String(t || "(empty)"); return t.length > 220 ? t.slice(0, 220) + "\u2026" : t; };
  d.addEventListener("toggle", async () => {
    if (!d.open) return;
    const { rows } = await api.get(`/api/findings/${id}/history`);
    list.replaceChildren(...(rows.length ? rows.map((x) => h("li", {}, h("span", { class: "small" }, x.at + (x.actor ? " \u00b7 " + x.actor : "")), Object.entries(x.changes).map(([k, [a, b]]) => h("div", {}, h("strong", {}, ({ issue: "finding", source_evidence: "evidence" }[k] || k) + ": "), cut(a), " \u2192 ", cut(b)))))
      : [h("li", { class: "small" }, "No changes made here yet.")]));
  });
  return d;
}
