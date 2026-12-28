// Actions page: records requests, outreach, drafts and follow-ups. Statuses are guesses until a person confirms them.
import { leave } from "/effects.js";
import { icon } from "/icons.js";
import { addBtn } from "/add.js";
import { speakButton } from "/speak.js";
import { h, qs, evLinks, sortHead, commentsPanel, md, confidenceTag, richPaste, growable } from "/app.js";
import { ask } from "/ask.js";

const STATUSES = ["new", "pending", "with_agency", "on_hold", "complete"];
const DEFAULT_STATUS = "new,pending,with_agency,on_hold";                                       // everything but complete
const SLABEL = (s) => ({ on_hold: "on hold", with_agency: "with agency" })[s] || s;
// On hold asks why; With agency asks which agency. Both answers go in the task's history.
const WHY = { on_hold: "Why is it on hold? (optional; goes in the history)", with_agency: "Which agency has it? (optional; goes in the history, e.g. Ohio Attorney General)" };
// Returns the text for the history ("" when none), or null when the person cancels (the status is then left as it was).
const askWhy = (api, s) => (s === "with_agency" ? askAgency(api) : WHY[s] ? ask("Put it on hold?", { ok: "Put on hold", input: { label: WHY[s] } }) : Promise.resolve(""));

// A small dialog with one box that suggests as you type (fetched from the server). Resolves to {text, id} (id when a suggestion was picked), or null on cancel.
function pickDialog(api, { label, help, okText, placeholder, url, option }) {
  return new Promise((resolve) => {
    const lid = "pick-list-" + Math.random().toString(36).slice(2);
    const list = h("datalist", { id: lid });
    const input = h("input", { type: "text", list: lid, autocomplete: "off", placeholder });
    const ok = h("button", { type: "submit", class: "go" }, okText), cancel = h("button", { type: "button", class: "stop" }, "Cancel");
    const form = h("form", { method: "dialog" }, h("label", { for: lid + "-in" }, label), input, list, help ? h("p", { class: "small" }, help) : "", h("div", { class: "btnrow" }, ok, cancel));
    input.id = lid + "-in";
    const dlg = h("dialog", { class: "ask" }, form);
    const ids = new Map();                                          // suggestion text -> id
    let timer, seq = 0;
    const fill = async () => {
      const mine = ++seq;
      try {
        const r = await api.get(url + qs({ q: input.value.trim() }));
        if (mine !== seq) return;
        const opts = r.rows.map(option);
        opts.forEach((o) => o.id && ids.set(o.value, o.id));
        list.replaceChildren(...opts.map((o) => h("option", { value: o.value }, o.note || "")));
      } catch { /* suggestions are a help only */ }
    };
    input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(fill, 200); });
    let done = false;
    const finish = (value) => { if (done) return; done = true; if (dlg.open) dlg.close(); dlg.remove(); resolve(value); };
    form.addEventListener("submit", (ev) => { ev.preventDefault(); const t = input.value.trim(); finish({ text: t, id: ids.get(t) || "" }); });
    cancel.addEventListener("click", () => finish(null));
    dlg.addEventListener("cancel", (ev) => { ev.preventDefault(); finish(null); });           // Esc
    dlg.addEventListener("close", () => finish(null));
    document.body.append(dlg); fill(); dlg.showModal(); input.focus();
  });
}
// With agency: suggests organizations from the case as you type (agencies already used as recipients first). Resolves to the text, or null.
const askAgency = (api) => pickDialog(api, { label: "Which agency has it? (optional; goes in the history)", help: "Suggestions come from the organizations in the case; any other name is kept as typed.",
  okText: "Mark with agency", placeholder: "Start typing: Ohio Attorney General…", url: "/api/actions/agencies",
  option: (x) => ({ value: x.name, note: x.n ? `recipient of ${x.n} task${x.n === 1 ? "" : "s"}` : "" }) }).then((r) => (r ? r.text : null));
