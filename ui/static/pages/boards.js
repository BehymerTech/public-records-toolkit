// Boards: who votes with whom on a governing body. A pairwise heat map, a trend line for one member, per-member profiles, and the motions behind every number.
// Data: /api/boards and /api/boards/<id>/votes/<analysis> (datastore/boardvotes.py), read from the board notes already in the case. Counts are by motion on split votes only.
import { h, qs } from "/app.js";
import { render as renderNotes } from "/pages/board-notes.js";

const NS = "http://www.w3.org/2000/svg";
// A "style" attr is applied through the CSSOM: the page's Content-Security-Policy blocks style="" attributes set with setAttribute.
const svg = (tag, attrs = {}, ...kids) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) { if (k === "style") el.style.cssText = v; else el.setAttribute(k, v); } el.append(...kids); return el; };
const pct = (v) => Math.round(v * 100) + "%";
const slot = (n) => `var(--vz-s${n || 0})`;
const day = (iso) => Date.parse(iso + "T00:00:00Z") / 86400000;
const shiftYears = (iso, n) => { const d = new Date(iso + "T00:00:00Z"); d.setUTCFullYear(d.getUTCFullYear() + n); return d.toISOString().slice(0, 10); };
const RES = [["q", "By calendar quarter"], ["r20", "Rolling, last 20 split votes"], ["r30", "Rolling, last 30 split votes"], ["r60", "Rolling, last 60 split votes"]];
const MEASURE = [["agree", "Voted the same way"], ["oppose", "Directly opposed (For vs Against)"]];
const KIND_SHAPE = { board: "circle", supt: "diamond", case: "triangle" };

