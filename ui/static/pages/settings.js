// Settings: what is running, and a restart button that needs no terminal and no root password.
import { h, tabs } from "/app.js";
import { addBtn } from "/add.js";
import { mountGoghBrowser } from "/theme.js";
import { EFFECTS, removeEffect, setRemoveEffect, leave, WIDTHS, cardWidth, setCardWidth, CRT_MS, crtMs, setCrtMs } from "/effects.js";

const fmtUp = (s) => s < 90 ? `${s} seconds` : s < 5400 ? `${Math.round(s / 60)} minutes` : s < 172800 ? `${(s / 3600).toFixed(1)} hours` : `${Math.round(s / 86400)} days`;

export async function render(root, api, arg = "") {
  const tab = ["users", "themes", "notifications", "address"].includes(arg) ? arg : ["activity", "logs", "logs/raw", "logs/failing"].includes(arg) ? "logs" : "", body = h("div");
  root.append(h("h2", {}, "Settings"), tabs("#settings", [["", "Server and tokens"], ["notifications", "Notifications"], ["address", "Site address"], ["users", "Users"], ["themes", "Themes"], ["logs", "Logs"]], tab, "Settings sections"), body);
  if (tab === "notifications") return (await import("/pages/notifications.js")).settingsTab(body, api);
  if (tab === "address") return (await import("/pages/siteaddress.js")).siteTab(body, api);
  if (tab === "users") return usersTab(body, api);
  if (tab === "themes") return themesTab(body);
  if (tab === "logs") return logsTab(body, api, arg === "logs/raw", arg === "logs/failing");
  return renderMain(body, api);
}

// One Logs tab: what ran (connectors, workflows) as a table by default; the raw log files behind a switch, for troubleshooting.
async function logsTab(root, api, raw, failing) {
  const sw = h("p", { class: "small reflegend" }, raw ? h("a", { href: "#settings/logs" }, "← What ran (activity)") : "Showing what ran. ", raw ? " · showing the raw log files" : h("a", { href: "#settings/logs/raw", id: "raw-logs" }, "Show the raw log files instead"));
  const body = h("div"); root.append(sw, body);
  const m = await import(raw ? "/pages/logs.js" : "/pages/activity.js");
  return m.render(body, api, failing ? "still-failing" : "");
}

