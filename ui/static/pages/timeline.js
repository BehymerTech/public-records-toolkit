// Timeline builder: pick records (people, businesses, addresses, social accounts), pick which dated facts to plot, read them on a time axis (one lane per record).
import { h, qs, evLinks } from "/app.js";

const NS = "http://www.w3.org/2000/svg";
const svg = (tag, attrs = {}, ...kids) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
};
const SHAPES = ["circle", "square", "diamond", "triangle", "cross", "ring"];   // shape and colour both say which series, so colour is never the only cue
const day = (iso) => Date.parse(iso + "T00:00:00Z") / 86400000;
const TYPES = { "": "Any type", Person: "People", Business: "Businesses", Address: "Addresses", Social: "Social accounts" };
const TYPE1 = { Person: "Person", Business: "Business", Address: "Address", Social: "Social account" };
const LANE = 120, LEFT = 200, RIGHT = 24, TOP = 40, MIN_H = 460, STEPS = [0, -22, 22, -44, 44];   // lane height, and the vertical offsets used to separate marks that would overlap

function mark(shape, x, y, cls) {
  const r = 6;
  if (shape === "square") return svg("rect", { x: x - r + 1, y: y - r + 1, width: 2 * r - 2, height: 2 * r - 2, class: "pt " + cls });
  if (shape === "diamond") return svg("polygon", { points: `${x},${y - r - 1} ${x + r + 1},${y} ${x},${y + r + 1} ${x - r - 1},${y}`, class: "pt " + cls });
  if (shape === "triangle") return svg("polygon", { points: `${x},${y - r} ${x + r + 1},${y + r - 1} ${x - r - 1},${y + r - 1}`, class: "pt " + cls });
  if (shape === "cross") return svg("path", { d: `M${x - r},${y - r} L${x + r},${y + r} M${x + r},${y - r} L${x - r},${y + r}`, class: "pt line " + cls });
  if (shape === "ring") return svg("circle", { cx: x, cy: y, r: r - 1, class: "pt ring " + cls });
  return svg("circle", { cx: x, cy: y, r: r - 1, class: "pt " + cls });
}

