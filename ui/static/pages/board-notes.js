// Board notes page: votes, recorded events and analyst notes. Filter, page, and open a row for its text and roll call.
import { h, qs, evLinks, sortHead, commentsToggle } from "/app.js";

export async function render(root, api) {
  const f = { kind: "", from: "", to: "", q: "", offset: 0, sort: "", dir: "" };
  const PAGE = 50;
  const summary = h("p", { class: "small", role: "status" });
  const body = h("tbody");
  const pager = h("div", { class: "pager" });
  let timer;

  const kind = h("select", { id: "n-kind", "aria-label": "Kind" }, [h("option", { value: "" }, "Any"), ...["vote", "event", "note"].map((k) => h("option", { value: k }, k))]);
  const from = h("input", { id: "n-from", type: "date" });
  const to = h("input", { id: "n-to", type: "date" });
  const search = h("input", { id: "n-q", type: "search", placeholder: "title, text, item, mover", autocomplete: "off" });
  const apply = () => { f.offset = 0; load(); };
  kind.addEventListener("change", () => { f.kind = kind.value; apply(); });
  from.addEventListener("change", () => { f.from = from.value; apply(); });
  to.addEventListener("change", () => { f.to = to.value; apply(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); apply(); }, 250); });

  root.append(
    h("h2", {}, "Board notes"), summary,
    h("div", { class: "filters" },
      h("div", {}, h("label", { for: "n-kind" }, "Kind"), kind),
      h("div", {}, h("label", { for: "n-from" }, "From"), from),
      h("div", {}, h("label", { for: "n-to" }, "To"), to),
      h("div", {}, h("label", { for: "n-q" }, "Search"), search)),
    h("div", { class: "tablewrap" }, h("table", {},
      sortHead([{ label: "Date", key: "date" }, { label: "Kind", key: "kind" }, { label: "Item", key: "item" }, { label: "Title", key: "title" }, { label: "Result", key: "result" }, { label: "Y/N/Ab", key: "yes", cls: "num" }, { label: "Evidence", key: "evidence" }], f, load), body)),
    pager);

  function counts(n) {
    return n.yes_n == null ? "" : [n.yes_n, n.no_n, n.abstain_n].map((x) => x ?? 0).join("/");
  }

  function row(n) {
    const tr = h("tr", {},
      h("td", {}, n.meeting_date), h("td", {}, h("span", { class: "badge " + n.kind }, n.kind)), h("td", {}, n.item_ref || ""),
      h("td", { class: "cell-title" }, h("button", { class: "link", "aria-expanded": false }, n.title || "(untitled)")),
      h("td", {}, n.result || ""), h("td", { class: "num" }, counts(n)), h("td", {}, evLinks(n.source_evidence)));
    const btn = tr.querySelector("button");
    let open = null;
    btn.addEventListener("click", async () => {
      if (open) { open.remove(); open = null; btn.setAttribute("aria-expanded", "false"); return; }
      btn.setAttribute("aria-expanded", "true");
      const d = await api.get("/api/board-notes/" + n.id);
      const ballots = Object.entries(d.ballots || {});
      open = h("tr", { class: "detail" }, h("td", { colspan: 7 },
        h("div", { class: "small" }, [d.meeting_type, d.mover && "moved: " + d.mover, d.seconder && "seconded: " + d.seconder, d.tier && "tier " + d.tier].filter(Boolean).join(" · ")),
        d.body_md ? h("pre", {}, d.body_md) : "",
        ballots.length ? h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Member"), h("th", {}, "Vote"))),
          h("tbody", {}, ballots.map(([m, v]) => h("tr", {}, h("td", {}, m), h("td", {}, v))))) : "",
        d.source_url ? h("div", { class: "small" }, "Source: " + d.source_url) : "",
        commentsToggle(api, "board_note", n.id)));
      tr.after(open);
    });
    return tr;
  }

  async function load() {
    const d = await api.get("/api/board-notes" + qs({ ...f, limit: PAGE }));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 7, class: "empty" }, "No datastore in this case yet. Build one with: python3 -m datastore.ingest <case folder>"))); summary.textContent = ""; pager.replaceChildren(); return; }
    const c = d.counts;
    summary.textContent = `${c.vote || 0} votes · ${c.event || 0} events · ${c.note || 0} notes. ${d.total} match the filters.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map(row) : [h("tr", {}, h("td", { colspan: 7, class: "empty" }, "Nothing matches these filters."))]));
    const prev = h("button", { class: "secondary", disabled: f.offset === 0 }, "Previous");
    const next = h("button", { class: "secondary", disabled: f.offset + PAGE >= d.total }, "Next");
    prev.addEventListener("click", () => { f.offset = Math.max(0, f.offset - PAGE); load(); });
    next.addEventListener("click", () => { f.offset += PAGE; load(); });
    pager.replaceChildren(prev, next, d.total ? `${f.offset + 1}-${Math.min(f.offset + PAGE, d.total)} of ${d.total}` : "");
  }
  await load();
}
