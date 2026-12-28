// Share: pick people and facts, build a bundle (summary, hashes, original documents), then send it yourself.
// Nothing leaves this computer until you use your own mail program or your device's share sheet.
import { h, qs, tabs } from "/app.js";

export async function render(root, api, arg = "") {
  if (arg === "packet") {
    root.append(h("h2", {}, "Share"), tabs("#share", [["", "Records"], ["packet", "Packet from findings"]], "packet", "Share sections"));
    const m = await import("/pages/packet.js"); return m.render(root, api);
  }
  const picked = new Map();                 // entity id -> {entity, facts, chosen:Set}
  const opts = { include_originals: true, include_birth: false, large_captures: false };
  const people = h("div"), out = h("div"), msg = h("p", { class: "msg", role: "status" });
  const find = h("input", { id: "s-q", type: "search", size: 30, placeholder: "find an entity (person, business or address)", autocomplete: "off", "aria-label": "Find an entity to add" });
  const hits = h("ul", { class: "runs" });
  let timer;

  find.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!find.value.trim()) { hits.replaceChildren(); return; }
      const d = await api.get("/api/entities" + qs({ q: find.value.trim(), limit: 8 }));
      hits.replaceChildren(...d.rows.filter((r) => !picked.has(r.id)).map((r) => {
        const b = h("button", { class: "link" }, "add");
        b.addEventListener("click", () => { add(r.id); hits.replaceChildren(); find.value = ""; });
        return h("li", {}, `${r.name} (${r.type}) `, b);
      }));
    }, 250);
  });

  async function add(id) {
    if (picked.has(id)) return;
    const d = await api.get("/api/share/facts/" + id);
    picked.set(id, { entity: d.entity, facts: d.facts, capped: d.capped, chosen: new Set(), links: d.links || [], linksCapped: d.links_capped, chosenLinks: new Set() });
    drawPeople();
  }

  function drawPeople() {
    people.replaceChildren(...[...picked.values()].map((p) => {
      const rm = h("button", { class: "link" }, "remove");
      rm.addEventListener("click", () => { picked.delete(p.entity.id); drawPeople(); });
      const all = h("input", { type: "checkbox", "aria-label": "Choose every fact of " + p.entity.name });
      const boxes = p.facts.map((f) => {
        const c = h("input", { type: "checkbox", checked: p.chosen.has(f.id), "aria-label": `${f.field}: ${f.value}` });
        c.addEventListener("change", () => { c.checked ? p.chosen.add(f.id) : p.chosen.delete(f.id); });
        return [c, f];
      });
      all.addEventListener("change", () => boxes.forEach(([c, f]) => { c.checked = all.checked; all.checked ? p.chosen.add(f.id) : p.chosen.delete(f.id); }));
      // connections: each one ticked brings the evidence that establishes it (its own sources), nothing else
      const allL = h("input", { type: "checkbox", "aria-label": "Choose every connection of " + p.entity.name });
      const lboxes = p.links.map((l) => {
        const c = h("input", { type: "checkbox", checked: p.chosenLinks.has(l.id), "aria-label": `${l.other}: ${l.kind}` });
        c.addEventListener("change", () => { c.checked ? p.chosenLinks.add(l.id) : p.chosenLinks.delete(l.id); });
        return [c, l];
      });
      allL.addEventListener("change", () => lboxes.forEach(([c, l]) => { c.checked = allL.checked; allL.checked ? p.chosenLinks.add(l.id) : p.chosenLinks.delete(l.id); }));
      const linkTable = p.links.length ? h("details", {}, h("summary", {}, `Connections (${p.links.length}): tick the ones to share; each brings the evidence that establishes it`),
        p.linksCapped ? h("p", { class: "small" }, "Only the first connections are listed here.") : "",
        h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, allL), h("th", {}, "With"), h("th", {}, "Connection"), h("th", {}, "Status"), h("th", {}, "Evidence"))),
          h("tbody", {}, lboxes.map(([c, l]) => h("tr", {}, h("td", {}, c), h("td", {}, `${l.other} (${l.other_type})`), h("td", { class: "cell-title" }, l.kind),
            h("td", {}, l.status === "rumored" ? h("span", { class: "warnflag" }, "rumored") : (l.status || "unverified")), h("td", {}, l.source_evidence || "none recorded"))))))) : "";
      return h("div", { class: "fieldblock" }, h("h2", {}, p.entity.name, " ", h("span", { class: "badge pending" }, p.entity.type), " ", rm), linkTable,
        p.capped ? h("p", { class: "small" }, "Only the first facts are listed here.") : "",
        h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, all), h("th", {}, "Field"), h("th", {}, "Value"), h("th", {}, "Date"), h("th", {}, "Source"))),
          h("tbody", {}, boxes.map(([c, f]) => h("tr", {}, h("td", {}, c), h("td", {}, f.field), h("td", { class: "cell-title" }, f.value), h("td", {}, f.date || ""), h("td", {}, f.source_evidence)))))));
    }));
    if (!picked.size) people.append(h("p", { class: "small" }, "Add one or more entities, then tick the facts to include."));
  }

  // Evidence to include by id, one per line; text after the id (and a dash or colon) says why it is there.
  const evBox = h("textarea", { id: "s-ev", rows: 6, cols: 70, placeholder: "EV-0155 - the Jan 20, 2026 pay vote\nEV-0093 - contract letters", "aria-label": "Evidence items to include, one per line" });
  const titleBox = h("input", { id: "s-title", type: "text", size: 60, placeholder: "title of this share", "aria-label": "Title of this share" });
  const narrBox = h("textarea", { id: "s-narr", rows: 10, cols: 70, placeholder: "the write-up that opens the share (Markdown)", "aria-label": "Write-up for this share" });
  const evList = () => {
    const ids = [], notes = {};
    for (const line of evBox.value.split("\n")) {
      const m = line.match(/EV-\d{4}/);
      if (!m) continue;
      ids.push(m[0]);
      const why = line.slice(line.indexOf(m[0]) + 7).replace(/^[\s:\-\u2013\u2014|]+/, "").trim();
      if (why) notes[m[0]] = why;
    }
    return { ev_ids: ids, ev_notes: notes };
  };
  const maxMb = h("input", { id: "s-mb", type: "number", min: 1, max: 500, value: 100, "aria-label": "Size limit in megabytes" });
  const signoffs = {};                                         // case rules that need a person's sign-off: rule id -> what they recorded
  const body = () => ({ signoffs, max_mb: Number(maxMb.value) || 100, entity_ids: [...picked.keys()], fact_ids: [...picked.values()].flatMap((p) => [...p.chosen]), link_ids: [...new Set([...picked.values()].flatMap((p) => [...p.chosenLinks]))], ...opts, ...evList(), title: titleBox.value, narrative: narrBox.value });
  const orig = h("input", { type: "checkbox", id: "s-orig", checked: true }), birth = h("input", { type: "checkbox", id: "s-birth" }), full = h("input", { type: "checkbox", id: "s-full" });
  full.addEventListener("change", () => (opts.large_captures = full.checked));
  orig.addEventListener("change", () => (opts.include_originals = orig.checked));
  birth.addEventListener("change", () => (opts.include_birth = birth.checked));

  async function preview() {
    msg.className = "msg"; msg.textContent = "";
    try {
      const d = await api.post("/api/share/preview", body());
      const copy = h("button", { class: "secondary" }, "Copy summary"), zip = h("button", { class: "primary" }, "Download bundle (.zip)");
      const mail = h("a", { class: "button", href: "mailto:?subject=" + encodeURIComponent("Records") + "&body=" + encodeURIComponent(d.markdown.slice(0, 1500) + (d.markdown.length > 1500 ? "\n\n[summary shortened: attach the bundle for the full text]" : "")) }, "Open in my email app");
      const dev = h("button", { class: "secondary" }, "Share from this device");
      copy.addEventListener("click", async () => { await navigator.clipboard.writeText(d.markdown); msg.className = "msg ok"; msg.textContent = "Summary copied."; });
      const blob = async () => { const r = await fetch("/api/share/bundle", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body()) }); if (!r.ok) throw new Error((await r.json()).error); return r.blob(); };
      zip.addEventListener("click", async () => {
        try { const b = await blob(), a = h("a", { href: URL.createObjectURL(b), download: "share.zip" }); document.body.append(a); a.click(); a.remove(); msg.className = "msg ok"; msg.textContent = "Bundle downloaded. Attach it yourself to whatever you send."; }
        catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
      });
      dev.addEventListener("click", async () => {
        try {
          const file = new File([await blob()], "share.zip", { type: "application/zip" });
          if (navigator.canShare && navigator.canShare({ files: [file] })) await navigator.share({ title: "Records", text: "Records bundle", files: [file] });
          else if (navigator.share) await navigator.share({ title: "Records", text: d.markdown.slice(0, 3000) });
          else { msg.className = "msg err"; msg.textContent = "This browser has no share sheet. Download the bundle and attach it instead."; }
        } catch (e) { if (e.name !== "AbortError") { msg.className = "msg err"; msg.textContent = e.message; } }
      });
      if (!navigator.share) dev.disabled = true;
      const r = d.rules || { blocked: [], needs_signoff: [], signed: [], held_files: [] };
      const ruleBox = [];
      if (r.blocked.length) ruleBox.push(h("div", { class: "notice" }, h("strong", {}, "Internal only: take these out before sharing. "), h("ul", {}, r.blocked.map((b) => h("li", {}, `${b.target_type} ${b.target_id}${b.label ? ` (${b.label})` : ""}: ${b.why}`)))));
      if (r.needs_signoff.length) ruleBox.push(h("div", { class: "notice" }, h("strong", {}, "Needs a sign-off. "), "Record who cleared each one (it is logged with the rule and printed in the summary), then build the preview again.",
        h("ul", {}, r.needs_signoff.map((b) => { const inp = h("input", { size: 40, placeholder: "e.g. counsel cleared it on 2026-12-20", "aria-label": `Sign-off for ${b.target_id}` }); inp.addEventListener("input", () => { if (inp.value.trim()) signoffs[b.rule_id] = inp.value.trim(); else delete signoffs[b.rule_id]; });
          return h("li", {}, `${b.target_type} ${b.target_id}${b.label ? ` (${b.label})` : ""}: ${b.why} `, inp); }))));
      if ((r.may_release || []).length) ruleBox.push(h("div", { class: "notice" }, h("strong", {}, "Left out unless approved. "), "These kinds of fact stay in the case. If one is relevant to this share, record who approved it (logged with the rule and printed in the summary), then build the preview again.",
        h("ul", {}, r.may_release.map((b) => { const inp = h("input", { size: 40, placeholder: "e.g. approved by the investigator on 2026-12-20: needed for service", "aria-label": `Approval for ${b.target_id}` }); inp.value = signoffs[b.rule_id] || ""; inp.addEventListener("input", () => { if (inp.value.trim()) signoffs[b.rule_id] = inp.value.trim(); else delete signoffs[b.rule_id]; });
          return h("li", {}, `${b.target_id}${b.label ? ` (${b.label})` : ""}: ${b.why} `, inp); }))));
      if (r.held_files.length) ruleBox.push(h("p", { class: "small" }, `Originals held back because their text holds a withheld term: ${r.held_files.join(", ")}.`));
      if ((r.reference_only || []).length) ruleBox.push(h("p", { class: "small" }, `Listed as references only (cited, but their files stay in the case): ${r.reference_only.join(", ")}.`));
      if (d.refusal) { zip.disabled = true; dev.disabled = true; }
      out.replaceChildren(...ruleBox,
        h("p", { class: "small" }, `${d.people} people, ${d.facts} facts, ${d.links} connections, ${d.evidence.length} evidence items${d.evidence.some((e) => e.left_out) ? ` (${d.evidence.reduce((n, e) => n + e.left_out, 0)} large web captures left out)` : ""}${opts.include_originals ? `, ${(d.bytes / 1048576).toFixed(1)} MB of originals` : ""}.${d.skipped_birth ? ` ${d.skipped_birth} birth-date facts left out.` : ""}${d.withheld_facts ? ` ${d.withheld_facts} facts of a withheld kind left out.` : ""}`),
        h("pre", {}, d.markdown),
        h("p", { class: "notice" }, "Check this before sending: it is case material. Make sure the person you send it to should have it, and that the sources allow redistribution. The toolkit sends nothing itself."),
        h("div", {}, zip, " ", copy, " ", mail, " ", dev));
    } catch (e) { out.replaceChildren(); msg.className = "msg err"; msg.textContent = e.message; }
  }
  const go = h("button", { class: "primary" }, "Build preview");
  go.addEventListener("click", preview);

  const saved = h("div");
  const fmtSize = (n) => (n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");
  async function drawSaved() {
    const d = await api.get("/api/share/saved");
    saved.replaceChildren(...(d.shares.length ? d.shares.map((r) => {
      const dl = h("a", { class: "button", href: `/api/share/saved/${r.id}/zip`, download: "" }, "Download zip");
      const del = h("button", { class: "secondary" }, "Delete");
      let armed = false;
      del.addEventListener("click", async () => {
        if (!armed) { armed = true; del.textContent = "Really delete?"; setTimeout(() => { armed = false; del.textContent = "Delete"; }, 4000); return; }
        await api.del(`/api/share/saved/${r.id}`); drawSaved();
      });
      return h("div", { class: "fieldblock" }, h("h3", {}, r.title), h("p", { class: "small" }, `${r.created.replace("T", " ")} · ${r.evidence.length} evidence items, ${r.files} files, ${fmtSize(r.bytes)} · sha256 ${r.sha256.slice(0, 16)}…`),
        r.narrative ? h("p", {}, r.narrative.slice(0, 280) + (r.narrative.length > 280 ? "…" : "")) : "", h("div", {}, dl, " ", del));
    }) : [h("p", { class: "small" }, "No saved shares yet.")]));
  }
  const save = h("button", { class: "primary" }, "Save as a share");
  save.addEventListener("click", async () => {
    msg.className = "msg"; msg.textContent = "";
    try { const r = await api.post("/api/share/create", body()); msg.className = "msg ok"; msg.textContent = `Saved "${r.title}": ${r.evidence.length} evidence items, ${r.files} files. Download it below.`; await drawSaved(); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });

  root.append(h("h2", {}, "Share"), tabs("#share", [["", "Records"], ["packet", "Packet from findings"]], "", "Share sections"), h("p", { class: "small" }, "Choose entities, then the facts and connections to include. The cited originals can come along. You get a summary, a hash manifest and the original files; you send them yourself."),
    h("div", {}, h("label", { for: "s-q" }, "Add"), find), hits, people,
    h("div", { class: "filters" }, h("label", { class: "check", for: "s-orig" }, orig, "include the original documents the facts cite"), h("label", { class: "check", for: "s-birth" }, birth, "include birth dates (left out by default)"), h("label", { class: "check", for: "s-full" }, full, "include large web captures (over 100 MB; left out by default)"), h("label", { for: "s-mb" }, "size limit (MB, up to 500)"), " ", maxMb),
    h("div", { class: "fieldblock" }, h("h3", {}, "Write-up and evidence"), h("p", { class: "small" }, "Optional: give the share a title and a write-up, and list evidence items by id (one per line, with a note on why each is there). Saved shares keep the zip exactly as built."),
      h("div", {}, h("label", { for: "s-title" }, "Title"), " ", titleBox), h("div", {}, h("label", { for: "s-narr" }, "Write-up")), narrBox, h("div", {}, h("label", { for: "s-ev" }, "Evidence")), evBox),
    go, " ", save, msg, out, h("h2", {}, "Saved shares"), saved);
  drawPeople();
  drawSaved();
  if (/^[0-9a-f-]{36}$/.test(arg)) await add(arg);
}
