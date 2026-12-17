#!/usr/bin/env python3
"""Save a public recording from a link. stdin: {"case_dir", "url", "keep"?, "max_hours"?}; stdout: a JSON summary.
Reads the page's details with yt-dlp (title, channel, upload date, length), refuses a playlist, a live stream that has not ended, or a recording
over max_hours, downloads it (video up to 720p, or the sound only), and moves it into <case>/dropbox/inbox with a .source.json naming the page.
The dropbox's text step transcribes it and its evidence step files it (runner/pipeline.py). No login or cookies are used. Standard library only."""
import datetime as dt, json, re, shutil, subprocess, sys, tempfile
from pathlib import Path

def main():
    a = json.load(sys.stdin)
    url = str(a.get("url") or "").strip()
    if not re.match(r"https?://[^\s/]+/\S*$", url):
        raise SystemExit("give the full address of the recording's page (https://...)")
    exe = shutil.which("yt-dlp")
    if not exe:
        raise SystemExit("yt-dlp is not installed on this machine")
    case = Path(a["case_dir"])
    keep = "audio" if str(a.get("keep") or "video").lower().startswith("a") else "video"
    max_h = float(a.get("max_hours") or 6)
    base = [exe, "--no-playlist", "--no-cookies-from-browser", "--no-warnings", "--socket-timeout", "60"]
    p = subprocess.run(base + ["-J", url], capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        raise SystemExit("the page could not be read: " + (p.stderr.strip().splitlines() or ["no details"])[-1][:300])
    info = json.loads(p.stdout)
    if info.get("_type") == "playlist":
        raise SystemExit("that is a playlist or channel: give one recording's page")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise SystemExit("the stream has not ended yet: capture it after it is over")
    if (info.get("duration") or 0) > max_h * 3600:
        raise SystemExit(f"the recording is {info['duration'] / 3600:.1f} hours long, over the {max_h:g}-hour limit")
    fmt = ["-f", "bestaudio/best", "-x", "--audio-format", "m4a"] if keep == "audio" else ["-f", "bv*[height<=720]+ba/b[height<=720]/b", "--merge-output-format", "mp4"]
    with tempfile.TemporaryDirectory(dir=case) as tmp:
        p = subprocess.run(base + fmt + ["--restrict-filenames", "-o", f"{tmp}/%(upload_date>%Y%m%d|undated)s_%(title).80B_%(id)s.%(ext)s", url], capture_output=True, text=True, timeout=7000)
        files = [f for f in Path(tmp).iterdir() if f.is_file() and not f.name.endswith((".part", ".ytdl"))]
        if p.returncode != 0 or not files:
            raise SystemExit("the download failed: " + (p.stderr.strip().splitlines() or ["no file"])[-1][:300])
        f = max(files, key=lambda x: x.stat().st_size)
        inbox = case / "dropbox" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        dest = inbox / f.name
        n = 1
        while dest.exists():
            dest = inbox / f"{f.stem}-{n}{f.suffix}"; n += 1
        day = info.get("upload_date") or ""
        when = f"{day[:4]}-{day[4:6]}-{day[6:]}" if len(day) == 8 else "date not given"
        src = {"url": info.get("webpage_url") or url, "title": info.get("title") or f.stem,
               "provided": f"downloaded from {info.get('webpage_url') or url} with yt-dlp on {dt.date.today().isoformat()} ({keep}); "
                           f"\"{info.get('title') or ''}\" by {info.get('uploader') or info.get('channel') or 'unknown'}, posted {when}, {int(info.get('duration') or 0) // 60} min"}
        dest.with_name(dest.name + ".source.json").write_text(json.dumps(src, indent=1))      # first, so the dropbox never sees the recording without it
        shutil.move(str(f), dest)
    print(json.dumps({"summary": f"saved \"{src['title']}\" ({int(info.get('duration') or 0) // 60} min, {dest.stat().st_size // 1048576} MB) to the dropbox: it is transcribed and filed as evidence in the next few minutes",
                      "file": dest.name, "url": src["url"]}))

if __name__ == "__main__":
    main()
