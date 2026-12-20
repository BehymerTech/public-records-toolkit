import json, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import accountchrome, browsersvc, capture, ingest, socialcap, store

class Fake:
    """Stands in for docker: records commands; a crawl writes a .wacz holding the page text it is told to."""
    def __init__(self, text): self.calls, self.text, self.running = [], text, False
    def __call__(self, args, timeout=60, stream=None):
        self.calls.append(args)
        a = " ".join(args)
        if args[:2] == ["docker", "info"]: return 0, "29.1"
        if args[:3] == ["docker", "image", "inspect"]: return 0, "[]"
        if args[:2] == ["docker", "inspect"]: return (0, "true|2026-01-01T00:00:00Z") if self.running else (1, "")
        if args[:3] == ["docker", "run", "-d"]: self.running = True; return 0, "abc"
        if args[:2] == ["docker", "stop"]: self.running = False; return 0, ""
        if args[:2] == ["docker", "logs"]: return 0, ""
        if args[:2] == ["docker", "run"]:                                        # a crawl: ... -v HOME/profiles:/data/profiles -v HOME/crawls:/data image crawl name url out
            home = Path(args[args.index("-v") + 1].split(":")[0]).parent; c = args.index("crawl"); url, out = args[c + 2], args[c + 3]
            d = home / "crawls" / "collections" / out; d.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(d / f"{out}.wacz", "w") as z:
                z.writestr("datapackage.json", "{}"); z.writestr("pages/pages.jsonl", json.dumps({"format": "json-pages-1.0"}) + "\n" + json.dumps({"url": url, "title": "t", "text": self.text}) + "\n")
            if stream: stream(json.dumps({"logLevel": "info", "context": "general", "message": "Crawling done"}))
            return 0, ""
        return 1, "unexpected " + a

