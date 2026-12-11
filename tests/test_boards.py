import http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import boards, boardvotes, store
from ui import server

def seed(con, bid, src="votes.csv"):
    """Six motions: members A B C D; unanimous, then splits. Dates spread over a year."""
    rolls = [
        ("2025-01-14", {"Ann Able": "Yes", "Bob Baker": "Yes", "Cy Cole": "Yes", "Di Dunn": "Yes"}),                 # unanimous: not a split vote
        ("2025-02-11", {"Ann Able": "Yes", "Bob Baker": "Yes", "Cy Cole": "No", "Di Dunn": "No"}),
        ("2025-03-11", {"Ann Able": "Yes", "Bob Baker": "Yes", "Cy Cole": "No", "Di Dunn": "Yes"}),
        ("2025-04-08", {"Ann Able": "No", "Bob Baker": "Yes", "Cy Cole": "No", "Di Dunn": "Abstain"}),
        ("2025-05-13", {"Ann Able": "Yes", "Bob Baker": "No", "Cy Cole": "Absent", "Di Dunn": "Yes"}),
        ("2025-06-10", {"Ann Able": "Yes", "Bob Baker": "No", "Cy Cole": "No", "Di Dunn": "Yes"}),
    ]
    for i, (d, ballots) in enumerate(rolls):
        store.upsert_board_note(con, src, f"vote:{i}", "vote", d, f"Item {i}", f"Motion {i}", "Business Meeting", result="Carried", mover="Ann Able", seconder="Bob Baker",
                                ballots_json=json.dumps(ballots), board_id=bid)
    store.upsert_board_note(con, src, "vote:nr", "vote", "2025-06-10", "No roll call", "Voice vote", "Business Meeting", board_id=bid)

class Analytics(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)
        self.bid, made = boards.create(self.con, "Example School Board", "Example City Schools")
        seed(self.con, self.bid)
        self.con.commit()
        self.D = boardvotes.load(self.con, self.bid)

    def test_counts_split_and_members(self):
        D = self.D
        self.assertEqual((len(D["order"]), len(D["split"])), (7, 5))                                  # the unanimous motion and the voice vote are not split votes
        self.assertEqual(D["members"]["Ann Able"]["cast"], 6)
        self.assertEqual(D["members"]["Cy Cole"]["cast"], 5)                                          # absent is not a ballot (six roll calls, one absent)
        self.assertEqual(sorted({m["slot"] for m in D["members"].values()}), [1, 2, 3, 4])
        self.assertEqual([v["miss"] for v in D["split"] if v["miss"]], [{"Cy Cole": "Absent"}])

    def test_a_member_tagged_deceased_is_not_sitting_but_keeps_the_votes_cast(self):
        from datastore import tags
        self.assertIn("Di Dunn", self.D["sitting"])
        di = store.add_entity(self.con, "Person", "Di Dunn")
        tags.create_manual(self.con, "deceased", "Deceased"); tags.add_manual(self.con, di, "deceased", "obituary")
        D = boardvotes.load(self.con, self.bid)
        self.assertNotIn("Di Dunn", D["sitting"])
        self.assertNotIn("Di Dunn", [m["name"] for m in boardvotes.meta(D)["members"]])
        self.assertEqual(D["members"]["Di Dunn"]["cast"], self.D["members"]["Di Dunn"]["cast"])

    def test_matrix_and_pair_votes(self):
        mx = boardvotes.matrix(self.D, {})
        same, n, opp = mx["cells"]["Ann Able|Bob Baker"]
        self.assertEqual((same, n, opp), (2, 5, 3))                                                   # same in Feb and Mar; Apr, May and Jun they voted opposite ways
        self.assertEqual(mx["split_votes"], 5)
        v = boardvotes.votes(self.D, {"a": "Ann Able", "b": "Cy Cole", "mode": "opposed"})
        self.assertEqual([x["date"] for x in v["votes"]], ["2025-06-10", "2025-03-11", "2025-02-11"])         # newest first; May skipped (Cole absent)
        prof = {p["member"]: p for p in mx["profile"]}
        self.assertEqual(prof["Ann Able"]["moved"], 5)
        self.assertEqual(prof["Cy Cole"]["missed"], 1)

    def test_series_and_member_drilldown(self):
        s = boardvotes.series(self.D, {"focus": "Ann Able", "res": "q", "minq": "1", "since": "2025-01-01", "until": "2025-12-31"})
        self.assertEqual(s["focus"], "Ann Able")
        self.assertTrue(s["series"] and all(p["slot"] for p in s["series"]))
        with self.assertRaises(ValueError):
            boardvotes.series(self.D, {"focus": "Nobody"})
        miss = boardvotes.member(self.D, {"m": "Cy Cole", "mode": "missed"})
        self.assertEqual(miss["total"], 1)
        alone = boardvotes.member(self.D, {"m": "Ann Able", "mode": "alone"})
        self.assertTrue(all(r["x"] in ("For", "Against") for r in alone["votes"]))

    def test_two_boards_two_sources_stay_apart(self):
        other, _ = boards.create(self.con, "Example County Commission", "Example County")
        seed(self.con, other, src="other-source")
        self.con.commit()
        self.assertEqual(len(boardvotes.load(self.con, other)["order"]), 7)
        self.assertEqual(len(boardvotes.load(self.con, self.bid)["order"]), 7)                        # no mixing, no copies of the source rows
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM board_notes WHERE kind='vote'").fetchone()[0], 14)

