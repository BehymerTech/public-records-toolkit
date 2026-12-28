"""Functional test of the web pages: a toolkit server on the sample case, each page opened in headless Chrome, no script errors and the expected parts present.
Skipped when Node or Chrome/Chromium is not installed."""
import json, shutil, socket, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import actions, ingest, store

CHROME = next((p for p in (shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")) if p), None)
NODE = shutil.which("node")

@unittest.skipUnless(CHROME and NODE, "needs node and Chrome or Chromium")
class Smoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", cls.case)
        ingest.build(cls.case, cls.case / "datastore" / "case.db")
        con = store.connect(cls.case / "datastore" / "case.db")
        actions.import_tracker(con, cls.case / "tracker.md", "tracker.md")
        cls.person = con.execute("SELECT id FROM entities WHERE type='Person' ORDER BY name LIMIT 1").fetchone()[0]
        cls.biz = store.named(con, "Business", "Example Club Inc")
        from datastore import bizflow                                         # an IRS list row naming the business without being it, waiting to be placed
        bizflow._ensure(con)
        row = {"ein": "521538575", "name": "SAMPLE HONOR SOCIETY", "sort_name": "EXAMPLE CLUB", "subsection": "03", "address": "1 A ST, RIVERTON, OH 45402",
               "irs_revocation_date": "2011-11-15", "irs_revocation_posted": "2012-07-09", "irs_reinstatement_date": ""}
        bizflow._candidates(con, cls.case, cls.biz, "Example Club Inc", [(row, bizflow.SECONDARY)], "", "test")
        cls.biztask = con.execute("SELECT id FROM actions WHERE loaded_from='business-workflow'").fetchone()[0]
        from datastore import intake                                          # two records a source added on its own, waiting in the new-records review
        before = intake.mark(con)
        cls.held = [store.add_entity(con, "Business", "Example Look-Alike Society"), store.add_entity(con, "Business", "Example Neighbourhood Fund")]
        intake.note_created(con, before, "test-connector")
        cls.newtask = con.execute("SELECT id FROM actions WHERE ref='NEW-RECORDS'").fetchone()[0]
        store.add_fact(con, cls.biz, "incorporated", "Example Club Inc", date="2019-05-01")      # a dated fact on a business, for the timeline
        for d in ("2024-03-01", "2025-06-15"):                               # dated facts, for the timeline
            store.add_fact(con, cls.person, "employment", "Riverton Water Board", date=d)
        from datastore import aiqueue, enrich                                 # one AI result waiting for review, with two verified changes
        ev = con.execute("SELECT ev_id FROM evidence ORDER BY ev_id LIMIT 1").fetchone()[0]
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('smoke1',?,'text/s.txt','text',?)", (ev, "Jordan Doe, Treasurer of the Riverton Water Board. Business: Example Club Inc (owner)."))
        folder = con.execute("SELECT folder FROM evidence WHERE ev_id=?", (ev,)).fetchone()[0]        # a recording, so the evidence page draws its player
        (cls.case / folder / "originals").mkdir(parents=True, exist_ok=True); (cls.case / folder / "originals" / "voice.m4a").write_bytes(b"\0" * 64)
        import wave
        with wave.open(str(cls.case / folder / "originals" / "meeting.wav"), "wb") as w:       # 100 seconds of silence and its transcript, for links to a moment
            w.setnchannels(1); w.setsampwidth(1); w.setframerate(8000); w.writeframes(b"\x80" * 800000)
        con.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-0990','A meeting','x','The vote is in EV-0990 at 0:01:12, taken at 3:00 p.m.')")
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes) VALUES ('6b0a1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d','EV-0990',?,'original','.wav',800044)", (f"{folder}/originals/meeting.wav",))
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('7b0a1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d','EV-0990','text/meeting.txt','text',?)", ("Machine transcript.\n\n[0:00:02] Good evening.\n[0:01:10] May we have a vote?\n[0:01:20] Motion carries.",))
        con.execute("INSERT INTO evidence(ev_id,title,folder,source_location) VALUES ('EV-0991','Only the words','y','https://www.youtube.com/watch?v=abcdefghijk')")
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('8b0a1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d','EV-0991','text/w.txt','text','[0:00:02] Good evening.\n[1:05:12] Motion carries.')")
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes) VALUES ('5b0a1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d',?,?,'original','.m4a',64)", (ev, f"{folder}/originals/voice.m4a"))
        cls.ev = ev
        cls.task = aiqueue.add_task(con, "Review the report", "Read it", source_evidence=ev, ref="DOC-" + ev)
        con.execute("UPDATE actions SET ai_state='working' WHERE id=?", (cls.task,))
        enrich.process(con, cls.task, [{"type": "fact", "entity": cls.person, "field": "title", "value": "Treasurer", "confidence": "medium", "evidence": ev, "quote": "Jordan Doe, Treasurer of the Riverton Water Board"},
                                       {"type": "finding", "entity": cls.person, "category": "conflict-of-interest", "issue": "Owns a business named in the report", "confidence": "medium", "evidence": ev, "quote": "Business: Example Club Inc (owner)"}])
        for i in range(3):                                                    # long titles, as real cases have, squeeze the narrow columns
            aiqueue.add_task(con, f"Review EV-000{i} for findings, facts and connections: " + "a long descriptive evidence title that goes on " * 4, "Read it", source_evidence="EV-0001", ref=f"DOC-LONG-{i}")
        aiqueue.submit(con, cls.task, "## What the evidence shows\nA treasurer who owns a business.")
        con.commit(); con.close()
        s = socket.socket(); s.bind(("127.0.0.1", 0)); cls.port = s.getsockname()[1]; s.close()
        cls.proc = subprocess.Popen([sys.executable, "-m", "ui.server", "--case", str(cls.case), "--host", "127.0.0.1", "--port", str(cls.port), "--no-scheduler"],
                                    cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**__import__("os").environ, "PRT_OFFLINE": "1"})
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close(); break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(10); shutil.rmtree(cls.tmp, ignore_errors=True)

    def visit(self, pages):
        out = subprocess.run([NODE, str(ROOT / "tests" / "ui_smoke.mjs"), f"http://127.0.0.1:{self.port}", CHROME, str(self.tmp / "chrome"), json.dumps(pages)],
                             capture_output=True, text=True, timeout=240)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        return {r["hash"]: r for r in json.loads(out.stdout.strip().splitlines()[-1])}

    def test_every_page_loads_without_script_errors(self):
        pages = [["#dashboard", ["#nav a"]], ["#triage", ["table"]], ["#search", ["input"]], ["#workflows", ["nav.tabs"]], ["#workflows/connectors", ["nav.tabs"]],
                 ["#workflows/browser", ["nav.tabs"]], ["#evidence", ["table"]], [f"#evidence/{self.ev}", ["h2", "audio.audioframe"]], ["#documents", ["h2"]], ["#documents/tables", ["h2"]],
                 ["#entities", ["table"]], [f"#entities/{self.person}", ["h2"]], [f"#entities/{self.biz}", ["h2"]], ["#findings", ["table"]], ["#timeline", ["h2"]],
                 ["#connections", ["h2"]], ["#boards", ["h2"]], ["#share", ["h2"]], ["#help", ["h2"]], ["#settings", ["nav.tabs"]], ["#settings/logs", ["nav.tabs"]],
                 ["#settings/users", ["nav.tabs"]], ["#entities/duplicates", ["h2"]]]
        got = self.visit(pages)
        for hash_, r in got.items():
            with self.subTest(page=hash_):
                self.assertEqual(r["errors"], []); self.assertEqual(r["missing"], []); self.assertTrue(r["heading"].strip(), "the page drew nothing")

    def q(self, sql, *p):
        con = store.connect(self.case / "datastore" / "case.db")
        try: return con.execute(sql, p).fetchall()
        finally: con.close()

    def test_the_ai_review_offers_one_accept_all_and_one_decision_that_can_close_the_task(self):
        click = """const b = [...document.querySelectorAll('button')].filter((x) => /^Accept all/.test(x.textContent));
                   const approve = [...document.querySelectorAll('button')].filter((x) => /^Approve all/.test(x.textContent)).length;
                   const four = ['Accept and close', 'Accept with comment…'].filter((t) => [...document.querySelectorAll('button')].some((x) => x.textContent === t)).length;
                   const last = b.length ? b[0].compareDocumentPosition(document.querySelector('.review-decision')) : -1;
                   const sel = document.querySelector('.review-decision select'); sel.value = 'close';
                   document.querySelector('.review-decision textarea').value = 'checked by smoke test';
                   [...document.querySelectorAll('.review-decision button')].find((x) => x.textContent === 'Accept').click();
                   await new Promise((r) => setTimeout(r, 1200));
                   return {acceptAll: b.length, approve, four, last};"""
        ref = self.q("SELECT ref FROM actions WHERE id=?", self.task)[0][0]
        det = self.visit([[f"#triage/{self.task}", [".notice a"]]])[f"#triage/{self.task}"]
        self.assertEqual((det["errors"], det["missing"]), ([], []))                     # the task's own page points to its AI result
        r = self.visit([[f"#triage/ref:{ref}", [".review-decision textarea", ".review-decision select"], click]])[f"#triage/ref:{ref}"]
        self.assertEqual(r["errors"], []); self.assertEqual(r["missing"], [])
        self.assertEqual((r["after"]["acceptAll"], r["after"]["approve"], r["after"]["four"]), (1, 0, 0))
        self.assertTrue(r["after"]["last"] & 2)                                       # Accept all comes after the decision (at the bottom of the block)
        self.assertEqual(self.q("SELECT status, review_state FROM actions WHERE id=?", self.task)[0], ("complete", "accepted"))
        self.assertTrue(self.q("SELECT 1 FROM comments WHERE target_id=? AND body='checked by smoke test'", self.task))

    def test_a_link_to_a_moment_opens_the_recording_and_its_transcript_there(self):
        js = """await new Promise((r) => setTimeout(r, 600)); const m = document.querySelector('.recording audio');
                const on = () => document.querySelector('.transcript li[aria-current] .words')?.textContent;
                const start = Math.round(m.currentTime), line = on(), cite = document.querySelector('.md a[href="#evidence/EV-0990@0:01:12"]')?.textContent;
                document.querySelector('.transcript li:last-child button').click(); await new Promise((r) => setTimeout(r, 300));
                return {start, line, cite, links: document.querySelectorAll('.md a').length, after: Math.floor(m.currentTime), next: on(), hash: location.hash};"""
        online = "return document.querySelector('.media p a')?.getAttribute('href') + ' ' + document.querySelector('.transcript li:last-child a').getAttribute('href');"
        r = self.visit([["#evidence/EV-0990@0:01:12", [".transcript li"], js], ["#evidence/EV-0991@1:05:12", [".transcript li"], online]])
        a = r["#evidence/EV-0990@0:01:12"]
        self.assertEqual((a["errors"], a["missing"]), ([], []))
        self.assertEqual((a["after"]["start"], a["after"]["line"], a["after"]["cite"], a["after"]["links"]), (69, "May we have a vote?", "EV-0990 at 0:01:12", 1))
        self.assertIn(a["after"]["after"], (77, 78)); self.assertEqual((a["after"]["next"], a["after"]["hash"]), ("Motion carries.", "#evidence/EV-0990@0:01:20"))
        there = "https://www.youtube.com/watch?v=abcdefghijk&t=3909s"
        self.assertEqual(r["#evidence/EV-0991@1:05:12"]["after"], f"{there} {there}")

    def test_times_in_text_become_links_only_when_they_are_a_moment(self):
        js = """const m = await import('/moments.js'); const f = (t) => m.cites(t).filter((x) => x.getAttribute).map((x) => x.getAttribute('href').slice(10));
                const files = [{id: 'a', path: 'v/one_X1.mp4', role: 'original'}, {id: 'b', path: 'v/two_X2.mp4', role: 'original'}, {id: 'c', path: 't/two_X2-transcript.txt', role: 'text', timed: true}];
                const p = m.pairs(files, (n) => n.endsWith('.mp4'));
                return [f('see EV-0001 at 1:05:12 to 1:05:30'), f('EV-0001, 1:05:12'), f('EV-0001 (1:05:12)'), f('EV-0001 at 3:00 p.m.'), f('EV-0001 at 13:45pm'), f('EV-0001, 3:00'), f('EV-0001 [X2] at 5:07; EV-0002'),
                        p.length, p[1].text.id, m.pick(p, 'X2').media.id, m.pick(p, 'c').media.id, m.pick(p, ''), m.pick(p, 'mp4')];"""
        r = self.visit([["#evidence", ["table"], js]])["#evidence"]["after"]
        self.assertEqual(r, [["EV-0001@1:05:12"]] * 2 + [["EV-0001", "EV-0001@1:05:12"]] + [["EV-0001"]] * 3 + [["EV-0001@5:07~X2", "EV-0002"], 2, "c", "b", "b", None, None])

    def test_refs_link_to_their_item_and_the_prefixes_are_explained(self):
        js = """const a = [...document.querySelectorAll('tbody td a')].find((x) => /^DOC-/.test(x.textContent));
                return {href: a && a.getAttribute('href'), title: a && a.title, legend: document.querySelector('.reflegend').textContent};"""
        r = self.visit([["#triage/all", [".reflegend"], js]])["#triage/all"]
        self.assertEqual(r["errors"], []); self.assertEqual(r["after"]["href"], f"#triage/{self.task}")
        self.assertIn("evidence item", r["after"]["title"]); self.assertIn("BIZ-", r["after"]["legend"])

    def test_a_link_to_one_finding_shows_just_that_one_and_old_claim_links_still_work(self):
        con = store.connect(self.case / "datastore" / "case.db")
        fid, = con.execute("SELECT id FROM findings ORDER BY rowid LIMIT 1").fetchone()
        n = con.execute("SELECT COUNT(*) FROM findings").fetchone()[0]; con.close()
        rows = "return document.querySelectorAll('tbody tr').length;"
        r = self.visit([[f"#findings/{fid}", [".notice a"], rows], ["#findings", ["table"], rows], ["#findings/claims/L-001", [".notice a"], rows]])
        self.assertEqual(r["#findings/claims/L-001"]["after"], 1)
        self.assertEqual(r[f"#findings/{fid}"]["after"], 1); self.assertGreater(n, 1)
        self.assertEqual(r[f"#findings/{fid}"]["errors"], [])

    def test_table_headings_stay_on_one_line(self):
        js = """const lines = (th) => { const w = document.createTreeWalker(th, NodeFilter.SHOW_TEXT); const tops = new Set(); let n;
                                     while ((n = w.nextNode())) { if (!n.textContent.trim()) continue; const r = document.createRange(); r.selectNodeContents(n);
                                       for (const x of r.getClientRects()) tops.add(Math.round(x.top)); } return tops.size; };
                return [...document.querySelectorAll('table thead th')].filter((th) => !/ /.test(th.textContent.trim()) && lines(th) > 1).map((th) => th.textContent.trim());"""
        r = self.visit([["#triage/all", ["table"], js], ["#evidence", ["table"], js], ["#findings", ["table"], js], ["#entities", ["table"], js]])
        for page, x in r.items():
            with self.subTest(page=page):
                self.assertEqual(x["after"], [], "one-word headings broken over lines")

    def test_the_full_screen_button_does_not_look_switched_off(self):
        js = "const b = document.getElementById('c-full'); const cs = getComputedStyle(b); return [cs.textDecorationLine, cs.opacity, b.disabled];"
        r = self.visit([["#connections", ["#c-full"], js]])["#connections"]
        self.assertEqual(r["errors"], []); self.assertEqual(r["after"], ["none", "1", False])

    def test_settings_has_one_logs_tab_with_raw_files_behind_a_switch(self):
        tabs = "return [...document.querySelectorAll('nav.tabs a')].map((a) => a.textContent);"
        r = self.visit([["#settings/logs", ["#raw-logs", "table"], tabs], ["#settings/logs/raw", ["pre.logbox"]], ["#settings/activity", ["#raw-logs"], "return location.hash;"]])
        self.assertEqual(r["#settings/logs"]["after"], ["Server and tokens", "Notifications", "Site address", "Users", "Themes", "Logs"])
        self.assertEqual([x["errors"] + x["missing"] for x in r.values()], [[], [], []])
        self.assertEqual(r["#settings/activity"]["after"], "#settings/logs")             # old links land on the Logs tab

    def test_notifications_and_site_address(self):
        from datastore import notify
        con = notify.connect(self.case)
        con.execute("INSERT OR IGNORE INTO meta VALUES ('started','1')")
        con.execute("INSERT INTO notices(at,kind,title,link) VALUES (?,'ai','T-1 is back from the AI pass','#triage')", (int(time.time()),)); con.commit(); con.close()
        r = self.visit([["#notifications", [".notices li.unread", ".bell .count:not([hidden])"], "[...document.querySelectorAll('button')].find((b) => b.textContent === 'Mark all as read').click(); await new Promise((r) => setTimeout(r, 600)); return [document.querySelectorAll('.notices li.unread').length, document.querySelector('.bell .count').hidden];"],
                        ["#settings/notifications", ["#nk-ai", "#n-group", "#q-on"]], ["#settings/address", ["#sa-names", "#sa-https"]]])
        self.assertEqual([x["errors"] + x["missing"] for x in r.values()], [[], [], []]); self.assertEqual(r["#notifications"]["after"], [0, True])

    def test_superseded_connectors_sit_under_alternatives_and_say_what_they_are_for(self):
        js = """const main = [...document.querySelectorAll('ul.list')].filter((u) => !u.closest('.alternatives')).map((u) => u.textContent).join(' ');
                const alt = (document.querySelector('.alternatives') || {}).textContent || '';
                return {main: main.includes('us-irs-eo-bmf'), alt: alt.includes('us-irs-eo-bmf'), charity: main.includes('us-charityapi'), purpose: document.querySelectorAll('.purpose').length};"""
        r = self.visit([["#workflows/connectors", [".alternatives"], js]])["#workflows/connectors"]
        self.assertEqual(r["errors"], []); self.assertEqual({k: r["after"][k] for k in ("main", "alt", "charity")}, {"main": False, "alt": True, "charity": True})
        self.assertGreaterEqual(r["after"]["purpose"], 3)

    def test_the_web_capture_is_explained_the_same_way_everywhere(self):
        js = "return document.querySelector('.capture-how').textContent;"
        r = self.visit([["#workflows", [".capture-how"], js], [f"#entities/{self.person}/lookups", [".capture-how"], js]])
        a, b = r["#workflows"]["after"], r[f"#entities/{self.person}/lookups"]["after"]
        self.assertIn("browser service", a); self.assertNotIn("Chrome or Chromium", a + b)
        self.assertEqual(a.split(" The same workflow")[0], b.split(" Tied to")[0])

    def test_the_timeline_offers_quick_picks_that_add_a_lane(self):
        js = """const b = document.querySelector('.quickpicks button'); const n = b ? b.textContent : ''; b && b.click();
                await new Promise((r) => setTimeout(r, 1200)); return {n, hash: location.hash};"""
        r = self.visit([["#timeline", [".quickpicks button"], js]])["#timeline"]
        self.assertEqual((r["errors"], r["missing"]), ([], [])); self.assertRegex(r["after"]["n"], r"\(\d+\)$"); self.assertRegex(r["after"]["hash"], r"^#timeline/[0-9a-f-]{36}$")

    def test_triage_rows_are_compact_one_waiting_badge_and_dates_under_the_title(self):
        js = """const heads = [...document.querySelectorAll('table thead th')].map((t) => t.textContent.trim().toLowerCase());
                const rows = [...document.querySelectorAll('tbody tr:not(.commentrow)')].filter((r) => r.cells.length > 1);
                const most = Math.max(...rows.map((r) => [...r.querySelectorAll('.badge')].filter((b) => !b.closest('.aiblock, .inlinecomments, details')).length));
                const st = document.querySelector('tbody tr td.col-status');
                return {heads, align: st ? getComputedStyle(st).textAlign : '', created: [...document.querySelectorAll('tbody tr')].filter((r) => /^\\d{4}-\\d{2}-\\d{2}$/.test((r.cells[1] || {}).textContent || '')).length, most, waiting: rows.filter((r) => r.querySelector('.badge.waiting')).length, rows: rows.length, when: document.querySelectorAll('.rowwhen').length};"""
        r = self.visit([["#triage/all", ["table"], js]])["#triage/all"]["after"]
        self.assertEqual(r["heads"], ["ref", "created", "kind", "title", "evidence", "status"])
        self.assertEqual(r["align"], "right"); self.assertGreater(r["created"], 0)
        self.assertLessEqual(r["most"], 2); self.assertEqual(r["waiting"], r["rows"]); self.assertGreater(r["when"], 0)

    def test_the_dashboard_leads_with_what_needs_you(self):
        js = "return [...document.querySelectorAll('.needs .tile')].map((t) => [t.querySelector('.label').textContent, t.querySelector('.stat').textContent, t.getAttribute('href')]);"
        r = self.visit([["#dashboard", [".needs .tile"], js]])["#dashboard"]
        self.assertEqual(r["errors"], [])
        got = {x[0]: (x[1], x[2]) for x in r["after"]}
        self.assertEqual(set(got), {"Triage queue", "AI results to review", "Failed runs", "New findings"})
        self.assertEqual(got["AI results to review"][1], "#triage/ai-review"); self.assertNotEqual(got["Triage queue"][0], "")

    def test_the_case_synopsis_is_written_on_the_dashboard(self):
        js = """document.getElementById('syn-edit').click(); const row = [...document.querySelectorAll('.synopsis .btnrow > button')].map((b) => { const r = b.getBoundingClientRect(); return [b.textContent, [r.width, r.height, r.top].map(Math.round).join()]; }); const t = document.getElementById('syn-text'), start = t.value;
                t.value = start.replace('# Summary\\n', '# Summary\\nA **sample** case.\\n'); [...document.querySelectorAll('.synopsis button')].find((b) => b.textContent === 'Save').click();
                await new Promise((r) => setTimeout(r, 900));
                return {row, start, bold: (document.querySelector('.synbody strong') || {}).textContent, heads: document.querySelectorAll('.synbody h1, .synbody h2, .synbody h3, .synbody h4').length, search: !!document.getElementById('d-q')};"""
        r = self.visit([["#dashboard", ["#syn-edit"], js]])["#dashboard"]
        self.assertEqual(r["errors"], []); a = r["after"]
        self.assertEqual([l for l in a["start"].splitlines() if l], ["# Summary", "# Primary Investigation Targets", "# Scope"])
        self.assertEqual([x[0] for x in a["row"]], ["Save", "Preview", "Cancel"]); self.assertEqual(len({x[1] for x in a["row"]}), 1, a["row"])      # same size, level
        self.assertEqual((a["bold"], a["heads"], a["search"]), ("sample", 3, False))

    def test_the_ai_instructions_are_read_edited_and_saved(self):
        js = """const wait = (ms) => new Promise((r) => setTimeout(r, ms)); document.getElementById('ai-edit').click(); const t = document.getElementById('ai-text'), start = t.value.slice(0, 19);
                t.value = 'Smoke: ' + t.value; [...document.querySelectorAll('button.go')].find((b) => b.textContent === 'Save').click(); await wait(900);
                return {start, shown: document.querySelector('.card pre.ocr') && [...document.querySelectorAll('pre.ocr')].some((p) => p.textContent.startsWith('Smoke: You are')), back: [...document.querySelectorAll('button.no')].some((b) => b.textContent === 'Use the standard text'),
                        tab: document.querySelector('[aria-current="page"][href="#workflows/aipass"]') !== null || document.body.innerHTML.includes('#workflows/aipass')};"""
        r = self.visit([["#workflows/aipass", ["#ai-edit", "#ai-test"], js]])["#workflows/aipass"]
        self.assertEqual(r["errors"], []); self.assertEqual(r["after"], {"start": "You are the AI pass", "shown": True, "back": True, "tab": True})

    def test_a_finding_is_added_with_an_entity_then_edited(self):
        js = """const wait = (ms) => new Promise((r) => setTimeout(r, ms)), btn = (root, t) => [...root.querySelectorAll('button')].find((b) => b.textContent === t);
                const p = document.querySelector('details.addpanel'); p.open = true; p.querySelector('.findingform textarea').value = 'A smoke finding.'; btn(p, 'Add finding').click(); await wait(700);
                const row = () => [...document.querySelectorAll('tbody tr')].find((r) => /smoke finding/.test(r.textContent) || r.querySelector('.findingform'));
                btn(row(), 'Add').click(); await wait(100); const q = row().querySelector('.entpick input'); q.value = 'Jordan'; q.dispatchEvent(new Event('input')); await wait(900);
                const hit = row().querySelector('.pickhits button'); const name = hit.firstChild.textContent; hit.click(); await wait(600);
                const about = row().textContent.includes(name);
                btn(row(), 'Edit').click(); await wait(100); const t = row().querySelector('.findingform textarea'), kept = t.value; t.value = 'A smoke finding, corrected.'; btn(row(), 'Save').click(); await wait(900);
                return {kept, about, after: row().querySelector('.cell-title').textContent.startsWith('A smoke finding, corrected.'), still: row().textContent.includes(name), icons: document.querySelectorAll('.addbtn > svg').length};"""
        r = self.visit([["#findings", ["details.addpanel > summary.addbtn svg"], js]])["#findings"]
        self.assertEqual(r["errors"], []); a = r["after"]
        self.assertEqual((a["kept"], a["about"], a["after"], a["still"]), ("A smoke finding.", True, True, True)); self.assertGreater(a["icons"], 1)

    def test_every_add_button_uses_the_shared_piece(self):
        import re
        for f in (ROOT / "ui" / "static").rglob("*.js"):
            for m in re.finditer(r'h\("(?:button|summary)", \{[^}]*\}, ["`](?:\+|[Aa]dd |New |Create )[^"`]*', f.read_text()):
                self.assertIn("first account", m.group(0), f"{f.name}: use addBtn or addPanel (docs/contracts/ui-conventions.md)")

    def test_find_in_page(self):
        js = r"""const f = await import('/find.js'), wait = (ms) => new Promise((r) => setTimeout(r, ms)), had = !!document.getElementById('findbtn');
                document.getElementById('page').innerHTML = '<p>The <b>Rivér</b>ton  board\u2019s vote.</p><table><tr><td>River</td><td>ton</td></tr></table><div id="tall"></div><details><summary>more</summary><p>RIVERTON again</p></details><p hidden>riverton</p>'; document.getElementById('tall').style.height = '3000px';
                f.startFind(true); dispatchEvent(new KeyboardEvent('keydown', { key: 'f', metaKey: true, cancelable: true }));
                const q = document.getElementById('find-q'), say = () => document.querySelector('.findbar [role=status]').textContent, type = async (t) => { q.value = t; q.dispatchEvent(new Event('input')); await wait(500); return say(); };
                const clear = document.querySelector('#page p').getBoundingClientRect().top >= document.querySelector('.findbar').getBoundingClientRect().bottom, focused = document.activeElement === q, one = await type("riverton board's"), two = await type('riverton'), y0 = scrollY;
                q.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); await wait(200);
                const after = say(), open = document.querySelector('#page details').open, moved = scrollY > y0 + 1000, hl = [CSS.highlights.get('find').size, CSS.highlights.get('find-now').size];
                document.getElementById('page').append(Object.assign(document.createElement('p'), { textContent: 'riverton three' })); await wait(600); const live = say(), none = await type('zebra');
                q.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
                return { had, clear, focused, one, two, after, open, moved, hl, live, none, closed: !document.querySelector('.findbar') && !CSS.highlights.has('find') };"""
        r = self.visit([["#help", ["h2"], js]])["#help"]; self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], {"had": True, "clear": True, "focused": True, "one": "1 of 1", "two": "1 of 2", "after": "2 of 2", "open": True, "moved": True, "hl": [2, 1], "live": "2 of 3", "none": "No matches", "closed": True})

    def test_find_in_page_takes_a_pattern(self):
        js = r"""const wait = (ms) => new Promise((r) => setTimeout(r, ms)); localStorage.removeItem('prt-find-pattern');
                document.getElementById('page').innerHTML = '<ol><li><button>0:02:32</button><span>Second at 3:15.</span></li><li><button>1:44:14</button><span>Caf\u00e9 vote</span></li></ol>'; document.querySelectorAll('#page li').forEach((x) => { x.style.display = 'grid'; });
                const own = new KeyboardEvent('keydown', { key: 'f', ctrlKey: true, cancelable: true }); dispatchEvent(own);
                const left = !own.defaultPrevented && !document.querySelector('.findbar'); document.getElementById('findbtn').click();
                const q = document.getElementById('find-q'), rx = document.querySelector('.findbar .rx'), say = () => document.querySelector('.findbar [role=status]').textContent, type = async (t) => { q.value = t; q.dispatchEvent(new Event('input')); await wait(400); return say(); };
                const words = await type('[0-9]\\:[0-9][0-9]'); rx.click(); const pressed = rx.getAttribute('aria-pressed'), times = say(), out = {};
                for (const [k, p] of Object.entries({ start: '^1:', caps: 'CAF\u00c9', notspace: '^\\S+$', across: '32\\s*Second', empty: 'x*', bad: '[0-9' })) out[k] = await type(p);
                await type('3:1'); const hit = [...CSS.highlights.get('find')][0].toString(); document.querySelector('.findbar [aria-label="Close find"]').click(); document.getElementById('findbtn').click();
                return { left, words, pressed, times, ...out, hit, kept: document.querySelector('.findbar .rx').getAttribute('aria-pressed') };"""
        r = self.visit([["#help", ["h2"], js]])["#help"]; self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], {"left": True, "words": "No matches", "pressed": "true", "times": "1 of 3", "start": "1 of 1", "caps": "1 of 1", "notspace": "1 of 2", "across": "No matches", "empty": "No matches",
                                      "bad": "Not a complete pattern", "hit": "3:1", "kept": "true"})

    def test_the_header_is_even_and_dialogs_ask_in_colour(self):
        import re
        js = r"""const box = (e) => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return [Math.round(r.height), Math.round(r.top), c.fontWeight, e.getAttribute('aria-current') ? '' : c.color].join('|'); };
                const items = [...document.querySelectorAll('#nav a, .hicon')].filter((e) => e.offsetWidth), wide = document.documentElement.scrollWidth <= innerWidth;
                const { ask } = await import('/ask.js'), wait = (ms) => new Promise((r) => setTimeout(r, ms)), b = (c) => document.querySelector('dialog.ask button.' + c);
                const p1 = ask('Delete it?', { ok: 'Delete', tone: 'no' }), safe = document.activeElement === b('stop'); b('stop').click(); const r1 = await p1;
                const p2 = ask('Name it', { ok: 'Save', input: { label: 'Name' } }); document.getElementById('ask-in').value = 'x'; b('go').click(); const r2 = await p2;
                const p3 = ask('Sure?'); document.querySelector('dialog.ask').dispatchEvent(new Event('cancel', { cancelable: true })); const r3 = await p3;
                return { kinds: [...new Set(items.filter((e) => !e.getAttribute('aria-current')).map(box))].length, current: new Set(items.map((e) => box(e).split('|').slice(0, 3).join())).size, wide, safe, r1, r2, r3, left: document.querySelectorAll('dialog').length };"""
        r = self.visit([["#findings", ["#nav a", "#navutil a", "#acctbtn"], js]])["#findings"]; self.assertEqual(r["errors"], [])
        self.assertEqual(r["after"], {"kinds": 1, "current": 1, "wide": True, "safe": True, "r1": False, "r2": "x", "r3": False, "left": 0})
        for f in (ROOT / "ui" / "static").rglob("*.js"):
            code = re.sub(r"(?m)^\s*//.*$", "", f.read_text())
            self.assertIsNone(re.search(r"(?<![\w.])(confirm|prompt|alert)\(", code), f"{f.name}: use ask() (docs/contracts/ui-conventions.md)")

    def test_the_menu_is_five_sections_with_tabs(self):
        js = """return {menu: [...document.querySelectorAll('#nav a, #navutil a')].map((a) => a.textContent.trim() + '=' + a.getAttribute('href')),
                        tabs: [...document.querySelectorAll('#sectionbar nav.tabs a')].map((a) => a.textContent + (a.getAttribute('aria-current') === 'page' ? '*' : '')),
                        crumb: (document.querySelector('#sectionbar .crumbs') || {}).textContent || '', search: !!document.getElementById('hs-q')};"""
        r = self.visit([["#dashboard", ["#nav a"], js], ["#documents/tables", ["#sectionbar nav.tabs"], js], [f"#entities/{self.person}", ["#sectionbar .crumbs"], js], ["#people", ["#sectionbar nav.tabs"], "return location.hash;"]])
        self.assertEqual([x["errors"] for x in r.values()], [[]] * 4)
        self.assertEqual(r["#dashboard"]["after"]["menu"], ["Home=#dashboard", "Triage=#triage", "Records=#entities", "Analysis=#findings", "Collect=#workflows", "Release=#share", "Help=#help", "Settings=#settings"])
        self.assertTrue(r["#dashboard"]["after"]["search"]); self.assertEqual(r["#dashboard"]["after"]["tabs"], [])          # one tab: no tab bar
        self.assertEqual(r["#documents/tables"]["after"]["tabs"], ["Entities", "Evidence", "Documents*", "Duplicates"])
        self.assertEqual(r[f"#entities/{self.person}"]["after"]["crumb"], "Records › Entities ›")
        self.assertEqual(r["#people"]["after"], "#entities")                                                                        # an old address still lands

    def test_a_record_page_is_split_into_tabs(self):
        js = """return {tabs: [...document.querySelectorAll('main nav.tabs a')].map((a) => a.textContent.replace(/ \\(\\d+\\)$/, '')),
                        facts: !!document.querySelector('.fieldblock table'), capture: !!document.querySelector('.capture-how'),
                        edit: [...document.querySelectorAll('h2, h3')].some((x) => /^Edit/.test(x.textContent))};"""
        p, b = self.person, self.biz
        r = self.visit([[f"#entities/{p}", ["main nav.tabs"], js], [f"#entities/{p}/connections", ["main nav.tabs"], js], [f"#entities/{b}/lookups", ["main nav.tabs"], js], [f"#entities/{p}/edit", ["main nav.tabs"], js]])
        self.assertEqual([x["errors"] for x in r.values()], [[]] * 4)
        self.assertEqual(r[f"#entities/{p}"]["after"]["tabs"], ["Facts", "Connections and findings", "Lookups", "Edit"])
        self.assertEqual((r[f"#entities/{p}"]["after"]["facts"], r[f"#entities/{p}"]["after"]["capture"]), (True, False))      # Facts first; lookups wait in their tab
        self.assertTrue(r[f"#entities/{b}/lookups"]["after"]["capture"]); self.assertFalse(r[f"#entities/{b}/lookups"]["after"]["facts"])
        self.assertFalse(r[f"#entities/{p}/connections"]["after"]["capture"])

    def test_triage_shows_unassigned_work_and_separates_the_queue_from_mine(self):
        js = """const tiles = Object.fromEntries([...document.querySelectorAll('.tiles .tile')].map((t) => [t.querySelector('.l').textContent, +t.querySelector('.n').textContent]));
                const asg = document.getElementById('f-asg').value, rows = document.querySelectorAll('tbody tr:not(.commentrow)').length;
                const queued = [...document.querySelectorAll('.badge.waiting')].filter((b) => b.textContent === 'In the triage queue').length;
                [...document.querySelectorAll('.tiles .tile')].find((t) => t.querySelector('.l').textContent === 'triage queue').click();
                await new Promise((r) => setTimeout(r, 1000));
                return {tiles, asg, rows, queued, queueRows: document.querySelectorAll('tbody tr:not(.commentrow)').length};"""
        r = self.visit([["#triage", [".tiles"], js]])["#triage"]
        self.assertEqual(r["errors"], []); a = r["after"]
        n_unassigned = self.q("SELECT COUNT(*) FROM actions WHERE COALESCE(assignee,'')='' AND status!='complete'")[0][0]
        self.assertEqual(a["asg"], ""); self.assertGreater(n_unassigned, 0); self.assertGreater(a["rows"], 0)   # the default view: anyone, unassigned included
        self.assertIn("triage queue", a["tiles"]); self.assertIn("mine to do", a["tiles"])
        self.assertEqual(a["tiles"]["mine to do"], 0)                                     # nothing is assigned in the sample (no sign-in)
        self.assertGreater(a["tiles"]["triage queue"], 0); self.assertEqual(a["queueRows"], a["tiles"]["triage queue"])
        self.assertGreater(a["queued"], 0)
        self.assertEqual(a["tiles"]["AI results to review"], self.q("SELECT COUNT(*) FROM actions WHERE review_state='needed'")[0][0])

    def test_a_task_marked_complete_leaves_the_list_and_can_be_undone(self):
        js = """const rows = () => [...document.querySelectorAll('tbody tr:not(.commentrow):not(.rowgone)')];
                const n0 = rows().length, tr = rows()[n0 - 1], ref = tr.querySelector('a.refl').textContent, id = tr.querySelector('a.refl').getAttribute('href');
                const sel = tr.querySelector('select[aria-label^="Status of"]'); sel.value = 'complete'; sel.dispatchEvent(new Event('change'));
                await new Promise((r) => setTimeout(r, 1200));
                const blipped = document.querySelector('tbody').classList.contains('blip') && document.querySelector('.tiles').classList.contains('blip');
                const gone = !rows().some((x) => x.querySelector('a.refl').getAttribute('href') === id), note = (document.querySelector('tr.rowgone') || {}).textContent || '', n1 = rows().length;
                [...document.querySelectorAll('tr.rowgone button')].find((b) => b.textContent === 'Undo').click();
                await new Promise((r) => setTimeout(r, 1200));
                return {ref, n0, n1, gone, note, blipped, back: rows().some((x) => x.querySelector('a.refl').getAttribute('href') === id), id};"""
        r = self.visit([["#triage", ["table"], js]])["#triage"]
        self.assertEqual(r["errors"], []); a = r["after"]
        self.assertTrue(a["gone"]); self.assertEqual(a["n1"], a["n0"] - 1)
        self.assertTrue(a["blipped"])                                                     # the list and tiles fade briefly to show they refreshed
        self.assertIn(a["ref"] + " marked complete", a["note"]); self.assertIn("Undo", a["note"])
        self.assertTrue(a["back"])                                                        # Undo put the old status back
        self.assertNotEqual(self.q("SELECT status FROM actions WHERE id=?", a["id"].split("/")[-1])[0][0], "complete")

    def test_the_completion_effect_is_chosen_in_settings_and_used_in_triage(self):
        pick = """const sel = document.getElementById('fx-remove'); const opts = [...sel.options].map((o) => o.value);
                  const dur = document.getElementById('fx-crt-ms'), row = dur.closest('.fxdur');
                  sel.value = 'fade'; sel.dispatchEvent(new Event('change')); const hiddenForFade = row.hidden;
                  sel.value = 'crt'; sel.dispatchEvent(new Event('change')); await new Promise((r) => setTimeout(r, 450));
                  const def = {value: dur.value, out: document.getElementById('fx-crt-out').textContent, shown: !row.hidden};
                  dur.value = '800'; dur.dispatchEvent(new Event('input'));
                  return {opts, saved: localStorage.getItem('prt-remove-effect'), previewed: !!document.querySelector('.fxcard.leave-crt'), hiddenForFade, def,
                          ms: localStorage.getItem('prt-crt-ms'), out: document.getElementById('fx-crt-out').textContent};"""
        use = """const rows = () => [...document.querySelectorAll('tbody tr:not(.commentrow):not(.rowgone)')];
                 const tr = rows()[rows().length - 1], id = tr.querySelector('a.refl').getAttribute('href'), was = tr.querySelector('select[aria-label^="Status of"]').value;
                 const sel = tr.querySelector('select[aria-label^="Status of"]'); sel.value = 'complete'; sel.dispatchEvent(new Event('change'));
                 const until = async (f, ms = 5000) => { for (const t0 = Date.now(); !f() && Date.now() - t0 < ms;) await new Promise((r) => setTimeout(r, 25)); return f(); };   // slow machines: wait for it, not a fixed time
                 const crt = await until(() => tr.classList.contains('leave-crt')), anim = getComputedStyle(tr).animationDuration;
                 const gone = await until(() => !tr.isConnected);
                 [...document.querySelectorAll('tr.rowgone button')].find((b) => b.textContent === 'Undo').click(); await until(() => !document.querySelector('tr.rowgone'), 3000); await new Promise((r) => setTimeout(r, 1000));
                 localStorage.removeItem('prt-remove-effect'); localStorage.removeItem('prt-crt-ms');
                 return {crt, anim, gone, id};"""
        r = self.visit([["#settings", ["#fx-remove"], pick], ["#triage", ["table"], use]])
        self.assertEqual(r["#settings"]["errors"], []); self.assertEqual(r["#triage"]["errors"], [])
        a = r["#settings"]["after"]
        self.assertEqual(a["opts"], ["fade", "crt", "slide", "none"]); self.assertEqual(a["saved"], "crt"); self.assertTrue(a["previewed"])
        self.assertTrue(a["hiddenForFade"])                                               # the duration slider is only for the old-TV effect
        self.assertEqual(a["def"], {"value": "448", "out": "0.45 s (default)", "shown": True})   # default: 20% shorter than the old 560 ms
        self.assertEqual((a["ms"], a["out"]), ("800", "0.80 s"))
        b = r["#triage"]["after"]
        self.assertTrue(b["crt"]); self.assertEqual(b["anim"], "0.8s"); self.assertTrue(b["gone"])
        self.assertNotEqual(self.q("SELECT status FROM actions WHERE id=?", b["id"].split("/")[-1])[0][0], "complete")

    def test_the_timeline_takes_businesses_too(self):
        js = """const ty = document.getElementById('t-type'); const types = [...ty.options].map((o) => o.value);
                ty.value = 'Business'; const q = document.getElementById('t-q'); q.value = 'Example Club'; q.dispatchEvent(new Event('input'));
                await new Promise((r) => setTimeout(r, 900));
                const b = document.querySelector('.pickresults button'); const offered = b ? b.textContent : ''; b && b.click();
                await new Promise((r) => setTimeout(r, 1500));
                return {types, offered, chip: (document.querySelector('.chips .chip') || {}).textContent || '', lane: (document.querySelector('svg.tl .lanetype') || {}).textContent || '',
                        marks: document.querySelectorAll('svg.tl .pt').length, groups: [...document.querySelectorAll('.quickpicks .quickgroup .typetag')].map((t) => t.textContent)};"""
        r = self.visit([["#timeline", ["#t-type"], js]])["#timeline"]
        self.assertEqual(r["errors"], []); a = r["after"]
        self.assertEqual(a["types"], ["", "Person", "Business", "Address", "Social"])
        self.assertTrue(a["offered"].startswith("Business Example Club Inc")); self.assertIn("Business", a["chip"])
        self.assertEqual(a["lane"], "Business"); self.assertGreater(a["marks"], 0)
        self.assertIn("Businesses", a["groups"]); self.assertIn("People", a["groups"])

    def test_evidence_can_be_sent_to_triage_for_the_ai_pass(self):
        ev = self.q("SELECT ev_id FROM evidence WHERE 'DOC-' || ev_id NOT IN (SELECT ref FROM actions) ORDER BY ev_id DESC LIMIT 1")[0][0]
        send = """const b = document.getElementById('tri-send'); const before = b.textContent;
                  document.getElementById('tri-note').value = 'Look for the vote'; b.click();
                  for (let i = 0; i < 40 && !/Sent/.test(document.querySelector('.triageblock [role=status]').textContent); i++) await new Promise((r) => setTimeout(r, 50));
                  return {before, after: b.textContent, disabled: b.disabled, status: document.querySelector('.triageblock [role=status]').textContent,
                          link: document.querySelector('.triageblock a').getAttribute('href')};"""
        cell = f"""const row = [...document.querySelectorAll('tbody tr')].find((t) => t.textContent.includes('{ev}'));
                  return {{cell: row ? row.querySelector('.triagecell').textContent : null}};"""
        r = self.visit([[f"#evidence/{ev}", ["#tri-send"], send], ["#evidence", ["td.triagecell"], cell]])
        self.assertEqual(r[f"#evidence/{ev}"]["errors"], []); self.assertEqual(r["#evidence"]["errors"], [])
        a = r[f"#evidence/{ev}"]["after"]
        self.assertEqual(a["before"], "Send to triage"); self.assertIn("Sent", a["status"]); self.assertTrue(a["disabled"]); self.assertEqual(a["after"], "Add note")
        self.assertEqual(a["link"], f"#triage/ref:DOC-{ev}")
        self.assertIn("Queued for the AI pass", r["#evidence"]["after"]["cell"])
        self.assertEqual(self.q("SELECT c.body FROM comments c JOIN actions a ON a.id=c.target_id WHERE a.ref=?", "DOC-" + ev), [("Look for the vote",)])

    def test_card_width_is_set_in_settings_and_kept_on_every_page(self):
        pick = """const sel = document.getElementById('fx-width'); const opts = [...sel.options].map((o) => o.value);
                  const before = document.querySelector('main').getBoundingClientRect().width;
                  sel.value = '95'; sel.dispatchEvent(new Event('change')); await new Promise((r) => setTimeout(r, 100));
                  return {opts, def: [...sel.options].find((o) => o.defaultSelected).value, before, after: document.querySelector('main').getBoundingClientRect().width};"""
        later = """const w = document.querySelector('main').getBoundingClientRect().width; localStorage.removeItem('prt-card-width'); return {w};"""
        r = self.visit([["#settings", ["#fx-width"], pick], ["#triage", ["table"], later]])
        self.assertEqual(r["#settings"]["errors"], []); self.assertEqual(r["#triage"]["errors"], [])
        a = r["#settings"]["after"]
        self.assertEqual(a["opts"], ["75", "80", "85", "90", "95"]); self.assertEqual(a["def"], "90")
        self.assertEqual(round(a["before"]), 1260); self.assertEqual(round(a["after"]), 1330)     # 90% then 95% of the 1400px test window
        self.assertEqual(round(r["#triage"]["after"]["w"]), 1330)                                # kept after a reload, on another page

    def test_an_irs_row_naming_a_business_is_placed_by_a_person(self):
        js = """const sel = document.querySelector('.cand-open select'); const opts = [...sel.options].map((o) => o.value);
                sel.value = 'unrelated'; sel.dispatchEvent(new Event('change'));
                [...document.querySelectorAll('.cand-open button')].find((b) => b.textContent === 'Save').click();
                await new Promise((r) => setTimeout(r, 1500));
                return {opts, done: !!document.querySelector('.cand-done')};"""
        r = self.visit([[f"#triage/{self.biztask}", [".exempt-cands"]], [f"#entities/{self.biz}/lookups", [".cand-open select"], js]])
        self.assertEqual([x["errors"] + x["missing"] for x in r.values()], [[], []])
        a = r[f"#entities/{self.biz}/lookups"]["after"]
        self.assertEqual(a["opts"], ["", "same", "new", "existing", "unrelated"]); self.assertTrue(a["done"])
        self.assertEqual(self.q("SELECT status FROM business_candidates WHERE entity_id=?", self.biz)[0][0], "unrelated")
        self.assertEqual(self.q("SELECT status FROM actions WHERE id=?", self.biztask)[0][0], "complete")

    def test_new_records_are_kept_or_removed_from_one_list(self):
        js = """const rows = [...document.querySelectorAll('.new-records tbody tr')];
                const names = rows.map((r) => r.querySelector('a').textContent);
                const btn = (t) => [...document.querySelectorAll('.new-records button')].find((b) => b.textContent === t).getBoundingClientRect();
                const kb = [...document.querySelectorAll('.new-records button')].find((b) => b.textContent === 'Keep selected'), rb = [...document.querySelectorAll('.new-records button')].find((b) => b.textContent === 'Remove selected');
                const same = Math.abs(kb.offsetWidth - rb.offsetWidth) + Math.abs(kb.offsetHeight - rb.offsetHeight);
                const tint = [getComputedStyle(kb).borderTopColor, getComputedStyle(rb).borderTopColor, getComputedStyle(document.documentElement).getPropertyValue('--ok').trim(), getComputedStyle(document.documentElement).getPropertyValue('--err').trim()];
                const level = Math.abs(btn('Keep selected').top + btn('Keep selected').height / 2 - (btn('Select all').top + btn('Select all').height / 2));
                rows.find((r) => r.textContent.includes('Look-Alike')).querySelector('input').checked = true;
                [...document.querySelectorAll('.new-records button')].find((b) => b.textContent === 'Remove selected').click();
                await new Promise((r) => setTimeout(r, 1500));
                return {names, level, same, tint, left: document.querySelectorAll('.new-records tbody tr').length};"""
        r = self.visit([[f"#triage/{self.newtask}", [".new-records table"], js]])[f"#triage/{self.newtask}"]
        self.assertEqual(r["errors"] + r["missing"], [])
        self.assertEqual(sorted(r["after"]["names"]), ["Example Look-Alike Society", "Example Neighbourhood Fund"]); self.assertEqual(r["after"]["left"], 1)
        self.assertLess(r["after"]["level"], 2); self.assertLess(r["after"]["same"], 2)                       # Keep and Remove are the same size
        kb, rb, ok, err = r["after"]["tint"]; self.assertNotEqual(kb, rb); self.assertTrue(ok and err)              # green and red from the theme                                                   # the primary button sits in the same row as the others
        self.assertEqual(self.q("SELECT COUNT(*) FROM entities WHERE id=?", self.held[0])[0][0], 0)
        self.assertEqual(self.q("SELECT status FROM new_records WHERE entity_id=?", self.held[1])[0][0], "proposed")

    def test_pasted_rich_text_becomes_markdown_and_triage_comment_boxes_fill_the_column(self):
        js = r"""const { htmlToMarkdown, richPaste } = await import('/htmlmd.js');
                 const cases = {
                   web: '<p>A <b>bold</b> and <i>italic</i> word, <a href="https://example.org/a">a link</a> and <code>x_y</code>.</p><ul><li>one<ul><li>two</li></ul></li><li>three</li></ul>',
                   gdocs: '<meta charset="utf-8"><b style="font-weight:normal;" id="docs-internal-guid-1"><p><span style="font-weight:700;">Heavy</span><span> plain </span><span style="font-style:italic;">slanted</span></p></b>',
                   table: '<h2>Pay</h2><table><tr><th>Year</th><th>Amount</th></tr><tr><td>2025</td><td>$500</td></tr></table><blockquote>quoted</blockquote>',
                   unsafe: '<p>ok</p><script>window.__x=1</script><a href="javascript:alert(1)">bad</a><img src=x onerror="window.__y=1"><img src="https://example.org/p.png" alt="pic">' };
                 const out = Object.fromEntries(Object.entries(cases).map(([k, v]) => [k, htmlToMarkdown(v)]));
                 const ta = richPaste(document.createElement('textarea')); document.body.append(ta); ta.value = 'Before: '; ta.selectionStart = ta.selectionEnd = 8;
                 const dt = new DataTransfer(); dt.setData('text/html', '<strong>pasted</strong>'); dt.setData('text/plain', 'pasted');
                 ta.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); out.pasted = ta.value; ta.remove();
                 await new Promise((r) => setTimeout(r, 2500));
                 const box = document.querySelector('.inlinecomments textarea.commentbox'), col = box && box.closest('td, .inlinecomments');
                 if (box) box.closest('.inlinecomments').style.width = '1100px';           // a wide column, as on a wide screen: the box must use all of it
                 out.width = box ? [box, box.closest('.inlinecomments')].map((e) => Math.round(e.getBoundingClientRect().width)) : null;
                 out.ran = !!(window.__x || window.__y);
                 return out;"""
        r = self.visit([["#triage", ["table"], js]])["#triage"]
        self.assertEqual(r["errors"], [])
        o = r["after"]
        self.assertEqual(o["web"], "A **bold** and *italic* word, [a link](https://example.org/a) and `x_y`.\n\n- one\n  - two\n- three")
        self.assertEqual(o["gdocs"], "**Heavy** plain *slanted*")
        self.assertEqual(o["table"], "## Pay\n\n| Year | Amount |\n| --- | --- |\n| 2025 | $500 |\n\n> quoted")
        self.assertEqual(o["unsafe"], "ok\n\nbad"); self.assertFalse(o["ran"])
        self.assertEqual(o["pasted"], "Before: **pasted**")
        self.assertIsNotNone(o["width"], "no comment box under a task on the triage page")
        if o["width"]:                                                            # the comment box under a task fills its column (no 70-character cap)
            self.assertGreaterEqual(o["width"][0], o["width"][1] - 2)

    def test_a_comment_box_grows_when_its_drag_bar_is_pulled_down(self):
        js = r"""localStorage.removeItem('prt-commentbox-h');
                 for (let i = 0; i < 25 && !document.querySelector('.inlinecomments .growgrip'); i++) await new Promise((r) => setTimeout(r, 200));
                 const grip = document.querySelector('.inlinecomments .growgrip'); if (!grip) return null;
                 const ta = grip.previousElementSibling, h0 = ta.getBoundingClientRect().height, r = grip.getBoundingClientRect();
                 const at = (type, y) => grip.dispatchEvent(new PointerEvent(type, { pointerId: 1, bubbles: true, clientX: r.x + 5, clientY: y, isPrimary: true, pointerType: 'mouse', buttons: 1 }));
                 at('pointerdown', r.y + 4); at('pointermove', r.y + 154); at('pointerup', r.y + 154);
                 const h1 = ta.getBoundingClientRect().height, kept = +localStorage.getItem('prt-commentbox-h');
                 grip.dispatchEvent(new MouseEvent('dblclick', { bubbles: true })); const h2 = ta.getBoundingClientRect().height;
                 const note = document.querySelector('.review-decision textarea'), wrap = note && note.closest('.review-decision');
                 if (wrap) wrap.style.width = '1100px';
                 return { h0, h1, h2, kept, noteGrip: !!(note && note.nextElementSibling?.classList.contains('growgrip')),
                          note: note ? [note.getBoundingClientRect().width, wrap.getBoundingClientRect().width] : null };"""
        r = self.visit([["#triage", ["table"], js]])["#triage"]
        self.assertEqual(r["errors"], [])
        o = r["after"]
        self.assertIsNotNone(o, "no drag bar under a comment box on the triage page")
        self.assertAlmostEqual(o["h1"] - o["h0"], 150, delta=3)
        self.assertAlmostEqual(o["kept"], o["h1"], delta=1)                      # remembered for the next box
        self.assertAlmostEqual(o["h2"], o["h0"], delta=3)                        # double-click resets
        self.assertIsNotNone(o["note"], "no AI review note on the triage page")  # the note on an AI review: its own drag bar, full width
        self.assertTrue(o["noteGrip"]); self.assertGreaterEqual(o["note"][0], o["note"][1] - 2)

    def test_comments_and_ai_changes_on_triage_can_be_read_aloud(self):
        other = self.q("SELECT id FROM actions WHERE ref='DOC-LONG-0'")[0][0]     # not the reviewed task: a comment there would send it back to the AI pass
        add = f"""await fetch('/api/comments', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json' }}, body: JSON.stringify({{ target_type: 'action', target_id: '{other}', body: 'A note to hear', author: 'tester' }}) }}); return 1;"""
        check = r"""document.querySelectorAll('.inlinecomments').forEach((e) => e.scrollIntoView());               // comments under each task load when scrolled into view
                    for (let i = 0; i < 25 && !document.querySelector('.comments li .speakbtn'); i++) { document.querySelectorAll('.inlinecomments').forEach((e) => e.scrollIntoView()); await new Promise((r) => setTimeout(r, 200)); }
                    const lis = [...document.querySelectorAll('.aichanges li')];
                    return { stray: [...document.querySelectorAll('.aichanges')].some((x) => /\[object /.test(x.textContent)),
                             readAll: [...document.querySelectorAll('.aichanges > .speakbtn')].map((b) => b.dataset.label),
                             comments: document.querySelectorAll('.comments li .speakbtn').length, changes: lis.length, changeSpeakers: lis.filter((li) => li.querySelector(':scope > .speakbtn')).length,
                             labels: [...document.querySelectorAll('.speakbtn')].map((b) => b.dataset.label) };"""
        r = self.visit([[f"#triage/{other}", ["h2"], add], ["#triage", ["table"], check]])
        self.assertEqual(r["#triage"]["errors"], [])
        o = r["#triage"]["after"]
        self.assertGreaterEqual(o["comments"], 1)
        self.assertGreaterEqual(o["changes"], 1); self.assertEqual(o["changeSpeakers"], o["changes"])
        self.assertIn("Read this comment aloud", o["labels"]); self.assertIn("Read this change aloud", o["labels"])
        self.assertFalse(o["stray"], "an element was printed as text"); self.assertIn("Read every waiting change aloud", o["readAll"])

    def test_each_ai_change_says_what_to_whom_and_on_what_evidence(self):
        js = r"""for (let i = 0; i < 25 && !document.querySelector('.aichanges .chgwhat'); i++) await new Promise((r) => setTimeout(r, 200));
                 const lis = [...document.querySelectorAll('.aichanges li')];
                 return lis.map((li) => ({ what: li.querySelector('.chgwhat')?.textContent || '', bold: [...li.querySelectorAll('.chgwhat strong')].map((b) => b.textContent),
                   value: li.querySelector('.chgvalue')?.textContent || '', evidence: li.querySelector('.chgevidence')?.textContent || '', conf: !!li.querySelector('strong + .conf, .chg-conf, [class*=conf]') }));"""
        r = self.visit([["#triage", ["table"], js]])["#triage"]
        self.assertEqual(r["errors"], [])
        rows = r["after"]
        fact = next(x for x in rows if x["what"].startswith("Add "))
        self.assertEqual(len(fact["bold"]), 2); self.assertEqual(fact["bold"][0], "Title")             # the field and the record, in bold
        self.assertEqual(fact["value"], "Treasurer")
        self.assertTrue(fact["evidence"].startswith("Evidence EV-") and "Treasurer of the Riverton Water Board" in fact["evidence"])
        finding = next(x for x in rows if x["what"].startswith("Finding"))
        self.assertEqual(finding["bold"][0], "Finding"); self.assertIn("Owns a business", finding["value"])

    def test_a_broken_page_is_caught(self):                                   # the test itself works: a thrown error is reported
        r = self.visit([["#dashboard", ["#no-such-thing"], "setTimeout(() => { throw new Error('boom'); }, 0); return 1;"]])["#dashboard"]
        self.assertEqual(r["missing"], ["#no-such-thing"]); self.assertTrue(any("boom" in e for e in r["errors"]))

if __name__ == "__main__":
    unittest.main()
