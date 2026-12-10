// Workflows: the dropbox (drop a PDF or scan; it is read, OCR'd where needed, and filed as evidence automatically) and a generated picture of
// every workflow in the case. The pictures come from /api/workflows, built from the saved connector configs, the pipeline definitions and the
// run history, so nothing here is drawn by hand: a new config or pipeline appears on its own.
import { h, evLinks } from "/app.js";
import { icon } from "/icons.js";

const STEP_ICON = { source: "search", manual: "person", dropbox: "dropbox", connector: "connectors", transform: "documents", evidence: "evidence", records: "entities", tags: "tag", backups: "folder" };
const STATE_TEXT = { running: "working", done: "done", failed: "failed", duplicate: "already filed" };

export async function render(root, api) {
  const msg = h("p", { class: "msg", role: "status" });
  const flowsBox = h("div"), boxArea = h("div"), history = h("div");
  let timer;

  // ---- the dropbox ----
  async function send(file) {
    msg.className = "msg"; msg.textContent = `Sending ${file.name}…`;
    try {
      const r = await fetch("/api/dropbox?name=" + encodeURIComponent(file.name), { method: "POST", headers: { "Content-Type": file.type || "application/octet-stream", "X-Filename": encodeURIComponent(file.name) }, body: file });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || r.statusText);
      msg.textContent = `${file.name} is in the dropbox and is being processed.`;
      await refresh();
    } catch (x) { msg.className = "msg err"; msg.textContent = `${file.name}: ${x.message}`; }
  }
  const pick = h("input", { type: "file", multiple: true, accept: ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.txt,.md", "aria-label": "Choose files for the dropbox" });
  pick.addEventListener("change", async () => { for (const f of pick.files) await send(f); pick.value = ""; });
  const drop = h("div", { class: "dropzone big", tabindex: 0 }, icon("dropbox", 22), " Drop PDFs, scans or text files here, paste them, or choose files: ", pick);
  drop.addEventListener("dragover", (ev) => { ev.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", async (ev) => { ev.preventDefault(); drop.classList.remove("over"); for (const f of ev.dataTransfer.files) await send(f); });
  drop.addEventListener("paste", async (ev) => { for (const f of ev.clipboardData?.files || []) { ev.preventDefault(); await send(f); } });
  const runBtn = h("button", { class: "primary", type: "button" }, "Process the dropbox now");
  runBtn.addEventListener("click", async () => { const d = await api.post("/api/dropbox/run", {}); msg.className = "msg"; msg.textContent = d.started ? "Processing started." : d.message; setTimeout(refresh, 800); });

  const table = (cols, rows) => h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, cols.map((c) => h("th", {}, c)))), h("tbody", {}, rows)));

  function drawBox(d) {
    const c = d.counts;
    const chips = ["inbox", "processing", "processed", "failed", "duplicates"].map((k) => h("span", { class: "badge " + ({ failed: "new", inbox: "pending", processing: "pending", processed: "complete", duplicates: "" }[k] || "") }, `${c[k] || 0} ${k === "inbox" ? "waiting" : k}`));
    const failed = d.folders.failed.map((f) => {
      const b = h("button", { class: "link", type: "button" }, "try again");
      b.addEventListener("click", async () => { await api.post("/api/dropbox/retry", { name: f.name }); refresh(); });
      return h("tr", {}, h("td", {}, f.name), h("td", {}, f.error || ""), h("td", {}, f.modified), h("td", {}, b));
    });
    boxArea.replaceChildren(
      h("div", { class: "chips" }, chips, d.running ? h("span", { class: "badge pending" }, "working…") : ""),
      d.folders.inbox.length || d.folders.processing.length ? [h("h3", {}, "In the dropbox"), table(["File", "Size", "Added"], [...d.folders.inbox, ...d.folders.processing].map((f) => h("tr", {}, h("td", {}, f.name), h("td", { class: "num" }, (f.size / 1024).toFixed(0) + " KB"), h("td", {}, f.modified))))] : "",
      failed.length ? [h("h3", {}, "Needs attention"), table(["File", "What went wrong", "When", ""], failed)] : "");
    history.replaceChildren(
      h("h3", {}, "What happened"),
      d.events.filter((e) => e.stage === "*" && e.status !== "running").length
        ? table(["When", "File", "Result", "Evidence", "Detail"], d.events.filter((e) => e.stage === "*" && e.status !== "running").slice(0, 25).map((e) => h("tr", {}, h("td", {}, e.ts.replace("T", " ").replace("Z", "")), h("td", {}, e.file),
            h("td", {}, h("span", { class: "badge " + (e.status === "done" ? "complete" : e.status === "failed" ? "new" : "") }, STATE_TEXT[e.status] || e.status)), h("td", {}, e.ev_id ? evLinks(e.ev_id) : ""), h("td", { class: "small" }, e.message || ""))))
        : h("p", { class: "small" }, "Nothing has been dropped yet."));
  }

  // ---- generated workflow pictures ----
  function drawFlows(flows) {
    flowsBox.replaceChildren(...flows.map((w) => {
      const chain = h("ol", { class: "flow", "aria-label": `Steps of ${w.title}` });
      w.steps.forEach((s, i) => {
        chain.append(h("li", { class: `step s-${s.type}` }, h("div", { class: "stepicon" }, icon(STEP_ICON[s.type] || "doc", 18)), h("div", { class: "steplabel" }, s.label), h("div", { class: "small" }, s.sub || "")));
        if (i < w.steps.length - 1) chain.append(h("li", { class: "arrow", "aria-hidden": "true" }, "→"));
      });
      const state = w.last_status === "error" || w.last_status === "failed" ? "new" : w.last_status ? "complete" : "";
      return h("section", { class: "flowcard" },
        h("h3", {}, w.title, " ", h("span", { class: "badge" }, w.kind === "pipeline" ? "pipeline" : w.schedule), w.last_status ? h("span", { class: "badge " + state }, w.last_status === "error" ? "last run failed" : w.last_status) : ""),
        chain,
        h("p", { class: "small" }, w.last_run ? `Last run ${String(w.last_run).replace("T", " ").replace("Z", "")}.` : "Has not run yet.", w.next_due ? ` Next due ${w.next_due.replace("T", " ").replace("Z", "")} UTC${w.at ? ` (daily at ${w.at} local)` : ""}.` : "", w.blocked ? ` Blocked: ${w.blocked}.` : "", w.last_error ? ` ${w.last_error}` : ""));
    }));
  }

  async function refresh() {
    const [d, flows] = await Promise.all([api.get("/api/dropbox"), api.get("/api/workflows")]);
    drawBox(d); drawFlows(flows);
    clearTimeout(timer);
    if (root.isConnected && (d.running || d.counts.inbox || d.counts.processing)) timer = setTimeout(refresh, 3000);     // keep watching while files are moving
    else if (root.isConnected) timer = setTimeout(refresh, 30000);
  }

  root.append(h("h2", {}, "Workflows"),
    h("p", { class: "small" }, "Drop a file and it is read (the text layer first, OCR for scanned pages), kept byte for byte as evidence with its text, and filed. The same steps are connectors, so you can see and change them like any other. Files you add are processed straight away, and the dropbox is also checked every few minutes."),
    h("h3", {}, "Dropbox"), drop, h("div", {}, runBtn), msg, boxArea, history,
    h("h3", { class: "gap" }, "Workflow pictures"), h("p", { class: "small" }, "Generated from your saved connector configs and pipelines and their run history."), flowsBox);
  await refresh();
}
