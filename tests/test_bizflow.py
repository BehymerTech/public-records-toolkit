import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import bizflow, enrich, ingest, store

LIST = (b"990001234|HARBOR NOTE CLUB ||1831 EXAMPLEWOOD DR|RIVERTON|OH|45406-3906|US|03|15-MAY-2022|08-AUG-2022|\n"
        b"111111111|OLD GROUP INC||2 ELM|ERIE|PA|16501|US|07|15-JUL-2020|10-AUG-2020|01-SEP-2021\n")
get = lambda cache: (LIST, "Tue, 08 Dec 2026 10:24:22 GMT", "downloaded in a test")

class FakeApi:
    def get(self, path, params=None):
        if path.endswith("/200097189"):
            return {"data": {"ein": "200097189", "name": "MOZILLA FOUNDATION"}}
        if "/search/" in path and "Listed" in path:
            return {"data": [{"ein": "991111111", "name": "LISTED GOOD CLUB INC", "ntee_cd": "A68", "ruling": 202001, "status": 1, "subsection": 3, "state": "OH", "street": "1 A ST", "city": "X", "zip": "45402"}]}
        return {"data": []}

class Biz(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.con = store.connect(self.case / "datastore" / "case.db")
        self.con.execute("DELETE FROM entities WHERE type='Business'"); self.con.commit()
    def tearDown(self):
        self.con.close(); shutil.rmtree(self.tmp)

    def test_a_revoked_business_gets_one_task_with_facts_and_a_finding_and_is_not_rechecked(self):
        b = store.named(self.con, "Business", "Harbor Note Club Inc."); store.named(self.con, "Business", "Plain Plumbing LLC"); self.con.commit()
        r = bizflow.auto(self.con, self.case, download=get, api=FakeApi())
        self.assertEqual((r["ran"], r["matched"]), (2, 1))
        task = self.con.execute("SELECT id, ref, title FROM actions WHERE loaded_from='business-workflow'").fetchall()
        self.assertEqual(len(task), 1); self.assertTrue(task[0][1].startswith("BIZ-")); self.assertIn("revoked", task[0][2])
        kinds = [(k, json.loads(p)) for k, p in self.con.execute("SELECT kind, payload FROM ai_enrichments WHERE action_id=?", (task[0][0],))]
        self.assertIn("tax-exempt-status", [p.get("category") for k, p in kinds if k == "finding"])
        self.assertIn(("irs_revocation_date", "2022-05-15"), [(p["field"], p["value"]) for k, p in kinds if k == "fact"])
        # every proposal's quote is exact text of its evidence, so it verifies when processed (findings always wait for a person)
        ev = self.con.execute("SELECT text_md FROM evidence_files WHERE ev_id=(SELECT source_evidence FROM actions WHERE id=?) AND role='text'", (task[0][0],)).fetchone()[0]
        for q, in self.con.execute("SELECT quote FROM ai_enrichments WHERE action_id=?", (task[0][0],)):
            self.assertIn(q, ev)
        self.assertEqual(bizflow.auto(self.con, self.case, download=get, api=FakeApi())["ran"], 0)             # not repeated

    def test_the_ein_the_case_holds_beats_a_name_and_a_reinstated_organization_is_not_a_revocation_finding(self):
        b = store.named(self.con, "Business", "Some Different Name"); store.add_fact(self.con, b, "ein", "11-1111111"); self.con.commit()
        r = bizflow.run(self.con, self.case, b, download=get, api=FakeApi())
        self.assertEqual(r["status"], "reinstated")                                                                    # revoked 2020, reinstated 2021: not an open revocation
        issues = [json.loads(p)["issue"] for p, in self.con.execute("SELECT payload FROM ai_enrichments WHERE action_id=? AND kind='finding'", (r["action_id"],))]
        self.assertEqual(len(issues), 1); self.assertIn("reinstated", issues[0])

    def test_a_listed_nonprofit_is_proposed_as_facts_only_and_a_state_mismatch_is_not_a_match(self):
        listed = store.named(self.con, "Business", "Listed Good Club"); self.con.commit()
        r = bizflow.run(self.con, self.case, listed, download=get, api=FakeApi())
        self.assertEqual(r["status"], "listed")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE action_id=? AND kind='finding'", (r["action_id"],)).fetchone()[0], 0)
        other = store.named(self.con, "Business", "Old Group"); store.add_fact(self.con, other, "address", "9 Elm St, Columbus, OH 43215"); self.con.commit()
        self.assertEqual(bizflow.run(self.con, self.case, other, download=get, api=FakeApi())["status"], "none")        # same name on the list, but in Pennsylvania

    def test_the_whole_life_is_followed_a_change_opens_a_task_and_the_dates_become_timeline_facts(self):
        class Api(FakeApi):
            listed = True
            def get(self, path, params=None):
                if path.endswith("/990001234"):
                    return {"data": {"ein": "990001234", "name": "HARBOR NOTE CLUB", "ntee_cd": "O99", "ruling": 202001, "status": 1, "subsection": 3} if self.listed else None}
                return super().get(path, params)
        api = Api()
        b = store.named(self.con, "Business", "Harbor Note Club"); store.add_fact(self.con, b, "ein", "99-0001234"); self.con.commit()
        empty = lambda cache: (b"", "", "list without it")
        first = bizflow.run(self.con, self.case, b, download=empty, api=api)                                           # listed, not revoked yet
        self.assertEqual(first["status"], "listed")
        ev = {p["value"]: p["date"] for k, p in ((k, json.loads(x)) for k, x in self.con.execute("SELECT kind, payload FROM ai_enrichments")) if k == "fact" and p["field"] == "irs_exemption_event"}
        self.assertEqual(ev, {"recognized as tax-exempt (IRS ruling)": "2020-01-01"})
        self.assertFalse(bizflow.run(self.con, self.case, b, download=empty, api=api)["changed"])                       # nothing changed: no new task
        api.listed = False
        r = bizflow.run(self.con, self.case, b, download=get, api=api)                                                 # now revoked on the list
        self.assertEqual(r["status"], "revoked")
        titles = [t for t, in self.con.execute("SELECT title FROM actions WHERE loaded_from='business-workflow' ORDER BY ref")]
        self.assertEqual(len(titles), 2); self.assertIn("revoked", titles[1])
        evs = {json.loads(x)["value"]: json.loads(x)["date"] for x, in self.con.execute("SELECT payload FROM ai_enrichments WHERE action_id=? AND kind='fact'", (r["action_id"],)) if json.loads(x)["field"] == "irs_exemption_event"}
        self.assertEqual(evs["exemption automatically revoked (no return or notice for three years)"], "2022-05-15")
        self.assertEqual(evs["revocation posted to the IRS list"], "2022-08-08")
        later = lambda cache: (LIST.replace(b"08-AUG-2022|\n", b"08-AUG-2022|03-MAR-2025\n", 1), "", "newer list")
        r = bizflow.run(self.con, self.case, b, download=later, api=api)                                               # reinstated
        self.assertEqual(r["status"], "reinstated"); self.assertTrue(r["changed"])
        self.assertEqual(bizflow.state(self.con, b)["reinstated"], "2025-03-03")

    def test_listed_then_gone_from_the_current_list_is_reported_as_no_longer_listed(self):
        class Api(FakeApi):
            listed = True
            def get(self, path, params=None):
                if path.endswith("/222222222"):
                    return {"data": {"ein": "222222222", "name": "FADING CLUB", "ntee_cd": "A", "ruling": 201001, "status": 1, "subsection": 3} if self.listed else None}
                return super().get(path, params)
        api = Api(); b = store.named(self.con, "Business", "Fading Club"); store.add_fact(self.con, b, "ein", "22-2222222"); self.con.commit()
        self.assertEqual(bizflow.run(self.con, self.case, b, download=get, api=api)["status"], "listed")
        api.listed = False
        self.assertEqual(bizflow.run(self.con, self.case, b, download=get, api=api)["status"], "delisted")

    def test_recheck_looks_again_only_when_the_irs_list_changed(self):
        store.named(self.con, "Business", "Harbor Note Club"); self.con.commit()
        bizflow.auto(self.con, self.case, download=get, api=FakeApi())
        cache = self.case / "datastore" / "cache" / "us-irs-auto-revocation"; cache.mkdir(parents=True, exist_ok=True)
        (cache / "revocation.json").write_text(json.dumps({"etag": '"v1"'}))
        self.con.execute("UPDATE business_workflow SET etag='\"v1\"'"); (cache / "last-check.txt").unlink(missing_ok=True)
        self.assertIn("has not changed", bizflow.recheck(self.con, self.case, download=get, api=FakeApi())["skipped"])
        (cache / "last-check.txt").unlink(missing_ok=True); (cache / "revocation.json").write_text(json.dumps({"etag": '"v2"'}))
        self.assertEqual(bizflow.recheck(self.con, self.case, download=get, api=FakeApi())["checked"], 1)
        self.assertIn("already looked", bizflow.recheck(self.con, self.case, download=get, api=FakeApi())["skipped"])           # at most once a day

    def test_when_no_list_can_be_read_nothing_is_recorded_and_it_is_tried_again(self):
        store.named(self.con, "Business", "Anything Inc"); self.con.commit()
        def down(cache): raise OSError("offline")
        r = bizflow.auto(self.con, self.case, download=down, api=FakeApi())
        self.assertIn("problem", r); self.assertEqual(self.con.execute("SELECT COUNT(*) FROM business_workflow").fetchone()[0], 0)

    def test_a_business_with_no_address_is_compared_only_with_the_cases_home_state(self):
        lst = (b"800287510|MONTGOMERY COUNTY ||107 S WOODSWAY ST W|CONROE|TX|77301-1390|US|04|15-NOV-2021|14-MAR-2022|\n"
               b"521038832|ALTRUSA INTERNATIONAL INC|MONTGOMERY COUNTY|7609 KILLBARRON DR|LAUREL|MD|20707-6872|US|04|15-MAY-2012|11-FEB-2013|\n"
               b"311082584|OHIO STATE UNIVERSITY ALUMNI ASSOCIATION INC|MONTGOMERY COUNTY|2360 W DOROTHY LN|MORAINE|OH|45439-1858|US|04|15-NOV-2017|12-MAR-2018|\n")
        dl = lambda cache: (lst, "", "test list")
        self.assertEqual(bizflow.home_state(self.case), "")                                        # no county sources: no home state, as before
        (self.case / "config" / "county-sources.yaml").write_text("sources:\n  - {id: montgomery-oh, county: Montgomery, state: OH, type: csv, file: x.zip}\n")
        self.assertEqual(bizflow.home_state(self.case), "OH")
        county = store.named(self.con, "Business", "Montgomery County"); self.con.commit()
        r = bizflow.run(self.con, self.case, county, download=dl, api=FakeApi())
        self.assertEqual(r["status"], "none")                                                         # the Texas organization of that name is not it
        self.assertEqual([c["row"]["name"] for c in bizflow.candidates(self.con, county)], ["OHIO STATE UNIVERSITY ALUMNI ASSOCIATION INC"])   # the Maryland chapter is not offered
        (self.case / "config" / "county-sources.yaml").write_text("sources:\n  - {id: a, state: OH}\n  - {id: b, state: KY}\n")
        self.assertEqual(bizflow.home_state(self.case), "")                                        # several states: no single home

    def test_a_chapter_operating_at_an_organization_is_not_taken_for_it_and_a_person_places_it(self):
        lst = (b"521538575|PSI CHI THE NATIONAL HONOR SOCIETY|RIVERTON STATE UNIVERSITY|1400 BRUSH ROW RD BOX 1004|WILBERFORCE|OH|45384-5800|US|03|15-NOV-2011|09-JUL-2012|\n"
               b"310749885|RIVERTON STATE UNIVERSITY FOUNDATION ||PO BOX 64|RIVERTON|OH|45401-0064|US|03|15-NOV-2024|10-MAR-2025|\n"
               b"901024557|OPTIMIST INTERNATIONAL |24522-RIVERTON STATE UNIVERSITY|341 STELTON RD|XENIA|OH|45385|US|04|15-FEB-2017|09-MAY-2017|\n"
               b"222222222|SOME OTHER CLUB||1 A ST|RIVERTON|OH|45402|US|03|15-MAY-2020|10-AUG-2020|\n")
        dl = lambda cache: (lst, "", "test list")
        uni = store.named(self.con, "Business", "Riverton State University"); self.con.commit()
        r = bizflow.run(self.con, self.case, uni, download=dl, api=FakeApi())
        self.assertEqual((r["status"], r["proposed"], r["candidates"]), ("none", 0, 3))            # nothing attached to the university itself
        self.assertFalse(self.con.execute("SELECT 1 FROM ai_enrichments e JOIN actions a ON a.id=e.action_id WHERE a.subject_entity_id=?", (uni,)).fetchone())
        task = self.con.execute("SELECT id, title, status FROM actions WHERE loaded_from='business-workflow'").fetchall()
        self.assertEqual(len(task), 1); self.assertIn("Choose the record", task[0][1])
        c = {x["row"]["name"]: x for x in bizflow.candidates(self.con, uni)}
        self.assertEqual(set(c), {"PSI CHI THE NATIONAL HONOR SOCIETY", "RIVERTON STATE UNIVERSITY FOUNDATION", "OPTIMIST INTERNATIONAL"})
        self.assertEqual(c["PSI CHI THE NATIONAL HONOR SOCIETY"]["how"], bizflow.SECONDARY); self.assertEqual(c["RIVERTON STATE UNIVERSITY FOUNDATION"]["how"], bizflow.CONTAINS)
        # a second check raises nothing new
        self.assertEqual(bizflow.run(self.con, self.case, uni, download=dl, api=FakeApi())["candidates"], 0)
        # the chapter: a new business record, checked (revoked: dates and finding proposed there), and a link to the university proposed
        out = bizflow.choose(self.con, self.case, c["PSI CHI THE NATIONAL HONOR SOCIETY"]["id"], "other", actor="tester", download=dl, api=FakeApi())
        chap = out["target_entity_id"]
        self.assertEqual(self.con.execute("SELECT name FROM entities WHERE id=?", (chap,)).fetchone()[0], "PSI CHI THE NATIONAL HONOR SOCIETY")
        self.assertEqual(out["check"]["status"], "revoked")
        props = [(k, json.loads(p)) for k, p in self.con.execute("SELECT kind, payload FROM ai_enrichments WHERE action_id=?", (out["check"]["action_id"],))]
        self.assertTrue(all(p.get("entity", chap) == chap for k, p in props if k != "link"))       # the dates belong to the chapter, not the university
        self.assertIn((chap, uni), [(p["a"], p["b"]) for k, p in props if k == "link"])
        # the foundation: an existing record; the optimist club: not related -> the task is complete
        fnd = store.named(self.con, "Business", "Riverton State Univ Foundation")
        bizflow.choose(self.con, self.case, c["RIVERTON STATE UNIVERSITY FOUNDATION"]["id"], "other", target=fnd, actor="tester", download=dl, api=FakeApi())
        self.assertEqual(self.con.execute("SELECT value FROM facts WHERE entity_id=? AND field='ein'", (fnd,)).fetchone()[0], "310749885")
        self.assertEqual(self.con.execute("SELECT status FROM actions WHERE id=?", (task[0][0],)).fetchone()[0], "new")
        bizflow.choose(self.con, self.case, c["OPTIMIST INTERNATIONAL"]["id"], "unrelated", actor="tester")
        self.assertEqual(self.con.execute("SELECT status FROM actions WHERE id=?", (task[0][0],)).fetchone()[0], "complete")
        with self.assertRaises(ValueError):
            bizflow.choose(self.con, self.case, c["OPTIMIST INTERNATIONAL"]["id"], "same")      # decided once
        # "this business itself": its EIN is recorded and the normal check proposes the rest
        other = store.named(self.con, "Business", "Some Other Club Assn"); self.con.commit()
        lst2 = lst + b"333333333|ZED GROUP|SOME OTHER CLUB ASSN|9 B ST|RIVERTON|OH|45402|US|03|15-MAY-2021|10-AUG-2021|\n"
        bizflow.run(self.con, self.case, other, download=lambda c_: (lst2, "", "t"), api=FakeApi())
        zc = [x for x in bizflow.candidates(self.con, other) if x["ein"] == "333333333"][0]
        out = bizflow.choose(self.con, self.case, zc["id"], "same", actor="tester", download=lambda c_: (lst2, "", "t"), api=FakeApi())
        self.assertEqual((out["target_entity_id"], out["check"]["status"]), (other, "revoked"))

    def test_the_irs_primary_name_still_attaches(self):
        lst = b"444444444|RIVER BEND CLUB||1 A ST|RIVERTON|OH|45402|US|03|15-MAY-2020|10-AUG-2020|\n"
        b = store.named(self.con, "Business", "River Bend Club Inc"); self.con.commit()
        r = bizflow.run(self.con, self.case, b, download=lambda c: (lst, "", "t"), api=FakeApi())
        self.assertEqual((r["status"], r["candidates"]), ("revoked", 0)); self.assertGreater(r["proposed"], 0)

    def test_name_comparison_ignores_endings_and_punctuation(self):
        self.assertEqual(bizflow.core("Harbor Note Club, Inc."), bizflow.core("HARBOR NOTE CLUB "))
        self.assertNotEqual(bizflow.core("Harbor Note Club"), bizflow.core("Harbor Note Foundation"))

if __name__ == "__main__":
    unittest.main()
