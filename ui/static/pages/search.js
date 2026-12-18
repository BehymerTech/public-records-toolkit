// Search page: full-text search with highlighted snippets over every configured index.
import { h, qs, pager } from "/app.js";
import { preview as filePreview, canPreview } from "/preview.js";
import { icon } from "/icons.js";

const PAGE = 25;

function marked(snip) {            // the server wraps hits in \x02 ... \x03; build DOM nodes, never HTML
  return String(snip).split("\x02").flatMap((part, i) => {
    if (i === 0) return [part];
    const [hit, ...rest] = part.split("\x03");
    return [h("mark", {}, hit), rest.join("\x03")];
  });
}

const decodeArg = (a) => { try { return decodeURIComponent(a || ""); } catch { return a || ""; } };

const modeTabs = (browsing) => h("p", { class: "modetabs", role: "tablist" }, h("a", { href: "#search", role: "tab", "aria-selected": String(!browsing), "aria-current": browsing ? false : "page" }, "Search text"), " ",
  h("a", { href: "#search/~files", role: "tab", "aria-selected": String(browsing), "aria-current": browsing ? "page" : false }, "Browse files"));
const bytes = (n) => (n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(1) + " KB" : n < 1073741824 ? (n / 1048576).toFixed(1) + " MB" : (n / 1073741824).toFixed(1) + " GB");

// Browse the case's evidence and deliverable folders; open a file, or tick several and download them as a zip.
async function browse(root, api, rel) {
  let d;
  try { d = await api.get("/api/files" + qs({ path: rel })); } catch (e) { root.append(h("p", { class: "msg err" }, e.message)); return; }
  const picked = new Set();
  const crumbs = h("p", { class: "small" }, h("a", { href: "#search/~files" }, "case"));
  let acc = "";
  for (const part of d.path.split("/").filter(Boolean)) { acc += (acc ? "/" : "") + part; crumbs.append(" / ", h("a", { href: "#search/~files/" + encodeURIComponent(acc).replace(/%2F/g, "/") }, part)); }
  const zip = h("button", { class: "primary", type: "button", disabled: true }, "Download selected as zip"), msg = h("p", { class: "msg", role: "status" });
  const upd = () => { zip.disabled = picked.size === 0; zip.textContent = picked.size ? `Download ${picked.size} selected as zip` : "Download selected as zip"; };
  zip.addEventListener("click", async () => {
    msg.className = "msg"; msg.textContent = "Preparing…";
    try {
      const r = await fetch("/api/files/zip", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ paths: [...picked] }) });
      if (!r.ok) throw new Error((await r.json()).error || r.statusText);
      const url = URL.createObjectURL(await r.blob());
      const a = h("a", { href: url, download: (r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || "selection.zip" });
      document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url); msg.textContent = "";
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  const full = (name) => (d.path ? d.path + "/" : "") + name;
  const viewer = h("div", { class: "viewer" });
  const rows = d.entries.map((e) => {
    const p = full(e.name), box = h("input", { type: "checkbox", "aria-label": "Select " + e.name });
    box.addEventListener("change", () => { if (box.checked) picked.add(p); else picked.delete(p); upd(); });
    const link = e.dir ? h("a", { href: "#search/~files/" + p.split("/").map(encodeURIComponent).join("/") }, "📁 " + e.name) : h("a", { href: "/api/files/raw" + qs({ path: p }), target: "_blank", rel: "noopener" }, e.name);
    const pv = !e.dir && canPreview(e.name) ? h("button", { class: "link", "aria-label": "Preview " + e.name }, "preview") : "";
    if (pv) pv.addEventListener("click", () => { viewer.replaceChildren(h("div", { class: "small" }, p), filePreview("/api/files/raw" + qs({ path: p }), e.name)); viewer.scrollIntoView({ block: "nearest" }); });
    return h("tr", {}, h("td", {}, box), h("td", { class: "cell-title" }, link, " ", pv), h("td", { class: "num" }, e.dir ? "" : bytes(e.size)), h("td", {}, e.modified));
  });
  const all = h("input", { type: "checkbox", "aria-label": "Select all" });
  all.addEventListener("change", () => { root.querySelectorAll("tbody input[type=checkbox]").forEach((b, i) => { b.checked = all.checked; const p = full(d.entries[i].name); if (all.checked) picked.add(p); else picked.delete(p); }); upd(); });
  root.append(viewer, crumbs, d.parent !== null && d.path ? h("p", {}, h("a", { href: "#search/~files" + (d.parent ? "/" + d.parent.split("/").map(encodeURIComponent).join("/") : "") }, "← up")) : "",
    h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, all), h("th", {}, "Name"), h("th", {}, "Size"), h("th", {}, "Modified"))), h("tbody", {}, rows.length ? rows : h("tr", {}, h("td", { colspan: 4, class: "empty" }, "Empty.")))) ),
    d.truncated ? h("p", { class: "small" }, "Only the first 5,000 entries are listed.") : "", zip, msg,
    h("p", { class: "small" }, "Folders and files come from the case's evidence and deliverables. HTML, scripts and other files a browser could run are always downloaded, never opened in the page."));
}