async function renderMain(root, api) {
  const s = await api.get("/api/settings");
  const row = (k, v) => [h("dt", {}, k), h("dd", {}, v)];
  const msg = h("p", { class: "msg", role: "status" });
  const restart = h("button", { class: "primary", disabled: !s.restart_enabled }, "Restart the server");
  const sure = h("button", { class: "primary" }, "Yes, restart now"), cancel = h("button", { class: "secondary" }, "Cancel");
  const confirm = h("div", { hidden: true }, h("p", { class: "notice" }, "The page will be unavailable for a few seconds. Anything in progress in this page is lost; saved data is not affected."), h("div", { class: "btnrow" }, sure, cancel));
  restart.addEventListener("click", () => { confirm.hidden = false; restart.hidden = true; });
  cancel.addEventListener("click", () => { confirm.hidden = true; restart.hidden = false; });
  sure.addEventListener("click", async () => {
    msg.className = "msg"; msg.textContent = "";
    try { await api.post("/api/settings/restart", {}); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; confirm.hidden = true; restart.hidden = false; return; }
    confirm.hidden = true; msg.textContent = "Restarting…";
    const started = s.started;
    for (let i = 0; i < 60; i++) {                                           // wait for the new process, then reload to pick up new page code
      await new Promise((r) => setTimeout(r, 1000));
      try { const n = await fetch("/api/settings").then((r) => r.json()); if (n.started && n.started !== started || n.uptime_seconds < 5) { location.reload(); return; } } catch { /* still down */ }
    }
    msg.className = "msg err"; msg.textContent = "The server did not come back within a minute. Check it from a terminal: systemctl status public-records-toolkit-ui";
  });
  const tokens = await api.get("/api/secrets");
  const tokenCard = h("div", { class: "card gap" }, h("h2", {}, "API tokens"),
    h("p", { class: "small" }, "Some sources need a free account token. Paste it here and it is stored on this computer in the case's secrets folder (readable only by you), given only to the connectors that use it, and never shown again, saved in a connector, backed up or sent anywhere else. To replace one, paste a new value; to remove one, press Clear."),
    ...(tokens.length ? tokens.map((t) => {
      const input = h("input", { type: "password", autocomplete: "off", spellcheck: "false", id: "tok-" + t.name, "aria-label": t.label, placeholder: t.set ? "set (paste a new value to replace it)" : "paste token here" });
      const note = h("span", { class: "small", role: "status" });
      const save = h("button", { class: "primary" }, "Save"), clr = h("button", { class: "secondary", disabled: t.source !== "stored" }, "Clear");
      save.addEventListener("click", async () => {
        if (!input.value.trim()) { note.textContent = "Paste a token first."; return; }
        try { await api.put("/api/secrets/" + t.name, { value: input.value.trim() }); input.value = ""; note.textContent = "Saved. It takes effect on the next run."; clr.disabled = false; input.placeholder = "set (paste a new value to replace it)"; status.textContent = "set (stored)"; }
        catch (e) { note.textContent = e.message; }
      });
      clr.addEventListener("click", async () => { try { await api.del("/api/secrets/" + t.name); note.textContent = "Cleared."; clr.disabled = true; status.textContent = "not set"; } catch (e) { note.textContent = e.message; } });
      const status = h("strong", {}, t.set ? `set (${t.source})` : "not set");
      return h("div", { class: "gap" }, h("label", { for: "tok-" + t.name }, t.label), " ", status,
        h("div", { class: "small" }, "Used by " + t.used_by.join(", ") + ". ", t.help_url ? h("a", { href: t.help_url, target: "_blank", rel: "noopener noreferrer" }, "Get a token") : ""),
        h("div", {}, input, " ", save, " ", clr, " ", note));
    }) : [h("p", { class: "small" }, "No installed connector needs a token.")]));
  root.append(    h("div", { class: "card" }, h("h2", {}, "Server"),
      h("dl", { class: "kv" }, ...row("Version", `${s.commit || "unknown"}${s.branch ? " on " + s.branch : ""}${s.last_commit ? " (" + s.last_commit + ")" : ""}`),
        ...row("Source code", s.repo_url ? h("a", { href: s.repo_url, target: "_blank", rel: "noopener noreferrer" }, s.repo_url) : "not a git checkout"),
        ...row("Running for", fmtUp(s.uptime_seconds) + ` (since ${s.started})`), ...row("Started by", s.managed_by), ...row("Python", s.python),
        ...row("Case folder", s.case_dir), ...row("Scheduled connector runs", s.scheduler ? `on, checked every ${s.scheduler_minutes} minutes (see Connectors)` : "off"),
        ...row("Accepted host names", s.hosts.join(", ")))),
    tokenCard,
    h("div", { class: "card gap" }, h("h2", {}, "Restart"),
      h("p", { class: "small" }, "Restarts the server process in place after you update the code or change settings. It needs no terminal and no password: the server starts a fresh copy of itself. It first checks that the new code loads, and it waits if a connector is mid-run."),
      s.restart_enabled ? "" : h("p", { class: "notice" }, "Restart is turned off on this server (PRT_ALLOW_RESTART=0)."),
      restart, confirm, msg),
    appearanceCard(),
    h("div", { class: "card gap" }, h("h2", {}, "Other settings"),
      h("ul", { class: "runs" }, h("li", {}, "Theme: the picker in the page header; about 1,300 more under ", h("a", { href: "#settings/themes" }, "Themes"), "."), h("li", {}, h("a", { href: "#workflows/connectors" }, "Connector schedules"), ": set on each saved connector."),
        h("li", {}, "The site's name and HTTPS: ", h("a", { href: "#settings/address" }, "Site address"), ". Other server options (port, scheduler on or off) are set when it starts: see Run at boot in the ", h("a", { href: "#help" }, "README"), "."))));
}

