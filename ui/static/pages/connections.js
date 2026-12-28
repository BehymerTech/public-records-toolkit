// Connections: a weighted connection tracker. Nodes are people and organizations grouped in clusters; lines are connections whose
// thickness and style show how well each is documented. Click a node to see its connections; open its page in one click.
import { h, qs, evLinks, sortHead, commentsPanel } from "/app.js";
import { ask } from "/ask.js";
import { addBtn, addPanel } from "/add.js";
import { ICON } from "/icons.js";

const NS = "http://www.w3.org/2000/svg";
const svg = (tag, attrs = {}, ...kids) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); el.append(...kids); return el; };
const STATUS = { confirmed: { label: "Confirmed", w: 3.6, dash: "", help: "a public record or primary document" }, self_reported: { label: "Self-reported", w: 2.2, dash: "", help: "the subject's own résumé or posts" }, unverified: { label: "Unverified", w: 1.6, dash: "6 5", help: "one secondary source, or only named in the same evidence" }, rumored: { label: "Rumored", w: 1.2, dash: "2 4", help: "hearsay: someone's account of what others say or have seen; no record shows it" } };
const SW = { confirmed: 3, self_reported: 2, unverified: 1, rumored: 0.5 };
const KINDS = { relation: "Relationship in a record", link: "Recorded connection", action: "Request or outreach", evidence: "Named in the same evidence" };
function iconOf(n) {
  const t = (n.map_type || "").toLowerCase(), nm = n.name.toLowerCase();
  if (n.type === "Person") return "person";
  if (n.type === "Address") return "house";
  if (n.type === "Social") return "social";
  if (ICON[t.replace(/ .*/, "")]) return t.replace(/ .*/, "");
  if (t === "social account") return "social";
  if (t === "event listing") return "event";
  if (/school|university|college|academy|district/.test(nm)) return "school";
  if (/church|baptist|ministr/.test(nm)) return "church";
  if (/court|judge/.test(nm)) return "court";
  if (/board|city|county|township|commission|department|agency|state of|office of|police|sheriff/.test(nm)) return "gov";
  if (/club|fraternity|association|alumni|foundation|nonprofit|band|team/.test(nm)) return "group";
  if (/llc|inc\b|corp|company|\bco\b|ltd/.test(nm)) return "doc";
  return "building";
}
const hue = (name) => { let x = 0; for (const c of name) x = (x * 31 + c.charCodeAt(0)) % 360; return x; };
const color = (g) => `hsl(${(hue(g) * 1.7) % 360} 62% 52%)`;

function layout(nodes, edges, W, H) {
  // clusters sit on a ring around the focus; inside, nodes repel, springs pull connected ones together, and label-sized boxes may not overlap
  const count = new Map(); for (const n of nodes) count.set(n.group, (count.get(n.group) || 0) + 1);
  const ring = [...count.keys()].filter((k) => k !== "Subject").sort((a, b) => count.get(b) - count.get(a));
  const order = []; ring.forEach((k, i) => (i % 2 ? order.push(k) : order.unshift(k)));       // big clusters end up apart from each other
  const centers = new Map([["Subject", { x: W / 2, y: H / 2 }]]);
  order.forEach((k, i) => { const a = (i / order.length) * Math.PI * 2 - Math.PI / 2; centers.set(k, { x: W / 2 + Math.cos(a) * W * 0.37, y: H / 2 + Math.sin(a) * H * 0.38 }); });
  let seed = 7; const rnd = () => ((seed = (seed * 1664525 + 1013904223) % 4294967296) / 4294967296);
  for (const n of nodes) { const c = centers.get(n.group) || centers.get("Subject"); n.x = c.x + (rnd() - 0.5) * 160; n.y = c.y + (rnd() - 0.5) * 160; n.vx = n.vy = 0; }
  const idx = new Map(nodes.map((n) => [n.id, n]));
  const BW = 170, BH = 66;                                                                       // room a node and its two label lines need
  for (let it = 0; it < 520; it++) {
    const k = 1 - it / 520;
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j]; const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.1, d = Math.sqrt(d2);
      const f = (9000 / d2) * k; a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
      const cross = a.group !== b.group ? 1 : 0, ox = BW + cross * 70 - Math.abs(dx), oy = BH + cross * 40 - Math.abs(dy);
      if (ox > 0 && oy > 0) { if (ox < oy) { const s = (dx >= 0 ? 1 : -1) * ox * 0.35; a.x += s; b.x -= s; } else { const s = (dy >= 0 ? 1 : -1) * oy * 0.35; a.y += s; b.y -= s; } }
    }
    for (const e of edges) {
      const a = idx.get(e.a), b = idx.get(e.b); if (!a || !b) continue;
      const same = a.group === b.group, dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) + 0.1;
      const f = (d - (same ? 140 : 320)) * (same ? 0.03 : 0.002) * k;
      a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
    }
    for (const n of nodes) {
      const c = centers.get(n.group) || centers.get("Subject"), pull = n.focus ? 0.3 : 0.06;
      n.vx += (c.x - n.x) * pull * k; n.vy += (c.y - n.y) * pull * k;
      n.x += n.vx * 0.5; n.y += n.vy * 0.5; n.vx *= 0.55; n.vy *= 0.55;
      n.x = Math.max(100, Math.min(W - 100, n.x)); n.y = Math.max(70, Math.min(H - 70, n.y));
    }
  }
}

