import json, re, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "ui" / "static"
TOKENS = ["bg", "surface", "surface-2", "fg", "muted", "line", "accent", "btn-bg", "btn-fg", "ok", "err", "warn", "warn-bg", "glow", "shadow"]

def parse_themes():
    css = (STATIC / "themes.css").read_text()
    out = {}
    for name, body in re.findall(r'\[data-theme="([\w-]+)"\]\s*\{(.*?)\n\}', css, re.S):
        out[name] = {k: v.strip() for k, v in re.findall(r"--([\w-]+):([^;]+);", body)}
    return out

def lum(hex_):
    h = hex_.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)

class ThemeTests(unittest.TestCase):
    themes = parse_themes()
    listed = json.loads((STATIC / "themes.json").read_text())

    def test_every_listed_theme_has_a_complete_palette(self):
        self.assertEqual({t["id"] for t in self.listed}, set(self.themes))
        for name, vals in self.themes.items():
            self.assertEqual([t for t in TOKENS if t not in vals], [], name)

    def test_at_least_the_requested_themes_exist(self):
        for want in ("light", "dark", "solarized-light", "solarized-dark", "monokai", "neon-night"):
            self.assertIn(want, self.themes)

    def test_text_contrast_meets_wcag_aa(self):
        pairs = [("fg", "bg"), ("fg", "surface"), ("fg", "surface-2"), ("muted", "bg"), ("muted", "surface"), ("muted", "surface-2"),
                 ("accent", "bg"), ("accent", "surface"), ("accent", "surface-2"), ("btn-fg", "btn-bg"),
                 ("ok", "surface"), ("err", "surface"), ("err", "bg"), ("warn", "warn-bg")]
        low = []
        for name, v in self.themes.items():
            for a, b in pairs:
                c = contrast(v[a], v[b])
                if c < 4.5:
                    low.append(f"{name}: {a} on {b} = {c:.2f}")
        self.assertEqual(low, [])

    def test_style_sheet_uses_tokens_not_literal_colors(self):
        css = (STATIC / "style.css").read_text()
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b", css), [])

    def test_scheme_matches_declared_color_scheme(self):
        css = (STATIC / "themes.css").read_text()
        for t in self.listed:
            block = re.search(r'\[data-theme="%s"\]\s*\{(.*?)\n\}' % t["id"], css, re.S).group(1)
            self.assertIn(f"color-scheme: {t['scheme']}", block, t["id"])

if __name__ == "__main__":
    unittest.main()