// Appearance, for this browser only (like the theme): how a Triage card leaves the list when it is marked complete, with a preview.
function appearanceCard() {
  const sel = h("select", { id: "fx-remove" }, Object.entries(EFFECTS).map(([k, v]) => h("option", { value: k, selected: k === removeEffect() }, v)));
  const stage = h("div", { class: "fxstage" });
  const preview = async () => {
    const card = h("div", { class: "fxcard" }, h("span", { class: "badge complete" }, "Done"), " A sample Triage task");
    stage.replaceChildren(card);
    await new Promise((r) => setTimeout(r, 350));
    await leave(card, sel.value); card.style.visibility = "hidden";
    setTimeout(() => stage.replaceChildren(), 400);
  };
  // how long the old-TV effect takes: a slider, shown only when that effect is chosen; previews when let go
  const dur = h("input", { type: "range", id: "fx-crt-ms", min: CRT_MS.min, max: CRT_MS.max, step: CRT_MS.step, value: crtMs(), "aria-describedby": "fx-crt-out" });
  const out = h("output", { id: "fx-crt-out", for: "fx-crt-ms" });
  const show = () => { out.textContent = `${(dur.value / 1000).toFixed(2)} s${+dur.value === CRT_MS.def ? " (default)" : ""}`; };
  const reset = h("button", { type: "button", class: "secondary" }, "Default");
  const durRow = h("div", { class: "fxdur" }, h("label", { for: "fx-crt-ms" }, "Duration"), dur, out, reset);
  const toggle = () => { durRow.hidden = sel.value !== "crt"; };
  dur.addEventListener("input", () => { setCrtMs(dur.value); show(); });
  dur.addEventListener("change", preview);
  reset.addEventListener("click", () => { dur.value = setCrtMs(CRT_MS.def); show(); preview(); });
  show(); toggle();
  sel.addEventListener("change", () => { setRemoveEffect(sel.value); toggle(); preview(); });
  const again = h("button", { type: "button", class: "secondary" }, "Preview");
  again.addEventListener("click", preview);
  // card width: how much of the window the pages use, applied at once
  const width = h("select", { id: "fx-width" }, WIDTHS.map((v) => h("option", { value: v, selected: v === cardWidth() }, `${v}%${v === 90 ? " (default)" : ""}`)));
  width.addEventListener("change", () => setCardWidth(width.value));
  return h("div", { class: "card gap" }, h("h2", {}, "Appearance"),
    h("p", { class: "small" }, "Saved in this browser only, like the theme. If your system asks for reduced motion, cards are removed without an effect."),
    h("label", { for: "fx-width" }, "Card width (share of the window the pages use)"), h("div", {}, width),
    h("p", { class: "small" }, "Pages never get narrower than 1,120 pixels, so on a small screen this changes little. The timeline, boards and connections pages always use the full width."),
    h("label", { for: "fx-remove" }, "When a Triage card is marked complete"), h("div", {}, sel, " ", again), durRow, stage);
}

// Themes: the Gogh terminal colour schemes, searchable, with swatches; a click applies one in this browser (like the header picker).
function themesTab(root) {
  const slot = h("div");
  root.append(h("div", { class: "card gap" }, h("h2", {}, "More themes"),
    h("p", { class: "small" }, "Colour schemes from ", h("a", { href: "https://github.com/Gogh-Co/Gogh", target: "_blank", rel: "noopener" }, "Gogh"),
      " (MIT licence), turned into toolkit themes. Colours were nudged where needed so text stays readable (WCAG AA). Click one to use it; it is saved in this browser only. The built-in themes stay in the header picker."),
    slot));
  mountGoghBrowser(slot, h);
}

