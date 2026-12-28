// Evidence page: search items (optionally inside file text), open one for its summary, files and citations.
import { h, qs, evLinks, pager, sortHead, commentsPanel, md, rulesBanner } from "/app.js";
import { ask } from "/ask.js";
import { preview as filePreview, canPreview, isMedia, player } from "/preview.js";
import { speakButton } from "/speak.js";
import { clock, onlineAt, pairs, parseArg, pick, seek, transcript } from "/moments.js";

const PAGE = 50;

// Where an item's AI review task (DOC-<ev_id>) stands in Triage. busy: already queued or being worked, so sending again does nothing.
function triageState(t) {
  if (!t) return { text: "Not sent", busy: false };
  if (t.ai_state === "queued") return { text: "Queued for the AI pass", busy: true };
  if (t.ai_state === "working") return { text: "AI pass working on it", busy: true };
  if (t.review_state === "needed") return { text: "Write-up ready for review", busy: false, ready: true };
  if (t.ai_state === "failed") return { text: "AI pass failed", busy: false };
  if (t.status === "complete") return { text: "Reviewed", busy: false };
  return { text: "In triage", busy: false };
}
const triageLink = (ev, label) => h("a", { href: "#triage/ref:DOC-" + ev }, label);
async function sendToTriage(api, ev, note = "") {
  return api.post(`/api/evidence/${ev}/triage`, { note });
}
const SENT = { added: "Sent: added to Triage for the next AI pass.", queued: "Sent again: queued for the next AI pass.", already: "Already queued for the AI pass." };
const size = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : b > 1024 ? Math.round(b / 1024) + " KB" : b + " B");

