// The IRS revocation list rows that name a business without being it (a chapter operating at it, a foundation named after it): show each and let a person say which
// record it belongs to. Shared by the business's Lookups tab and its BIZ- task in Triage.
import { h, qs } from "/app.js";

const fmtEin = (e) => e.slice(0, 2) + "-" + e.slice(2);
const DONE = { same: "is this business", other: "belongs to", unrelated: "not related" };

export function candidatesBlock(api, entity, cands, onDone = () => {}) {
  if (!cands.length) return "";
  const open = cands.filter((c) => c.status === "open");
  return h("div", { class: "fieldblock exempt-cands" },
    h("h3", {}, `Organizations on the IRS list that name ${entity.name}` + (open.length ? ` (${open.length} to place)` : "")),
    h("p", { class: "small" }, "The IRS does not list these under this business's own name or EIN, so nothing was attached. Say which record each belongs to; the tax-exempt check then runs on that record and its dates and any finding wait in Triage as usual."),
    h("ul", { class: "runs" }, cands.map((c) => item(api, entity, c, onDone))));
}

function item(api, entity, c, onDone) {
  const r = c.row;
  const head = [h("strong", {}, r.name), r.sort_name ? h("span", {}, ` (secondary name: ${r.sort_name})`) : "", ` · EIN ${fmtEin(c.ein)}`,
    h("div", { class: "small" }, `${r.address || "no address"} · revoked ${r.irs_revocation_date}${r.irs_reinstatement_date ? ", reinstated " + r.irs_reinstatement_date : ", not reinstated"}`),
    h("div", { class: "small guess" }, "Why it is here: " + c.how), c.ev_id ? h("div", { class: "small" }, h("a", { href: "#evidence/" + c.ev_id }, c.ev_id)) : ""];
  if (c.status !== "open") {
    return h("li", { class: "cand-done" }, ...head, h("div", { class: "small" }, h("span", { class: "badge complete" }, "placed"), " ", DONE[c.status] || c.status, " ",
      c.target_entity_id && c.target_entity_id !== entity.id ? h("a", { href: "#entities/" + c.target_entity_id }, c.target_name) : ""));
  }
  const choice = h("select", { "aria-label": `Which record is ${r.name}?` },
    [["", "Which record is this?"], ["same", `It is ${entity.name} itself`], ["new", `A new business record: ${r.name}`], ["existing", "Another business already in the case…"], ["unrelated", "Not related to this case"]]
      .map(([v, t]) => h("option", { value: v }, t)));
  const newName = h("input", { size: 40, value: r.name, "aria-label": "Name for the new business record", hidden: true });
  const find = h("input", { type: "search", size: 30, placeholder: "business name", "aria-label": "Find the business", hidden: true, autocomplete: "off" });
  const pick = h("select", { "aria-label": "Business", hidden: true });
  const go = h("button", { type: "button", class: "primary" }, "Save"), msg = h("span", { class: "small", role: "status" });
  let t;
  choice.addEventListener("change", () => { newName.hidden = choice.value !== "new"; find.hidden = pick.hidden = choice.value !== "existing"; if (!find.hidden) find.focus(); });
  find.addEventListener("input", () => { clearTimeout(t); t = setTimeout(async () => {
    const d = await api.get("/api/entities" + qs({ q: find.value.trim(), type: "Business", limit: 10 }));
    pick.replaceChildren(...d.rows.filter((x) => x.id !== entity.id).map((x) => h("option", { value: x.id }, x.name)));
  }, 250); });
  go.addEventListener("click", async () => {
    const v = choice.value;
    if (!v) { msg.textContent = "Choose an answer first."; return; }
    if (v === "existing" && !pick.value) { msg.textContent = "Find and pick the business."; return; }
    go.disabled = true; msg.textContent = "saving and checking that record…";
    try {
      const body = v === "same" ? { choice: "same" } : v === "unrelated" ? { choice: "unrelated" } : v === "new" ? { choice: "other", create_name: newName.value.trim() } : { choice: "other", target: pick.value };
      const d = await api.post(`/api/exempt/candidates/${c.id}`, body);
      msg.textContent = d.proposed ? `Saved. ${d.proposed} change(s) wait in Triage.` : "Saved.";
      setTimeout(onDone, 600);
    } catch (e) { msg.textContent = e.message || String(e); go.disabled = false; }
  });
  return h("li", { class: "cand-open" }, ...head, h("div", { class: "filters nofold cand-pick" }, choice, newName, find, pick, go, msg));
}