export async function render(root, api, arg = "") {
  root.classList.add("wide");
  const people = new Map();                         // id -> name (any type of record; the name is kept from when it only took people)
  const kinds = new Map();                          // id -> entity type
  let allFields = [], chosen = new Set(), data = null, hidden = new Set();
  const status = h("p", { class: "small", role: "status" });
  const chips = h("div", { class: "chips" }), fieldBox = h("div", { class: "fieldchecks" }), legend = h("div", { class: "legend" });
  const stage = h("div", { class: "tl-stage" }), tip = h("div", { class: "tip", hidden: true, role: "tooltip" }), table = h("tbody");
  const pick = h("input", { id: "t-q", type: "search", placeholder: "add a record by name or official ID", autocomplete: "off" });
  const ptype = h("select", { id: "t-type", "aria-label": "Type of record to add" }, Object.entries(TYPES).map(([k, v]) => h("option", { value: k }, v)));
  const addRec = (id, name, type) => { if (people.has(id)) return; people.set(id, name); kinds.set(id, type || ""); changed(true); };
  const results = h("ul", { class: "pickresults", hidden: true });
  const from = h("input", { id: "t-from", type: "date" }), to = h("input", { id: "t-to", type: "date" });
  let timer;

  ptype.addEventListener("change", () => pick.dispatchEvent(new Event("input")));
  pick.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const t = pick.value.trim();
      if (t.length < 2) { results.hidden = true; return; }
      const d = await api.get("/api/entities" + qs({ q: t, type: ptype.value, limit: 8 }));
      results.replaceChildren(...d.rows.map((r) => {
        const b = h("button", { class: "link", type: "button" }, h("span", { class: "typetag" }, TYPE1[r.type] || r.type), ` ${r.name}${r.state_id ? " · " + r.state_id : ""}${r.birth ? " · b. " + r.birth : ""} (${r.fact_count} facts)`);
        b.addEventListener("click", () => { results.hidden = true; pick.value = ""; addRec(r.id, r.name, r.type); });
        return h("li", {}, b);
      }), d.rows.length ? "" : h("li", { class: "small" }, "Nothing matches."));
      results.hidden = false;
    }, 250);
  });
  from.addEventListener("change", draw); to.addEventListener("change", draw);
  // zoom presets count back from the latest plotted event, so a recent cluster can be pulled apart in one click
  const zoom = (years) => () => {
    if (!data?.events.length) return;
    const last = data.events.reduce((m, e) => (e.sort > m ? e.sort : m), "");
    const d = new Date(last + "T00:00:00Z"); d.setUTCFullYear(d.getUTCFullYear() - years);
    from.value = years ? d.toISOString().slice(0, 10) : ""; to.value = ""; draw();
  };
  const presets = h("div", {}, h("label", {}, "Zoom"), h("div", { class: "presets" }, [["All", 0], ["Last 5 years", 5], ["Last 2 years", 2], ["Last year", 1]].map(([t, y]) => { const b = h("button", { type: "button", class: "secondary" }, t); b.addEventListener("click", zoom(y)); return b; })));

  // quick picks: the records with the most dated facts, so an empty timeline is one click from useful
  const quick = h("div", { class: "small quickpicks" });
  api.get("/api/timeline/suggest").then((rows) => {
    if (!rows.length) return;
    const groups = [...new Set(rows.map((r) => r.type))];
    quick.append("Most dated facts: ", ...groups.flatMap((t, gi) => [gi ? " · " : "", h("span", { class: "quickgroup" }, h("span", { class: "typetag" }, TYPES[t] || t), " ", ...rows.filter((r) => r.type === t).flatMap((r, i) => {
      const b = h("button", { class: "link", type: "button", title: `${r.dated} dated facts` }, `${r.name} (${r.dated})`);
      b.addEventListener("click", () => addRec(r.id, r.name, r.type));
      return [i ? ", " : "", b];
    }))]));
  }).catch(() => {});
  root.append(h("h2", {}, "Timeline"),
    h("p", { class: "small" }, "Add people, businesses, addresses or social accounts, choose which dated facts to plot, and hover or click a mark for its source. Untick a row below to take one event off the chart."),
    h("div", { class: "filters nofold" }, h("div", {}, h("label", { for: "t-type" }, "Type"), ptype), h("div", { class: "pickwrap" }, h("label", { for: "t-q" }, "Records"), pick, results), h("div", {}, h("label", { for: "t-from" }, "From"), from), h("div", {}, h("label", { for: "t-to" }, "To"), to), presets),
    quick, chips, h("h2", { class: "gap" }, "Facts to plot"), fieldBox, status, legend, stage, tip,
    h("h2", { class: "gap" }, "Events"),
    h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Show", "Date", "Who", "What", "Detail", "Evidence"].map((c) => h("th", {}, c)))), table)));

  const ids = arg.split(",").filter((x) => /^[0-9a-f-]{36}$/.test(x));
  for (const id of ids) { try { const e = (await api.get("/api/entities/" + id)).entity; people.set(id, e.name); kinds.set(id, e.type); } catch { /* unknown id: skip */ } }
  await changed(true);

  async function changed(reloadFields) {
    location.replace("#timeline/" + [...people.keys()].join(","));
    chips.replaceChildren(...[...people].map(([id, name]) => {
      const x = h("button", { class: "link", type: "button", "aria-label": "Remove " + name }, " ×");
      x.addEventListener("click", () => { people.delete(id); kinds.delete(id); changed(true); });
      return h("span", { class: "chip" }, kinds.get(id) && kinds.get(id) !== "Person" ? h("span", { class: "typetag" }, TYPE1[kinds.get(id)] || kinds.get(id)) : "", h("a", { href: "#entities/" + id }, name), x);
    }));
    if (!people.size) { fieldBox.replaceChildren(); data = null; draw(); return; }
    if (reloadFields) {
      allFields = await api.get("/api/timeline/fields" + qs({ entities: [...people.keys()].join(",") }));
      const keep = new Set([...chosen].filter((f) => allFields.some((a) => a.field === f)));
      // very large fields start unticked, and so do the case-history series (when evidence was collected, when connections were added) unless nothing else is dated
      const real = allFields.filter((f) => !f.case_history);
      chosen = keep.size ? keep : new Set((real.length ? real : allFields).filter((f) => f.count <= 300).map((f) => f.field));
      fieldBox.replaceChildren(...(allFields.length ? allFields.map((f) => {
        const box = h("input", { type: "checkbox", id: "tf-" + f.field, checked: chosen.has(f.field) });
        box.addEventListener("change", () => { if (box.checked) chosen.add(f.field); else chosen.delete(f.field); load(); });
        return h("label", { class: "check" + (f.case_history ? " casehist" : ""), for: "tf-" + f.field, title: f.case_history ? "Dates from the investigation itself, not from the events: when the case learned of it" : "" }, box, `${f.label} (${f.count})`);
      }) : [h("p", { class: "small" }, "These records have nothing dated yet.")]));
    }
    await load();
  }

  async function load() {
    if (!people.size || !chosen.size) { data = { events: [], lanes: [...people].map(([id, name]) => ({ id, name })), undated: 0, truncated: false }; draw(); return; }
    data = await api.get("/api/timeline" + qs({ entities: [...people.keys()].join(","), fields: [...chosen].join(",") }));
    hidden = new Set();
    draw();
  }

  function visible() {
    const lo = from.value, hi = to.value;
    return data.events.map((e, i) => ({ ...e, i })).filter((e) => !hidden.has(e.i) && (!lo || e.sort >= lo) && (!hi || e.sort <= hi));
  }

  function draw() {
    stage.replaceChildren(); legend.replaceChildren(); table.replaceChildren(); tip.hidden = true;
    if (!data) { status.textContent = "Add one or more records to begin."; return; }
    const evs = visible();
    status.textContent = `${evs.length} events plotted${data.undated ? `; ${data.undated} facts had a date that could not be read and are not shown` : ""}${data.truncated ? "; only the first 3,000 are loaded, narrow the facts or records" : ""}.`;
    const series = [...new Set(data.events.map((e) => e.series))];
    legend.replaceChildren(...series.map((s, k) => h("span", { class: "legitem" }, svg("svg", { width: 16, height: 16, viewBox: "0 0 16 16", "aria-hidden": "true" }, mark(SHAPES[k % 6], 8, 8, "s" + (k % 6))), " " + s)));
    const lanes = data.lanes;
    if (evs.length) {
      const d0 = Math.min(...evs.map((e) => day(e.sort))), d1 = Math.max(...evs.map((e) => day(e.sort)));
      const span = Math.max(d1 - d0, 30), pad = span * 0.04;
      const W = 1100, H = Math.max(MIN_H, TOP + lanes.length * LANE + 30);
      const x = (iso) => LEFT + ((day(iso) - (d0 - pad)) / (span + 2 * pad)) * (W - LEFT - RIGHT);
      const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "tl", role: "img", "aria-label": "Timeline of selected events, one row per record" });
      // axis: yearly ticks, or monthly when the range is short
      const y0 = new Date((d0 - pad) * 86400000), y1 = new Date((d1 + pad) * 86400000);
      const monthly = span < 800;
      const tick = new Date(Date.UTC(y0.getUTCFullYear(), monthly ? y0.getUTCMonth() : 0, 1));
      while (tick <= y1) {
        const iso = tick.toISOString().slice(0, 10), px = x(iso);
        if (px >= LEFT) {
          g.append(svg("line", { x1: px, x2: px, y1: TOP - 6, y2: H - 22, class: "grid" }));
          const lab = svg("text", { x: px + 3, y: TOP - 10, class: "axis" }); lab.textContent = monthly ? iso.slice(0, 7) : iso.slice(0, 4);
          g.append(lab);
        }
        if (monthly) tick.setUTCMonth(tick.getUTCMonth() + 1); else tick.setUTCFullYear(tick.getUTCFullYear() + 1);
      }
      lanes.forEach((l, li) => {
        const laneH = (H - TOP - 30) / lanes.length, cy = TOP + li * laneH + laneH / 2;
        g.append(svg("line", { x1: LEFT, x2: W - RIGHT, y1: cy, y2: cy, class: "lane" }));
        const lab = svg("text", { x: 8, y: cy + 4, class: "lanelabel" }); lab.textContent = l.name.length > 28 ? l.name.slice(0, 27) + "…" : l.name;
        g.append(lab);
        if (l.type && l.type !== "Person") { const tt = svg("text", { x: 8, y: cy + 18, class: "lanetype" }); tt.textContent = TYPE1[l.type] || l.type; g.append(tt); }   // a person is the usual case; other types are labeled
        const placed = [];
        for (const e of evs.filter((v) => v.lane === l.id)) {
          const px = x(e.sort);
          const near = placed.filter((p) => Math.abs(p - px) < 16).length;           // stagger marks that would sit on top of each other
          placed.push(px);
          const py = cy + STEPS[near % STEPS.length];
          const k = series.indexOf(e.series) % 6;
          const m = mark(SHAPES[k], px, py, "s" + k);
          const hit = svg("circle", { cx: px, cy: py, r: 12, class: "hit", tabindex: 0, role: "img", "aria-label": `${e.date}: ${e.series}, ${e.label}` });
          const show = (ev) => {
            tip.replaceChildren(h("strong", {}, e.label || e.series), h("div", {}, `${e.date}${e.approx ? " (approximate)" : ""} · ${e.series}`), e.note ? h("div", { class: "small" }, e.note) : "", e.source_evidence ? h("div", { class: "small" }, "Evidence: ", evLinks(e.source_evidence)) : "");
            tip.hidden = false;
            const box = stage.getBoundingClientRect();
            tip.style.left = Math.min(Math.max(8, (ev?.clientX ?? box.left + 40) - box.left + 12), Math.max(8, box.width - 300)) + "px";
            tip.style.top = ((ev?.clientY ?? box.top + 40) - box.top + 14) + "px";
          };
          hit.addEventListener("mouseenter", show); hit.addEventListener("focus", () => show()); hit.addEventListener("mouseleave", () => { tip.hidden = true; }); hit.addEventListener("blur", () => { tip.hidden = true; });
          g.append(m, hit);
        }
      });
      stage.append(g, tip);
    } else stage.append(h("p", { class: "empty" }, "Nothing to plot yet. Tick some facts above."));
    // the same events as a table; unticking a row takes it off the chart
    table.replaceChildren(...data.events.map((e, i) => {
      const box = h("input", { type: "checkbox", checked: !hidden.has(i), "aria-label": `Show ${e.label}` });
      box.addEventListener("change", () => { if (box.checked) hidden.delete(i); else hidden.add(i); draw(); });
      return h("tr", {}, h("td", {}, box), h("td", {}, e.date + (e.approx ? " ~" : "")), h("td", {}, e.lane_name), h("td", {}, e.series), h("td", { class: "cell-title" }, e.label, e.note ? h("div", { class: "small" }, e.note) : ""), h("td", {}, evLinks(e.source_evidence)));
    }));
  }
}
