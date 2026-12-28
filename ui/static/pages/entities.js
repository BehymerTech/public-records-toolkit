// Entities page (route #entities): search people, businesses and addresses; open one for its facts grouped by field, with sources.
import { h, qs, evLinks, pager, sortHead, commentsPanel, tabs, rulesBanner } from "/app.js";
import { captureForm } from "/capture.js";
import { speakButton } from "/speak.js";
import { candidatesBlock } from "/exemptpick.js";
import { icon, typeIcon, platformBadge, platformOf } from "/icons.js";

const FLAGS = { "": "Any", state_id: "Has an official ID", no_id: "Person without an ID", ambiguous: "Ambiguous-name bucket", dupes: "Possible duplicates (same name)" };
const PAGE = 50;
const QUERY_EXAMPLES = [["type:Person and tag:revoked", "people carrying a tag"], ["role:teacher and not tag:legal", "a fact field, with not"], ["tag:(legal or discipline)", "either tag"],
  ['name:"Jane Doe"', "quotes match the whole value"], ["name:Doe*", "* is a wildcard"], ["salary >= 50000", "compare numbers or dates"], ["has:photo", "has:photo, social, alias, tag, or any fact field"], ["source:EV-0123", "cites an evidence item"]];

// A tag as a small badge. Important tags are drawn stronger.
export function tagChip(t, extra) {
  return h("span", { class: `tag c-${t.color || "none"}${t.important ? " important" : ""}`, title: (t.basis || "") + (t.source === "manual" ? " (added by hand)" : "") }, t.label, extra || "");
}

// A person or business to attach an account to: search box with results. Returns {el, get()} where get() is the chosen {id, name} or null.
function ownerPicker(api, fixed) {
  let chosen = fixed || null;
  const label = h("span", {}, chosen ? chosen.name : "nobody yet");
  const q = h("input", { type: "search", size: 26, placeholder: "owner: search a person or business", "aria-label": "Search for the owner", autocomplete: "off" }), hits = h("ul", { class: "runs" });
  let timer;
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!q.value.trim()) { hits.replaceChildren(); return; }
      const d = await api.get("/api/entities" + qs({ q: q.value.trim(), limit: 12 }));
      hits.replaceChildren(...d.rows.filter((r) => r.type === "Person" || r.type === "Business").slice(0, 8).map((r) => {
        const b = h("button", { class: "link", type: "button" }, "choose");
        b.addEventListener("click", () => { chosen = { id: r.id, name: r.name }; label.textContent = r.name; hits.replaceChildren(); q.value = ""; });
        return h("li", {}, `${r.name} (${r.type}) `, b);
      }));
    }, 250);
  });
  return { el: fixed ? h("span", {}, label) : h("div", {}, h("div", { class: "small" }, "Owner: ", label), q, hits), get: () => chosen };
}

// Manage the tag list: see every tag with how many entities carry it, add one, rename it (label, description, colour, "important"), or delete it.
// Tags that come from config/tags.yaml are rules: their name, description, colour and importance can be changed here (what they match stays in that file).
function manageTags(api, done) {
  const COLORS = ["", "accent", "good", "warn", "bad", "info"], box = h("div"), msg = h("p", { class: "msg", role: "status" });
  const fail = (e) => { msg.className = "msg err"; msg.textContent = e.message; };
  const colorSel = (v) => h("select", { "aria-label": "Colour" }, COLORS.map((c) => h("option", { value: c, selected: c === v }, c || "no colour")));
  const slug = (t) => String(t).toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  async function load() {
    const { tags } = await api.get("/api/tags");
    const nl = h("input", { id: "tg-label", size: 22, placeholder: "e.g. Needs review", "aria-label": "New tag name" }), nd = h("input", { size: 34, placeholder: "what it means (optional)", "aria-label": "Description" });
    const nc = colorSel(""), ni = h("input", { type: "checkbox", "aria-label": "Important" }), add = h("button", { class: "primary", type: "button" }, "Add tag");
    add.addEventListener("click", async () => {
      try { await api.post("/api/tags", { id: slug(nl.value), label: nl.value.trim(), description: nd.value, color: nc.value, important: ni.checked }); msg.className = "msg"; msg.textContent = `Added ${nl.value.trim()}.`; await load(); done && done(); }
      catch (e) { fail(e); }
    });
    const rows = tags.map((t) => {
      const mine = true, rule = t.source === "config", name = h("input", { size: 22, value: t.label, disabled: !mine, "aria-label": `Name of ${t.label}` }), desc = h("input", { size: 34, value: t.description || "", disabled: !mine, "aria-label": `Description of ${t.label}` });
      const col = colorSel(t.color || ""), imp = h("input", { type: "checkbox", checked: t.important, "aria-label": `${t.label} is important` });
      col.disabled = imp.disabled = !mine;
      const save = h("button", { class: "secondary", type: "button" }, "Save"), del = h("button", { class: "link", type: "button" }, "Delete"), reset = h("button", { class: "link", type: "button", title: "Go back to the name and colour in config/tags.yaml" }, "reset");
      reset.addEventListener("click", async () => { try { await api.put("/api/tags/" + t.id, { reset: true }); msg.className = "msg"; msg.textContent = `${t.label} is back to what config/tags.yaml says.`; await load(); done && done(); } catch (e) { fail(e); } });
      save.addEventListener("click", async () => { try { await api.put("/api/tags/" + t.id, { label: name.value.trim() || t.id, description: desc.value, color: col.value, important: imp.checked }); msg.className = "msg"; msg.textContent = `Saved ${name.value}.`; await load(); done && done(); } catch (e) { fail(e); } });
      del.addEventListener("click", async () => {
        if (!confirm(`Delete the tag "${t.label}"? It is removed from ${t.count} ${t.count === 1 ? "entity" : "entities"}.`)) return;
        try { await api.del("/api/tags/" + t.id); msg.className = "msg"; msg.textContent = `Deleted ${t.label}.`; await load(); done && done(); } catch (e) { fail(e); }
      });
      return h("tr", {}, h("td", {}, name, h("div", { class: "small" }, t.id + (rule ? " · rule in config/tags.yaml (what it matches is set there)" + (t.edited ? " · edited here" : "") : ""))), h("td", {}, desc), h("td", {}, col), h("td", {}, imp), h("td", { class: "num" }, String(t.count)), h("td", {}, save, " ", rule ? (t.edited ? reset : "") : del));
    });
    box.replaceChildren(
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Name", "Description", "Colour", "Important", "Entities", ""].map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, rows))),
      h("h3", { class: "gap" }, "Add a tag"), h("div", { class: "form" }, h("label", { for: "tg-label" }, "Name"), nl, " ", nd, " ", nc, " ", h("label", {}, ni, " important"), " ", add));
  }
  load().catch(fail);
  return h("div", {}, box, msg);
}

// Add an entity of any type, with the fields that type needs (a * marks what is required). A match that already exists is shown, not duplicated.
function addEntityForm(api, done) {
  const SPEC = {
    Person: [["first", "First name", 1], ["middle", "Middle name"], ["last", "Last name", 1], ["state_id", "State ID"], ["birth_year", "Birth year"], ["description", "Description"]],
    Business: [["name", "Business name", 1], ["entity_no", "Entity number"], ["ein", "EIN"], ["description", "Description"]],
    Address: [["street", "Street", 1], ["city", "City", 1], ["state", "State (2 letters)", 1], ["zip", "ZIP", 1], ["description", "Description"]],
  };
  const type = h("select", { id: "ae-type", "aria-label": "Type" }, ["Person", "Business", "Address", "Social"].map((t) => h("option", { value: t }, t)));
  const body = h("div", { class: "form" }), msg = h("p", { class: "msg", role: "status" });
  let inputs = {}, social = null;
  const draw = () => {
    msg.textContent = ""; msg.className = "msg";
    if (type.value === "Social") { body.replaceChildren(socialForm(api, null, (r) => { msg.textContent = r.created ? `Added ${r.name}.` : `${r.name} was already recorded.`; done && done(r); })); return; }
    inputs = {};
    const go = h("button", { class: "primary", type: "button" }, "Add entity");
    const rows = SPEC[type.value].map(([k, label, req]) => {
      const i = h("input", { id: "ae-" + k, size: k === "description" ? 40 : 22, "aria-required": req ? "true" : null, autocomplete: "off" }); inputs[k] = i;
      return [h("label", { for: "ae-" + k }, label + (req ? " *" : "")), i];
    });
    const save = async (force) => {
      msg.className = "msg"; msg.replaceChildren();
      try {
        const fields = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value]));
        const r = await api.post("/api/entities", { type: type.value, fields, force });
        msg.textContent = `Added ${r.name}. `; msg.append(h("a", { href: "#entities/" + r.id }, "Open it"));
        Object.values(inputs).forEach((i) => { i.value = ""; }); done && done(r);
      } catch (e) {
        msg.className = "msg err"; msg.textContent = e.message;
        const ex = e.data && e.data.existing;
        if (ex && ex.length) {
          msg.textContent = `Already recorded (${e.data.reason}): `;
          ex.forEach((x) => msg.append(h("a", { href: "#entities/" + x.id }, x.name), " "));
          if (type.value === "Person") { const again = h("button", { class: "link", type: "button" }, "Add as a separate person anyway"); again.addEventListener("click", () => save(true)); msg.append(again); }
        }
      }
    };
    go.addEventListener("click", () => save(false));
    body.replaceChildren(...rows.flat(), go);
  };
  type.addEventListener("change", draw); draw();
  return h("div", {}, h("label", { for: "ae-type" }, "Type"), type, body, msg);
}

