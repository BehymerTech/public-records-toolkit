// Share: pick people and facts, build a bundle (summary, hashes, original documents), then send it yourself.
// Nothing leaves this computer until you use your own mail program or your device's share sheet.
import { h, qs } from "/app.js";

export async function render(root, api, arg = "") {
  const picked = new Map();                 // entity id -> {entity, facts, chosen:Set}
  const opts = { include_originals: true, include_birth: false };
  const people = h("div"), out = h("div"), msg = h("p", { class: "msg", role: "status" });
  const find = h("input", { id: "s-q", type: "search", size: 30, placeholder: "find a person, business or address", autocomplete: "off", "aria-label": "Find someone to add" });
  const hits = h("ul", { class: "runs" });
  let timer;

  find.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!find.value.trim()) { hits.replaceChildren(); return; }
      const d = await api.get("/api/people" + qs({ q: find.value.trim(), limit: 8 }));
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
    picked.set(id, { entity: d.entity, facts: d.facts, capped: d.capped, chosen: new Set() });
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
      return h("div", { class: "fieldblock" }, h("h2", {}, p.entity.name, " ", h("span", { class: "badge pending" }, p.entity.type), " ", rm),
        p.capped ? h("p", { class: "small" }, "Only the first facts are listed here.") : "",
        h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, all), h("th", {}, "Field"), h("th", {}, "Value"), h("th", {}, "Date"), h("th", {}, "Source"))),
          h("tbody", {}, boxes.map(([c, f]) => h("tr", {}, h("td", {}, c), h("td", {}, f.field), h("td", { class: "cell-title" }, f.value), h("td", {}, f.date || ""), h("td", {}, f.source_evidence)))))));
    }));
    if (!picked.size) people.append(h("p", { class: "small" }, "Add one or more people, businesses or addresses, then tick the facts to include."));
  }

  const body = () => ({ entity_ids: [...picked.keys()], fact_ids: [...picked.values()].flatMap((p) => [...p.chosen]), ...opts });
  const orig = h("input", { type: "checkbox", id: "s-orig", checked: true }), birth = h("input", { type: "checkbox", id: "s-birth" });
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
      out.replaceChildren(
        h("p", { class: "small" }, `${d.people} people, ${d.facts} facts, ${d.evidence.length} evidence items${opts.include_originals ? `, ${(d.bytes / 1048576).toFixed(1)} MB of originals` : ""}.${d.skipped_birth ? ` ${d.skipped_birth} birth-date facts left out.` : ""}`),
        h("pre", {}, d.markdown),
        h("p", { class: "notice" }, "Check this before sending: it is case material. Make sure the person you send it to should have it, and that the sources allow redistribution. The toolkit sends nothing itself."),
        h("div", {}, zip, " ", copy, " ", mail, " ", dev));
    } catch (e) { out.replaceChildren(); msg.className = "msg err"; msg.textContent = e.message; }
  }
  const go = h("button", { class: "primary" }, "Build preview");
  go.addEventListener("click", preview);

  root.append(h("h2", {}, "Share"), h("p", { class: "small" }, "Choose people and the facts to include. The cited originals can come along. You get a summary, a hash manifest and the original files; you send them yourself."),
    h("div", {}, h("label", { for: "s-q" }, "Add"), find), hits, people,
    h("div", { class: "filters" }, h("label", { class: "check", for: "s-orig" }, orig, "include the original documents the facts cite"), h("label", { class: "check", for: "s-birth" }, birth, "include birth dates (left out by default)")),
    go, msg, out);
  drawPeople();
  if (/^[0-9a-f-]{36}$/.test(arg)) await add(arg);
}
