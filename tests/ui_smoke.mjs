// Functional smoke test: open each page of a running toolkit in headless Chrome and report script errors and what each page shows.
// node tests/ui_smoke.mjs <base url> <chrome path> <profile dir> '<json list of [hash, [css selectors that must exist], js to run after load (optional)]>'
import { spawn } from "node:child_process";
const [base, chromePath, profile, pagesJson] = process.argv.slice(2);
const pages = JSON.parse(pagesJson);
const chrome = spawn(chromePath, ["--headless=new", "--remote-debugging-port=0", "--no-sandbox", "--disable-gpu", "--user-data-dir=" + profile, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const wsUrl = await new Promise((resolve, reject) => {
  let buf = ""; const t = setTimeout(() => reject(new Error("chrome did not start")), 20000);
  chrome.stderr.on("data", (d) => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) { clearTimeout(t); resolve(m[1]); } });
});
const port = new URL(wsUrl).port;
let target;
for (let i = 0; i < 50 && !target; i++) { try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((x) => x.type === "page"); } catch {} if (!target) await sleep(200); }
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const waiting = new Map(), errors = [];
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id && waiting.has(d.id)) { waiting.get(d.id)(d); waiting.delete(d.id); }
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
  if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") errors.push(d.params.args.map((a) => a.value || a.description).join(" "));
  if (d.method === "Log.entryAdded" && d.params.entry.level === "error" && !/favicon/.test(d.params.entry.url || "")) errors.push(d.params.entry.text + " " + (d.params.entry.url || ""));
};
const send = (method, params = {}) => new Promise((r) => { const i = ++id; waiting.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expr) => (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result?.result?.value;
await send("Runtime.enable"); await send("Log.enable"); await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: base + "/" }); await sleep(1200);
await ev(`sessionStorage.setItem("prt-no-login","1"); localStorage.setItem("prt-theme","dark"); 1`);
const report = [];
for (const [hash, selectors, js] of pages) {
  errors.length = 0;
  await send("Page.navigate", { url: base + "/" + hash }); await sleep(300); await send("Page.reload"); await sleep(1000);
  const probe = `JSON.stringify(${JSON.stringify(selectors)}.map((s) => !!document.querySelector(s)))`;
  let found = await ev(probe);                                     // checked before the page is used; a slow page (several API calls) gets up to 8 s more
  for (let t = 0; t < 40 && JSON.parse(found).includes(false); t++) { await sleep(200); found = await ev(probe); }
  const heading = await ev(`(document.querySelector("#page h2")||{}).textContent||""`);
  let after = null;
  if (js) { after = await ev(`(async () => { ${js} })()`); await sleep(800); }
  report.push({ hash, missing: selectors.filter((s, i) => !JSON.parse(found)[i]), errors: [...errors], after, heading });
}
console.log(JSON.stringify(report));
ws.close(); chrome.kill();