export async function render(root, api, arg = "") {
  const to = parseArg(arg);
  if (to) return detail(root, api, to.id, to);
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
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "ID", key: "ev_id" }, { label: "Title", key: "title" }, { label: "Type", key: "type" }, { label: "Tier", key: "tier" }, { label: "Collected", key: "collected" }, { label: "AI reviewed", key: "ai_reviewed" }, { label: "Files", key: "files" }, { label: "Triage" }], f, load), body)), pg);
  let tiersDone = false;

  async function load() {
    const d = await api.get("/api/evidence" + qs({ ...f, limit: PAGE }));
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 7, class: "empty" }, "No datastore in this case yet."))); return; }
    if (!tiersDone) { tier.append(...Object.keys(d.tiers).map((t) => h("option", { value: t, selected: t === f.tier }, `${t} (${d.tiers[t]})`))); tiersDone = true; }
    summary.textContent = `${d.total.toLocaleString()} match.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h("tr", {}, h("td", {}, h("a", { href: "#evidence/" + r.ev_id }, r.ev_id)), h("td", { class: "cell-title" }, r.title),
      h("td", {}, r.type), h("td", {}, r.tier), h("td", {}, r.collected), h("td", {}, r.ai_reviewed || "never"), h("td", { class: "num" }, r.file_count), triageCell(r))) : [h("tr", {}, h("td", { colspan: 8, class: "empty" }, "No evidence matches."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  function triageCell(r) {
    const td = h("td", { class: "small triagecell" });
    const show = (t) => {
      const st = triageState(t);
      td.replaceChildren(t ? triageLink(r.ev_id, st.text) : st.text);
      if (!st.busy && !st.ready) {          // a waiting write-up is reviewed in Triage first (the detail page can still send it again)
        const b = h("button", { class: "link", type: "button", title: `Send ${r.ev_id} to the AI pass for a summary, facts and next steps` }, t ? "send again" : "send");
        b.addEventListener("click", async () => {
          b.disabled = true;
          try { const res = await sendToTriage(api, r.ev_id); show({ id: res.id, status: "new", ai_state: "queued", review_state: "" }); }
          catch (e) { b.disabled = false; td.title = e.message || String(e); b.textContent = "failed: retry"; }
        });
        td.append(" ", b);
      }
    };
    show(r.triage);
    return td;
  }
  await load();
}

// Audio and video originals play right on the item's page, above the file list, each with its transcript under it. open(file, at) shows a transcript
// and sets the player to a time: what an address like #evidence/EV-0001@1:05:12 asks for.
function recordings(api, id, files, source) {
  const all = pairs(files, isMedia), media = all.filter((p) => p.media), msg = h("p", { class: "small", role: "status" });
  if (!all.length) return { box: "", open: async () => {} };
  for (const p of all) {
    const name = (p.media || p.text).path.split("/").pop(), box = p.media ? player(`/api/evidence/${id}/files/${p.media.id}/raw`, p.media.path) : "";
    p.el = box && box.querySelector("audio,video");
    p.body = h("div", {}); p.fold = p.text ? h("details", {}, h("summary", {}, "Transcript"), p.body) : "";
    p.load = () => (p.view ||= api.get(`/api/evidence/${id}/files/${p.text.id}/text`).then((t) => {
      const v = transcript(id, p.media || p.text, t.text, { el: p.el || null, url: source, several: all.length > 1 });
      p.body.replaceChildren(v.box, t.truncated ? h("p", { class: "small" }, "Only the first part is shown; open the file for the rest.") : ""); return v;
    }).catch((e) => { p.view = null; p.body.replaceChildren(h("p", { class: "msg err" }, e.message || String(e))); }));
    if (p.fold) p.fold.addEventListener("toggle", () => { if (p.fold.open) p.load(); });
    p.box = h("div", { class: "recording" }, all.length > 1 ? h("div", { class: "small" }, name) : "", box, p.fold);
  }
  const title = !media.length ? "Transcript" : media.length > 1 ? "Recordings" : "Recording";
  const box = h("div", { class: "media" }, h("h2", { class: "gap" }, title), msg, all.map((p) => p.box));
  async function open(file, at) {
    const p = pick(all, file);
    if (!p) { msg.textContent = `This item holds ${all.length} recordings, and the link does not say which one${at == null ? "" : ` to open at ${clock(at)}`}.`; box.scrollIntoView(); return; }
    if (p.el && at != null) seek(p.el, at);
    if (p.fold) { p.fold.open = true; const v = await p.load(); if (v && at != null) v.show(at); }
    if (!p.el && at != null) {
      const url = onlineAt(source, at);
      msg.replaceChildren("The recording is not on file, only its transcript. ", url ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, `Watch it online at ${clock(at)}`) : "");
    }
    (all.length > 1 ? p.box : box).scrollIntoView();
  }
  return { box, open };
}

async function detail(root, api, id, to = {}) {
  const d = await api.get("/api/evidence/" + id);
  const e = d.evidence, c = d.cited_by;
  const rec = recordings(api, id, d.files, e.source_location), preview = h("pre", { hidden: true });
  const previewTitle = h("div", { class: "small" }), viewer = h("div", {});
  const src = /^https?:\/\//.test(e.source_location) ? h("a", { href: e.source_location, target: "_blank", rel: "noopener noreferrer" }, e.source_location) : e.source_location;
  root.replaceChildren(h("a", { class: "back", href: "#evidence" }, "← Evidence"), h("h2", {}, e.title.startsWith(e.ev_id) ? e.title : `${e.ev_id}: ${e.title}`),
    rulesBanner(api, "evidence", e.ev_id),
    h("dl", { class: "kv" }, h("dt", {}, "Tier"), h("dd", {}, e.tier || "unrated"), h("dt", {}, "Type"), h("dd", {}, e.type), h("dt", {}, "Collected"), h("dd", {}, e.collected), h("dt", {}, "AI reviewed"), h("dd", {}, e.ai_reviewed || "never"),
      h("dt", {}, "Source"), h("dd", {}, src), h("dt", {}, "Status"), h("dd", {}, e.status), h("dt", {}, "Original SHA-256"), h("dd", {}, e.original_sha256 || "not recorded"),
      h("dt", {}, "Folder"), h("dd", {}, e.folder)),
    triageBlock(api, id, d.triage),
    h("h2", {}, "Summary", e.content_md ? [" ", speakButton(() => e.content_md, `${e.ev_id}: summary`, "Read the summary aloud")] : ""), e.content_md ? md(e.content_md) : h("p", { class: "small" }, "(no summary recorded)"),
    rec.box,
    h("h2", { class: "gap" }, `Files (${d.files.length})`),
    h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["File", "Role", "Size", "SHA-256", ""].map((x) => h("th", {}, x)))), h("tbody", {}, d.files.map((fl) => {
      const acts = h("td", {});
      if (fl.has_text) {
        const b = h("button", { class: "link" }, "text");
        b.addEventListener("click", async () => {
          if (fl.timed) { rec.open(fl.id, null); return; }            // a transcript opens beside its recording, line by line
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
    commentsPanel(api, "evidence", id), matchBlock(api, id, e), removeBlock(api, id));
  if (to.at != null || to.file) await rec.open(to.file, to.at);
}

// Names the case holds, matched against this item's text on request. The dropbox does it by itself, except for a signed-in capture that may still hold
// the account's own chats: those wait until a person has checked the text (its summary says "not matched yet").
function matchBlock(api, id, e) {
  const held = /not matched yet/.test((e && e.content_md) || "");
  const go = h("button", { class: held ? "primary" : "secondary", type: "button" }, "Match names now"), msg = h("p", { class: "small", role: "status" });
  go.addEventListener("click", async () => {
    go.disabled = true; msg.textContent = "Matching…";
    try {
      const r = await api.post(`/api/evidence/${id}/match-names`, {});
      msg.textContent = r.too_many ? "Too many of the case's names appear (a roster or agenda): none were noted one by one."
        : `${r.added} mention(s) noted${r.already ? `, ${r.already} already noted` : ""}.` + (r.skipped.length ? ` Same name, probably someone else: ${r.skipped.map(([n, w]) => `${n} (${w})`).join("; ")}.` : "");
    } catch (e) { msg.textContent = e.message || String(e); }
    go.disabled = false;
  });
  return h("div", {}, h("h2", { class: "gap" }, "Names in the case"),
    h("p", { class: "small" }, held ? "Names were held for this capture because its text may still hold the signed-in account's own chats or notifications. Check the text first, then match."
      : "Notes this item on the records whose full name it prints (exact, one record per name; a name printed with another person's address or middle name is left out). Already-noted names are not repeated."),
    h("p", {}, go), msg);
}

// Useless captures (a login page, an empty page) can be taken out. The folder is moved to investigation/evidence/removed with the reason, not destroyed.
function removeBlock(api, id) {
  const reason = h("input", { type: "text", size: 40, placeholder: "why (a login page, empty, duplicate...)", "aria-label": "Reason for removing" });
  const task = h("input", { type: "checkbox", id: "rm-task" });
  const go = h("button", { class: "no", type: "button" }, "Remove this evidence…"), msg = h("p", { class: "msg", role: "status" });
  const say = (t, cls) => { msg.className = "msg " + (cls || ""); msg.textContent = t; };
  go.addEventListener("click", async () => {
    try {
      const { blockers } = await api.get(`/api/evidence/${id}/citing`), n = blockers.map(([w, c]) => `${c} ${c === 1 ? w.replace(/s\b/, "") : w}`).join(", ");
      const check = n ? { label: "Force remove", hint: `Keeps ${n}, but they will no longer cite ${id}. Proposed changes still waiting on it are dismissed.` } : null;
      if (!await ask(`Remove ${id} from the case?`, { text: (n ? `Still relied on by ${n}. ` : "") + "Its files are moved to investigation/evidence/removed and can be put back by hand.", check, ok: "Remove", tone: "no" })) return;
      go.disabled = true; say("Removing… this can take a few seconds.");
      await api.post(`/api/evidence/${id}/remove`, { reason: reason.value, with_review_task: task.checked, force: !!n }); location.hash = "#evidence";
    } catch (e) { go.disabled = false; say(e.message || String(e), "err"); }
  });
  return h("div", {}, h("h2", { class: "gap" }, "Remove"), h("p", { class: "small" }, "If a finding, connection, fact or board note relies on it, you are told which and can force the removal. Tasks that mention it stay as they are."), h("p", {}, reason, " ", go), h("label", { for: "rm-task", class: "check" }, task, " Also delete this item's review task in Triage, with any comments on it"), msg);
}

// Send to triage: the AI pass reads the item and writes a summary, the facts, findings and connections it supports (each quoted), what conflicts with the case, and next
// steps. Its proposals wait in Triage for a person to accept or dismiss; nothing is recorded or sent on its own. The sweep runs every 30 minutes.
function triageBlock(api, id, task) {
  const status = h("p", { class: "small", role: "status" });
  const note = h("input", { id: "tri-note", type: "text", size: 50, placeholder: "optional: what to look for or check", "aria-label": "Note for the AI pass" });
  const go = h("button", { type: "button", id: "tri-send", class: "secondary" });
  let cur = task;
  const label = () => {
    const busy = triageState(cur).busy;
    go.textContent = busy ? "Add note" : !cur ? "Send to triage" : triageState(cur).ready ? "Send again (replaces the waiting write-up)" : "Send to triage again";
    go.title = triageState(cur).ready ? "A write-up is waiting in Triage. Review it there first, or add a note above so the next pass revises it." : "";
    go.disabled = busy && !note.value.trim();          // already queued: only a note can be added
  };
  const show = (t, said = "") => {
    cur = t;
    status.replaceChildren(...(t ? [triageLink(id, `DOC-${id}`), `: ${triageState(t).text}.`] : ["Not sent to triage yet."]), said ? ` ${said}` : "");
    label();
  };
  note.addEventListener("input", label);
  go.addEventListener("click", async () => {
    const hadNote = !!note.value.trim();
    go.disabled = true;
    try {
      const r = await sendToTriage(api, id, note.value);
      note.value = "";
      show({ id: r.id, status: "new", ai_state: "queued", review_state: "" }, r.state === "already" && hadNote ? "Note added; the AI pass reads it first." : SENT[r.state] || "");
    } catch (e) { label(); status.append(" ", e.message || String(e)); }
  });
  show(task);
  return h("div", { class: "card gap triageblock" }, h("h2", {}, "Triage"),
    h("p", { class: "small" }, "Send this item to the AI pass. It writes a summary of what is new, the facts, findings and connections the text supports (each with the exact words), anything that conflicts with the case, and next steps. Proposed changes wait in Triage for you to accept or dismiss. The pass runs every 30 minutes."),
    h("p", {}, note, " ", go), status);
}
