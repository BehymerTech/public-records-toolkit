// Release > Packet from findings: choose findings and get a report for counsel, a reporter or an agency: each finding with its sources, then every cited
// evidence item with its fingerprints and chain of custody, as Markdown, HTML and PDF, with the originals if wanted. Case rules apply. See datastore/packet.py.
import { h, qs } from "/app.js";
import { addBtn } from "/add.js";

export async function render(root, api) {
  const picked = new Map();                                 // finding id -> row
  const signoffs = {};
  const msg = h("p", { class: "msg", role: "status" }), out = h("div"), chosen = h("ol"), empty = h("p", { class: "small" }, "No findings chosen yet."), hits = h("div"), saved = h("div");
  const fail = (e) => { msg.className = "msg err"; msg.textContent = e.message; };
  const find = h("input", { id: "pk-q", type: "search", size: 40, placeholder: "find findings: a name or words from the finding", autocomplete: "off" });
  const title = h("input", { id: "pk-title", size: 50, placeholder: "e.g. Licensure findings for counsel" }), audience = h("input", { id: "pk-aud", size: 30, placeholder: "counsel, a reporter, an agency…" });
  const intro = h("textarea", { id: "pk-intro", rows: 5, cols: 70, placeholder: "an opening paragraph (optional)" }), orig = h("input", { type: "checkbox", id: "pk-orig" });
  const body = () => ({ finding_ids: [...picked.keys()], title: title.value.trim(), audience: audience.value.trim(), intro: intro.value.trim(), include_originals: orig.checked, signoffs });

  function drawChosen() {
    chosen.replaceChildren(...[...picked.values()].map((f) => {
      const rm = h("button", { class: "link", type: "button" }, "remove"); rm.addEventListener("click", () => { picked.delete(f.id); drawChosen(); });
      return h("li", {}, f.issue, h("span", { class: "small" }, ` · ${f.name || "no subject"} · ${f.status || "no status"} `), rm);
    }));
    chosen.hidden = !picked.size; empty.hidden = !!picked.size;
  }
  let timer;
  find.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const v = find.value.trim();
      if (v.length < 2) { hits.replaceChildren(); return; }
      const d = await api.get("/api/findings" + qs({ q: v, limit: 25 }));
      const all = addBtn(`Add all ${d.rows.length}`, "link");
      all.addEventListener("click", () => { d.rows.forEach((f) => picked.set(f.id, f)); drawChosen(); });
      hits.replaceChildren(h("p", { class: "small" }, `${d.total} found`, d.rows.length > 1 ? [" · ", all] : ""), h("ul", { class: "runs" }, d.rows.map((f) => {
        const b = h("button", { class: "link", type: "button" }, f.issue || "(untitled)"); b.addEventListener("click", () => { picked.set(f.id, f); drawChosen(); });
        return h("li", {}, b, h("span", { class: "small" }, ` · ${f.name || ""} · ${f.category} · ${f.status}`));
      })));
    }, 250);
  });

  async function preview() {
    msg.textContent = "";
    try {
      const d = await api.post("/api/packets/preview", body());
      const r = d.rules, box = [];
      if (r.blocked.length) box.push(h("div", { class: "notice" }, h("strong", {}, "Internal only: take these out first. "), h("ul", {}, r.blocked.map((b) => h("li", {}, `${b.target_type} ${b.target_id}${b.label ? ` (${b.label})` : ""}: ${b.why}`)))));
      if (r.needs_signoff.length) box.push(h("div", { class: "notice" }, h("strong", {}, "Needs a sign-off. "), "Record who cleared each one, then preview again.",
        h("ul", {}, r.needs_signoff.map((b) => { const inp = h("input", { size: 40, placeholder: "e.g. counsel cleared it on 2026-12-20", "aria-label": `Sign-off for ${b.target_id}` }); inp.value = signoffs[b.rule_id] || "";
          inp.addEventListener("input", () => { if (inp.value.trim()) signoffs[b.rule_id] = inp.value.trim(); else delete signoffs[b.rule_id]; });
          return h("li", {}, `${b.target_type} ${b.target_id}${b.label ? ` (${b.label})` : ""}: ${b.why} `, inp); }))));
      const save = h("button", { class: "primary", type: "button", disabled: !!d.refusal }, "Save packet");
      save.addEventListener("click", async () => { try { const rec = await api.post("/api/packets", body()); msg.className = "msg ok"; msg.textContent = `Saved "${rec.title}": ${rec.findings.length} findings, ${rec.evidence.length} evidence items${rec.pdf ? ", with a PDF" : ""}. Download it below.`; drawSaved(); } catch (e) { fail(e); } });
      out.replaceChildren(...box, h("p", { class: "small" }, `${d.findings} findings citing ${d.evidence.length} evidence items${orig.checked ? `, ${(d.bytes / 1048576).toFixed(1)} MB of originals` : ""}.${d.pdf ? "" : " No Chrome or Chromium is installed here, so the packet has HTML and Markdown but no PDF (print the HTML to PDF instead)."}`),
        h("pre", {}, d.markdown), h("p", { class: "notice" }, "Check it before it goes anywhere: it is case material. The toolkit sends nothing; you hand the packet over."), save);
    } catch (e) { out.replaceChildren(); fail(e); }
  }

  async function drawSaved() {
    const d = await api.get("/api/packets");
    saved.replaceChildren(...(d.packets.length ? d.packets.map((p) => {
      const del = h("button", { class: "secondary", type: "button" }, "Delete"); let armed = false;
      del.addEventListener("click", async () => { if (!armed) { armed = true; del.textContent = "Really delete?"; setTimeout(() => { armed = false; del.textContent = "Delete"; }, 4000); return; } await api.del("/api/packets/" + p.id); drawSaved(); });
      return h("div", { class: "fieldblock" }, h("h3", {}, p.title), h("p", { class: "small" }, `${p.created.replace("T", " ")}${p.audience ? " · for " + p.audience : ""} · ${p.findings.length} findings, ${p.evidence.length} evidence items${p.originals ? " with originals" : ""} · sha256 ${p.sha256.slice(0, 16)}…`),
        h("div", { class: "bulkbar" }, h("a", { class: "button", href: `/api/packets/${p.id}/zip`, download: "" }, "Download packet (.zip)"), p.pdf ? h("a", { class: "button", href: `/api/packets/${p.id}/pdf`, target: "_blank" }, "Open PDF") : "",
          h("a", { class: "button", href: `/api/packets/${p.id}/md`, download: "" }, "Markdown"), del));
    }) : [h("p", { class: "small" }, "No packets yet.")]));
  }

  const go = h("button", { class: "primary", type: "button" }, "Preview");
  go.addEventListener("click", preview);
  root.append(h("p", { class: "small" }, "Choose findings in the order they should appear. The packet holds a report (Markdown, HTML and PDF) with each finding's sources as evidence references, an appendix describing every cited evidence item with the SHA-256 of its originals and its chain of custody, CUSTODY.csv and MANIFEST.csv, and the original files if you ask. Case rules apply as they do to a share."),
    h("div", {}, h("label", { for: "pk-q" }, "Add findings"), " ", find), hits, h("h3", {}, "In the packet"), empty, chosen,
    h("div", { class: "form" }, h("label", { for: "pk-title" }, "Title"), title, h("label", { for: "pk-aud" }, "Prepared for"), audience, h("label", { for: "pk-intro" }, "Opening"), intro),
    h("div", { class: "filters" }, h("label", { class: "check", for: "pk-orig" }, orig, "include the original documents")), go, msg, out, h("h2", {}, "Saved packets"), saved);
  drawChosen(); drawSaved();
}