export async function render(root, api, arg = "") {
  if (arg === "~files" || arg.startsWith("~files/")) {
    root.append(h("h2", {}, "Search"), modeTabs(true));
    return browse(root, api, arg.slice(7).split("/").map(decodeArg).join("/"));
  }
  const idx = await api.get("/api/search/indexes");
  const f = { q: arg, index: idx[0]?.id || "", ev: "", offset: 0 };
  const summary = h("p", { class: "small", role: "status" }), list = h("div", { class: "hits" }), pg = h("div", { class: "pager" });
  const q = h("input", { id: "s-q", type: "search", placeholder: 'words, "exact phrase", prefix*', autocomplete: "off", value: decodeArg(arg) });
  const ev = h("input", { id: "s-ev", type: "text", placeholder: "EV-0001", size: 9 });
  const which = h("select", { id: "s-idx", "aria-label": "Index" }, idx.map((i) => h("option", { value: i.id }, i.title)));
  let timer;
  const go = () => { f.offset = 0; load(); };
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { f.q = q.value.trim(); go(); }, 350); });
  ev.addEventListener("change", () => { f.ev = ev.value.trim(); go(); });
  which.addEventListener("change", () => { f.index = which.value; go(); });
  root.append(h("h2", {}, "Search"), modeTabs(false),
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "s-q" }, "Find"), q), h("div", {}, h("label", { for: "s-idx" }, "In"), which), h("div", {}, h("label", { for: "s-ev" }, "Only evidence item"), ev)),
    summary, list, pg);

  async function load() {
    if (!f.q) { summary.textContent = idx.length ? "Type to search." : "No search index in this case yet."; list.replaceChildren(); pg.replaceChildren(); return; }
    let d;
    try { d = await api.get("/api/search" + qs({ ...f, limit: PAGE })); } catch (e) { summary.textContent = e.message; list.replaceChildren(); pg.replaceChildren(); return; }
    const cs = d.comments || [];
    summary.textContent = `${d.total.toLocaleString()}${d.capped ? "+" : ""} passages match` + (cs.length ? `; ${cs.length}${cs.length >= 20 ? "+" : ""} comment${cs.length === 1 ? "" : "s"}.` : ".");
    const commentHits = cs.length ? [h("h3", {}, "In comments"), ...cs.map((c) => h("div", { class: "hit" },
      h("div", { class: "hitmeta" }, h("a", { href: commentHref(c) }, `${c.target_type} ${c.target_type === "evidence" ? c.target_id : ""}`.trim()), " ", h("span", { class: "small" }, c.in_image ? [icon("camera"), " text in an image · "] : c.image ? [icon("camera"), " image comment · "] : "", c.created, c.author ? " · " + c.author : "")),
      h("div", { class: "snip" }, c.snip))), h("h3", {}, "In evidence")] : [];
    list.replaceChildren(...commentHits, ...d.rows.map((r) => h("div", { class: "hit" },
      h("div", { class: "hitmeta" }, r.ev ? h("a", { href: "#evidence/" + r.ev }, r.ev) : "", " ", h("span", { class: "small" }, r.rel.split("/").slice(-2).join("/"), r.loc ? ` · ${r.loc}` : "", r.kind ? ` · ${r.kind}` : "")),
      h("div", { class: "snip" }, marked(r.snip)))));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}

// Where a comment lives: the page of the record it is on.
function commentHref(c) {
  const id = encodeURIComponent(c.target_id);
  return { entity: "#entities/" + id, evidence: "#evidence/" + id, action: "#triage/" + id, finding: "#findings/" + id, claim: "#findings/claims", document: "#documents/" + id, table: "#documents/tables/" + id, link: "#connections", board_note: "#boards/notes" }[c.target_type] || "#search";
}
