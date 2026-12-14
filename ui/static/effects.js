// How a Triage card leaves the list when it is marked complete. A per-browser choice (Settings > Appearance), kept in localStorage like the theme.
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
