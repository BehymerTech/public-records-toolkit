// Findings and claims: what has been found about whom, and the statements the work rests on.
import { h, qs, evLinks, pager, sortHead, commentsToggle, md } from "/app.js";

const PAGE = 50;
const STATUS = ["draft", "supported", "disputed", "retracted"], CONF = ["unrated", "low", "medium", "high"];

// Pick findings by searching: returns {el, ids()} ; `initial` is [{id, label}]. onChange fires after each add or remove.
function findingPicker(api, initial = [], onChange = () => {}) {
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
      hits.replaceChildren(...d.rows.filter((r) => !chosen.has(r.id)).map((r) => {
        const label = (r.name ? r.name + ": " : "") + r.issue, b = h("button", { class: "link" }, "add");
        b.addEventListener("click", () => { chosen.set(r.id, label); hits.replaceChildren(); q.value = ""; drawChips(); onChange(); });
        return h("li", {}, label, " ", b);
      }));
    }, 250);
  });
  drawChips();
  return { el: h("div", {}, chips, q, hits), ids: () => [...chosen.keys()] };
}

export async function render(root, api, arg = "") {
  const tab = arg.startsWith("claims") ? "claims" : "findings";
  const one = arg.startsWith("claims/") ? decodeURIComponent(arg.slice(7)) : /^[0-9a-f-]{36}$/.test(arg) ? arg : "";   // #findings/<id> or #findings/claims/<ref>: just that one
  root.append(h("h2", {}, "Findings and claims"),
    h("p", { class: "small" }, h("a", { href: "#findings", "aria-current": tab === "findings" ? "page" : false }, "Findings"), " · ", h("a", { href: "#findings/claims", "aria-current": tab === "claims" ? "page" : false }, "Claims")));
  if (one) root.append(h("p", { class: "notice" }, `Showing one ${tab === "claims" ? "claim" : "finding"}. `, h("a", { href: tab === "claims" ? "#findings/claims" : "#findings" }, "Show all")));
  return tab === "claims" ? claims(root, api, one) : findings(root, api, one);
}