// Add a social handle (or open an existing one), optionally tied to an owner. `owner` fixes the owner (used on a person or business page).
function socialForm(api, owner, done) {
  const platform = h("select", { id: "so-platform", "aria-label": "Platform" }), handle = h("input", { id: "so-handle", size: 28, placeholder: "@handle or a profile address", autocomplete: "off" });
  const status = h("select", { id: "so-status", "aria-label": "How well is the owner known" }, [["unverified", "unverified (a lead)"], ["self_reported", "self-reported"], ["confirmed", "confirmed (a record shows it)"]].map(([v, t]) => h("option", { value: v }, t)));
  const basis = h("input", { id: "so-basis", size: 40, placeholder: "what shows it (optional)", autocomplete: "off" });
  const pick = ownerPicker(api, owner), msg = h("p", { class: "msg", role: "status" }), go = h("button", { class: "primary", type: "button" }, "Save handle");
  api.get("/api/social/platforms").then((d) => platform.replaceChildren(h("option", { value: "" }, "(from the address)"), ...d.platforms.map((p) => h("option", { value: p }, p))));
  go.addEventListener("click", async () => {
    msg.className = "msg"; msg.textContent = "";
    try {
      const o = pick.get();
      const r = await api.post("/api/social", { platform: platform.value, handle: handle.value, owner_ids: o ? [o.id] : [], status: status.value, basis: basis.value });
      msg.className = "msg ok"; msg.append(`${r.created ? "Added" : "Already recorded:"} `, h("a", { href: "#entities/" + r.id }, r.name), o ? ` (owner: ${o.name})` : "");
      handle.value = ""; if (done) done(r);
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  return h("div", { class: "form" }, h("label", { for: "so-platform" }, "Platform"), platform, h("label", { for: "so-handle" }, "Handle"), handle, pick.el,
    h("label", { for: "so-status" }, "Owner is"), status, h("label", { for: "so-basis" }, "Basis"), basis, go, msg);
}

export async function render(root, api, arg = "") {
  const one = arg.match(/^([0-9a-f-]{36})(?:\/(connections|lookups|edit))?$/);
  if (one) return detail(root, api, one[1], false, one[2] || "");
  if (arg === "duplicates") return (await import("/pages/duplicates.js")).render(root, api);
  const f = { q: "", type: "", flag: FLAGS[arg] !== undefined ? arg : "", offset: 0, sort: "", dir: "" };
  const picked = new Map();                                  // id -> name, kept while paging and filtering
  let pickedType = "";                                       // people join people, addresses join addresses
  const summary = h("p", { class: "small", role: "status" }), body = h("tbody"), pg = h("div", { class: "pager" });
  const bar = h("div", { class: "selbar", hidden: true }), panel = h("div", { class: "mergepanel", hidden: true });
  let timer;
  const type = h("select", { id: "p-type", "aria-label": "Type" }, [["", "Any"], ["Person", "Person"], ["Business", "Business"], ["Address", "Address"], ["Social", "Social"]].map(([v, t]) => h("option", { value: v, selected: v === f.type }, t)));
  const flag = h("select", { id: "p-flag", "aria-label": "Filter" }, Object.entries(FLAGS).map(([v, t]) => h("option", { value: v, selected: v === f.flag }, t)));
  const search = h("input", { id: "p-q", type: "search", size: 46, placeholder: 'name, or a query: type:Person and tag:revoked', autocomplete: "off", spellcheck: false });
  const qmsg = h("p", { class: "msg err", role: "status", hidden: true });
  const chosen = new Set(); f.tags = ""; f.tag_mode = "all";
  const tagBar = h("div", { class: "tagbar", role: "group", "aria-label": "Filter by tags" });
  const modeSel = h("select", { "aria-label": "Match all or any selected tags" }, [["all", "all selected"], ["any", "any selected"]].map(([v, t]) => h("option", { value: v }, t)));
  modeSel.addEventListener("change", () => { f.tag_mode = modeSel.value; go(); });
  const help = h("details", { class: "gap" }, h("summary", {}, "Query help"), h("p", { class: "small" }, "Type words to search names, aliases and official IDs, or build a query. Terms side by side mean and; use or, not (or a leading -), and parentheses. Click an example to try it."),
    h("ul", { class: "runs" }, QUERY_EXAMPLES.map(([q, t]) => { const b = h("button", { class: "link", type: "button" }, q); b.addEventListener("click", () => { search.value = q; f.q = q; go(); }); return h("li", {}, b, h("span", { class: "small" }, "  " + t)); })));
  api.get("/api/tags").then(({ tags }) => {
    if (!tags.length) { tagBar.hidden = true; return; }
    const apply = h("button", { class: "link", type: "button", title: "Recompute rule-based tags from config/tags.yaml" }, "refresh tags");
    apply.addEventListener("click", async () => { apply.textContent = "working…"; try { await api.post("/api/tags/apply", {}); } catch (e) { qmsg.textContent = e.message; qmsg.hidden = false; } apply.textContent = "refresh tags"; load(); });
    tagBar.replaceChildren(h("span", { class: "small" }, "Tags: "), ...tags.map((t) => {
      const b = h("button", { type: "button", class: `tag c-${t.color || "none"}${t.important ? " important" : ""}`, "aria-pressed": "false", title: t.description || "" }, t.label, h("span", { class: "n" }, " " + t.count));
      b.addEventListener("click", () => { if (chosen.has(t.id)) chosen.delete(t.id); else chosen.add(t.id); b.setAttribute("aria-pressed", String(chosen.has(t.id))); f.tags = [...chosen].join(","); go(); });
      return b;
    }), " ", modeSel, " ", apply);
  });
  const go = () => { f.offset = 0; load(); };
  // clicking a type in the table scopes the list to that type, the same as choosing it in the Type box
  const typeLink = (t) => { const b = h("button", { class: "link", type: "button", title: `Show only ${t} entities` }, t); b.addEventListener("click", () => { type.value = f.type = t; go(); window.scrollTo({ top: 0 }); }); return b; };
  type.addEventListener("change", () => { f.type = type.value; go(); });
  flag.addEventListener("change", () => { f.flag = flag.value; go(); });
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = search.value.trim(); go(); }, 250); });
  const hist = h("div");
  root.append(h("h2", {}, "Entities"), h("p", { class: "small" }, h("a", { href: "#entities/duplicates" }, "Manage possible duplicates →")), summary,
    h("details", { class: "gap" }, h("summary", {}, "Add Entity"), h("p", { class: "small" }, "Choose a type and fill in what it needs (* is required). Something already recorded is shown instead of added twice. A social handle is an entity of type Social: tie it to the person or business that runs it and say how well that is known."), addEntityForm(api, () => load())),
    h("details", { class: "gap" }, h("summary", {}, "Manage tags"), h("p", { class: "small" }, "Add, rename or delete the tags you can put on entities. To put a tag on one entity, open it and use its tag box. Tags that come from rules in config/tags.yaml can be renamed and recoloured here; what they match is set in that file."), manageTags(api, () => load())),
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "p-type" }, "Type"), type), h("div", {}, h("label", { for: "p-flag" }, "Show"), flag), h("div", {}, h("label", { for: "p-q" }, "Search or query"), search)), qmsg, tagBar, help,
    bar, panel,
    h("div", { class: "tablewrap" }, h("table", {}, sortHead([{ label: "" }, { label: "Name", key: "name" }, { label: "Type", key: "type" }, { label: "Official ID", key: "state_id" }, { label: "Born", key: "birth" }, { label: "Tags" }, { label: "Facts", key: "facts" }, { label: "Sources", key: "sources" }, { label: "Updated", key: "updated" }], f, load), body)), pg, hist);

  function paintBar() {
    bar.hidden = picked.size === 0;
    const merge = h("button", { class: "primary", disabled: picked.size < 2 }, picked.size < 2 ? "Select at least two entities to join" : `Join ${picked.size} selected…`);
    merge.addEventListener("click", () => openMerge());
    const clear = h("button", { class: "secondary" }, "Clear selection");
    clear.addEventListener("click", () => { picked.clear(); pickedType = ""; panel.hidden = true; paintBar(); load(); });
    bar.replaceChildren(h("strong", {}, `${picked.size} selected`), " ", merge, " ", clear);
  }

  async function openMerge() {
    const ids = [...picked.keys()];
    let chk;
    try { chk = await api.post("/api/entities/merge-check", { ids }); } catch (e) { panel.replaceChildren(h("p", { class: "msg err" }, e.message)); panel.hidden = false; return; }
    const blocked = chk.conflicts.length > 0;
    const keep = chk.people.reduce((a, b) => (b.facts > a.facts ? b : a)).id;
    const radios = chk.people.map((p) => h("tr", {},
      h("td", {}, h("input", { type: "radio", name: "keep", value: p.id, checked: p.id === keep, "aria-label": "Keep " + p.name })),
      h("td", {}, h("a", { href: "#entities/" + p.id, target: "_blank" }, p.name), p.raw_name && p.raw_name !== p.name ? h("div", { class: "small" }, "written: " + p.raw_name) : ""),
      h("td", {}, p.state_ids.join(", ") || h("span", { class: "guess" }, "none")), h("td", {}, [...p.birth_dates, ...p.birth_years].join(", ") || h("span", { class: "guess" }, "none")),
      h("td", { class: "num" }, p.facts), h("td", { class: "num" }, p.actions), h("td", { class: "num" }, p.board_notes), h("td", {}, p.bucket ? h("span", { class: "badge new" }, "bucket") : "")));
    const msg = h("p", { class: "msg", role: "status" });
    const go = h("button", { class: "primary", disabled: blocked }, "Join into the selected entity");
    go.addEventListener("click", async () => {
      const k = panel.querySelector("input[name=keep]:checked").value;
      go.disabled = true;
      try {
        const r = await api.post("/api/entities/merge", { ids, keep: k });
        picked.clear(); pickedType = ""; panel.hidden = true; paintBar();
        summary.textContent = `Joined ${r.merged} into one entity (${r.facts_moved} facts moved). You can undo it under Merge history.`;
        await load(); await history();
      } catch (e) { msg.className = "msg err"; msg.textContent = e.message; go.disabled = false; }
    });
    const cancel = h("button", { class: "secondary" }, "Cancel");
    cancel.addEventListener("click", () => { panel.hidden = true; });
    panel.replaceChildren(h("h2", {}, "Join entities"),
      h("p", { class: "small" }, "Pick which one to keep. Everything the others have (facts, relationships, actions, board notes) moves to it, and any of their names that do not exactly match the kept name are saved as aliases of it (so loading the old spelling again lands on the kept person). This can be undone."),
      chk.conflicts.map((c) => h("p", { class: "msg err" }, "Cannot join: " + c)),
      chk.warnings.map((w) => h("p", { class: "msg warnflag" }, w)),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Keep", "Name", "Official ID", "Born", "Facts", "Actions", "Board notes", ""].map((c) => h("th", {}, c)))), h("tbody", {}, radios))),
      h("div", { class: "gap" }, go, " ", cancel), msg);
    panel.hidden = false; panel.scrollIntoView({ block: "nearest" });
  }

  async function history() {
    const rows = await api.get("/api/merges");
    if (!rows.length) { hist.replaceChildren(); return; }
    const det = h("details", {}, h("summary", {}, `Merge history (${rows.length})`),
      h("ul", { class: "runs" }, rows.map((m) => {
        const li = h("li", {}, `${m.merged_at.replace("T", " ")}: ${m.lost_name} joined into `, h("a", { href: "#entities/" + m.kept_id }, m.kept_name || "(person)"), ` (${m.how}) `);
        if (m.undone_at) li.append(h("span", { class: "guess" }, "undone"));
        else {
          const u = h("button", { class: "link" }, "undo");
          u.addEventListener("click", async () => {
            try { await api.post(`/api/merges/${m.id}/undo`, {}); await load(); await history(); } catch (e) { u.textContent = "cannot undo: " + e.message; }
          });
          li.append(u);
        }
        return li;
      })));
    hist.replaceChildren(det);
  }

  async function load() {
    let d;
    try { d = await api.get("/api/entities" + qs({ ...f, limit: PAGE })); qmsg.hidden = true; }
    catch (e) { qmsg.textContent = e.message; qmsg.hidden = false; return; }
    if (!d.datastore) { body.replaceChildren(h("tr", {}, h("td", { colspan: 9, class: "empty" }, "No datastore in this case yet."))); return; }
    summary.textContent = `${d.total.toLocaleString()} match.`;
    body.replaceChildren(...(d.rows.length ? d.rows.map((r) => {
      const box = h("input", { type: "checkbox", class: "pick", "aria-label": "Select " + r.name, checked: picked.has(r.id), disabled: !(r.type === "Person" || r.type === "Business" || r.type === "Address") || (pickedType !== "" && pickedType !== r.type), title: r.type === "Person" || r.type === "Business" || r.type === "Address" ? "" : "Only people, businesses or addresses (the same kind) can be joined" });
      box.addEventListener("change", () => { if (box.checked) { picked.set(r.id, r.name); pickedType = r.type; } else picked.delete(r.id); if (!picked.size) pickedType = ""; panel.hidden = true; paintBar(); load(); });
      return h("tr", {}, h("td", {}, box),
        h("td", {}, r.photo ? h("img", { class: "thumb", src: "/api/photos/" + r.photo, alt: "", loading: "lazy" }) : h("span", { class: "thumb ph", title: r.type }, typeIcon(r.type, 16, r.name)), h("a", { href: "#entities/" + r.id, title: r.raw_name && r.raw_name !== r.name ? "written as: " + r.raw_name : "" }, r.name),
          r.ambiguous ? h("span", { class: "badge new", title: "Same-name entities are not merged by guess" }, "ambiguous") : "",
          r.same_name > 1 ? h("span", { class: "badge pending", title: "Another entity has the same name" }, r.same_name + " same name") : ""),
        h("td", {}, typeLink(r.type)), h("td", {}, r.state_id || (r.type === "Person" ? h("span", { class: "guess" }, "name only") : "")), h("td", {}, r.birth || ""),
        h("td", {}, (r.tags || []).map((t) => tagChip(t))), h("td", { class: "num" }, r.fact_count), h("td", {}, evLinks(r.source_evidence)), h("td", {}, r.updated || ""));
    }) : [h("tr", {}, h("td", { colspan: 9, class: "empty" }, "Nobody matches."))]));
    pager(pg, f, d.total, PAGE, load);
  }
  paintBar();
  await load();
  await history();
}

