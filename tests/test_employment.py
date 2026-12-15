import datetime, json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import employment, store, tags

TODAY = datetime.date(2026, 12, 10)
EMP = {"employers": [{"entity": "Example City Schools", "aliases": ["Example Public Schools", "Example Town Schools"],
                      "current_within_days": 540, "signals": [{"field": "pay_event"}]}],
       "boards": [{"entity": "Example School Board", "current_within_days": 400}]}
TAGS = """tags:
  - {id: ex-staff, label: EX-Staff, any: [{link: {kind: employed by, to: Example City Schools}}]}
  - {id: ex-former, label: EX-Former-Staff, any: [{link: {kind: formerly employed by, to: Example City Schools}}]}
  - {id: ex-board, label: EX-Board, any: [{link: {kind: board member of, to: Example School Board}}]}
"""

class Employment(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "config").mkdir(); (self.tmp / "datastore").mkdir()
        (self.tmp / "config" / "tags.yaml").write_text(TAGS)
        self.con = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(self.con.close)
        c = self.con
        self.new = store.person(c, "Ann New")[0]; self.old = store.person(c, "Bob Old")[0]; self.none = store.person(c, "Cy Nopay")[0]
        store.add_fact(c, self.new, "pay_event", "$ 10", date="2026-09-01", loaded_from="t")
        store.add_fact(c, self.old, "pay_event", "$ 10", date="2023-01-01", loaded_from="t")
        store.add_fact(c, self.none, "pay_event", "$ 10", date="", loaded_from="t")          # undated: no evidence
        self.board = store.named(c, "Business", "Example School Board")
        self.m1, self.m2 = store.person(c, "Dee Member")[0], store.person(c, "Eve Former")[0]
        for d, names in (("2026-11-01", {"Dee Member": "Yes", "Fay Added": "No"}), ("2024-01-01", {"Eve Former": "Yes"})):
            store.upsert_board_note(c, "t", "r" + d, "vote", d, ballots_json=json.dumps(names), board_id=self.board)
        c.commit()

    def kinds(self, pid):
        return sorted(r[0] for r in self.con.execute("SELECT kind FROM links WHERE a_entity_id=? AND note=?", (pid, employment.AUTO)))

    def test_links_and_tags_follow_the_evidence(self):
        rep = employment.apply(self.con, employment.validate(EMP), TODAY)
        self.assertEqual(rep["employers"]["Example City Schools"]["current"], 1)
        self.assertEqual((self.kinds(self.new), self.kinds(self.old), self.kinds(self.none)), (["employed by"], ["formerly employed by"], []))
        self.assertEqual((self.kinds(self.m1), self.kinds(self.m2)), (["board member of"], ["former board member of"]))
        org = employment.find_org(self.con, "Example Town Schools")                     # aliases resolve to the entity
        self.assertEqual(org, employment.find_org(self.con, "Example City Schools"))
        done = tags.apply(self.con, tags.load_rules(self.tmp))
        got = {t: set(done["tags"][t].get("ids", [])) if "ids" in done["tags"][t] else None for t in done["tags"]}
        self.assertEqual({r[0] for r in self.con.execute("SELECT entity_id FROM entity_tags WHERE tag_id='ex-staff'")}, {self.new})
        self.assertEqual({r[0] for r in self.con.execute("SELECT entity_id FROM entity_tags WHERE tag_id='ex-former'")}, {self.old})
        self.assertIn(self.m1, {r[0] for r in self.con.execute("SELECT entity_id FROM entity_tags WHERE tag_id='ex-board'")})

    def test_a_newer_record_moves_a_person_back_to_current_and_reruns_do_not_duplicate(self):
        employment.apply(self.con, employment.validate(EMP), TODAY); employment.apply(self.con, employment.validate(EMP), TODAY)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM links WHERE a_entity_id=?", (self.old,)).fetchone()[0], 1)
        store.add_fact(self.con, self.old, "pay_event", "$ 5", date="2026-10-01", loaded_from="t")
        employment.apply(self.con, employment.validate(EMP), TODAY)
        self.assertEqual(self.kinds(self.old), ["employed by"])

    def test_hand_made_links_are_kept_and_not_duplicated_and_same_name_people_are_skipped(self):
        org = employment.find_org(self.con, "Example City Schools") or store.named(self.con, "Business", "Example City Schools")
        self.con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,note) VALUES ('h1',?,?,'employed by','confirmed','by hand','mine')", (self.new, org))
        store.person(self.con, "Dee Member", "ZZ1"); store.person(self.con, "Dee Member", "ZZ2")      # now two people share the name
        rep = employment.apply(self.con, employment.validate(EMP), TODAY)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM links WHERE a_entity_id=? AND b_entity_id=?", (self.new, org)).fetchone()[0], 1)
        self.assertTrue(any("Dee Member" in s for s in rep["skipped"]))

    def test_self_reported_jobs_make_links_marked_self_reported_until_a_record_agrees(self):
        rules = employment.validate({"employers": [{"entity": "Example City Schools", "current_within_days": 540, "signals": [
            {"field": "pay_event"}, {"field": "employment", "matches": "Example City", "span": True, "self_reported": True}]}]})
        a, b, c = (store.person(self.con, n)[0] for n in ("Ann Resume", "Bob Resume", "Cy Resume"))
        store.add_fact(self.con, a, "employment", "Teacher, Example City Schools (Jan 2020 \u2013 present)", date="2020-01-01", loaded_from="t")        # only a profile says so
        store.add_fact(self.con, b, "employment", "Aide, Example City Schools (Jan 2015 \u2013 Jun 2018)", date="2015-01-01", loaded_from="t")          # ended long ago
        store.add_fact(self.con, c, "employment", "Clerk, Example City Schools (Feb 2019 \u2013 present)", date="2019-02-01", loaded_from="t")
        store.add_fact(self.con, c, "pay_event", "$ 9", date="2026-10-01", loaded_from="t")                                                        # and a pay record agrees
        employment.apply(self.con, rules, TODAY)
        got = {r[0]: r[1:] for r in self.con.execute("SELECT a_entity_id, kind, status, basis FROM links WHERE note=?", (employment.AUTO,))}
        self.assertEqual(got[a][:2], ("employed by", "self_reported")); self.assertIn("self-reported only", got[a][2])
        self.assertEqual(got[b][:2], ("formerly employed by", "self_reported"))
        self.assertEqual(got[c][:2], ("employed by", "confirmed")); self.assertNotIn("self-reported only", got[c][2])
        store.add_fact(self.con, a, "pay_event", "$ 9", date="2026-11-01", loaded_from="t"); employment.apply(self.con, rules, TODAY)           # a record arrives later
        self.assertEqual(self.con.execute("SELECT status FROM links WHERE a_entity_id=? AND note=?", (a, employment.AUTO)).fetchone()[0], "confirmed")

    def test_span_end_dates(self):
        d = datetime.date
        self.assertEqual(employment._span_end("X (Feb 2017 \u2013 Oct 2024)", TODAY), d(2024, 10, 31))
        self.assertEqual(employment._span_end("X (Jan 2020 \u2013 Dec 2021)", TODAY), d(2021, 12, 31))
        self.assertEqual(employment._span_end("X (Jul 2026 \u2013 present)", TODAY), TODAY)
        self.assertIsNone(employment._span_end("no dates here", TODAY))

    def test_bad_rules_are_reported_not_raised(self):
        (self.tmp / "config" / "employers.yaml").write_text("employers:\n  - entity: X\n")
        self.assertIn("signal", employment.refresh(self.con, self.tmp)["problem"])

