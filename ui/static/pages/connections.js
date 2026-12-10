// Connections: a graph around chosen people and organizations. Click a node to select it, expand it, or link it to another.
import { h, qs, evLinks, commentsPanel } from "/app.js";

const NS = "http://www.w3.org/2000/svg";
const svg = (tag, attrs = {}, ...kids) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); el.append(...kids); return el; };
const KINDS = { relation: "Relationship in a record", link: "Recorded link", action: "Request or outreach", evidence: "Named in the same evidence" };
const W = 1000, H = 620, CONF = ["unrated", "low", "medium", "high"];

function layout(nodes, edges, pos) {
  for (const n of nodes) if (!pos.has(n.id)) pos.set(n.id, { x: W / 2 + (Math.random() - 0.5) * 300, y: H / 2 + (Math.random() - 0.5) * 300 });
  const idx = new Map(nodes.map((n) => [n.id, pos.get(n.id)]));
  for (let it = 0; it < 260; it++) {
    const cool = 1 - it / 260;
    for (const a of nodes) for (const b of nodes) {
      if (a.id >= b.id) continue;
      const p = idx.get(a.id), q = idx.get(b.id);
      let dx = p.x - q.x, dy = p.y - q.y, d2 = dx * dx + dy * dy + 0.01, d = Math.sqrt(d2);
      const f = (9000 / d2) * cool;
      p.x += (dx / d) * f; p.y += (dy / d) * f; q.x -= (dx / d) * f; q.y -= (dy / d) * f;
    }
    for (const e of edges) {
      const p = idx.get(e.a), q = idx.get(e.b); if (!p || !q) continue;
      const dx = q.x - p.x, dy = q.y - p.y, d = Math.sqrt(dx * dx + dy * dy) + 0.01, f = (d - 110) * 0.02 * cool;
      p.x += (dx / d) * f; p.y += (dy / d) * f; q.x -= (dx / d) * f; q.y -= (dy / d) * f;
    }
    for (const n of nodes) { const p = idx.get(n.id); p.x += (W / 2 - p.x) * 0.004; p.y += (H / 2 - p.y) * 0.004; p.x = Math.max(30, Math.min(W - 30, p.x)); p.y = Math.max(24, Math.min(H - 24, p.y)); }
  }
}