async function usersTab(root, api) {
  const me = (await fetch("/api/auth/me").then((r) => r.json())).user, msg = h("p", { class: "msg", role: "status" });
  const say = (t, ok) => { msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = t; };
  const mine = h("div", { class: "card gap" }, h("h2", {}, "Your password"));
  if (me) {
    const cur = h("input", { type: "password", id: "pw-cur", autocomplete: "current-password" }), nw = h("input", { type: "password", id: "pw-new", autocomplete: "new-password" }), go = h("button", { class: "primary" }, "Change password");
    go.addEventListener("click", async () => { try { await api.post("/api/auth/password", { current: cur.value, new: nw.value }); cur.value = nw.value = ""; say("Password changed.", true); } catch (e) { say(e.message); } });
    mine.append(h("label", { for: "pw-cur" }, "Current password"), cur, h("label", { for: "pw-new" }, "New password (10+ characters)"), nw, h("div", {}, go));
  } else mine.append(h("p", { class: "small" }, "Not signed in: login is not set up yet. Reload the page to create the first account."));
  root.append(msg, mine);
  if (!me || me.role !== "admin") return root.append(h("p", { class: "small" }, "Only administrators manage accounts."));
  const list = h("div", { class: "card gap" });
  async function load() {
    const rows = await api.get("/api/users");
    list.replaceChildren(h("h2", {}, "Accounts"), h("table", {}, h("thead", {}, h("tr", {}, ["User", "Name", "Role", "Status", ""].map((t) => h("th", {}, t)))), h("tbody", {}, rows.map((u) => {
      const role = h("select", { "aria-label": "Role of " + u.username }, ["admin", "investigator", "viewer"].map((r) => h("option", { value: r, selected: r === u.role }, r)));
      role.addEventListener("change", async () => { try { await api.put("/api/users/" + u.username, { role: role.value }); say("Saved.", true); } catch (e) { say(e.message); load(); } });
      const dis = h("button", { class: "link", type: "button" }, u.disabled ? "enable" : "disable");
      dis.addEventListener("click", async () => { try { await api.put("/api/users/" + u.username, { disabled: !u.disabled }); load(); } catch (e) { say(e.message); } });
      const rst = h("button", { class: "link", type: "button" }, "set password");
      rst.addEventListener("click", async () => { const p = prompt("New password for " + u.username + " (10+ characters)"); if (!p) return; try { await api.put("/api/users/" + u.username, { password: p }); say("Password set; " + u.username + " is signed out everywhere.", true); } catch (e) { say(e.message); } });
      return h("tr", {}, h("td", {}, u.username), h("td", {}, u.display), h("td", {}, role), h("td", {}, u.disabled ? "disabled" : "active"), h("td", {}, dis, " ", rst));
    }))));
  }
  const un = h("input", { id: "nu-name" }), dn = h("input", { id: "nu-disp" }), pw = h("input", { id: "nu-pw", type: "password", autocomplete: "new-password" });
  const rl = h("select", { id: "nu-role" }, ["investigator", "admin", "viewer"].map((r) => h("option", { value: r }, r))), add = addBtn("Add user", "primary");
  add.addEventListener("click", async () => { try { await api.post("/api/users", { username: un.value, display: dn.value, password: pw.value, role: rl.value }); un.value = dn.value = pw.value = ""; say("Added.", true); load(); } catch (e) { say(e.message); } });
  root.append(list, h("div", { class: "card gap" }, h("h2", {}, "Add a user"), h("label", { for: "nu-name" }, "Username"), un, h("label", { for: "nu-disp" }, "Name shown"), dn, h("label", { for: "nu-pw" }, "Password (10+ characters)"), pw, h("label", { for: "nu-role" }, "Role"), rl,
    h("p", { class: "small" }, "Administrators manage accounts; investigators read and change the case; viewers can only read."), add));
  load();
}