class Browser(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case); ingest.build(self.case, self.case / "datastore" / "case.db")
        browsersvc.set_settings(self.case, home=str(self.tmp / "bt"))
        self.real = browsersvc.run_cmd; self.addCleanup(setattr, browsersvc, "run_cmd", self.real)
        self.real_which = browsersvc.shutil.which; browsersvc.shutil.which = lambda n: "/usr/bin/docker"; self.addCleanup(setattr, browsersvc.shutil, "which", self.real_which)

    def test_a_login_named_for_the_site_in_other_words_is_used(self):
        d = browsersvc.profile_dir(self.case); d.mkdir(parents=True, exist_ok=True)
        (d / "x-twitter.tar.gz").write_bytes(b"x"); (d / "facebook_work.tar.gz").write_bytes(b"x")
        self.assertEqual(browsersvc.profile_for(self.case, "https://x.com/someone"), "x-twitter")
        self.assertEqual(browsersvc.profile_for(self.case, "https://www.facebook.com/someone"), "facebook_work")
        self.assertEqual(browsersvc.profile_for(self.case, "https://www.instagram.com/someone"), "")
        (d / "facebook.tar.gz").write_bytes(b"x")
        self.assertEqual(browsersvc.profile_for(self.case, "https://www.facebook.com/someone"), "facebook")      # the exact name first

    def test_settings_validate_and_the_sign_in_is_published_where_local_only_says(self):
        self.assertTrue(browsersvc.settings(self.case)["local_only"])
        with self.assertRaises(ValueError): browsersvc.set_settings(self.case, port=99999)
        with self.assertRaises(ValueError): browsersvc.set_settings(self.case, image="bad image; rm")
        f = Fake(""); browsersvc.run_cmd = f
        browsersvc.login_start(self.case, "Facebook", "https://www.facebook.com/")
        run = next(c for c in f.calls if c[:3] == ["docker", "run", "-d"]); self.assertIn("127.0.0.1:9223:9223", run); self.assertEqual(run[-3:], ["profile", "facebook", "https://www.facebook.com/"])
        with self.assertRaises(ValueError): browsersvc.login_start(self.case, "x", "https://www.facebook.com/")             # one sign-in at a time
        browsersvc.login_stop(self.case); browsersvc.set_settings(self.case, local_only=False)
        browsersvc.login_start(self.case, "facebook", "https://www.facebook.com/")
        self.assertIn("0.0.0.0:9223:9223", [c for c in f.calls if c[:3] == ["docker", "run", "-d"]][-1])
        with self.assertRaises(ValueError): browsersvc.login_start(self.case, "x", "http://localhost/")                       # private addresses are refused

    def test_a_login_wall_in_the_capture_is_a_failed_test_and_the_log_records_everything(self):
        (Path(browsersvc.settings(self.case)["home"]) / "profiles").mkdir(parents=True, exist_ok=True)
        (Path(browsersvc.settings(self.case)["home"]) / "profiles" / "facebook.tar.gz").write_bytes(b"x")
        f = Fake("Log In Email or phone Password Forgot password? Create new account " * 3); browsersvc.run_cmd = f
        self.assertEqual(browsersvc.test_login(self.case, "facebook", "https://www.facebook.com/x")["works"], False)
        f.text = "Quarter group page. " * 40
        self.assertTrue(browsersvc.test_login(self.case, "facebook", "https://www.facebook.com/x")["works"])
        self.assertEqual(browsersvc.profiles(self.case)[0]["works"], True)
        self.assertIn("login facebook: test passed", browsersvc.read_log(self.case)); self.assertIn("crawl: info general: Crawling done", browsersvc.read_log(self.case))

    def test_a_refused_capture_is_taken_by_the_browser_service_when_a_login_is_saved(self):
        con = store.connect(self.case / "datastore" / "case.db"); acc = store.named(con, "Social", "@RiverClub (Facebook)"); con.commit(); con.close()
        url = "https://www.facebook.com/RiverClub"
        r0 = capture.run(self.case, url, entity_id=acc)                                                              # no saved login: handed to the AI pass only
        self.assertEqual(r0["status"], "rejected"); self.assertIn("CAP-", r0["task"])
        (Path(browsersvc.settings(self.case)["home"]) / "profiles").mkdir(parents=True, exist_ok=True)
        (Path(browsersvc.settings(self.case)["home"]) / "profiles" / "facebook.tar.gz").write_bytes(b"x")
        browsersvc.run_cmd = Fake("Riverton Club. 12 followers. Thanks to my sister Roe Casey. " * 5)
        r = capture.run(self.case, url, entity_id=acc)
        self.assertEqual(r["status"], "filed"); self.assertTrue(r["ev_id"]); self.assertEqual(r["task"], r0["task"])     # the open task is the one closed
        con = store.connect(self.case / "datastore" / "case.db")
        self.assertEqual(socialcap.last_capture(con, url)["ev_id"], r["ev_id"])
        row = con.execute("SELECT source_evidence, status, ai_state FROM actions WHERE ref=?", (r0["task"],)).fetchone()
        self.assertEqual(row, (r["ev_id"], "complete", "done"))                                                      # the CAP task only asked for the capture: it closes
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref LIKE 'CAP-%'").fetchone()[0], 1)
        doc = con.execute("SELECT id, ai_state FROM actions WHERE ref=?", ("DOC-" + r["ev_id"],)).fetchone()         # one review, and it reads the page as a social capture
        self.assertEqual(doc[1], "queued")
        from datastore import aiqueue
        row = con.execute("SELECT id, ref, kind, title, status, status_text, next_step, source_evidence, subject_entity_id FROM actions WHERE id=?", (doc[0],)).fetchone()
        self.assertEqual(aiqueue.context(con, row)["social_capture"]["platform"], "Facebook")
        r2 = capture.run(self.case, url, entity_id=acc)                                                              # the same page again: still one review per capture, no new CAP
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref LIKE 'CAP-%'").fetchone()[0], 1)

if __name__ == "__main__":
    unittest.main()