// One record, in tabs: Facts (default); Connections and findings; Lookups (capture, parcels, tax-exempt status, the address workflow); Edit.
// #entities/<id>/<tab>; the name, links and tags stay above the tabs, the comments below them.
async function detail(root, api, id, all = false, tab = "") {
  const d = await api.get(`/api/entities/${id}` + (all ? "?limit=5000" : ""));
  const e = d.entity;
  const again = () => detail(root, api, id, all, tab);
  const main = (d.photos || [])[0];
  const hasLookups = ["Person", "Business", "Social", "Address"].includes(e.type);
  const nConn = (d.incoming || []).length + (d.connections || []).length + (d.findings || []).length + (d.claims || []).length + (d.actions || []).length;
  if (tab === "lookups" && !hasLookups) tab = "";
  root.replaceChildren(h("a", { class: "back", href: "#entities" }, "← Entities"), h("h2", {}, main ? h("img", { class: "avatar", src: "/api/photos/" + main.id, alt: "Photo of " + e.name, loading: "lazy" }) : h("span", { class: "avatar ph", title: e.type }, typeIcon(e.type, 30, e.name)), e.name, " ", h("span", { class: "badge pending" }, e.type)),
    rulesBanner(api, "entity", id),
    h("p", { class: "small" }, h("a", { href: "#timeline/" + id }, "Plot on timeline"), " · ", h("a", { href: "#connections/@" + id }, "Show connections"), " · ", h("a", { href: "#share/" + id }, "Share")),
    descriptionBlock(api, e, d.narrative_task),
    tagsBlock(api, e, d.tags || [], again),
    tabs("#entities/" + id, [["", "Facts"], ["connections", `Connections and findings${nConn ? ` (${nConn})` : ""}`], ...(hasLookups ? [["lookups", "Lookups"]] : []), ["edit", "Edit"]], tab, "Record sections"));
  if (tab === "connections") {
    const list = (title, rows, link) => rows.length ? h("div", { class: "fieldblock" }, h("h2", {}, title), h("ul", { class: "runs" }, rows.map(link))) : "";
    root.append(
      findingsBlock(d.findings || [], d.claims || []),
      connectionsBlock(d.connections || [], id),
      list("Referenced by", d.incoming, (r) => h("li", {}, `${r.field}: `, h("a", { href: "#entities/" + r.id }, r.name), ` (${r.type})`)),
      e.type === "Social" ? ownersBlock(api, id, d.owners || [], again) : "",
      e.type === "Person" || e.type === "Business" ? accountsBlock(api, e, d.accounts || [], again) : "",
      list("Actions", d.actions, (r) => h("li", {}, h("a", { href: "#triage/" + r.id }, r.ref), `: ${r.title} `, h("span", { class: "badge " + r.status }, r.status))),
      list("Board notes", d.board_notes, (r) => h("li", {}, `${r.meeting_date} ${r.kind}: ${r.title}`)),
      boardBlock(d.board_activity || []),
      evidenceBlock(d.evidence_cited || []));
    if (!nConn && !(d.evidence_cited || []).length && !(d.board_activity || []).length) root.append(h("p", { class: "small" }, "Nothing connects to this record yet."));
  } else if (tab === "lookups") {
    root.append(
      e.type === "Address" ? addressFlowBlock(api, e) : "",
      e.type === "Business" ? exemptBlock(api, e) : "",
      e.type === "Person" || e.type === "Business" || e.type === "Social" ? captureBlock(api, e) : "",
      e.type === "Person" || e.type === "Business" ? parcelsBlock(api, e) : "");
  } else if (tab === "edit") {
    root.append(editPanel(api, e, again), aliasBlock(api, e, d.aliases, again), photosBlock(api, e, d.photos || [], again), historyBlock(api, id));
  } else {
    root.append(h("dl", { class: "kv" }, h("dt", {}, "Sources"), h("dd", {}, evLinks(e.source_evidence)), h("dt", {}, "Last updated"), h("dd", {}, e.updated || "")), sameAddressBlock(d.same_address || []));
    const byRecord = h("button", { class: "secondary", type: "button" }, sessionStorage.getItem("prt-fact-view") === "record" ? "Show facts by field" : "Show facts by record");
    byRecord.addEventListener("click", () => { sessionStorage.setItem("prt-fact-view", sessionStorage.getItem("prt-fact-view") === "record" ? "field" : "record"); again(); });
    root.append(h("p", {}, byRecord, " ", h("span", { class: "small" }, "By record groups the facts that came from one record (a court case, a finding, a filing) together.")));
    if (sessionStorage.getItem("prt-fact-view") === "record") { root.append(recordCards(d.facts, e, api, again)); }
    else for (const [field, g] of Object.entries(d.facts)) {
      const block = h("div", { class: "fieldblock" }, h("h2", {}, `${field} (${g.count})`),
        h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Value", "Note", "Date", "Evidence", "Tier", "Matched by", ""].map((c) => h("th", {}, c)))),
          h("tbody", {}, (SPAN_FIELDS.has(field) ? spanOrder(groupFacts(g.rows)) : groupFacts(g.rows)).flatMap((grp) => factRows(grp, field, api, e, again))))));
      if (g.shown < g.count) {
        const more = h("button", { class: "secondary" }, `Show all ${g.count}`);
        more.addEventListener("click", async () => { root.replaceChildren(); await detail(root, api, id, true, tab); });
        block.append(more);
      }
      root.append(block);
    }
    root.append(addFactForm(api, e, again));
  }
  root.append(commentsPanel(api, "entity", id));
}

