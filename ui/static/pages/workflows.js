// Workflows: the dropbox (drop a PDF or scan; it is read, OCR'd where needed, and filed as evidence automatically) and a generated picture of
// every workflow in the case. The pictures come from /api/workflows, built from the saved connector configs, the pipeline definitions and the
// run history, so nothing here is drawn by hand: a new config or pipeline appears on its own.
import { h, evLinks, tabs } from "/app.js";
import { ask } from "/ask.js";
import { addBtn, addPanel } from "/add.js";
import { icon } from "/icons.js";
import { captureForm } from "/capture.js";

const STEP_ICON = { source: "search", manual: "person", dropbox: "dropbox", connector: "connectors", transform: "documents", evidence: "evidence", records: "entities", tags: "tag", backups: "folder" };
// how long ago an ISO time was, as "42 s" or "3 min 5 s"
const since = (iso) => { const s = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 1000)); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`; };
const STATE_TEXT = { running: "working", done: "done", failed: "failed", duplicate: "already filed", edited: "changed", unpacked: "zip unpacked" };

// Create, change or delete a dropbox workflow: which files it takes and the connectors it runs on each, in order. Saved to config/pipelines/<name>.yaml.
async function workflowEditor(api, saved) {
  const box = h("div"), msg = h("p", { class: "msg", role: "status" });
  const fail = (e) => { msg.className = "msg err"; msg.textContent = e.message; };
  let info, cur;
  const DEFAULTS = { file: "{file}", work_dir: "{work_dir}", provided_by: "{provided_by}", source_url: "{source_url}", ev_id: "{ev_id}" };
  const inputsText = (o) => Object.entries(o || {}).map(([k, v]) => `${k}=${v}`).join("\n");
  const parseInputs = (t) => Object.fromEntries(t.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const i = l.indexOf("="); return i < 0 ? [l, ""] : [l.slice(0, i).trim(), l.slice(i + 1).trim()]; }));
  const starter = (cid) => { const c = info.connectors.find((x) => x.id === cid); return inputsText(Object.fromEntries((c ? c.inputs : []).filter((i) => i.required && DEFAULTS[i.name]).map((i) => [i.name, DEFAULTS[i.name]]))); };
  async function load(pick) {
    info = await api.get("/api/pipelines");
    const sel = h("select", { "aria-label": "Workflow to edit" }, info.pipelines.map((p) => h("option", { value: p.name, selected: p.name === pick }, p.title + " (" + p.name + ")")), h("option", { value: "", selected: pick === "" }, "+ Add a workflow"));
    sel.addEventListener("change", () => { msg.textContent = ""; load(sel.value); });
    cur = pick === "" ? { name: "", title: "", match: ["*.pdf"], stages: [{ id: "text", connector: "tool-pdf-ocr", inputs: { file: "{file}", work_dir: "{work_dir}" } }, { id: "evidence", connector: "tool-file-evidence", inputs: { file: "{file}", work_dir: "{work_dir}", provided_by: "{provided_by}", source_url: "{source_url}" } }] }
      : structuredClone(info.pipelines.find((p) => p.name === (pick || info.pipelines[0].name)));
    draw(sel);
  }
  function draw(sel) {
    rowsSync.length = 0;
    const isNew = !info.pipelines.some((p) => p.name === cur.name);
    const name = h("input", { id: "wf-name", size: 22, value: cur.name, disabled: !isNew, placeholder: "e.g. hr-lists", "aria-label": "Name" }), title = h("input", { id: "wf-title", size: 40, value: cur.title, "aria-label": "Title" });
    const match = h("input", { id: "wf-match", size: 40, value: cur.match.join(", "), "aria-label": "File patterns" });
    const rows = cur.stages.map((st, i) => {
      const sid = h("input", { size: 12, value: st.id, "aria-label": `Stage ${i + 1} id` });
      const conn = h("select", { "aria-label": `Stage ${i + 1} connector` }, info.connectors.map((c) => h("option", { value: c.id, selected: c.id === st.connector }, `${c.id} (${c.kind === "transform" ? "reads the file" : "records evidence"})`)));
      const ins = h("textarea", { rows: 3, cols: 44, "aria-label": `Stage ${i + 1} inputs, one name=value per line`, spellcheck: false }, inputsText(st.inputs));
      const hint = h("div", { class: "small" });
      const note = () => { const c = info.connectors.find((x) => x.id === conn.value); hint.textContent = c ? c.inputs.map((x) => `${x.name}${x.required ? "*" : ""}`).join(", ") : ""; };
      conn.addEventListener("change", () => { ins.value = starter(conn.value); note(); }); note();
      const sync = () => { st.id = sid.value; st.connector = conn.value; st.inputs = parseInputs(ins.value); };
      const mk = (label, fn) => { const b = h("button", { class: "link", type: "button" }, label); b.addEventListener("click", () => { cur.stages.forEach((_, j) => { if (rowsSync[j]) rowsSync[j](); }); fn(); draw(sel); }); return b; };
      rowsSync[i] = sync;
      return h("tr", {}, h("td", {}, String(i + 1)), h("td", {}, sid), h("td", {}, conn, hint), h("td", {}, ins),
        h("td", {}, mk("up", () => { if (i) [cur.stages[i - 1], cur.stages[i]] = [cur.stages[i], cur.stages[i - 1]]; }), " ", mk("down", () => { if (i < cur.stages.length - 1) [cur.stages[i + 1], cur.stages[i]] = [cur.stages[i], cur.stages[i + 1]]; }), " ", mk("remove", () => cur.stages.splice(i, 1))));
    });
    const addStage = addBtn("Add stage");
    addStage.addEventListener("click", () => { rowsSync.forEach((f) => f && f()); const c = info.connectors[0]; cur.stages.push({ id: "stage" + (cur.stages.length + 1), connector: c.id, inputs: Object.fromEntries(starter(c.id).split("\n").filter(Boolean).map((l) => l.split("="))) }); draw(sel); });
    const save = h("button", { class: "primary", type: "button" }, isNew ? "Add workflow" : "Save changes"), del = h("button", { class: "no", type: "button" }, "Delete…");
    save.addEventListener("click", async () => {
      rowsSync.forEach((f) => f && f());
      const body = { name: name.value.trim(), title: title.value, match: match.value.split(/[,\s]+/).filter(Boolean), stages: cur.stages };
      try { await (isNew ? api.post("/api/pipelines", body) : api.put("/api/pipelines/" + cur.name, body)); msg.className = "msg"; msg.textContent = `Saved ${body.title || body.name}. New files use it straight away.`; saved && saved(); await load(body.name); }
      catch (e) { fail(e); }
    });
    del.addEventListener("click", async () => {
      if (!await ask(`Delete the workflow "${cur.title}"?`, { text: "Files already filed stay as they are; files waiting in the dropbox will not be picked up by it.", ok: "Delete", tone: "no" })) return;
      try { await api.del("/api/pipelines/" + cur.name); msg.className = "msg"; msg.textContent = "Deleted."; saved && saved(); await load(); } catch (e) { fail(e); }
    });
    box.replaceChildren(h("div", { class: "filters nofold" }, h("div", {}, h("label", {}, "Workflow"), sel)),
      h("div", { class: "form" }, h("label", { for: "wf-name" }, "Name"), name, " ", h("label", { for: "wf-title" }, "Title"), title, " ", h("label", { for: "wf-match" }, "Takes files named"), match),
      h("h3", {}, "Stages, run in this order"), h("p", { class: "small" }, "Each stage is a connector. Inputs are name=value lines; use {file}, {work_dir}, {provided_by}, {source_url}, {name}, {sha}, or {ev_id} (after a stage that records evidence). * marks a required input. At least one stage must record evidence."),
      h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["", "Id", "Connector", "Inputs", ""].map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, rows))),
      h("div", { class: "btnrow" }, save, addStage, isNew ? "" : del));
  }
  const rowsSync = [];
  await load();
  return h("div", {}, box, msg);
}

export async function render(root, api, arg = "") {
  const sub = arg === "connectors" || arg.startsWith("connectors/");
  const body = h("div");
  const sweep = arg === "sweeps" || arg.startsWith("sweeps/"), watch = arg === "boardwatch" || arg.startsWith("boardwatch/");
  root.append(h("h2", {}, "Collect"), tabs("#workflows", [["", "Dropbox and workflows"], ["connectors", "Connectors"], ["aipass", "AI pass"], ["sweeps", "Sweeps"], ["boardwatch", "Board watch"], ["browser", "Browser capture"]], sub ? "connectors" : sweep ? "sweeps" : watch ? "boardwatch" : ["browser", "aipass"].includes(arg) ? arg : "", "Workflows sections"), body);
  if (arg === "aipass") { const m = await import("/pages/aipass.js"); return m.render(body, api); }
  if (arg === "browser") { const m = await import("/pages/browser.js"); return m.render(body, api); }
  if (sweep) { const m = await import("/pages/sweeps.js"); return m.render(body, api, arg.slice("sweeps/".length)); }
  if (watch) { const m = await import("/pages/boardwatch.js"); return m.render(body, api, arg.slice("boardwatch/".length)); }
  if (sub) { const m = await import("/pages/connectors.js"); return m.render(body, api, arg.slice("connectors/".length)); }
  return renderMain(body, api);
}

async function renderMain(root, api) {
  const msg = h("p", { class: "msg", role: "status" });
  const flowsBox = h("div"), boxArea = h("div"), history = h("div");
  let timer;

  // ---- the dropbox ----
  async function send(file) {
    msg.className = "msg"; msg.textContent = `Sending ${file.name}…`;
    try {
      const r = await fetch("/api/dropbox?name=" + encodeURIComponent(file.name), { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Filename": encodeURIComponent(file.name) }, body: file });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || r.statusText);
      msg.textContent = `${file.name} is in the dropbox and is being processed.`;
      await refresh();
    } catch (x) { msg.className = "msg err"; msg.textContent = `${file.name}: ${x.message}`; }
  }
  const pick = h("input", { type: "file", multiple: true, accept: ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.txt,.md,.csv,.tsv,.json,.html,.htm,.wacz,.mp3,.m4a,.wav,.ogg,.opus,.flac,.mp4,.m4v,.mov,.webm,.mkv,.docx,.docm,.dotx,.doc,.rtf,.odt,.ott,.wpd,.pages,.xlsx,.xlsm,.xltx,.xlsb,.xls,.ods,.ots,.numbers,.pptx,.pptm,.potx,.ppsx,.ppt,.pps,.odp,.otp,.key,.eml,.msg,.zip", "aria-label": "Choose files for the dropbox" });
  pick.addEventListener("change", async () => { for (const f of pick.files) await send(f); pick.value = ""; });
  const drop = h("div", { class: "dropzone big", tabindex: 0 }, icon("dropbox", 22), " Drop PDFs, scans, office documents and spreadsheets, emails, text, web captures, recordings or a zip of them here, paste them, or choose files: ", pick);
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
      h("div", { class: "chips" }, chips, (d.capturing || []).length ? h("span", { class: "badge pending" }, `${d.capturing.length} capturing`) : "", d.running ? h("span", { class: "badge pending" }, "working…") : ""),
      (d.capturing || []).length ? [h("h3", {}, "Capturing now"), table(["Address", "Record", "Doing now", "Started", "Running for"], d.capturing.map((c) => h("tr", {},
        h("td", {}, h("a", { href: c.url, target: "_blank", rel: "noopener noreferrer" }, c.url)), h("td", {}, c.entity_id ? h("a", { href: "#entities/" + c.entity_id }, c.entity_name || "record") : ""),
        h("td", {}, h("span", { class: "badge pending" }, c.stage)), h("td", {}, c.started.replace("T", " ").replace("Z", "")), h("td", { class: "num" }, since(c.started)))))] : "",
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
    if (root.isConnected && (d.running || d.counts.inbox || d.counts.processing || (d.capturing || []).length)) timer = setTimeout(refresh, 3000);     // keep watching while files are moving
    else if (root.isConnected) timer = setTimeout(refresh, 30000);
  }

  root.append(    h("p", { class: "small" }, "Drop a file and it is read (the text layer first, OCR for scanned pages), kept byte for byte as evidence with its text, and filed. The same steps are connectors, so you can see and change them like any other. Files you add are processed straight away, and the dropbox is also checked every few minutes."),
    h("h3", {}, "Add files"), drop, h("div", {}, runBtn), msg,
    h("h3", {}, "Capture a web page or social media page"), captureForm(api, { onStart: () => setTimeout(refresh, 1200), note: "The same workflow is under Connectors as tool-web-capture; save it there with a schedule to watch a page for changes.", onDone: () => setTimeout(refresh, 1500) }),
    boxArea, history,
    addPanel("Add or edit a workflow", h("p", { class: "small" }, "A workflow decides which dropped files it takes and which connectors read and file them. Changes apply to the next file."), await workflowEditor(api, () => refresh())),
    h("h3", { class: "gap" }, "Workflow pictures"), h("p", { class: "small" }, "Generated from your saved connector configs and pipelines and their run history."), flowsBox);
  await refresh();
}
