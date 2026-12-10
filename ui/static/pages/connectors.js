// Connectors page: pick a connector, fill its inputs, save as a YAML config; or open an existing config.
import { h, qs } from "/app.js";

export async function render(root, api, arg = "") {
  const [connectors, configs] = await Promise.all([api.get("/api/connectors"), api.get("/api/configs")]);
  const byId = Object.fromEntries(connectors.map((c) => [c.id, c]));
  const state = { selected: null, name: "", values: {} };
  const left = h("div"), right = h("div", { class: "card" });
  root.append(h("div", { class: "cols" }, left, right));

  function pick(connectorId, name = "", values = {}) {
    Object.assign(state, { selected: connectorId, name, values });
    draw();
  }

  function drawLists() {
    left.replaceChildren(
      h("h2", {}, "Available connectors"),
      h("ul", { class: "list" }, connectors.map((c) =>
        h("li", {}, h("button", { "aria-pressed": state.selected === c.id && !state.name, onclick: () => pick(c.id) },
          c.title, h("div", { class: "small" }, `${c.id} · ${c.jurisdiction} · ${c.tier}`))))),
      h("h2", { class: "gap" }, "Configured"),
      configs.length
        ? h("ul", { class: "list" }, configs.map((c) =>
            h("li", {}, h("button", { "aria-pressed": state.name === c.name, onclick: () => pick(c.connector, c.name, { ...c.inputs }) },
              c.name, h("div", { class: "small" }, c.connector)))))
        : h("p", { class: "small" }, "None yet. Pick a connector to create one."));
  }

  function drawForm() {
    const c = byId[state.selected];
    if (!c) { right.replaceChildren(h("p", { class: "small" }, "Select a connector, or open a configured one.")); return; }
    const msg = h("div", { class: "msg", role: "status" });
    if (state.flash) { msg.className = "msg ok"; msg.textContent = state.flash; state.flash = ""; }
    const nameInput = h("input", { id: "cfg-name", value: state.name, placeholder: "e.g. board-2025", autocomplete: "off" });
    const fields = (c.inputs || []).map((i) => {
      const type = i.type === "date" ? "date" : i.type === "integer" ? "number" : "text";
      const input = h("input", { id: "in-" + i.name, type, value: state.values[i.name] ?? "", autocomplete: "off" });
      input.addEventListener("input", () => (state.values[i.name] = input.value));
      return [h("label", { for: "in-" + i.name, class: i.required ? "req" : "" }, i.name), input, i.note ? h("div", { class: "small" }, i.note) : ""];
    });
    const save = h("button", { class: "primary", onclick: async () => {
      msg.className = "msg"; msg.textContent = "";
      const name = nameInput.value.trim();
      try {
        const saved = await api.put("/api/configs/" + encodeURIComponent(name), { connector: c.id, inputs: state.values });
        const i = configs.findIndex((x) => x.name === saved.name);
        i >= 0 ? (configs[i] = saved) : configs.push(saved);
        state.name = saved.name;
        state.flash = `Saved config/connectors/${saved.name}.yaml`;
        draw();
      } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
    } }, "Save config");
    right.replaceChildren(
      h("h2", {}, c.title),
      h("p", { class: "small" }, `${c.id} · ${c.jurisdiction} · source tier ${c.tier} · ${c.rate_limit || "no rate limit stated"}`),
      c.sensitivity === "restricted" ? h("div", { class: "notice" }, "Restricted connector. ", c.terms_note) : (c.terms_note ? h("p", { class: "small" }, c.terms_note) : ""),
      h("label", { for: "cfg-name", class: "req" }, "Config name"), nameInput,
      h("div", { class: "small" }, "Saved as config/connectors/<name>.yaml in the case workspace. Secrets are never stored."),
      h("h2", { class: "gap" }, "Inputs"), ...fields.flat(Infinity), save, msg,
      runPanel(c),
      h("h2", { class: "gap" }, "Emits"),
      h("pre", {}, JSON.stringify(c.emits, null, 1)));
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
    const fmt = (j) => j.status === "done" ? `done: ${j.result.ev_id}, ${j.result.facts} facts, ${j.result.board_notes ?? 0} board notes`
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
      h("p", { class: "small" }, `Runs ${name}.yaml now, saves a new evidence item, and updates the database. Real connectors contact the source site.`),
      c.sensitivity === "restricted" ? h("label", { class: "check", for: "accept-terms" }, accept, "I have read the restricted-connector terms above and accept them.") : "",
      run, out, history);
    refreshHistory();
    return box;
  }

  function draw() { drawLists(); drawForm(); }
  draw();
  // deep link: #connectors/<connector id> or #connectors/<config name>
  const cfg = configs.find((x) => x.name === arg);
  if (cfg) pick(cfg.connector, cfg.name, { ...cfg.inputs });
  else if (byId[arg]) pick(arg);
}
