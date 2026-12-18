#!/usr/bin/env python3
"""Re-take the README screenshots from a running toolkit server (use the synthetic sample case only: screenshots are published).

    python3 tools/screenshots.py http://127.0.0.1:8771 [--only sweeps-light] [--chrome /usr/bin/google-chrome]

Starts headless Chrome, opens each page listed in SHOTS (hash route, theme, width), waits for it to load and writes docs/screenshots/<name>.png.
A sample case with no accounts shows a set-up-login form; the tool takes the "continue without login" choice for its own browser session.
Needs Chrome or Chromium and the Python `websockets` package."""
import argparse, asyncio, base64, json, shutil, subprocess, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
# name: (route, theme, width, height, optional JavaScript run after the page loads, before the picture)
SHOTS = {
    "menu-light": ("#entities/70dc450a-e929-446e-9dee-9db97426d733", "light", 1400, 700,
                   "(async () => { const q = document.getElementById('hs-q'); q.focus(); q.value = 'jor'; q.dispatchEvent(new Event('input')); await new Promise(r => setTimeout(r, 1200)); })()"),
    "actions-neon-night": ("#triage", "neon-night", 1400, 900, ""),
    "board-notes-neon-night": ("#boards/notes", "neon-night", 1400, 900, ""),
    "connectors-neon-night": ("#workflows/connectors", "neon-night", 1400, 900, ""),
    "phone-triage-light": ("#triage", "light", 402, 874, ""),
    "phone-menu-light": ("#evidence", "light", 402, 874, "document.getElementById('navtoggle').click()"),
    "connectors-light": ("#workflows/connectors", "light", 1400, 900, ""),
    "connectors-neon-night": ("#workflows/connectors", "neon-night", 1400, 900, ""),
    "caserules-light": ("#caserules", "light", 1400, 900, "document.querySelector('details.gap')?.removeAttribute('open')"),
    "packet-light": ("#share/packet", "light", 1400, 1100,
                     "(async () => { const f = document.getElementById('pk-q'); f.value = 'on'; f.dispatchEvent(new Event('input')); await new Promise(r => setTimeout(r, 900));"
                     " [...document.querySelectorAll('button.link')].find(b => b.textContent.startsWith('add all'))?.click();"
                     " document.getElementById('pk-title').value = 'Findings for counsel'; document.getElementById('pk-aud').value = 'counsel';"
                     " [...document.querySelectorAll('button.primary')].find(b => b.textContent === 'Preview')?.click(); })()"),
    "boardwatch-light": ("#workflows/boardwatch/riverton-board", "light", 1400, 1000, ""),
    "same-address-light": ("#entities/a87417a4-3b56-4ad2-8e17-1e4744d9c8df", "light", 1400, 1000, ""),
    "sweeps-light": ("#workflows/sweeps/riverton-staff", "light", 1400, 1000,
                     "[...document.querySelectorAll('tbody button.link')].find(b => b.textContent.startsWith('Twinley'))?.click()"),
}

def chrome_path(given):
    for c in [given, "google-chrome", "chromium", "chromium-browser"]:
        if c and shutil.which(c):
            return shutil.which(c)
    raise SystemExit("no Chrome or Chromium found: pass --chrome")

async def shoot(ws_url, base, name, route, theme, w, h, js):
    import websockets
    async with websockets.connect(ws_url, max_size=50 * 2**20) as ws:
        n = 0
        async def call(method, **params):
            nonlocal n
            n += 1; me = n
            await ws.send(json.dumps({"id": me, "method": method, "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == me:
                    if "error" in m:
                        raise RuntimeError(f"{method}: {m['error']}")
                    return m.get("result", {})
        phone = w <= 500                                   # a phone-sized shot is taken as an iPhone 17 Pro: 402 x 874 CSS pixels at 3x, the phone's Safari
        await call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=3 if phone else 1, mobile=phone)
        if phone:
            await call("Emulation.setUserAgentOverride", userAgent="Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1")
        await call("Page.navigate", url=base + "/")
        await asyncio.sleep(1.5)
        await call("Runtime.evaluate", expression=f"sessionStorage.setItem('prt-no-login','1'); localStorage.setItem('prt-theme', {json.dumps(theme)}); 1")
        await call("Page.navigate", url=f"{base}/?theme={theme}{route}")
        await asyncio.sleep(3)
        if js:
            await call("Runtime.evaluate", expression=js, awaitPromise=True)
            await asyncio.sleep(2)
        shot = await call("Page.captureScreenshot", format="png")
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{name}.png").write_bytes(base64.b64decode(shot["data"]))
        print(f"wrote docs/screenshots/{name}.png")

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("base", help="the server's address, e.g. http://127.0.0.1:8771")
    ap.add_argument("--only", action="append", default=[], help="a name from SHOTS (repeatable)")
    ap.add_argument("--chrome", default="")
    a = ap.parse_args()
    names = a.only or list(SHOTS)
    bad = [x for x in names if x not in SHOTS]
    if bad:
        raise SystemExit(f"unknown screenshot: {', '.join(bad)} (known: {', '.join(SHOTS)})")
    prof = tempfile.mkdtemp(prefix="prt-shots-")
    port = 9333
    proc = subprocess.Popen([chrome_path(a.chrome), "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={prof}", "--no-first-run", "--hide-scrollbars", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                ws = next(t["webSocketDebuggerUrl"] for t in tabs if t.get("type") == "page")
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise SystemExit("headless Chrome did not start")
        for nm in names:
            asyncio.run(shoot(ws, a.base.rstrip("/"), nm, *SHOTS[nm]))
    finally:
        proc.terminate(); proc.wait(10); shutil.rmtree(prof, ignore_errors=True)

if __name__ == "__main__":
    main()
