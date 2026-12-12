import shutil, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import links_tidy, store

class Tidy(unittest.TestCase):
    def test_repeats_of_automatic_links_are_set_aside_keeping_the_original_and_can_be_restored(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        con = store.connect(tmp / "c.db")
        p, o = store.person(con, "Alex Roe")[0], store.named(con, "Business", "Acme Schools")
        def link(created, basis, note="auto:employment", kind="employed by"):
            i = store.new_id()
            con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,note,basis,created,status) VALUES (?,?,?,?,?,?,?,'confirmed')", (i, p, o, kind, note, basis, created)); return i
        first, second = link("2026-01-01", "first record 2016"), link("2026-02-01", "second record 2017")
        manual1, manual2 = link("2026-01-01", "a person's evidence", note="", kind="advisor to"), link("2026-02-01", "other evidence", note="", kind="advisor to")
        con.commit()
        r = links_tidy.dedupe(con)
        self.assertEqual(r, {"groups": 1, "removed": 1, "kept": 1})
        self.assertEqual({x[0] for x in con.execute("SELECT id FROM links")}, {first, manual1, manual2})                  # the original stays; hand-made links are never touched
        self.assertIn("second record 2017", con.execute("SELECT basis FROM links WHERE id=?", (first,)).fetchone()[0])      # what the repeat said is not lost
        self.assertEqual(con.execute("SELECT kept_id FROM removed_links WHERE id=?", (second,)).fetchone()[0], first)
        self.assertEqual(links_tidy.restore(con), 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM links").fetchone()[0], 4)

if __name__ == "__main__":
    unittest.main()
