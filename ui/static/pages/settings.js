// Settings: what is running, and a restart button that needs no terminal and no root password.
import { h, tabs } from "/app.js";

const fmtUp = (s) => s < 90 ? `${s} seconds` : s < 5400 ? `${Math.round(s / 60)} minutes` : s < 172800 ? `${(s / 3600).toFixed(1)} hours` : `${Math.round(s / 86400)} days`;

export async function render(root, api, arg = "") {
  const sub = arg === "activity", body = h("div");
  root.append(h("h2", {}, "Settings"), tabs("#settings", [["", "Server and tokens"], ["activity", "Activity Log"]], sub ? "activity" : "", "Settings sections"), body);
  if (sub) { const m = await import("/pages/activity.js"); return m.render(body, api); }
  return renderMain(body, api);
}

async function renderMain(root, api) {
  const s = await api.get("/api/settings");
  const row = (k, v) => [h("dt", {}, k), h("dd", {}, v)];
  const msg = h("p", { class: "msg", role: "status" });
  const restart = h("button", { class: "primary", disabled: !s.restart_enabled }, "Restart the server");
  const sure = h("button", { class: "primary" }, "Yes, restart now"), cancel = h("button", { class: "secondary" }, "Cancel");
  const confirm = h("div", { hidden: true }, h("p", { class: "notice" }, "The page will be unavailable for a few seconds. Anything in progress in this page is lost; saved data is not affected."), sure, " ", cancel);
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
    h("div", { class: "card gap" }, h("h2", {}, "Other settings"),
      h("ul", { class: "runs" }, h("li", {}, "Theme: the picker in the page header."), h("li", {}, h("a", { href: "#workflows/connectors" }, "Connector schedules"), ": set on each saved connector."),
        h("li", {}, "Server options (port, allowed host names, scheduler on or off) are set when it starts: see Run at boot in the ", h("a", { href: "#help" }, "README"), "."))));
}