class AccountChrome(unittest.TestCase):
    """The signed-in account's own panels (notifications, friend requests) never reach the filed capture's text."""
    def test_x_navigation_and_suggestions_are_the_accounts_and_go(self):
        page = "\n".join(["To view keyboard shortcuts, press question mark", "Home", "Explore", "Notifications", "15", "Follower requests", "Profile", "More", "Post",
                          "Pell Vantry", "@pellv", "Orla Quennell", "113 posts", "Orla Quennell", "@orlaq", "Riverton, OH", "Joined January 2017", "19", "Following",
                          "Orla Quennell", "@orlaq", "·", "Jan 16, 2021", "Northwind Tutoring is open", "Who to follow", "Someone Else", "@someone", "Follow", "Show more",
                          "Trending now", "Sports · Trending", "Show more", "Terms", "·", "Privacy", "© 2026 X Corp."])
        self.assertEqual(accountchrome.platform_of("https://x.com/orlaq"), "x"); self.assertEqual(accountchrome.platform_of("https://twitter.com/orlaq"), "x")
        self.assertEqual(accountchrome.platform_of("https://www.netflix.com/"), "")
        out, n = accountchrome.scrub_text(page, "x")
        self.assertNotIn("Pell Vantry", out); self.assertNotIn("@pellv", out); self.assertNotIn("Follower requests", out)
        self.assertNotIn("Someone Else", out); self.assertNotIn("Sports · Trending", out); self.assertNotIn("X Corp", out)
        for kept in ("Orla Quennell", "@orlaq", "Jan 16, 2021", "Northwind Tutoring is open", "Joined January 2017"):
            self.assertIn(kept, out)

    PAGE = "\n".join(["Number of unread notifications", "1", "Notifications", "All", "Unread", "New", "See all", "Unread", "Pat Friend",
                      "reacted to your comment: \"Making sense\".", "2m", "\u00b7", "1 Reaction", "Unread", "Sam Pal", ",", "Lee Kin", "and", "2 other people",
                      "reacted to your post: \"Call me...\"", "38m", "Ann Other", "also replied to", "Bo Third", "'s comment on", "Cy Fourth", "'s post.", "2h",
                      "New friend requests", "Unread", "Dee Requester", "sent you a friend request.", "7h", "2 mutual friends", "Confirm", "Delete",
                      "Target Person", "6.1K", "followers", "\u2022", "754", "following", "Message", "Add friend", "Digital creator", "Works at Example Co"])

    def test_the_panels_go_and_the_page_stays(self):
        from datastore import accountchrome
        text, n = accountchrome.scrub_text(self.PAGE, "facebook")
        for name in ("Pat Friend", "Sam Pal", "Lee Kin", "Ann Other", "Bo Third", "Cy Fourth", "Dee Requester"):
            self.assertNotIn(name, text)
        self.assertTrue(text.startswith("Target Person\n6.1K\nfollowers"))
        self.assertIn("Works at Example Co", text)
        self.assertEqual(accountchrome.leaks(text), [])
        self.assertEqual(accountchrome.scrub_text(self.PAGE, "")[1], 0)          # other sites: unchanged
        self.assertEqual(accountchrome.leaks(self.PAGE)[:1], ["mutual friends"])
        # a page whose follower count is a whole number keeps its name and count
        page = self.PAGE.replace("Target Person\n6.1K", "Club Page\n383")
        text, _ = accountchrome.scrub_text(page, "facebook")
        self.assertTrue(text.startswith("Club Page\n383\nfollowers"), text[:60])
        self.assertNotIn("Dee Requester", text)
        ig = "\n".join(["somebody", "1,443", "posts", "934", "followers", "This profile is private", "Follow to see their photos and videos.",
                        "pal.one", "Pat Pal", "Follow", "kin_two", "Kim Kin", "Follow", "solo3", "Follow", "Meta", "About"])
        text, n = accountchrome.scrub_text(ig, "instagram")
        self.assertEqual(n, 8); self.assertNotIn("Pat Pal", text); self.assertNotIn("solo3", text)
        self.assertIn("934\nfollowers", text); self.assertIn("Meta", text)

    LI_PAGE = "\n".join(["0 notifications", "Skip to search", "Home", "Network", "Jobs", "Messaging", "Notifications", "Me", "Ada Quennell",
        "Owner at Dunmorrow Signs", "Dunmorrow Signs · Riverton College", "Riverton, Ohio, United States", "500+", "connections", "Bram",
        "is a mutual connection", "Connect", "Experience", "Owner", "Dunmorrow Signs", "Jan 2019 - Present", "Sign Painter", "Twinley Works",
        "Ad Options", "Why am I seeing this ad?", "Hide or report this ad", "Submit", "More profiles for you", "Ines Varga", "· 3rd",
        "Office Manager at Dunmorrow Signs", "People you may know", "From Ada's school", "Cato Ashdown", "Student at Riverton College", "Connect",
        "Explore Premium profiles", "Orla Wren", "Follow", "About", "Accessibility", "Careers", "LinkedIn Corporation © 2026", "Select language",
        "English (English)", "正體中文 (Chinese (Traditional))", "Status is online", "Messaging",
        "You are on the messaging overlay. Press enter to open the list of conversations.", "Compose message", "Pat",
        ", explore relevant opportunities with", "Riverton Health", "Promoted", "Wren", "& 4 other connections also follow Riverton Bank"])

    def test_facebook_drops_the_accounts_messenger_list_and_scrambled_text(self):
        page = "\n".join(["URL: https://www.facebook.com/quennell.dunmorrow", "Title: (3) Facebook", "", "3 Unread Chats", "3", "Groups",
            "Chat history is missing", "Enter your PIN to restore chat history.", "Forgot PIN?", "Active now", "Ada Twinley", "You:", "·", "58m",
            "Bram Varga", "Unread message:", "Waiting for this message. This might take a while.", "·", "2h", "Ines Ashdown", "Gracias.", "·", "1d",
            "Group chat: Riverton Updates", "https://www.instagram.com/reel/abc/", "Cato Orla", "You sent an attachment.", "·", "3d", "See all in Messenger",
            "Quennell Dunmorrow", "4.7K", "followers", "•", "161", "following", "Work", "Riverton Schools", "Chief of Athletics", "Friends", "Wren Pat",
            "15 mutual friends", "Posts", *(["Facebook"] * 6), *list("S\u034fn\u034fo\u034ft\u034fs"), "Shared with Public", "Our foundation event is coming."])
        out, n = accountchrome.scrub_text(page, "facebook")
        for gone in ("Ada Twinley", "Bram Varga", "Ines Ashdown", "Cato Orla", "Riverton Updates", "Unread Chats", "See all in Messenger", "restore chat history"):
            self.assertNotIn(gone, out)
        for kept in ("Quennell Dunmorrow", "4.7K", "Chief of Athletics", "Wren Pat", "Shared with Public", "Our foundation event is coming."):
            self.assertIn(kept, out)
        self.assertNotIn("Facebook\nFacebook", out); self.assertNotIn("\u034f", out)
        self.assertEqual(accountchrome.leaks(out), ["mutual friends"])                 # the profile's friend list shows counts in common: named, not removed
        self.assertIn("see all in messenger", accountchrome.leaks(page))

    def test_linkedin_keeps_the_profile_and_drops_the_signed_in_accounts_panels(self):
        out, n = accountchrome.scrub_text(self.LI_PAGE, accountchrome.platform_of("https://www.linkedin.com/in/ada-quennell/"))
        for kept in ["Ada Quennell", "Riverton, Ohio, United States", "500+", "Experience", "Twinley Works", "Jan 2019 - Present",
                     "More profiles for you", "Ines Varga", "Office Manager at Dunmorrow Signs"]:
            self.assertIn(kept, out)
        for gone in ["Bram", "mutual connection", "Cato Ashdown", "People you may know", "Orla Wren", "messaging overlay", "Pat\n",
                     "explore relevant opportunities", "other connections also follow", "Why am I seeing this ad", "Select language"]:
            self.assertNotIn(gone, out)
        self.assertEqual(accountchrome.leaks(out), []); self.assertGreater(n, 20)
        self.assertIn("is a mutual connection", accountchrome.leaks(self.LI_PAGE))

    def test_a_linkedin_profile_capture_also_takes_its_full_list_pages(self):
        pages = browsersvc.companion_pages("https://www.linkedin.com/in/ada-quennell?utm_source=share_via")
        self.assertEqual(pages[0], "https://www.linkedin.com/in/ada-quennell/details/experience/")
        self.assertIn("https://www.linkedin.com/in/ada-quennell/details/education/", pages)
        self.assertEqual(browsersvc.companion_pages("https://www.linkedin.com/in/ada-quennell/details/experience/"), [])
        self.assertEqual(browsersvc.companion_pages("https://www.facebook.com/ada.quennell"), [])

    def test_the_page_load_limit_is_a_setting_of_its_own(self):
        case = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, case)
        self.assertEqual(browsersvc.settings(case)["page_load"], 60)
        self.assertEqual(browsersvc.set_settings(case, page_load="45")["page_load"], 45)
        with self.assertRaises(ValueError):
            browsersvc.set_settings(case, page_load=0)
        env, extra = browsersvc.crawl_options(45, 900, 1500)
        self.assertEqual(env, ["-e", "BT_BEHAVIOR_TIMEOUT=900", "-e", "BT_TIMEOUT=45"])
        self.assertEqual(extra[extra.index("--timeLimit") + 1], "1500")

    def test_the_crawlers_page_counts_are_read_from_its_log(self):
        line = json.dumps({"logLevel": "info", "context": "crawlStatus", "message": "Crawl statistics", "details": {"crawled": 2, "total": 5, "pending": 1}})
        self.assertEqual(browsersvc.crawl_status(line), (2, 5))
        self.assertIsNone(browsersvc.crawl_status(json.dumps({"context": "general", "message": "x"})))
        self.assertIsNone(browsersvc.crawl_status("not json"))

    def test_a_crawl_blocks_chat_scrubs_the_wacz_and_keeps_its_hashes_right(self):
        import hashlib
        case = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, case)
        browsersvc.set_settings(case, home=str(case / "bt"))
        (case / "bt" / "profiles").mkdir(parents=True); (case / "bt" / "profiles" / "facebook.tar.gz").write_bytes(b"x")
        real, real_which = browsersvc.run_cmd, browsersvc.shutil.which
        self.addCleanup(setattr, browsersvc, "run_cmd", real); self.addCleanup(setattr, browsersvc.shutil, "which", real_which)
        browsersvc.shutil.which = lambda n: "/usr/bin/docker"
        f = Fake(self.PAGE); browsersvc.run_cmd = f
        wacz = browsersvc.crawl(case, "facebook", "https://www.facebook.com/target")
        run = next(a for a in f.calls if a[:2] == ["docker", "run"])
        self.assertEqual(run[-2:], ["--config", "/data/prt-block-rules.yaml"])
        # the crawler's --timeout (BT_TIMEOUT) is ONE page's load time: it gets the short page-load limit, and the whole capture is --timeLimit
        self.assertIn("BT_TIMEOUT=60", run); self.assertNotIn("BT_TIMEOUT=1500", run)
        self.assertEqual(run[run.index("--timeLimit") + 1], "1500")
        self.assertEqual(run[run.index("--waitUntil") + 1], "load")       # not networkidle: a signed-in site never goes quiet
        self.assertIn("edge-chat", (case / "bt" / "crawls" / "prt-block-rules.yaml").read_text())
        text = browsersvc.wacz_text(wacz)
        self.assertNotIn("Pat Friend", text); self.assertIn("Target Person", text)
        with zipfile.ZipFile(wacz) as z:
            dp = json.loads(z.read("datapackage.json"))
            self.assertIn("prtScrubbed", dp)
        # a .wacz handed to ingest from elsewhere is scrubbed on a copy; the original file is untouched
        src = case / "outside.wacz"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("datapackage.json", json.dumps({"resources": [{"path": "pages/pages.jsonl", "bytes": 1, "hash": "sha256:x"}]}))
            z.writestr("datapackage-digest.json", json.dumps({"path": "datapackage.json", "hash": "sha256:y", "signedData": {}}))
            z.writestr("pages/pages.jsonl", json.dumps({"format": "json-pages-1.0"}) + "\n" + json.dumps({"url": "https://www.facebook.com/t", "text": self.PAGE}) + "\n")
        before = hashlib.sha256(src.read_bytes()).hexdigest()
        rep = browsersvc.scrub_wacz(shutil.copy2(src, case / "copy.wacz"), "https://www.facebook.com/t")
        self.assertGreater(rep["removed"], 20); self.assertEqual(rep["leaks"], [])
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), before)
        with zipfile.ZipFile(case / "copy.wacz") as z:
            pages = z.read("pages/pages.jsonl"); dp = json.loads(z.read("datapackage.json")); dg = json.loads(z.read("datapackage-digest.json"))
            self.assertEqual(dp["resources"][0]["hash"], "sha256:" + hashlib.sha256(pages).hexdigest())
            self.assertEqual(dg["hash"], "sha256:" + hashlib.sha256(z.read("datapackage.json")).hexdigest()); self.assertNotIn("signedData", dg)

