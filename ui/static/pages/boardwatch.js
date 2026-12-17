// Workflows > Board watch: public meeting portals checked for new or amended meetings. Each meeting's agenda and attached files are filed as
// evidence; the case's saved name searches run over their text and every mention goes to Triage. See datastore/boardwatch.py.
import { h } from "/app.js";

const PLATFORM = { boarddocs: "BoardDocs", diligent: "Diligent Community" };

export async function render(root, api, name = "") {
  const msg = h("p", { class: "msg", role: "status" });
  const say = (t) => { msg.className = "msg ok"; msg.textContent = t; };
  const fail = (e) => { msg.className = "msg err"; msg.textContent = e.message || String(e); };
  if (name) return detail(root, api, name, msg, say, fail);

  const list = h("div"), terms = h("div");
  async function load() {
    const d = await api.get("/api/boardwatch");
    list.replaceChildren(d.watches.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Watch", "Portal", "Meetings filed", "Mentions", "Checked", "Schedule"].map((c) => h("th", {}, c)))),
      h("tbody", {}, d.watches.map((w) => h("tr", {}, h("td", {}, h("a", { href: "#workflows/boardwatch/" + w.name }, w.title || w.name)), h("td", {}, PLATFORM[w.platform]),
        h("td", {}, String(w.meetings)), h("td", {}, String(w.hits)), h("td", { class: "small" }, (w.checked || "never").slice(0, 16).replace("T", " ")), h("td", {}, w.schedule === "manual" ? "by hand" : w.schedule)))))
      : h("p", { class: "small" }, "No watches yet."));
    drawTerms(d.terms);
  }
  function drawTerms(ts) {
    const term = h("input", { id: "bw-term", size: 30, placeholder: "Orla Quennell, or Quennell, Orla" }), kind = h("select", { id: "bw-kind" }, h("option", { value: "name" }, "a name"), h("option", { value: "words" }, "words"));
    const note = h("input", { id: "bw-note", size: 30, placeholder: "why (optional)" }), add = h("button", { class: "primary", type: "button" }, "Add search");
    add.addEventListener("click", async () => { try { await api.post("/api/boardwatch/terms", { term: term.value, kind: kind.value, note: note.value }); say(`Saved: ${term.value}.`); load(); } catch (e) { fail(e); } });
    terms.replaceChildren(
      ts.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Search", "Kind", "Why", ""].map((c) => h("th", {}, c)))), h("tbody", {}, ts.map((t) => {
        const tog = h("button", { class: "link", type: "button" }, t.active ? "pause" : "resume");
        tog.addEventListener("click", async () => { try { await api.put("/api/boardwatch/terms/" + t.id, { active: !t.active }); load(); } catch (e) { fail(e); } });
        const del = h("button", { class: "link", type: "button" }, "delete"); let armed = false;
        del.addEventListener("click", async () => { if (!armed) { armed = true; del.textContent = "really delete?"; return; } try { await api.del("/api/boardwatch/terms/" + t.id); load(); } catch (e) { fail(e); } });
        return h("tr", { class: t.active ? "" : "muted" }, h("td", {}, t.term), h("td", {}, t.kind === "name" ? "name" : "words"), h("td", { class: "small" }, t.note), h("td", {}, h("div", { class: "bulkbar" }, tog, del)));
      }))) : h("p", { class: "small" }, "No saved searches yet: a watch files meetings but finds nothing until you add some."),
      h("div", { class: "form" }, h("label", { for: "bw-term" }, "Find"), term, h("label", { for: "bw-kind" }, "As"), kind, h("label", { for: "bw-note" }, "Why"), note), add);
  }

  const f = { name: h("input", { id: "bw-name", size: 20, placeholder: "e.g. riverton-board" }), title: h("input", { id: "bw-title", size: 40, placeholder: "e.g. Riverton school board" }),
    platform: h("select", { id: "bw-platform" }, Object.entries(PLATFORM).map(([v, t]) => h("option", { value: v }, t))), site: h("input", { id: "bw-site", size: 60, placeholder: "https://go.boarddocs.com/<state>/<district>/Board.nsf" }),
    committee: h("input", { id: "bw-committee", size: 20, placeholder: "BoardDocs committee id" }), start: h("input", { id: "bw-start", type: "date" }) };
  f.platform.addEventListener("change", () => { const bd = f.platform.value === "boarddocs"; f.committee.disabled = !bd; f.site.placeholder = bd ? "https://go.boarddocs.com/<state>/<district>/Board.nsf" : "https://<org>.community.diligentoneplatform.com"; });
  const make = h("button", { class: "primary", type: "button" }, "Create watch");
  make.addEventListener("click", async () => {
    try { const r = await api.post("/api/boardwatch", Object.fromEntries(Object.entries(f).map(([k, el]) => [k, el.value]))); location.hash = "#workflows/boardwatch/" + r.name; } catch (e) { fail(e); }
  });
  root.append(h("p", { class: "small" }, "A watch checks a public meeting portal for new or amended meetings. Each one is filed as evidence with its agenda and every file the agenda links to (HR lists, contracts, exhibits), with their text; the saved searches below run over that text, and a meeting that mentions one opens a Triage sub-task with each line and page. Nothing is read by AI: a person reads the mentions."),
    msg, list, h("h3", {}, "Saved searches"), h("p", { class: "small" }, "Used by every watch. A name is found as First Last (with middle names or initials), Last, First and Last First, with a hyphen or a space in a double surname, and under the name variants recorded on the Sweeps tab. Words are found as written; case is ignored."),
    terms, h("details", {}, h("summary", {}, "New watch"),
      h("div", { class: "form" }, h("label", { for: "bw-name" }, "Short name"), f.name, h("label", { for: "bw-title" }, "Title"), f.title, h("label", { for: "bw-platform" }, "Portal"), f.platform,
        h("label", { for: "bw-site" }, "Site"), f.site, h("label", { for: "bw-committee" }, "Committee"), f.committee, h("label", { for: "bw-start" }, "First meeting date"), f.start),
      h("p", { class: "small" }, "The first check reads every meeting from the first meeting date (default: 60 days ago), up to six a run; later checks look 45 days back and 60 days ahead, and file a meeting again only when its agenda or file list changes."), make));
  load().catch(fail);
}