export async function render(root, api, arg = "") {
  root.classList.add("wide");
  const tabs = (cur) => h("nav", { class: "tabs", "aria-label": "Boards sections" }, [["", "Votes and members"], ["notes", "Board notes"]].map(([k, t]) => h("a", { href: "#boards" + (k ? "/" + k : ""), "aria-current": (k === "notes") === (cur === "notes") ? "page" : false }, t)));
  if (arg === "notes") { root.replaceChildren(h("h2", {}, "Boards"), tabs("notes")); return renderNotes(root, api); }       // the votes, events and notes behind the numbers
  const { boards, unassigned } = await api.get("/api/boards");
  root.replaceChildren(h("h2", {}, "Boards"), tabs(""));
  if (!boards.length) { root.append(addBoard(api, unassigned, () => render(root, api, arg)), h("p", { class: "empty" }, "No board yet. Add one above, then assign its votes to it.")); return; }
  const id = boards.some((b) => b.id === arg) ? arg : boards[0].id;
  const pick = h("select", { "aria-label": "Board" }, boards.map((b) => h("option", { value: b.id, selected: b.id === id }, b.name + (b.parent ? ` (${b.parent.name})` : ""))));
  pick.addEventListener("change", () => { location.hash = "#boards/" + pick.value; });
  root.append(h("div", { class: "filters" }, h("div", {}, h("label", {}, "Board"), pick)), addBoard(api, unassigned, () => render(root, api, id)));
  const board = boards.find((b) => b.id === id);
  if (!board.roll_calls) { root.append(h("p", { class: "empty" }, `${board.name} has no recorded roll calls yet. Votes come from a connector that names this board, or assign existing board notes to it above.`)); return; }

  const S = { metric: "agree", res: "r30", range: "all", focus: "", former: false, table: false, hidden: new Set() };
  const get = (name, p) => api.get(`/api/boards/${id}/votes/${name}${qs(p)}`).then((d) => { if (d.error) throw new Error(d.error); return d; });
  const meta = await get("meta", {});
  S.focus = meta.members[0].name;
  const msg = h("p", { class: "msg err", role: "status", hidden: true });
  const lead = h("p", { class: "small" }, `${meta.votes.toLocaleString()} motions, ${meta.roll_calls.toLocaleString()} with a recorded roll call, ${meta.split.toLocaleString()} split (not unanimous), ${meta.first} to ${meta.latest}. `,
    "Agreement is counted on split votes only: a unanimous vote says nothing about who agrees with whom. Roll calls are as printed in the source and can differ from the official minutes. Coincidence is not coordination.");
  const heat = h("div", { class: "tablewrap" }), chart = h("div"), profile = h("div"), drill = h("div", { class: "drill", hidden: true }), events = h("div");
  const bandOpts = meta.bands.map((b, i) => [`band${i}`, `${b.label}${b.role ? " (" + b.role + ")" : ""} ${b.start} to ${b.end}`]);
  const ranges = [["y2", "Last 2 years"], ["all", `All (${meta.first.slice(0, 4)} on)`], ...bandOpts];
  const bounds = (key) => {
    if (key === "y2") return [shiftYears(meta.latest, -2), meta.latest];
    if (key.startsWith("band")) { const b = meta.bands[+key.slice(4)]; return [b.start, b.end > meta.latest ? meta.latest : b.end]; }
    return [meta.first, meta.latest];
  };
  const sel = (label, opts, key, after) => { const el = h("select", { "aria-label": label }, opts.map(([v, t]) => h("option", { value: v, selected: S[key] === v }, t))); el.addEventListener("change", () => { S[key] = el.value; after(); }); return h("div", {}, h("label", {}, label), el); };
  const former = h("input", { type: "checkbox" }); former.addEventListener("change", () => { S.former = former.checked; paintHeat(); });
  root.append(lead, msg,
    h("h3", {}, "Who votes with whom"),
    h("div", { class: "filters" }, sel("Period", ranges, "range", () => { paintHeat(); paintChart(); }), sel("Measure", MEASURE, "metric", () => { paintHeat(); paintChart(); }), h("div", {}, h("label", {}, "Include former members"), former)),
    heat, drill, h("h3", {}, "Member profiles"), profile, h("h3", {}, "Trend for one member"), chart, h("h3", {}, "Events"), events);

  const names = () => meta.members.filter((m) => S.former || m.current).map((m) => m.name);
  const fail = (e) => { msg.textContent = e.message; msg.hidden = false; };

  async function paintHeat() {
    const [since, until] = bounds(S.range);
    let M;
    try { M = await get("matrix", { since, until, members: names().join("|") }); msg.hidden = true; } catch (e) { return fail(e); }
    const dir = S.metric === "agree" ? 0 : 2;
    const cell = (a, b) => {
      if (a === b) return h("td", { class: "hm diag", "aria-label": "same member" });
      const [same, n, opp] = M.cells[`${a}|${b}`]; const k = dir ? opp : same;
      const td = h("td", { class: "hm" + (n < 6 ? " thin" : "") + (n ? " go" : "") }, n ? pct(k / n) : "–", h("div", { class: "small" }, n ? `${k}/${n}` : "no shared votes"));
      if (n) { td.style.setProperty("--w", Math.round((k / n) * 100) + "%"); td.title = `${a} and ${b}: ${k} of ${n} split votes ${dir ? "directly opposed" : "voted the same way"}${n < 6 ? " (few votes: treat with care)" : ""}. Click to see the motions.`; td.tabIndex = 0; }
      const open = () => showPair(a, b, since, until);
      td.addEventListener("click", open); td.addEventListener("keydown", (ev) => { if (ev.key === "Enter") open(); });
      return td;
    };
    heat.replaceChildren(h("table", { class: "heatmap" }, h("thead", {}, h("tr", {}, h("th", {}), M.members.map((m) => h("th", {}, h("span", { class: "dot", style: "" }), m.short)))),
      h("tbody", {}, M.members.map((r) => h("tr", {}, h("th", {}, dot(r.slot), r.short), M.members.map((c) => cell(r.name, c.name)))))),
      h("p", { class: "small" }, `${M.split_votes} split votes of ${M.all_votes} recorded roll calls in this period. Darker means more ${dir ? "direct opposition" : "agreement"}; pale cells rest on fewer than six shared votes.`));
    heat.querySelectorAll(".dot").forEach((d, i) => { if (i < M.members.length) d.style.background = slot(M.members[i].slot); });
    profile.replaceChildren(h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Member", "Split votes cast", "With majority", "Alone", "Abstained", "Against", "Moved or seconded", "Missed"].map((c) => h("th", {}, c)))),
      h("tbody", {}, M.profile.map((p) => h("tr", {}, h("td", {}, dot(p.slot), p.short), h("td", { class: "num" }, p.split), h("td", { class: "num" }, p.split ? pct(p.with_majority / p.split) : ""),
        h("td", { class: "num" }, p.alone ? link(p.alone, () => showMember(p.member, "alone", since, until)) : 0), h("td", { class: "num" }, p.abstain), h("td", { class: "num" }, p.no), h("td", { class: "num" }, p.moved),
        h("td", { class: "num" }, p.missed ? link(p.missed, () => showMember(p.member, "missed", since, until)) : 0)))))));
  }
  const dot = (n) => { const d = h("span", { class: "dot" }); d.style.background = slot(n); return d; };
  const link = (t, fn) => { const b = h("button", { class: "link", type: "button" }, String(t)); b.addEventListener("click", fn); return b; };
  const roll = (ballots) => h("div", { class: "v-bal" }, ["For", "Against", "Abstained", "Absent"].map((k) => { const n = ballots.filter((r) => r[1] === k).map((r) => r[0]); return h("span", {}, h("u", {}, `${k} (${n.length})`), " " + (n.length ? n.join(", ") : "none")); }));
  const voteList = (title, v, extra) => {
    drill.hidden = false;
    const close = h("button", { class: "secondary", type: "button" }, "Close"); close.addEventListener("click", () => { drill.hidden = true; });
    drill.replaceChildren(h("h3", {}, title), h("p", { class: "small" }, `${v.total} motions${v.total > v.votes.length ? `, newest ${v.votes.length} shown` : ""}.`),
      h("ul", { class: "runs" }, v.votes.map((x) => h("li", {}, h("strong", {}, x.date), " ", x.subject, extra(x) ? h("span", { class: "small" }, "  " + extra(x)) : "", h("div", { class: "small" }, `${x.motion} ${x.result ? "· " + x.result : ""}${x.mover ? " · moved by " + x.mover : ""}${x.seconder ? ", seconded by " + x.seconder : ""}`), roll(x.ballots)))), close);
    drill.scrollIntoView({ block: "nearest" });
  };
  async function showPair(a, b, since, until) {
    try {
      const mode = S.metric === "agree" ? "same" : "opposed";
      const v = await get("votes", { a, b, mode, since, until });
      voteList(`${v.a} and ${v.b}: ${mode === "same" ? "voted the same way" : "directly opposed"} (${since} to ${until})`, v, (x) => `${v.a}: ${x.a}, ${v.b}: ${x.b}`);
    } catch (e) { fail(e); }
  }
  async function showMember(m, mode, since, until) {
    try { const v = await get("member", { m, mode, since, until }); voteList(`${v.short}: ${mode === "missed" ? "motions missed" : "motions where no one else voted the same way"}`, v, (x) => x.x); } catch (e) { fail(e); }
  }

  async function paintChart() {
    const [since, until] = bounds(S.range);
    let D;
    try { D = await get("series", { focus: S.focus, metric: S.metric, res: S.res, since, until, members: names().join("|"), others: names().join("|") }); } catch (e) { return fail(e); }
    const who = h("select", { "aria-label": "Member to follow" }, meta.members.map((m) => h("option", { value: m.name, selected: m.name === S.focus }, m.short + (m.current ? "" : " (former)"))));
    who.addEventListener("change", () => { S.focus = who.value; paintChart(); });
    const res = h("select", { "aria-label": "Resolution" }, RES.map(([v, t]) => h("option", { value: v, selected: v === S.res }, t))); res.addEventListener("change", () => { S.res = res.value; paintChart(); });
    const tbl = h("input", { type: "checkbox", checked: S.table }); tbl.addEventListener("change", () => { S.table = tbl.checked; paintChart(); });
    const live = D.series.filter((s) => !S.hidden.has(s.member));
    const W = 980, H = 360, L = 48, R = 16, T = 14, B = 50, t0 = day(since), t1 = day(until);
    const x = (d) => L + ((day(d) - t0) / Math.max(1, t1 - t0)) * (W - L - R), y = (v) => T + (1 - v) * (H - T - B);
    const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "linechart", role: "img", "aria-label": `${S.metric === "agree" ? "Share of split votes voted the same way" : "Share of split votes directly opposed"} with ${D.short}, over time` });
    meta.bands.forEach((b, i) => { if (b.end < since || b.start > until) return; const a = Math.max(x(b.start < since ? since : b.start), L), z = Math.min(x(b.end > until ? until : b.end), W - R); g.append(svg("rect", { x: a, y: T, width: Math.max(0, z - a), height: H - T - B, class: "v-band" + (i % 2 ? " alt" : "") }), svg("text", { x: a + 4, y: T + 12, class: "v-bandlabel" }, b.label)); });
    for (let v = 0; v <= 1; v += 0.25) g.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "v-grid" }), svg("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end", class: "v-tick" }, pct(v)));
    for (let yr = +since.slice(0, 4) + 1; yr <= +until.slice(0, 4); yr++) g.append(svg("text", { x: x(`${yr}-01-01`), y: H - B + 16, "text-anchor": "middle", class: "v-tick" }, String(yr)));
    for (const s of live) {
      const pts = s.points.filter((p) => p.v != null);
      g.append(svg("polyline", { points: pts.map((p) => `${x(p.d).toFixed(1)},${y(p.v).toFixed(1)}`).join(" "), class: "v-line", style: `stroke:${slot(s.slot)}`, fill: "none" }));
      const last = pts[pts.length - 1]; if (last) g.append(svg("circle", { cx: x(last.d), cy: y(last.v), r: 4, style: `fill:${slot(s.slot)}`, class: "v-dot" }, svg("title", {}, `${s.short}: ${pct(last.v)} (${last.k} of ${last.n} split votes) at ${last.d}`)));
    }
    meta.events.filter((e) => e.date >= since && e.date <= until).forEach((e) => g.append(svg("circle", { cx: x(e.date), cy: H - B + 32, r: 5, class: "v-shp" }, svg("title", {}, `${e.date}: ${e.label}`))));
    const leg = h("div", { class: "legend" }, D.series.map((s) => { const c = h("input", { type: "checkbox", checked: !S.hidden.has(s.member), "aria-label": "Show " + s.short }); c.addEventListener("change", () => { if (c.checked) S.hidden.delete(s.member); else S.hidden.add(s.member); paintChart(); }); return h("label", { class: "chip" }, c, dot(s.slot), s.short); }));
    chart.replaceChildren(h("div", { class: "filters" }, h("div", {}, h("label", {}, "Follow"), who), h("div", {}, h("label", {}, "Resolution"), res), h("div", {}, h("label", {}, "Show as table"), tbl)),
      h("p", { class: "small" }, `${S.metric === "agree" ? "Share of split votes where each member voted the same way as" : "Share of split votes where each member voted directly against"} ${D.short}. Dots at the bottom are events.`),
      leg, S.table ? seriesTable(D, live) : g);
  }
  const seriesTable = (D, live) => h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Date"), live.map((s) => h("th", {}, s.short)))),
    h("tbody", {}, [...new Set(live.flatMap((s) => s.points.map((p) => p.d)))].sort().map((d) => h("tr", {}, h("td", {}, d), live.map((s) => { const p = s.points.find((q) => q.d === d); return h("td", { class: "num" }, p && p.v != null ? `${pct(p.v)} (${p.k}/${p.n})` : ""); }))))));

  events.append(meta.events.length ? h("ul", { class: "runs" }, meta.events.map((e) => h("li", {}, h("strong", {}, e.date), " ", e.label, e.detail ? h("div", { class: "small" }, e.detail) : "", e.vote ? [h("div", { class: "small" }, `Vote: ${e.vote.subject} (${e.vote.result})`), roll(e.vote.ballots)] : ""))) : h("p", { class: "small" }, "No events recorded for this board."));
  await paintHeat(); await paintChart();
}

