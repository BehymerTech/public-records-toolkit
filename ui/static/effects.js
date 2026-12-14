// Appearance choices kept per browser (Settings > Appearance), like the theme. First: how a Triage card leaves the list when it is marked complete. A per-browser choice (Settings > Appearance), kept in localStorage like the theme.
export const EFFECTS = { fade: "Fade out", crt: "Old TV switching off", slide: "Slide away", none: "None (just remove it)" };
const MS = { fade: 250, crt: 560, slide: 300, none: 0 };
const KEY = "prt-remove-effect";

export const removeEffect = () => { const v = localStorage.getItem(KEY); return v in EFFECTS ? v : "fade"; };
export const setRemoveEffect = (v) => localStorage.setItem(KEY, v in EFFECTS ? v : "fade");

// Play the chosen effect on `el`; resolves when it has finished (at once for "none", or when the system asks for reduced motion).
export function leave(el, effect = removeEffect()) {
  const reduced = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const ms = reduced ? 0 : MS[effect] ?? 250;
  if (!ms) return Promise.resolve();
  el.classList.add("leave-" + effect);
  return new Promise((r) => setTimeout(r, ms));
}

// Card (page) width as a share of the window: 75 to 95% in 5% steps, default 90%. theme-init.js applies it before the first paint.
export const WIDTHS = [75, 80, 85, 90, 95];
const WKEY = "prt-card-width";
export const cardWidth = () => { const v = parseInt(localStorage.getItem(WKEY), 10); return WIDTHS.includes(v) ? v : 90; };
export function setCardWidth(v) {
  v = WIDTHS.includes(+v) ? +v : 90;
  localStorage.setItem(WKEY, String(v));
  document.documentElement.style.setProperty("--page-width", v + "vw");
  return v;
}
