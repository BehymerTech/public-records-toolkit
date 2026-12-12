// The Capture form, shared by every place that starts the web capture workflow (Workflows page, a person, business or social account).
// It runs the tool-web-capture connector once with the address typed here, waits for it, and reports what happened. Nothing else is stored in the page.
import { h } from "/app.js";

export function captureForm(api, { entityId = "", url = "", note = "", onDone = () => {} } = {}) {
  const input = h("input", { type: "url", size: 54, value: url, placeholder: "https://…", "aria-label": "Web address to capture", autocomplete: "off" });
  const title = h("input", { size: 28, placeholder: "label (optional)", "aria-label": "Label for the evidence item" });
  const go = h("button", { class: "primary", type: "button" }, entityId ? "Capture now" : "Capture and process"), msg = h("p", { class: "msg", role: "status" });
  go.addEventListener("click", async () => {
    const u = input.value.trim();
    if (!u) { msg.className = "msg err"; msg.textContent = "Enter the web address first."; return; }
    go.disabled = true; msg.className = "msg"; msg.textContent = "Capturing… this can take up to a minute while the page loads.";
    try {
      const job = await api.post("/api/runs", { connector: "tool-web-capture", inputs: { url: u, ...(entityId ? { entity_id: entityId } : {}), ...(title.value.trim() ? { title: title.value.trim() } : {}) } });
      for (let i = 0; i < 240; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        const j = await api.get("/api/runs/" + job.id);
        if (j.status === "done") { const r = j.result || {}; msg.className = r.warning ? "msg err" : "msg"; msg.textContent = r.summary || "Done."; onDone(r); go.disabled = false; return; }
        if (j.status === "error") throw new Error(j.error || "the capture failed");
      }
      msg.textContent = "Still working: check Workflows for the result.";
    } catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
    go.disabled = false;
  });
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") go.click(); });
  return h("div", {}, h("div", {}, input, " ", title, " ", go), note ? h("p", { class: "small" }, note) : "", msg);
}
