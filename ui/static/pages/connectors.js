// Connectors page: pick a connector, fill its inputs, save as a YAML config; or open an existing config.
import { h, qs } from "/app.js";

export async function render(root, api, arg = "") {
  const [connectors, configs] = await Promise.all([api.get("/api/connectors"), api.get("/api/configs")]);
  const byId = Object.fromEntries(connectors.map((c) => [c.id, c]));
  const state = { selected: null, name: "", values: {}, schedule: "manual", at: "", creds: {} };
  const tokens = await api.get("/api/secrets").catch(() => []);
  const sched = Object.fromEntries((await api.get("/api/schedule")).map((x) => [x.name, x]));
  const left = h("div"), right = h("div", { class: "card" });
  root.append(h("div", { class: "cols" }, left, right));

  function pick(connectorId, name = "", values = {}, schedule = "manual", at = "") {
    if (!name) for (const i of (connectors.find((c) => c.id === connectorId)?.inputs || [])) if (i.since_last_run && !values[i.name]) values[i.name] = "{last_run}";      // new configs only read what is new
    Object.assign(state, { selected: connectorId, name, values, schedule, at, creds: {} });
    draw();
  }

  function drawLists() {
    const alts = connectors.filter((c) => c.alternative_to);
    left.replaceChildren(
      h("h2", {}, "Configured"),
      configs.length
        ? h("ul", { class: "list" }, configs.map((c) =>
            h("li", {}, h("button", { "aria-pressed": state.name === c.name, onclick: () => pick(c.connector, c.name, { ...c.inputs }, c.schedule, c.at || "") },
              c.name, h("div", { class: "small" }, `${c.connector} · ${c.schedule || "manual"}${sched[c.name]?.due ? " · due" : ""}`)))))
        : h("p", { class: "small" }, "None yet. Pick a connector to create one."),
      h("h2", { class: "gap" }, "Available connectors"),
      h("ul", { class: "list" }, connectors.filter((c) => !c.alternative_to).map(item)),
      alts.length ? h("details", { class: "gap alternatives", open: alts.some((c) => c.id === state.selected) }, h("summary", {}, `Alternatives (${alts.length}): other ways to get the same data`),
        h("ul", { class: "list" }, alts.map(item))) : "");
  }
  // One connector in the list: its title, what to use it for, and its id. An alternative says which connector it can stand in for.
  function item(c) {
    return h("li", {}, h("button", { "aria-pressed": state.selected === c.id && !state.name, onclick: () => pick(c.id) },
      c.title, c.purpose ? h("div", { class: "small purpose" }, c.purpose) : "",
      h("div", { class: "small" }, `${c.id} · ${c.jurisdiction} · ${c.tier}`, c.alternative_to ? ` · alternative to ${byId[c.alternative_to]?.title.split(",")[0] || c.alternative_to}` : "")));
  }

  function drawForm() {
    const c = byId[state.selected];
    if (!c) { right.replaceChildren(h("p", { class: "small" }, "Select a connector, or open a configured one.")); return; }
    const msg = h("div", { class: "msg", role: "status" });
    if (state.flash) { msg.className = "msg ok"; msg.textContent = state.flash; state.flash = ""; }
    const nameInput = h("input", { id: "cfg-name", value: state.name, placeholder: "e.g. board-2025", autocomplete: "off" });
    const fields = (c.inputs || []).map((i) => {
      const type = i.type === "integer" ? "number" : "text";             // dates are text so a relative date such as {today-30d} can be typed
      const input = i.type === "text" ? h("textarea", { id: "in-" + i.name, rows: 6, autocomplete: "off", spellcheck: "false" }, state.values[i.name] ?? "")
        : h("input", { id: "in-" + i.name, type, value: state.values[i.name] ?? "", autocomplete: "off", placeholder: i.type === "date" ? (i.since_last_run ? "{last_run}, YYYY-MM-DD or {today-30d}" : "YYYY-MM-DD or {today-30d}") : "" });
      input.addEventListener("input", () => (state.values[i.name] = input.value));
      if (i.type === "text") {                                          // a long list of queries: fill the width and grow with the text
        const grow = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight + 2, 640) + "px"; };
        input.addEventListener("input", grow); requestAnimationFrame(grow); setTimeout(grow, 150);
      }
      const lr = i.since_last_run ? h("div", { class: "small sincenote" }, h("strong", {}, "Only what is new: "),
        "type ", h("code", {}, "{last_run}"), " to read from the date of this saved config's last successful run. The first run (and any one-off Run, which has no history) looks back as the note says; a failed run does not move the date. Type a date, or something like ",
        h("code", {}, "{today-30d}"), ", to choose the window yourself. ", state.name && sched[state.name]?.last_ok ? `This config last succeeded ${String(sched[state.name].last_ok).slice(0, 10)}, so ${String(state.values[i.name] || "").trim() === "{last_run}" ? "its next run reads from that date" : "it uses the value above instead"}.` : state.name ? "It has no successful run yet." : "") : "";
      return [h("label", { for: "in-" + i.name, class: i.required ? "req" : "" }, i.name), input, i.note ? h("div", { class: "small" }, i.note) : "", lr];
    });
    // Passwords that belong to this config (connector `credentials`, such as a Nextcloud app password): typed here, stored in the case's private
    // secrets folder, never in the config file and never shown again; an empty box keeps the stored one.
    const credSet = configs.find((x) => x.name === state.name)?.credentials_set || [];
    const credFields = (c.credentials || []).map((cr) => {
      const has = credSet.includes(cr.name);
      const box = h("input", { id: "cred-" + cr.name, type: "password", autocomplete: "new-password", value: state.creds[cr.name] || "", placeholder: has ? "set: leave empty to keep it" : "" });
      box.addEventListener("input", () => (state.creds[cr.name] = box.value));
      const clear = has ? h("button", { type: "button", onclick: async () => {
        try {
          const r = await api.del("/api/configs/" + encodeURIComponent(state.name) + "/credentials/" + cr.name);
          const i = configs.findIndex((x) => x.name === state.name); if (i >= 0) configs[i].credentials_set = r.credentials_set;
          state.flash = `${cr.label} removed from ${state.name}`; draw();
        } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
      } }, "Remove") : "";
      return [h("label", { for: "cred-" + cr.name, class: cr.required ? "req" : "" }, cr.label), box, " ", clear,
        h("div", { class: has ? "small" : "notice" }, has ? "Stored with this config only. " : cr.required ? "Not set: this config does not run until it is entered. " : "Not set (optional). ",
          cr.help_url ? h("a", { href: cr.help_url, target: "_blank", rel: "noopener" }, "How to get one") : "")];
    });
    const pol = c.polling || { recommended: "weekly", minimum: "daily" }, order = ["manual", "monthly", "weekly", "daily"].concat(pol.minimum === "often" ? ["often"] : []);   // "often" only for a job that reads your own storage
    const atInput = h("input", { id: "cfg-at", type: "time", value: state.at || "", "aria-label": "Time of day for a daily run" });
    atInput.addEventListener("change", () => (state.at = atInput.value));
    const atRow = h("div", { class: "small", hidden: state.schedule !== "daily" }, h("label", { for: "cfg-at" }, "At (this computer's time, leave empty for any time)"), " ", atInput);
    const scheduleSel = h("select", { id: "cfg-schedule" }, order.map((v) => h("option", { value: v, selected: v === state.schedule, disabled: c.sensitivity === "restricted" && v !== "manual" || order.indexOf(v) > order.indexOf(pol.minimum) },
      (v === "manual" ? "Manual (only when I press Run)" : v === "often" ? "Every few minutes (each check, about every 10 minutes)" : v[0].toUpperCase() + v.slice(1)) + (v !== "manual" && v === pol.recommended ? " (recommended)" : ""))));
    scheduleSel.addEventListener("change", () => { state.schedule = scheduleSel.value; atRow.hidden = scheduleSel.value !== "daily"; if (scheduleSel.value !== "daily") { state.at = ""; atInput.value = ""; } });
    const st = sched[state.name];
    const save = h("button", { class: "primary", onclick: async () => {
      msg.className = "msg"; msg.textContent = "";
      const name = nameInput.value.trim();
      try {
        const saved = await api.put("/api/configs/" + encodeURIComponent(name), { connector: c.id, inputs: state.values, schedule: state.schedule, at: state.at, credentials: state.creds });
        state.creds = {};
        const i = configs.findIndex((x) => x.name === saved.name);
        i >= 0 ? (configs[i] = saved) : configs.push(saved);
        state.name = saved.name;
        state.flash = `Saved config/connectors/${saved.name}.yaml`;
        draw();
      } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
    } }, "Save config");
    if (c.kind === "manual") { right.replaceChildren(...manualPanel(c, nameInput, fields, save, msg)); return; }
    right.replaceChildren(
      h("h2", {}, c.title), c.purpose ? h("p", { class: "purpose" }, c.purpose) : "", c.alternative_to ? h("p", { class: "notice" }, `An alternative to ${byId[c.alternative_to]?.title || c.alternative_to}: same kind of data, a different way of getting it. Use it if that one is unavailable.`) : "",
      h("p", { class: "small" }, `${c.id} · ${c.jurisdiction} · source tier ${c.tier} · ${c.rate_limit || "no rate limit stated"}`),
      ...(c.secrets || []).map((sx) => { const t = tokens.find((x) => x.name === sx.name); return h("div", { class: t && t.set ? "small" : "notice" },
        `${sx.label}: ${t && t.set ? "set" : sx.required ? "not set; runs wait until you enter it" : "not set (optional)"}. `, h("a", { href: "#settings" }, "Settings, API tokens")); }),
      c.sensitivity === "restricted" ? h("div", { class: "notice" }, "Restricted connector. ", c.terms_note) : (c.terms_note ? h("p", { class: "small" }, c.terms_note) : ""),
      h("label", { for: "cfg-name", class: "req" }, "Config name"), nameInput,
      h("div", { class: "small" }, "Saved as config/connectors/<name>.yaml in the case workspace. Passwords and tokens are never stored in it."),
      h("h2", { class: "gap" }, "Inputs"), ...fields.flat(Infinity),
      credFields.length ? h("h2", { class: "gap" }, "Password") : "", ...credFields.flat(Infinity),
      state.name && configs.some((x) => x.name === state.name) ? "" : onceRun(c),                       // a saved config has its own Run below: two run buttons for one search is confusing
      h("h2", { class: "gap" }, "How often"), h("label", { for: "cfg-schedule" }, "Run automatically"), scheduleSel, atRow,
      h("div", { class: "small" }, c.sensitivity === "restricted" ? "Restricted connectors are never run automatically." : pol.minimum === "often" ? "Runs while the server is up. Every few minutes: checks that find nothing new are not added to the run history; anything pulled is filed through the dropbox straight away." : `Runs while the server is up; this source should be asked no more often than ${pol.minimum}. Use relative dates (for example from {today-30d}, to {today+90d}) so each run asks for a current window.`),
      st && st.schedule !== "manual" ? h("div", { class: "small" }, st.blocked ? "Not scheduled: " + st.blocked : `Last run: ${st.last_run ? st.last_run.replace("T", " ").replace("Z", " UTC") + " (" + st.last_status + ")" : "never"}. Next: ${st.next_due ? st.next_due.replace("T", " ").replace("Z", " UTC") : "-"}${st.due ? " (due now)" : ""}.`) : "",
      st && st.last_status === "error" ? h("div", { class: "msg err" }, "Last run failed: " + st.last_error) : "",
      save, msg,
      runPanel(c),
      h("h2", { class: "gap" }, "Emits"),
      h("pre", {}, JSON.stringify(c.emits, null, 1)));
  }

  // A manual connector: exact steps to capture the record by hand, then upload what was saved; the dropbox pipeline does the rest.
  function manualPanel(c, nameInput, fields, save, msg) {
    const today = new Date().toISOString().slice(0, 10);
    const fill = (t, blank) => t.replace(/\{(\w+)\}/g, (all, k) => k === "date" ? today : (state.values[k] || (blank ? "" : `<${k}>`)));
    const fileBase = (t) => fill(t, true).replace(/[^\w.\- ]+/g, "_").replace(/-{2,}/g, "-").replace(/-\./g, ".").replace(/[-_ ]+$/g, "");
    const m = c.manual, steps = h("ol", { class: "manualsteps" });
    const given = () => m.url_input ? String(state.values[m.url_input] || "").trim() : "";
    const linkTo = m.url_input ? (/^https:\/\/[^\s]+$/.test(given()) ? given() : "") : m.url;
    const showSteps = () => steps.replaceChildren(...m.steps.map((s) => h("li", {}, fill(s))));
    showSteps();
    for (const f of fields) for (const el of f) if (el && el.tagName === "INPUT") el.addEventListener("input", showSteps);
    const fileInput = h("input", { type: "file", id: "man-file", accept: (m.accepts || []).map((x) => "." + x).join(",") });
    const up = h("button", { class: "primary" }, "Upload to the dropbox"), note = h("div", { class: "msg", role: "status" });
    up.addEventListener("click", async () => {
      const f = fileInput.files[0];
      note.className = "msg"; note.textContent = "";
      if (!f) { note.className = "msg err"; note.textContent = "Choose the file you saved first."; return; }
      up.disabled = true;
      const ref = Object.entries(state.values).filter(([, v]) => v).map(([k, v]) => `${k}: ${v}`).join("; ");
      const name = m.save_as ? fileBase(m.save_as) + (f.name.includes(".") ? "." + f.name.split(".").pop().toLowerCase() : "") : f.name;
      try {
        const r = await fetch("/api/dropbox" + qs({ name, connector: c.id, ref, src: m.url_input ? given() : "" }), { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
        const d = await r.json();
        if (!r.ok) throw new Error(d.error || r.statusText);
        note.className = "msg ok"; note.textContent = `Uploaded as ${d.stored}. It is being read now; follow it on the Collect page.`; fileInput.value = "";
      } catch (e) { note.className = "msg err"; note.textContent = e.message; }
      up.disabled = false;
    });
    return [h("h2", {}, c.title),
      h("p", { class: "small" }, `${c.id} · ${c.jurisdiction} · source tier ${c.tier} · captured by hand`),
      c.sensitivity === "restricted" ? h("div", { class: "notice" }, "Restricted source. Read the terms below before you capture anything.") : "",
      h("div", { class: "notice" }, "Why this one is manual: " + m.why_manual),
      c.terms_note ? h("p", { class: "small" }, c.terms_note) : "",
      ...(fields.length ? [h("h2", { class: "gap" }, "What are you looking for?"), ...fields.flat(Infinity)] : []),
      h("h2", { class: "gap" }, "Steps"), h("p", {}, linkTo ? h("a", { href: linkTo, target: "_blank", rel: "noopener noreferrer" }, "Open the source site") : h("span", { class: "small" }, m.url_input ? `Enter the ${m.url_input.replace(/_/g, " ")} above (https://…) to get the link. ` : ""), " " + (m.url_note || "")), steps,
      m.save_as ? h("p", { class: "small" }, "Save the file as: ", h("code", {}, fileBase(m.save_as) + "." + ((m.accepts || ["pdf"])[0]))) : "",
      h("h2", { class: "gap" }, "Upload what you saved"), h("p", { class: "small" }, "PDFs, screenshots and text files are read automatically (OCR if needed), kept unchanged as evidence, and tagged with where you captured them."),
      fileInput, " ", up, note,
      h("h2", { class: "gap" }, "Remember this search"), h("label", { for: "cfg-name" }, "Config name (optional)"), nameInput, save, msg];
  }

  // One-time search: run the connector with the inputs as typed, save nothing. For connectors that need no setup (no hand capture, no missing token).
  function onceRun(c) {
    const box = h("div", { class: "runbox" });
    if (c.once_blocked) { box.append(h("div", { class: "small" }, "Run once is not available: " + c.once_blocked + ".")); return box; }
    const out = h("div", { class: "msg", role: "status" });
    const accept = h("input", { type: "checkbox", id: "once-accept" });
    const go = h("button", { class: "primary", type: "button", title: "Run with the inputs above now, without saving a config" }, "Run once");
    const fmt = (j) => j.status === "done" ? (j.result.summary ? `done: ${j.result.summary}` : `done: evidence ${j.result.ev_id}, ${j.result.facts} facts added.`) : j.status === "error" ? "failed: " + j.error : j.status + "…";
    async function poll(id) {
      while (box.isConnected) {
        const j = await api.get("/api/runs/" + id);
        out.className = "msg" + (j.status === "error" ? " err" : j.status === "done" ? " ok" : ""); out.textContent = fmt(j);
        if (j.status === "done" && j.result && j.result.ev_id) out.append(" ", h("a", { href: "#evidence/" + j.result.ev_id }, "Open the evidence"));
        if (j.status === "done" || j.status === "error") { go.disabled = false; return; }
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    go.addEventListener("click", async () => {
      out.className = "msg"; out.textContent = "";
      if (c.sensitivity === "restricted" && !accept.checked) { out.className = "msg err"; out.textContent = "Accept the terms above to run a restricted connector."; return; }
      go.disabled = true;
      try { const j = await api.post("/api/runs", { connector: c.id, inputs: state.values, accept_restricted: accept.checked }); out.textContent = "queued…"; poll(j.id); }
      catch (e) { go.disabled = false; out.className = "msg err"; out.textContent = e.message; }
    });
    box.append(c.sensitivity === "restricted" ? h("label", { class: "check", for: "once-accept" }, accept, "I have read the restricted-connector terms and accept them.") : "", go, " ",
      h("span", { class: "small" }, "Searches now with the inputs above and records the result as evidence. Nothing is saved or scheduled; use Save config for that."), out);
    return box;
  }

  // Run panel: only for a saved config. Starts a background run, polls until it finishes, lists recent runs.
  function runPanel(c) {
    const box = h("div", { class: "runbox" });
    if (!state.name || !configs.some((x) => x.name === state.name)) {
      box.append(h("h2", {}, "Run"), h("p", { class: "small" }, "Save the config first, then run it here."));
      return box;
    }
    const name = state.name;
    const out = h("div", { class: "msg", role: "status" });
    const history = h("ul", { class: "runs" });
    const accept = h("input", { type: "checkbox", id: "accept-terms" });
    const run = h("button", { class: "primary" }, "Run now");
    const fmt = (j) => j.status === "done" ? (j.result.summary ? `done: ${j.result.summary}` : `done: ${j.result.ev_id}, ${j.result.facts} facts, ${j.result.board_notes ?? 0} board notes`)
      : j.status === "error" ? "failed: " + j.error : j.status + "…";
    const stamp = (j) => (j.finished || j.started || "").replace("T", " ").replace("Z", " UTC");
    async function refreshHistory() {
      const runs = await api.get("/api/runs" + qs({ config: name }));
      history.replaceChildren(...runs.slice(0, 5).map((j) => h("li", {}, `${stamp(j)}: ${fmt(j)}`)));
    }
    async function poll(id) {
      while (box.isConnected) {
        const j = await api.get("/api/runs/" + id);
        out.className = "msg" + (j.status === "error" ? " err" : j.status === "done" ? " ok" : "");
        out.textContent = fmt(j);
        if (j.status === "done" || j.status === "error") { run.disabled = false; refreshHistory(); return; }
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    run.addEventListener("click", async () => {
      out.className = "msg"; out.textContent = "";
      if (c.sensitivity === "restricted" && !accept.checked) { out.className = "msg err"; out.textContent = "Accept the terms above to run a restricted connector."; return; }
      run.disabled = true;
      try { const j = await api.post("/api/runs", { config: name, accept_restricted: accept.checked }); out.textContent = "queued…"; poll(j.id); }
      catch (e) { run.disabled = false; out.className = "msg err"; out.textContent = e.message; }
    });
    box.append(h("h2", {}, "Run"),
      h("p", { class: "small" }, `Runs the saved ${name}.yaml now (save any change to the inputs first), saves a new evidence item, and updates the database. Real connectors contact the source site.`),
      c.sensitivity === "restricted" ? h("label", { class: "check", for: "accept-terms" }, accept, "I have read the restricted-connector terms above and accept them.") : "",
      run, out, history);
    refreshHistory();
    return box;
  }

  function draw() { drawLists(); drawForm(); }
  draw();
  // deep link: #connectors/<connector id> or #connectors/<config name>
  const cfg = configs.find((x) => x.name === arg);
  if (cfg) pick(cfg.connector, cfg.name, { ...cfg.inputs }, cfg.schedule, cfg.at || "");
  else if (byId[arg]) pick(arg);
}
