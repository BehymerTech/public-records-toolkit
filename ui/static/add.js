// The one way to add things (docs/contracts/ui-conventions.md): a button and a fold-out that both carry the plus sign, and the picker that ties something to an entity.
import { h, qs } from "/app.js";
import { icon } from "/icons.js";

// addBtn("Add rule") does the adding; kind is primary, secondary (default) or link (small, inside a table row or text).
export function addBtn(label, kind = "secondary", attrs = {}) {
  return h("button", { type: "button", class: kind + " addbtn", ...attrs }, icon("plus", 18), h("span", {}, label));
}
// addPanel("Add a finding", form) opens the form for adding; the plus turns into a cross while it is open.
export function addPanel(label, ...kids) {
  return h("details", { class: "addpanel" }, h("summary", { class: "addbtn" }, icon("plus", 18), h("span", {}, label)), h("div", { class: "addbody" }, kids));
}

// Choose one entity by searching, or add it when the case does not hold it yet. Returns {el, get(), clear()}; get() is {id, name, type} or null.
// opts: label (what it is for), types (only these), initial ({id, name}), create (offer to add a new entity), onChange(chosen).
export function entityPicker(api, { label = "Entity", types = null, initial = null, create = false, onChange = () => {} } = {}) {
  let chosen = initial, timer, seq = 0;
  const shown = h("div", { class: "picked" }), hits = h("ul", { class: "pickhits", hidden: true });
  const q = h("input", { type: "search", placeholder: "search by name or ID", "aria-label": `${label}: search the case`, autocomplete: "off" });
  const set = (x) => { chosen = x; hits.hidden = true; hits.replaceChildren(); q.value = ""; draw(); onChange(x); };
  function draw() {
    if (!chosen) { shown.replaceChildren(h("span", { class: "small" }, "None chosen.")); return; }
    const rm = h("button", { class: "link", type: "button", "aria-label": "Remove " + chosen.name }, "remove");
    rm.addEventListener("click", () => set(null));
    shown.replaceChildren(h("a", { href: "#entities/" + chosen.id }, chosen.name), chosen.type ? h("span", { class: "small" }, ` ${chosen.type}`) : "", " ", rm);
  }
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const v = q.value.trim(), mine = ++seq;
      if (v.length < 2) { hits.hidden = true; return; }
      const found = await Promise.all((types || [""]).map((t) => api.get("/api/entities" + qs({ q: v, type: t, limit: 8, sort: "match" })).then((d) => d.rows || []).catch(() => [])));
      if (mine !== seq) return;
      const rows = found.flat().slice(0, 12);
      hits.replaceChildren(...rows.map((r) => {
        const b = h("button", { type: "button" }, h("span", {}, r.name), h("span", { class: "small" }, [r.type, r.state_id].filter(Boolean).join(" · ")));
        b.addEventListener("click", () => set({ id: r.id, name: r.name, type: r.type }));
        return h("li", {}, b);
      }), rows.length ? "" : h("li", { class: "small" }, "Nothing in the case matches."));
      hits.hidden = false;
    }, 250);
  });
  const el = h("div", { class: "entpick" }, shown, q, hits);
  if (create) {
    const panel = addPanel("Add a new entity");
    panel.addEventListener("toggle", async () => {                                  // the same form as on the Entities page, loaded when first opened
      if (!panel.open || panel.dataset.got) return;
      panel.dataset.got = "1";
      const { addEntityForm } = await import("/pages/entities.js");
      panel.lastChild.append(addEntityForm(api, (r) => { set({ id: r.id, name: r.name }); panel.open = false; }));
    });
    el.append(panel);
  }
  draw();
  return { el, get: () => chosen, clear: () => set(null) };
}
