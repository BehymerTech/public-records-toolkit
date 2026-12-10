// Embedded view: shows a configured page (for example the Staff Explorer or Datasette) inside this UI.
import { h } from "/app.js";

export async function render(root, api, id) {
  const views = await api.get("/api/views");
  const v = views.find((x) => x.id === id && x.type === "embed");
  root.append(h("a", { class: "back", href: "#dashboard" }, "← Dashboard"));
  if (!v) { root.append(h("p", { class: "msg err" }, "No such view. Check config/views.yaml.")); return; }
  const url = v.url.replace("{host}", location.hostname);
  root.append(h("h2", {}, v.title), h("p", { class: "small" }, v.description, " ", h("a", { href: url, target: "_blank", rel: "noopener" }, "Open in a new tab ↗")),
    h("iframe", { class: "frame", src: url, title: v.title, sandbox: "allow-scripts allow-same-origin allow-forms allow-popups allow-downloads" }));
}