// The description, with the AI narrative (if any) shown apart: the AI icon and the date it was written. "Generate narrative" queues the record for the AI pass
// (task NAR-...), which writes how the record ties into the case; the narrative replaces an earlier one, and rejecting it in Triage takes it out again.
const NARR = /\n*\[AI narrative (\d{4}-\d{2}-\d{2})\]\n([\s\S]*)$/;
function narrState(t) {
  if (!t) return "";
  if (t.ai_state === "queued") return "queued for the AI pass";
  if (t.ai_state === "working") return "being written now";
  if (t.review_state === "needed") return "written; review it in Triage";
  return "";
}
function descriptionBlock(api, e, task) {
  const m = NARR.exec(e.description || "");
  const human = (m ? (e.description || "").slice(0, m.index) : e.description || "").trim();
  const status = h("span", { class: "small", role: "status" });
  const show = (t) => { const s = narrState(t); status.replaceChildren(...(t && s ? [" ", h("a", { href: "#triage/ref:" + t.ref }, t.ref), ": " + s] : [])); go.disabled = !!t && ["queued", "working"].includes(t.ai_state); };
  const go = h("button", { type: "button", class: "link narrbtn", title: "Send this record to the AI pass. It writes a narrative of the record's ties to the case into this description, marked as AI-written; you review it in Triage (rejecting it takes it out). The pass runs every 30 minutes." },
    icon("robot"), m ? " Regenerate narrative" : " Generate narrative");
  go.addEventListener("click", async () => {
    go.disabled = true;
    try { const r = await api.post(`/api/entities/${e.id}/narrative`, {}); show({ id: r.id, ref: r.ref, ai_state: "queued", review_state: "" }); }
    catch (x) { go.disabled = false; status.replaceChildren(" " + (x.message || String(x))); }
  });
  show(task);
  return h("div", { class: "descblock" },
    human ? h("p", { class: "small" }, human, human.length > 120 ? [" ", speakButton(() => human, `${e.name}: description`, "Read the description aloud")] : "") : "",
    m ? h("div", { class: "narrative small" }, h("div", { class: "narrhead" }, icon("robot"), ` AI narrative · ${m[1]} `, speakButton(() => m[2], `${e.name}: AI narrative`, "Read the narrative aloud")), ...m[2].trim().split(/\n{2,}/).map((p) => h("p", {}, p))) : "",
    h("p", { class: "small" }, go, status));
}

// Edit this entity: name, description, type; accounts edit platform and handle; delete (blocked while anything depends on it).
function editPanel(api, e, refresh) {
  const msg = h("p", { class: "msg", role: "status" }), say = (t, ok) => { msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = t; };
  const desc = h("textarea", { rows: 3, cols: 50, "aria-label": "Description" }, e.description || "");
  const save = h("button", { class: "primary", type: "button" }, "Save changes"), del = h("button", { class: "secondary", type: "button" }, "Delete…");
  let fields;
  if (e.type === "Social") {
    // platform and handle are read back from the name "@handle (Platform)"
    const m = /^@(.*) \((.*)\)$/.exec(e.name) || [];
    const handle = h("input", { size: 24, value: m[1] || "", "aria-label": "Handle" }), plat = h("input", { size: 14, value: m[2] || "", "aria-label": "Platform" });
    fields = { nodes: [h("label", {}, "Handle ", handle), " ", h("label", {}, "Platform ", plat)] };
    save.addEventListener("click", async () => {
      try {
        const a = await api.put(`/api/entities/${e.id}/account`, { platform: plat.value, handle: handle.value });
        const b = await api.put(`/api/entities/${e.id}`, { description: desc.value });
        say(Object.keys(a.changed).length || Object.keys(b.changed).length ? "Saved." : "Nothing changed.", true); refresh();
      } catch (x) { say(x.message); }
    });
  } else {
    const name = h("input", { size: 40, value: e.name, "aria-label": "Name" });
    const type = h("select", { "aria-label": "Type" }, ["Person", "Business", "Address"].map((t) => h("option", { value: t, selected: t === e.type }, t)));
    fields = { nodes: [h("label", {}, "Name ", name), " ", h("label", {}, "Type ", type)] };
    save.addEventListener("click", async () => {
      try {
        const r = await api.put(`/api/entities/${e.id}`, { name: name.value, type: type.value, description: desc.value });
        say(Object.keys(r.changed).length ? "Saved. The old name is kept as an alias." : "Nothing changed.", true); if (Object.keys(r.changed).length) refresh();
      } catch (x) { say(x.message); }
    });
  }
  del.addEventListener("click", async () => {
    try {
      const { references } = await api.get(`/api/entities/${e.id}/references`);
      const keys = Object.keys(references);
      if (keys.length) { say("Cannot delete yet: " + keys.map((k) => `${references[k]} ${k}`).join(", ") + ". Join it into another entity, or remove those first."); return; }
      if (!confirm(`Delete "${e.name}" and its facts? The facts are kept in the edit log, but the entity cannot be restored from the page.`)) return;
      await api.del(`/api/entities/${e.id}`);
      location.hash = "#entities";
    } catch (x) { say(x.message); }
  });
  return h("details", { class: "gap" }, h("summary", {}, "Edit this entity"),
    h("div", { class: "form" }, h("div", {}, ...fields.nodes), h("div", {}, h("label", {}, "Description ", desc)), h("div", { class: "btnrow" }, save, del), msg,
      h("p", { class: "small" }, "Every change is written to the edit log below. A corrected fact stays corrected when its source is loaded again. To combine two entities that are the same, use Join on the Entities list.")));
}