class Boards(unittest.TestCase):
    def test_board_is_tied_to_a_parent_once(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        con = store.connect(tmp / "case.db"); self.addCleanup(con.close)
        a, made = boards.create(con, "Example School Board", "Example City Schools")
        b, again = boards.create(con, "Example School Board", "Example City Schools")
        self.assertEqual((a, made, again), (b, True, False))
        row = boards.listing(con)[0]
        self.assertEqual((row["name"], row["parent"]["name"]), ("Example School Board", "Example City Schools"))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=? AND field='part_of'", (a,)).fetchone()[0], 1)
        store.upsert_board_note(con, "src", "v1", "vote", "2025-01-01", "x", "m")
        self.assertEqual(boards.claim(con, a), 1); self.assertEqual(boards.claim(con, a), 0)
        with self.assertRaises(ValueError):
            boards.add_band(con, a, "Able", "2025-02-01", "2025-01-01")
        boards.add_band(con, a, "Able", "2025-01-01", "2026-01-01", "President")

class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"; (cls.case / "datastore").mkdir(parents=True)
        con = store.connect(cls.case / "datastore" / "case.db")
        store.upsert_board_note(con, "src", "vote:0", "vote", "2025-01-14", "t", "m", ballots_json=json.dumps({"Ann Able": "Yes", "Bob Baker": "No"}))
        con.commit(); con.close()
        cls.srv = server.make_server(cls.case, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_flow(self):
        s, d = self.call("GET", "/api/boards")
        self.assertEqual((d["boards"], d["unassigned"]), ([], [{"source": "src", "count": 1}]))
        s, b = self.call("POST", "/api/boards", {"name": "Example School Board", "parent_name": "Example City Schools"})
        self.assertEqual((s, b["created"]), (200, True))
        self.assertEqual(self.call("POST", f"/api/boards/{b['id']}/claim", {"source": "src"})[1]["assigned"], 1)
        listed = self.call("GET", "/api/boards")[1]
        self.assertEqual((listed["boards"][0]["votes"], listed["unassigned"]), (1, []))
        meta = self.call("GET", f"/api/boards/{b['id']}/votes/meta")[1]
        self.assertEqual((meta["votes"], meta["split"], len(meta["members"])), (1, 1, 2))
        self.assertEqual(self.call("GET", f"/api/boards/{b['id']}/votes/matrix")[1]["split_votes"], 1)
        self.assertEqual(self.call("GET", f"/api/boards/{b['id']}/votes/series?focus=Nobody")[0], 400)
        self.assertEqual(self.call("POST", f"/api/boards/{b['id']}/bands", {"label": "Able", "start": "bad", "end": "2025-01-01"})[0], 400)
        self.assertEqual(self.call("POST", "/api/boards", {"name": ""})[0], 400)
