// Rich text pasted into a Markdown box becomes Markdown: bold, italic, code, links, headings, lists (nested), block quotes, tables and line breaks.
// Images inside the pasted text are left out (a pasted image on its own is still added by the comment box's image handler).
// The clipboard's HTML, with its event handlers and image sources taken out, is parsed with DOMParser (no scripts run); only its text and structure are kept.
// Works with web pages, Google Docs (bold and italic set by style, the whole paste wrapped in a <b style="font-weight:normal">) and Word.
// Paste as plain text (Ctrl+Shift+V) to skip the conversion.

const BLOCK = new Set(["P", "DIV", "SECTION", "ARTICLE", "HEADER", "FOOTER", "MAIN", "ASIDE", "NAV", "FIGURE", "FIGCAPTION", "ADDRESS", "DL", "DT", "DD"]);
const SKIP = new Set(["SCRIPT", "STYLE", "HEAD", "TITLE", "META", "LINK", "NOSCRIPT", "TEMPLATE", "SVG", "BUTTON", "INPUT", "SELECT", "TEXTAREA", "IFRAME", "OBJECT"]);
const safeHref = (h) => (/^(https?:|mailto:)/i.test(h || "") ? h.trim().replace(/[()\s]/g, (c) => encodeURIComponent(c)) : "");
const esc = (t) => t;                                                   // pasted prose is kept as typed (the renderer shows escapes literally)

function styleOf(n) {
  const s = (n.getAttribute && n.getAttribute("style")) || "";
  const w = /font-weight\s*:\s*(\w+)/i.exec(s), it = /font-style\s*:\s*italic/i.test(s), mono = /font-family\s*:[^;]*(courier|consolas|mono)/i.test(s);
  const bold = w ? (w[1] === "bold" || +w[1] >= 600) : null;
  return { bold, it, mono };
}

