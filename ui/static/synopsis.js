// The case synopsis on the Dashboard: Markdown, shown rendered, edited in place, with its earlier versions. It also goes to the AI pass as direction.
import { h, md, growable, richPaste } from "/app.js";
import { ask } from "/ask.js";
import { speakButton } from "/speak.js";

export function synopsisPanel(api) {
  const box = h("section", { class: "card synopsis", "aria-label": "Case synopsis" });
  const canEdit = window.PRT_USER?.role !== "viewer";
  let cur = null;
  const blank = (t) => !t.replace(/^#{1,6}\s.*$/gm, "").trim();
  const head = (...right) => h("div", { class: "synhead" }, h("h2", {}, "Case synopsis"), h("div", { class: "synacts" }, right));
  function show(note = "") {
    const edit = h("button", { class: "secondary", type: "button", id: "syn-edit" }, blank(cur.body) ? "Write it" : "Edit");
    edit.addEventListener("click", () => write(cur.body));
    const old = h("details", { class: "small" }, h("summary", {}, "Earlier versions"));
    old.addEventListener("toggle", async () => {
      if (!old.open || old.dataset.got) return;
      old.dataset.got = "1";
      const rows = (await api.get("/api/synopsis/history")).slice(1);
      old.append(...(rows.length ? rows.map((v) => {
        const back = h("button", { class: "link", type: "button" }, "open in the editor");
        back.addEventListener("click", () => write(v.body));
        return h("details", {}, h("summary", {}, `${v.at}${v.author ? " · " + v.author : ""}`), md(v.body), canEdit ? back : "");
      }) : [h("p", {}, "None yet.")]));
    });
    box.replaceChildren(head(blank(cur.body) ? "" : speakButton(() => cur.body, "Case synopsis", "Read the synopsis aloud"), canEdit ? edit : ""),
      blank(cur.body) ? h("p", { class: "small" }, "Nothing written yet. Say what the case is about, who it is about and where it stops. The AI pass reads it to decide what to look for.") : md(cur.body, "synbody"),
      cur.version ? h("p", { class: "small" }, `Saved ${cur.at}${cur.author ? " by " + cur.author : ""}. The AI pass reads this as direction, never as evidence.`) : "", cur.version > 0 ? old : "", h("p", { class: "msg ok", role: "status" }, note));
  }
  function write(text) {
    const t = richPaste(h("textarea", { id: "syn-text", rows: 18, "aria-label": "Case synopsis, in Markdown", maxlength: 20000 }, text));
    const save = h("button", { class: "go", type: "button" }, "Save"), cancel = h("button", { class: "stop", type: "button" }, "Cancel"), msg = h("p", { class: "msg", role: "status" }), pre = h("div");
    const look = h("button", { class: "secondary", type: "button" }, "Preview");
    look.addEventListener("click", () => pre.replaceChildren(h("h3", {}, "Preview"), md(t.value, "synbody")));
    cancel.addEventListener("click", async () => { if (t.value === text || await ask("Discard what you wrote?", { ok: "Discard", tone: "no", cancel: "Keep writing" })) show(); });
    save.addEventListener("click", async () => {
      save.disabled = true;
      try { cur = await api.put("/api/synopsis", { body: t.value, version: cur.version }); show("Saved. The next AI pass uses it."); }
      catch (e) {
        save.disabled = false; msg.className = "msg err"; msg.textContent = e.message;
        if (e.data?.current) {                                   // your text stays in the box; the newer one is shown below it to copy from
          cur = e.data.current; msg.textContent += ". Your text is still here. Theirs is below: copy over what you need, then press Save again to replace it.";
          pre.replaceChildren(h("h3", {}, "The newer version"), h("pre", { class: "ocr" }, cur.body));
        }
      }
    });
    box.replaceChildren(head(), growable(t, "prt-synopsis-h"), h("p", { class: "small" }, "Markdown: # heading, - list, **bold**. Leave a section empty and the AI pass skips it. Words withheld by a case rule are blanked before the AI sees them."),
      h("div", { class: "btnrow" }, save, look, cancel), msg, pre);
    t.focus(); t.setSelectionRange(0, 0);
  }
  api.get("/api/synopsis").then((d) => { cur = d; show(); }, (e) => box.replaceChildren(head(), h("p", { class: "msg err" }, e.message)));
  return box;
}
