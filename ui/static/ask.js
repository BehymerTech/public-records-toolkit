// The one way to ask before something happens (docs/contracts/ui-conventions.md). Never the browser's own confirm(), prompt() or alert(): they ignore the theme, and
// a password typed into prompt() is shown on the screen. Colours: go = green (goes ahead), stop = amber (backs out, nothing changes), no = red (refuses or removes).
import { h } from "/app.js";

// ask("Delete this tag?", { text, ok: "Delete", tone: "no" }) resolves to true or false.
// With check: { label, hint } a box must be ticked before the action button works, for something wider than the plain question (a forced delete).
// With input: { label, type, value, placeholder, required } it resolves to the text typed ("" when left empty), or null when the person cancels.
export function ask(title, { text = "", ok = "Continue", tone = "go", cancel = "Cancel", input = null, check = null } = {}) {
  return new Promise((resolve) => {
    const none = input ? null : false, from = document.activeElement;
    const field = input ? h("input", { id: "ask-in", type: input.type || "text", value: input.value || "", placeholder: input.placeholder || "", required: !!input.required, autocomplete: input.type === "password" ? "new-password" : "off" }) : null;
    const yes = h("button", { type: "submit", class: tone }, ok), no = h("button", { type: "button", class: "stop" }, cancel);
    const box = check ? h("input", { type: "checkbox", id: "ask-c" }) : null;
    if (box) { yes.disabled = true; box.addEventListener("change", () => (yes.disabled = !box.checked)); }
    const form = h("form", { method: "dialog" }, h("h2", { id: "ask-h" }, title), text ? h("p", { id: "ask-t" }, text) : "", field ? [h("label", { for: "ask-in" }, input.label || "Answer"), field] : "",
      box ? [h("label", { for: "ask-c", class: "check" }, box, " " + check.label), check.hint ? h("p", { class: "small" }, check.hint) : ""] : "", h("div", { class: "btnrow" }, yes, no));
    const dlg = h("dialog", { class: "ask", "aria-labelledby": "ask-h", "aria-describedby": text ? "ask-t" : false }, form);
    let done = false;
    const finish = (v) => { if (done) return; done = true; if (dlg.open) dlg.close(); dlg.remove(); from?.focus?.(); resolve(v); };
    form.addEventListener("submit", (e) => { e.preventDefault(); finish(field ? field.value.trim() : true); });
    no.addEventListener("click", () => finish(none));
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); finish(none); });                 // Esc
    dlg.addEventListener("close", () => finish(none));
    document.body.append(dlg); dlg.showModal();
    (field || (tone === "no" ? no : yes)).focus();                                                // Return never deletes by accident
  });
}
