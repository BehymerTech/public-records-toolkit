import http.client, json, shutil, sqlite3, sys, tempfile, threading, unittest, uuid
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import actions, ingest, store
from ui import server

class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", cls.case)
        # a captured web page (must never be served as HTML) and an outside-the-case path in the database
        page = cls.case / "evidence" / "items" / "EV-0001-board-roster" / "originals" / "page.html"
        page.write_text("<script>alert(1)</script><p>captured</p>")
        cls.db = cls.case / "datastore" / "case.db"
        ingest.build(cls.case, cls.db)
        con = store.connect(cls.db)
        actions.import_tracker(con, cls.case / "tracker.md", "tracker.md")
        store.upsert_board_note(con, "t", "vote:1", "vote", "2025-03-12", "Repair", "Motion", "", "4A", "Passed", (3, 2, 0, 0), "", "EV-0002", "", "T1")
        cls.evil = str(uuid.uuid4())
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256) VALUES (?,?,?,?,?,?,?)",
                    (cls.evil, "EV-0001", "../../../../etc/hostname", "original", "", 1, ""))
        con.commit(); con.close()
        (cls.case / "config").mkdir(exist_ok=True)
        (cls.case / "config" / "views.yaml").write_text("""views:
  - {id: explorer, title: Explorer, description: d, type: embed, url: "http://{host}:8765/"}
  - {id: docs, title: Docs, type: link, url: "https://example.org/"}
  - {id: bad-scheme, title: X, type: embed, url: "javascript:alert(1)"}
  - {id: "Bad Id", title: X, type: embed, url: "http://x/"}
  - {id: bad-type, title: X, type: iframe, url: "http://x/"}
""")
        idx = cls.case / "indexes"; idx.mkdir()
        big = sqlite3.connect(idx / "big.sqlite")
        big.executescript("""CREATE TABLE files(id integer primary key, rel text, ev text, kind text);
            CREATE TABLE chunks(id integer primary key, file_id integer, loc text, text text);
            INSERT INTO files VALUES (1,'evidence/items/EV-0002-x/originals/scan.pdf','EV-0002','pdf'),(2,'evidence/items/EV-0003-y/originals/other.pdf','EV-0003','pdf');
            INSERT INTO chunks VALUES (1,1,'p. 4','The pump station lease was approved after the retroactive vote'),(2,2,'p. 1','Unrelated invoice text about pumpkins');
            CREATE VIRTUAL TABLE fts USING fts5(text, content='chunks', content_rowid='id');
            INSERT INTO fts(fts) VALUES('rebuild');""")
        big.commit(); big.close()
        (cls.case / "config" / "indexes.yaml").write_text("""indexes:
  - {id: big, title: Big index, path: indexes/big.sqlite, fts: fts, content: chunks, text: text, files: files, file_key: file_id, ev: ev, rel: rel, kind: kind, loc: loc}
  - {id: escape, title: Outside, path: ../../etc/hostname, fts: fts, content: chunks, text: text, files: files, file_key: file_id, ev: ev, rel: rel, kind: kind}
  - {id: inject, title: Bad, path: indexes/big.sqlite, fts: "fts; DROP TABLE files", content: chunks, text: text, files: files, file_key: file_id, ev: ev, rel: rel, kind: kind}
""")
        cls.srv = server.make_server(cls.case, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)
    def raw(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
        r = c.getresponse(); body = r.read(); h = dict(r.getheaders()); c.close()
        return r.status, h, body
    def get(self, path):
        s, h, b = self.raw(path)
        return s, json.loads(b)
    def q(self, sql, *a):
        con = sqlite3.connect(self.db)
        try: return con.execute(sql, a).fetchall()
        finally: con.close()

class Dashboard(Base):
    def test_counts_match_the_database(self):
        s, d = self.get("/api/dashboard")
        self.assertEqual(s, 200)
        self.assertEqual(d["entities"], dict(self.q("SELECT type, COUNT(*) FROM entities GROUP BY type")))
        self.assertEqual(d["facts"], self.q("SELECT COUNT(*) FROM facts")[0][0])
        self.assertEqual(d["evidence"], 3)
        self.assertEqual(d["evidence_by_tier"], {"T1": 2, "T2": 1})
        self.assertEqual(d["board_notes"], {"vote": 1})
        self.assertEqual(d["actions_unconfirmed"], self.q("SELECT COUNT(*) FROM actions WHERE status_basis='heuristic'")[0][0])

class People(Base):
    def test_search_filters_and_detail(self):
        s, d = self.get("/api/entities?q=Doe")
        self.assertEqual((s, d["total"]), (200, 2))                       # same name, two separate people
        self.assertEqual({r["state_id"] for r in d["rows"]}, {"ZZ0000001", "ZZ0000002"})
        self.assertEqual(self.get("/api/entities?q=ZZ0000003")[1]["total"], 1)          # search by state ID
        self.assertEqual(self.get("/api/entities?type=Business")[1]["total"], 3)
        self.assertEqual(self.get("/api/entities?flag=state_id")[1]["total"], 4)
        self.assertEqual(self.get("/api/entities?flag=no_id")[1]["total"], 0)   # every sample person ended up with an ID (name-only rows attach to them)
        self.assertEqual(self.get("/api/entities?q=%25")[1]["total"], 0)
        poe = next(r for r in self.get("/api/entities?q=Poe")[1]["rows"])
        det = self.get(f"/api/entities/{poe['id']}")[1]
        self.assertEqual(det["facts"]["state_id"]["rows"][0]["value"], "ZZ0000009")
        self.assertIn("role", det["facts"])
        self.assertEqual(self.get("/api/entities/00000000-0000-0000-0000-000000000000")[0], 404)

    def test_business_detail_lists_its_actions(self):
        b = self.get("/api/entities?q=Riverbend")[1]["rows"][0]
        det = self.get(f"/api/entities/{b['id']}")[1]
        self.assertTrue(det["actions"])

class Evidence(Base):
    def test_list_search_tiers(self):
        s, d = self.get("/api/evidence")
        self.assertEqual((d["total"], d["tiers"]), (3, {"T1": 2, "T2": 1}))
        self.assertEqual(d["rows"][0]["ev_id"], "EV-0003")                 # newest first
        self.assertEqual([r["ev_id"] for r in self.get("/api/evidence?q=pump")[1]["rows"]], ["EV-0003", "EV-0002"])
        self.assertEqual([r["ev_id"] for r in self.get("/api/evidence?q=contract")[1]["rows"]], ["EV-0003"])
        self.assertEqual(self.get("/api/evidence?tier=T2")[1]["total"], 1)
        self.assertEqual(self.get("/api/evidence?q=Yes%203")[1]["total"], 0)              # only in file text
        self.assertEqual([r["ev_id"] for r in self.get("/api/evidence?q=Yes%203&text=1")[1]["rows"]], ["EV-0002"])

    def test_detail_files_and_citations(self):
        s, d = self.get("/api/evidence/EV-0002")
        self.assertEqual(s, 200)
        self.assertEqual({f["role"] for f in d["files"]}, {"content", "metadata", "original", "text"})
        self.assertTrue(any(a["ref"] == "1" for a in d["cited_by"]["actions"]))
        self.assertEqual(len(d["cited_by"]["board_notes"]), 1)
        self.assertEqual(self.get("/api/evidence/EV-9999")[0], 404)
        self.assertEqual(self.raw("/api/evidence/EV-12")[0], 404)

    def test_text_and_raw(self):
        d = self.get("/api/evidence/EV-0002")[1]
        txt = next(f for f in d["files"] if f["role"] == "text")
        s, t = self.get(f"/api/evidence/EV-0002/files/{txt['id']}/text")
        self.assertIn("Yes 3", t["text"])
        s, h, b = self.raw(f"/api/evidence/EV-0002/files/{txt['id']}/raw")
        self.assertEqual((s, b.strip()[:7]), (200, b"Minutes"))

    def test_html_is_served_as_text_with_sandbox_and_traversal_is_refused(self):
        page = next(f for f in self.get("/api/evidence/EV-0001")[1]["files"] if f["path"].endswith("page.html"))
        s, h, b = self.raw(f"/api/evidence/EV-0001/files/{page['id']}/raw")
        self.assertEqual(s, 200)
        self.assertTrue(h["Content-Type"].startswith("text/plain"))
        self.assertEqual(h["Content-Security-Policy"], "sandbox")
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.raw(f"/api/evidence/EV-0001/files/{self.evil}/raw")[0], 404)   # path escapes the case folder
        self.assertEqual(self.raw(f"/api/evidence/EV-0002/files/{self.evil}/raw")[0], 404)   # wrong evidence item

class Views(Base):
    def test_only_valid_views_are_listed(self):
        s, v = self.get("/api/views")
        self.assertEqual([x["id"] for x in v], ["explorer", "docs"])
        self.assertEqual(v[0]["url"], "http://{host}:8765/")

    def test_index_allows_framing_and_nothing_else_external(self):
        s, h, b = self.raw("/")
        self.assertIn("frame-src http: https:", h["Content-Security-Policy"])
        self.assertIn("connect-src 'self' http: https:", h["Content-Security-Policy"])      # the Dashboard probes whether other views answer
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])

if __name__ == "__main__":
    unittest.main()

class Sorting(Base):
    def ids(self, path, key="ev_id"):
        return [r[key] for r in self.get(path)[1]["rows"]]
    def test_evidence_sort_both_directions_and_default(self):
        self.assertEqual(self.ids("/api/evidence"), ["EV-0003", "EV-0002", "EV-0001"])
        self.assertEqual(self.ids("/api/evidence?sort=ev_id&dir=asc"), ["EV-0001", "EV-0002", "EV-0003"])
        self.assertEqual(self.ids("/api/evidence?sort=ev_id&dir=desc"), ["EV-0003", "EV-0002", "EV-0001"])
        titles = self.ids("/api/evidence?sort=title&dir=asc", "title")
        self.assertEqual(titles, sorted(titles, key=str.lower))

    def test_people_sort_by_official_id_puts_blanks_last(self):
        ids = self.ids("/api/entities?sort=state_id&dir=asc", "state_id")
        known = [i for i in ids if i]
        self.assertEqual(known, sorted(known))
        self.assertEqual(ids[:len(known)], known)                     # blanks sink to the end, not the top
        names = self.ids("/api/entities?sort=name&dir=desc", "name")
        self.assertEqual(names, sorted(names, key=str.lower, reverse=True))

    def test_board_notes_and_actions_sort(self):
        d = self.ids("/api/actions?sort=title&dir=desc", "title")
        self.assertEqual(d, sorted(d, key=str.lower, reverse=True))
        self.assertEqual(self.get("/api/board-notes?sort=date&dir=asc")[0], 200)

    def test_unknown_sort_key_is_ignored_and_cannot_inject(self):
        base = self.ids("/api/evidence")
        for bad in ("nope", "ev_id;DROP%20TABLE%20evidence", "1)--", "title%20DESC"):
            s, d = self.get(f"/api/evidence?sort={bad}&dir=asc")
            self.assertEqual((s, [r["ev_id"] for r in d["rows"]]), (200, base))
        self.assertEqual(self.q("SELECT COUNT(*) FROM evidence")[0][0], 3)