// Per-fact Edit / Delete. Relationship facts (that link to another entity) are removed here but their target is changed under Connections.
// A fact's date, or its span when it has an end (a title held from date to date_end).
// A span "start – end"; a title still held ends "present"; a date seen on one document only (start and end the same) is "as of" that date, not an end.
function when(r) {
  if (r.date_end && r.date_end === r.date) return "as of " + r.date;
  return r.date_end ? `${r.date || "?"} – ${r.date_end}` : (r.date || "");
}
const SPAN_FIELDS = new Set(["title", "role", "employer", "affiliation"]);
// Current (ends "present") first, then the rest newest first, so the job held now is at the top of a person's history.
function spanOrder(grps) {
  const cur = (g) => g.some((r) => r.date_end === "present");
  const last = (g) => g.map((r) => (r.date_end && r.date_end !== "present" ? r.date_end : r.date) || "").sort().pop() || "";
  return grps.sort((a, b) => (cur(b) - cur(a)) || last(b).localeCompare(last(a)));
}
const currentBadge = (grp, field) => SPAN_FIELDS.has(field) && grp.some((r) => r.date_end === "present") ? h("span", { class: "badge complete", title: "Held now: the record's span ends 'present'" }, "current") : "";

function factButtons(api, e, field, r, refresh) {
  const locked = e.type === "Social" && (field === "platform" || field === "handle");
  if (locked) return h("span", { class: "small" }, "edit via Edit this entity");
  const edit = h("button", { class: "link", type: "button" }, "edit"), del = h("button", { class: "link", type: "button" }, "delete");
  edit.addEventListener("click", () => {
    const cell = edit.closest("tr");
    const v = h("input", { size: 28, value: r.value, "aria-label": "Value", disabled: !!r.related_entity_id }), n = h("input", { size: 28, value: r.note || "", "aria-label": "Note" }), dt = h("input", { size: 10, value: r.date || "", "aria-label": "Date (or start)", placeholder: "YYYY-MM-DD" }), de = h("input", { size: 10, value: r.date_end || "", "aria-label": "End date, or present", placeholder: "end / present" });
    const ok = h("button", { class: "primary", type: "button" }, "Save"), no = h("button", { class: "secondary", type: "button" }, "Cancel"), msg = h("span", { class: "msg err", role: "status" });
    ok.addEventListener("click", async () => { try { await api.put("/api/facts/" + r.id, { value: v.value, note: n.value, date: dt.value, date_end: de.value }); refresh(); } catch (x) { msg.textContent = x.message; } });
    no.addEventListener("click", refresh);
    cell.replaceChildren(h("td", { colspan: 7 }, v, " ", n, " ", dt, " – ", de, " ", ok, " ", no, " ", msg));
  });
  del.addEventListener("click", async () => {
    if (!confirm(`Delete this ${field} fact? It stays in the edit log and will not come back when its source is loaded again.`)) return;
    try { await api.del("/api/facts/" + r.id); refresh(); } catch (x) { alert(x.message); }
  });
  return h("span", {}, edit, " ", del);
}

// Add a fact by hand (recorded as manual).
function addFactForm(api, e, refresh) {
  const field = h("input", { size: 16, placeholder: "field, e.g. role", "aria-label": "Field" }), value = h("input", { size: 30, placeholder: "value", "aria-label": "Value" });
  const note = h("input", { size: 26, placeholder: "note (optional)", "aria-label": "Note" }), date = h("input", { size: 10, placeholder: "YYYY-MM-DD", "aria-label": "Date" });
  const go = h("button", { class: "secondary", type: "button" }, "Add fact"), msg = h("p", { class: "msg", role: "status" });
  go.addEventListener("click", async () => {
    try { await api.post(`/api/entities/${e.id}/facts`, { field: field.value, value: value.value, note: note.value, date: date.value }); refresh(); }
    catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
  });
  return h("details", { class: "gap" }, h("summary", {}, "Add a fact by hand"), h("div", { class: "form" }, field, " ", value, " ", note, " ", date, " ", go, msg));
}

// The edit log for this entity, loaded when opened.
function historyBlock(api, id) {
  const box = h("details", { class: "gap" }, h("summary", {}, "Edit history")), body = h("div");
  let loaded = false;
  box.append(body);
  box.addEventListener("toggle", async () => {
    if (!box.open || loaded) return; loaded = true;
    const rows = await api.get(`/api/entities/${id}/edits`);
    body.replaceChildren(rows.length ? h("ul", { class: "runs" }, rows.map((r) => h("li", {}, h("span", { class: "small" }, r.at + " "), h("strong", {}, r.action), " ",
      h("span", { class: "small" }, JSON.stringify(r.detail).slice(0, 300))))) : h("p", { class: "small" }, "No hand edits yet."));
  });
  return box;
}

const STATUS_TEXT = { confirmed: "confirmed", self_reported: "self-reported", unverified: "unverified", rumored: "rumored" };

// On a Social entity: who owns the account, each with how well that is known; add or remove owners.
function ownersBlock(api, id, owners, refresh) {
  const box = h("div", { class: "fieldblock" }, h("h2", {}, `Owners (${owners.length})`));
  box.append(owners.length ? h("ul", { class: "runs" }, owners.map((o) => {
    const rm = h("button", { class: "link", type: "button" }, "remove");
    rm.addEventListener("click", async () => { await api.del(`/api/social/${id}/owners/${o.id}`); refresh(); });
    return h("li", {}, h("a", { href: "#entities/" + o.id }, o.name), ` (${o.type}, ${STATUS_TEXT[o.status]}) `, o.basis ? h("span", { class: "small" }, o.basis + " ") : "", rm);
  })) : h("p", { class: "small" }, "No owner recorded yet."));
  const pick = ownerPicker(api, null), status = h("select", { "aria-label": "How well is the owner known" }, Object.entries(STATUS_TEXT).filter(([v]) => v !== "rumored").reverse().map(([v, t]) => h("option", { value: v }, t)));
  const basis = h("input", { size: 36, placeholder: "what shows it (optional)", "aria-label": "Basis" }), add = h("button", { class: "secondary", type: "button" }, "Add owner"), msg = h("p", { class: "msg", role: "status" });
  add.addEventListener("click", async () => {
    try { const o = pick.get(); if (!o) throw new Error("search and choose an owner first"); await api.post(`/api/social/${id}/owners`, { owner_id: o.id, status: status.value, basis: basis.value }); refresh(); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  box.append(pick.el, h("div", {}, status, " ", basis, " ", add), msg);
  return box;
}

// Attach a social account that is already recorded (found by handle, platform or address) to this person or business.
function existingAccountForm(api, e, refresh) {
  const q = h("input", { type: "search", size: 30, placeholder: "search handles, e.g. @name or a platform", "aria-label": "Search accounts", autocomplete: "off" }), hits = h("ul", { class: "runs" });
  const status = h("select", { "aria-label": "How well is the owner known" }, Object.entries(STATUS_TEXT).filter(([v]) => v !== "rumored").reverse().map(([v, t]) => h("option", { value: v }, t)));
  const basis = h("input", { size: 36, placeholder: "what shows it (optional)", "aria-label": "Basis" }), msg = h("p", { class: "msg", role: "status" });
  let timer;
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!q.value.trim()) { hits.replaceChildren(); return; }
      const d = await api.get("/api/entities" + qs({ q: q.value.trim(), type: "Social", limit: 10 }));
      hits.replaceChildren(...d.rows.map((r) => {
        const b = h("button", { class: "link", type: "button" }, `link to ${e.name}`);
        b.addEventListener("click", async () => {
          try { await api.post(`/api/social/${r.id}/owners`, { owner_id: e.id, status: status.value, basis: basis.value }); refresh(); }
          catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
        });
        return h("li", {}, platformBadge(platformOf(r.name), 18), `${r.name} `, b);
      }));
      if (!d.rows.length) hits.replaceChildren(h("li", { class: "small" }, "No recorded account matches."));
    }, 250);
  });
  return h("div", {}, q, h("div", {}, "Owner is ", status, " ", basis), hits, msg);
}

