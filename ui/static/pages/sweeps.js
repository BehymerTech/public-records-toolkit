// Workflows > Sweeps: check everyone on a list (a staff directory, a roster of coaches) against the state's licensing records. The people, how each was
// identified and what the record shows are kept in the case database (datastore/sweeps.py); this page adds the roster, runs the check, and is where a
// person settles who someone is and records a review. A CSV export is there when one is wanted.
import { h, qs, pager, sortHead } from "/app.js";

const PAGE = 50;
const MATCH = { pending: "not identified yet", matched: "identified", ambiguous: "several possible", no_record: "no record", excluded: "left out" };
const FLAG = { ok: "nothing shown", discipline: "public discipline", credential_action: "credential under action", license_gap: "worked without a valid credential", no_role_credential: "no credential for the job" };
const REVIEW = { "": "not reviewed", open: "open", cleared: "cleared", concern: "concern", historical: "historical" };
const flagBadges = (f) => (f || "").split(",").filter(Boolean).map((x) => h("span", { class: "badge " + (x === "ok" ? "complete" : "new") }, FLAG[x] || x));

async function upload(file, url) {
  const r = await fetch(url + (url.includes("?") ? "&" : "?") + "name=" + encodeURIComponent(file.name), { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

function filePick(label, onFile) {
  const inp = h("input", { type: "file", accept: ".csv,.html,.htm,.txt", "aria-label": label, hidden: true });
  const b = h("button", { class: "secondary", type: "button" }, label);
  b.addEventListener("click", () => inp.click());
  inp.addEventListener("change", () => { if (inp.files[0]) onFile(inp.files[0]); inp.value = ""; });
  return h("span", {}, b, inp);
}

export async function render(root, api, arg = "") {
  if (arg) return renderSweep(root, api, arg);
  const msg = h("p", { class: "msg", role: "status" }), list = h("div"), lists = h("div");
  const fail = (e) => { msg.className = "msg err"; msg.textContent = e.message; };

  async function draw() {
    const all = await api.get("/api/sweeps");
    list.replaceChildren(all.length
      ? h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Sweep", "People", "Identified", "Several possible", "No record", "Flagged", "Reviewed", "Last checked", "Watch"].map((c) => h("th", { scope: "col" }, c)))),
          h("tbody", {}, all.map((s) => { const c = s.counts, fl = Object.entries(c.flags).filter(([k]) => k !== "ok").reduce((a, [, v]) => a + v, 0);
            return h("tr", {}, h("td", { class: "cell-title" }, h("a", { href: "#workflows/sweeps/" + s.name }, s.title || s.name), s.description ? h("div", { class: "small" }, s.description) : ""),
              h("td", { class: "num" }, c.total), h("td", { class: "num" }, c.matched), h("td", { class: "num" }, c.ambiguous), h("td", { class: "num" }, c.no_record), h("td", { class: "num" }, fl), h("td", { class: "num" }, c.reviewed),
              h("td", { class: "small nowrap" }, (s.checked || "").slice(0, 10) || "never"), h("td", { class: "small" }, s.watch && s.watch !== "manual" ? s.watch : "off")); }))))
      : h("p", { class: "small" }, "No sweeps yet. Create one below, then add its roster."));
  }

  // ---- new sweep ----
  const f = { name: h("input", { id: "sw-name", size: 18, placeholder: "e.g. nurses-2026" }), title: h("input", { id: "sw-title", size: 34, placeholder: "School nurses and therapists" }),
    title_filter: h("input", { id: "sw-inc", size: 30, placeholder: "e.g. NURSE|THERAPIST (blank: everyone)" }), exclude_filter: h("input", { id: "sw-exc", size: 24, placeholder: "e.g. SUBSTITUTE" }),
    description: h("input", { id: "sw-desc", size: 50, placeholder: "what the list is and where it came from" }) };
  const make = h("button", { class: "primary", type: "button" }, "Create sweep");
  make.addEventListener("click", async () => {
    try { const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value.trim()])); await api.post("/api/sweeps", body); location.hash = "#workflows/sweeps/" + body.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); }
    catch (e) { fail(e); }
  });

  // ---- name variants and role rules ----
  async function drawLists() {
    const d = await api.get("/api/sweeps/lists");
    const alias = h("input", { size: 24, placeholder: "Quillon-Ashdown, Quentin", "aria-label": "Name as a list writes it" }), canon = h("input", { size: 24, placeholder: "Ashdown-Quillon, Quentin", "aria-label": "Name as the record has it" }), vnote = h("input", { size: 24, placeholder: "note", "aria-label": "Note" });
    const addV = h("button", { class: "secondary", type: "button" }, "Add variant");
    addV.addEventListener("click", async () => { try { await api.put("/api/sweeps/variants", { alias: alias.value, canonical: canon.value, note: vnote.value }); drawLists(); } catch (e) { fail(e); } });
    const tp = h("input", { size: 22, placeholder: "job title pattern", "aria-label": "Job title pattern" }), cp = h("input", { size: 28, placeholder: "credential pattern", "aria-label": "Credential pattern" }), rnote = h("input", { size: 24, placeholder: "note", "aria-label": "Rule note" });
    const addR = h("button", { class: "secondary", type: "button" }, "Add rule");
    addR.addEventListener("click", async () => { try { await api.put("/api/sweeps/rules", { title_pattern: tp.value, credential_pattern: cp.value, note: rnote.value }); drawLists(); } catch (e) { fail(e); } });
    const delBtn = (fn) => { const b = h("button", { class: "link", type: "button" }, "remove"); b.addEventListener("click", async () => { try { await fn(); drawLists(); } catch (e) { fail(e); } }); return b; };
    lists.replaceChildren(
      h("h3", {}, "Name variants"), h("p", { class: "small" }, "Lists misspell and reorder names. A roster row written as the variant is added under the name on the record (the roster's spelling is kept beside it)."),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Written on a list as", "Record has", "Note", ""].map((c) => h("th", { scope: "col" }, c)))),
        h("tbody", {}, d.variants.map((v) => h("tr", {}, h("td", {}, v.alias), h("td", {}, v.canonical), h("td", { class: "small" }, v.note), h("td", {}, delBtn(() => api.del("/api/sweeps/variants" + qs({ alias: v.alias }))))))))),
      h("div", { class: "bulkbar" }, alias, " ", canon, " ", vnote, " ", addV),
      h("h3", {}, "Credential a job title needs"), h("p", { class: "small" }, "A person whose job title matches the first pattern and who holds no current credential matching the second is flagged \"no credential for the job\". The first rule that matches a title is used. Both are regular expressions; case is ignored."),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Job title", "Credential", "Note", ""].map((c) => h("th", { scope: "col" }, c)))),
        h("tbody", {}, d.rules.map((r) => h("tr", {}, h("td", {}, h("code", {}, r.title_pattern)), h("td", {}, h("code", {}, r.credential_pattern)), h("td", { class: "small" }, r.note), h("td", {}, r.id ? delBtn(() => api.del("/api/sweeps/rules/" + r.id)) : "")))))),
      h("div", { class: "bulkbar" }, tp, " ", cp, " ", rnote, " ", addR));
  }

  root.append(h("p", { class: "small" }, "A sweep checks everyone on a list against the state's educator licensing records: who each person is (by state ID), their current credentials, public discipline, school years worked without a valid credential, and whether they hold the credential their job title normally needs. It is kept in the case database; a re-check on a schedule watches for changes and opens a Triage task when someone's record changes."),
    list, msg,
    h("details", { class: "gap" }, h("summary", {}, "New sweep"),
      h("div", { class: "form" }, h("label", { for: "sw-name" }, "Short name"), f.name, h("label", { for: "sw-title" }, "Title"), f.title,
        h("label", { for: "sw-inc" }, "Only job titles matching"), f.title_filter, h("label", { for: "sw-exc" }, "Except job titles matching"), f.exclude_filter,
        h("label", { for: "sw-desc" }, "Description"), f.description), h("div", {}, make)),
    h("details", { class: "gap" }, h("summary", {}, "Name variants and job-title rules"), lists));
  await Promise.all([draw(), drawLists()]);
}

