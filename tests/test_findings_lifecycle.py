import csv, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import claims, findings, store

class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)
        self.csv = self.tmp / "findings.csv"
        with open(self.csv, "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["name", "category", "status", "issue"])
            for n, st in (("Ann Lee", "open"), ("Bob Fox", "watch"), ("Cy Poe", "open")):
                w.writerow([n, "note", st, "issue of " + n])
        claims.import_findings_csv(self.con, self.csv)
        self.ids = dict(self.con.execute("SELECT e.name, f.id FROM findings f JOIN entities e ON e.id=f.entity_id"))

    def status(self, name):
        return self.con.execute("SELECT status, status_manual FROM findings WHERE id=?", (self.ids[name],)).fetchone()

    def test_one_and_many_change_history_is_kept_and_unchanged_ones_are_not_logged(self):
        r = findings.set_status(self.con, [self.ids["Ann Lee"], self.ids["Cy Poe"], self.ids["Bob Fox"]], "resolved", "bulk")
        self.assertEqual((r["changed"], r["unchanged"], r["missing"]), (3, 0, []))
        self.assertEqual(self.status("Ann Lee"), ("resolved", 1))
        r = findings.set_status(self.con, [self.ids["Ann Lee"], "no-such"], "resolved")
        self.assertEqual((r["changed"], r["unchanged"], r["missing"]), (0, 1, ["no-such"]))
        findings.set_status(self.con, [self.ids["Ann Lee"]], "closed")
        h = findings.history(self.con, self.ids["Ann Lee"])
        self.assertEqual([(x["old_status"], x["new_status"]) for x in h], [("resolved", "closed"), ("open", "resolved")])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM finding_history").fetchone()[0], 4)

    def test_bad_input_is_refused(self):
        for ids, st in (([self.ids["Ann Lee"]], ""), ([self.ids["Ann Lee"]], "x" * 61), ([], "open"), (["a"] * 1 + [str(i) for i in range(501)], "open")):
            with self.assertRaises(ValueError): findings.set_status(self.con, ids, st)

    def test_a_reload_of_the_source_file_keeps_a_status_set_by_hand_and_updates_the_rest(self):
        findings.set_status(self.con, [self.ids["Ann Lee"]], "cleared")
        with open(self.csv, "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["name", "category", "status", "issue"])
            for n in ("Ann Lee", "Bob Fox", "Cy Poe"):
                w.writerow([n, "note", "reloaded", "issue of " + n])
        claims.import_findings_csv(self.con, self.csv)
        self.assertEqual(self.status("Ann Lee"), ("cleared", 1)); self.assertEqual(self.status("Bob Fox"), ("reloaded", 0))

if __name__ == "__main__":
    unittest.main()
