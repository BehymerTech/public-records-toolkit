import json, unittest
from pathlib import Path
STATIC = Path(__file__).resolve().parents[1] / "ui" / "static"

class Sections(unittest.TestCase):
    """The menu (sections.json) groups the pages (pages.json) into sections of tabs: every tab is a real page, and no menu page is left out."""
    def setUp(self):
        self.pages = {p["id"]: p for p in json.loads((STATIC / "pages.json").read_text())}
        self.sections = json.loads((STATIC / "sections.json").read_text())

    def test_every_tab_is_a_page(self):
        for s in self.sections:
            self.assertTrue(s["tabs"], s["id"])
            for href, label in s["tabs"]:
                self.assertTrue(href.startswith("#") and label, href)
                self.assertIn(href[1:].split("/")[0], self.pages, f"{s['id']}: {href}")
        hrefs = [h for s in self.sections for h, _ in s["tabs"]]
        self.assertEqual(len(hrefs), len(set(hrefs)), "a tab is in two sections")

    def test_no_page_is_lost(self):
        reached = {h[1:].split("/")[0] for s in self.sections for h, _ in s["tabs"]}
        self.assertEqual(sorted(p for p, v in self.pages.items() if v.get("nav") is not False and p not in reached), [])

    def test_menu_is_short(self):
        main = [s for s in self.sections if s.get("menu") not in (False, "utility")]
        self.assertLessEqual(len(main), 6)

if __name__ == "__main__":
    unittest.main()
