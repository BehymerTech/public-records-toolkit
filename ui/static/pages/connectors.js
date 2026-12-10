// Connectors page: pick a connector, fill its inputs, save as a YAML config; or open an existing config.
import { h } from "/app.js";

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
        msg.className = "msg ok"; msg.textContent = `Saved config/connectors/${saved.name}.yaml`;
        drawLists();
      } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
    } }, "Save config");
    right.replaceChildren(
      h("h2", {}, c.title),
      h("p", { class: "small" }, `${c.id} · ${c.jurisdiction} · source tier ${c.tier} · ${c.rate_limit || "no rate limit stated"}`),
      c.sensitivity === "restricted" ? h("div", { class: "notice" }, "Restricted connector. ", c.terms_note) : (c.terms_note ? h("p", { class: "small" }, c.terms_note) : ""),
      h("label", { for: "cfg-name", class: "req" }, "Config name"), nameInput,
      h("div", { class: "small" }, "Saved as config/connectors/<name>.yaml in the case workspace. Secrets are never stored."),
      h("h2", { class: "gap" }, "Inputs"), ...fields.flat(Infinity), save, msg,
      h("h2", { class: "gap" }, "Emits"),
      h("pre", {}, JSON.stringify(c.emits, null, 1)));
  }

  function draw() { drawLists(); drawForm(); }
  draw();
  // deep link: #connectors/<connector id> or #connectors/<config name>
  const cfg = configs.find((x) => x.name === arg);
  if (cfg) pick(cfg.connector, cfg.name, { ...cfg.inputs });
  else if (byId[arg]) pick(arg);
}
