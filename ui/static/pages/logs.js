// Settings > Logs: the toolkit's log files (browser service, dropbox pipeline, connector runs), newest at the bottom.
import { h } from "/app.js";

export async function render(root, api) {
  const { sources } = await api.get("/api/logs");
  const pick = h("select", { "aria-label": "Log" }, sources.map((s) => h("option", { value: s.id }, s.label)));
  const lines = h("select", { "aria-label": "Lines" }, [200, 500, 1000, 2000].map((n) => h("option", { value: n }, n + " lines")));
  const refresh = h("button", { class: "secondary", type: "button" }, "Refresh"), auto = h("input", { type: "checkbox", id: "log-auto" });
  const out = h("pre", { style: "max-height:60vh;overflow:auto;background:#111;color:#ddd;padding:.6em;font-size:12px;white-space:pre-wrap", tabindex: 0 });
  const load = async () => { const r = await api.get(`/api/logs/${pick.value}?lines=${lines.value}`); const stick = out.scrollTop + out.clientHeight >= out.scrollHeight - 20; out.textContent = r.text || "(empty)"; if (stick) out.scrollTop = out.scrollHeight; };
  for (const el of [pick, lines]) el.addEventListener("change", load);
  refresh.addEventListener("click", load);
  root.append(h("div", { class: "card gap" }, h("label", {}, "Log ", pick), " ", h("label", {}, lines), " ", refresh, " ", auto, h("label", { for: "log-auto" }, " refresh every 5 seconds"), out));
  await load(); out.scrollTop = out.scrollHeight;
  const t = setInterval(() => { if (!out.isConnected) clearInterval(t); else if (auto.checked) load(); }, 5000);
}
