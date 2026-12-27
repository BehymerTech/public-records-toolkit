// Notifications: the list (#notifications), and each person's choices and devices (#settings/notifications).
import { h } from "/app.js";
import { refreshBell, pushBlock, currentSub, enableHere, stopThisDevice } from "/notify.js";

const ago = (t) => { const s = Date.now() / 1000 - t; return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} minutes ago` : s < 129600 ? `${Math.round(s / 3600)} hours ago` : new Date(t * 1000).toLocaleDateString(); };

export async function render(root, api) {
  const list = h("ul", { class: "notices" }), more = h("button", { class: "secondary", type: "button", hidden: true }, "Older"), msg = h("p", { class: "msg", role: "status" });
  const all = h("button", { class: "secondary", type: "button" }, "Mark all as read"), only = h("input", { type: "checkbox", id: "n-unread" });
  let rows = [], kinds = {};
  const draw = () => {
    list.replaceChildren(...rows.map((n) => {
      const a = h("a", { class: "ntitle", href: n.link || "#notifications" }, n.title);
      a.addEventListener("click", () => { if (!n.read) api.post("/api/notifications/read", { ids: [n.id] }).then(refreshBell).catch(() => {}); });
      return h("li", { class: n.read ? "" : "unread" }, h("span", { class: "dot", role: n.read ? false : "img", "aria-label": n.read ? false : "Unread" }), h("div", {}, a, n.detail ? h("div", {}, n.detail) : "", h("div", { class: "small", title: new Date(n.at * 1000).toLocaleString() }, `${kinds[n.kind] || n.kind} · ${ago(n.at)}`)));
    }));
    if (!rows.length) list.append(h("li", {}, only.checked ? "Nothing unread." : "Nothing yet. Evidence filed, tasks back from the AI pass and problems appear here."));
  };
  async function load(before = 0) {
    const d = await api.get(`/api/notifications?limit=50&before=${before}${only.checked ? "&unread=1" : ""}`);
    kinds = d.kinds; rows = before ? rows.concat(d.rows) : d.rows; more.hidden = d.rows.length < 50; all.disabled = !d.unread; draw();
  }
  all.addEventListener("click", async () => { try { await api.post("/api/notifications/read", { upto: Math.max(0, ...rows.map((r) => r.id)) }); await load(); refreshBell(); } catch (e) { msg.className = "msg err"; msg.textContent = e.message; } });
  only.addEventListener("change", () => load()); more.addEventListener("click", () => load(rows[rows.length - 1].id));
  root.append(h("h2", {}, "Notifications"), h("div", { class: "bulkbar" }, all, h("label", { for: "n-unread", class: "check" }, only, " Unread only"), h("a", { href: "#settings/notifications" }, "Choose what you get, and push to your phone")), msg, list, more);
  await load();
}

const BLOCK = {
  secure: () => ["Push needs the site's HTTPS address. ", h("a", { href: "#settings/address" }, "Set it up under Site address"), ", then open the site at that address and come back here."],
  install: () => ["On an iPhone or iPad, first add the site to the Home Screen: open it in Safari, tap Share, then Add to Home Screen. Open it from that icon, sign in, and come back here. It needs iOS 16.4 or later."],
  browser: () => ["This browser does not support push notifications."],
  denied: () => ["Notifications are blocked for this site on this device. Allow them in the device's or browser's own notification settings, then reload."],
};

export async function settingsTab(root, api) {
  const msg = h("p", { class: "msg", role: "status" }), say = (t, ok) => { msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = t; };
  let d = await api.get("/api/notifications/settings");
  const p = d.prefs;
  const save = async () => { try { await api.post("/api/notifications/settings", p); say("Saved.", true); refreshBell(); } catch (e) { say(e.message); } };
  const WHERE = { push: "On the site and pushed to my devices", site: "On the site only", off: "Off" };
  const kindRows = Object.entries(d.kinds).map(([k, label]) => {
    const sel = h("select", { id: "nk-" + k }, Object.entries(WHERE).map(([v, t]) => h("option", { value: v, selected: p.kinds[k] === v }, t)));
    sel.addEventListener("change", () => { p.kinds[k] = sel.value; save(); });
    return h("div", { class: "gap" }, h("label", { for: "nk-" + k }, label), h("div", {}, sel));
  });
  const group = h("select", { id: "n-group" }, d.groups.map((m) => h("option", { value: m, selected: m === p.group_minutes }, m ? `At most one every ${m} minutes, as a summary` : "As they happen")));
  group.addEventListener("change", () => { p.group_minutes = +group.value; save(); });
  const qOn = h("input", { type: "checkbox", id: "q-on", checked: p.quiet.on }), qs = h("input", { type: "time", id: "q-start", value: p.quiet.start, "aria-label": "Quiet from" }), qe = h("input", { type: "time", id: "q-end", value: p.quiet.end, "aria-label": "Quiet until" });
  for (const x of [qOn, qs, qe]) x.addEventListener("change", () => { p.quiet = { on: qOn.checked, start: qs.value || p.quiet.start, end: qe.value || p.quiet.end }; save(); });
  root.append(msg, h("div", { class: "card" }, h("h2", {}, "What you get"), h("p", { class: "small" }, "These choices are yours only. Other accounts have their own."), kindRows,
      h("div", { class: "gap" }, h("label", { for: "n-group" }, "How often to push"), h("div", {}, group)),
      h("div", { class: "gap" }, h("label", { for: "q-on", class: "check" }, qOn, " Quiet hours"), h("div", { class: "timerange" }, qs, " to ", qe), h("p", { class: "small" }, `By the server's clock (now ${d.clock}). What arrives in quiet hours is pushed afterwards, as one summary.`))));

  const card = h("div", { class: "card gap" });
  root.append(card);
  async function devices() {
    const why = d.push.available ? pushBlock() : "server", sub = why ? null : await currentSub().catch(() => null), here = sub && d.devices.some((x) => x.endpoint === sub.endpoint);
    const on = h("button", { class: "primary", type: "button" }, "Turn on push on this device"), off = h("button", { class: "secondary", type: "button" }, "Turn off on this device"), test = h("button", { class: "secondary", type: "button", disabled: !d.devices.length }, "Send a test");
    on.addEventListener("click", async () => { on.disabled = true; try { Object.assign(d, await enableHere(api, d.push.public_key)); say("Push is on for this device.", true); } catch (e) { say(e.message); } devices(); });
    off.addEventListener("click", async () => { await stopThisDevice(api); d = await api.get("/api/notifications/settings"); say("Push is off for this device.", true); devices(); });
    test.addEventListener("click", async () => {
      test.disabled = true;
      try { const r = (await api.post("/api/notifications/test", {})).results, bad = r.filter((x) => x.status !== "sent"); d = await api.get("/api/notifications/settings"); say(bad.length ? bad.map((x) => `${x.label}: ${x.error}`).join("; ") : `Test sent to ${r.length} device${r.length === 1 ? "" : "s"}.`, !bad.length); }
      catch (e) { say(e.message); }
      devices();
    });
    card.replaceChildren(h("h2", {}, "Push to your devices"),
      h("p", { class: "small" }, "A push says only how many of what (\"3 triage items ready for review\"), because it can show on a locked screen. Names and details are in the app. It travels encrypted through your phone maker's push service."),
      why === "server" ? h("p", { class: "notice" }, "Push is not available: " + d.push.reason) : why ? h("p", { class: "notice" }, BLOCK[why]()) : h("div", {}, here ? off : on, " "), h("div", { class: "gap" }, test),
      d.devices.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Device", "Added", "Last push", ""].map((t) => h("th", {}, t)))), h("tbody", {}, d.devices.map((x) => {
        const rm = h("button", { class: "link", type: "button", "aria-label": "Remove " + x.label }, "remove");
        rm.addEventListener("click", async () => { try { if (sub && x.endpoint === sub.endpoint) await stopThisDevice(api); await api.post("/api/notifications/devices/remove", { id: x.id }); d = await api.get("/api/notifications/settings"); devices(); } catch (e) { say(e.message); } });
        return h("tr", {}, h("td", {}, x.label + (sub && x.endpoint === sub.endpoint ? " (this device)" : "")), h("td", {}, new Date(x.created * 1000).toLocaleDateString()), h("td", {}, x.last_error || (x.last_ok ? new Date(x.last_ok * 1000).toLocaleString() : "none yet")), h("td", {}, rm));
      }))) : h("p", { class: "small" }, "No devices yet."));
  }
  await devices();
}
