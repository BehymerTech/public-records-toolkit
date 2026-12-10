// Theme picker: lists themes from themes.json, applies data-theme on <html>, remembers the choice in localStorage.
export async function mountThemePicker(slot, h) {
  const themes = await (await fetch("/themes.json")).json();
  const current = document.documentElement.getAttribute("data-theme");
  const select = h("select", { id: "theme-select", "aria-label": "Theme" },
    themes.map((t) => h("option", { value: t.id, selected: t.id === current }, t.label)));
  select.addEventListener("change", () => {
    document.documentElement.setAttribute("data-theme", select.value);
    try { localStorage.setItem("prt-theme", select.value); } catch (e) { /* private mode: keep for this tab only */ }
  });
  slot.replaceChildren(h("label", { for: "theme-select", class: "theme" }, "Theme", select));
}
