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

    def test_gogh_themes_are_complete_unique_and_readable(self):
        data = json.loads((STATIC / "themes-gogh.json").read_text())
        self.assertIn("Gogh", data["license"])
        gogh = data["themes"]
        self.assertGreater(len(gogh), 1000)
        ids = [t["id"] for t in gogh]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(re.fullmatch(r"gogh-[a-z0-9-]+", i) for i in ids))
        self.assertFalse(set(ids) & {t["id"] for t in self.listed})
        for t in gogh:
            self.assertIn(t["scheme"], ("dark", "light"), t["id"])
            self.assertEqual([k for k in TOKENS if k not in t["vars"]], [], t["id"])
        pairs = [("fg", "bg"), ("fg", "surface"), ("fg", "surface-2"), ("muted", "bg"), ("muted", "surface"), ("muted", "surface-2"),
                 ("accent", "bg"), ("accent", "surface"), ("accent", "surface-2"), ("btn-fg", "btn-bg"),
                 ("ok", "surface"), ("err", "surface"), ("err", "bg"), ("warn", "warn-bg")]
        low = [f"{t['id']}: {a} on {b}" for t in gogh for a, b in pairs if contrast(t["vars"][a], t["vars"][b]) < 4.5]
        self.assertEqual(low, [])
        for want in ("gogh-dracula", "gogh-nord", "gogh-gruvbox-dark", "gogh-github-light"):
            self.assertIn(want, ids)

    def test_decision_buttons_are_readable_in_every_theme(self):
        """go, stop and no: the theme's text on 16% (26% when pointed at) of its green, amber or red over the surface. The Gogh themes use no tint."""
        self.assertIn('[data-theme^="gogh-"] :is(button.go, button.stop, button.no) { --tint:0%;', (STATIC / "style.css").read_text())
        def rgb(c): return [int(c[i:i + 2], 16) for i in (1, 3, 5)]
        def mix(tone, base, share): return "#" + "".join(f"{round(t * share + b * (1 - share)):02x}" for t, b in zip(rgb(tone), rgb(base)))
        low = [f"{n}: {k} {share}" for n, v in self.themes.items() for k in ("ok", "warn", "err") for share in (0.16, 0.26) if contrast(v["fg"], mix(v[k], v["surface"], share)) < 4.5]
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
