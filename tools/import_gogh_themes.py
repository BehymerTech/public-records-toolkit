"""Turn the Gogh terminal colour schemes (https://github.com/Gogh-Co/Gogh, MIT or Apache-2.0) into toolkit themes.

    python3 tools/import_gogh_themes.py PATH/TO/gogh/data/themes.json

Writes ui/static/themes-gogh.json. Each Gogh scheme (background, foreground and 16 ANSI colours) becomes the same tokens the
built-in themes use (see themes.css), derived like this:
  bg = background, fg = foreground, surfaces and lines = bg mixed a little toward fg (light schemes: surface toward white),
  muted = fg mixed toward bg, accent = blue, ok = green, err = red, warn = yellow, button = accent with bg or black/white text.
Any colour that would fall below WCAG AA (4.5:1) against what it sits on is moved toward white or black, keeping its hue,
until it passes; tests/test_themes.py checks every imported theme the same way it checks the built-in ones. A scheme that
cannot be made to pass is left out and counted. The picker lists the built-in themes first; these load only when
Settings > Appearance > More themes is opened.
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "ui" / "static" / "themes-gogh.json"
AA = 4.6                                                         # a little over 4.5 so rounding to hex never drops below
DARK_CHART = {"vz-s1": "#338ced", "vz-s2": "#e76624", "vz-s3": "#00a888", "vz-s4": "#d28e05", "vz-s5": "#e24d8b",
              "vz-s6": "#0aac23", "vz-s7": "#9887ef", "vz-s8": "#eb6263"}   # chartcolors.css, dark set
SHADOW = {"dark": "0 1px 2px rgb(0 0 0 / 40%)", "light": "0 1px 2px rgb(16 24 40 / 8%), 0 1px 3px rgb(16 24 40 / 6%)"}


def rgb(h):
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h[:6]):
        raise ValueError(h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hexc(c):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in c)


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def lum(c):
    f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (v / 255 for v in c)
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((lum(rgb(hexc(a))), lum(rgb(hexc(b)))), reverse=True)    # measured on the rounded hex, as the test does
    return (la + 0.05) / (lb + 0.05)


def fix(c, against, prefer):
    """c moved the least distance toward white or black (prefer first) so it reaches AA against every colour in `against`."""
    if all(contrast(c, a) >= AA for a in against):
        return c
    for end in (prefer, (0, 0, 0) if prefer == (255, 255, 255) else (255, 255, 255)):
        for i in range(1, 101):
            d = mix(c, end, i / 100)
            if all(contrast(d, a) >= AA for a in against):
                return d
    return None


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "theme"


def author(t):
    """Credit line without contact details: names only (email addresses, @handles and URLs are dropped)."""
    a = t.get("author_name") or t.get("author") or ""
    a = re.sub(r"\S+@\S+|https?://\S+|\(\s*@[\w.-]+\s*\)", "", a)
    a = re.sub(r"\(\s*\)", "", a)
    return re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", a)).strip(" ,")


def convert(t):
    bg, fg = rgb(t["background"]), rgb(t["foreground"])
    col = lambda n: rgb(t["color_%02d" % n])
    scheme = t.get("variant") if t.get("variant") in ("dark", "light") else ("dark" if lum(bg) < 0.18 else "light")
    dark = scheme == "dark"
    out_end = (255, 255, 255) if lum(bg) < 0.18 else (0, 0, 0)           # the direction that adds contrast against bg
    surface = mix(bg, fg, 0.05) if dark else mix(bg, (255, 255, 255), 0.55)
    surface2 = mix(bg, fg, 0.10) if dark else mix(bg, fg, 0.06)
    line = mix(bg, fg, 0.20)
    grounds = [bg, surface, surface2]
    fg = fix(fg, grounds, out_end)
    if fg is None:
        return None
    muted = fix(mix(fg, bg, 0.35), grounds, out_end)
    accent = fix(col(13) if dark else col(5), grounds, out_end)
    ok = fix(col(11) if dark else col(3), [surface], out_end)
    err = fix(col(10) if dark else col(2), [surface, bg], out_end)
    warn = col(12) if dark else col(4)
    warn_bg = mix(surface, warn, 0.14)
    warn = fix(warn, [warn_bg], out_end)
    if None in (muted, accent, ok, err, warn):
        return None
    btn_bg = accent
    btn_fg = max((bg, (0, 0, 0), (255, 255, 255)), key=lambda c: (contrast(c, btn_bg) >= AA, c == bg, contrast(c, btn_bg)))
    if contrast(btn_fg, btn_bg) < AA:
        return None
    v = {"bg": bg, "surface": surface, "surface-2": surface2, "fg": fg, "muted": muted, "line": line, "accent": accent,
         "btn-bg": btn_bg, "btn-fg": btn_fg, "ok": ok, "err": err, "warn": warn, "warn-bg": warn_bg}
    v = {k: hexc(c) for k, c in v.items()}
    v.update({"glow": "none", "shadow": SHADOW[scheme]})
    if dark:
        v.update(DARK_CHART)
    return scheme, v


def main(src):
    data = json.loads(Path(src).read_text())
    themes, seen, skipped = [], set(), []
    for t in sorted(data, key=lambda t: t["name"].lower()):
        try:
            r = convert(t)
        except (KeyError, ValueError):
            r = None
        if r is None:
            skipped.append(t.get("name", "?"))
            continue
        scheme, v = r
        base = "gogh-" + slug(t["name"])
        tid, n = base, 2
        while tid in seen:
            tid, n = f"{base}-{n}", n + 1
        seen.add(tid)
        themes.append({"id": tid, "label": t["name"], "scheme": scheme, "author": author(t), "vars": v})
    OUT.write_text(json.dumps({"source": "https://github.com/Gogh-Co/Gogh",
                               "license": "Gogh colour schemes, MIT (Copyright (c) 2024 Gogh) or Apache-2.0; adjusted for WCAG AA contrast by tools/import_gogh_themes.py",
                               "themes": themes}, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"{len(themes)} themes written to {OUT.relative_to(ROOT)}; {len(skipped)} left out: {', '.join(skipped) or 'none'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
