// Evidence page: search items (optionally inside file text), open one for its summary, files and citations.
import { h, qs, evLinks, pager, sortHead, commentsPanel, md } from "/app.js";
import { preview as filePreview, canPreview } from "/preview.js";

const PAGE = 50;
const size = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : b > 1024 ? Math.round(b / 1024) + " KB" : b + " B");

export async function render(root, api, arg = "") {
  if (/^EV-\d{4}$/.test(arg)) return detail(root, api, arg);
  const f = { q: "", tier: arg.startsWith("tier:") ? arg.slice(5) : "", text: "", offset: 0, sort: "", dir: "" };
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  let timer;
  const tier = h("select", { id: "e-tier", "aria-label": "Tier" }, [h("option", { value: "" }, "Any")]);
  const search = h("input", { id: "e-q", type: "search", placeholder: "EV id, title, source, summary", autocomplete: "off" });
  const inText = h("input", { id: "e-text", type: "checkbox" });
  const go = () => { f.offset = 0; load(); };
  tier.addEventListener("change", () => { f.tier = tier.value; go(); });
  inText.addEventListener("change", () => { f.text = inText.checked ? "1" : ""; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });
  root.append(h("h2", {}, "Evidence"), summary,
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "e-tier" }, "Tier"), tier), h("div", {}, h("label", { for: "e-q" }, "Search"), search),
      h("label", { class: "check", for: "e-text" }, inText, "also search inside file text")),
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "ID", key: "ev_id" }, { label: "Title", key: "title" }, { label: "Type", key: "type" }, { label: "Tier", key: "tier" }, { label: "Collected", key: "collected" }, { label: "Files", key: "files" }], f, load), body)), pg);
  let tiersDone = false;

  async function load() {
    const d = await api.get("/api/evidence" + qs({ ...f, limit: PAGE }));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 6, class: "empty" }, "No datastore in this case yet."))); return; }
    if (!tiersDone) { tier.append(...Object.keys(d.tiers).map((t) => h("option", { value: t, selected: t === f.tier }, `${t} (${d.tiers[t]})`))); tiersDone = true; }
    summary.textContent = `${d.total.toLocaleString()} match.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h("tr", {}, h("td", {}, h("a", { href: "#evidence/" + r.ev_id }, r.ev_id)), h("td", { class: "cell-title" }, r.title),
      h("td", {}, r.type), h("td", {}, r.tier), h("td", {}, r.collected), h("td", { class: "num" }, r.file_count))) : [h("tr", {}, h("td", { colspan: 6, class: "empty" }, "No evidence matches."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}

async function detail(root, api, id) {
  const d = await api.get("/api/evidence/" + id);
  const e = d.evidence, c = d.cited_by;
  const preview = h("pre", { hidden: true });
  const previewTitle = h("div", { class: "small" }), viewer = h("div", {});
  const src = /^https?:\/\//.test(e.source_location) ? h("a", { href: e.source_location, target: "_blank", rel: "noopener noreferrer" }, e.source_location) : e.source_location;
  root.replaceChildren(h("a", { class: "back", href: "#evidence" }, "← Evidence"), h("h2", {}, e.title.startsWith(e.ev_id) ? e.title : `${e.ev_id}: ${e.title}`),
    h("dl", { class: "kv" }, h("dt", {}, "Tier"), h("dd", {}, e.tier || "unrated"), h("dt", {}, "Type"), h("dd", {}, e.type), h("dt", {}, "Collected"), h("dd", {}, e.collected),
      h("dt", {}, "Source"), h("dd", {}, src), h("dt", {}, "Status"), h("dd", {}, e.status), h("dt", {}, "Original SHA-256"), h("dd", {}, e.original_sha256 || "not recorded"),
      h("dt", {}, "Folder"), h("dd", {}, e.folder)),
    h("h2", {}, "Summary"), e.content_md ? md(e.content_md) : h("p", { class: "small" }, "(no summary recorded)"),
    h("h2", { class: "gap" }, `Files (${d.files.length})`),
    h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["File", "Role", "Size", "SHA-256", ""].map((x) => h("th", {}, x)))), h("tbody", {}, d.files.map((fl) => {
      const acts = h("td", {});
      if (fl.has_text) {
        const b = h("button", { class: "link" }, "text");
        b.addEventListener("click", async () => {
          const t = await api.get(`/api/evidence/${id}/files/${fl.id}/text`);
          previewTitle.textContent = fl.path + (t.truncated ? ` (first ${Math.round(t.text.length / 1024)} KB of ${t.chars.toLocaleString()} characters)` : "");
          viewer.replaceChildren(); preview.textContent = t.text; preview.hidden = false; preview.scrollIntoView({ block: "nearest" });
        });
        acts.append(b, " ");
      }
      if (canPreview(fl.path)) {
        const pv = h("button", { class: "link" }, "preview");
        pv.addEventListener("click", () => { previewTitle.textContent = fl.path; viewer.replaceChildren(filePreview(`/api/evidence/${id}/files/${fl.id}/raw`, fl.path)); preview.hidden = true; viewer.scrollIntoView({ block: "nearest" }); });
        acts.append(pv, " ");
      }
      acts.append(h("a", { href: `/api/evidence/${id}/files/${fl.id}/raw`, target: "_blank", rel: "noopener" }, "open"));
      return h("tr", {}, h("td", { class: "cell-title" }, fl.path.split("/").slice(-2).join("/")), h("td", {}, fl.role), h("td", { class: "num" }, size(fl.size_bytes)), h("td", { class: "small" }, (fl.sha256 || "").slice(0, 12)), acts);
    })))),
    previewTitle, viewer, preview,
    h("h2", { class: "gap" }, `Chain of custody (${(d.custody || []).length})`),
    (d.custody || []).length ? h("ul", { class: "runs" }, d.custody.map((c) => h("li", {}, h("strong", {}, c.action), ` ${c.at.replace("T", " ").replace("Z", "")} `, h("span", { class: "small" }, Object.entries(c.detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join("; ")))))
      : h("p", { class: "small" }, "No custody log in the database for this item (older items keep theirs in chain-of-custody.md)."),
    h("p", {}, h("a", { href: `/api/evidence/${id}/bundle`, download: "" }, "Export custody bundle (zip)"), h("span", { class: "small" }, " the original, text, summary and generated manifest, source.json and chain-of-custody.md, for handing over or archiving.")));
  const list = (title, rows, row) => rows.length ? [h("h2", { class: "gap" }, title), h("ul", { class: "runs" }, rows.map(row))] : [];
  root.append(h("h2", { class: "gap" }, "Cited by"),
    h("p", { class: "small" }, `${c.fact_count} fact${c.fact_count === 1 ? "" : "s"} cite this item.`),
    ...list("Entities", c.entities, (r) => h("li", {}, h("a", { href: "#entities/" + r.id }, r.name), ` (${r.type})`)),
    ...list("Actions", c.actions, (r) => h("li", {}, h("a", { href: "#triage/" + r.id }, r.ref), `: ${r.title} `, h("span", { class: "badge " + r.status }, r.status))),
    ...list("Board notes", c.board_notes, (r) => h("li", {}, `${r.meeting_date} ${r.kind}: ${r.title}`)),
    commentsPanel(api, "evidence", id), removeBlock(api, id));
}

// Useless captures (a login page, an empty page) can be taken out. The folder is moved to investigation/evidence/removed with the reason, not destroyed.
function removeBlock(api, id) {
  const reason = h("input", { type: "text", size: 40, placeholder: "why (a login page, empty, duplicate...)", "aria-label": "Reason for removing" });
  const task = h("input", { type: "checkbox", id: "rm-task" });
  const go = h("button", { class: "secondary", type: "button" }, "Remove this evidence"), msg = h("p", { class: "small", role: "status" });
  go.addEventListener("click", async () => {
    if (!confirm(`Remove ${id} from the case? Its files are moved to investigation/evidence/removed and can be put back by hand.`)) return;
    try { await api.post(`/api/evidence/${id}/remove`, { reason: reason.value, with_review_task: task.checked }); location.hash = "#evidence"; }
    catch (e) { msg.textContent = e.message || String(e); }
  });
  return h("div", {}, h("h2", { class: "gap" }, "Remove"), h("p", { class: "small" }, "Refused while a finding, claim, link, action or board note relies on it."), h("p", {}, reason, " ", go), h("p", { class: "small" }, task, h("label", { for: "rm-task" }, " Also delete this item's review task in Triage, with any comments on it")), msg);
}