async function detail(root, api, name, msg, say, fail) {
  const head = h("div"), meetings = h("div"), hits = h("div");
  async function load() {
    const d = await api.get("/api/boardwatch/" + name), w = d.watch;
    const sched = h("select", { id: "bw-sched", "aria-label": "Check on a schedule" }, [["manual", "by hand"], ["daily", "daily"], ["weekly", "weekly"]].map(([v, t]) => h("option", { value: v, selected: w.schedule === v }, t)));
    sched.addEventListener("change", async () => { try { await api.put(`/api/boardwatch/${name}/schedule`, { schedule: sched.value }); say(sched.value === "manual" ? "Checked by hand only." : `Checked ${sched.value}.`); } catch (e) { fail(e); } });
    const runB = h("button", { class: "primary", type: "button" }, "Check now");
    runB.addEventListener("click", () => run());
    const del = h("button", { class: "secondary", type: "button" }, "Remove watch"); let armed = false;
    del.addEventListener("click", async () => { if (!armed) { armed = true; del.textContent = "Really remove? (the evidence stays)"; return; } try { await api.del("/api/boardwatch/" + name); location.hash = "#workflows/boardwatch"; } catch (e) { fail(e); } });
    head.replaceChildren(h("h3", {}, w.title || w.name),
      h("p", { class: "small" }, `${PLATFORM[w.platform]}: ${w.site}${w.committee ? ` (committee ${w.committee})` : ""}. From ${w.start}. `, w.task ? ["Triage task ", h("a", { href: "#triage/" + w.action_id }, w.task), ". "] : "",
        `Last checked ${(w.checked || "never").slice(0, 16).replace("T", " ")}${w.last_result ? ": " + w.last_result : ""}.`),
      h("p", { class: "small" }, d.terms.length ? `Searching for ${d.terms.map((t) => t.term).join("; ")}.` : "No saved searches yet: add some on the Board watch tab."),
      h("div", { class: "bulkbar" }, runB, h("label", { for: "bw-sched" }, "Check"), sched, del));
    meetings.replaceChildren(d.meetings.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Date", "Meeting", "Filed as", "Files", "Mentions"].map((c) => h("th", {}, c)))),
      h("tbody", {}, d.meetings.map((m) => h("tr", {}, h("td", {}, m.meeting_date), h("td", {}, m.title), h("td", {}, m.ev_ids.split("; ").filter(Boolean).map((e, i) => [i ? ", " : "", h("a", { href: "#evidence/" + e }, e)])),
        h("td", {}, String(m.files)), h("td", {}, String(m.hits))))))
      : h("p", { class: "small" }, "No meetings filed yet: Check now."));
    hits.replaceChildren(d.hits.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Meeting", "Found", "Where", "Line", "Task"].map((c) => h("th", {}, c)))),
      h("tbody", {}, d.hits.map((x) => h("tr", {}, h("td", { class: "small" }, `${x.meeting_date} ${x.meeting_title}`), h("td", {}, h("strong", {}, x.term)),
        h("td", { class: "small" }, h("a", { href: "#evidence/" + x.ev_id }, x.ev_id), ` ${x.file}${x.page > 1 ? `, p. ${x.page}` : ""}`, x.url ? [" ", h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, "source")] : ""),
        h("td", { class: "small" }, x.excerpt), h("td", {}, x.task || "")))))
      : h("p", { class: "small" }, "No mentions yet."));
  }
  async function run() {
    say("Checking… about a second per request: a meeting with many attachments takes a minute or two.");
    try {
      const job = await api.post("/api/runs", { connector: "tool-board-watch", inputs: { watch: name } });
      for (let i = 0; i < 2400; i++) {
        await new Promise((r) => setTimeout(r, 3000));
        const j = await api.get("/api/runs/" + job.id);
        if (j.status === "done") { say((j.result || {}).summary || "Done."); return load(); }
        if (j.status === "error") throw new Error(j.error || "the check failed");
      }
    } catch (e) { fail(e); }
  }
  root.append(h("p", {}, h("a", { href: "#workflows/boardwatch" }, "← all watches")), head, msg, h("h3", {}, "Meetings"), meetings, h("h3", {}, "Mentions"), hits);
  load().catch(fail);
}
