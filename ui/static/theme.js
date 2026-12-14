// Themes: the built-in palettes (themes.json, themes.css) and about 1,300 more from the Gogh terminal colour schemes (themes-gogh.json,
// made by tools/import_gogh_themes.py). A built-in theme is a data-theme attribute; a Gogh theme sets the same tokens inline on <html>
// and keeps a copy in localStorage (prt-theme-vars) so theme-init.js can paint it before the page loads. The header picker lists the
// built-in themes, the Gogh theme in use if there is one, and "More themes…", which opens the searchable list under Settings > Appearance.
const VARS_KEY = "prt-theme-vars";
let goghList = null;

export async function goghThemes() {
  if (!goghList) goghList = (await (await fetch("/themes-gogh.json")).json()).themes;
  return goghList;
}

function clearInline(root) {
  for (const p of [...root.style]) if (p.startsWith("--") && p !== "--page-width") root.style.removeProperty(p);
  root.style.removeProperty("color-scheme");
}

// t: a built-in theme {id} or a Gogh theme {id, label, scheme, vars}
export function applyTheme(t) {
  const root = document.documentElement;
  clearInline(root);
  if (t.vars) {
    for (const [k, v] of Object.entries(t.vars)) root.style.setProperty("--" + k, v);
    root.style.setProperty("color-scheme", t.scheme);
  }
  root.setAttribute("data-theme", t.id);
  try {
    localStorage.setItem("prt-theme", t.id);
    if (t.vars) localStorage.setItem(VARS_KEY, JSON.stringify({ id: t.id, label: t.label, scheme: t.scheme, vars: t.vars }));
    else localStorage.removeItem(VARS_KEY);
  } catch (e) { /* private mode: keep for this tab only */ }
  window.dispatchEvent(new CustomEvent("prt-theme", { detail: t }));
}

function cachedGogh() {
  try { return JSON.parse(localStorage.getItem(VARS_KEY) || "null"); } catch (e) { return null; }
}

export async function mountThemePicker(slot, h) {
  const themes = await (await fetch("/themes.json")).json();
  const root = document.documentElement;
  // A Gogh theme asked for (?theme=gogh-… or a saved choice) but not painted by theme-init: load it now.
  const pending = root.getAttribute("data-theme-pending");
  if (pending) {
    root.removeAttribute("data-theme-pending");
    const t = (await goghThemes()).find((x) => x.id === pending);
    if (t) applyTheme(t);
  }
  const draw = () => {
    const current = root.getAttribute("data-theme"), g = current && current.startsWith("gogh-") ? cachedGogh() : null;
    const select = h("select", { id: "theme-select", "aria-label": "Theme" },
      h("optgroup", { label: "Built-in" }, themes.map((t) => h("option", { value: t.id, selected: t.id === current }, t.label))),
      h("optgroup", { label: "Gogh themes" }, g && g.id === current ? h("option", { value: g.id, selected: true }, g.label) : "",
        h("option", { value: "__more" }, "More themes…")));
    select.addEventListener("change", () => {
      if (select.value === "__more") { location.hash = "#settings/themes"; draw(); return; }
      if (select.value.startsWith("gogh-")) return;
      applyTheme({ id: select.value });
    });
    slot.replaceChildren(h("label", { for: "theme-select", class: "theme" }, "Theme", select));
  };
  draw();
  window.addEventListener("prt-theme", draw);
}

// Settings > Appearance > More themes: search the Gogh themes by name or author, filter dark or light, see swatches, click to use.
export async function mountGoghBrowser(slot, h) {
  const SHOW = 60;
  const q = h("input", { type: "search", id: "gogh-q", placeholder: "name or author, e.g. dracula, nord, gruvbox", autocomplete: "off" });
  const kind = h("select", { id: "gogh-kind", "aria-label": "Dark or light" }, [["", "Dark and light"], ["dark", "Dark"], ["light", "Light"]].map(([v, t]) => h("option", { value: v }, t)));
  const count = h("p", { class: "small", role: "status" }, "Loading themes…");
  const list = h("div", { class: "goghlist" });
  slot.replaceChildren(h("div", { class: "gogh-filters" }, h("label", { for: "gogh-q" }, "Search"), q, kind), count, list);
  let all;
  try { all = await goghThemes(); } catch (e) { count.textContent = "Could not load the theme list."; return; }
  // Colours go through the CSSOM (el.style), not a style="" attribute: the page's Content-Security-Policy blocks inline style attributes.
  const paint = (el, props) => { for (const [k, v] of Object.entries(props)) if (v) el.style.setProperty(k, v); return el; };
  const sw = (c, title) => paint(h("span", { class: "sw", title }), { background: c });
  const draw = () => {
    const needle = q.value.trim().toLowerCase(), current = document.documentElement.getAttribute("data-theme");
    const hits = all.filter((t) => (!kind.value || t.scheme === kind.value) && (!needle || t.label.toLowerCase().includes(needle) || t.author.toLowerCase().includes(needle)));
    count.textContent = `${hits.length.toLocaleString()} of ${all.length.toLocaleString()} themes` + (hits.length > SHOW ? `; showing the first ${SHOW}, search to narrow` : "");
    list.replaceChildren(...hits.slice(0, SHOW).map((t) => {
      const v = t.vars;
      const b = h("button", { type: "button", class: "goghrow" + (t.id === current ? " on" : ""), "aria-pressed": String(t.id === current), "data-id": t.id },
        h("span", { class: "gname" }, t.label), paint(h("span", { class: "gmeta" }, t.scheme + (t.author ? " · " + t.author : "")), { color: v.muted }),
        h("span", { class: "sws" }, sw(v.surface, "surface"), sw(v.accent, "accent"), sw(v.ok, "ok"), sw(v.warn, "warn"), sw(v.err, "error")));
      paint(b, { background: v.bg, color: v.fg, "border-color": v.line });
      b.addEventListener("click", () => { applyTheme(t); draw(); });
      return b;
    }));
  };
  q.addEventListener("input", draw); kind.addEventListener("change", draw);
  draw();
}