// Other names a person or business is known by (an abbreviation, a former name, how documents write it). They are used when a name is matched to this record.
function aliasBlock(api, e, aliases, refresh) {
  const editable = e.type === "Person" || e.type === "Business";
  if (!aliases.length && !editable) return "";
  const box = h("p", { class: "small" }, "Also known as: ");
  aliases.forEach((a, i) => {
    box.append(h("span", { title: (a.source === "merge" ? "from a joined duplicate" : a.source === "manual" ? "added by hand" : "from " + a.source) + (a.created ? ", " + a.created : "") }, (i ? "; " : "") + a.alias));
    if (editable && a.id) {
      const x = h("button", { class: "link", type: "button", "aria-label": "Remove alias " + a.alias, title: "Remove this alias" }, "×");
      x.addEventListener("click", async () => { await api.del(`/api/entities/${e.id}/aliases/${a.id}`); refresh(); });
      box.append(" ", x);
    }
  });
  if (!aliases.length) box.append("none recorded. ");
  if (editable) {
    const inp = h("input", { size: 26, placeholder: e.type === "Business" ? "e.g. RCS, Riverton City Schools" : "another name", "aria-label": "Add an alias" }), add = h("button", { type: "button" }, "Add alias"), msg = h("span", { class: "msg", role: "status" });
    add.addEventListener("click", async () => {
      if (!inp.value.trim()) return;
      try { await api.post(`/api/entities/${e.id}/aliases`, { alias: inp.value.trim() }); refresh(); } catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
    });
    inp.addEventListener("keydown", (ev) => { if (ev.key === "Enter") add.click(); });
    box.append(" ", inp, " ", add, " ", msg);
  }
  return box;
}

// On an address: run the address enrichment workflow (county, county parcel list, owners, connections to the case) and show how the last run went.
function addressFlowBlock(api, e) {
  const box = h("div", { class: "fieldblock" }, h("h2", {}, "Address workflow")), out = h("div", {}), msg = h("p", { class: "msg", role: "status" });
  const county = h("input", { size: 22, placeholder: "e.g. Montgomery County", "aria-label": "County" }), setBtn = h("button", { type: "button" }, "Set county and run");
  const auto = h("input", { type: "checkbox", id: "aw-auto" }), autoRow = h("label", { class: "small", for: "aw-auto" }, auto, " Start this workflow automatically for every new address in this case");
  const run = async (body, label) => {
    msg.className = "msg"; msg.textContent = "Running…"; btn.disabled = setBtn.disabled = true;
    try { const r = await api.post(`/api/entities/${e.id}/address-workflow`, body); show(r.state); msg.textContent = r.proposed ? `${r.proposed} change(s) are waiting for your review in Triage.` : "Done: nothing new to propose."; }
    catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
    btn.disabled = setBtn.disabled = false;
  };
  const show = (st) => {
    auto.checked = !st || st.automatic !== false;
    const stale = ((st && st.sources) || []).filter((s) => s.stale);
    const lines = [stale.length ? h("p", { class: "msg err" }, "County list out of date: " + stale.map((s) => `${s.id} (${s.note})`).join("; ")) : ""];
    if (!st || !st.status) { out.replaceChildren(...lines, h("p", { class: "small" }, "Not run yet. It confirms the county, searches the county's parcel list for this address, and compares the owners with the case. Anything it finds is proposed in Triage for your review; nothing is added until you accept.")); return; }
    out.replaceChildren(...lines, h("p", { class: "small" }, `Last run ${st.ran}${st.manual ? " (by a person)" : " (automatic)"}: ${st.status}`),
      h("ol", { class: "runs" }, st.steps.map((s) => h("li", {}, h("span", { class: s.ok ? "badge complete" : "badge on_hold" }, s.ok ? "ok" : "stopped"), " ", h("strong", {}, s.step + ": "), s.detail))),
      st.action_id ? h("p", {}, h("a", { href: "#triage" }, "Review the proposed changes in Triage")) : "", st.ev_id ? h("p", { class: "small" }, "County answer saved as ", h("a", { href: "#evidence/" + st.ev_id }, st.ev_id)) : "");
  };
  const btn = h("button", { type: "button" }, "Run address workflow");
  btn.addEventListener("click", () => run({}));
  setBtn.addEventListener("click", () => { if (county.value.trim()) run({ county: county.value.trim() }); });
  auto.addEventListener("change", async () => { try { await api.put("/api/address-workflow/settings", { automatic: auto.checked }); } catch (x) { msg.className = "msg err"; msg.textContent = x.message; auto.checked = !auto.checked; } });
  api.get(`/api/entities/${e.id}/address-workflow`).then((r) => show(r.state)).catch(() => {});
  box.append(out, h("div", {}, btn), h("details", {}, h("summary", {}, "The county is wrong or unknown"), h("div", { class: "small" }, "Set it yourself: ", county, " ", setBtn)), h("div", {}, autoRow), msg);
  return box;
}

// On a person, business or social account: capture a web page or profile as evidence (tied to this record), and the history of captures.
// On a business: its tax-exempt life (listed, revoked, reinstated, no longer listed) as the last check saw it, and a button to check now. A new or changed state opens a Triage task.
function exemptBlock(api, e) {
  const out = h("div", { class: "small", role: "status" }), btn = h("button", { type: "button" }, "Check tax-exempt status now");
  const draw = (st) => {
    out.replaceChildren(st ? h("p", {}, h("span", { class: "badge " + (st.status === "revoked" || st.status === "delisted" ? "new" : st.status === "none" ? "" : "complete") }, st.label), ` last checked ${st.checked}`,
      st.revoked ? `; revoked ${st.revoked}` : "", st.reinstated ? `; reinstated ${st.reinstated}` : "", st.ev_id ? [" ", h("a", { href: "#evidence/" + st.ev_id }, st.ev_id)] : "", st.action_id ? [" ", h("a", { href: "#triage/" + st.action_id }, "Triage task")] : "")
      : h("p", {}, "Not checked yet. New businesses are checked automatically; the IRS list is looked at again whenever the IRS publishes a new one."));
  };
  const cands = h("div");
  const load = () => api.get(`/api/entities/${e.id}/exempt`).then((d) => { draw(d.state); cands.replaceChildren(candidatesBlock(api, e, d.candidates || [], load)); }).catch(() => {});
  load();
  btn.addEventListener("click", async () => {
    btn.disabled = true; out.textContent = "checking the IRS revocation list and CharityAPI…";
    try { const d = await api.post(`/api/entities/${e.id}/exempt`, {}); draw(d.state); load(); out.append(h("p", {}, d.changed ? `Something changed: ${d.proposed} change(s) are waiting in Triage.` : "No change since the last check.")); }
    catch (err) { out.textContent = err.message || String(err); }
    btn.disabled = false;
  });
  return h("div", { class: "fieldblock" }, h("h2", {}, "Tax-exempt status"), out, cands, h("p", {}, btn), h("p", { class: "small" }, "Looks the business up in the IRS Automatic Revocation of Exemption list (by EIN if recorded, else by name) and CharityAPI.org. A name match is a lead, not proof it is the same organization."));
}

function captureBlock(api, e) {
  const box = h("div", { class: "fieldblock" }, h("h2", {}, "Web capture")), body = h("div", {}), live = h("div", {}), list = h("div", {}), status = h("p", { class: "small", role: "status" });
  let timer = null;
  // captures of this record running now (started here, on Collect, by a schedule or the AI pass), refreshed every few seconds until they finish
  const watch = async () => {
    clearTimeout(timer);
    const d = await api.get(`/api/entities/${e.id}/captures`).catch(() => null);
    if (!d || !box.isConnected) return;                       // the page was left: stop watching
    const was = live.childElementCount;
    live.replaceChildren(...(d.active || []).map((c) => h("p", {}, h("span", { class: "badge pending" }, "capturing"), " ", c.url, ": ", c.stage, `, started ${c.started.replace("T", " ").replace("Z", "")} UTC`)));
    if ((d.active || []).length) timer = setTimeout(watch, 3000);
    else if (was) draw().catch(() => {});
    return d;
  };
  const draw = async () => {
    const d = await api.get(`/api/entities/${e.id}/captures`);
    if ((d.active || []).length) watch();
    body.replaceChildren(captureForm(api, { entityId: e.id, url: d.suggest[0] || "", onDone: draw, onStart: () => setTimeout(watch, 1200),
      note: (d.suggest.length > 1 ? "Other addresses on record: " + d.suggest.slice(1).join(", ") + ". " : "") + "Tied to " + e.name + ". Capture it again later and it only files something new if the page changed." }));
    status.textContent = (d.last_captured ? `Last captured ${d.last_captured}. ` : "Not captured yet. ") + (d.open_tasks.length ? `A full capture in a signed-in browser is waiting in Triage (${d.open_tasks.join(", ")}).` : "");
    list.replaceChildren(d.captures.length ? h("ul", { class: "runs" }, d.captures.map((c) => h("li", {}, h("span", { class: "badge " + (c.status === "filed" ? "complete" : c.status === "failed" ? "new" : "pending") }, c.status), " ", c.captured.slice(0, 10), " ",
      h("a", { href: c.final_url || c.url, target: "_blank", rel: "noopener noreferrer" }, c.url), c.ev_id ? [" ", h("a", { href: "#evidence/" + c.ev_id }, c.ev_id)] : "", c.warning ? h("span", { class: "small" }, " (" + c.warning + ")") : ""))) : h("p", { class: "small" }, "Nothing captured for this record yet."));
  };
  draw().catch(() => {});
  box.append(status, body, live, list);
  return box;
}