// Choose a parent task: suggests tasks by reference or title. Resolves to the task's id (or the typed reference), or null.
export const askTask = (api, label = "Track under which task?") => pickDialog(api, { label, help: "Type a reference (such as 33) or words from the title, then pick from the list.",
  okText: "Choose", placeholder: "Reference or title…", url: "/api/actions/suggest",
  option: (x) => ({ value: `${x.ref}: ${x.title.replace(/[*_~`]/g, "").slice(0, 80)}`, id: x.id, note: `${SLABEL(x.status)}${x.n ? ` · ${x.n} sub-task${x.n === 1 ? "" : "s"}` : ""}` }) })
  .then((r) => (r ? r.id || r.text.split(":")[0].trim() : null));

const ASSIGNEES = { "": "Anyone (assigned or not)", me: "Me", "me,none": "Me or unassigned", none: "Unassigned" };
const URGENCIES = { "": "Any", critical: "Critical", high: "High", medium: "Medium", low: "Low" };
const OWNERS = { "": "Anyone", you: "Investigator (you)", ai: "AI pass", agency: "Agency", hold: "On hold", done: "Done" };
const AI_FILTERS = { "": "Any", review: "AI result needs my review", queued: "Queued for the AI pass", ai: "AI tasks", human: "Human tasks", reviewed: "Reviewed AI results" };
const KINDS = { records_request: "Records request", outreach: "Outreach", draft: "Draft", follow_up: "Follow-up" };

// What the reference prefixes the toolkit makes mean (other refs come from your own tracker files, such as a records-request list).
export const REF_HELP = {
  DOC: "review a newly filed evidence item (AI pass)", CAP: "capture a page that needs a login (browser service, then AI pass)",
  ADDR: "address workflow: county owner records to accept", BIZ: "tax-exempt status change for a business (IRS lists)",
  ID: "confirm whether two records are the same person (AI pass)", CLM: "re-check a finding whose evidence changed (AI pass)",
  NAR: "write a narrative of a record's ties to the case into its description (AI pass)",
};
export const refHelp = (ref) => REF_HELP[String(ref || "").split("-")[0]] || "";

// A proposed change as one line. A finding is shown in full (its stored summary is cut to fit the log); the rest use their summary.
function changeText(c) {
  if (c.kind !== "finding" || !c.issue) return c.summary;
  return `Finding (${c.category || "note"})${c.about ? " on " + c.about : ""}: ${c.issue}`;
}
// A change as it is read aloud: what it would record, how sure the AI pass is, and the words in the evidence it rests on.
function spokenChange(c) {
  return [changeText(c) + ".", c.kind === "finding" && c.detail ? c.detail : "", c.note ? `Note: ${c.note}` : "", c.confidence ? `Confidence: ${c.confidence}.` : "",
    c.quote ? `${c.evidence || "The evidence"} says: “${c.quote}”` : "", c.reason && c.status === "proposed" ? `Note: ${c.reason}.` : ""].filter(Boolean).join("\n\n");
}
// A field name as a label: "address_on_filing" -> "Address on filing".
const fieldLabel = (f) => { const t = String(f || "fact").replace(/_/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
// A proposed change laid out in parts: the headline says what kind of change and to whom (names in bold), then the value on its own line.
// Falls back to the stored summary for changes recorded before the parts were kept.
function changeView(c) {
  const B = (t) => h("strong", {}, t);
  if (c.kind === "fact" && c.field && c.about) {
    const v = c.field === "statement" ? `“${c.value}”` : c.value;
    return [h("div", { class: "chgwhat" }, "Add ", B(fieldLabel(c.field)), " to ", B(c.about), c.when ? h("span", { class: "small" }, " · " + c.when) : ""),
            h("div", { class: "chgvalue" }, v)];
  }
  if (c.kind === "link" && c.from_name && c.to_name)
    return [h("div", { class: "chgwhat" }, "Link ", B(c.from_name), " → ", B(c.to_name)), c.link_kind ? h("div", { class: "chgvalue" }, c.link_kind) : ""];
  if (c.kind === "finding" && c.issue)
    return [h("div", { class: "chgwhat" }, B("Finding"), ` (${c.category || "note"})`, c.about ? [" on ", B(c.about)] : ""), h("div", { class: "chgvalue" }, c.issue)];
  return [h("div", { class: "chgwhat" }, c.summary)];
}
// The exact passage the change rests on, in quotation marks, with "…" where it starts or stops partway through a sentence of the evidence.
function quoted(c) {
  const [before, after] = c.quote_cut || [false, false];
  return `“${before ? "…" : ""}${c.quote}${after ? "…" : ""}”`;
}

export async function render(root, api, arg = "") {
  if (/^[0-9a-f-]{36}$/.test(arg)) return detail(root, api, arg);
  const byRef = arg.startsWith("ref:") ? decodeURIComponent(arg.slice(4)) : "";      // #triage/ref:DOC-EV-0001: that task in the list, with its AI result and proposed changes
  const f = { status: byRef || STATUSES.includes(arg) ? (byRef ? "" : arg) : (arg === "all" ? "" : DEFAULT_STATUS), kind: "", q: byRef, ai: arg === "ai-review" ? "review" : "", owner: ["you", "ai", "agency"].includes(arg) ? arg : "", attention: arg === "attention" ? "1" : "", assignee: arg === "mine" ? "me" : "", urgency: ["critical", "high"].includes(arg) ? arg : "", sort: "", dir: "" };
  const picked = new Set();
  const summary = h("p", { class: "small", role: "status" });
  const body = h("tbody");
  let timer;

  // A drop-down of tick boxes: pick several. Nothing ticked (or everything ticked) means any. The value is a comma-separated list.
  function multi(id, label, options, initial) {
    const boxes = options.map(([v, t]) => { const c = h("input", { type: "checkbox", value: v }); return [c, h("label", { class: "check" }, c, " " + t)]; });
    const sum = h("summary", { id, "aria-label": label }), d = h("details", { class: "multi" }, sum, h("div", { class: "multipanel" }, boxes.map((x) => x[1])));
    const names = Object.fromEntries(options), text = () => { const on = boxes.filter(([c]) => c.checked).map(([c]) => names[c.value]); return on.length === 0 || on.length === boxes.length ? "Any" : on.join(", "); };
    Object.defineProperty(d, "value", { get: () => { const on = boxes.filter(([c]) => c.checked).map(([c]) => c.value); return on.length === boxes.length ? "" : on.join(","); },
      set: (v) => { const want = String(v || "").split(",").filter(Boolean); boxes.forEach(([c]) => { c.checked = want.includes(c.value); }); sum.textContent = text(); } });
    boxes.forEach(([c]) => c.addEventListener("change", () => { sum.textContent = text(); }));          // the change then bubbles up to the drop-down's own listener
    document.addEventListener("click", (e) => { if (d.open && !d.contains(e.target)) d.open = false; });
    d.value = initial;
    return d;
  }
  const status = multi("f-status", "Status", STATUSES.map((s) => [s, SLABEL(s)]), f.status);
  const kind = multi("f-kind", "Kind", Object.entries(KINDS), f.kind);
  const ai = h("select", { id: "f-ai", "aria-label": "AI pass" }, Object.entries(AI_FILTERS).map(([k, v]) => h("option", { value: k, selected: k === f.ai }, v)));
  ai.addEventListener("change", () => { f.ai = ai.value; load(); });
  const owner = h("select", { id: "f-owner", "aria-label": "Next owner" }, Object.entries(OWNERS).map(([k, v]) => h("option", { value: k, selected: k === f.owner }, v)));
  owner.addEventListener("change", () => { f.owner = owner.value; load(); });
  const asg = h("select", { id: "f-asg", "aria-label": "Assigned to" }, Object.entries(ASSIGNEES).map(([k, v]) => h("option", { value: k, selected: k === f.assignee }, v)));
  asg.addEventListener("change", () => { f.assignee = asg.value; load(); });
  const urg = h("select", { id: "f-urg", "aria-label": "Urgency" }, Object.entries(URGENCIES).map(([k, v]) => h("option", { value: k, selected: k === f.urgency }, v)));
  urg.addEventListener("change", () => { f.urgency = urg.value; load(); });
  const tiles = h("div", { class: "tiles" });
  let whoami = "";
  const tile = (label, n, apply, cls = "", why = "") => { const b = h("button", { type: "button", class: "tile " + cls, title: why ? "Show these: " + why : "Show these" }, h("span", { class: "n" }, String(n ?? 0)), h("span", { class: "l" }, label)); b.addEventListener("click", () => { Object.assign(f, { status: DEFAULT_STATUS, kind: "", q: "", ai: "", owner: "", assignee: "", urgency: "", attention: "" }, apply); syncControls(); load(); }); return b; };
  const syncControls = () => { status.value = f.status; kind.value = f.kind; ai.value = f.ai; owner.value = f.owner; asg.value = f.assignee; urg.value = f.urgency; search.value = f.q; attn.checked = f.attention === "1"; };
  // Saved filters: named sets of the choices above, kept per person.
  const saved = h("select", { id: "f-saved", "aria-label": "Saved filters" }), saveBtn = h("button", { type: "button", class: "link" }, "save this view"), delBtn = h("button", { type: "button", class: "link", hidden: true }, "delete");
  let savedList = [];
  async function loadSaved() {
    savedList = await api.get("/api/triage/filters").catch(() => []);
    saved.replaceChildren(h("option", { value: "" }, "Saved views…"), ...savedList.map((s) => h("option", { value: s.id }, s.name))); delBtn.hidden = true;
  }
  saved.addEventListener("change", () => { const s = savedList.find((x) => x.id === saved.value); delBtn.hidden = !s; if (!s) return; Object.assign(f, { status: "", kind: "", q: "", ai: "", owner: "", assignee: "", urgency: "", attention: "", sort: "", dir: "" }, s.params); syncControls(); load(); });
  saveBtn.addEventListener("click", async () => { const name = await ask("Save this view", { ok: "Save", input: { label: "Name", required: true } }); if (!name) return; await api.post("/api/triage/filters", { name, params: f }); await loadSaved(); });
  delBtn.addEventListener("click", async () => { if (saved.value) { await api.del("/api/triage/filters/" + saved.value); await loadSaved(); } });
  // Bulk actions on the ticked rows.
  const bulkMsg = h("span", { class: "small", role: "status" });
  const bulkSel = h("select", { id: "bulk-op", "aria-label": "Do this to the ticked rows" }, [["", "With the ticked rows…"], ["hand-off-ai", "Send to the AI pass"], ["take-back", "Take back (human task)"], ["assign:me", "Assign to me"], ["assign:", "Unassign"], ["approve-changes", "Approve the AI pass's verified changes"], ["dismiss-changes", "Dismiss the AI pass's proposed changes"], ["accept-all", "Accept all: approve verified changes and accept the AI result"], ["accept", "Accept AI results"], ["reject", "Reject AI results"], ["status:pending", "Mark pending"], ["status:with_agency", "Mark with agency"], ["status:on_hold", "Put on hold"], ["status:complete", "Mark complete"], ["parent", "Put under a parent task…"], ["unparent", "Take out of their parent task"], ["priority:critical", "Priority: critical"], ["priority:high", "Priority: high"], ["priority:low", "Priority: low"], ["priority:", "Priority: automatic"]].map(([v, t]) => h("option", { value: v }, t)));
  const bulkGo = h("button", { type: "button", class: "primary" }, "Apply");
  bulkGo.addEventListener("click", async () => {
    if (!bulkSel.value || !picked.size) { bulkMsg.textContent = "Tick some rows and choose what to do."; return; }
    let [op, ...v] = bulkSel.value.split(":");
    const why = op === "status" ? await askWhy(api, v.join(":")) : "";
    if (why === null) return;
    if (op === "parent") { const p = await askTask(api, `Track the ${picked.size} ticked task${picked.size === 1 ? "" : "s"} under which task?`); if (!p) return; v = [p]; }
    if (op === "unparent") { op = "parent"; v = [""]; }
    try {
      const ids = [...picked], r = await api.post("/api/actions/bulk", { ids, op, value: v.join(":"), why });
      bulkMsg.textContent = `${r.done} done${r.skipped.length ? `; skipped ${r.skipped.join(", ")} (not applicable)` : ""}.`; picked.clear(); bulkSel.value = "";
      const leaving = op === "hand-off-ai" ? ids.map((id) => body.querySelector(`tr[data-id="${id}"]`)).filter((tr) => tr && tr._task && !r.skipped.includes(tr._task.ref)) : [];
      if (leaving.length) leaving.forEach((tr) => dropRow(tr, tr._task, tr._task.status, true));    // sent rows leave like completed ones
      else load();
    }
    catch (e) { bulkMsg.textContent = e.message; }
  });
  const pickAll = h("input", { type: "checkbox", "aria-label": "Tick every row shown" });
  pickAll.addEventListener("change", () => { [...body.querySelectorAll("input.pick")].filter((c) => !c.closest("tr").hidden).forEach((c) => { c.checked = pickAll.checked; c.dispatchEvent(new Event("change")); }); });
  const search = h("input", { id: "f-q", type: "search", placeholder: "title, ref, recipient, next step", autocomplete: "off" });
  const attn = h("input", { id: "f-attn", type: "checkbox", checked: f.attention === "1" });
  attn.addEventListener("change", () => { f.attention = attn.checked ? "1" : ""; load(); });
  status.addEventListener("change", () => { f.status = status.value; load(); });
  kind.addEventListener("change", () => { f.kind = kind.value; load(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); load(); }, 250); });

  const refreshBtn = h("button", { type: "button", class: "iconbtn", title: "Refresh the list (keeps your filters)", "aria-label": "Refresh" }, icon("refresh", 16));
  refreshBtn.addEventListener("click", async () => { refreshBtn.disabled = true; refreshBtn.classList.add("spin"); try { await load(); } finally { refreshBtn.disabled = false; refreshBtn.classList.remove("spin"); } });
  root.append(
    h("h2", {}, "Triage ", refreshBtn), tiles, summary,
    h("div", { class: "filters" },
      h("div", {}, h("label", { for: "f-asg" }, "Assigned to"), asg),
      h("div", {}, h("label", { for: "f-urg" }, "Urgency"), urg),
      h("div", {}, h("label", { for: "f-saved" }, "Saved views"), saved, h("div", { class: "small viewlinks" }, saveBtn, " ", delBtn)),
      h("div", {}, h("label", { for: "f-status" }, "Status"), status),
      h("div", {}, h("label", { for: "f-kind" }, "Kind"), kind),
      h("div", {}, h("label", { for: "f-owner" }, "Next owner"), owner),
      h("div", {}, h("label", { for: "f-ai" }, "AI pass"), ai),
      h("div", {}, h("label", { for: "f-q" }, "Search"), search),
      h("label", { class: "check", for: "f-attn" }, attn, "only what needs attention")),
    h("details", { class: "small reflegend" }, h("summary", {}, "What the reference prefixes mean"),
      h("ul", {}, Object.entries(REF_HELP).map(([k, v]) => h("li", {}, h("code", {}, k + "-"), " " + v)), h("li", {}, "Anything else: a reference from your own tracker files (records requests, follow-up lists)."))),
    h("div", { class: "bulkbar" }, h("label", { class: "check" }, pickAll, "all"), bulkSel, bulkGo, bulkMsg),
    h("div", { class: "tablewrap" }, h("table", {},
      sortHead([{ label: "Ref", key: "ref" }, { label: "Created", key: "created" }, { label: "Kind", key: "kind" }, { label: "Title", key: "title" }, { label: "Evidence", key: "evidence" }, { label: "Status", key: "status", cls: "col-status" }], f, () => load()), body)));

  function pick(a) {
    const c = h("input", { type: "checkbox", class: "pick", "aria-label": "Tick " + a.ref, checked: picked.has(a.id) });
    c.addEventListener("change", () => { c.checked ? picked.add(a.id) : picked.delete(a.id); });
    return h("span", {}, c, " ");
  }
  function row(a) {
    const sel = h("select", { "aria-label": `Status of ${a.ref}` }, STATUSES.map((s) => h("option", { value: s, selected: s === a.status }, SLABEL(s))));
    const note = h("div", { class: "guess" }, a.status_basis === "manual" ? "confirmed" : "guessed from wording; not yet confirmed");
    sel.addEventListener("change", async () => {
      try {
        const why = await askWhy(api, sel.value);
        if (why === null) { sel.value = a.status; return; }
        const was = a.status;
        await api.put(`/api/actions/${a.id}/status`, { status: sel.value, why });
        note.textContent = "confirmed";
        a.status_basis = "manual";
        if (sel.value === "complete" && hidesComplete()) { dropRow(sel.closest("tr"), a, was); return; }
        load(false);
      } catch (e) { note.textContent = "could not save: " + e.message; }
    });
    return Object.assign(h("tr", { "data-id": a.id },
      h("td", {}, pick(a), h("a", { class: "refl", href: "#triage/" + a.id, title: refHelp(a.ref) || "open this task" }, a.ref)), h("td", { class: "small nowrap" }, a.created || ""), h("td", {}, KINDS[a.kind] || a.kind),
      h("td", { class: "cell-title" }, h("a", { href: "#triage/" + a.id }, a.title), familyLine(a), ownerLine(a), when(a), a.status_text ? h("div", { class: "small" }, a.status_text) : "", a.next_step ? h("div", { class: "small" }, "Next: " + a.next_step) : "", inlineComments(a, aiBlock(a))),
      h("td", {}, evLinks(a.source_evidence)),
      h("td", { class: "col-status" }, sel, note, h("div", { class: "small" }, "Phase: " + a.phase), a.attention.length ? h("div", { class: "warnflag small" }, a.attention.join("; ")) : "")), { _task: a });
  }
  // Sub-tasks: a parent shows a toggle that opens its sub-tasks right under it (remembered); a sub-task whose parent is not in the list says what it is part of.
  const opened = new Set(JSON.parse(localStorage.getItem("triage.open") || "[]"));
  function familyLine(a) {
    const bits = [];
    if (a.child_count) {
      const t = h("button", { type: "button", class: "link subtoggle", "aria-expanded": String(opened.has(a.id)) }, "");
      const label = () => { t.textContent = `${opened.has(a.id) ? "▾" : "▸"} ${a.child_count} sub-task${a.child_count === 1 ? "" : "s"}`; t.setAttribute("aria-expanded", String(opened.has(a.id))); };
      t.addEventListener("click", () => { opened.has(a.id) ? opened.delete(a.id) : opened.add(a.id); localStorage.setItem("triage.open", JSON.stringify([...opened])); label(); showKids(a.id); });
      label(); bits.push(t);
    }
    if (a.parent_ref && !a._nested) bits.push(h("span", {}, "Part of ", h("a", { href: "#triage/" + a.parent_id, title: a.parent_title || "" }, a.parent_ref)));
    return bits.length ? h("div", { class: "small family" }, ...bits.flatMap((b, i) => (i ? [" · ", b] : [b]))) : "";
  }
  // Show or hide the rows under a parent: a row is shown when every parent above it in the list is open.
  function showKids() {
    body.querySelectorAll("tr[data-parent]").forEach((tr) => {
      let p = tr.dataset.parent, show = true;
      while (p) { if (!opened.has(p)) { show = false; break; } const up = body.querySelector(`tr[data-id="${p}"]`); p = up && up.dataset.parent; }
      tr.hidden = !show;
    });
  }
  // Put each sub-task right after its parent when both are in the list (any depth); the rest keep the server's order.
  function nest(rows) {
    const byId = new Map(rows.map((r) => [r.id, r])), kids = new Map(), out = [];
    rows.forEach((r) => { if (r.parent_id && byId.has(r.parent_id)) { r._nested = true; (kids.get(r.parent_id) || kids.set(r.parent_id, []).get(r.parent_id)).push(r); } });
    const put = (r, depth, seen) => { if (seen.has(r.id)) return; seen.add(r.id); r._depth = depth; out.push(r); (kids.get(r.id) || []).forEach((k) => put(k, depth + 1, seen)); };
    const seen = new Set();
    rows.filter((r) => !r._nested).forEach((r) => put(r, 0, seen));
    rows.forEach((r) => put(r, 0, seen));                              // anything left (a loop in bad data) still shows
    return out;
  }
  function placed(a) {
    const tr = row(a);
    if (a._nested) { tr.dataset.parent = a.parent_id; tr.classList.add("subrow"); tr.style.setProperty("--depth", a._depth); }
    return tr;
  }

  // A task marked complete leaves the list at once (unless the Status filter shows completed tasks), so the queue gets shorter as you work.
  // A one-line note takes its place for a few seconds, with Undo, which puts the old status back.
  const hidesComplete = () => !!f.status && !f.status.split(",").includes("complete");
  // Sending a task to the AI pass takes it off the list the same way (it becomes pending, waiting on the AI); Undo takes it back and restores the status.
  function dropRow(tr, a, was, sent = false) {
    if (!tr) return load();
    const undo = h("button", { class: "link", type: "button" }, "Undo");
    const gone = h("tr", { class: "rowgone", "data-ref": a.ref }, h("td", { colspan: 6, class: "small" }, h("span", { class: "badge " + (sent ? "pending" : "complete") }, sent ? "Sent" : "Done"),
      sent ? ` ${a.ref} sent to the AI pass (now pending) and taken off this list. ` : ` ${a.ref} marked complete${a.child_count ? `, with its open sub-tasks (Undo reopens them too)` : ""} and taken off this list. `, undo));
    let t;
    undo.addEventListener("click", async () => {
      clearTimeout(t); undo.disabled = true;
      try { if (sent) await api.put(`/api/actions/${a.id}/hand-off`, { to: "you" }); if (was !== (sent ? "pending" : "complete")) await api.put(`/api/actions/${a.id}/status`, { status: was, why: "undo" }); } finally { load(); }
    });
    leave(tr).then(() => { tr.replaceWith(gone); blip(body); t = setTimeout(() => { gone.classList.add("rowleaving"); setTimeout(() => gone.remove(), 300); }, 8000); });   // the effect is chosen in Settings > Appearance
    load(false);                                                                  // tiles and counts catch up; the rest of the list stays where it is
  }
  // To, sent and due, one quiet line under the title (they were three narrow columns)
  function when(a) {
    const bits = [a.to_name ? "To " + a.to_name : "", a.sent_date ? `sent ${a.sent_date}${a.age_days != null ? ` (${a.age_days === 0 ? "today" : a.age_days === 1 ? "yesterday" : a.age_days + " days ago"})` : ""}` : "", a.due_date ? "due " + a.due_date : ""].filter(Boolean);
    return bits.length ? h("div", { class: "small rowwhen" }, bits.join(" · ")) : "";
  }

  // Whose turn it is, and the button that passes the task on: to the AI pass (with every comment so far) or back to the investigator.
  function ownerLine(a) {
    const who = { you: "Investigator", ai: "AI pass", agency: "Agency", done: "Done" }[a.owner] || a.owner;
    const urgent = ["critical", "high"].includes(a.urgency) && a.owner !== "done";
    const line = h("div", { class: "small" }, h("span", { class: "badge waiting " + (urgent ? "urg-" + a.urgency : a.owner === "you" ? "new" : a.owner === "done" ? "complete" : "pending"), title: `Urgency ${a.urgency}${a.urgency_why ? ": " + a.urgency_why : ""}. ${a.owner_why}` },
      (a.owner === "done" ? "Done" : a.owner === "you" && !a.assignee ? "In the triage queue" : "Waiting on " + (a.owner === "you" ? (a.assignee && a.assignee === whoami ? "you" : a.assignee) : who.toLowerCase().replace("ai pass", "the AI pass").replace("agency", "the agency"))) + (urgent ? " · " + a.urgency : "")), " " + a.owner_why + (a.assignee && a.owner !== "you" ? " · assigned to " + a.assignee : ""));
    const pass = async (to) => { try { await api.put(`/api/actions/${a.id}/hand-off`, { to }); to === "ai" ? dropRow(line.closest("tr"), a, a.status, true) : load(); } catch (e) { line.textContent = "could not pass it on: " + e.message; } };
    if (a.owner === "you" || a.owner === "agency") {
      const b = h("button", { class: "link", type: "button", title: "Queue this for the AI pass again; it will read your comments and its earlier write-up" }, "send to the AI pass");
      b.addEventListener("click", () => pass("ai")); line.append(" · ", b);
    } else if (a.owner === "ai") {
      const b = h("button", { class: "link", type: "button" }, "take it back"); b.addEventListener("click", () => pass("you")); line.append(" · ", b);
    }
    return line;
  }

  // The AI pass: who may work the task first, and what the AI wrote. Its result is a suggestion until a person accepts or rejects it.
  // The AI pass's changes for one task. Each one is decided on its own: the click shows what is happening right on that line ("applying…", then what was
  // recorded and by whom, highlighted briefly) and only this block is redrawn, from a fresh read of that task's changes. Nothing else on the page reloads.
  function changesBlock(a, flashId = "", say = "") {
    const holder = h("div", { class: "aichanges", role: "group", "aria-label": "Changes by the AI pass" });
    const redraw = async (flash, msg) => { try { a.changes = await api.get(`/api/actions/${a.id}/changes`); } catch (e) { msg = "saved, but could not re-read the list: " + e.message; } holder.replaceWith(changesBlock(a, flash, msg)); };
    const ch = a.changes || [];
    const say_ = h("div", { class: "small chgsay", role: "status" }, say);
    const run = async (li, working, call, flash) => {                  // `call` may return {note}: said under the list once it is redrawn
      li.classList.add("chg-busy"); li.querySelectorAll("button").forEach((x) => (x.disabled = true));
      const st = li.querySelector(".chgstate"); st.textContent = working;
      try { const r = await call(); await redraw(flash, r && r.note === "already recorded" ? "That change was already in the case (from the same evidence), so nothing was added; it is closed as dismissed." : ""); }
      catch (e) { li.classList.remove("chg-busy"); li.querySelectorAll("button").forEach((x) => (x.disabled = false)); st.textContent = ""; li.querySelector(".chgerr").textContent = "Not saved: " + e.message; }
    };
    const btn = (t, fn, cls = "secondary") => { const b = h("button", { type: "button", class: cls }, t); b.addEventListener("click", fn); return b; };
    const LABEL = { applied: "recorded", proposed: "needs approval", dismissed: "dismissed", undone: "undone" };
    const outcome = (c) => c.status === "applied" ? `Recorded${c.decided_by ? (c.decided_by === "ai" ? " automatically" : " by " + c.decided_by) : ""}` : c.status === "dismissed" ? `Dismissed${c.decided_by ? " by " + c.decided_by : ""}${/^already/.test(c.reason || "") ? " (already recorded, nothing added)" : ""}` : c.status === "undone" ? `Undone${c.decided_by ? " by " + c.decided_by : ""}` : "";
    const item = (c) => {
      const li = h("li", { class: "chg-" + c.status + (c.id === flashId ? " chg-flash" : ""), "data-id": c.id });
      const decide = (action, working, flash) => () => run(li, working, () => api.put("/api/enrichments/" + c.id, { action }), c.id);
      // an end that names no record yet: say what it is, and approving creates the record (the normal way) before the change is recorded
      const picks = (c.missing || []).map((m) => {
        const opts = [...(m.matches || []).map((x) => h("option", { value: "use:" + x.id, selected: m.guess === "use:" + x.id }, `Use ${x.name}${(m.matches || []).filter((y) => y.name === x.name).length > 1 ? " (" + x.type + ")" : ""}: ${x.why}`)),
          ...["Business", "Person", "Address"].map((t) => h("option", { value: "new:" + t, selected: m.guess === t }, `Create a new ${t.toLowerCase()} named ${m.name}`))];
        return { m, sel: h("select", { "aria-label": `What is ${m.name}?` }, opts) };
      });
      const makeAndApply = () => run(li, "applying…", () => api.put("/api/enrichments/" + c.id, { action: "apply",
        use: Object.fromEntries(picks.filter((x) => x.sel.value.startsWith("use:")).map((x) => [x.m.slot, x.sel.value.slice(4)])),
        create: Object.fromEntries(picks.filter((x) => x.sel.value.startsWith("new:")).map((x) => [x.m.slot, x.sel.value.slice(4)])) }), c.id);
      li.append(speakButton(() => spokenChange(c), `${a.ref}: change by the AI pass`, "Read this change aloud"), " ",
        h("span", { class: "badge " + (c.status === "applied" ? "complete" : c.status === "proposed" ? "new" : "") }, LABEL[c.status] || c.status), " ",
        c.from_ref ? [h("a", { class: "badge", href: "#triage/" + c.from_id, title: "Waiting on this sub-task; deciding it here decides it there" }, "from " + c.from_ref), " "] : "",
        h("div", { class: "chgbody" + (c.status === "dismissed" ? " struck" : "") }, changeView(c)), c.kind === "finding" && c.detail ? h("div", { class: "small chgdetail" }, c.detail) : "",
        c.note ? h("div", { class: "small chgnote" }, h("strong", {}, "Note "), c.note) : "",
        c.evidence || c.quote ? h("div", { class: "small chgevidence" }, h("strong", {}, "Evidence "), c.evidence ? h("a", { href: "#evidence/" + c.evidence }, c.evidence) : "",
          c._same ? " · same passage as the change above" : c.quote ? [" ", h("q", { class: "chgquote" }, quoted(c).slice(1, -1))] : "") : "",
        h("div", { class: "small" }, h("strong", {}, "Confidence "), confidenceTag(c.confidence), c.reason && c.status === "proposed" ? " · " + c.reason : ""),
        h("div", { class: "small chgoutcome" }, outcome(c)), h("span", { class: "small chgstate", role: "status" }), h("span", { class: "small msg err chgerr" }), " ",
        c.status === "applied" ? btn("Undo", decide("undo", "undoing…")) : c.status === "proposed" && c.evidence && c.quote ? h("span", {},
          picks.length ? h("div", { class: "small chgcreate" }, "No record is named exactly this: ", picks.map((x) => h("div", {}, `“${x.m.name}” → `, x.sel)), btn("Apply with this choice", makeAndApply, "go")) : btn("Apply", decide("apply", "applying…"), "go"), " ", btn("Dismiss", decide("dismiss", "dismissing…"), "no")) : "");
      return li;
    };
    const fromSubs = ch.filter((c) => c.from_ref).length;
    const waiting = ch.filter((c) => c.status === "proposed");
    const readAll = waiting.length > 1 ? [speakButton(() => waiting.map((c, i) => `Change ${i + 1} of ${waiting.length}. ${spokenChange(c)}`).join("\n\n"), `${a.ref}: changes waiting`, "Read every waiting change aloud"), " "] : "";
    const head = [...readAll, h("strong", {}, "Changes by the AI pass"), " ", h("span", { class: "small" }, `${ch.filter((c) => c.status === "proposed").length} waiting${fromSubs ? ` (${fromSubs} from sub-tasks)` : ""} · ${ch.filter((c) => c.status === "applied").length} recorded · ${ch.filter((c) => c.status === "dismissed").length} dismissed`)];
    holder.append(...head, say_, h("ul", {}, ch.map((c, i) => { c._same = i > 0 && ch[i - 1].evidence === c.evidence && ch[i - 1].quote === c.quote && !!c.quote; return item(c); })));
    return holder;
  }

  function aiBlock(a) {
    const box = h("div", { class: "small" });
    const state = a.review_state === "needed" ? "AI result waiting for your review" : a.review_state === "accepted" ? "AI result accepted" : a.review_state === "rejected" ? "AI result rejected; now a human task"
      : a.ai_state === "queued" ? "queued for the AI pass" : a.ai_state === "working" ? "the AI pass is working on it" : a.ai_class === "ai" ? "AI task" : "human task";
    const flip = h("button", { class: "link", type: "button", title: "Choose who works this first" }, a.ai_class === "ai" ? "make it a human task" : "send it to the AI pass");
    flip.addEventListener("click", async () => {
      const toAi = a.ai_class !== "ai";
      try { await api.put(`/api/actions/${a.id}/ai-class`, { class: toAi ? "ai" : "human" }); toAi && !["complete", "on_hold", "with_agency"].includes(a.status) ? dropRow(box.closest("tr"), a, a.status, true) : load(); } catch (e) { box.textContent = "could not save: " + e.message; }
    });
    box.append(h("span", { class: "badge " + (a.review_state === "needed" ? "new" : "") }, "AI pass"), " " + state + " · ", flip);
    const nWait = (a.changes || []).filter((c) => c.status === "proposed" && c.evidence && c.quote && /^stated|^automatic|^findings are/.test(c.reason)).length;
    let every = null;                                                  // only when verified changes are waiting; shown at the bottom, after the list
    if (nWait > 0) {
      every = h("button", { class: "go", type: "button", title: "Approve every verified change below and accept the AI's write-up" }, nWait ? `Accept all (${nWait} change${nWait > 1 ? "s" : ""}${a.review_state === "needed" ? " and the write-up" : ""})` : "Accept all");
      every.addEventListener("click", async () => { every.disabled = true; every.textContent = "accepting…"; try { await api.post("/api/actions/bulk", { ids: [a.id], op: "accept-all" }); load(); } catch (e) { box.append(h("span", { class: "msg err" }, " could not accept: " + e.message)); every.disabled = false; } });
    }
    if ((a.changes || []).length) box.append(changesBlock(a));
    if (a.ai_result) {
      // one decision: Accept or Reject, with an optional comment and what happens next (one set of controls instead of four buttons)
      const note = richPaste(h("textarea", { rows: 2, "aria-label": "Your comment (optional)", placeholder: "Comment (optional, Markdown works)" }));
      const thenSel = h("select", { "aria-label": "Then" }, [["", "Then: I decide the next step"], ["close", "Then: close the task (complete)"], ["ai", "Then: send it back to the AI pass"]].map(([v, t]) => h("option", { value: v }, t)));
      const dec = (accepted) => async () => { try { await api.put(`/api/actions/${a.id}/review`, { accepted, comment: note.value, then: accepted ? thenSel.value : "" }); load(); } catch (e) { box.textContent = "could not save: " + e.message; } };
      const yes = h("button", { class: "go", type: "button" }, "Accept"), no = h("button", { class: "no", type: "button", title: "Reject the write-up; the task becomes yours and changes the AI recorded by itself are undone" }, "Reject");
      yes.addEventListener("click", dec(true)); no.addEventListener("click", dec(false));
      const decision = h("div", { class: "review-decision" }, growable(note, "prt-reviewnote-h"), h("div", { class: "btnrow" }, thenSel, yes, no));
      if (a.review_state !== "accepted") {                                           // an accepted write-up is already in the comments above; do not show it twice
        box.append(h("details", { open: a.review_state === "needed" }, h("summary", {}, "What the AI wrote (a suggestion; check it against the evidence)"), h("p", { class: "small" }, speakButton(() => a.ai_result, `${a.ref}: AI write-up`, "Read the write-up aloud"), " Read aloud"), md(a.ai_result, "aiout"),
          a.review_state === "needed" ? decision : ""));
      }
    }
    if (every) box.append(h("p", {}, every));
    return box;
  }

  // Comments right in the list: the button opens the same comment box the action's own page has, in a row under the action.
  let counts = {};
  // Comments are shown right under each task, always open. They load when the row scrolls into view, so a long list does not make hundreds of requests at once.
  const seen = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { seen.unobserve(e.target); e.target.replaceChildren(commentsPanel(api, "action", e.target.dataset.id, tails.get(e.target.dataset.id))); } }), { rootMargin: "400px" });
  let shownRows = 0;
  const tails = new Map();                                                         // the AI block of each task: it goes between the last comment and the comment box
  function inlineComments(a, tail) {
    const box = h("div", { class: "inlinecomments", "data-id": a.id }, h("span", { class: "small" }, "Loading comments…"));
    tails.set(a.id, tail);
    if (shownRows++ < 25) box.replaceChildren(commentsPanel(api, "action", a.id, tail)); else seen.observe(box);          // the first screens at once, the rest as they scroll into view
    return box;
  }
  function commentBtn(a) {
    const n = counts[a.id] || 0;
    const b = h("button", { class: "link", type: "button", "aria-expanded": "false", title: "Show and add comments" }, n ? `Comments (${n})` : [icon("plus", 14), h("span", {}, "Add comment")]); if (!n) b.classList.add("addbtn");
    b.addEventListener("click", () => {
      const tr = b.closest("tr"), next = tr.nextElementSibling;
      if (next && next.classList.contains("commentrow")) { next.remove(); b.setAttribute("aria-expanded", "false"); return; }
      const row = h("tr", { class: "commentrow" }, h("td", { colspan: 6 }, commentsPanel(api, "action", a.id)));
      tr.after(row); b.setAttribute("aria-expanded", "true");
    });
    return b;
  }

  let loadSeq = 0, loadedOnce = false;
  // A short dip in opacity on the list (and the tiles) after a change, so you can see it refreshed. Not on the first load.
  const blip = (...els) => els.forEach((el) => { el.classList.remove("blip"); void el.offsetWidth; el.classList.add("blip"); });
  async function load(redraw = true) {
    const mine = ++loadSeq;                                                         // answers can arrive out of order: only the newest request may draw
    const d = await api.get("/api/actions" + qs(f));
    if (mine !== loadSeq) return;
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 6, class: "empty" }, "No datastore in this case yet. Build one with: python3 -m datastore.ingest <case folder>"))); summary.textContent = ""; return; }
    const c = d.counts;
    summary.textContent = `${STATUSES.map((s) => `${c[s] || 0} ${SLABEL(s)}`).join(" · ")} (all actions) · ${d.attention_count} need attention · AI pass: ${d.ai.queued} queued, ${d.ai.to_review} to review. Showing ${d.rows.length}.`;
    whoami = d.me || "";
    tiles.replaceChildren(tile("triage queue", d.tiles.queue, { owner: "you" }, "", `waiting on an investigator, assigned or not (${d.tiles.unassigned} unassigned)`),
      tile("mine to do", d.tiles.mine, { owner: "you", assignee: "me" }, "", "assigned to you"), tile("AI results to review", d.tiles.review, { ai: "review" }, d.tiles.review ? "hot" : ""),
      tile("with the AI pass", d.owners.ai, { owner: "ai" }), tile("with an agency", d.owners.agency, { owner: "agency" }), tile("critical", d.tiles.critical, { urgency: "critical" }, d.tiles.critical ? "hot" : ""), tile("high", d.tiles.high, { urgency: "high" }));
    shownRows = 0;
    if (redraw) { body.replaceChildren(...(d.rows.length ? nest(d.rows).map(placed) : [h("tr", {}, h("td", { colspan: 6, class: "empty" }, "No actions match these filters."))])); showKids(); }
    if (loadedOnce) blip(...(redraw ? [body, tiles] : [tiles]));
    loadedOnce = true;
  }
  await loadSaved();
  await load();
  root.append(mailPanel(api, load));
}

// Import an email thread export that sits inside the case folder (a folder of .eml files, or one .mbox) into action histories.
function mailPanel(api, reload) {
  const path = h("input", { id: "m-path", size: 34, placeholder: "mail/request-1  (inside the case folder)", autocomplete: "off" });
  const ref = h("input", { id: "m-ref", size: 10, placeholder: "ref (optional)", autocomplete: "off" });
  const me = h("input", { id: "m-me", size: 28, placeholder: "your address(es), comma-separated", autocomplete: "off", value: localStorage.getItem("prt-me") || "" });
  const out = h("div", { class: "msg", role: "status" }), list = h("ul", { class: "runs" });
  const go = (dry) => async () => {
    out.className = "msg"; out.textContent = ""; list.replaceChildren();
    try {
      const r = await api.post("/api/threads/import", { path: path.value, action_ref: ref.value, me: me.value, dry_run: dry });
      localStorage.setItem("prt-me", me.value);
      out.className = "msg ok";
      out.textContent = `${dry ? "Would add" : "Added"} ${r.events.length} events; ${r.skipped} already there; ${r.unmatched.length} matched no request.`;
      list.append(...r.events.map((e) => h("li", {}, `${e.date} ${e.kind} on ${e.action}: ${e.subject}`)), ...r.unmatched.map((u) => h("li", { class: "guess" }, `no request: ${u.date} ${u.from}: ${u.subject}`)));
      if (!dry) reload();
    } catch (e) { out.className = "msg err"; out.textContent = e.message; }
  };
  const preview = h("button", { class: "secondary" }, "Preview"), imp = h("button", { class: "primary" }, "Import");
  preview.addEventListener("click", go(true)); imp.addEventListener("click", go(false));
  return h("details", { class: "gap" }, h("summary", {}, "Import an email thread into request histories"),
    h("p", { class: "small" }, "Export the messages from your mail program as .eml files (or one .mbox) into the case folder. Each message becomes an event on the request it belongs to: matched by its thread or portal reference, by replying to a message already placed, or by the ref you give. Event kinds are suggestions from the wording; fix them on the request. Nothing is sent."),
    h("div", {}, h("label", { for: "m-path" }, "Folder or file"), path, " ", h("label", { for: "m-ref" }, "Request ref"), ref), h("div", {}, h("label", { for: "m-me" }, "Your address"), me),
    h("div", {}, preview, " ", imp), out, list);
}

const BASES = ["", "statutory", "agency-stated", "requested", "own"];

async function detail(root, api, id) {
  const d = await api.get("/api/actions/" + id);
  const a = d.action;
  const msg = h("p", { class: "msg", role: "status" });
  const say = (t, ok = true) => { msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = t; };
  const field = (key, label, attrs = {}) => {
    const el = key === "jurisdiction"
      ? h("select", { id: "d-" + key }, [["", "unknown / other"], ...Object.entries(d.jurisdictions)].map(([v, t]) => h("option", { value: v, selected: v === (a[key] || "") }, t)))
      : key === "due_basis"
        ? h("select", { id: "d-" + key }, BASES.map((v) => h("option", { value: v, selected: v === (a[key] || "") }, v || "not stated")))
        : h("input", { id: "d-" + key, value: a[key] || "", ...attrs });
    return [h("label", { for: "d-" + key }, label), el];
  };
  const inputs = {
    jurisdiction: field("jurisdiction", "Public-records law"), due_date: field("due_date", "Due or expected", { type: "date" }), due_basis: field("due_basis", "Due date comes from"),
    next_step: field("next_step", "Next step", { size: 50 }), last_contact: field("last_contact", "Last contact", { type: "date" }),
    portal_ref: field("portal_ref", "Portal reference"), thread_ref: field("thread_ref", "Email thread"),
  };
  const save = h("button", { class: "primary" }, "Save");
  save.addEventListener("click", async () => {
    const body = {};
    for (const [k, [, el]] of Object.entries(inputs)) body[k] = el.value;
    try { await api.put("/api/actions/" + id, body); say("Saved."); } catch (e) { say(e.message, false); }
  });
  const sugg = h("div", { class: "small" });
  if (d.suggested_due) {
    const b1 = h("button", { class: "link" }, `set ${d.suggested_due}`), b2 = h("button", { class: "link" }, `set ${d.suggested_due_extended} (with the one allowed extension)`);
    const use = (v) => { inputs.due_date[1].value = v; inputs.due_basis[1].value = "statutory"; };
    b1.addEventListener("click", () => use(d.suggested_due)); b2.addEventListener("click", () => use(d.suggested_due_extended));
    sugg.append(`${d.rule.label}: ${d.rule.respond_business_days} business days after receipt, one extension of up to ${d.rule.extension_business_days}. `, b1, " · ", b2, ". Weekends are skipped; holidays are not.");
  } else if (a.jurisdiction === "OH") sugg.append("Ohio law (R.C. 149.43) sets no fixed number of days; use the agency's stated date or your own follow-up date.");

  const kinds = h("select", { id: "ev-kind" }, Object.entries(d.event_kinds).map(([v, t]) => h("option", { value: v }, t)));
  const date = h("input", { id: "ev-date", type: "date", value: new Date().toISOString().slice(0, 10) });
  const text = h("input", { id: "ev-text", size: 50, placeholder: "what the letter or email said" });
  const evid = h("input", { id: "ev-ev", size: 12, placeholder: "EV-0000" });
  const add = addBtn("Add to history", "primary");
  add.addEventListener("click", async () => {
    try { await api.post(`/api/actions/${id}/events`, { kind: kinds.value, date: date.value, summary: text.value, source_evidence: evid.value }); root.replaceChildren(); await detail(root, api, id); }
    catch (e) { say(e.message, false); }
  });
  const assignBtn = () => { const b = h("button", { class: "link", type: "button" }, a.assignee ? "unassign" : "assign to me"); b.addEventListener("click", async () => { try { await api.put(`/api/actions/${id}/assign`, { assignee: a.assignee ? "" : "me" }); root.replaceChildren(); await detail(root, api, id); } catch (e) { say(e.message, false); } }); return b; };
  const prioSel = () => { const s = h("select", { "aria-label": "Set urgency" }, [["", "automatic"], ["critical", "critical"], ["high", "high"], ["medium", "medium"], ["low", "low"]].map(([v, t]) => h("option", { value: v, selected: v === (a.priority || "") }, t))); s.addEventListener("change", async () => { try { await api.put(`/api/actions/${id}/priority`, { priority: s.value }); root.replaceChildren(); await detail(root, api, id); } catch (e) { say(e.message, false); } }); return s; };
  const sel = h("select", { id: "d-status" }, STATUSES.map((s) => h("option", { value: s, selected: s === a.status }, SLABEL(s))));
  sel.addEventListener("change", async () => { try { const why = await askWhy(api, sel.value); if (why === null) { sel.value = a.status; return; } await api.put(`/api/actions/${id}/status`, { status: sel.value, why }); a.status = sel.value; say("Status confirmed."); } catch (e) { say(e.message, false); } });

  const review = a.review_state === "needed" || a.ai_result || (d.changes_waiting || 0) > 0
    ? h("p", { class: "notice" }, a.review_state === "needed" ? "An AI result is waiting for your review. " : "", h("a", { href: "#triage/ref:" + encodeURIComponent(a.ref) }, "Open the AI result and proposed changes in the Triage list"))
    : "";
  // a BIZ- task asking which record an IRS list row belongs to: the choices right here
  const picks = h("div");
  if (d.subject_entity_id && /^BIZ-/.test(a.ref)) {
    const load = () => api.get(`/api/entities/${d.subject_entity_id}/exempt`).then(async (x) => {
      const mine = (x.candidates || []).filter((c) => c.action_id === id);
      if (!mine.length) { picks.replaceChildren(); return; }
      const { candidatesBlock } = await import("/exemptpick.js");
      picks.replaceChildren(candidatesBlock(api, { id: d.subject_entity_id, name: x.name }, mine, () => { root.replaceChildren(); detail(root, api, id); }));
    }).catch(() => {});
    load();
  }
  const redo = async () => { root.replaceChildren(); await detail(root, api, id); };
  const setParent = async (child, parent) => { try { await api.put(`/api/actions/${child}/parent`, { parent }); await redo(); } catch (e) { say(e.message, false); } };
  const addLink = (t, fn) => { const b = addBtn(t, "link"); b.addEventListener("click", fn); return b; };
  const linkBtn = (t, fn, title = "") => { const b = h("button", { class: "link", type: "button", title }, t); b.addEventListener("click", fn); return b; };
  const partOf = h("dd", {}, a.parent_id ? h("a", { href: "#triage/" + a.parent_id }, `${a.parent_ref}: ${a.parent_title}`) : h("span", { class: "small" }, "not part of another task"), " ",
    linkBtn(a.parent_id ? "change" : "track under a task…", async () => { const p = await askTask(api); if (p) setParent(id, p); }), a.parent_id ? [" · ", linkBtn("take it out", () => setParent(id, ""))] : "");
  const kids = d.children || [];
  const subtasks = h("div", {}, h("h2", { class: "gap" }, `Sub-tasks (${kids.length})`),
    kids.length ? h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Ref", "Title", "Status", "Sent", ""].map((x) => h("th", {}, x)))),
      h("tbody", {}, kids.map((k) => h("tr", {}, h("td", {}, h("a", { href: "#triage/" + k.id }, k.ref)), h("td", {}, h("a", { href: "#triage/" + k.id }, k.title), k.to_name ? h("div", { class: "small" }, "To " + k.to_name) : "", k.child_count ? h("div", { class: "small" }, `${k.child_count} sub-task${k.child_count === 1 ? "" : "s"} of its own`) : ""),
        h("td", {}, h("span", { class: "badge " + k.status }, SLABEL(k.status)), h("div", { class: "small" }, k.owner_why || "")), h("td", { class: "small" }, k.sent_date || ""),
        h("td", {}, linkBtn("take out", () => setParent(k.id, ""), "Take this sub-task out of this task (it stays in Triage)"))))))) : h("p", { class: "small" }, "None. Sub-tasks are tracked under this task: their own status and history stay theirs."),
    h("p", {}, addLink("Add a sub-task…", async () => { const c = await askTask(api, "Which task goes under this one?"); if (!c) return; try { await api.post(`/api/actions/${id}/children`, { child: c }); await redo(); } catch (e) { say(e.message, false); } })));
  if (a.ref === "NEW-RECORDS") import("/newrecords.js").then(({ newRecordsBlock }) => picks.replaceChildren(newRecordsBlock(api))).catch(() => {});
  root.replaceChildren(h("a", { class: "back", href: "#triage" }, "← Triage"), h("h2", {}, `${a.ref}: ${a.title}`), review, picks,
    h("dl", { class: "kv" }, h("dt", {}, "Kind"), h("dd", {}, KINDS[a.kind] || a.kind), h("dt", {}, "To"), h("dd", {}, a.to_name || ""), h("dt", {}, "Sent"), h("dd", {}, (a.sent_date || "") + (a.age_days != null ? ` (${a.age_days} days ago)` : "")),
      h("dt", {}, "Status"), h("dd", {}, sel, " ", h("span", { class: "guess" }, a.status_basis === "manual" ? "confirmed" : "guessed from wording"), a.status_text ? h("div", { class: "small" }, a.status_text) : ""),
      h("dt", {}, "Part of"), partOf,
      h("dt", {}, "Next owner"), h("dd", {}, `${{ you: "Investigator", ai: "AI pass", agency: "Agency", done: "Done" }[a.owner]}: ${a.owner_why}`, a.assignee ? ` · assigned to ${a.assignee}` : "", " ", assignBtn()),
      h("dt", {}, "Urgency"), h("dd", {}, h("span", { class: "badge urg-" + a.urgency }, a.urgency), " " + (a.urgency_why || ""), " ", prioSel()),
      h("dt", {}, "Phase"), h("dd", {}, a.phase, a.attention.map((r) => h("span", { class: "badge new" }, r))),
      h("dt", {}, "Evidence"), h("dd", {}, evLinks(a.source_evidence))),
    subtasks,
    h("h2", {}, "Tracking"), h("div", { class: "form" }, Object.values(inputs).flat()), sugg, h("div", { class: "gap" }, save), msg,
    h("h2", { class: "gap" }, "History"),
    d.events.length ? h("ul", { class: "runs" }, d.events.map((e) => {
      const del = h("button", { class: "link" }, "remove");
      del.addEventListener("click", async () => { await api.del(`/api/actions/${id}/events/${e.id}`); root.replaceChildren(); await detail(root, api, id); });
      return h("li", {}, `${e.event_date} · ${d.event_kinds[e.kind] || e.kind}`, e.summary ? ": " + e.summary : "", e.actor ? h("span", { class: "small" }, " · " + (e.actor === "ai" ? "AI pass" : e.actor)) : "", " ", evLinks(e.source_evidence), " ", del);
    })) : h("p", { class: "small" }, "Nothing recorded yet."),
    h("div", { class: "filters nofold" }, h("div", {}, h("label", { for: "ev-kind" }, "What happened"), kinds), h("div", {}, h("label", { for: "ev-date" }, "Date"), date),
      h("div", {}, h("label", { for: "ev-text" }, "Summary"), text), h("div", {}, h("label", { for: "ev-ev" }, "Evidence"), evid), add),
    h("p", { class: "small" }, "Comments here are read by the AI pass: add direction or corrections and, if it has already written this up, it revises the write-up on the next sweep."),
    commentsPanel(api, "action", id));
}
