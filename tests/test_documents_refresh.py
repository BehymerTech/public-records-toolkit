import tempfile, unittest
from pathlib import Path

from datastore import documents, store


class RefreshTest(unittest.TestCase):
    def test_new_file_is_picked_up(self):
        with tempfile.TemporaryDirectory() as d:
            case = Path(d)
            (case / "config").mkdir(); (case / "deliverables").mkdir(); (case / "datastore").mkdir()
            (case / "config" / "documents.yaml").write_text("documents:\n  - glob: deliverables/*.md\n    group: Reports\n")
            (case / "deliverables" / "a.md").write_text("# First\n")
            db = case / "datastore" / "case.db"
            store.connect(db).close()
            opened = []
            def factory():
                opened.append(1); return store.connect(db)
            documents._last.clear()
            self.assertTrue(documents.refresh(factory, case, min_interval=0))
            self.assertFalse(documents.refresh(factory, case, min_interval=0))      # nothing changed: no reload
            self.assertEqual(len(opened), 1)
            (case / "deliverables" / "b.md").write_text("# Second\n")
            self.assertFalse(documents.refresh(factory, case, min_interval=3600))   # within the interval: not checked
            self.assertTrue(documents.refresh(factory, case, min_interval=0))
            con = store.connect(db)
            self.assertEqual(sorted(r[0] for r in con.execute("SELECT title FROM documents")), ["First", "Second"])
            con.close()


if __name__ == "__main__":
    unittest.main()