// On a person or business: the parcels the county list shows them owning (looked up on request; a name match is a lead, not proof it is the same person).
function parcelsBlock(api, e) {
  const box = h("div", { class: "fieldblock" }, h("h2", {}, "County parcels"));
  const list = h("ul", { class: "runs" }), msg = h("p", { class: "msg", role: "status" });
  const go = h("button", { type: "button" }, `Look up parcels owned by ${e.name}`);
  go.addEventListener("click", async () => {
    go.disabled = true; msg.className = "msg"; msg.textContent = "Searching…";
    try {
      const r = await api.get(`/api/entities/${e.id}/parcels`);
      msg.textContent = r.note || (r.rows.length ? `${r.rows.length} parcel(s) list an owner with every word of this name. A common name matches strangers: check before relying on it.` : "No parcel in the county lists indexed here has an owner with this name.");
      list.replaceChildren(...r.rows.map((p) => {
        const add = h("button", { class: "link", type: "button" }, "add this address to the case");
        add.addEventListener("click", async () => {
          try { await api.post("/api/entities", { type: "Address", fields: { street: p.location, city: p.city, state: p.state, zip: p.zip } }); add.replaceWith(h("span", { class: "small" }, "added")); }
          catch (x) { add.replaceWith(h("span", { class: "msg err" }, x.message)); }
        });
        return h("li", {}, `${p.location}, ${p.city || ""} ${p.zip} `, h("span", { class: "small" }, `parcel ${p.parcel_id}, owner ${p.owner}` + (p.sale_date ? `, sold ${p.sale_date}` : "") + (p.sale_price ? ` for $${Number(p.sale_price).toLocaleString()}` : "") + ` (${p.county} County list)`), " ", add);
      }));
    } catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
    go.disabled = false;
  });
  box.append(h("div", {}, go), msg, list);
  return box;
}

// On a person or business: their social accounts, and a form to add one already tied to them.
function accountsBlock(api, e, accounts, refresh) {
  const box = h("div", { class: "fieldblock" }, h("h2", {}, `Social accounts (${accounts.length})`));
  if (accounts.length) box.append(h("ul", { class: "runs" }, accounts.map((a) => h("li", {}, platformBadge(platformOf(a.name), 20), h("a", { href: "#entities/" + a.id }, a.name), ` (${STATUS_TEXT[a.status]}) `,
    a.url ? h("a", { href: a.url, target: "_blank", rel: "noopener noreferrer" }, "profile") : "", a.basis ? h("span", { class: "small" }, " " + a.basis) : ""))));
  box.append(h("details", {}, h("summary", {}, "Add a social handle for " + e.name), socialForm(api, { id: e.id, name: e.name }, refresh)));
  box.append(h("details", {}, h("summary", {}, "Link an account that is already in the case to " + e.name), existingAccountForm(api, e, refresh)));
  return box;
}

// Tags on one entity: important ones as callouts, the rest small; remove with ×, add from the defined tags.
function tagsBlock(api, e, mine, refresh) {
  const box = h("div", { class: "tagcallouts" });
  const chip = (t) => {
    const x = h("button", { class: "link", type: "button", "aria-label": `Remove tag ${t.label}`, title: t.source === "rule" ? "Remove it here; the rule will not put it back" : "Remove" }, "×");
    x.addEventListener("click", async () => { await api.del(`/api/entities/${e.id}/tags/${t.id}`); refresh(); });
    return tagChip(t, x);
  };
  box.append(...mine.filter((t) => t.important).map((t) => h("div", { class: `callout c-${t.color || "none"}` }, chip(t), t.basis ? h("span", { class: "small" }, " " + t.basis) : "")));
  const rest = mine.filter((t) => !t.important);
  if (rest.length) box.append(h("div", {}, ...rest.map((t) => [chip(t), " "]).flat()));
  const sel = h("select", { "aria-label": "Add a tag" }, h("option", { value: "" }, "add a tag…")), why = h("input", { size: 24, placeholder: "why (optional)", "aria-label": "Why" });
  api.get("/api/tags").then(({ tags }) => {
    const have = new Set(mine.map((t) => t.id));
    sel.append(...tags.filter((t) => !have.has(t.id)).map((t) => h("option", { value: t.id }, t.label)));
    if (sel.options.length === 1) sel.hidden = why.hidden = true;
  });
  sel.addEventListener("change", async () => { if (sel.value) { await api.post(`/api/entities/${e.id}/tags`, { tag: sel.value, basis: why.value }); refresh(); } });
  box.append(h("div", { class: "small" }, sel, " ", why));
  return box;
}

// Photos: a strip of thumbnails with caption, source, main and remove; add by choosing a file, dropping one here, or pasting an image.
function photosBlock(api, e, list, refresh) {
  const box = h("details", { class: "gap", open: list.length > 0 }, h("summary", {}, icon("photo", 16), ` Photos (${list.length})`));
  const msg = h("p", { class: "msg", role: "status" });
  const strip = h("div", { class: "photostrip" }, list.map((p) => {
    const cap = h("input", { size: 22, value: p.caption, placeholder: "caption", "aria-label": "Caption" }), src = h("input", { size: 22, value: p.source, placeholder: "where it came from", "aria-label": "Source of the photo" });
    const save = h("button", { class: "link", type: "button" }, "save"), main = h("button", { class: "link", type: "button" }, "make main"), del = h("button", { class: "link", type: "button" }, "remove");
    save.addEventListener("click", async () => { try { await api.put("/api/photos/" + p.id, { caption: cap.value, source: src.value }); msg.className = "msg ok"; msg.textContent = "Saved."; } catch (x) { msg.className = "msg err"; msg.textContent = x.message; } });
    main.addEventListener("click", async () => { await api.put("/api/photos/" + p.id, { primary: true }); refresh(); });
    del.addEventListener("click", async () => { if (confirm("Remove this photo and delete its file from the case folder?")) { await api.del("/api/photos/" + p.id); refresh(); } });
    return h("figure", {}, h("a", { href: "/api/photos/" + p.id, target: "_blank", rel: "noopener" }, h("img", { src: "/api/photos/" + p.id, alt: p.caption || "Photo of " + e.name, loading: "lazy" })),
      h("figcaption", {}, p.primary ? h("span", { class: "badge complete" }, "main") : "", h("div", {}, cap), h("div", {}, src), h("div", { class: "small" }, save, " ", p.primary ? "" : [main, " "], del)));
  }));
  async function send(file) {
    try {
      const r = await fetch(`/api/entities/${e.id}/photos`, { method: "POST", headers: { "Content-Type": file.type || "application/octet-stream", "X-Filename": encodeURIComponent(file.name || "pasted image") }, body: file });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || r.statusText);
      refresh();
    } catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
  }
  const pick = h("input", { type: "file", accept: "image/jpeg,image/png,image/gif,image/webp", "aria-label": "Add a photo" });
  pick.addEventListener("change", () => { if (pick.files[0]) send(pick.files[0]); });
  const drop = h("div", { class: "dropzone", tabindex: 0 }, "Drop an image here, paste one, or choose a file: ", pick);
  drop.addEventListener("dragover", (ev) => { ev.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (ev) => { ev.preventDefault(); drop.classList.remove("over"); const f = ev.dataTransfer.files[0]; if (f) send(f); });
  drop.addEventListener("paste", (ev) => { const f = [...(ev.clipboardData?.files || [])][0]; if (f) { ev.preventDefault(); send(f); } });
  box.append(strip, drop, h("p", { class: "small" }, "JPEG, PNG, GIF or WebP up to 12 MB. Stored in the case folder under photos/, so it stays private with the case. Note where it came from so it can be checked."), msg);
  return box;
}

// What this person did on a board, with a link to the Boards page.
function boardBlock(rows) {
  if (!rows.length) return "";
  return h("div", { class: "fieldblock" }, h("h2", {}, "Board activity"), h("ul", { class: "runs" }, rows.map((r) =>
    h("li", {}, h("a", { href: "#boards/" + r.board_id }, r.board), `: on ${r.roll_calls.toLocaleString()} roll calls (${r.first} to ${r.last}); moved ${r.moved}, seconded ${r.seconded}.`))));
}

