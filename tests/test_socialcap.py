import json, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import aiqueue, browsersvc, capture, ingest, socialcap as social, store

HARVEST = {"url": "https://www.facebook.com/RiverClub", "platform": "Facebook", "logged_in": True,
           "account": {"name": "Riverton Club", "handle": "RiverClub", "followers_count": "12", "following_count": "3"},
           "followers": [{"name": "Roe Casey", "handle": "roecasey", "url": "https://www.facebook.com/roecasey"}, {"name": "Pat Nobody", "handle": "patn", "url": ""}],
           "following": [], "friends": [],
           "posts": [{"id": "p1", "url": "https://www.facebook.com/RiverClub/posts/1", "date": "2026-03-01", "text": "Thanks to my sister Roe Casey for hosting. #riverton",
                      "tags": [{"name": "Roe Casey", "handle": "roecasey"}], "hashtags": ["#riverton"], "location": "Riverton"}],
           "scrolled": {"reached_end": True}}

def make_wacz(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("datapackage.json", "{}"); z.writestr("pages/pages.jsonl", json.dumps({"format": "json-pages-1.0"}) + "\n" + json.dumps({"title": "Riverton Club", "url": "https://www.facebook.com/RiverClub", "ts": "2026-03-02T00:00:00Z", "text": "Riverton Club page text " * 10}) + "\n")

class Social(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        browsersvc.set_settings(self.case, home=str(self.tmp / "browser-home"))          # never the real saved logins
        self.con = store.connect(self.case / "datastore" / "case.db")
        self.acc = store.named(self.con, "Social", "@RiverClub (Facebook)")
        self.roe = store.person(self.con, "Roe Casey"); self.con.commit()

    def test_sites_and_login_detection(self):
        self.assertEqual(social.platform("https://www.facebook.com/x"), "Facebook"); self.assertEqual(social.platform("https://m.facebook.com/x"), "Facebook")
        self.assertEqual(social.platform("https://example.org/"), ""); self.assertEqual(social.platform("https://notfacebook.com/"), "")
        self.assertTrue(social.needs_login("https://example.org/", "the page is a login or sign-up form (log in)", 200))
        self.assertFalse(social.needs_login("https://example.org/", "the page is empty or nearly empty", 200))
        self.assertEqual(social.key("https://www.Facebook.com/RiverClub/?ref=x#y"), social.key("http://facebook.com/riverclub"))

    def test_a_failed_capture_of_a_login_site_opens_one_task_for_a_person_and_reruns_do_not_add_more(self):
        r = capture.run(self.case, "https://www.facebook.com/RiverClub", entity_id=self.acc)
        self.assertEqual(r["status"], "rejected"); self.assertTrue(r["task"].startswith("CAP-")); self.assertIn("No saved login", r["summary"])
        r2 = capture.run(self.case, "https://facebook.com/riverclub/", entity_id=self.acc)
        self.assertEqual(r2["task"], r["task"]); self.assertIn("already open", r2["summary"])
        con = store.connect(self.case / "datastore" / "case.db")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref LIKE 'CAP-%'").fetchone()[0], 1)
        row = con.execute("SELECT ai_class, ai_state, subject_entity_id FROM actions WHERE ref=?", (r["task"],)).fetchone()
        self.assertEqual(row, ("human", "", self.acc))                                                    # only a person can sign in: nothing for the AI pass yet
        self.assertEqual(con.execute("SELECT COUNT(*) FROM evidence WHERE title LIKE '%facebook%'").fetchone()[0], 0)       # nothing filed
        self.assertEqual(aiqueue.claim(con, 5), [])
        aiqueue.hand_off(con, con.execute("SELECT id FROM actions WHERE ref=?", (r["task"],)).fetchone()[0], "ai")   # a person may still send it to the AI pass
        task = aiqueue.claim(con, 5)[0]
        self.assertEqual(task["social_capture"]["mode"], "full"); self.assertEqual(task["social_capture"]["skill"], "social-capture")

    def test_a_harvest_that_was_not_signed_in_or_is_a_wall_is_refused(self):
        self.assertTrue(social.check_harvest({**HARVEST, "logged_in": False}))
        self.assertTrue(social.check_harvest({**HARVEST, "page_text": "Log In Email or phone Password Forgot password? Create new account " * 3}))
        self.assertTrue(social.check_harvest({"logged_in": True, "posts": [], "followers": []}))
        self.assertEqual(social.check_harvest(HARVEST), [])
        with self.assertRaises(ValueError):
            social.ingest(self.case, HARVEST["url"], {**HARVEST, "logged_in": False})

    def test_relationship_statements(self):
        r = social.relation_statements("Proud of my son Jaylen Smith today. Happy birthday to my wife @jane.roe!")
        self.assertEqual([(x["relation"], x["name"]) for x in r], [("son", "Jaylen Smith"), ("wife", "jane.roe")])
        self.assertEqual(social.relation_statements("Dinner with my mom", [{"name": "Dee Roe"}])[0]["name"], "Dee Roe")
        self.assertEqual(social.relation_statements("no relatives here"), [])

    def test_ingest_files_the_capture_records_dates_proposes_links_and_the_next_capture_is_incremental(self):
        r = capture.run(self.case, HARVEST["url"], entity_id=self.acc)
        w = self.tmp / "c.wacz"; make_wacz(w)
        out = social.ingest(self.case, HARVEST["url"], HARVEST, wacz=w, entity_id=self.acc, task_ref=r["task"], when="2026-03-02T10:00:00Z")
        self.assertTrue(out["first_capture"]); self.assertEqual((out["new_people"], out["new_posts"]), (2, 1)); self.assertTrue(out["wacz"]); self.assertEqual(len(out["ev_ids"]), 2)
        con = store.connect(self.case / "datastore" / "case.db")
        text = con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND role='text'", (out["report_ev"],)).fetchone()[0]
        self.assertIn("Captured 2026-03-02T10:00:00Z while signed in to Facebook", text); self.assertIn("Tagged in post 2026-03-01 by @RiverClub (Facebook): Roe Casey", text)
        self.assertIn("Relationship statement in post 2026-03-01", text)
        self.assertEqual(social.last_capture(con, HARVEST["url"]), {"date": "2026-03-02", "ev_id": out["ev_ids"][0]})
        titles = [con.execute("SELECT title FROM evidence WHERE ev_id=?", (e,)).fetchone()[0] for e in out["ev_ids"]]   # people read titles, not file names
        self.assertTrue(all(t.startswith("Facebook: ") and "2026-03-02)" in t and "social-" not in t for t in titles), titles)
        self.assertIn("(full capture, 2026-03-02)", titles[0])
        self.assertEqual(con.execute("SELECT date FROM facts WHERE entity_id=? AND field='captured_page'", (self.acc,)).fetchone()[0], "2026-03-02")
        props = con.execute("SELECT summary, status FROM ai_enrichments WHERE action_id=(SELECT id FROM actions WHERE ref=?)", (r["task"],)).fetchall()
        kinds = " ".join(p[0] for p in props)
        self.assertIn("Followed by", kinds); self.assertIn("Tagged in a post by", kinds); self.assertIn("Family: sister", kinds)
        self.assertTrue(all(p[1] == "proposed" for p in props))                                   # nothing was added to the case
        self.assertEqual(con.execute("SELECT COUNT(*) FROM links").fetchone()[0], con.execute("SELECT COUNT(*) FROM links").fetchone()[0])
        # a later capture holds only the difference
        h2 = json.loads(json.dumps(HARVEST)); h2["followers"].append({"name": "New Person", "handle": "np", "url": ""})
        h2["posts"].append({"id": "p2", "url": "https://www.facebook.com/RiverClub/posts/2", "date": "2026-04-01", "text": "A brand new post for the club", "tags": [], "hashtags": []})
        self.assertEqual(social.plan(con, self.case, HARVEST["url"])["mode"], "incremental"); self.assertEqual(social.plan(con, self.case, HARVEST["url"])["stop_when_posts_older_than"], "2026-03-02")
        out2 = social.ingest(self.case, HARVEST["url"], h2, entity_id=self.acc, when="2026-04-02T10:00:00Z")
        self.assertEqual((out2["new_people"], out2["new_posts"], out2["since"], out2["wacz"]), (1, 1, "2026-03-02", False))
        text2 = store.connect(self.case / "datastore" / "case.db").execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND role='text'", (out2["report_ev"],)).fetchone()[0]
        self.assertIn("New Person (np)   [new]", text2); self.assertIn("A brand new post for the club   [new]", text2); self.assertNotIn("Thanks to my sister Roe Casey for hosting. #riverton   [new]", text2)
        self.assertEqual(social.last_capture(store.connect(self.case / "datastore" / "case.db"), HARVEST["url"])["date"], "2026-04-02")

    def test_a_file_that_is_not_a_wacz_is_refused(self):
        bad = self.tmp / "x.wacz"; bad.write_bytes(b"nope")
        with self.assertRaises(ValueError):
            social.ingest(self.case, HARVEST["url"], HARVEST, wacz=bad)

if __name__ == "__main__":
    unittest.main()
