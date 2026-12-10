// Search page: full-text search with highlighted snippets over every configured index.
import { h, qs, pager } from "/app.js";

const PAGE = 25;

function marked(snip) {            // the server wraps hits in \x02 ... \x03; build DOM nodes, never HTML
  return String(snip).split("\x02").flatMap((part, i) => {
    if (i === 0) return [part];
    const [hit, ...rest] = part.split("\x03");
    return [h("mark", {}, hit), rest.join("\x03")];
  });
}

const decodeArg = (a) => { try { return decodeURIComponent(a || ""); } catch { return a || ""; } };

export async function render(root, api, arg = "") {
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
  root.append(h("h2", {}, "Search"),
    h("div", { class: "filters" }, h("div", {}, h("label", { for: "s-q" }, "Find"), q), h("div", {}, h("label", { for: "s-idx" }, "In"), which), h("div", {}, h("label", { for: "s-ev" }, "Only evidence item"), ev)),
    summary, list, pg);

  async function load() {
    if (!f.q) { summary.textContent = idx.length ? "Type to search." : "No search index in this case yet."; list.replaceChildren(); pg.replaceChildren(); return; }
    let d;
    try { d = await api.get("/api/search" + qs({ ...f, limit: PAGE })); } catch (e) { summary.textContent = e.message; list.replaceChildren(); pg.replaceChildren(); return; }
    summary.textContent = `${d.total.toLocaleString()}${d.capped ? "+" : ""} passages match.`;
    list.replaceChildren(...d.rows.map((r) => h("div", { class: "hit" },
      h("div", { class: "hitmeta" }, r.ev ? h("a", { href: "#evidence/" + r.ev }, r.ev) : "", " ", h("span", { class: "small" }, r.rel.split("/").slice(-2).join("/"), r.loc ? ` · ${r.loc}` : "", r.kind ? ` · ${r.kind}` : "")),
      h("div", { class: "snip" }, marked(r.snip)))));
    pager(pg, f, d.total, PAGE, load);
  }
  await load();
}
