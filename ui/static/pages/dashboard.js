// Dashboard: totals across the datastore, plus the list of views (built-in pages and configured dashboards).
import { h, qs } from "/app.js";
import { icon } from "/icons.js";

const n = (x) => (x ?? 0).toLocaleString();

export async function render(root, api) {
  const [d, pages, views] = await Promise.all([api.get("/api/dashboard"), fetch("/pages.json").then((r) => r.json()), api.get("/api/views")]);
  // Search box at the top: sends the words to the Search page (full text over the evidence and every configured index).
  const q = h("input", { id: "d-q", type: "search", placeholder: 'Search everything: words, "exact phrase", prefix*', autocomplete: "off", "aria-label": "Search everything" });
  const go = h("button", { class: "primary", type: "submit" }, "Search");
  const form = h("form", { class: "dsearch", role: "search" }, q, go);
  form.addEventListener("submit", (e) => { e.preventDefault(); const t = q.value.trim(); location.hash = "#search" + (t ? "/" + encodeURIComponent(t) : ""); });
  root.append(form, h("h2", {}, "Dashboard"));
  if (!d.datastore) {
    root.append(h("p", { class: "small" }, "No datastore in this case yet. Build one with: python3 -m datastore.ingest <case folder>"));
  } else {
    const people = d.entities.Person || 0;
    const chip = (text, href) => h("a", { class: "chip", href }, text);
    root.append(
      h("p", { class: "small" }, `Last change to the data: ${d.last_change || "unknown"}.`),
      h("div", { class: "tiles" },
        h("a", { class: "tile", href: "#entities" }, h("div", { class: "label" }, icon("entities", 16), " Entities"), h("div", { class: "stat" }, n(people + (d.entities.Business || 0) + (d.entities.Address || 0) + (d.entities.Social || 0))),
          h("div", { class: "sub" }, `${n(people)} people · ${n(d.entities.Business)} businesses · ${n(d.entities.Address)} addresses · ${n(d.entities.Social)} social handles`)),
        h("a", { class: "tile", href: "#entities/state_id" }, h("div", { class: "label" }, icon("license", 16), " Verified by official ID"), h("div", { class: "stat" }, n(d.persons_with_state_id)),
          h("div", { class: "sub" }, `${n(people - d.persons_with_state_id)} people are name-only`)),
        h("a", { class: "tile", href: "#entities/ambiguous" }, h("div", { class: "label" }, icon("group", 16), " Ambiguous-name buckets"), h("div", { class: "stat" }, n(d.ambiguous_buckets)),
          h("div", { class: "sub" }, "Same-name entities never merged by guess; needs review")),
        h("div", { class: "tile" }, h("div", { class: "label" }, icon("doc", 16), " Facts"), h("div", { class: "stat" }, n(d.facts)), h("div", { class: "sub" }, "each with its source evidence")),
        h("div", { class: "tile" }, h("div", { class: "label" }, icon("triage", 16), " Triage"),
          h("div", { class: "stat" }, n(Object.values(d.actions).reduce((a, b) => a + b, 0))),
          h("div", { class: "chips" }, ["new", "pending", "on_hold", "complete"].filter((s) => s !== "on_hold" || d.actions.on_hold).map((s) => chip(`${n(d.actions[s])} ${s === "on_hold" ? "on hold" : s}`, "#triage/" + s))),
          d.actions_attention ? h("div", { class: "sub" }, h("a", { class: "warnflag", href: "#triage/attention" }, `${n(d.actions_attention)} need attention (overdue, a reply is owed, or no activity)`)) : "",
          d.actions_unconfirmed ? h("div", { class: "sub warnflag" }, `${n(d.actions_unconfirmed)} statuses are guesses, not yet confirmed`) : ""),
        h("a", { class: "tile", href: "#boards/notes" }, h("div", { class: "label" }, icon("board-notes", 16), " Board notes"), h("div", { class: "stat" }, n(Object.values(d.board_notes).reduce((a, b) => a + b, 0))),
          h("div", { class: "sub" }, `${n(d.board_notes.vote)} votes · ${n(d.board_notes.event)} events · ${n(d.board_notes.note)} notes`), h("div", { class: "sub" }, d.latest_meeting ? `latest meeting ${d.latest_meeting}` : "")),
        h("div", { class: "tile" }, h("div", { class: "label" }, "Evidence items"), h("div", { class: "stat" }, n(d.evidence)),
          h("div", { class: "sub" }, `${n(d.evidence_files)} files`),
          h("div", { class: "chips" }, Object.entries(d.evidence_by_tier).map(([t, c]) => chip(`${t}: ${n(c)}`, "#evidence/tier:" + t))))));
  }

  root.append(h("h2", { class: "gap" }, "Views"));
  const cards = h("div", { class: "cards" });
  for (const p of pages.filter((x) => x.description && x.id !== "dashboard")) {
    cards.append(h("a", { class: "card view", href: "#" + p.id }, h("h3", {}, p.title), h("div", { class: "small" }, p.description)));
  }
  for (const v of views) {
    const url = v.url.replace("{host}", location.hostname);
    const dot = h("span", { class: "dot", title: "checking" });
    const card = v.type === "embed"
      ? h("a", { class: "card view", href: "#view/" + v.id }, h("h3", {}, dot, v.title), h("div", { class: "small" }, v.description || url))
      : h("a", { class: "card view", href: url, target: "_blank", rel: "noopener" }, h("h3", {}, dot, v.title, " ↗"), h("div", { class: "small" }, v.description || url));
    cards.append(card);
    // liveness: a no-cors request resolves if something answers at that address, and fails if not
    fetch(url, { mode: "no-cors", cache: "no-store" }).then(() => { dot.className = "dot up"; dot.title = "reachable"; }, () => { dot.className = "dot down"; dot.title = "not reachable"; });
  }
  root.append(cards);
  if (!views.length) root.append(h("p", { class: "small" }, "Add dashboards or tools in config/views.yaml in the case folder (see the README) and they appear here."));
}