// inline content of a node, as Markdown on one logical line (line breaks kept as "\n")
function inline(n) {
  let out = "";
  for (const c of n.childNodes) {
    if (c.nodeType === 3) { out += esc(c.nodeValue.replace(/\s+/g, " ")); continue; }
    if (c.nodeType !== 1 || SKIP.has(c.tagName)) continue;
    const t = c.tagName;
    if (t === "BR") { out += "\n"; continue; }
    if (t === "IMG") continue;                                               // images in a paste are dropped: add one with "Add image" or paste the image itself
    let inner = inline(c);
    const st = styleOf(c);
    if (t === "CODE" || t === "KBD" || t === "SAMP" || (st.mono && t === "SPAN")) { const raw = c.textContent.replace(/\s+/g, " "); if (raw.trim()) out += "`" + raw.replace(/`/g, "'") + "`"; continue; }
    if (t === "A") { const href = safeHref(c.getAttribute("href")); out += href && inner.trim() ? `[${inner.trim()}](${href})` : inner; continue; }
    const bold = st.bold === false ? false : (t === "STRONG" || (t === "B" && st.bold !== false) || st.bold === true);
    const ital = t === "EM" || t === "I" || st.it;
    if ((bold || ital) && inner.trim()) {
      const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(inner), mark = (bold ? "**" : "") + (ital ? "*" : "");
      inner = m[1] + mark + m[2] + [...mark].reverse().join("") + m[3];
    }
    out += inner;
  }
  return out;
}

function table(n) {
  const rows = [...n.querySelectorAll("tr")].map((r) => [...r.children].filter((c) => /^T[DH]$/.test(c.tagName)).map((c) => inline(c).replace(/\n/g, " ").replace(/\|/g, "\\|").trim()));
  if (!rows.length) return "";
  const w = Math.max(...rows.map((r) => r.length)), pad = (r) => r.concat(Array(w - r.length).fill(""));
  return [pad(rows[0]), Array(w).fill("---"), ...rows.slice(1).map(pad)].map((r) => "| " + r.join(" | ") + " |").join("\n");
}

// block content: a list of Markdown blocks (joined by blank lines)
function blocks(n, depth = 0) {
  const out = [];
  let para = "";
  const flush = () => { const t = para.replace(/[ \t]+\n/g, "\n").replace(/\n{2,}/g, "\n").trim(); if (t) out.push(t); para = ""; };
  for (const c of n.childNodes) {
    if (c.nodeType === 3) { para += esc(c.nodeValue.replace(/\s+/g, " ")); continue; }
    if (c.nodeType !== 1 || SKIP.has(c.tagName)) continue;
    const t = c.tagName;
    if (/^H[1-6]$/.test(t)) { flush(); const s = inline(c).replace(/\n/g, " ").trim(); if (s) out.push("#".repeat(+t[1]) + " " + s.replace(/^\*\*(.*)\*\*$/, "$1")); }
    else if (t === "UL" || t === "OL") { flush(); const l = list(c, depth); if (l) out.push(l); }
    else if (t === "PRE") { flush(); out.push("```\n" + c.textContent.replace(/\n$/, "") + "\n```"); }
    else if (t === "BLOCKQUOTE") { flush(); const q = blocks(c, depth).join("\n\n"); if (q) out.push(q.split("\n").map((l) => "> " + l).join("\n")); }
    else if (t === "TABLE") { flush(); const tb = table(c); if (tb) out.push(tb); }
    else if (t === "HR") { flush(); out.push("---"); }
    else if (BLOCK.has(t) || t === "LI" || t === "BODY" || t === "HTML" || (t === "B" && styleOf(c).bold === false && c.querySelector("p,div,ul,ol,h1,h2,h3,table"))) { flush(); out.push(...blocks(c, depth)); }
    else para += inline({ childNodes: [c] });
  }
  flush();
  return out;
}

function list(n, depth) {
  const lines = [], ordered = n.tagName === "OL", pad = "  ".repeat(depth);
  let i = +(n.getAttribute("start") || 1);
  for (const li of n.children) {
    if (li.tagName === "UL" || li.tagName === "OL") { lines.push(list(li, depth + 1)); continue; }      // Google Docs nests lists as siblings
    if (li.tagName !== "LI") continue;
    const own = { childNodes: [...li.childNodes].filter((c) => !(c.nodeType === 1 && (c.tagName === "UL" || c.tagName === "OL"))) };
    const text = blocks(own, depth).join(" ").replace(/\n/g, " ").trim();
    lines.push(pad + (ordered ? `${i++}. ` : "- ") + text);
    for (const sub of li.children) if (sub.tagName === "UL" || sub.tagName === "OL") lines.push(list(sub, depth + 1));
  }
  return lines.filter(Boolean).join("\n");
}

export function htmlToMarkdown(html) {
  // event-handler attributes are dropped before parsing, so nothing in the paste can even try to run (the page's CSP would block it anyway)
  const clean = String(html || "").replace(/\s(on[a-z]+|srcset|src)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, "");
  const doc = new DOMParser().parseFromString(clean, "text/html");
  return blocks(doc.body).join("\n\n").replace(/ /g, " ").replace(/\n{3,}/g, "\n\n").trim();
}

// Attach to a textarea: a paste that carries formatting is inserted as Markdown at the cursor. Image pastes are left to other handlers.
export function richPaste(textarea) {
  textarea.addEventListener("paste", (ev) => {
    const cd = ev.clipboardData;
    if (!cd || ev.defaultPrevented || [...(cd.files || [])].some((f) => f.type.startsWith("image/"))) return;
    const html = cd.getData("text/html");
    if (!html || !/<(b|strong|i|em|a|h[1-6]|ul|ol|li|table|blockquote|pre|code|span[^>]*font-(weight|style))\b/i.test(html)) return;   // no formatting: let the browser paste plain text
    const mdText = htmlToMarkdown(html);
    if (!mdText) return;
    ev.preventDefault();
    textarea.setRangeText(mdText, textarea.selectionStart, textarea.selectionEnd, "end");
    textarea.dispatchEvent(new Event("input", { bubbles: true }));
  });
  return textarea;
}

// A drag bar under a textarea: drag it to make the box taller or shorter (mouse, pen or touch), or use the arrow keys on it; double-click resets.
// The height chosen is remembered in this browser under KEY (comment boxes share one, the AI-review note has its own) and used for the next box too.
export function growable(textarea, KEY = "prt-commentbox-h") {
  const min = 48;
  const saved = +localStorage.getItem(KEY);
  if (saved >= min) textarea.style.height = saved + "px";
  const grip = document.createElement("button");
  grip.type = "button"; grip.className = "growgrip"; grip.title = "Drag to resize the comment box (double-click to reset)";
  grip.setAttribute("aria-label", "Resize the comment box: drag, or use the up and down arrow keys");
  const set = (px) => { const h = Math.max(min, Math.round(px)); textarea.style.height = h + "px"; localStorage.setItem(KEY, String(h)); };
  grip.addEventListener("pointerdown", (ev) => {
    ev.preventDefault(); grip.setPointerCapture(ev.pointerId); grip.classList.add("dragging");
    const y0 = ev.clientY, h0 = textarea.getBoundingClientRect().height;
    const move = (e) => set(h0 + e.clientY - y0);
    const up = () => { grip.classList.remove("dragging"); grip.removeEventListener("pointermove", move); grip.removeEventListener("pointerup", up); grip.removeEventListener("pointercancel", up); };
    grip.addEventListener("pointermove", move); grip.addEventListener("pointerup", up); grip.addEventListener("pointercancel", up);
  });
  grip.addEventListener("keydown", (e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); set(textarea.getBoundingClientRect().height + (e.key === "ArrowDown" ? 40 : -40)); } });
  grip.addEventListener("dblclick", () => { textarea.style.height = ""; localStorage.removeItem(KEY); });
  const wrap = document.createElement("div"); wrap.className = "growwrap";
  wrap.append(textarea, grip);
  return wrap;
}
