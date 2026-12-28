// New records a source added on its own (datastore/intake.py): one list on the NEW-RECORDS Triage task, to keep or remove in bulk.
import { h } from "/app.js";

export function newRecordsBlock(api, onDone = () => {}) {
  const box = h("div", { class: "fieldblock new-records" }, h("p", { class: "small" }, "Loading…"));
  const load = async () => {
    let d;
    try { d = await api.get("/api/new-records"); } catch (e) { box.replaceChildren(h("p", { class: "small" }, e.message || String(e))); return; }
    const rows = d.rows || [];
    if (!rows.length) { box.replaceChildren(h("p", {}, "Nothing is waiting. New records a source adds on its own will be listed here.")); return; }
    const checks = new Map();
    const msg = h("span", { class: "small", role: "status" });
    const flagged = rows.filter((r) => r.hints.some((x) => x.startsWith("probably not") || x.startsWith("same name")));
    const pickFlagged = h("button", { type: "button", class: "secondary" }, `Select the ${flagged.length} flagged`);
    const pickAll = h("button", { type: "button", class: "secondary" }, "Select all");
    const pickNone = h("button", { type: "button", class: "secondary" }, "Clear");
    const keep = h("button", { type: "button", class: "go" }, "Keep selected");
    const remove = h("button", { type: "button", class: "no" }, "Remove selected");
    const set = (pred) => { for (const [r, c] of checks) c.checked = pred(r); };
    pickFlagged.addEventListener("click", () => set((r) => flagged.includes(r)));
    pickAll.addEventListener("click", () => set(() => true));
    pickNone.addEventListener("click", () => set(() => false));
    pickFlagged.disabled = !flagged.length;
    const act = async (decision) => {
      const ids = [...checks].filter(([, c]) => c.checked).map(([r]) => r.id);
      if (!ids.length) { msg.textContent = "Select one or more records first."; return; }
      keep.disabled = remove.disabled = true; msg.textContent = "saving…";
      try {
        const r = await api.post("/api/new-records", { ids, decision });
        const refused = (r.refused || []).map((x) => `${x.name}: ${x.why}`).join("; ");
        msg.textContent = (decision === "keep" ? `Kept ${r.kept}.` : `Removed ${r.removed}.`) + (refused ? ` Not removed: ${refused}` : "");
        setTimeout(() => { load(); onDone(); }, refused ? 2500 : 500);
      } catch (e) { msg.textContent = e.message || String(e); keep.disabled = remove.disabled = false; }
    };
    keep.addEventListener("click", () => act("keep"));
    remove.addEventListener("click", () => act("remove"));
    const body = rows.map((r) => {
      const c = h("input", { type: "checkbox", "aria-label": `Select ${r.name}` });
      checks.set(r, c);
      return h("tr", {},
        h("td", {}, c),
        h("td", {}, h("a", { href: "#entities/" + r.id }, r.name), h("div", { class: "small" }, r.type)),
        h("td", { class: "small" }, r.source, r.ev_id ? h("div", {}, h("a", { href: "#evidence/" + r.ev_id }, r.ev_id), " ", r.ev_title || "") : "", h("div", {}, r.created)),
        h("td", { class: "small" }, `${r.facts} fact${r.facts === 1 ? "" : "s"}`, ...r.sample.map((s) => h("div", {}, s))),
        h("td", { class: "small" }, r.hints.length ? r.hints.map((x) => h("div", { class: x.startsWith("probably not") || x.startsWith("same name") ? "guess" : "" }, x)) : "—"));
    });
    box.replaceChildren(
      h("h3", {}, `${rows.length} new record${rows.length === 1 ? "" : "s"} waiting`),
      h("p", { class: "small" }, "Sources added these on their own. Until you keep one it is not checked against the IRS lists or looked for in new documents. Removing deletes the record with its own facts (logged in its edit history); a record something else now depends on is not removed."),
      h("div", { class: "btnrow" }, pickFlagged, pickAll, pickNone, keep, remove, msg),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, "Record"), h("th", {}, "From"), h("th", {}, "Facts"), h("th", {}, "Worth a look"))), h("tbody", {}, body))));
  };
  load();
  return box;
}
