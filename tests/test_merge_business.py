import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

class BusinessMergeCarries(unittest.TestCase):
    def test_a_duplicate_business_carries_everything_and_repeats_are_not_doubled(self):
        import tempfile, shutil
        from pathlib import Path
        from datastore import merge, store
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        con = store.connect(tmp / "c.db")
        keep, lost = store.named(con, "Business", "Riverton Public Schools"), store.named(con, "Business", "RPS")
        p1, p2 = store.person(con, "Alex Roe")[0], store.person(con, "Sam Poe")[0]
        for a, b, kind in ((p1, keep, "employed by"), (p1, lost, "employed by"), (p2, lost, "employed by"), (p2, lost, "formerly employed by")):
            con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,note,created) VALUES (?,?,?,?,?,?)", (store.new_id(), a, b, kind, "auto:employment", store.today()))
        for al in ("Riverton City Schools", "Riverton Public Schools", "RPS Board"):
            store.add_alias(con, lost, al, "config")
        store.add_alias(con, keep, "Riverton City Schools", "config")
        store.add_fact(con, lost, "website", "https://example.org/rps")
        con.commit()
        r = merge.merge(con, keep, [lost])
        self.assertEqual(r["facts_moved"], 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM links WHERE b_entity_id=?", (keep,)).fetchone()[0], 3)       # p1 once, p2 twice (two different labels)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM links WHERE b_entity_id=?", (lost,)).fetchone()[0], 0)
        self.assertEqual(sorted(x[0] for x in con.execute("SELECT alias FROM entity_aliases WHERE entity_id=?", (keep,))), ["RPS", "RPS Board", "Riverton City Schools"])
        merge.undo(con, r["merge_ids"][0])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM links WHERE b_entity_id=?", (lost,)).fetchone()[0], 3)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM links WHERE b_entity_id=?", (keep,)).fetchone()[0], 1)

if __name__ == "__main__":
    unittest.main()
