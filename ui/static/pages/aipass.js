// Collect > AI pass: the prompt every task is sent with, the case's own instructions, and a test that says whether the model behind it works.
import { h, growable } from "/app.js";
import { ask } from "/ask.js";

export async function render(root, api) {
  const me = window.PRT_USER, admin = !me || me.role === "admin";
  const msg = h("p", { class: "msg", role: "status" }), box = h("div"), result = h("div", { "aria-live": "polite" });
  root.append(msg, box);
  const say = (t, ok) => { msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = t; };
  let d = await api.get("/api/aipass"), field = null;

  const pre = (t) => h("pre", { class: "ocr prompt" }, t);
  function instructions() {
    const card = h("div", { class: "card" });
    function show() {
      field = null;
      const edit = h("button", { class: "secondary", type: "button", id: "ai-edit" }, "Edit"), std = h("button", { class: "no", type: "button" }, "Use the standard text");
      edit.addEventListener("click", () => write(d.text));
      std.addEventListener("click", async () => {
        if (!await ask("Go back to the standard instructions?", { text: "Yours stay under Earlier versions.", ok: "Use the standard text", tone: "no" })) return;
        try { d = await api.put("/api/aipass", { text: null, version: d.version }); draw(); say("The standard instructions are back. The next AI pass uses them.", true); } catch (e) { say(e.message); }
      });
      const old = d.history.slice(1).filter((v) => v.text);
      card.replaceChildren(h("h2", {}, "Instructions"),
        h("p", { class: "small" }, "How the AI should work a task and write it up. ", d.custom ? `Written for this case${d.by ? " by " + d.by : ""}, ${d.at}.` : "This is the toolkit's standard text."),
        d.standard_changed ? h("details", { class: "notice" }, h("summary", {}, "The toolkit's standard text has changed since this was written. See the new one"), pre(d.standard)) : "",
        pre(d.text), admin ? h("div", { class: "btnrow" }, edit, d.custom ? std : "") : h("p", { class: "small" }, "Only administrators change this."),
        old.length ? h("details", { class: "small gap" }, h("summary", {}, "Earlier versions"), old.map((v) => {
          const back = h("button", { class: "link", type: "button" }, "open in the editor");
          back.addEventListener("click", () => write(v.text));
          return h("details", {}, h("summary", {}, `${v.at}${v.by ? " · " + v.by : ""}`), pre(v.text), admin ? back : "");
        })) : "");
    }
    function write(text) {
      field = h("textarea", { id: "ai-text", rows: 20, maxlength: d.max, "aria-label": "Instructions for the AI pass" }, text);
      const start = d.text, save = h("button", { class: "go", type: "button" }, "Save"), cancel = h("button", { class: "stop", type: "button" }, "Cancel"), m = h("p", { class: "msg", role: "status" }), theirs = h("div");
      save.addEventListener("click", async () => {
        save.disabled = true;
        try { d = await api.put("/api/aipass", { text: field.value, version: d.version }); draw(); say("Saved. The next AI pass uses it. Test the model to be sure it still answers as it should.", true); }
        catch (e) {
          save.disabled = false; m.className = "msg err"; m.textContent = e.message;
          if (e.data?.current) { d = e.data.current; m.textContent += ". Your text is still here. Theirs is below: copy over what you need, then press Save again."; theirs.replaceChildren(h("h3", {}, "The newer version"), pre(d.text)); }
        }
      });
      cancel.addEventListener("click", async () => { if (field.value === start || await ask("Discard what you wrote?", { ok: "Discard", tone: "no", cancel: "Keep writing" })) show(); });
      card.replaceChildren(h("h2", {}, "Instructions"), growable(field, "prt-aiprompt-h"), h("p", { class: "small" }, "{case} becomes the path of the case folder. The reply format is added after this text, so leave it out. Test the model tries what is in this box, saved or not."),
        h("div", { class: "btnrow" }, save, cancel), m, theirs);
      field.focus(); field.setSelectionRange(0, 0);
    }
    show(); return card;
  }

  function drawTest(t) {
    if (!t || !("running" in t)) return result.replaceChildren();
    if (t.running) return result.replaceChildren(h("p", { class: "msg", role: "status" }, "Waiting for the model. This usually takes under two minutes; you can leave the page."));
    result.replaceChildren(h("p", { class: "msg " + (t.ok ? "ok" : "err") }, t.ok ? `This model works with the AI pass (${t.seconds} seconds).` : "This model does not work with the AI pass yet."),
      h("ul", { class: "runs" }, t.steps.map((s) => h("li", {}, h("span", { class: "badge " + (s.ok ? "complete" : s.needed ? "new" : "pending") }, s.ok ? "Works" : s.needed ? "Fails" : "Note"), " ", s.name, s.detail ? h("div", { class: "small" }, s.detail) : ""))),
      t.reply ? h("details", { class: "small" }, h("summary", {}, "What the model answered"), pre(t.reply)) : "");
  }
  async function poll() {
    while (root.isConnected) {
      const t = await api.get("/api/aipass/test"); drawTest(t);
      if (!t.running) return t;
      await new Promise((r) => setTimeout(r, 2000));
    }
  }

  function draw() {
    const go = h("button", { class: "primary", type: "button", id: "ai-test", disabled: !admin }, "Test the model");
    go.addEventListener("click", async () => {
      go.disabled = true; say("", true);
      try { await api.post("/api/aipass/test", field ? { text: field.value } : {}); await poll(); } catch (e) { say(e.message); }
      go.disabled = false;
    });
    const whole = h("details", { class: "gap" }, h("summary", {}, "The whole prompt, as it is sent"));
    whole.addEventListener("toggle", async () => { if (whole.open && !whole.dataset.got) { whole.dataset.got = "1"; whole.append(pre((await api.get("/api/aipass/full")).prompt)); } });
    box.replaceChildren(
      h("p", {}, "The AI pass works through queued Triage tasks and hands back a write-up with suggested changes. This page holds what it is told, and checks that your model can do the job. Direction for this case belongs in the ", h("a", { href: "#dashboard" }, "case synopsis"), "."),
      h("div", { class: "card" }, h("h2", {}, "Model"),
        h("p", { class: "small" }, `Started by ${d.command_source}.`), d.command ? pre(d.command) : "",
        h("p", { class: "small" }, "To use another model, put a line ", h("code", {}, "command: ..."), " in the case's ", h("code", {}, "config/ai.yaml"), " on the server. It can be any program that reads the prompt on standard input and prints the reply. It is set there and not here because it runs on the server. ", h("a", { href: "#help/workflow-aipass" }, "How to set up a model")),
        h("div", { class: "btnrow" }, go), h("p", { class: "small" }, admin ? "Sends one invented document through the model and checks the answer. Nothing in the case changes." : "Only administrators run the test."), result),
      h("div", { class: "gap" }, instructions()),
      h("div", { class: "card gap" }, h("h2", {}, "Always added by the toolkit"),
        h("p", { class: "small" }, "The format for suggested changes and for the reply. It cannot be edited, because the toolkit reads the reply by it. After it come the case search commands, the case rules, the synopsis and the tasks."),
        h("details", {}, h("summary", {}, "Read it"), pre(d.fixed)), whole));
    drawTest(d.test); if (d.test?.running) poll();
  }
  draw();
}
