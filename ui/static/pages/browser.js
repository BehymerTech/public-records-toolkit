// Collect > Browser capture: set up and run the browser service (Docker + Browsertrix Crawler) that captures pages needing a login. No terminal needed.
import { h } from "/app.js";
import { ask } from "/ask.js";
import { icon } from "/icons.js";

export async function render(root, api) {
  const msg = h("p", { class: "msg", role: "status" }), say = (t, ok) => { msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = t; };
  const box = h("div");
  root.append(h("p", { class: "small" }, "Pages on Facebook, Instagram, LinkedIn, X and similar sites show nothing without a login. Sign in to a site once here; the toolkit then captures those pages itself (a full web archive with the page text) whenever the plain web capture is refused. The saved login stays on this computer, outside the case folder."), box, msg);
  let timer = null, last = "";
  // Redraw only when something changed. A redraw rebuilds the sign-in window (it would reload and flash every few seconds), so a poll that finds the same state only updates the minutes left.
  const draw = async (force = true) => {
    let s;
    try { s = await api.get("/api/browser"); } catch (e) { say(e.message, false); return; }
    const sig = JSON.stringify([s.docker, s.build.state, s.profiles, s.login.running, s.login.ready, s.settings]);
    if (!force && sig === last && box.firstChild) { const m = box.querySelector("[data-minutes]"); if (m) m.textContent = s.login.minutes_left; }
    else { last = sig; paint(s); }
    clearTimeout(timer);
    if (s.build.state === "building" || s.login.running) timer = setTimeout(() => { if (box.isConnected) draw(false); }, s.login.running && !s.login.ready ? 1500 : 4000);
  };
  const paint = (s) => {
    box.replaceChildren(setupCard(s), s.login.running ? loginSession(s) : "", loginsCard(s), settingsCard(s));
  };
  const act = async (fn, ok) => { say("Working…", true); try { const r = await fn(); say(typeof ok === "function" ? ok(r) : ok, true); } catch (e) { say(e.message, false); } await draw(); };

  function setupCard(s) {
    const d = s.docker, b = s.build, card = h("div", { class: "card gap" }, h("h2", {}, "Service"));
    const badge = (t, c) => h("span", { class: "badge " + c }, t);
    card.append(h("p", {}, "Docker: ", d.installed ? (d.running ? badge("running", "complete") : badge("not reachable", "new")) : badge("not installed", "new"), "  Browser image: ", d.image ? badge("built", "complete") : badge("not built", "pending")));
    if (d.problem && !(d.installed && d.running && !d.image)) card.append(h("p", { class: "notice" }, d.problem));
    if (d.installed && d.running && !d.image || b.state === "failed") {
      const go = h("button", { class: "primary", type: "button", disabled: b.state === "building" }, b.state === "building" ? "Building… (a few minutes, see Logs)" : "Build the browser image");
      go.addEventListener("click", () => act(() => api.post("/api/browser/build", {}), "Build started. Progress is in Settings > Logs."));
      card.append(go, b.state === "failed" ? h("p", { class: "msg err" }, "The last build failed: " + b.message) : "");
    }
    return card;
  }

  function loginsCard(s) {
    const card = h("div", { class: "card gap" }, h("h2", {}, "Saved logins"));
    if (!s.docker.image) { card.append(h("p", { class: "small" }, "Build the browser image first.")); return card; }
    card.append(s.profiles.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Site", "Saved", "Last test", ""].map((t) => h("th", {}, t)))), h("tbody", {}, s.profiles.map((p) => {
      const test = h("button", { class: "secondary", type: "button" }, "Test"), del = h("button", { class: "secondary", type: "button" }, "Delete"), renew = h("button", { class: "secondary", type: "button" }, "Sign in again");
      test.addEventListener("click", () => act(() => api.post("/api/browser/test", { name: p.name, url: p.url || "https://www." + p.name + ".com/" }), (r) => r.works ? p.name + ": the saved login works." : p.name + ": the login does not work (" + r.reason + "). Sign in again."));
      del.addEventListener("click", async () => { if (await ask(`Delete the saved login for ${p.name}?`, { text: "You will need to sign in again.", ok: "Delete", tone: "no" })) act(() => api.del("/api/browser/profiles/" + p.name), "Deleted."); });
      renew.addEventListener("click", () => startLogin(p.name, p.url));
      return h("tr", {}, h("td", {}, p.name), h("td", {}, p.saved), h("td", {}, p.tested ? (p.works ? "works " : "FAILED ") + p.tested : "not tested"), h("td", {}, test, " ", renew, " ", del));
    }))) : h("p", { class: "small" }, "No saved logins yet."));
    if (s.login.running) { card.append(h("p", { class: "small" }, "A sign-in is open above.")); return card; }
    const site = h("input", { size: 14, value: "facebook", "aria-label": "Name of the site" }), url = h("input", { size: 36, value: "https://www.facebook.com/", "aria-label": "Sign-in address" });
    const go = h("button", { class: "primary", type: "button" }, "Sign in…");
    go.addEventListener("click", () => startLogin(site.value, url.value));
    card.append(h("h3", {}, "Add a login"), h("p", { class: "small" }, "Name it after the site in lower case (facebook, instagram, linkedin, x, tiktok): the toolkit picks the login by the site's name. A dedicated investigative account is safer than a personal one."), h("label", {}, "Site ", site), " ", h("label", {}, "Address ", url), " ", go);
    return card;
  }

  function startLogin(name, url) { return act(() => api.post("/api/browser/login/start", { name, url }), "The sign-in browser is open below."); }

  // The sign-in window: a card of its own, the full width of the page, tall, with a full-screen button (the window scales to fit).
  function loginSession(s) {
    const set = s.settings, host = location.hostname, local = host === "localhost" || host === "127.0.0.1";
    const card = h("div", { class: "card gap" }, h("h2", {}, "Sign in now"));
    const save = h("button", { class: "primary", type: "button" }, "Save this login"), stop = h("button", { class: "secondary", type: "button" }, "Close without saving"), full = h("button", { class: "secondary", type: "button" }, "Full screen"), reload = h("button", { class: "secondary", type: "button", title: "Reload the sign-in window only", "aria-label": "Reload the sign-in window" }, icon("refresh"));
    save.addEventListener("click", () => act(() => api.post("/api/browser/login/save", {}), "Login saved."));
    stop.addEventListener("click", () => act(() => api.post("/api/browser/login/stop", {}), "Closed."));
    card.append(h("p", {}, "Sign in to the site in the window below (it runs in a container on the server, not in your browser). When you are signed in, click ", h("strong", {}, "Save this login"), ". About ", h("span", { "data-minutes": "" }, String(s.login.minutes_left)), " minutes left."), h("p", {}, save, " ", stop, " ", full, " ", reload));
    if (set.local_only && !local) {
      card.append(h("p", { class: "notice" }, "The sign-in browser is limited to this computer, but you opened the toolkit from another one. Open the toolkit as http://localhost:" + location.port + " on the server, or turn on \u201cAllow the sign-in browser on the local network\u201d under Setup and start again."));
      full.hidden = true; reload.hidden = true;
      return card;
    }
    if (!s.login.ready) { card.append(h("p", { class: "notice", role: "status" }, "Starting the sign-in browser… this takes a few seconds.")); full.hidden = true; reload.hidden = true; return card; }     // the window is added once the browser answers (an early load stays blank)
    const frame = h("iframe", { src: `http://${host}:${set.port}/vnc/?host=${host}&port=${set.vnc_port}&password=vncpassw0rd!&autoconnect=true&resize=scale`, allow: "fullscreen; clipboard-read; clipboard-write", allowfullscreen: "", title: "Sign-in browser", class: "signin-frame" });
    const holder = h("div", { class: "signin-holder" }, frame);
    reload.addEventListener("click", () => { const u = new URL(frame.src); u.searchParams.set("r", Date.now()); frame.src = u.toString(); });      // only the window: the page, the timer and the login stay as they are
    full.addEventListener("click", () => { const el = holder; (el.requestFullscreen || el.webkitRequestFullscreen).call(el); });
    card.append(holder, h("p", { class: "small" }, "Press Esc to leave full screen."));
    return card;
  }

  function settingsCard(s) {
    const set = s.settings, card = h("div", { class: "card gap" }, h("h2", {}, "Setup"));
    const lan = h("input", { type: "checkbox", id: "bt-lan" }); lan.checked = !set.local_only;
    const mins = h("input", { type: "number", min: 1, max: 240, value: set.profile_minutes, class: "w5", "aria-label": "Minutes" });
    const home = h("input", { size: 50, value: set.home, "aria-label": "Folder" }), image = h("input", { size: 20, value: set.image, "aria-label": "Image name" });
    const bt = h("input", { type: "number", min: 10, value: set.behavior_timeout, class: "w6", "aria-label": "Scroll seconds" }), tt = h("input", { type: "number", min: 60, value: set.timeout, class: "w6", "aria-label": "Capture seconds" });
    const pl = h("input", { type: "number", min: 10, value: set.page_load, class: "w6", "aria-label": "Page load seconds" });
    const save = h("button", { class: "primary", type: "button" }, "Save setup");
    save.addEventListener("click", () => act(() => api.put("/api/browser/settings", { local_only: !lan.checked, profile_minutes: +mins.value, home: home.value, image: image.value, behavior_timeout: +bt.value, page_load: +pl.value, timeout: +tt.value }), "Setup saved."));
    card.append(h("div", {}, lan, h("label", { for: "bt-lan" }, " Allow the sign-in browser on the local network"), h("p", { class: "small" }, "Off (recommended): only this computer can open it. On: anyone on your network who can reach this server can open it while a sign-in is running. It has no password of its own, so it closes by itself after the time below.")),
      h("p", {}, h("label", {}, "Close an open sign-in after ", mins, " minutes")),
      h("p", {}, h("label", {}, "Saved logins and captures are kept in ", home)),
      h("p", {}, h("label", {}, "Docker image ", image), " ", h("label", {}, "Wait for a page to load up to ", pl, " s"), " ", h("label", {}, "Scroll up to ", bt, " s"), " ", h("label", {}, "Whole capture up to ", tt, " s")),
      h("p", { class: "small" }, "A page counts as loaded when the browser says so; signed-in sites such as LinkedIn keep loading in the background, so the capture does not wait for them to go quiet. If a page is still loading at the limit, what has arrived is kept."), save);
    return card;
  }
  await draw();
}