if __name__ == "__main__":
    unittest.main()


class Exclude(unittest.TestCase):
    def test_a_board_seat_listed_as_a_job_is_not_employment(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        con = store.connect(tmp / "case.db"); self.addCleanup(con.close)
        a, b = store.person(con, "Gil Member")[0], store.person(con, "Hal Teacher")[0]
        store.add_fact(con, a, "employment", "School Board Member, Example City Schools (Jan 2022 \u2013 present)", date="2022-01-01", loaded_from="t")
        store.add_fact(con, b, "employment", "Teacher, Example City Schools (Jan 2022 \u2013 present)", date="2022-01-01", loaded_from="t")
        rules = {"employers": [{"entity": "Example City Schools", "signals": [{"field": "employment", "matches": "Example City", "span": True,
                                                                              "self_reported": True, "exclude": "Board Member"}]}]}
        employment.apply(con, employment.validate(rules), TODAY)
        k = lambda p: [r[0] for r in con.execute("SELECT kind FROM links WHERE a_entity_id=? AND note=?", (p, employment.AUTO))]
        self.assertEqual((k(a), k(b)), ([], ["employed by"]))
        with self.assertRaises(employment.RuleError):
            employment.validate({"employers": [{"entity": "X", "signals": [{"field": "employment", "exclude": "("}]}]})

