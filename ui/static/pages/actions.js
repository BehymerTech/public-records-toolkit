// Actions page: records requests, outreach, drafts and follow-ups. Statuses are guesses until a person confirms them.
import { h, qs, evLinks, sortHead } from "/app.js";

const STATUSES = ["new", "pending", "complete"];
const KINDS = { records_request: "Records request", outreach: "Outreach", draft: "Draft", follow_up: "Follow-up" };

export async function render(root, api, arg = "") {
  const f = { status: STATUSES.includes(arg) ? arg : "", kind: "", q: "", sort: "", dir: "" };
  const summary = h("p", { class: "small", role: "status" });
  const body = h("tbody");
  let timer;

  const status = h("select", { id: "f-status", "aria-label": "Status" }, [h("option", { value: "" }, "Any"), ...STATUSES.map((s) => h("option", { value: s, selected: s === f.status }, s))]);
  const kind = h("select", { id: "f-kind", "aria-label": "Kind" }, [h("option", { value: "" }, "Any"), ...Object.entries(KINDS).map(([k, v]) => h("option", { value: k }, v))]);
  const search = h("input", { id: "f-q", type: "search", placeholder: "title, ref, recipient", autocomplete: "off" });
  status.addEventListener("change", () => { f.status = status.value; load(); });
  kind.addEventListener("change", () => { f.kind = kind.value; load(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); load(); }, 250); });

  root.append(
    h("h2", {}, "Actions"), summary,
    h("div", { class: "filters" },
      h("div", {}, h("label", { for: "f-status" }, "Status"), status),
      h("div", {}, h("label", { for: "f-kind" }, "Kind"), kind),
      h("div", {}, h("label", { for: "f-q" }, "Search"), search)),
    h("div", { class: "tablewrap" }, h("table", {},
      sortHead([{ label: "Ref", key: "ref" }, { label: "Kind", key: "kind" }, { label: "Title", key: "title" }, { label: "To", key: "to" }, { label: "Sent", key: "sent" }, { label: "Status", key: "status" }, { label: "Evidence", key: "evidence" }], f, () => load()), body)));

  function row(a) {
    const sel = h("select", { "aria-label": `Status of ${a.ref}` }, STATUSES.map((s) => h("option", { value: s, selected: s === a.status }, s)));
    const note = h("div", { class: "guess" }, a.status_basis === "manual" ? "confirmed" : "guessed from wording; not yet confirmed");
    sel.addEventListener("change", async () => {
      try {
        await api.put(`/api/actions/${a.id}/status`, { status: sel.value });
        note.textContent = "confirmed";
        a.status_basis = "manual";
        load(false);
      } catch (e) { note.textContent = "could not save: " + e.message; }
    });
    return h("tr", {},
      h("td", {}, a.ref), h("td", {}, KINDS[a.kind] || a.kind),
      h("td", { class: "cell-title" }, a.title, a.status_text ? h("div", { class: "small" }, a.status_text) : ""),
      h("td", {}, a.to_name || ""), h("td", {}, a.sent_date || ""),
      h("td", {}, h("span", { class: "badge " + a.status }, a.status), " ", sel, note),
      h("td", {}, evLinks(a.source_evidence)));
  }

  async function load(redraw = true) {
    const d = await api.get("/api/actions" + qs(f));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 7, class: "empty" }, "No datastore in this case yet. Build one with: python3 -m datastore.ingest <case folder>"))); summary.textContent = ""; return; }
    const c = d.counts;
    summary.textContent = `${STATUSES.map((s) => `${c[s] || 0} ${s}`).join(" · ")} (all actions). Showing ${d.rows.length}.`;
    if (redraw) body.replaceChildren(...(d.rows.length ? d.rows.map(row) : [h("tr", {}, h("td", { colspan: 7, class: "empty" }, "No actions match these filters."))]));
  }
  await load();
}
