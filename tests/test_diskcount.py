import json, tempfile, unittest
from pathlib import Path
from datastore import diskcount

def make_pdf(path, pages):
    import pymupdf
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page()
    doc.save(path); doc.close()

class DiskCount(unittest.TestCase):
    def test_counts_items_and_collections_with_pages(self):
        try:
            import pymupdf  # noqa: F401
        except ImportError:
            self.skipTest("PyMuPDF not installed")
        with tempfile.TemporaryDirectory() as d:
            case = Path(d)
            items = case / "evidence" / "items" / "EV-0001-x" / "originals"; items.mkdir(parents=True)
            make_pdf(items / "a.pdf", 3)
            (items.parent / "text").mkdir(); make_pdf(items.parent / "text" / "a.pdf", 5)   # derived: bytes only
            raw = case / "evidence" / "raw-collections" / "cache"; raw.mkdir(parents=True)
            make_pdf(raw / "b.pdf", 2); (raw / "c.txt").write_text("hello")
            out = diskcount.count(case)
            self.assertEqual(out["folders"]["items"]["pdf_pages"], 3)
            self.assertEqual(out["folders"]["items"]["files"], 2)
            self.assertEqual(out["folders"]["raw-collections"]["pdfs"], 1)
            self.assertEqual(out["total"]["pdf_pages"], 5)
            self.assertEqual(out["total"]["files"], 4)
            self.assertEqual(diskcount.last(case)["total"]["pdf_pages"], 5)
            cache = json.loads((case / "datastore" / ".pdf-pages.json").read_text())
            self.assertEqual(sorted(cache.values()), [2, 3])
            make_pdf(raw / "d.pdf", 4)                                                      # a recount picks up new files
            self.assertEqual(diskcount.count(case)["total"]["pdf_pages"], 9)

    def test_no_evidence_folder(self):
        with tempfile.TemporaryDirectory() as d:
            out = diskcount.count(d)
            self.assertEqual(out["total"]["files"], 0)
            self.assertEqual(out["folders"], {})

if __name__ == "__main__":
    unittest.main()
