// Settings > Site address: the names the site answers to, HTTPS, and how each device comes to trust it.
import { h } from "/app.js";

export async function siteTab(root, api) {
  const me = window.PRT_USER, admin = !me || me.role === "admin", msg = h("p", { class: "msg", role: "status" }), body = h("div");
  root.append(msg, body);
  const say = (t, ok) => { msg.className = "msg " + (ok ? "ok" : "err"); msg.textContent = t; };
  let d = await api.get("/api/site");
  function draw() {
    const s = d.settings;
    const names = h("textarea", { id: "sa-names", rows: 3, spellcheck: "false", autocapitalize: "none", disabled: !admin }, s.names.length ? s.names.join("\n") : d.suggested);
    const https = h("input", { type: "checkbox", id: "sa-https", checked: s.https, disabled: !admin || !!d.missing }), port = h("input", { type: "number", id: "sa-port", min: 1, max: 65535, value: s.port, disabled: !admin });
    const mode = h("select", { id: "sa-mode", disabled: !admin }, [["own", "Made by the toolkit (for a local name)"], ["files", "Certificate files, such as certbot's (for a real domain)"]].map(([v, t]) => h("option", { value: v, selected: v === s.mode }, t)));
    const cert = h("input", { id: "sa-cert", value: s.cert, spellcheck: "false", placeholder: "/path/to/fullchain.pem", disabled: !admin }), key = h("input", { id: "sa-key", value: s.key, spellcheck: "false", placeholder: "/path/to/privkey.pem", disabled: !admin });
    const files = h("div", { hidden: s.mode !== "files" }, h("label", { for: "sa-cert" }, "Certificate file on the server"), cert, h("label", { for: "sa-key" }, "Key file on the server"), key);
    mode.addEventListener("change", () => { files.hidden = mode.value !== "files"; });
    const redirect = h("input", { type: "checkbox", id: "sa-redirect", checked: s.redirect, disabled: !admin }), save = h("button", { class: "primary", type: "button", disabled: !admin }, "Save and apply");
    save.addEventListener("click", async () => {
      save.disabled = true; say("Applying…", true);
      try { d = await api.put("/api/site", { names: names.value.split(/[\s,]+/).filter(Boolean), https: https.checked, port: +port.value, mode: mode.value, cert: cert.value.trim(), key: key.value.trim(), redirect: redirect.checked }); say("Saved. It is in effect now; no restart is needed.", true); draw(); }
      catch (e) { say(e.message); save.disabled = false; }
    });
    const own = d.certificate?.authority, first = d.names.find((n) => n.url && n.lookup === "this machine") || d.names[0], caUrl = first ? `http://${first.name}${d.http_port === 80 ? "" : ":" + d.http_port}/api/site/ca.crt` : "";
    body.replaceChildren(h("div", { class: "card" }, h("h2", {}, "Names and HTTPS"),
        h("p", { class: "small" }, "The names people type to reach this site on your network. HTTPS is what lets the site be installed as an app and send push notifications, and it keeps passwords private on the network. The plain address keeps working beside it."),
        d.missing ? h("p", { class: "notice" }, "HTTPS is not available: " + d.missing) : "", d.error ? h("p", { class: "msg err" }, d.error) : "", admin ? "" : h("p", { class: "small" }, "Only administrators change this."),
        h("label", { for: "sa-names" }, "Names, one per line"), names, h("p", { class: "small" }, `${d.suggested} is found by phones and computers on the same network without any setup.`),
        h("div", { class: "gap" }, h("label", { for: "sa-https", class: "check" }, https, " Serve the site over HTTPS")),
        h("label", { for: "sa-port" }, "HTTPS port"), port, h("label", { for: "sa-mode" }, "Certificate"), h("div", {}, mode), files,
        h("div", { class: "gap" }, h("label", { for: "sa-redirect", class: "check" }, redirect, " Send visits to these names from the plain address to HTTPS (turn on once every device trusts it)")),
        h("div", { class: "btnrow" }, save)),
      d.names.length ? h("div", { class: "card gap" }, h("h2", {}, "Status"), h("p", {}, d.running ? `HTTPS is on${d.certificate?.expires ? `; the certificate is good until ${d.certificate.expires}${s.mode === "own" ? " and renews itself" : ""}` : ""}.` : "HTTPS is off."),
        h("ul", { class: "runs" }, d.names.map((n) => h("li", {}, n.url ? h("a", { href: n.url }, n.url) : n.name, ` · ${{ "this machine": "points here", "another machine": "points to ANOTHER machine", "not found": "not found on the network" }[n.lookup]} (as seen from the server)`, n.advice ? h("div", { class: "small" }, n.advice) : "")))) : "",
      own ? h("div", { class: "card gap" }, h("h2", {}, "Trust it on each device (once)"),
        h("p", {}, "The certificate is made here, so each phone and computer must be told to trust it. It can vouch only for the names above, for nothing else. If you change the names, repeat this on each device."),
        h("h3", {}, "iPhone or iPad"), h("ol", {}, h("li", {}, "In Safari open ", h("a", { href: "/api/site/ca.crt" }, caUrl), " and allow the download."),
          h("li", {}, "Settings > General > VPN & Device Management: tap the profile and Install. Check that its SHA-256 fingerprint is the one below."),
          h("li", {}, "Settings > General > About > Certificate Trust Settings: turn it on."), h("li", {}, "In Safari open ", h("strong", {}, first.url), ", tap Share, then Add to Home Screen."),
          h("li", {}, "Open the app from its icon, sign in, and turn on push under Settings > Notifications.")),
        h("h3", {}, "Android"), h("p", {}, "Download the same file, then install it under Settings > Security > Encryption & credentials > Install a certificate > CA certificate. Open the HTTPS address in Chrome and choose Install app."),
        h("h3", {}, "Computer"), h("p", {}, "Download the same file and add it as a trusted root: Keychain Access on a Mac (then Always Trust), Trusted Root Certification Authorities on Windows, or Chrome's certificate manager on Linux."),
        h("p", {}, "Fingerprint of ", h("strong", {}, own.name), " (SHA-256):"), h("p", { class: "fingerprint" }, own.sha256)) : "");
  }
  draw();
}