export async function render(root, api, arg = "") {
  root.classList.add("wide");
  // "#connections/<id>,<id>" expands from the records around those people; "#connections/@<id>" opens the tracker with that node selected
  const pre = arg.startsWith("@") ? arg.slice(1) : "";
  const seeds = pre ? [] : arg.split(",").filter((x) => /^[0-9a-f-]{36}$/.test(x));
  const onStatus = new Set(Object.keys(STATUS)), onGroup = new Set(), onKind = new Set(Object.keys(KINDS));
  let data, nodes = [], edges = [], idx = new Map(), sel = /^[0-9a-f-]{36}$/.test(pre) ? pre : null, selEdge = null, minW = 0, minConn = 2, maxConn = 50, found = "";
  const W = 2000;
  const status = h("p", { class: "small", role: "status" }), stage = h("div", { class: "tl-stage cmap" }), side = h("aside", { class: "panel cside", "aria-live": "polite" }), ledger = h("tbody");
  const bar = h("div", { class: "cbar" });
  const find = h("input", { id: "c-find", type: "search", placeholder: "find a node", autocomplete: "off" });
  const add = h("input", { id: "c-add", type: "search", placeholder: "add someone from the records", autocomplete: "off" }), results = h("ul", { class: "pickresults", hidden: true });
  const minRange = h("input", { id: "c-min", type: "range", min: 0, max: 12, step: 0.5, value: 0 });
  const minLabel = h("span", { class: "small" }, "0");
  const maxRange = h("input", { id: "c-max", type: "range", min: 0, max: 100, step: 1, value: 50 });
  const maxLabel = h("span", { class: "small" }, "50");
  const minConnRange = h("input", { id: "c-minconn", type: "range", min: 0, max: 20, step: 1, value: 2 });
  const minConnLabel = h("span", { class: "small" }, "2");
  const cwrap = h("div", { class: "cwrap" }, stage, side);
  const fsBtn = h("button", { type: "button", class: "chip action", id: "c-full" }, "Full screen");   // an action, not an on/off filter chip (those are struck through when off)
  fsBtn.addEventListener("click", () => { if (document.fullscreenElement) document.exitFullscreen(); else cwrap.requestFullscreen?.().catch(() => {}); });
  const onFs = () => { const on = document.fullscreenElement === cwrap; fsBtn.textContent = on ? "Exit full screen" : "Full screen";  fitView(); };
  document.addEventListener("fullscreenchange", onFs);
  const hiddenNote = h("span", { class: "small", role: "status" });
  let timer;
  find.addEventListener("input", () => { found = find.value.trim().toLowerCase(); paint(); const m = nodes.filter((n) => found && n.name.toLowerCase().includes(found)); if (m.length === 1) select(m[0].id); });
  maxRange.addEventListener("input", () => { maxConn = +maxRange.value; maxLabel.textContent = maxConn >= 100 ? "100 (hide none)" : maxConn; });
  maxRange.addEventListener("change", () => { relayout(); });
  minConnRange.addEventListener("input", () => { minConn = +minConnRange.value; minConnLabel.textContent = minConn; });
  minConnRange.addEventListener("change", () => { relayout(); });
  minRange.addEventListener("input", () => { minW = +minRange.value; minLabel.textContent = minW; paint(); });
  add.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const t = add.value.trim(); if (t.length < 2) { results.hidden = true; return; }
      const d = await api.get("/api/entities" + qs({ q: t, limit: 8 }));
      results.replaceChildren(...d.rows.map((r) => { const b = h("a", { href: "#connections/" + [...new Set([...seeds, r.id])].join(",") }, `${r.name} · ${r.type}${r.state_id ? " · " + r.state_id : ""}`); return h("li", {}, b); }), d.rows.length ? "" : h("li", { class: "small" }, "Nobody matches."));
      results.hidden = false;
    }, 250);
  });

  async function load() {
    data = await api.get("/api/graph" + qs({ seeds: seeds.join(","), via: [...Object.keys(KINDS)].join(",") }));
    nodes = data.nodes.map((n) => ({ ...n, group: n.groups[0] || (n.focus ? "Subject" : "Ungrouped"), r: n.focus ? 24 : Math.max(12, Math.min(30, 8 + Math.sqrt(n.weight) * 3.6)) }));
    idx = new Map(nodes.map((n) => [n.id, n]));
    edges = data.edges.map((e, i) => ({ ...e, i }));
    const nbrs = new Map(nodes.map((n) => [n.id, new Set()]));
    for (const e of edges) { nbrs.get(e.a)?.add(e.b); nbrs.get(e.b)?.add(e.a); }
    for (const n of nodes) n.deg = nbrs.get(n.id).size;                                         // how many other nodes it connects to
    const H = Math.max(900, Math.min(2400, 600 + nodes.length * 14));
    if (sel && !idx.has(sel)) { location.replace("#connections/" + sel); return; }          // not in the tracker yet: show what the records tie to it
    for (const g of new Set(nodes.flatMap((n) => [n.group, ...n.groups]))) onGroup.add(g);      // before the layout: visibleNode needs the groups to know what to place
    layout(nodes.filter(visibleNode), edges.filter((e) => visibleNode(idx.get(e.a)) && visibleNode(idx.get(e.b))), W, H);
    draw(H);
  }

  const visibleEdge = (e) => onStatus.has(e.status) && onKind.has(e.kind) && visibleNode(idx.get(e.a)) && visibleNode(idx.get(e.b));
  const visibleNode = (n) => n && onGroup.has(n.group) && (n.focus || n.id === sel || (n.weight >= minW && n.deg >= minConn && (maxConn >= 100 || n.deg <= maxConn)));
  function relayout() {                                           // hubs are hidden or shown: place what remains afresh so it stays readable
    const H = Math.max(900, Math.min(2400, 600 + nodes.length * 14));
    layout(nodes.filter(visibleNode), edges.filter((e) => visibleNode(idx.get(e.a)) && visibleNode(idx.get(e.b))), W, H);
    draw(H);
  }

  let focusOn = () => {}, fitView = () => {};
  const narrow = () => window.matchMedia("(max-width: 700px)").matches;
  let gEdges, gNodes, gHulls, eEl = new Map(), nEl = new Map(), hullEl = new Map();
  function draw(H) {
    stage.replaceChildren();
    if (!nodes.length) { status.textContent = "Nothing recorded yet. Add someone from the records, then record connections from their panel."; side.replaceChildren(); ledger.replaceChildren(); stage.append(h("p", { class: "empty" }, "No connections to show.")); return; }
    const shown = nodes.filter(visibleNode), box = shown.length ? shown : nodes;
    hiddenNote.textContent = nodes.length - shown.length ? `${nodes.length - shown.length} hidden (fewer than ${minConn} or more than ${maxConn} connections, or filtered)` : "";
    const x0 = Math.min(...box.map((n) => n.x)) - 130, x1 = Math.max(...box.map((n) => n.x)) + 130, y0 = Math.min(...box.map((n) => n.y)) - 90, y1 = Math.max(...box.map((n) => n.y)) + 100;
    const full = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
    const g = svg("svg", { viewBox: `${x0} ${y0} ${x1 - x0} ${y1 - y0}`, preserveAspectRatio: "xMidYMid meet", class: "cm", role: "group", "aria-label": "Connection map. Nodes are people and organizations; click one to see its connections." });
    gHulls = svg("g"); gEdges = svg("g"); gNodes = svg("g"); g.append(gHulls, gEdges, gNodes);
    eEl.clear(); nEl.clear(); hullEl.clear();
    for (const k of new Set(nodes.map((n) => n.group))) {
      if (k === "Subject") continue;
      const r = svg("rect", { class: "hull", rx: 18, fill: color(k) }), b = svg("rect", { class: "hullb", rx: 18, stroke: color(k) }), t = svg("text", { class: "hl", fill: color(k) }); t.textContent = k;
      gHulls.append(r, b, t); hullEl.set(k, [r, b, t]);
    }
    for (const e of edges) {
      const l = svg("line", { class: `edge ${e.kind}` }), hit = svg("line", { class: "edgehit", tabindex: 0, role: "button", "aria-label": `${idx.get(e.a).name} to ${idx.get(e.b).name}: ${e.label}` });
      const t = svg("title"); t.textContent = `${idx.get(e.a).name} — ${idx.get(e.b).name}: ${e.label} (${STATUS[e.status].label})`; hit.append(t);
      const pick = () => { selEdge = e; sel = null; paint(); panel(); };
      hit.addEventListener("click", pick); hit.addEventListener("keydown", (k) => { if (k.key === "Enter") pick(); });
      const lab = svg("text", { class: "elabel" }); lab.textContent = e.label.length > 40 ? e.label.slice(0, 39) + "…" : e.label;
      gEdges.append(l, hit, lab); eEl.set(e.i, [l, hit, lab]);
    }
    for (const n of nodes) {
      const grp = svg("g", { class: "node", tabindex: 0, role: "button", "aria-label": `${n.name}, ${n.type}, weight ${n.weight}. Enter selects, Shift+Enter opens its page.` });
      const c = svg("circle", { r: n.r, class: "nc", stroke: n.focus ? "var(--err)" : color(n.group) });
      if (n.focus) c.setAttribute("fill", "var(--err)");
      const ic = svg("g", { class: "ic", "pointer-events": "none", transform: `scale(${(n.r * 1.1) / 24}) translate(-12,-12)`, fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round", stroke: n.focus ? "var(--surface)" : "var(--fg)", "stroke-width": 2 }, svg("path", { d: ICON[iconOf(n)] }));
      const nm = svg("text", { class: "nm", "text-anchor": "middle", y: n.r + 15 }); nm.textContent = n.name.length > 28 ? n.name.slice(0, 27) + "…" : n.name;
      const sb = svg("text", { class: "sb", "text-anchor": "middle", y: n.r + 28 }); sb.textContent = n.sub.length > 46 ? n.sub.slice(0, 45) + "…" : n.sub;
      grp.append(c, ic, nm, sb); gNodes.append(grp); nEl.set(n.id, grp);
      let moved = false;
      grp.addEventListener("pointerdown", (ev) => {
        ev.stopPropagation();                                                                 // a node drag must not also pan the map
        grp.setPointerCapture(ev.pointerId); moved = false;
        const move = (m) => { const { x: nx, y: ny } = toUser(m.clientX, m.clientY); if (Math.abs(nx - n.x) + Math.abs(ny - n.y) > 3) moved = true; n.x = nx; n.y = ny; place(); };
        grp.addEventListener("pointermove", move); grp.addEventListener("pointerup", () => { grp.removeEventListener("pointermove", move); if (!moved) select(n.id); }, { once: true });
      });
      grp.addEventListener("dblclick", () => { location.hash = "#entities/" + n.id; });
      grp.addEventListener("keydown", (k) => { if (k.key === "Enter") { k.preventDefault(); if (k.shiftKey) location.hash = "#entities/" + n.id; else select(n.id); } });
    }
    // Pan and zoom. The view is the SVG viewBox: drag the background to pan, wheel or pinch to zoom, buttons for +, - and fit.
    let vb = { ...full };
    const setVB = (v) => {
      const k = Math.min(Math.max(v.w, full.w / 12), full.w * 3) / v.w;                    // limit zoom out to 3x the content and in to 12x
      vb = { x: v.x + (v.w - v.w * k) / 2, y: v.y + (v.h - v.h * k) / 2, w: v.w * k, h: v.h * k };
      g.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
    };
    const toUser = (cx, cy) => { const pt = g.createSVGPoint(); pt.x = cx; pt.y = cy; const m = g.getScreenCTM(); return m ? pt.matrixTransform(m.inverse()) : { x: 0, y: 0 }; };
    const zoomAt = (cx, cy, f) => { const p = toUser(cx, cy); setVB({ x: p.x - (p.x - vb.x) / f, y: p.y - (p.y - vb.y) / f, w: vb.w / f, h: vb.h / f }); };
    const zoomMid = (f) => { const r = g.getBoundingClientRect(); zoomAt(r.left + r.width / 2, r.top + r.height / 2, f); };
    focusOn = (n) => { const r = g.getBoundingClientRect(), w = Math.min(full.w, 760), hh = w * (r.height / Math.max(1, r.width)); setVB({ x: n.x - w / 2, y: n.y - hh / 2, w, h: hh }); };
    fitView = () => setVB({ ...full });
    g.addEventListener("wheel", (e) => { e.preventDefault(); zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0018))); }, { passive: false });
    const ptrs = new Map();
    g.addEventListener("pointerdown", (e) => { ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY }); });           // capture only once it is a drag, so taps still reach edges
    g.addEventListener("pointermove", (e) => {
      if (!ptrs.has(e.pointerId)) return;
      const cur = ptrs.get(e.pointerId);
      if (!g.hasPointerCapture(e.pointerId)) { if (Math.hypot(e.clientX - cur.sx, e.clientY - cur.sy) < 5 && ptrs.size < 2) return; try { g.setPointerCapture(e.pointerId); } catch { /* a pointer that is already gone */ } g.classList.add("panning"); }
      const before = [...ptrs.values()].map((p) => ({ ...p })); Object.assign(cur, { x: e.clientX, y: e.clientY }); const now = [...ptrs.values()];
      if (now.length === 1) {                                                                // pan: move the view by how far the finger moved, in map units
        const a = toUser(before[0].x, before[0].y), b = toUser(now[0].x, now[0].y);
        setVB({ ...vb, x: vb.x + a.x - b.x, y: vb.y + a.y - b.y });
      } else if (now.length === 2) {                                                         // pinch: zoom by the change in finger distance, around the midpoint
        const d0 = Math.hypot(before[0].x - before[1].x, before[0].y - before[1].y), d1 = Math.hypot(now[0].x - now[1].x, now[0].y - now[1].y);
        if (d0 > 0 && d1 > 0) zoomAt((now[0].x + now[1].x) / 2, (now[0].y + now[1].y) / 2, d1 / d0);
      }
    });
    const up = (e) => { ptrs.delete(e.pointerId); if (!ptrs.size) g.classList.remove("panning"); };
    g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up);
    const ctl = h("div", { class: "mapctl", role: "group", "aria-label": "Map view" },
      ...[["+", "Zoom in", () => zoomMid(1.4)], ["−", "Zoom out", () => zoomMid(1 / 1.4)], ["Fit", "Fit the whole map", fitView]].map(([t, l, f]) => { const b = h("button", { type: "button", "aria-label": l, title: l }, t); b.addEventListener("click", f); return b; }));
    stage.append(g, ctl);
    if (narrow() && sel && idx.get(sel)) focusOn(idx.get(sel));
    place(); paint(); panel();
  }

  function place() {
    for (const e of edges) { const a = idx.get(e.a), b = idx.get(e.b), [l, hit, lab] = eEl.get(e.i); for (const el of [l, hit]) { el.setAttribute("x1", a.x); el.setAttribute("y1", a.y); el.setAttribute("x2", b.x); el.setAttribute("y2", b.y); } lab.setAttribute("x", (a.x + b.x) / 2); lab.setAttribute("y", (a.y + b.y) / 2 - 4); }
    for (const n of nodes) nEl.get(n.id).setAttribute("transform", `translate(${n.x},${n.y})`);
    for (const [k, [r, b, t]] of hullEl) {
      const pts = nodes.filter((n) => n.group === k && visibleNode(n)); if (!pts.length) { for (const el of [r, b, t]) el.setAttribute("display", "none"); continue; }
      const x0 = Math.min(...pts.map((p) => p.x - p.r)) - 60, x1 = Math.max(...pts.map((p) => p.x + p.r)) + 60, y0 = Math.min(...pts.map((p) => p.y - p.r)) - 44, y1 = Math.max(...pts.map((p) => p.y + p.r)) + 52;
      for (const el of [r, b]) { el.setAttribute("x", x0); el.setAttribute("y", y0); el.setAttribute("width", x1 - x0); el.setAttribute("height", y1 - y0); el.removeAttribute("display"); }
      t.setAttribute("x", x0 + 12); t.setAttribute("y", y0 + 22); t.removeAttribute("display");
    }
  }

  function paint() {
    if (!nodes.length) return;
    const nb = new Set(sel ? [sel] : []);
    if (sel) for (const e of edges) if (visibleEdge(e)) { if (e.a === sel) nb.add(e.b); if (e.b === sel) nb.add(e.a); }
    if (selEdge) { nb.add(selEdge.a); nb.add(selEdge.b); }
    for (const n of nodes) {
      const el = nEl.get(n.id), vis = visibleNode(n);
      el.setAttribute("display", vis ? "" : "none");
      el.classList.toggle("dim", (!!(sel || selEdge) && !nb.has(n.id)) || (!!found && !n.name.toLowerCase().includes(found)));
      el.classList.toggle("sel", n.id === sel);
      el.querySelector(".nc").setAttribute("stroke-width", n.id === sel ? 6 : 3);
    }
    const mineCount = sel ? edges.filter((e) => visibleEdge(e) && (e.a === sel || e.b === sel)).length : 0;
    for (const e of edges) {
      const [l, hit, lab] = eEl.get(e.i), vis = visibleEdge(e), mine = sel ? e.a === sel || e.b === sel : selEdge === e, S = STATUS[e.status];
      for (const el of [l, hit, lab]) el.setAttribute("display", vis ? "" : "none");
      l.setAttribute("stroke-width", S.w + (mine ? 1 : 0)); l.setAttribute("stroke-dasharray", S.dash);
      l.setAttribute("stroke-opacity", sel || selEdge ? (mine ? 0.95 : 0.06) : 0.32);
      lab.setAttribute("display", vis && mine && (selEdge || mineCount <= 8) ? "" : "none");       // many labels at once only hide each other; hover a line for its label
    }
    place();
    const ve = edges.filter(visibleEdge);
    status.textContent = `${nodes.filter(visibleNode).length} nodes, ${ve.length} connections${data.truncated ? " (the most strongly connected are shown)" : ""}.${data.tracker ? "" : " Showing everything the records tie to the people you added."}`;
    ledger.replaceChildren(...ve.slice().sort((a, b) => ledgerSort(a, b)).map((e) => {
      const tr = h("tr", { class: selEdge === e ? "selrow" : "" }, h("td", { class: "cell-title" }, h("strong", {}, idx.get(e.a).name), " — ", h("strong", {}, idx.get(e.b).name), h("div", { class: "small" }, e.label)),
        h("td", {}, h("span", { class: "st " + e.status }, STATUS[e.status].label), h("div", { class: "small" }, "weight " + SW[e.status])), h("td", { class: "cell-title small" }, (e.basis || "").slice(0, 400), e.evidence ? h("div", {}, evLinks(e.evidence)) : ""));
      tr.addEventListener("click", () => { selEdge = e; sel = null; paint(); panel(); });
      return tr;
    }));
  }
  const lsort = { sort: "weight", dir: "desc" };
  const ledgerSort = (a, b) => {
    const key = (e) => lsort.sort === "weight" ? SW[e.status] : lsort.sort === "who" ? idx.get(e.a).name.toLowerCase() : (e.label || "").toLowerCase();
    const x = key(a), y = key(b), d = lsort.dir === "desc" ? -1 : 1;
    return (x < y ? -1 : x > y ? 1 : 0) * d || idx.get(a.a).name.localeCompare(idx.get(b.a).name);
  };

  function select(id) {
    sel = id; selEdge = null; paint(); panel();
    if (narrow()) { const n = idx.get(id); if (n) focusOn(n); side.scrollIntoView({ block: "nearest", behavior: "smooth" }); }       // on a phone the panel sits below the map
  }

  function panel() {
    side.replaceChildren();
    const n = idx.get(sel);
    if (n) {
      const mine = edges.filter((e) => visibleEdge(e) && (e.a === n.id || e.b === n.id)).sort((a, b) => b.weight - a.weight);
      const open = h("a", { class: "button primary", href: "#entities/" + n.id }, `Open ${n.name} →`);
      const kv = h("p", { class: "small" }, `${n.type}${n.map_type && n.map_type !== n.type ? " · " + n.map_type : ""} · weight ${n.weight} · ${mine.length} connection${mine.length === 1 ? "" : "s"}`);
      const gin = h("input", { id: "g-in", size: 30, value: n.groups.join(", "), "aria-label": "Groups, separated by commas" }), gsave = h("button", {}, "Save groups"), gmsg = h("span", { class: "small" });
      gsave.addEventListener("click", async () => { try { await api.put(`/api/entities/${n.id}/groups`, { groups: gin.value.split(",").map((x) => x.trim()).filter(Boolean) }); await load(); sel = n.id; paint(); panel(); } catch (e) { gmsg.textContent = e.message; } });
      side.append(h("h2", {}, n.name), kv, n.sub ? h("p", { class: "small" }, n.sub) : "", h("div", {}, open, " ", seeds.includes(n.id) ? "" : h("a", { class: "button", href: "#connections/" + [...new Set([...seeds, n.id])].join(",") }, "Expand from the records")),
        h("ul", { class: "clist" }, mine.map((e) => {
          const o = idx.get(e.a === n.id ? e.b : e.a);
          const go = h("a", { href: "#entities/" + o.id, title: "Open " + o.name, "aria-label": "Open " + o.name }, "↗"), pick = h("button", { class: "link" }, o.name);
          pick.addEventListener("click", () => select(o.id));
          return h("li", {}, h("span", { class: "st " + e.status }, STATUS[e.status].label), " ", pick, " ", go, h("div", { class: "small" }, e.label), e.basis ? h("div", { class: "small basis" }, e.basis.slice(0, 260) + (e.basis.length > 260 ? "…" : "")) : "", e.evidence ? h("div", { class: "small" }, evLinks(e.evidence)) : "");
        })),
        linkForm(n), h("details", {}, h("summary", {}, "Groups"), h("div", {}, gin, " ", gsave, " ", gmsg), h("p", { class: "small" }, "The first group is the node's cluster; others are shown on its page. Known groups: " + data.groups.join(", "))), commentsPanel(api, "entity", n.id));
      return;
    }
    if (selEdge) {
      const e = selEdge, a = idx.get(e.a), b = idx.get(e.b);
      side.append(h("h2", {}, h("a", { href: "#entities/" + a.id }, a.name), " — ", h("a", { href: "#entities/" + b.id }, b.name)), h("p", {}, h("span", { class: "st " + e.status }, STATUS[e.status].label), " · ", KINDS[e.kind], ": ", e.label), h("p", { class: "small" }, STATUS[e.status].help + "."),
        e.basis ? h("p", { class: "basis" }, e.basis) : "", e.evidence ? h("p", { class: "small" }, "Evidence: ", evLinks(e.evidence)) : "", (e.urls || []).length ? h("ul", { class: "small" }, e.urls.map((u) => h("li", {}, h("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, u)))) : "");
      if (e.link_id) {
        const st = h("select", { "aria-label": "Status" }, Object.entries(STATUS).map(([k, v]) => h("option", { value: k, selected: k === e.status }, v.label))), basis = h("textarea", { rows: 3, "aria-label": "Basis" }, e.basis || "");
        const save = h("button", { class: "primary" }, "Save"), del = h("button", { class: "no", type: "button" }, "Delete…"), msg = h("span", { class: "small" });
        save.addEventListener("click", async () => { try { await api.put("/api/links/" + e.link_id, { status: st.value, basis: basis.value }); await load(); } catch (x) { msg.textContent = x.message; } });
        del.addEventListener("click", async () => { if (!await ask("Delete this connection?", { ok: "Delete", tone: "no" })) return; await api.del("/api/links/" + e.link_id); selEdge = null; await load(); });
        side.append(h("details", {}, h("summary", {}, "Edit"), st, basis, h("div", { class: "btnrow" }, save, del, msg)), commentsPanel(api, "link", e.link_id));
      } else side.append(h("p", { class: "small" }, "This line is read from the records, so it can't be edited here."));
      return;
    }
    side.append(h("p", { class: "small" }, "Click a node to see what connects to it and open its page. Double-click a node to go straight to its page. Click a line to see why it is there. Drag to rearrange."));
  }

  function linkForm(n) {
    const others = nodes.filter((o) => o.id !== n.id).sort((a, b) => a.name.localeCompare(b.name));
    const to = h("select", { id: "l-to" }, others.map((o) => h("option", { value: o.id }, o.name)));
    const kind = h("input", { id: "l-kind", size: 28, placeholder: "e.g. Band teacher, hired 2022" }), st = h("select", { id: "l-st" }, Object.entries(STATUS).map(([k, v]) => h("option", { value: k }, `${v.label} (${SW[k]})`)));
    const basis = h("textarea", { id: "l-basis", rows: 3, placeholder: "what supports it" }), urls = h("textarea", { id: "l-urls", rows: 2, placeholder: "source pages, one per line" }), ev = h("input", { id: "l-ev", size: 22, placeholder: "EV-0001; EV-0002" });
    const msg = h("p", { class: "msg", role: "status" }), save = addBtn("Add connection", "primary"); save.disabled = !others.length;
    save.addEventListener("click", async () => { try { await api.post("/api/links", { a: n.id, b: to.value, kind: kind.value, status: st.value, basis: basis.value, urls: urls.value, source_evidence: ev.value }); await load(); sel = n.id; paint(); panel(); } catch (e) { msg.className = "msg err"; msg.textContent = e.message; } });
    return addPanel("Add a connection from here", h("div", { class: "form" }, h("label", { for: "l-to" }, "To"), to, h("label", { for: "l-kind" }, "What it is"), kind, h("label", { for: "l-st" }, "How well documented"), st, h("label", { for: "l-basis" }, "Basis"), basis, h("label", { for: "l-urls" }, "Sources"), urls, h("label", { for: "l-ev" }, "Evidence"), ev), save, msg);
  }

  // controls
  const chip = (set, key, label, swatch, after) => { const b = h("button", { type: "button", class: "chip", "aria-pressed": "true" }, swatch, label); b.addEventListener("click", () => { set.has(key) ? set.delete(key) : set.add(key); b.setAttribute("aria-pressed", String(set.has(key))); paint(); }); return b; };
  root.append(h("h2", {}, "Connections"),
    h("p", { class: "small" }, seeds.length ? h("span", {}, "Showing what the records tie to the people you added. ", h("a", { href: "#connections" }, "Back to the tracker")) : "The tracker: every recorded connection, weighted by how strongly it ties to the subject. Thicker, solid lines are better documented."),
    h("div", { class: "filters nofold" }, h("div", {}, h("label", { for: "c-find" }, "Find"), find), h("div", { class: "pickwrap" }, h("label", { for: "c-add" }, "Add from the records"), add, results), h("div", {}, h("label", { for: "c-min" }, "Hide nodes lighter than ", minLabel), minRange), h("div", {}, h("label", { for: "c-minconn" }, "Hide nodes with fewer than ", minConnLabel, " connections"), minConnRange), h("div", {}, h("label", { for: "c-max" }, "Hide nodes with more than ", maxLabel, " connections"), maxRange, hiddenNote)),
    bar, status, fsBtn, cwrap,
    h("h2", { class: "gap" }, "Connection ledger"), h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "Connection", key: "who" }, { label: "Status", key: "weight" }, { label: "Basis" }], lsort, () => paint()), ledger)));
  bar.append(h("span", { class: "k" }, "Documented"), ...Object.entries(STATUS).map(([k, v]) => chip(onStatus, k, v.label, h("i", { class: "ln " + k })))); 
  await load();
  bar.append(h("span", { class: "k" }, "Group"), ...[...onGroup].sort().map((g) => { const d = h("i", { class: "dot" }); d.style.background = color(g); return chip(onGroup, g, g, d); }));
}