async function findings(root, api, one = "") {
  const f = { q: "", category: "", status: "", hide_cleared: one ? "" : (localStorage.getItem("prt-hide-cleared") === "0" ? "" : "1"), offset: 0, sort: "", dir: "", id: one };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const picked = new Set();                                     // finding ids ticked for a group change; kept while you page and filter
  let statuses = [], shown = [];
  const selAll = h("input", { type: "checkbox", "aria-label": "Select every finding on this page" });
  const bulkMsg = h("span", { class: "small", role: "status" }), bulkSel = h("select", { id: "b-status", "aria-label": "New status for the selected findings" });
  const bulkGo = h("button", { class: "primary", type: "button" }, "Apply");
  const bulkClear = h("button", { class: "secondary", type: "button" }, "Clear selection");
  const bulk = h("div", { class: "filters", hidden: true }, h("strong", {}, ""), h("div", {}, h("label", { for: "b-status" }, "Set status to"), bulkSel), bulkGo, bulkClear, bulkMsg);
  const paintBulk = () => {
    bulk.hidden = picked.size === 0; bulk.firstChild.textContent = `${picked.size} selected`;
    selAll.checked = shown.length > 0 && shown.every((r) => picked.has(r.id)); selAll.indeterminate = !selAll.checked && shown.some((r) => picked.has(r.id));
    bulkGo.textContent = `Apply to ${picked.size}`;
  };
  selAll.addEventListener("change", () => { shown.forEach((r) => (selAll.checked ? picked.add(r.id) : picked.delete(r.id))); body.querySelectorAll("input.pick").forEach((b) => { b.checked = selAll.checked; }); paintBulk(); });
  bulkClear.addEventListener("click", () => { picked.clear(); body.querySelectorAll("input.pick").forEach((b) => { b.checked = false; }); paintBulk(); });
  bulkGo.addEventListener("click", async () => {
    if (!picked.size || !bulkSel.value) return;
    try {
      const r = await api.post("/api/findings/status", { ids: [...picked], status: bulkSel.value });
      bulkMsg.textContent = `${r.changed} changed to ${bulkSel.value}` + (r.unchanged ? `, ${r.unchanged} already were` : "") + (r.missing.length ? `, ${r.missing.length} not found` : "") + ".";
      picked.clear(); load();
    } catch (e) { bulkMsg.textContent = "could not save: " + e.message; }
  });
  const hide = h("input", { id: "f-hide", type: "checkbox", checked: f.hide_cleared === "1" });
  hide.addEventListener("change", () => { f.hide_cleared = hide.checked ? "1" : ""; localStorage.setItem("prt-hide-cleared", hide.checked ? "1" : "0"); go(); });
  const cat = h("select", { id: "f-cat" }, [h("option", { value: "" }, "Any")]), st = h("select", { id: "f-st" }, [h("option", { value: "" }, "Any")]);
  const search = h("input", { id: "f-q", type: "search", placeholder: "person, issue, detail, role", autocomplete: "off" });
  let timer, facets = false;
  const go = () => { f.offset = 0; load(); };
  cat.addEventListener("change", () => { f.category = cat.value; go(); });
  st.addEventListener("change", () => { f.status = st.value; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });
  root.append(summary, h("div", { class: "filters" }, h("div", {}, h("label", { for: "f-cat" }, "Category"), cat), h("div", {}, h("label", { for: "f-st" }, "Status"), st), h("div", {}, h("label", { for: "f-q" }, "Search"), search), h("label", { class: "check", for: "f-hide" }, hide, "hide cleared")),
    bulk, h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: selAll }, { label: "Who", key: "name" }, { label: "Category", key: "category" }, { label: "Status", key: "status" }, { label: "Role", key: "role" }, { label: "Issue", key: "issue" }, { label: "Evidence", key: "evidence" }, { label: "Date", key: "updated" }], f, load), body)), pg);
  async function load() {
    const d = await api.get("/api/findings" + qs({ ...f, limit: PAGE }));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 8, class: "empty" }, "No datastore in this case yet."))); return; }
    if (!facets) {
      cat.append(...Object.entries(d.facets.category).map(([k, n]) => h("option", { value: k }, `${k || "(none)"} (${n})`)));
      st.append(...Object.entries(d.facets.status).map(([k, n]) => h("option", { value: k }, `${k || "(none)"} (${n})`)));
      facets = true;
    }
    statuses = d.statuses; shown = d.rows;
    bulkSel.replaceChildren(...statuses.map((k) => h("option", { value: k }, k)));
    summary.textContent = `${d.total.toLocaleString()} findings` + (f.hide_cleared === "1" && d.cleared_count ? ` (${d.cleared_count.toLocaleString()} cleared hidden)` : "") + ".";
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => {
      const more = h("details", {}, h("summary", {}, "detail"), h("p", { class: "small" }, r.detail || "(none)"), r.notified ? h("p", { class: "small" }, "Told: " + r.notified) : "");
      more.append(commentsToggle(api, "finding", r.id));
      const box = h("input", { type: "checkbox", class: "pick", "aria-label": "Select " + (r.name || "finding") + ": " + r.issue, checked: picked.has(r.id) });
      box.addEventListener("change", () => { box.checked ? picked.add(r.id) : picked.delete(r.id); paintBulk(); });
      const st1 = h("select", { "aria-label": "Status of " + (r.name || "finding") + ": " + r.issue }, [...new Set([r.status, ...statuses])].filter((v) => v !== "").map((v) => h("option", { value: v, selected: v === r.status }, v)));
      const note = h("div", { class: "small", role: "status" });
      st1.addEventListener("change", async () => { try { await api.put(`/api/findings/${r.id}/status`, { status: st1.value }); r.status = st1.value; note.textContent = "saved"; if (f.hide_cleared === "1") load(); } catch (e) { note.textContent = "could not save: " + e.message; } });
      const hist = h("details", {}, h("summary", {}, "status history"), h("ul", { class: "runs" }));
      hist.addEventListener("toggle", async () => { if (!hist.open) return; const d2 = await api.get(`/api/findings/${r.id}/history`); hist.lastChild.replaceChildren(...(d2.rows.length ? d2.rows.map((x) => h("li", {}, `${x.changed_at.replace("T", " ")}: ${x.old_status || "(none)"} \u2192 ${x.new_status}`)) : [h("li", { class: "small" }, "No changes made here yet.")])); });
      return h("tr", {}, h("td", {}, box), h("td", {}, r.entity_id ? h("a", { href: "#entities/" + r.entity_id }, r.name) : ""), h("td", {}, h("span", { class: "badge pending" }, r.category || "")), h("td", {}, st1, note, hist),
        h("td", { class: "cell-title" }, r.role), h("td", { class: "cell-title" }, r.issue, r.claims.length ? h("div", { class: "small" }, "Claims resting on this: ", r.claims.map((c, i) => [i ? ", " : "", h("a", { href: "#findings/claims/" + encodeURIComponent(c) }, c)])) : "", more), h("td", {}, evLinks(r.source_evidence)), h("td", { class: "small" }, r.updated || ""));
    }) : [h("tr", {}, h("td", { colspan: 8, class: "empty" }, "No findings match."))]));
    paintBulk();
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}

