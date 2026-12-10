// A small Markdown renderer for the Help pages. It builds DOM nodes (never innerHTML), so page text cannot inject markup or scripts.
// Supports: headings, paragraphs, bold/italic/code, links, images, bullet and numbered lists (nested by indent), tables, block quotes,
// horizontal rules and fenced code. Mermaid fences are shown as collapsible diagram source (view the diagram on GitHub).
// resolve(href) -> {href, external, text:true?}: lets the caller map links to other help pages or drop links that go nowhere.
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null && v !== false) e.setAttribute(k, v === true ? "" : v);
  for (const k of kids.flat(Infinity)) e.append(k instanceof Node ? k : document.createTextNode(k ?? ""));
  return e;
};

export const slugify = (s) => String(s).toLowerCase().replace(/<[^>]*>/g, "").replace(/[`*_~]/g, "").replace(/[^\p{L}\p{N}\s-]/gu, "").trim().replace(/\s/g, "-");

const INLINE = /(`[^`]+`)|(!\[[^\]]*\]\([^)\s]+\))|(\[(?:[^\]\\]|\\.)+\]\([^)\s]+\))|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(<br\s*\/?>)/g;

export function inline(text, opts = {}) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    last = m.index + m[0].length;
    const [tok] = m;
    if (m[1]) out.push(el("code", {}, tok.slice(1, -1)));
    else if (m[2]) {
      const [, alt, src] = tok.match(/!\[([^\]]*)\]\(([^)\s]+)\)/);
      const r = opts.image ? opts.image(src) : null;
      out.push(r ? el("img", { src: r, alt, loading: "lazy" }) : alt ? `[${alt}]` : "");
    } else if (m[3]) {
      const [, label, href] = tok.match(/\[((?:[^\]\\]|\\.)+)\]\(([^)\s]+)\)/);
      const r = opts.resolve ? opts.resolve(href) : { href, external: /^https?:/.test(href) };
      const kids = inline(label.replace(/\\(.)/g, "$1"), opts);
      if (!r) out.push(...kids);
      else if (r.anchor) { const a = el("a", { href: "#" + r.anchor }, kids); a.addEventListener("click", (ev) => { ev.preventDefault(); opts.jump && opts.jump(r.anchor); }); out.push(a); }
      else out.push(el("a", r.external ? { href: r.href, target: "_blank", rel: "noopener noreferrer" } : { href: r.href }, kids));
    } else if (m[4]) out.push(el("strong", {}, inline(tok.slice(2, -2), opts)));
    else if (m[5]) out.push(el("em", {}, inline(tok.slice(1, -1), opts)));
    else out.push(el("br"));
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l) && l.includes("-");
const cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
const LIST = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const startsBlock = (l) => /^\s*(```|#{1,6}\s|>|(-{3,}|\*{3,})\s*$)/.test(l) || LIST.test(l) || /^\s*\|/.test(l) || /^\s*<\/?[a-z!]/i.test(l);

export function render(markdown, opts = {}) {
  const lines = String(markdown).replace(/\r\n?/g, "\n").split("\n");
  const root = document.createDocumentFragment();
  const ids = new Map();
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    let m;
    if ((m = line.match(/^\s*```+\s*([\w-]*)/))) {                      // fenced code
      const body = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) body.push(lines[i]);
      i++;
      const code = el("pre", {}, el("code", {}, body.join("\n")));
      root.append(m[1] === "mermaid" ? el("details", { class: "diagram" }, el("summary", {}, "Diagram (source; it draws as a picture on GitHub)"), code) : code);
    } else if ((m = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/))) {          // heading
      let id = slugify(m[2]); const n = ids.get(id) || 0; ids.set(id, n + 1); if (n) id += "-" + n;
      root.append(el("h" + Math.min(6, m[1].length + (opts.shift || 0)), { id: "md-" + id }, inline(m[2], opts))); i++;
    } else if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { root.append(el("hr")); i++; }
    else if (/^\s*\|/.test(line) && i + 1 < lines.length && isTableSep(lines[i + 1])) {   // table
      const head = cells(line), rows = [];
      for (i += 2; i < lines.length && /^\s*\|/.test(lines[i]); i++) rows.push(cells(lines[i]));
      root.append(el("div", { class: "tablewrap" }, el("table", {}, el("thead", {}, el("tr", {}, head.map((c) => el("th", {}, inline(c, opts))))),
        el("tbody", {}, rows.map((r) => el("tr", {}, head.map((_, k) => el("td", {}, inline(r[k] ?? "", opts)))))))));
    } else if (LIST.test(line)) {                                         // list (nested by indent)
      const stack = [];                                                   // {indent, list, li}
      for (; i < lines.length; i++) {
        const l = lines[i], lm = l.match(LIST);
        if (!lm) {
          if (l.trim() && /^\s{2,}\S/.test(l) && stack.length && !startsBlock(l)) { stack[stack.length - 1].li.append(" ", ...inline(l.trim(), opts)); continue; }
          if (!l.trim() && i + 1 < lines.length && LIST.test(lines[i + 1])) continue;
          break;
        }
        const indent = lm[1].replace(/\t/g, "    ").length, ordered = /\d/.test(lm[2]);
        while (stack.length && stack[stack.length - 1].indent > indent) stack.pop();
        let top = stack[stack.length - 1];
        if (!top || top.indent < indent) {
          const list = el(ordered ? "ol" : "ul");
          (top ? top.li : root).append(list);
          top = { indent, list, li: null }; stack.push(top);
        }
        top.li = el("li", {}, inline(lm[3], opts)); top.list.append(top.li);
      }
    } else if (/^\s*>/.test(line)) {                                      // block quote
      const body = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) body.push(lines[i].replace(/^\s*>\s?/, ""));
      root.append(el("blockquote", {}, render(body.join("\n"), opts)));
    } else if (/^\s*<\/?[a-z!]/i.test(line)) { i++; }                      // raw HTML line: skipped
    else {                                                                // paragraph
      const body = [line.trim()];
      for (i++; i < lines.length && lines[i].trim() && !startsBlock(lines[i]); i++) body.push(lines[i].trim());
      root.append(el("p", {}, inline(body.join(" "), opts)));
    }
  }
  return root;
}