async function renderSweep(root, api, name) {
  const st = { match: "", flag: "", review: "", q: "", sort: "", dir: "", offset: 0 };
  const msg = h("p", { class: "msg", role: "status" }), head = h("div"), body = h("tbody"), pg = h("div", { class: "pager" }), summary = h("p", { class: "small", role: "status" });
  const fail = (e) => { msg.className = "msg err"; msg.textContent = e.message; };
  const say = (t) => { msg.className = "msg"; msg.textContent = t; };
  const open = new Set();

  const sel = (id, label, opts, key) => { const s = h("select", { id }, opts.map(([v, t]) => h("option", { value: v }, t))); s.addEventListener("change", () => { st[key] = s.value; st.offset = 0; load(); }); return h("div", {}, h("label", { for: id }, label), s); };
  const search = h("input", { id: "sw-q", type: "search", placeholder: "name, title, state ID, note", autocomplete: "off" });
  let timer; search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { st.q = search.value.trim(); st.offset = 0; load(); }, 250); });
  const filters = h("div", { class: "filters" },
    sel("sw-fm", "Identity", [["", "any"], ...Object.entries(MATCH)], "match"),
    sel("sw-ff", "Record shows", [["", "anything"], ["flagged", "anything flagged"], ...Object.entries(FLAG)], "flag"),
    sel("sw-fr", "Review", [["", "any"], ["none", "not reviewed"], ...Object.entries(REVIEW).filter(([k]) => k)], "review"),
    h("div", {}, h("label", { for: "sw-q" }, "Search"), search));
  const cols = [{ label: "Name", key: "name" }, { label: "Job title", key: "title" }, { label: "Location", key: "location" }, { label: "Identity", key: "match" }, { label: "Record shows", key: "flag" }, { label: "Review", key: "review" }];

  async function run(inputs = {}) {
    say("Checking… identifying people takes about a second each; looking up their records about four seconds each.");
    try {
      const job = await api.post("/api/runs", { connector: "tool-staff-sweep", inputs: { sweep: name, ...inputs } });
      for (let i = 0; i < 2400; i++) {
        await new Promise((r) => setTimeout(r, 3000));
        const j = await api.get("/api/runs/" + job.id);
        if (j.status === "done") { say((j.result || {}).summary || "Done."); return load(true); }
        if (j.status === "error") throw new Error(j.error || "the check failed");
        if (i % 10 === 9) load(true);
      }
    } catch (e) { fail(e); }
  }

  function drawHead(d) {
    const s = d.sweep, c = d.counts, fl = Object.entries(c.flags).filter(([k]) => k !== "ok");
    const watch = h("select", { id: "sw-watch", "aria-label": "Re-check on a schedule" }, [["manual", "off"], ["weekly", "weekly"], ["monthly", "monthly"]].map(([v, t]) => h("option", { value: v, selected: (s.watch || "manual") === v }, t)));
    watch.addEventListener("change", async () => { try { await api.put(`/api/sweeps/${name}/watch`, { schedule: watch.value }); say(watch.value === "manual" ? "Watch turned off." : `Re-checked ${watch.value}; a change opens a Triage sub-task.`); } catch (e) { fail(e); } });
    const runB = h("button", { class: "primary", type: "button" }, "Run the check"), idB = h("button", { class: "secondary", type: "button" }, "Identify only");
    runB.addEventListener("click", () => run()); idB.addEventListener("click", () => run({ look_up: "none" }));
    head.replaceChildren(
      h("h3", {}, s.title || s.name), s.description ? h("p", { class: "small" }, s.description) : "",
      h("p", { class: "small" }, s.title_filter ? `Job titles matching ${s.title_filter}` : "Every job title", s.exclude_filter ? `, except ${s.exclude_filter}` : "", ". ",
        s.action_id ? ["Triage task ", h("a", { href: "#triage/" + s.action_id }, s.task_ref || "open"), ". "] : "", `Last checked ${(s.checked || "never").slice(0, 16)}.`),
      h("div", { class: "chips" }, h("span", { class: "badge" }, `${c.total} people`), h("span", { class: "badge complete" }, `${c.matched} identified`),
        c.ambiguous ? h("span", { class: "badge pending" }, `${c.ambiguous} several possible`) : "", c.no_record ? h("span", { class: "badge" }, `${c.no_record} no record`) : "",
        c.pending ? h("span", { class: "badge pending" }, `${c.pending} not identified yet`) : "", ...fl.map(([k, v]) => h("span", { class: "badge new" }, `${v} ${FLAG[k] || k}`)), h("span", { class: "badge" }, `${c.reviewed} reviewed`)),
      h("div", { class: "bulkbar" }, runB, " ", idB, " ",
        filePick("Add roster…", async (file) => { try { const r = await upload(file, `/api/sweeps/${name}/roster`); say(`${r.added} added, ${r.already} already in the sweep, ${r.filtered} left out by the job-title filter.`); load(true); } catch (e) { fail(e); } }), " ",
        filePick("Import earlier results…", async (file) => { try { const r = await upload(file, `/api/sweeps/${name}/roster?mode=results`); say(`${r.added} added, ${r.updated} updated from the earlier results.`); load(true); } catch (e) { fail(e); } }), " ",
        h("a", { class: "button secondary", href: `/api/sweeps/${name}/export.csv`, download: "" }, "Export CSV"), " ", h("label", { for: "sw-watch" }, "Re-check"), " ", watch),
      h("p", { class: "small" }, "Roster: a CSV whose first row names the columns (Last and First, or Name; Title; Location), or a saved staff-directory page with a table."));
  }

  async function detailRow(m) {
    const d = await api.get("/api/sweeps/member/" + m.id);
    const sid = h("input", { size: 11, placeholder: "two letters, seven digits", value: d.match === "matched" ? d.state_id : "", "aria-label": "State ID" }), why = h("input", { size: 30, placeholder: "how you know", "aria-label": "Why" });
    const act = (label, body) => { const b = h("button", { class: label === "Use this ID" ? "secondary" : "link", type: "button" }, label); b.addEventListener("click", async () => { try { await api.put(`/api/sweeps/member/${m.id}/match`, { ...body(), note: why.value }); load(true); } catch (e) { fail(e); } }); return b; };
    const rv = h("select", { "aria-label": "Review" }, Object.entries(REVIEW).map(([k, t]) => h("option", { value: k, selected: k === d.review_status }, t))), note = h("input", { size: 44, value: d.review_note, placeholder: "what you checked and what it means", "aria-label": "Review note" });
    const save = h("button", { class: "secondary", type: "button" }, "Save review");
    save.addEventListener("click", async () => { try { await api.put(`/api/sweeps/member/${m.id}/review`, { status: rv.value, note: note.value }); load(true); } catch (e) { fail(e); } });
    return h("div", { class: "sweepdetail" },
      d.match_basis ? h("p", { class: "small" }, "Identified: " + d.match_basis) : "",
      d.roster_name ? h("p", { class: "small" }, `The roster writes the name ${d.roster_name}.`) : "",
      d.entity_id ? h("p", {}, h("a", { href: "#entities/" + d.entity_id }, d.entity_name || "Record"), d.summary ? h("span", { class: "small" }, " · " + d.summary) : "") : "",
      d.flag_detail ? h("p", {}, d.flag_detail) : "",
      d.candidates.length ? h("div", {}, h("p", { class: "small" }, "People in the state's records with this name:"), h("ul", {}, d.candidates.map((c) => h("li", {}, `${c.state_id} ${c.last}, ${c.first}` + (c.birth_year ? ` (born ${c.birth_year})` : "") + " ",
        act("this one", () => ({ match: "matched", state_id: c.state_id })))))) : "",
      h("div", { class: "bulkbar" }, sid, " ", why, " ", act("Use this ID", () => ({ match: "matched", state_id: sid.value })), " ", act("no record", () => ({ match: "no_record" })), " ", act("leave out", () => ({ match: "excluded" })), " ", act("start again", () => ({ match: "pending" }))),
      h("div", { class: "bulkbar" }, rv, " ", note, " ", save),
      Object.keys(d.extra).length ? h("p", { class: "small" }, Object.entries(d.extra).map(([k, v]) => `${k}: ${v}`).join(" · ")) : "",
      h("details", {}, h("summary", { class: "small" }, `History (${d.events.length})`), h("ul", { class: "small" }, d.events.map((e) => h("li", {}, `${e.at} ${e.kind}: ${e.text}` + (e.actor ? ` (${e.actor})` : ""))))));
  }

  async function load(keepHead) {
    let d;
    try { d = await api.get(`/api/sweeps/${name}` + qs({ ...st, limit: PAGE })); } catch (e) { root.replaceChildren(h("a", { class: "back", href: "#workflows/sweeps" }, "← Sweeps"), h("p", { class: "msg err" }, e.message)); return; }
    if (keepHead !== false) drawHead(d);
    summary.textContent = `${d.total} of ${d.counts.total} people.`;
    const rows = [];
    for (const m of d.members) {
      const tog = h("button", { class: "link", type: "button", "aria-expanded": open.has(m.id) ? "true" : "false" }, `${m.last}, ${m.first}`);
      const tr = h("tr", {}, h("td", { class: "cell-title" }, tog), h("td", {}, m.title), h("td", { class: "small" }, m.location),
        h("td", {}, h("span", { class: "badge " + (m.match === "matched" ? "complete" : m.match === "ambiguous" || m.match === "pending" ? "pending" : "") }, MATCH[m.match] || m.match), m.state_id ? h("div", { class: "small" }, m.state_id + (m.match_manual ? " · set by hand" : "")) : ""),
        h("td", {}, ...(m.flag ? flagBadges(m.flag) : m.match === "matched" ? [h("span", { class: "small" }, "not checked yet")] : [])), h("td", {}, REVIEW[m.review_status] ?? m.review_status, m.review_note ? h("div", { class: "small" }, m.review_note) : ""));
      rows.push(tr);
      if (open.has(m.id)) { const cell = h("td", { colspan: 6 }, h("p", { class: "small" }, "Loading…")); rows.push(h("tr", { class: "subrow" }, cell)); detailRow(m).then((x) => cell.replaceChildren(x)).catch(fail); }
      tog.addEventListener("click", () => { open.has(m.id) ? open.delete(m.id) : open.add(m.id); load(false); });
    }
    body.replaceChildren(...(rows.length ? rows : [h("tr", {}, h("td", { colspan: 6, class: "empty" }, d.counts.total ? "No one matches." : "No one yet: add the roster."))]));
    pager(pg, st, d.total, PAGE, () => load(false));
  }

  root.append(h("a", { class: "back", href: "#workflows/sweeps" }, "← Sweeps"), head, msg, filters, summary,
    h("div", { class: "tablewrap" }, h("table", {}, sortHead(cols, st, () => load(false)), body)), pg);
  await load(true);
}