export async function render(root, api, arg = "") {
  let seeds = arg.split(",").filter((x) => /^[0-9a-f-]{36}$/.test(x));
  const via = new Set(Object.keys(KINDS)), pos = new Map();
  let data = { nodes: [], edges: [] }, selected = null, selEdge = null;
  const status = h("p", { class: "small", role: "status" }), stage = h("div", { class: "tl-stage" }), panel = h("div", { class: "panel" });
  const pick = h("input", { id: "g-q", type: "search", placeholder: "add a person or organization by name or ID", autocomplete: "off" }), results = h("ul", { class: "pickresults", hidden: true });
  const kinds = h("div", { class: "fieldchecks" }, Object.entries(KINDS).map(([k, label]) => {
    const box = h("input", { type: "checkbox", id: "gk-" + k, checked: true });
    box.addEventListener("change", () => { if (box.checked) via.add(k); else via.delete(k); load(); });
    return h("label", { class: "check", for: "gk-" + k }, box, label);
  }));
  let timer;
  pick.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const t = pick.value.trim(); if (t.length < 2) { results.hidden = true; return; }
      const d = await api.get("/api/people" + qs({ q: t, limit: 8 }));
      results.replaceChildren(...d.rows.map((r) => { const b = h("button", { class: "link", type: "button" }, `${r.name} · ${r.type}${r.state_id ? " · " + r.state_id : ""}`); b.addEventListener("click", () => { addSeed(r.id); results.hidden = true; pick.value = ""; }); return h("li", {}, b); }), d.rows.length ? "" : h("li", { class: "small" }, "Nobody matches."));
      results.hidden = false;
    }, 250);
  });
  root.append(h("h2", {}, "Connections"),
    h("p", { class: "small" }, "Add people or organizations, then click a node to expand it. Solid lines are recorded relationships; dashed lines are weaker (named in the same evidence). Link two things yourself from the side panel."),
    h("div", { class: "pickwrap" }, h("label", { for: "g-q" }, "Add"), pick, results), kinds, status, stage, panel);

  function addSeed(id) { if (!seeds.includes(id)) seeds = [...seeds, id].slice(-12); selected = id; load(); }
  async function load() {
    location.replace("#connections/" + seeds.join(","));
    if (!seeds.length) { data = { nodes: [], edges: [] }; draw(); return; }
    data = await api.get("/api/graph" + qs({ seeds: seeds.join(","), via: [...via].join(",") }));
    layout(data.nodes, data.edges, pos);
    draw();
  }

  function draw() {
    stage.replaceChildren(); panel.replaceChildren();
    status.textContent = data.nodes.length ? `${data.nodes.length} nodes, ${data.edges.length} connections${data.truncated ? "; only the best-connected are shown, remove a seed or a connection type to narrow" : ""}.` : "Add someone to begin.";
    if (!data.nodes.length) return;
    const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "tl graph", role: "img", "aria-label": "Connections between the selected people and organizations" });
    for (const e of data.edges) {
      const p = pos.get(e.a), q = pos.get(e.b); if (!p || !q) continue;
      const l = svg("line", { x1: p.x, y1: p.y, x2: q.x, y2: q.y, class: `edge ${e.kind}${selEdge === e ? " sel" : ""}` });
      const hit = svg("line", { x1: p.x, y1: p.y, x2: q.x, y2: q.y, class: "edgehit", tabindex: 0, role: "button", "aria-label": `${KINDS[e.kind]}: ${e.label}` });
      const pick = () => { selEdge = e; selected = null; draw(); };
      hit.addEventListener("click", pick); hit.addEventListener("keydown", (k) => { if (k.key === "Enter") pick(); });
      g.append(l, hit);
    }
    for (const n of data.nodes) {
      const p = pos.get(n.id);
      const shape = n.type === "Person" ? svg("circle", { cx: p.x, cy: p.y, r: n.seed ? 11 : 8, class: "node person" }) : svg("rect", { x: p.x - 9, y: p.y - 9, width: 18, height: 18, class: "node org" });
      if (selected === n.id) shape.classList.add("sel");
      const t = svg("text", { x: p.x + 13, y: p.y + 4, class: "nodelabel" }); t.textContent = n.name.length > 26 ? n.name.slice(0, 25) + "…" : n.name;
      const hit = svg("circle", { cx: p.x, cy: p.y, r: 14, class: "hit", tabindex: 0, role: "button", "aria-label": `${n.name}, ${n.type}` });
      const choose = () => { selected = n.id; selEdge = null; draw(); };
      hit.addEventListener("click", choose); hit.addEventListener("keydown", (k) => { if (k.key === "Enter") choose(); });
      hit.addEventListener("pointerdown", (ev) => {
        hit.setPointerCapture(ev.pointerId);
        const move = (m) => { const r = g.getBoundingClientRect(); p.x = ((m.clientX - r.left) / r.width) * W; p.y = ((m.clientY - r.top) / r.height) * H; draw(); };
        hit.addEventListener("pointermove", move); hit.addEventListener("pointerup", () => hit.removeEventListener("pointermove", move), { once: true });
      });
      g.append(shape, t, hit);
    }
    stage.append(g);
    const node = data.nodes.find((n) => n.id === selected);
    if (node) nodePanel(node); else if (selEdge) edgePanel(selEdge);
  }

  function nodePanel(n) {
    const exp = h("button", { class: "primary" }, seeds.includes(n.id) ? "Already a starting point" : "Expand from here");
    exp.disabled = seeds.includes(n.id); exp.addEventListener("click", () => addSeed(n.id));
    const rm = h("button", {}, "Remove from map"); rm.disabled = !seeds.includes(n.id) || seeds.length < 2;
    rm.addEventListener("click", () => { seeds = seeds.filter((s) => s !== n.id); selected = null; load(); });
    const others = data.nodes.filter((o) => o.id !== n.id);
    const to = h("select", { id: "l-to" }, others.map((o) => h("option", { value: o.id }, o.name)));
    const kind = h("input", { id: "l-kind", value: "associated", size: 18 }), conf = h("select", { id: "l-conf" }, CONF.map((c) => h("option", { value: c }, c)));
    const note = h("input", { id: "l-note", size: 40 }), ev = h("input", { id: "l-ev", size: 22, placeholder: "EV-0001" });
    const msg = h("p", { class: "msg", role: "status" }), save = h("button", { class: "primary" }, "Record link"); save.disabled = !others.length;
    save.addEventListener("click", async () => { try { await api.post("/api/links", { a: n.id, b: to.value, kind: kind.value, confidence: conf.value, note: note.value, source_evidence: ev.value }); load(); } catch (e) { msg.className = "msg err"; msg.textContent = e.message; } });
    panel.append(h("h3", {}, h("a", { href: "#people/" + n.id }, n.name), " ", h("span", { class: "badge pending" }, n.type)), h("div", {}, exp, " ", rm),
      h("details", {}, h("summary", {}, "Record a link from this to another node"), h("div", { class: "form" }, h("label", { for: "l-to" }, "To"), to, h("label", { for: "l-kind" }, "Kind"), kind, h("label", { for: "l-conf" }, "Confidence"), conf, h("label", { for: "l-note" }, "Note"), note, h("label", { for: "l-ev" }, "Evidence"), ev), save, msg),
      commentsPanel(api, "entity", n.id));
  }

  function edgePanel(e) {
    const name = (id) => data.nodes.find((n) => n.id === id)?.name ?? "";
    const body = [h("h3", {}, `${name(e.a)} — ${name(e.b)}`), h("p", {}, h("strong", {}, KINDS[e.kind]), `: ${e.label}`, e.confidence ? ` (confidence: ${e.confidence})` : ""), e.note ? h("p", { class: "small" }, e.note) : "", e.evidence ? h("p", { class: "small" }, "Evidence: ", evLinks(e.evidence)) : "",
      e.kind === "evidence" ? h("p", { class: "small" }, "These two only appear in the same evidence item. That is not a relationship until someone confirms it.") : ""];
    if (e.link_id) { const d = h("button", {}, "Delete this link"); d.addEventListener("click", async () => { await api.del("/api/links/" + e.link_id); selEdge = null; load(); }); body.push(d, commentsPanel(api, "link", e.link_id)); }
    panel.append(...body);
  }
  await load();
}