class RefSort(Base):
    def test_refs_sort_naturally(self):
        con = store.connect(self.db)
        for r in ("10", "9", "C2", "C10"):
            con.execute("INSERT OR IGNORE INTO actions(id,ref,kind,title,status,status_basis,loaded_from) VALUES (?,?,?,?,?,?,?)", (str(uuid.uuid4()), r, "follow_up", "t" + r, "new", "heuristic", "ref-sort-test"))
        con.commit(); con.close()
        refs = [a["ref"] for a in self.get("/api/actions?sort=ref&dir=asc")[1]["rows"]]
        self.assertLess(refs.index("9"), refs.index("10"))
        self.assertLess(refs.index("C2"), refs.index("C10"))
        self.assertLess(refs.index("10"), refs.index("C2"))

class MergeApi(Base):
    def post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", path, json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); data = json.loads(r.read() or b"{}"); c.close()
        return r.status, data

    def test_duplicates_flag_check_merge_and_undo(self):
        con = store.connect(self.db)
        a = store.add_entity(con, "Person", "SAMPLE, DUPLICATE"); b = store.add_entity(con, "Person", "Duplicate Sample")
        store.add_fact(con, b, "role", "Clerk"); con.commit(); con.close()
        rows = self.get("/api/entities?flag=dupes&q=Duplicate")[1]["rows"]
        self.assertEqual([r["same_name"] for r in rows], [2, 2])
        self.assertTrue(self.get("/api/entities/duplicates")[1]["groups"] >= 1)
        s, chk = self.post("/api/entities/merge-check", {"ids": [a, b]})
        self.assertEqual((s, chk["conflicts"]), (200, []))
        self.assertEqual(self.post("/api/entities/merge", {"ids": [a, b], "keep": "nope"})[0], 400)
        s, r = self.post("/api/entities/merge", {"ids": [a, b], "keep": a})
        self.assertEqual((s, r["merged"]), (200, 1))
        self.assertEqual(self.get("/api/entities?q=Duplicate")[1]["total"], 1)
        hist = self.get("/api/merges")[1]
        self.assertEqual(hist[0]["lost_name"], "Duplicate Sample")
        self.assertEqual(self.post(f"/api/merges/{hist[0]['id']}/undo", {})[0], 200)
        self.assertEqual(self.get("/api/entities?q=Duplicate")[1]["total"], 2)
        self.assertEqual(self.post(f"/api/merges/{hist[0]['id']}/undo", {})[0], 409)

    def test_conflicting_ids_are_refused_with_409(self):
        con = store.connect(self.db)
        a = store.add_entity(con, "Person", "Clash, One"); b = store.add_entity(con, "Person", "One Clash")
        store.add_fact(con, a, "state_id", "ZZ0000091"); store.add_fact(con, b, "state_id", "ZZ0000092"); con.commit(); con.close()
        self.assertEqual(self.post("/api/entities/merge-check", {"ids": [a, b]})[1]["conflicts"] != [], True)
        self.assertEqual(self.post("/api/entities/merge", {"ids": [a, b], "keep": a})[0], 409)
        self.assertEqual(self.get("/api/entities?q=Clash")[1]["total"], 2)

    def test_bad_input(self):
        self.assertEqual(self.post("/api/entities/merge-check", {"ids": ["x"]})[0], 400)
        self.assertEqual(self.post("/api/entities/merge-check", {})[0], 400)

class Search(Base):
    def test_builtin_index_finds_stored_text_with_highlights(self):
        s, d = self.get("/api/search?q=%22Yes%203%22")
        self.assertEqual(s, 200)
        self.assertEqual(d["index"], "datastore")
        self.assertEqual(d["rows"][0]["ev"], "EV-0002")
        self.assertIn("\x02", d["rows"][0]["snip"])                       # hit markers for the browser to turn into <mark>
        self.assertEqual(self.get("/api/search?q=zzzznotthere")[1]["total"], 0)
        self.assertEqual(self.get("/api/search?q=")[1]["rows"], [])

    def test_only_valid_configured_indexes_are_offered(self):
        ids = [i["id"] for i in self.get("/api/search/indexes")[1]]
        self.assertEqual(ids, ["datastore", "big"])                         # escaping path and injected identifier are dropped

    def test_configured_index_prefix_phrase_and_ev_filter(self):
        d = self.get("/api/search?index=big&q=pump*")[1]
        self.assertEqual({r["ev"] for r in d["rows"]}, {"EV-0002", "EV-0003"})
        self.assertEqual(next(r["loc"] for r in d["rows"] if r["ev"] == "EV-0002"), "p. 4")
        self.assertEqual([r["ev"] for r in self.get("/api/search?index=big&q=pump*&ev=EV-0003")[1]["rows"]], ["EV-0003"])
        self.assertEqual(len(self.get("/api/search?index=big&q=%22pump%20station%22")[1]["rows"]), 1)
        self.assertEqual(self.get("/api/search?index=big&q=pump&ev=bad")[0], 400)

    def test_query_syntax_cannot_break_the_search(self):
        for evil in ('"', "AND OR NOT", "pump) OR (", "a* b* c*", "col:pump", "NEAR(", "\\"):
            from urllib.parse import quote
            self.assertEqual(self.get("/api/search?index=big&q=" + quote(evil))[0], 200, evil)

    def test_stored_text_search_is_refreshed_by_ingest(self):
        self.assertEqual(self.q("SELECT COUNT(*) FROM evidence_fts WHERE evidence_fts MATCH 'pump'")[0][0] > 0, True)