async function claims(root, api, one = "") {
  const f = { q: "", status: "", confidence: "", offset: 0, sort: "", dir: "", ref: one };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const opt = (list, any = true) => [any ? h("option", { value: "" }, "Any") : "", ...list.map((v) => h("option", { value: v }, v))];
  const st = h("select", { id: "c-st" }, opt(STATUS)), cf = h("select", { id: "c-cf" }, opt(CONF));
  const search = h("input", { id: "c-q", type: "search", placeholder: "claim, basis, ref", autocomplete: "off" });
  let timer;
  const go = () => { f.offset = 0; load(); };
  st.addEventListener("change", () => { f.status = st.value; go(); });
  cf.addEventListener("change", () => { f.confidence = cf.value; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });

  const text = h("textarea", { id: "n-claim", rows: 2, placeholder: "The statement, as precisely as you can state it" });
  const nst = h("select", { id: "n-st" }, opt(STATUS, false)), ncf = h("select", { id: "n-cf" }, opt(CONF, false));
  const basis = h("input", { id: "n-basis", size: 50, placeholder: "how it is known: the document, or the command that was run" });
  const nev = h("input", { id: "n-ev", size: 24, placeholder: "EV-0001; EV-0002" });
  const nfind = findingPicker(api);
  const msg = h("p", { class: "msg", role: "status" });
  const add = h("button", { class: "primary" }, "Add claim");
  add.addEventListener("click", async () => {
    try { await api.post("/api/claims", { claim: text.value, status: nst.value, confidence: ncf.value, basis: basis.value, source_evidence: nev.value, finding_ids: nfind.ids() }); text.value = basis.value = nev.value = ""; nfind.el.replaceWith(Object.assign(nfind, findingPicker(api)).el); msg.className = "msg ok"; msg.textContent = "Added."; go(); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  root.append(summary,
    h("details", { class: "gap" }, h("summary", {}, "Add a claim"), h("p", { class: "small" }, "A claim can be marked supported only with a basis and the evidence it rests on; otherwise leave it as a draft."),
      h("div", { class: "form" }, h("label", { for: "n-claim" }, "Claim"), text, h("label", { for: "n-st" }, "Status"), nst, h("label", { for: "n-cf" }, "Confidence"), ncf, h("label", { for: "n-basis" }, "Basis"), basis, h("label", { for: "n-ev" }, "Evidence"), nev, h("label", {}, "Findings it rests on"), nfind.el), add, msg),
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "c-st" }, "Status"), st), h("div", {}, h("label", { for: "c-cf" }, "Confidence"), cf), h("div", {}, h("label", { for: "c-q" }, "Search"), search)),
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "Ref", key: "ref" }, { label: "Claim", key: "claim" }, { label: "Status", key: "status" }, { label: "Confidence", key: "confidence" }, { label: "About", key: "subject" }, { label: "Evidence" }, { label: "Date", key: "updated" }], f, load), body)), pg);

  async function load() {
    const d = await api.get("/api/claims" + qs({ ...f, limit: PAGE }));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 7, class: "empty" }, "No datastore in this case yet."))); return; }
    summary.textContent = `${d.total.toLocaleString()} claims · ` + STATUS.map((s) => `${d.counts[s] || 0} ${s}`).join(" · ");
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => {
      const s = h("select", { "aria-label": "Status of " + r.ref }, STATUS.map((v) => h("option", { value: v, selected: v === r.status }, v)));
      const c = h("select", { "aria-label": "Confidence of " + r.ref }, CONF.map((v) => h("option", { value: v, selected: v === r.confidence }, v)));
      const note = h("div", { class: "small" });
      const save = async (body) => { try { await api.put("/api/claims/" + r.id, body); note.textContent = "saved"; } catch (e) { note.textContent = e.message; note.className = "small warnflag"; load(); } };
      s.addEventListener("change", () => save({ status: s.value })); c.addEventListener("change", () => save({ confidence: c.value }));
      return h("tr", {}, h("td", {}, r.ref),
        h("td", { class: "cell-title" }, r.claim, h("details", {}, h("summary", {}, "basis"), r.basis ? md(r.basis, "small") : h("div", { class: "guess" }, "no basis recorded"), r.result ? md("**Result:** " + r.result, "small") : ""),
          h("details", {}, h("summary", {}, `findings (${r.findings.length})`), (() => {
            const fm = h("div", { class: "small", role: "status" });
            const pick = findingPicker(api, r.findings, async () => {
              try { await api.put(`/api/claims/${r.id}/findings`, { finding_ids: pick.ids() }); fm.textContent = "saved"; } catch (e) { fm.textContent = e.message; }
            });
            return h("div", {}, pick.el, fm);
          })()), commentsToggle(api, "claim", r.id)),
        h("td", {}, s, note), h("td", {}, c), h("td", {}, r.subject_entity_id ? h("a", { href: "#entities/" + r.subject_entity_id }, r.subject) : ""), h("td", {}, evLinks(r.source_evidence)), h("td", { class: "small", title: r.created ? "created " + r.created : "" }, r.updated || r.created || ""));
    }) : [h("tr", {}, h("td", { colspan: 7, class: "empty" }, "No claims yet. Add one above, or import an evidence ledger."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}