// Relationships to other entities (not social accounts, which have their own block), with how well each is documented.
function connectionsBlock(rows, id) {
  if (!rows.length) return "";
  return h("div", { class: "fieldblock" }, h("h2", {}, `Connections (${rows.length})`),
    h("ul", { class: "runs" }, rows.map((c) => h("li", {}, c.direction === "out" ? "" : "← ", h("strong", {}, c.kind), " ", h("a", { href: "#entities/" + c.other_id }, c.other_name), ` (${c.other_type}, ${STATUS_TEXT[c.status] || c.status}) `, c.basis ? h("span", { class: "small" }, c.basis) : ""))),
    h("a", { href: "#connections/@" + id }, "Open on the connection map"));
}

// Findings and claims recorded about this entity.
// Others at the same address: records in the case with an address fact at the same street address, and the other registrants a voter or court
// record lists there (co_resident facts). Addresses stay in the case: case rules decide whether one may leave it (datastore/households.py).
function sameAddressBlock(groups) {
  const shown = groups.filter((g) => g.others.length || g.co_residents.length);
  if (!shown.length) return "";
  return h("div", { class: "fieldblock" }, h("h2", {}, "Others at the same address"),
    ...shown.map((g) => h("div", {}, g.address ? h("p", {}, h("strong", {}, g.address), h("span", { class: "small" }, ` (${g.field.replace(/_/g, " ")}${g.source_evidence ? ", " : ""}`, evLinks(g.source_evidence), ")")) : "",
      g.others_total > 8 ? h("p", { class: "small" }, `${g.others_total} records in the case share this street address: probably a multi-unit building, not one household. Units are not compared.`) : "",
      g.others.length ? h("ul", { class: "runs" }, g.others.map((o) => h("li", {}, h("a", { href: "#entities/" + o.entity_id }, o.name), ` (${o.type}; ${o.field.replace(/_/g, " ")}: ${o.value}) `, h("span", { class: "small" }, evLinks(o.source_evidence))))) : "",
      g.co_residents.length ? [h("p", { class: "small" }, "Also registered at this address (not records in the case):"), h("ul", { class: "runs" }, g.co_residents.map((c) => h("li", {}, c.value, c.note ? h("span", { class: "small" }, ` · ${c.note} `) : " ", h("span", { class: "small" }, evLinks(c.source_evidence)))))] : "")),
    h("p", { class: "small" }, "A shared address is a lead, not a relationship: confirm it before relying on it. Addresses stay in the case unless a case rule's approval lets one go."));
}

function findingsBlock(findings, claims) {
  if (!findings.length && !claims.length) return "";
  const box = h("div", { class: "fieldblock" }, h("h2", {}, `Findings and claims (${findings.length + claims.length})`));
  if (findings.length) box.append(h("ul", { class: "runs" }, findings.map((f) => h("li", {}, h("span", { class: "badge pending" }, f.category || "finding"), " ", f.status ? h("span", { class: "badge new" }, f.status) : "", " ", f.id ? h("a", { href: "#findings/" + f.id }, h("strong", {}, f.issue)) : h("strong", {}, f.issue), f.role ? ` (${f.role})` : "",
    f.detail ? h("div", { class: "small" }, f.detail) : "", f.notified ? h("div", { class: "small" }, "Told: " + f.notified) : "", h("div", { class: "small" }, evLinks(f.source_evidence))))));
  if (claims.length) box.append(h("ul", { class: "runs" }, claims.map((c) => h("li", {}, h("a", { href: "#findings/claims/" + encodeURIComponent(c.ref) }, c.ref), ` ${c.claim} `, h("span", { class: "badge " + (c.status === "supported" ? "complete" : "new") }, `${c.status}, ${c.confidence}`), h("div", { class: "small" }, evLinks(c.source_evidence))))));
  return box;
}

// Every evidence item any of this entity's facts cites, with titles, so the sources are one click away.
function evidenceBlock(rows) {
  if (!rows.length) return "";
  return h("details", { class: "gap" }, h("summary", {}, `Evidence cited (${rows.length})`), h("ul", { class: "runs" }, rows.map((r) => h("li", {}, evLinks(r.ev_id), ` ${r.title} `, h("span", { class: "small" }, `${r.type || ""}${r.tier ? ", tier " + r.tier : ""}${r.collected ? ", collected " + r.collected : ""}`)))));
}

// Facts regrouped by the record they came from (loaded_from + record_ref); facts with no record stay under "Other facts".
// The same value recorded from several sources is shown once, with every source listed: more than one distinct evidence item is corroboration.
// Facts group on value (ignoring case), date and related record; an expander shows each underlying fact, still individually editable.
function groupFacts(rows) {
  const m = new Map();
  for (const r of rows) { const k = [String(r.value || "").trim().toLowerCase(), r.date || "", r.related_entity_id || ""].join("|"); if (!m.has(k)) m.set(k, []); m.get(k).push(r); }
  return [...m.values()];
}
function factRows(grp, field, api, e, refresh) {
  const row = (r, sub) => h("tr", { class: sub ? "subfact" : "" }, h("td", { class: "cell-title" }, r.related_entity_id ? h("a", { href: "#entities/" + r.related_entity_id }, r.related_name || r.value) : r.value, sub ? "" : currentBadge([r], field)),
    h("td", { class: "cell-title" }, r.note), h("td", {}, when(r)), h("td", {}, evLinks(r.source_evidence)), h("td", {}, r.tier), h("td", {}, r.match_basis), h("td", {}, factButtons(api, e, field, r, refresh)));
  if (grp.length === 1) return [row(grp[0], false)];
  const evs = [...new Set(grp.flatMap((r) => String(r.source_evidence || "").split(/[;,\s]+/).filter(Boolean)))];
  const tiers = [...new Set(grp.map((r) => r.tier).filter(Boolean))].sort();
  const how = [...new Set(grp.map((r) => r.match_basis).filter(Boolean))];
  const first = grp[0], corroborated = evs.length > 1;
  const detail = h("tr", { class: "factsources", hidden: true }, h("td", { colspan: 7 }, h("div", { class: "small" }, `${grp.length} records of this fact:`),
    h("table", {}, h("tbody", {}, grp.map((r) => row(r, true))))));
  const tog = h("button", { class: "link", type: "button", "aria-expanded": "false" }, `${evs.length || grp.length} source${(evs.length || grp.length) === 1 ? "" : "s"}`);
  tog.addEventListener("click", () => { detail.hidden = !detail.hidden; tog.setAttribute("aria-expanded", String(!detail.hidden)); });
  const main = h("tr", {}, h("td", { class: "cell-title" }, first.related_entity_id ? h("a", { href: "#entities/" + first.related_entity_id }, first.related_name || first.value) : first.value,
      corroborated ? h("span", { class: "badge complete", title: "The same fact appears in more than one evidence item" }, "corroborated") : "", currentBadge(grp, field)),
    h("td", { class: "cell-title" }, first.note), h("td", {}, when(first)), h("td", {}, evs.length ? evs.flatMap((x, i) => [i ? " " : "", evLinks(x)]) : ""), h("td", {}, tiers.join(", ")), h("td", {}, how.join(", ")), h("td", {}, tog));
  return [main, detail];
}

function recordCards(facts, e, api, refresh) {
  const groups = new Map();
  for (const [field, g] of Object.entries(facts)) for (const r of g.rows) {
    const key = r.record_ref ? `${r.loaded_from}\u0000${r.record_ref}` : "";
    if (!groups.has(key)) groups.set(key, { ref: r.record_ref, from: r.loaded_from, rows: [] });
    groups.get(key).rows.push({ field, ...r });
  }
  const card = (g, title) => h("div", { class: "fieldblock" }, h("h2", {}, title),
    h("dl", { class: "kv" }, g.rows.sort((a, b) => a.field.localeCompare(b.field)).flatMap((r) => [h("dt", {}, r.field), h("dd", {}, r.related_entity_id ? h("a", { href: "#entities/" + r.related_entity_id }, r.related_name || r.value) : r.value,
      r.note ? h("span", { class: "small" }, "  " + r.note) : "", r.date || r.date_end ? h("span", { class: "small" }, "  " + when(r)) : "", " ", evLinks(r.source_evidence), " ", factButtons(api, e, r.field, r, refresh))])));
  const out = h("div");
  const other = groups.get("");
  [...groups.entries()].filter(([k]) => k).sort((a, b) => (a[1].rows[0].date || "").localeCompare(b[1].rows[0].date || "")).forEach(([, g]) => out.append(card(g, `${g.from || "record"} · ${g.ref}`)));
  if (other) out.append(card(other, "Other facts"));
  return out;
}