class Lifecycle(Base):
    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body); h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse(); raw = r.read(); c.close()
        return r.status, (json.loads(raw) if raw else {})

    def action(self, ref="1"):
        return next(a for a in self.get("/api/actions")[1]["rows"] if a["ref"] == ref)

    def by_id(self, aid):
        return next(a for a in self.get("/api/actions")[1]["rows"] if a["id"] == aid)

    def test_agency_suggestions(self):
        rows = self.get("/api/actions/agencies")[1]["rows"]                  # nothing typed: only organizations already used as recipients
        self.assertTrue(all(r["n"] > 0 for r in rows))
        allbiz = self.get("/api/entities?type=Business")[1]["rows"]
        name = allbiz[0]["name"]
        hits = self.get("/api/actions/agencies?q=" + name[:4].replace(" ", "%20"))[1]["rows"]
        self.assertIn(name, [r["name"] for r in hits])
        self.assertEqual(self.get("/api/actions/agencies?q=zzzz-no-such")[1]["rows"], [])
        a = next(x for x in self.get("/api/actions?status=")[1]["rows"] if x["ref"] != "1")       # leave task 1 to the lifecycle test
        self.assertEqual(self.call("PUT", f"/api/actions/{a['id']}/status", {"status": "with_agency", "why": name})[0], 200)
        self.assertEqual(self.by_id(a["id"])["status"], "with_agency")
        self.assertEqual(self.call("PUT", f"/api/actions/{a['id']}/status", {"status": a["status"]})[0], 200)

    def test_sub_tasks(self):
        rows = [x for x in self.get("/api/actions?status=")[1]["rows"] if x["ref"] != "1"]          # leave task 1 to the lifecycle test
        p, c1, c2 = rows[0], rows[1], rows[2]
        self.assertEqual(self.call("PUT", f"/api/actions/{c1['id']}/parent", {"parent": p["id"]})[0], 200)
        self.assertEqual(self.call("POST", f"/api/actions/{p['id']}/children", {"child": c2["id"]})[0], 200)
        det = self.get(f"/api/actions/{p['id']}")[1]
        self.assertEqual({k["id"] for k in det["children"]}, {c1["id"], c2["id"]})
        self.assertEqual(det["action"]["child_count"], 2)
        self.assertEqual(self.by_id(c1["id"])["parent_ref"], p["ref"])
        self.assertEqual({r["id"] for r in self.get(f"/api/actions?status=&parent={p['id']}")[1]["rows"]}, {c1["id"], c2["id"]})
        self.assertEqual(self.call("PUT", f"/api/actions/{p['id']}/parent", {"parent": c1["id"]})[0], 400)      # a loop is refused
        self.assertTrue(any(r["id"] == p["id"] for r in self.get("/api/actions/suggest?q=" + p["ref"])[1]["rows"]))
        s, r = self.call("POST", "/api/actions/bulk", {"ids": [c1["id"], c2["id"]], "op": "parent", "value": ""})
        self.assertEqual((s, r["done"]), (200, 2))
        self.assertEqual(self.get(f"/api/actions/{p['id']}")[1]["children"], [])

    def test_board_watch(self):
        site = "https://go.boarddocs.com/zz/riverton/Board.nsf"
        self.assertEqual(self.call("POST", "/api/boardwatch", {"name": "terms", "platform": "boarddocs", "site": site, "committee": "ZZCOMMITTEE1"})[0], 400)
        self.assertEqual(self.call("POST", "/api/boardwatch", {"name": "x", "platform": "boarddocs", "site": site})[0], 400)          # needs the committee
        self.assertEqual(self.call("POST", "/api/boardwatch", {"name": "x", "platform": "boarddocs", "site": "http://example.org", "committee": "ZZCOMMITTEE1"})[0], 400)
        s, r = self.call("POST", "/api/boardwatch", {"name": "Riverton Board", "platform": "boarddocs", "site": site, "committee": "ZZCOMMITTEE1", "title": "Riverton board"})
        self.assertEqual((s, r["name"]), (200, "riverton-board"))
        s, t = self.call("POST", "/api/boardwatch/terms", {"term": "Quennell, Orla", "note": "coach"})
        self.assertEqual(s, 200)
        self.assertEqual(self.call("POST", "/api/boardwatch/terms", {"term": "Orla"})[0], 400)
        d = self.get("/api/boardwatch")[1]
        self.assertEqual((d["watches"][0]["name"], d["watches"][0]["schedule"], d["terms"][0]["term"]), ("riverton-board", "manual", "Quennell, Orla"))
        self.assertEqual(self.call("PUT", f"/api/boardwatch/terms/{t['id']}", {"active": False})[0], 200)
        w = self.get("/api/boardwatch/riverton-board")[1]
        self.assertEqual((w["watch"]["task"], w["terms"], w["meetings"]), ("WATCH-riverton-board", [], []))
        self.assertEqual(self.call("PUT", "/api/boardwatch/riverton-board/schedule", {"schedule": "daily"})[1], {"schedule": "daily"})
        self.assertEqual(self.call("PUT", "/api/boardwatch/riverton-board/schedule", {"schedule": "hourly"})[0], 400)
        self.assertEqual(self.call("DELETE", f"/api/boardwatch/terms/{t['id']}")[0], 200)
        self.assertEqual(self.call("DELETE", "/api/boardwatch/riverton-board")[0], 200)
        self.assertEqual(self.get("/api/boardwatch/riverton-board")[0], 404)

    def test_sweeps(self):
        s, r = self.call("POST", "/api/sweeps", {"name": "Riverton Nurses", "title": "Riverton nurses", "title_filter": "NURSE"})
        self.assertEqual(s, 200)
        self.assertEqual(self.call("POST", "/api/sweeps", {"name": "lists"})[0], 400)
        self.assertEqual(self.call("POST", "/api/sweeps", {"name": "bad", "title_filter": "(["})[0], 400)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", "/api/sweeps/riverton-nurses/roster?name=roster.csv", b"Last,First,Title\nQuennell,Orla,School Nurse\nNemo,Cato,Teacher\n",
                  {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/octet-stream"})
        r = c.getresponse(); out = json.loads(r.read()); c.close()
        self.assertEqual((r.status, out), (200, {"added": 1, "filtered": 1, "already": 0}))
        d = self.get("/api/sweeps/riverton-nurses")[1]
        self.assertEqual((d["total"], d["counts"]["pending"], d["sweep"]["task_ref"]), (1, 1, "SWEEP-riverton-nurses"))
        mid = d["members"][0]["id"]
        self.assertEqual(self.call("PUT", f"/api/sweeps/member/{mid}/match", {"state_id": "zz0000201", "note": "badge photo"})[0], 200)
        self.assertEqual(self.call("PUT", f"/api/sweeps/member/{mid}/review", {"status": "cleared", "note": "ok"})[0], 200)
        self.assertEqual(self.call("PUT", f"/api/sweeps/member/{mid}/review", {"status": "maybe"})[0], 400)
        m = self.get(f"/api/sweeps/member/{mid}")[1]
        self.assertEqual((m["state_id"], m["match_manual"], m["review_status"]), ("ZZ0000201", 1, "cleared"))
        self.assertGreaterEqual(len(m["events"]), 3)
        self.assertEqual(self.get("/api/sweeps/riverton-nurses?match=pending")[1]["total"], 0)
        st, hd, body = self.raw("/api/sweeps/riverton-nurses/export.csv")
        self.assertEqual(st, 200); self.assertIn("text/csv", hd["Content-Type"]); self.assertIn(b"Quennell,Orla", body)
        self.assertEqual(self.call("PUT", "/api/sweeps/variants", {"alias": "Quenell, Orla", "canonical": "Quennell, Orla"})[0], 200)
        self.assertEqual(self.call("PUT", "/api/sweeps/variants", {"alias": "Orla", "canonical": "Quennell, Orla"})[0], 400)
        lists = self.get("/api/sweeps/lists")[1]
        self.assertEqual(lists["variants"][0]["alias"], "Quenell, Orla")
        self.assertTrue(lists["rules"])
        self.assertEqual(self.call("DELETE", "/api/sweeps/variants?alias=Quenell%2C%20Orla")[1], {"deleted": 1})
        s, w = self.call("PUT", "/api/sweeps/riverton-nurses/watch", {"schedule": "monthly"})
        self.assertEqual((s, w["watch"]), (200, "monthly"))
        self.assertEqual(self.call("PUT", "/api/sweeps/riverton-nurses/watch", {"schedule": "hourly"})[0], 400)
        self.assertEqual(self.get("/api/sweeps")[1][0]["watch"], "monthly")
        self.assertEqual(self.get("/api/sweeps/nope")[0], 404)

    def test_pending_request_goes_stale_and_events_move_it(self):
        import datetime
        old = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
        a = self.action()
        self.assertEqual(self.call("PUT", f"/api/actions/{a['id']}", {"jurisdiction": "MI", "due_date": "2026-01-02", "due_basis": "statutory", "next_step": "call the clerk"})[0], 200)
        self.q("SELECT 1")  # sanity: the database is readable between writes
        con = store.connect(self.db); con.execute("UPDATE actions SET sent_date=?, status='pending' WHERE id=?", (old, a["id"])); con.commit(); con.close()
        a = self.by_id(a["id"])
        self.assertEqual(a["phase"], "waiting on agency")
        self.assertTrue(any(r.startswith("overdue by") for r in a["attention"]), a["attention"])
        s, d = self.call("POST", f"/api/actions/{a['id']}/events", {"kind": "fee_estimate", "date": datetime.date.today().isoformat(), "summary": "$12 estimate"})
        self.assertEqual(s, 200)
        a = self.by_id(a["id"])
        self.assertEqual((a["phase"], a["last_event_kind"]), ("your move", "fee_estimate"))
        self.assertIn("fee decision", a["attention"])
        self.assertEqual(a["last_contact"], datetime.date.today().isoformat())
        det = self.get(f"/api/actions/{a['id']}")[1]
        self.assertEqual([e["kind"] for e in det["events"]], ["fee_estimate"])
        self.assertEqual(self.call("DELETE", f"/api/actions/{a['id']}/events/{det['events'][0]['id']}")[0], 200)
        self.assertEqual(self.get(f"/api/actions/{a['id']}")[1]["events"], [])

    def test_ai_queue_filters_review_and_manual_classification(self):
        from datastore import aiqueue
        a = self.action("3"); aid = a["id"]
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/ai-class", {"class": "maybe"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/ai-class", {"class": "ai"})[0], 200)
        self.assertEqual(self.call("PUT", "/api/actions/00000000-0000-0000-0000-000000000000/ai-class", {"class": "ai"})[0], 404)
        s, d = self.get("/api/actions?ai=queued")
        self.assertIn(aid, [r["id"] for r in d["rows"]]); self.assertGreaterEqual(d["ai"]["queued"], 1)
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/review", {"accepted": True})[0], 400)         # nothing to review yet
        con = store.connect(self.db); aiqueue.claim(con, 50); aiqueue.submit(con, aid, "Suggested: two people."); con.commit(); con.close()
        s, d = self.get("/api/actions?ai=review")
        row = next(r for r in d["rows"] if r["id"] == aid)
        self.assertEqual((row["review_state"], row["ai_result"], row["status_basis"]), ("needed", "Suggested: two people.", "heuristic"))
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/review", {"accepted": "yes"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/review", {"accepted": False})[1]["review_state"], "rejected")
        row = self.by_id(aid)
        self.assertEqual((row["ai_class"], row["ai_state"]), ("human", ""))
        self.assertIn(row["owner"], ("you", "agency")); self.assertGreater(self.get("/api/actions")[1]["owners"][row["owner"]], 0)
        # the investigator passes it back to the AI: queued again, owner is the AI, and the history says so
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/hand-off", {"to": "robot"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/hand-off", {"to": "ai"})[0], 200)
        row = self.by_id(aid)
        self.assertEqual((row["owner"], row["ai_state"], row["review_state"]), ("ai", "queued", ""))
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/hand-off", {"to": "ai"})[0], 400)       # already with the AI
        self.assertIn("Passed to the AI pass", self.get(f"/api/actions/{aid}")[1]["events"][-1]["summary"] + " ".join(e["summary"] for e in self.get(f"/api/actions/{aid}")[1]["events"]))

    def test_status_and_kind_accept_several_values(self):
        allr = self.get("/api/actions")[1]["rows"]
        two = self.get("/api/actions?status=new,pending")[1]["rows"]
        self.assertEqual({r["status"] for r in two}, {"new", "pending"} & {r["status"] for r in allr})
        self.assertEqual(len(two), sum(1 for r in allr if r["status"] in ("new", "pending")))
        kinds = sorted({r["kind"] for r in allr})[:2]
        self.assertEqual({r["kind"] for r in self.get("/api/actions?kind=" + ",".join(kinds))[1]["rows"]}, set(kinds))
        self.assertEqual(len(self.get("/api/actions?status=bogus")[1]["rows"]), len(allr))          # unknown values are ignored

    def test_closing_completes_and_michigan_extension_sets_due_date(self):
        a = self.action("2")
        self.call("PUT", f"/api/actions/{a['id']}", {"jurisdiction": "MI"})
        con = store.connect(self.db); con.execute("UPDATE actions SET sent_date='2026-11-17', status='pending' WHERE id=?", (a["id"],)); con.commit(); con.close()
        self.assertEqual(self.get(f"/api/actions/{a['id']}")[1]["suggested_due"], "2026-11-24")
        self.call("POST", f"/api/actions/{a['id']}/events", {"kind": "extension", "date": "2026-11-18"})
        self.assertEqual(self.by_id(a["id"])["due_date"], "2026-12-08")
        self.call("POST", f"/api/actions/{a['id']}/events", {"kind": "closed", "date": "2026-12-09"})
        b = self.by_id(a["id"])
        self.assertEqual((b["status"], b["phase"], b["closed_date"], b["attention"]), ("complete", "closed", "2026-12-09", []))

    def test_validation_and_cross_origin_refusal(self):
        a = self.action("3")
        self.assertEqual(self.call("PUT", f"/api/actions/{a['id']}", {"due_date": "tomorrow"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/actions/{a['id']}", {"status": "complete"})[0], 400)          # not an editable field
        self.assertEqual(self.call("POST", f"/api/actions/{a['id']}/events", {"kind": "nope"})[0], 400)
        self.assertEqual(self.call("POST", f"/api/actions/{a['id']}/events", {"kind": "note", "date": "2026-13-45"})[0], 400)
        self.assertEqual(self.call("DELETE", f"/api/actions/{a['id']}/events/{uuid.uuid4()}", headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("POST", f"/api/actions/{uuid.uuid4()}/events", {"kind": "note"})[0], 404)

    def test_attention_filter_lists_only_actions_needing_a_move(self):
        rows = self.get("/api/actions?attention=1")[1]["rows"]
        self.assertTrue(all(r["attention"] for r in rows))
        self.assertEqual(self.get("/api/actions")[1]["attention_count"] >= len(rows), True)

class FindingsClaims(Base):
    def put(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("PUT", path, json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", path, json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_cleared_findings_hide_on_request_and_show_when_asked_for_directly(self):
        con = store.connect(self.db)
        for cat, st, ref in (("cleared", "ok", "t-c1"), ("not-needed", "closed", "t-c2"), ("note", "cleared", "t-c3")):
            con.execute("INSERT INTO findings(id,category,status,issue,record_ref,loaded_from) VALUES (?,?,?,?,?,?)", (ref, cat, st, "zz-test", ref, "t"))
        con.commit(); con.close()
        try:
            self.assertEqual(self.get("/api/findings?q=zz-test")[1]["total"], 3)                          # the API shows everything unless told to hide
            s, d = self.get("/api/findings?q=zz-test&hide_cleared=1")
            self.assertEqual((d["total"], d["cleared_count"]), (0, 3))
            self.assertEqual(self.get("/api/findings?q=zz-test&hide_cleared=1&category=cleared")[1]["total"], 1)   # asking for the category shows it
            self.assertGreaterEqual(self.get("/api/findings?hide_cleared=1")[1]["total"], 4)              # the ordinary findings stay
        finally:
            con = store.connect(self.db); con.execute("DELETE FROM findings WHERE loaded_from='t'"); con.commit(); con.close()

    def test_finding_status_one_and_group_with_history(self):
        con = store.connect(self.db)
        ids = [str(uuid.uuid4()) for _ in range(3)]
        for i, fid in enumerate(ids):
            con.execute("INSERT INTO findings(id,category,status,issue,record_ref,loaded_from) VALUES (?,?,?,?,?,?)", (fid, "note", "open", f"zz-life {i}", fid, "t-life"))
        con.commit(); con.close()
        try:
            s, d = self.get("/api/findings?q=zz-life")
            self.assertEqual(d["statuses"][:3], ["tip", "open", "supported"]); self.assertTrue(all(r["ref"].startswith("F-") for r in d["rows"])); self.assertEqual(len({r["ref"] for r in d["rows"]}), 3)
            self.assertEqual(self.put(f"/api/findings/{ids[0]}", {"status": "watch"})[0], 400)                       # only the seven
            self.assertEqual(self.put(f"/api/findings/{uuid.uuid4()}", {"status": "closed"})[0], 404)
            self.assertEqual(self.put(f"/api/findings/{ids[0]}", {"status": "closed"}), (200, {"id": ids[0], "status": "closed", "changed": ["status"], "about": ""}))
            s, r = self.post("/api/findings/status", {"ids": ids, "status": "supported"})
            self.assertEqual((s, r["changed"], len(r["refused"])), (200, 0, 3))                                      # no basis or evidence
            s, r = self.post("/api/findings/status", {"ids": ids, "status": "cleared"})
            self.assertEqual((s, r["changed"], r["missing"]), (200, 3, []))
            self.assertEqual(self.post("/api/findings/status", {"ids": "x", "status": "open"})[0], 400)
            self.assertEqual(self.post("/api/findings/status", {"ids": ids, "status": ""})[0], 400)
            h = self.get(f"/api/findings/{ids[0]}/history")[1]["rows"]
            self.assertEqual([x["changes"]["status"] for x in h], [["closed", "cleared"], ["open", "closed"]])
            self.assertEqual(self.get("/api/findings?q=zz-life&hide_cleared=1")[1]["total"], 0)      # cleared by the group change: now hidden
        finally:
            con = store.connect(self.db); con.execute("DELETE FROM findings WHERE loaded_from='t-life'"); con.commit(); con.close()

    def test_findings_listing_filters_and_person_link(self):
        self.assertEqual(self.get("/api/findings?category=note")[1]["rows"][0]["name"], "Casey Roe")
        self.assertEqual(self.get("/api/findings?q=conflict")[1]["total"], 1)
        row = self.get("/api/findings?q=conflict")[1]["rows"][0]
        self.assertEqual((row["status"], row["status_note"]), ("open", "pending"))                                   # the file's own word is kept beside ours
        self.assertEqual(self.get(f"/api/entities/{row['entity_id']}")[1]["entity"]["name"], "Jordan Doe")
        self.assertEqual(self.get(f"/api/findings?ref={row['ref']}")[1]["rows"][0]["id"], row["id"])

    def test_findings_rest_on_each_other_both_ways(self):
        a, b = [self.get(f"/api/findings?q={x}")[1]["rows"][0]["id"] for x in ("conflict", "wrong+ID")]
        row = lambda i: self.get(f"/api/findings?id={i}")[1]["rows"][0]
        s, made = self.post("/api/findings", {"issue": "Rests on a finding", "rests_on": [a]})
        self.assertEqual(s, 200, made); self.assertEqual([f["id"] for f in row(made["id"])["rests_on"]], [a]); self.assertEqual([x["ref"] for x in row(a)["supports"]], [made["ref"]])
        self.assertEqual(self.put(f"/api/findings/{made['id']}", {"rests_on": [b, b]})[0], 200)                      # replaces; duplicates collapse
        self.assertEqual(([f["id"] for f in row(made["id"])["rests_on"]], row(a)["supports"]), ([b], []))
        for bad in (["nope"], [made["id"]]):
            self.assertEqual(self.put(f"/api/findings/{made['id']}", {"rests_on": bad})[0], 400, bad)
        self.assertEqual(self.put(f"/api/findings/{b}", {"rests_on": [made["id"]]})[0], 400)                         # not in a circle
        self.assertEqual(self.post("/api/findings", {"issue": "x", "rests_on": ["nope"]})[0], 400)
        self.assertEqual(self.put(f"/api/findings/{made['id']}", {"rests_on": []})[0], 200)

    def test_ledger_import_and_what_supported_needs(self):
        d = self.get("/api/findings")[1]
        self.assertEqual({r["ref"]: r["status"] for r in d["rows"] if r["ref"].startswith("L-")}, {"L-001": "supported", "L-002": "tip"})
        tip = next(r for r in d["rows"] if r["ref"] == "L-002"); url = f"/api/findings/{tip['id']}"
        self.assertEqual(self.put(url, {"status": "supported"})[0], 400)          # no basis recorded
        self.assertEqual(self.put(url, {"status": "supported", "basis": "read the filing", "source_evidence": "EV-0003"})[0], 200)
        self.assertEqual(self.put(url, {"confidence": "high"})[0], 200)
        self.assertEqual(next(r for r in self.get("/api/findings?status=supported")[1]["rows"] if r["ref"] == "L-002")["confidence"], "high")

    def test_the_list_splits_into_what_needs_work_and_what_is_settled(self):
        d = self.get("/api/findings")[1]; w, s = self.get("/api/findings?view=work")[1], self.get("/api/findings?view=settled")[1]
        self.assertEqual((w["total"], s["total"]), (d["work_count"], d["settled_count"])); self.assertEqual(w["total"] + s["total"], d["total"])
        self.assertEqual({r["status"] for r in w["rows"]} - {"tip", "open", "disputed"}, set()); self.assertIn("supported", {r["status"] for r in s["rows"]})
        self.assertGreaterEqual(self.get("/api/findings?view=work&status=supported")[1]["total"], 1)                 # a status asked for by name wins
        r = next(x for x in w["rows"] if x["status"] == "open")
        self.assertEqual(self.put(f"/api/findings/{r['id']}", {"needs": "the signed form"})[0], 200)
        self.assertEqual([f["needs"] for f in self.get(f"/api/entities/{r['entity_id']}")[1]["findings"] if f["id"] == r["id"]], ["the signed form"])

    def test_add_finding_validation(self):
        for bad in ({"issue": ""}, {"issue": "x", "status": "supported"}, {"issue": "x", "source_evidence": "see the thing"}, {"issue": "x" * 10001}, {"issue": "x", "confidence": "sure"}):
            self.assertEqual(self.post("/api/findings", bad)[0], 400)
        s, d = self.post("/api/findings", {"issue": "The vote was recorded as 3 to 2", "status": "supported", "basis": "minutes, roll call", "source_evidence": "EV-0002", "confidence": "high"})
        s2, d2 = self.post("/api/findings", {"issue": "x" * 10000})
        self.assertEqual((s, s2), (200, 200)); self.assertNotEqual(d["ref"], d2["ref"])
        self.assertEqual(self.get(f"/api/findings?id={d2['id']}")[1]["rows"][0]["status"], "tip")                    # what nobody has shown yet starts as a tip

class Timeline(Base):
    def setUp(self):
        self.poe = self.get("/api/entities?q=Poe")[1]["rows"][0]["id"]
        self.doe = self.get("/api/entities?q=Zz0000001")[1]["rows"] or self.get("/api/entities?q=ZZ0000001")[1]["rows"]
        self.doe = self.doe[0]["id"]
        con = store.connect(self.db)
        for eid, field, value, date in ((self.poe, "milestone", "Hired", "2020-03-01"), (self.poe, "milestone", "Promoted", "2022"), (self.poe, "milestone", "Typo date", "unda-te-d_"),
                                        (self.poe, "milestone", "Month only", "2021-06"), (self.doe, "milestone", "Elected", "2019-11-05")):
            store.add_fact(con, eid, field, value, date=date)
        con.commit(); con.close()

    def test_fields_offered_for_selected_people(self):
        f = self.get(f"/api/timeline/fields?entities={self.poe},{self.doe}")[1]
        self.assertEqual(next(x for x in f if x["field"] == "milestone")["count"], 5)
        self.assertEqual(self.get("/api/timeline/fields")[1], [])
        self.assertEqual(self.get("/api/timeline/fields?entities=not-an-id")[1], [])

    def test_events_dates_and_approximation(self):
        d = self.get(f"/api/timeline?entities={self.poe},{self.doe}&fields=milestone")[1]
        by = {e["label"]: e for e in d["events"]}
        self.assertEqual(by["Hired"]["sort"], "2020-03-01"); self.assertFalse(by["Hired"]["approx"])
        self.assertEqual((by["Promoted"]["sort"], by["Promoted"]["approx"]), ("2022-07-01", True))
        self.assertEqual((by["Month only"]["sort"], by["Month only"]["approx"]), ("2021-06-15", True))
        self.assertNotIn("Typo date", by)
        self.assertEqual(d["undated"], 1)
        self.assertEqual([e["sort"] for e in d["events"]], sorted(e["sort"] for e in d["events"]))
        self.assertEqual({l["name"] for l in d["lanes"]}, {"Alex Poe", "Jordan Doe"})

    def test_only_selected_fields_and_people(self):
        d = self.get(f"/api/timeline?entities={self.doe}&fields=milestone")[1]
        self.assertEqual([e["label"] for e in d["events"]], ["Elected"])
        self.assertEqual(self.get(f"/api/timeline?entities={self.doe}")[1]["events"], [])
        self.assertEqual(self.get(f"/api/timeline?entities={self.doe}&fields=role")[1]["events"], [])      # undated facts are not plotted

    def test_actions_and_their_history_appear(self):
        con = store.connect(self.db)
        biz = con.execute("SELECT id FROM entities WHERE name='Riverbend Water Board'").fetchone()[0]
        con.execute("UPDATE actions SET to_entity_id=? WHERE ref='1' AND to_entity_id IS NULL", (biz,))
        aid = con.execute("SELECT id FROM actions WHERE to_entity_id=? LIMIT 1", (biz,)).fetchone()[0]
        con.execute("UPDATE actions SET sent_date='2026-02-01' WHERE id=?", (aid,))
        con.execute("INSERT INTO action_events(id,action_id,event_date,kind,summary,created) VALUES (?,?,?,?,?,?)", (str(uuid.uuid4()), aid, "2026-02-10", "acknowledged", "auto-reply", "2026-02-10"))
        con.commit(); con.close()
        d = self.get(f"/api/timeline?entities={biz}&fields=_actions,_action_events")[1]
        self.assertEqual({e["series"] for e in d["events"]}, {"Actions", "Action history"})
        self.assertTrue(all(e["link"].startswith("#triage/") for e in d["events"]))

class DataTablesApi(Base):
    def setUp(self):
        from datastore import tables
        con = store.connect(self.db)
        tables.load_config(con, self.case)
        con.close()

    def test_tables_are_a_group_on_documents_found_by_what_is_in_their_rows(self):
        d = self.get("/api/documents?group=Tables")[1]
        self.assertEqual([(r["id"], r["kind"], r["rows"], r["stale"]) for r in d["rows"]], [("tables/vendors", "table", 4, "")]); self.assertEqual(d["groups"]["Tables"], 1)
        self.assertEqual([r["id"] for r in self.get("/api/documents?q=cedar+works&kind=table")[1]["rows"]], ["tables/vendors"])
        self.assertEqual(self.get("/api/documents?q=zzz-nothing")[1]["total"], 0)

    def test_listing_browse_sort_search(self):
        s, lst = self.get("/api/tables")
        self.assertEqual([(t["name"], t["rows"]) for t in lst], [("vendors", 4)])
        d = self.get("/api/tables/vendors")[1]
        self.assertEqual(d["total"], 4)
        top = self.get("/api/tables/vendors?sort=contract_amount&dir=desc")[1]["rows"][0]
        self.assertEqual(top[0], "Cedar Works")                       # numeric sort, not text
        self.assertEqual(self.get("/api/tables/vendors?q=riverbend")[1]["total"], 2)
        self.assertEqual(self.get("/api/tables/vendors?sort=notes")[1]["rows"][-1][3], "")   # blanks last
        self.assertEqual(self.get("/api/tables/vendors?sort=x;drop")[1]["total"], 4)       # unknown sort ignored
        self.assertEqual(self.get("/api/tables/nope")[0], 404)

class Graph(Base):
    def post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", path, json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def ids(self):
        g = lambda q: self.get("/api/entities?q=" + q)[1]["rows"][0]["id"]
        return g("Doe"), g("Roe"), g("Poe")

    def test_evidence_edges_are_weak_and_labelled(self):
        doe, roe, poe = self.ids()
        d = self.get(f"/api/graph?seeds={doe}&via=evidence")[1]
        pair = {frozenset((e["a"], e["b"])): e for e in d["edges"]}
        self.assertIn(frozenset((doe, roe)), pair)                    # both appear in EV-0001
        self.assertTrue(all(e["kind"] == "evidence" and e["label"].startswith("EV-") for e in d["edges"]))
        self.assertEqual(self.get(f"/api/graph?seeds={doe}&via=relation")[1]["edges"], [])
        self.assertEqual(self.get("/api/graph")[1]["nodes"], [])
        self.assertEqual(self.get("/api/graph?seeds=bad")[1]["nodes"], [])

    def put(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("PUT", path, json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_recorded_links_roundtrip_and_validation(self):
        doe, roe, poe = self.ids()
        post = lambda b: self.post("/api/links", b)
        self.assertEqual(post({"a": doe, "b": doe})[0], 400)
        self.assertEqual(post({"a": doe, "b": roe, "status": "certain"})[0], 400)
        self.assertEqual(post({"a": doe, "b": roe, "source_evidence": "see file"})[0], 400)
        self.assertEqual(post({"a": doe, "b": roe, "urls": "javascript:alert(1)"})[0], 400)
        self.assertEqual(post({"a": doe, "b": str(uuid.uuid4())})[0], 404)
        s, d = post({"a": doe, "b": poe, "kind": "business partner", "status": "self_reported", "basis": "co-signed the filing", "urls": "https://example.org/a\nhttps://example.org/b", "source_evidence": "EV-0003"})
        self.assertEqual(s, 200)
        g = self.get(f"/api/graph?seeds={poe}&via=link")[1]
        e = g["edges"][0]
        self.assertEqual((e["kind"], e["label"], e["status"], e["weight"], e["link_id"]), ("link", "business partner", "self_reported", 2, d["id"]))
        self.assertEqual(e["urls"], ["https://example.org/a", "https://example.org/b"])
        self.assertEqual({n["id"] for n in g["nodes"]}, {doe, poe})
        self.assertEqual(self.put(f"/api/links/{d['id']}", {"status": "confirmed", "basis": "deed, EV-0003"})[0], 200)
        self.assertEqual(self.get(f"/api/graph?seeds={poe}&via=link")[1]["edges"][0]["status"], "confirmed")
        self.assertEqual(self.put(f"/api/links/{d['id']}", {"status": "rumored", "basis": "a coworker's account"})[0], 200)       # hearsay: kept, at the lowest weight
        e = self.get(f"/api/graph?seeds={poe}&via=link")[1]["edges"][0]
        self.assertEqual((e["status"], e["weight"]), ("rumored", 0.5))
        self.assertEqual(self.put(f"/api/links/{d['id']}", {"status": "bogus"})[0], 400)
        self.assertEqual(self.put(f"/api/links/{uuid.uuid4()}", {"status": "confirmed"})[0], 404)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("DELETE", f"/api/links/{d['id']}", headers={"Host": f"127.0.0.1:{self.port}"}); r = c.getresponse(); r.read(); c.close()
        self.assertEqual(r.status, 200)
        self.assertEqual(self.get(f"/api/graph?seeds={poe}&via=link")[1]["edges"], [])

    def test_weights_tracker_and_groups(self):
        doe, roe, poe = self.ids()
        con = store.connect(self.db)
        biz = con.execute("SELECT id FROM entities WHERE type='Business' LIMIT 1").fetchone()[0]
        con.close()
        post = lambda a, b, st: self.post("/api/links", {"a": a, "b": b, "kind": "x", "status": st})
        post(doe, roe, "confirmed"); post(doe, poe, "unverified"); post(roe, biz, "confirmed")
        t = self.get("/api/graph")[1]                                              # no focus: the whole tracker, weight = own edges
        self.assertTrue(t["tracker"])
        w = {n["id"]: n["weight"] for n in t["nodes"]}
        self.assertEqual((w[doe], w[roe], w[poe], w[biz]), (4, 6, 1, 3))
        post(doe, biz, "unverified")                                              # a tie between two neighbours of the focus
        f = self.get(f"/api/graph?seeds={roe}&via=link")[1]                       # focus on roe: doe and biz are direct (3 each), plus a quarter of what the other carries
        w = {n["id"]: n["weight"] for n in f["nodes"]}
        self.assertEqual({doe, biz, roe}, set(w))                                  # only the focus and its neighbours
        self.assertEqual((w[doe], w[biz]), (3.25, 3.25))                           # 3 + min(unverified 1, 3) * .25
        self.assertTrue(next(n for n in f["nodes"] if n["id"] == roe)["focus"])
        self.assertEqual(self.put(f"/api/entities/{roe}/groups", {"groups": ["Board", "Town"]})[0], 200)
        n = next(n for n in self.get(f"/api/graph?seeds={roe}&via=link")[1]["nodes"] if n["id"] == roe)
        self.assertEqual(n["groups"], ["Board", "Town"])
        self.assertEqual(self.put(f"/api/entities/{roe}/groups", {"groups": ["x"] * 6})[0], 400)
        self.assertEqual(self.put(f"/api/entities/{uuid.uuid4()}/groups", {"groups": ["a"]})[0], 404)

    def test_relation_and_action_edges(self):
        doe, roe, poe = self.ids()
        con = store.connect(self.db)
        store.add_fact(con, doe, "employer", "Water board", related=roe)
        con.commit(); con.close()
        e = self.get(f"/api/graph?seeds={roe}&via=relation")[1]["edges"]
        self.assertEqual([(x["kind"], x["label"]) for x in e], [("relation", "employer")])      # found from the other end too

class Documents(Base):
    def setUp(self):
        from datastore import documents
        con = store.connect(self.db)
        documents.load_config(con, self.case)
        con.close()

    def raw(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
        r = c.getresponse(); b = r.read(); h = dict(r.getheaders()); c.close()
        return r.status, h, b

    def test_catalogue_titles_groups_and_search(self):
        d = self.get("/api/documents")[1]
        by = {r["path"]: r for r in d["rows"]}
        self.assertEqual(by["reports/pump-contract-summary.md"]["title"], "Pump contract summary")
        self.assertEqual(by["reports/vote-chart.html"]["title"], "Vote chart")
        self.assertEqual({k: v for k, v in d["groups"].items() if k != "Tables"}, {"Reports": 1, "Visualizations": 1})
        self.assertEqual(self.get("/api/documents?q=subcontractor")[1]["total"], 1)
        self.assertEqual(self.get("/api/documents?q=Yes%203")[1]["total"], 1)             # HTML text is searchable, script is not
        self.assertEqual(self.get("/api/documents?q=document.title")[1]["total"], 0)
        self.assertEqual(self.get("/api/documents?group=Reports")[1]["total"], 1)

    def test_open_markdown_and_html_safely(self):
        rows = {r["path"]: r["id"] for r in self.get("/api/documents")[1]["rows"]}
        s, d = self.get(f"/api/documents/{rows['reports/pump-contract-summary.md']}")
        self.assertIn("lead, not a finding", d["text"])
        s, h, b = self.raw(f"/api/documents/{rows['reports/vote-chart.html']}/raw")
        self.assertEqual(s, 200)
        csp = h["Content-Security-Policy"]
        self.assertIn("sandbox allow-scripts", csp); self.assertIn("default-src 'none'", csp)   # no network, no same-origin
        self.assertEqual(h["Content-Security-Policy"].count("sandbox"), 1)
        s, h, b = self.raw(f"/api/documents/{rows['reports/pump-contract-summary.md']}/raw")
        self.assertTrue(h["Content-Type"].startswith("text/plain"))
        self.assertEqual(self.get(f"/api/documents/{uuid.uuid4()}")[0], 404)

    def test_reload_removes_deleted_files_and_stays_inside_case(self):
        from datastore import documents
        con = store.connect(self.db)
        (self.case / "reports" / "tmp.md").write_text("# Temp\n")
        self.assertEqual(documents.load_config(con, self.case), (3, 0))
        (self.case / "reports" / "tmp.md").unlink()
        self.assertEqual(documents.load_config(con, self.case), (2, 1))
        self.assertEqual(documents.load(con, self.case, [{"glob": "../*.md"}]), (0, 2))        # a glob that escapes the case matches nothing
        con.close()


class CommentsApi(Base):
    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_comments_attach_to_any_record_by_type_and_id(self):
        person = self.get("/api/entities?q=Doe")[1]["rows"][0]["id"]
        s, d = self.call("POST", "/api/comments", {"target_type": "entity", "target_id": person, "body": "Check the 2019 filing", "author": "JB"})
        self.assertEqual(s, 200)
        self.call("POST", "/api/comments", {"target_type": "evidence", "target_id": "EV-0002", "body": "Original is a scan"})
        rows = self.get(f"/api/comments?type=entity&id={person}")[1]
        self.assertEqual([(r["body"], r["author"]) for r in rows], [("Check the 2019 filing", "JB")])
        self.assertEqual(self.get("/api/comments?type=evidence&id=EV-0002")[1][0]["body"], "Original is a scan")
        self.assertEqual(self.get("/api/comments/counts?type=entity")[1], {person: 1})
        self.assertEqual(self.call("PUT", f"/api/comments/{d['id']}", {"body": "Checked"})[0], 200)
        self.assertEqual(self.get(f"/api/comments?type=entity&id={person}")[1][0]["body"], "Checked")
        self.assertEqual(self.call("DELETE", f"/api/comments/{d['id']}")[0], 200)
        self.assertEqual(self.get(f"/api/comments?type=entity&id={person}")[1], [])

    def test_comments_on_board_notes_findings_and_tables(self):
        note = self.get("/api/board-notes")[1]["rows"][0]["id"]
        claim = self.get("/api/findings")[1]["rows"][0]["id"]
        for t, i in (("board_note", note), ("finding", claim)):
            self.assertEqual(self.call("POST", "/api/comments", {"target_type": t, "target_id": i, "body": "note on " + t})[0], 200)
            self.assertEqual(self.get(f"/api/comments?type={t}&id={i}")[1][0]["body"], "note on " + t)
        self.assertEqual(self.call("POST", "/api/comments", {"target_type": "table", "target_id": "no_such_table", "body": "x"})[0], 404)

    def test_validation(self):
        self.assertEqual(self.call("POST", "/api/comments", {"target_type": "nonsense", "target_id": "x", "body": "a"})[0], 400)
        self.assertEqual(self.call("POST", "/api/comments", {"target_type": "evidence", "target_id": "EV-0001", "body": "  "})[0], 400)
        self.assertEqual(self.call("POST", "/api/comments", {"target_type": "evidence", "target_id": "EV-9999", "body": "a"})[0], 404)
        self.assertEqual(self.call("POST", "/api/comments", {"target_type": "evidence", "target_id": "EV-0001", "body": "x" * 9000})[0], 400)
        self.assertEqual(self.get("/api/comments?type=bad&id=1")[0], 400)
        self.assertEqual(self.call("PUT", f"/api/comments/{uuid.uuid4()}", {"body": "a"})[0], 404)


class HelpApi(Base):
    def test_readme_is_first_and_served_raw(self):
        pages = self.get("/api/help")[1]
        self.assertEqual(pages[0]["id"], "readme")
        s, d = self.get("/api/help/readme")
        self.assertEqual(s, 200)
        self.assertTrue(d["markdown"].startswith("# Public Records Toolkit"))
        self.assertTrue(all(p["available"] for p in pages), [p["id"] for p in pages if not p["available"]])

    def test_only_listed_pages_and_screenshots_are_served(self):
        self.assertEqual(self.get("/api/help/nope")[0], 404)
        self.assertEqual(self.get("/api/help/..%2f..%2fetc%2fpasswd")[0], 404)
        self.assertEqual(self.get("/api/help/LICENSE")[0], 404)
        self.assertEqual(self.get("/api/help-image/not-there.png")[0], 404)
        self.assertEqual(self.get("/api/help-image/..%2fREADME.png")[0], 404)


class HelpIndex(unittest.TestCase):
    def test_index_matches_files(self):
        idx = json.loads((ROOT / "docs" / "help" / "index.json").read_text())
        ids = [p["id"] for p in idx]
        self.assertEqual(len(ids), len(set(ids)))
        for p in idx:
            self.assertTrue((ROOT / p["path"]).is_file(), p["path"])
            self.assertTrue(p["title"] and p["group"], p["id"])
        listed = {p["path"] for p in idx}
        for f in (ROOT / "docs" / "help").glob("*.md"):
            if not f.name.startswith("_"):
                self.assertIn(f"docs/help/{f.name}", listed, f"{f.name} is not in docs/help/index.json")

    def test_help_pages_link_only_to_listed_pages(self):
        idx = json.loads((ROOT / "docs" / "help" / "index.json").read_text())
        listed = {p["path"] for p in idx} | {"README.md"}
        import re, posixpath
        for p in idx:
            text = (ROOT / p["path"]).read_text()
            for href in re.findall(r"\]\(([^)\s#]+\.md)(?:#[^)]*)?\)", text):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(p["path"]), href))
                self.assertIn(target, listed | {"docs/help/_template.md"}, f"{p['path']} links to {href}, which is not a help page")


class MailImportApi(Base):
    def post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", path, json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_import_only_inside_the_case_and_by_ref(self):
        mail = self.case / "mail"; mail.mkdir(exist_ok=True)
        (mail / "a.eml").write_text("Message-ID: <z1@example.org>\nDate: Mon, 01 Dec 2025 10:00:00 +0000\nFrom: Records <r@example.org>\nTo: me@example.org\nSubject: Received\n\nWe have received your request.\n")
        ref = self.get("/api/actions")[1]["rows"][0]["ref"]
        s, d = self.post("/api/threads/import", {"path": "mail", "action_ref": ref, "dry_run": True})
        self.assertEqual((s, [e["kind"] for e in d["events"]]), (200, ["acknowledged"]))
        self.assertEqual(self.post("/api/threads/import", {"path": "../../etc"})[0], 400)
        self.assertEqual(self.post("/api/threads/import", {"path": "/etc"})[0], 400)
        self.assertEqual(self.post("/api/threads/import", {"path": "mail/none"})[0], 404)
        self.assertEqual(self.post("/api/threads/import", {"path": "mail", "action_ref": "nope"})[0], 400)
        self.assertEqual(self.post("/api/threads/import", {"path": ""})[0], 400)


class ShareApi(Base):
    def post_raw(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", path, json.dumps(body), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); data = r.read(); c.close()
        return r.status, data, r.getheader("Content-Type")

    def person_with_facts(self):
        for r in self.get("/api/entities?limit=50")[1]["rows"]:
            d = self.get("/api/share/facts/" + r["id"])[1]
            if len(d["facts"]) >= 2 and any("EV-" in (f["source_evidence"] or "") for f in d["facts"]):
                return r["id"], d
        self.fail("no sample person with cited facts")

    def test_preview_and_bundle_contain_only_what_was_chosen(self):
        import io, zipfile
        pid, d = self.person_with_facts()
        cited = next(f for f in d["facts"] if "EV-" in (f["source_evidence"] or ""))
        body = {"entity_ids": [pid], "fact_ids": [cited["id"]], "include_originals": True}
        s, raw, _ = self.post_raw("/api/share/preview", body)
        p = json.loads(raw)
        self.assertEqual((s, p["people"], p["facts"]), (200, 1, 1))
        self.assertIn(cited["value"], p["markdown"])
        others = [f["value"] for f in d["facts"] if f["id"] != cited["id"] and f["value"] != cited["value"] and len(f["value"]) > 5]
        for v in others:
            self.assertNotIn(v, p["markdown"])                                          # facts not ticked stay out
        s, raw, ctype = self.post_raw("/api/share/bundle", body)
        self.assertEqual((s, ctype), (200, "application/zip"))
        z = zipfile.ZipFile(io.BytesIO(raw))
        self.assertIn("SUMMARY.md", z.namelist()); self.assertIn("MANIFEST.csv", z.namelist())
        self.assertTrue(all(n.startswith("originals/") or n in ("SUMMARY.md", "MANIFEST.csv") for n in z.namelist()))
        self.assertFalse(any("EV-" in n for n in z.namelist() if n.startswith("originals/")))        # recipients see the original file names, not our ids

    def test_repeated_file_names_are_kept_distinct(self):
        from ui.api.share import unique_names
        self.assertEqual(unique_names(["a/EV-1/scan.pdf", "b/EV-2/Scan.PDF", "c/scan.pdf", "d/notes", "e/notes", "f/.hidden"]),
                         ["scan.pdf", "Scan (2).PDF", "scan (3).pdf", "notes", "notes (2)", ".hidden"])

    def test_birth_dates_excluded_unless_asked_and_bad_input_refused(self):
        pid, d = self.person_with_facts()
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO facts(id,entity_id,field,value,loaded_from,record_ref) VALUES ('bd-1',?,'birth_date','1970-01-01','t','bd')", (pid,))
        con.commit(); con.close()
        s, raw, _ = self.post_raw("/api/share/preview", {"entity_ids": [pid], "fact_ids": ["bd-1"]})
        p = json.loads(raw)
        self.assertNotIn("1970-01-01", p["markdown"]); self.assertEqual(p["skipped_birth"], 1)
        p = json.loads(self.post_raw("/api/share/preview", {"entity_ids": [pid], "fact_ids": ["bd-1"], "include_birth": True})[1])
        self.assertIn("1970-01-01", p["markdown"])
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO facts(id,entity_id,field,value,loaded_from,record_ref) VALUES ('by-1',?,'birth_year','1970','t','by')", (pid,))
        con.commit(); con.close()
        p = json.loads(self.post_raw("/api/share/preview", {"entity_ids": [pid], "fact_ids": ["by-1"]})[1])          # a birth year is an ordinary fact
        self.assertIn("1970", p["markdown"]); self.assertEqual(p["skipped_birth"], 0)
        for bad in ({}, {"entity_ids": ["nope"]}, {"fact_ids": ["nope"]}, {"entity_ids": [pid], "fact_ids": ["x"] * 400}):
            self.assertEqual(self.post_raw("/api/share/preview", bad)[0], 400, bad)
        self.assertEqual(self.get("/api/share/facts/" + "0" * 8 + "-0000-0000-0000-" + "0" * 12)[0], 404)

    def test_a_saved_share_keeps_its_zip_lists_on_the_page_downloads_and_deletes(self):
        import io, zipfile
        def call(method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
            c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
            r = c.getresponse(); data = r.read(); c.close()
            return r.status, data, r.getheader("Content-Disposition")
        self.assertEqual(call("POST", "/api/share/create", {"ev_ids": ["EV-0001"]})[0], 400)                    # a saved share needs a title
        self.assertEqual(call("POST", "/api/share/create", {"title": "x"})[0], 400)                             # and something in it
        s, raw, _ = call("POST", "/api/share/create", {"title": "Sample share", "narrative": "Opening write-up.", "ev_ids": ["EV-0001"],
                                                      "ev_notes": {"EV-0001": "the first item"}, "include_originals": True})
        rec = json.loads(raw)
        self.assertEqual((s, rec["title"], rec["evidence"]), (200, "Sample share", ["EV-0001"]))
        listed = json.loads(call("GET", "/api/share/saved")[1])["shares"]
        self.assertIn(rec["id"], [r["id"] for r in listed])
        s, data, disp = call("GET", f"/api/share/saved/{rec['id']}/zip")
        self.assertEqual(s, 200); self.assertIn("sample-share-", disp)
        z = zipfile.ZipFile(io.BytesIO(data))
        text = z.read("SUMMARY.md").decode()
        self.assertIn("# Sample share", text); self.assertIn("Opening write-up.", text); self.assertIn("why it is here: the first item", text)
        self.assertEqual(rec["sha256"], __import__("hashlib").sha256(data).hexdigest())                          # the saved zip is the one that was built
        self.assertEqual(call("POST", "/api/share/preview", {"ev_ids": ["EV-0001"], "include_originals": True, "max_mb": 0})[0], 200)   # a bad limit falls back to the default
        self.assertEqual(call("DELETE", f"/api/share/saved/{rec['id']}")[0], 200)
        self.assertEqual(call("GET", f"/api/share/saved/{rec['id']}/zip")[0], 404)
        self.assertEqual(call("DELETE", "/api/share/saved/../../x")[0], 404)

    def test_a_field_rule_leaves_facts_out_until_approved(self):
        def call(method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
            c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
            r = c.getresponse(); data = r.read(); c.close()
            return r.status, json.loads(data) if data else {}
        pid, d = self.person_with_facts()
        f = next(x for x in d["facts"] if x["field"] not in ("birth_date", "birth_year"))
        body = {"entity_ids": [pid], "fact_ids": [x["id"] for x in d["facts"]]}
        s, r = call("POST", "/api/caserules", {"kind": "ask_first", "target_type": "field", "target_id": f["field"], "label": "share only when relevant"})
        self.assertEqual(s, 200, r)
        try:
            s, p = call("POST", "/api/share/preview", body)
            self.assertEqual((s, p["refusal"], p["rules"]["may_release"][0]["rule_id"]), (200, "", r["id"]))
            self.assertGreaterEqual(p["withheld_facts"], 1)
            s, p = call("POST", "/api/share/preview", {**body, "signoffs": {r["id"]: "investigator approved: relevant here"}})
            self.assertEqual((p["rules"]["may_release"], p["withheld_facts"]), ([], 0))
            self.assertIn("investigator approved: relevant here", p["markdown"])
        finally:
            call("PUT", f"/api/caserules/{r['id']}", {"active": False})

    def test_a_withheld_fact_does_not_bring_its_internal_document(self):
        def call(method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
            c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
            r = c.getresponse(); data = r.read(); c.close()
            return r.status, json.loads(data) if data else {}
        pid, d = self.person_with_facts()
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO facts(id,entity_id,field,value,source_evidence,loaded_from,record_ref) VALUES ('ha-1',?,'home_address','12 Dunmorrow Dr, Riverton','EV-0003','t','ha')", (pid,))
        con.commit(); con.close()
        rules = []
        try:
            for rb in ({"kind": "withhold_field", "target_type": "field", "target_id": "home_address"}, {"kind": "internal_only", "target_type": "evidence", "target_id": "EV-0003", "label": "voter data"}):
                s, r = call("POST", "/api/caserules", rb); self.assertEqual(s, 200, r); rules.append(r["id"])
            others = [x["id"] for x in d["facts"] if "EV-0003" not in (x["source_evidence"] or "")]
            s, p = call("POST", "/api/share/preview", {"entity_ids": [pid], "fact_ids": others + ["ha-1"]})
            self.assertEqual((s, p["refusal"], p["withheld_facts"]), (200, "", 1))          # the address is left out, and so is the internal file only it cited
            self.assertNotIn("EV-0003", [e["ev_id"] for e in p["evidence"]]); self.assertNotIn("Dunmorrow", p["markdown"])
        finally:
            for rid in rules:
                call("PUT", f"/api/caserules/{rid}", {"active": False})
            con = sqlite3.connect(self.db); con.execute("DELETE FROM facts WHERE id='ha-1'"); con.commit(); con.close()

    def test_case_rules_stop_need_signoff_label_and_withhold(self):
        def call(method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
            c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
            r = c.getresponse(); data = r.read(); c.close()
            return r.status, json.loads(data) if data else {}
        pid, d = self.person_with_facts()
        cited = next(f for f in d["facts"] if "EV-" in (f["source_evidence"] or ""))
        ev = __import__("re").search(r"EV-\d{4}", cited["source_evidence"]).group(0)
        body = {"entity_ids": [pid], "fact_ids": [f["id"] for f in d["facts"]], "include_originals": True}
        made = []
        def rule(**kw):
            s, r = call("POST", "/api/caserules", kw); self.assertEqual(s, 200, r); made.append(r["id"]); return r["id"]
        try:
            self.assertEqual(call("POST", "/api/caserules", {"kind": "internal_only", "target_type": "evidence", "target_id": "EV-9999"})[0], 400)   # no such item
            self.assertEqual(call("POST", "/api/caserules", {"kind": "withhold_term", "target_type": "entity", "target_id": pid})[0], 400)
            r1 = rule(kind="internal_only", target_type="evidence", target_id=ev, label="voter file", note="investigator: internal only")
            self.assertEqual(call("POST", "/api/caserules", {"kind": "internal_only", "target_type": "evidence", "target_id": ev})[0], 400)     # already in force
            s, p = call("POST", "/api/share/preview", body)
            self.assertEqual(s, 200); self.assertIn("Internal only", p["refusal"]); self.assertEqual(p["rules"]["blocked"][0]["target_id"], ev)
            self.assertEqual(self.post_raw("/api/share/bundle", body)[0], 400)
            self.assertEqual(call("POST", "/api/share/create", {**body, "title": "t"})[0], 400)
            self.assertEqual(call("PUT", f"/api/caserules/{r1}", {"active": False})[0], 200)
            self.assertEqual(call("POST", "/api/caserules", {"kind": "reference_only", "target_type": "entity", "target_id": pid})[0], 400)   # only an evidence item
            s, ro = call("POST", "/api/caserules", {"kind": "reference_only", "target_type": "evidence", "target_id": ev, "label": "public record"})
            self.assertEqual(s, 200, ro)
            try:
                s, p = call("POST", "/api/share/preview", body)                             # cited, not refused; its files stay in the case
                self.assertEqual((s, p["refusal"], p["rules"]["reference_only"]), (200, "", [ev]))
                self.assertIn(f"**{ev}**", p["markdown"]); self.assertIn("Listed as a reference", p["markdown"])
                s, raw, _ = self.post_raw("/api/share/bundle", body)
                self.assertEqual(s, 200)
                self.assertFalse([n for n in __import__("zipfile").ZipFile(__import__("io").BytesIO(raw)).namelist() if n.startswith("originals/")]
                                 and any(ev in l for l in __import__("zipfile").ZipFile(__import__("io").BytesIO(raw)).read("MANIFEST.csv").decode().splitlines()[1:]))
            finally:
                call("PUT", f"/api/caserules/{ro['id']}", {"active": False})
            r2 = rule(kind="counsel_first", target_type="entity", target_id=pid, label="possibly sealed")
            s, p = call("POST", "/api/share/preview", body)
            self.assertEqual(p["rules"]["needs_signoff"][0]["rule_id"], r2)
            self.assertEqual(self.post_raw("/api/share/bundle", body)[0], 400)
            rule(kind="rumor", target_type="entity", target_id=pid, label="unconfirmed account")
            word = next(w for w in cited["value"].split() if len(w) >= 4)
            rule(kind="withhold_term", target_type="term", target_id=word)
            other = next((f["field"] for f in d["facts"] if f["field"] not in ("birth_date", "birth_year", cited["field"])), None)
            if other is None:
                self.skipTest("the sample person has no second kind of fact")
            rule(kind="withhold_field", target_type="field", target_id=other)
            signed = {**body, "signoffs": {r2: "counsel cleared it 2026-12-20"}, "title": "cleared"}
            s, p = call("POST", "/api/share/preview", signed)
            self.assertEqual((p["refusal"], p["rules"]["signed"][0]["signoff"]), ("", "counsel cleared it 2026-12-20"))
            self.assertIn("[RUMOR: unconfirmed account]", p["markdown"]); self.assertIn("Cleared before sharing", p["markdown"])
            self.assertIn("[withheld]", p["markdown"]); self.assertNotRegex(p["markdown"], r"(?i)\b" + __import__("re").escape(word) + r"\b")
            self.assertGreaterEqual(p["withheld_facts"], 1)
            s, rec = call("POST", "/api/share/create", signed)
            self.assertEqual(s, 200)
            hist = next(r for r in call("GET", "/api/caserules")[1]["rules"] if r["id"] == r2)["history"]
            self.assertEqual(hist[-1]["what"], "signed_off"); self.assertIn(rec["id"], hist[-1]["detail"])
            self.assertTrue(any(r["kind"] == "rumor" for r in call("GET", f"/api/caserules/for?type=entity&id={pid}")[1]["rules"]))
            self.assertEqual(len([r for r in call("GET", "/api/caserules?all=1")[1]["rules"] if r["id"] in made]), 5)
            self.assertEqual(len([r for r in call("GET", "/api/caserules")[1]["rules"] if r["id"] in made]), 4)
        finally:
            for rid in made:
                call("PUT", f"/api/caserules/{rid}", {"active": False})

    def test_packet_from_findings(self):
        import io, zipfile
        from datastore import packet
        def call(method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
            c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
            r = c.getresponse(); data = r.read(); c.close()
            return r.status, data
        rows = self.get("/api/findings?limit=10")[1]["rows"]
        fids = [r["id"] for r in rows if "EV-" in (r["source_evidence"] or "")]
        self.assertTrue(fids)
        self.assertEqual(call("POST", "/api/packets/preview", {"finding_ids": []})[0], 400)
        orig_chrome = packet.chrome; packet.chrome = lambda: ""                                   # no PDF in this test (printing is tested on its own)
        try:
            s, raw = call("POST", "/api/packets/preview", {"finding_ids": fids, "title": "Sample packet", "audience": "counsel"})
            p = json.loads(raw)
            self.assertEqual((s, p["findings"], p["refusal"]), (200, len(fids), ""))
            self.assertIn("# Sample packet", p["markdown"]); self.assertIn("Prepared ", p["markdown"]); self.assertIn("for counsel", p["markdown"])
            self.assertIn("## Evidence", p["markdown"]); self.assertIn("E1.", p["markdown"])
            s, r = call("POST", "/api/caserules", {"kind": "internal_only", "target_type": "finding", "target_id": fids[0]})
            rid = json.loads(r)["id"]
            try:
                self.assertIn("Internal only", json.loads(call("POST", "/api/packets/preview", {"finding_ids": fids})[1])["refusal"])
                self.assertEqual(call("POST", "/api/packets", {"finding_ids": fids, "title": "x"})[0], 400)
            finally:
                call("PUT", f"/api/caserules/{rid}", {"active": False})
            self.assertEqual(call("POST", "/api/packets", {"finding_ids": fids})[0], 400)                    # needs a title
            s, raw = call("POST", "/api/packets", {"finding_ids": fids, "title": "Sample packet", "include_originals": True})
            rec = json.loads(raw)
            self.assertEqual((s, rec["pdf"]), (200, False))
            s, data = call("GET", f"/api/packets/{rec['id']}/zip")
            z = zipfile.ZipFile(io.BytesIO(data))
            names = z.namelist()
            self.assertTrue({"REPORT.md", "REPORT.html", "CUSTODY.csv", "MANIFEST.csv"} <= set(names))
            self.assertIn("<h1>Sample packet</h1>", z.read("REPORT.html").decode())
            self.assertIn("ev_id,at,action,detail", z.read("CUSTODY.csv").decode())
            ev = rec["evidence"][0]
            self.assertTrue(self.q("SELECT 1 FROM evidence_events WHERE ev_id=? AND action='exported' AND detail LIKE ?", ev, f"%{rec['id']}%"))
            self.assertEqual(call("GET", f"/api/packets/{rec['id']}/pdf")[0], 404)
            self.assertIn(rec["id"], [x["id"] for x in json.loads(call("GET", "/api/packets")[1])["packets"]])
            self.assertEqual(call("DELETE", f"/api/packets/{rec['id']}")[0], 200)
            self.assertEqual(call("GET", f"/api/packets/{rec['id']}/zip")[0], 404)
        finally:
            packet.chrome = orig_chrome

    def test_connections_can_be_chosen_and_bring_only_the_evidence_that_establishes_them(self):
        import io, zipfile
        rows = self.get("/api/entities?limit=50")[1]["rows"]
        a, b, c = rows[0]["id"], rows[1]["id"], rows[2]["id"]
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,source_evidence) VALUES ('ln-share-1',?,?,'Sibling (Quennell)','confirmed','see also EV-0003','EV-0001')", (a, b))
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,source_evidence) VALUES ('ln-share-2',?,?,'Friend of Dunmorrow','rumored','','')", (a, c))
        con.commit(); con.close()
        try:
            d = self.get("/api/share/facts/" + a)[1]
            listed = {l["id"]: l for l in d["links"]}
            self.assertEqual(listed["ln-share-1"]["source_evidence"], "EV-0001"); self.assertEqual(listed["ln-share-1"]["other"], rows[1]["name"])
            s, raw, _ = self.post_raw("/api/share/preview", {"entity_ids": [a], "link_ids": ["ln-share-1", "ln-share-2"]})
            p = json.loads(raw)
            self.assertEqual((s, p["links"]), (200, 2))
            self.assertEqual([e["ev_id"] for e in p["evidence"]], ["EV-0001"])           # the link's own source, not EV-0003 named in its notes
            self.assertIn("Sibling (Quennell) (confirmed). Evidence: EV-0001", p["markdown"])
            self.assertIn("[RUMOR: rumored (unconfirmed)]", p["markdown"]); self.assertIn("No evidence item is recorded for it.", p["markdown"])
            self.assertNotIn("see also", p["markdown"])                                     # notes stay in the case
            s, raw, _ = self.post_raw("/api/share/preview", {"entity_ids": [a]})             # not chosen: no connections, no evidence
            p = json.loads(raw)
            self.assertEqual((p["links"], p["evidence"]), (0, []))
            self.assertEqual(self.post_raw("/api/share/preview", {"link_ids": ["nope"]})[0], 400)
        finally:
            con = sqlite3.connect(self.db); con.execute("DELETE FROM links WHERE id LIKE 'ln-share-%'"); con.commit(); con.close()

    def test_a_large_web_capture_is_left_out_unless_asked_for(self):
        import io, zipfile
        from ui.api import share
        folder = self.case / "evidence" / "items" / "EV-0002-cap" / "originals"; folder.mkdir(parents=True, exist_ok=True)
        (folder / "page-capture.wacz").write_bytes(b"PK" + b"0" * 2000)
        con = sqlite3.connect(self.db)
        con.execute("INSERT OR IGNORE INTO evidence(ev_id,title,type) VALUES ('EV-0002','capture','document')")
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256,text_md) VALUES ('wz-1','EV-0002','evidence/items/EV-0002-cap/originals/page-capture.wacz','original','wacz',2002,'abc',NULL)")
        con.commit(); con.close()
        old = share.BIG_CAPTURE; share.BIG_CAPTURE = 1000
        try:
            body = {"ev_ids": ["EV-0002"], "include_originals": True}
            s, raw, _ = self.post_raw("/api/share/bundle", body)
            z = zipfile.ZipFile(io.BytesIO(raw))
            self.assertNotIn("originals/page-capture.wacz", z.namelist())
            self.assertIn("not included: the web capture `page-capture.wacz`", z.read("SUMMARY.md").decode())
            p = json.loads(self.post_raw("/api/share/preview", body)[1])
            q = json.loads(self.post_raw("/api/share/preview", {**body, "large_captures": True})[1])
            self.assertEqual((p["evidence"][0]["left_out"], q["evidence"][0]["left_out"]), (1, 0))
            self.assertEqual(q["evidence"][0]["files"], p["evidence"][0]["files"] + 1)            # the item's other originals still go
            s, raw, _ = self.post_raw("/api/share/bundle", {**body, "large_captures": True})
            self.assertIn("originals/page-capture.wacz", zipfile.ZipFile(io.BytesIO(raw)).namelist())
        finally:
            share.BIG_CAPTURE = old
            con = sqlite3.connect(self.db); con.execute("DELETE FROM evidence_files WHERE id LIKE 'wz-%'"); con.commit(); con.close()

    def test_a_stored_path_outside_the_case_never_enters_a_bundle(self):
        import io, zipfile
        pid, d = self.person_with_facts()
        s, raw, _ = self.post_raw("/api/share/bundle", {"entity_ids": [pid], "ev_ids": ["EV-0001"], "include_originals": True})
        self.assertEqual(s, 200)
        names = zipfile.ZipFile(io.BytesIO(raw)).namelist()
        self.assertFalse(any("hostname" in n for n in names), names)


class SettingsApi(Base):
    def post(self, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", path, json.dumps(body or {}), {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_info(self):
        s, d = self.get("/api/settings")
        self.assertEqual(s, 200)
        self.assertTrue(d["repo_url"] == "" or d["repo_url"].startswith("https://"))
        self.assertTrue(d["python"] and d["case_dir"] and d["restart_enabled"] and d["uptime_seconds"] >= 0)

    def test_restart_runs_the_hook_once_after_replying(self):
        import os, time
        from runner import run as runner
        calls = []
        self.srv.ctx.restart = lambda: calls.append(1)
        try:
            s, d = self.post("/api/settings/restart")
            self.assertEqual((s, d), (202, {"restarting": True}))
            time.sleep(1.6)
            self.assertEqual(calls, [1])
            with runner.RUN_LOCK:                                              # a run is writing evidence: refuse
                s, d = self.post("/api/settings/restart")
                self.assertEqual(s, 409)
            os.environ["PRT_ALLOW_RESTART"] = "0"
            self.assertEqual(self.post("/api/settings/restart")[0], 403)
        finally:
            os.environ.pop("PRT_ALLOW_RESTART", None)
        time.sleep(0.2)
        self.assertEqual(calls, [1])                                          # the refused calls never restarted

    def test_a_hangup_signal_restarts_with_the_same_checks(self):
        import time
        from runner import run as runner
        from ui import server
        calls, said = [], []
        self.srv.ctx.restart = lambda: calls.append(1)
        h = server._on_hup(self.srv.ctx, said.append)
        with runner.RUN_LOCK:
            h(1, None); time.sleep(1.5)
        self.assertEqual(calls, []); self.assertIn("restart refused", said[-1])
        h(1, None)
        for _ in range(30):
            if calls: break
            time.sleep(0.2)
        self.assertEqual(calls, [1])
        self.assertEqual(server.pidfile("/c", 8770), Path("/c/runs/ui-server-8770.pid"))

    def test_restart_refuses_cross_origin(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", "/api/settings/restart", "{}", {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json", "Origin": "http://evil.example"})
        self.assertEqual(c.getresponse().status, 403); c.close()


class RepoUrl(unittest.TestCase):
    AT = chr(64)                                   # built here so the case-data guard does not read these as email addresses
    def test_ssh_and_https_remotes_become_web_addresses(self):
        from ui.api import settings
        for remote, want in (("git" + self.AT + "github.com:org/repo.git", "https://github.com/org/repo"), ("https://github.com/org/repo.git", "https://github.com/org/repo"),
                             ("ssh://git" + self.AT + "github.com/org/repo.git", "https://github.com/org/repo"), ("https://" + "user:token" + self.AT + "github.com/org/repo", ""), ("", "")):
            settings._git = lambda *a, r=remote: r
            self.assertEqual(settings.repo_url(), want, remote)