// Add a board (tied to the parent body it belongs to) and give it the board notes that no board owns yet.
function addBoard(api, unassigned, refresh) {
  const name = h("input", { size: 28, placeholder: "e.g. Example School Board", "aria-label": "Board name" }), parent = h("input", { size: 28, placeholder: "parent body, e.g. Example City Schools", "aria-label": "Parent body" });
  const src = h("select", { "aria-label": "Votes to assign" }, h("option", { value: "" }, unassigned.length ? "assign no votes yet" : "no unassigned votes"), unassigned.map((u) => h("option", { value: u.source }, `${u.source} (${u.count})`)));
  const go = h("button", { class: "primary", type: "button" }, "Save board"), msg = h("p", { class: "msg", role: "status" });
  go.addEventListener("click", async () => {
    try {
      const b = await api.post("/api/boards", { name: name.value, parent_name: parent.value });
      const n = src.value ? (await api.post(`/api/boards/${b.id}/claim`, { source: src.value })).assigned : 0;
      msg.className = "msg ok"; msg.textContent = `Saved${n ? `; ${n} notes assigned` : ""}.`; refresh();
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  return h("details", { class: "gap" }, h("summary", {}, "Add or update a board"), h("p", { class: "small" }, "A board is an entity tied to the body it belongs to, so a case can hold several boards and several sources for each. Connectors that name a board file their votes under it; use this to assign votes loaded without one."),
    h("div", { class: "form" }, h("label", {}, "Board "), name, h("label", {}, " Parent "), parent, h("label", {}, " Assign "), src, " ", go, msg));
}
