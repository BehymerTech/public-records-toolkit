// Read aloud: a speaker button beside long text (a record's description and AI narrative, an evidence summary, an AI write-up, a help page) plays
// it with the voice model on the server (datastore/tts.py: Kokoro, CPU only, nothing leaves the machine). The text is split into parts on the server;
// the first part plays as soon as it is made and the next is made while one plays. One player for the whole page, in a bar at the bottom:
// pause, skip, stop, the voice and the speed. The voice and speed are kept per browser.
import { h, api } from "/app.js";
import { icon } from "/icons.js";

const VKEY = "prt-tts-voice", SKEY = "prt-tts-speed";
let info = null, infoAt = 0;
const state = { parts: [], i: 0, audio: null, btn: null, token: 0, getText: null, title: "" };
let bar = null;

async function status() {
  if (!info || Date.now() - infoAt > 60000) { info = await api.get("/api/tts").catch(() => ({ ready: false, problem: "read-aloud is not available" })); infoAt = Date.now(); }
  return info;
}
const voice = () => localStorage.getItem(VKEY) || (info && info.default) || "af_heart";
const speed = () => parseFloat(localStorage.getItem(SKEY)) || 1;

function setBtn(b, playing) {
  if (!b) return;
  b.classList.toggle("speaking", playing);
  b.setAttribute("aria-pressed", playing ? "true" : "false");
  b.title = playing ? "Stop reading" : b.dataset.label;
}

function stop() {
  state.token++;
  if (state.audio) { state.audio.pause(); state.audio.src = ""; }
  state.audio = null; state.parts = []; state.i = 0;
  setBtn(state.btn, false); state.btn = null;
  if (bar) bar.hidden = true;
}

function ensureBar() {
  if (bar) return bar;
  const vs = h("select", { "aria-label": "Voice" }), sp = h("select", { "aria-label": "Speed" });
  for (const v of info.voices) vs.append(h("option", { value: v.id }, v.label));
  for (const s of info.speeds) sp.append(h("option", { value: String(s) }, `${s}×`));
  vs.value = voice(); sp.value = String(speed());
  const pause = h("button", { type: "button", class: "secondary", title: "Pause" }, icon("pause", 16));
  const skip = h("button", { type: "button", class: "secondary", title: "Next part" }, icon("skip", 16));
  const end = h("button", { type: "button", class: "secondary", title: "Stop" }, icon("stop", 16));
  const where = h("span", { class: "small", role: "status" });
  pause.addEventListener("click", () => {
    const a = state.audio; if (!a) return;
    if (a.paused) { a.play(); pause.replaceChildren(icon("pause", 16)); pause.title = "Pause"; }
    else { a.pause(); pause.replaceChildren(icon("play", 16)); pause.title = "Resume"; }
  });
  skip.addEventListener("click", () => { if (state.audio) { state.audio.pause(); next(state.token, state.i + 1); } });
  end.addEventListener("click", stop);
  const restart = () => { if (state.getText) { const b = state.btn, g = state.getText, t = state.title, at = state.i; start(b, g, t, at); } };
  vs.addEventListener("change", () => { localStorage.setItem(VKEY, vs.value); restart(); });          // the new voice from the part being read
  sp.addEventListener("change", () => { localStorage.setItem(SKEY, sp.value); restart(); });
  bar = h("div", { class: "ttsbar", role: "region", "aria-label": "Read aloud", hidden: true },
    icon("speaker", 16), h("span", { class: "ttstitle" }), where, pause, skip, end, vs, sp);
  bar.where = where; bar.pause = pause;
  document.body.append(bar);
  return bar;
}

function say(text) { if (bar) bar.where.textContent = text; }

async function next(token, i) {
  if (token !== state.token) return;
  if (i >= state.parts.length) { stop(); return; }
  state.i = i;
  say(`making part ${i + 1} of ${state.parts.length}…`);
  const a = new Audio(`/api/tts/audio/${state.parts[i].id}`);
  a.preload = "auto";
  state.audio = a;
  a.addEventListener("canplay", () => { if (token === state.token) say(state.parts.length > 1 ? `part ${i + 1} of ${state.parts.length}` : ""); }, { once: true });
  a.addEventListener("ended", () => next(token, i + 1));
  a.addEventListener("error", () => { if (token === state.token) { say("this part could not be made; skipping"); setTimeout(() => next(token, i + 1), 1200); } });
  bar.pause.replaceChildren(icon("pause", 16));
  try { await a.play(); } catch (e) { if (token === state.token && e.name !== "AbortError") say(e.message || String(e)); }
  if (i + 1 < state.parts.length) fetch(`/api/tts/audio/${state.parts[i + 1].id}`).catch(() => {});   // make the next part while this one plays
}

// Pointing at (or tabbing to) a speaker button starts making the first part, so it is usually ready by the click. The plan is remembered per text,
// voice and speed; the server keeps the audio.
const plans = new Map();
function planFor(text) {
  const key = JSON.stringify([text, voice(), speed()]);
  if (!plans.has(key)) {
    const p = api.post("/api/tts/prepare", { text, voice: voice(), speed: speed() });
    p.catch(() => plans.delete(key));
    plans.set(key, p);
    if (plans.size > 30) plans.delete(plans.keys().next().value);
  }
  return plans.get(key);
}
async function warmUp(getText) {
  const s = await status();
  if (!s.ready) return;
  const text = String(getText() || "").trim();
  if (!text) return;
  try { const r = await planFor(text); fetch(`/api/tts/audio/${r.parts[0].id}`).catch(() => {}); } catch (e) { /* shown when pressed */ }
}

async function start(btn, getText, title, from = 0) {
  stop();
  const token = state.token, text = String(getText() || "").trim();
  if (!text) return;
  state.btn = btn; state.getText = getText; state.title = title; setBtn(btn, true);
  ensureBar(); bar.hidden = false; bar.querySelector(".ttstitle").textContent = title || "";
  say("preparing…");
  try {
    const r = await planFor(text);
    if (token !== state.token) return;
    state.parts = r.parts;
    next(token, Math.min(from, r.parts.length - 1));
  } catch (e) { if (token === state.token) { say(e.message || String(e)); setBtn(btn, false); } }
}

// A speaker button. getText: the text to read (called when pressed, so it reads what the page shows then); title: what the bar says is playing.
export function speakButton(getText, title = "", label = "Read aloud") {
  const b = h("button", { type: "button", class: "link speakbtn", "aria-pressed": "false", "data-label": label, title: label }, icon("speaker", 16));
  status().then((s) => { if (!s.ready) { b.disabled = true; b.title = "Read aloud is off: " + s.problem; } });
  let warmed = false;
  const warm = () => { if (!warmed && state.btn !== b) { warmed = true; warmUp(getText); } };
  b.addEventListener("pointerenter", warm); b.addEventListener("focus", warm);
  b.addEventListener("click", async () => {
    if (state.btn === b) { stop(); return; }
    const s = await status();
    if (!s.ready) { b.title = s.problem; return; }
    start(b, getText, title);
  });
  return b;
}

// Plain text of a rendered element (what a person sees), for pages whose source is not at hand.
export const textOf = (el) => (el && (el.innerText || el.textContent) || "").trim();

window.addEventListener("hashchange", stop);                 // leaving the page stops reading
