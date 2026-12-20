// The Capture form, shared by every place that starts the web capture workflow (Collect page, a person, business or social account).
// It runs the tool-web-capture connector once with the address typed here, waits for it, and reports what happened. Nothing else is stored in the page.
import { h } from "/app.js";

// How a capture works, said the same way everywhere the form appears. `extra` adds what is particular to that place.
export const CAPTURE_HOW = "An ordinary page is saved as a readable copy and filed like a dropped file: duplicates caught, text extracted, names it mentions noted, a review task opened. " +
  "A page that needs a login (Facebook, Instagram, LinkedIn and the like) is captured by the browser service with the login saved on Collect > Browser capture: a full recording (.wacz) with its text. " +
  "No saved login for that site yet: nothing is filed and a CAP- task in Triage says to sign in there first. A login form, an empty or an error page is never filed. " +
  "A video's page (YouTube, Vimeo) saves the recording itself: it is downloaded, transcribed on this machine and filed as a recording, which can take several minutes.";

export function captureForm(api, { entityId = "", url = "", note = "", onDone = () => {}, onStart = () => {} } = {}) {
  const input = h("input", { type: "url", size: 54, value: url, placeholder: "https://…", "aria-label": "Web address to capture", autocomplete: "off" });
  const title = h("input", { size: 28, placeholder: "label (optional)", "aria-label": "Label for the evidence item" });
  const go = h("button", { class: "primary", type: "button" }, entityId ? "Capture now" : "Capture and process"), msg = h("p", { class: "msg", role: "status" });
  go.addEventListener("click", async () => {
    const u = input.value.trim();
    if (!u) { msg.className = "msg err"; msg.textContent = "Enter the web address first."; return; }
    go.disabled = true; msg.className = "msg"; msg.textContent = "Capturing… this can take up to a minute while the page loads.";
    try {
      const job = await api.post("/api/runs", { connector: "tool-web-capture", inputs: { url: u, ...(entityId ? { entity_id: entityId } : {}), ...(title.value.trim() ? { title: title.value.trim() } : {}) } });
      onStart(job);
      for (let i = 0; i < 240; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        const j = await api.get("/api/runs/" + job.id);
        if (j.status === "done") { const r = j.result || {}; msg.className = r.warning ? "msg err" : "msg"; msg.textContent = r.summary || "Done."; onDone(r); go.disabled = false; return; }
        if (j.status === "error") throw new Error(j.error || "the capture failed");
      }
      msg.textContent = "Still working: check Collect for the result.";
    } catch (x) { msg.className = "msg err"; msg.textContent = x.message; }
    go.disabled = false;
  });
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") go.click(); });
  return h("div", {}, h("div", {}, input, " ", title, " ", go), h("p", { class: "small capture-how" }, CAPTURE_HOW, note ? " " + note : ""), msg);
}
