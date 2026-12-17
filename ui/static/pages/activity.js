// Activity: one log of which connectors ran and what the workflows processed, newest first.
import { h, qs } from "/app.js";

export async function render(root, api, preset = "") {
  const kind = h("select", { id: "a-kind", "aria-label": "Kind" }), status = h("select", { id: "a-status", "aria-label": "Outcome" },
    [["", "Any"], ["still-failing", "Still failing"], ["done", "done"], ["error", "error"], ["failed", "failed"]].map(([v, t]) => h("option", { value: v }, t)));
  const search = h("input", { id: "a-q", type: "search", size: 36, placeholder: "connector, file name or EV id", autocomplete: "off" });
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody", {});
  root.append(h("h3", {}, "What ran"), h("p", { class: "small" }, "Connector runs (from the page, the schedule and the command line) and every file the dropbox workflows took in, newest first. Times are UTC; a row with only a date comes from an evidence item's collected date."),
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "a-kind" }, "Kind"), kind), h("div", {}, h("label", { for: "a-status" }, "Outcome"), status), h("div", {}, h("label", { for: "a-q" }, "Search"), search)), summary,
    h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["When", "Kind", "What", "Outcome", "Evidence", "Detail"].map((x) => h("th", {}, x)))), body)));
  let timer, first = true;
  async function load() {
    const d = await api.get("/api/activity" + qs({ kind: kind.value, status: status.value, q: search.value.trim() }));
    if (first) { kind.replaceChildren(h("option", { value: "" }, "Any"), ...d.kinds.map((k) => h("option", { value: k }, k))); first = false; }
    summary.textContent = `${d.total.toLocaleString()} entries` + (d.total > d.rows.length ? `; the newest ${d.rows.length} are shown.` : ".");
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h("tr", {}, h("td", { class: "small" }, r.when.replace("T", " ").replace("Z", "")), h("td", {}, r.kind), h("td", { class: "cell-title" }, r.what),
      h("td", {}, h("span", { class: "badge " + (r.status === "done" ? "new" : "warnflag") }, r.status)), h("td", {}, r.ev_id ? h("a", { href: "#evidence/" + r.ev_id }, r.ev_id) : ""), h("td", { class: "small" }, r.detail))) :
      [h("tr", {}, h("td", { colspan: 6, class: "empty" }, status.value === "still-failing" ? "Nothing is failing: every failure has since run successfully, been filed again, or its connector was removed." : "Nothing logged yet."))]));
  }
  status.value = preset;
  kind.addEventListener("change", load); status.addEventListener("change", load);
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 250); });
  await load();
}
