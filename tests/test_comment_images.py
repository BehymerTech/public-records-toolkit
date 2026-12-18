import shutil, sys, tempfile, types, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import commentimg, store

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

class CommentImages(unittest.TestCase):
    """An image comment keeps the file in the case, its OCR text as alt text, and is found by search."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "datastore").mkdir()
        self.con = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(self.con.close)
        self.eid = store.add_entity(self.con, "Person", "Pat Example"); self.con.commit()

    def test_image_is_stored_read_and_searchable(self):
        cid, status = commentimg.add(self.con, self.tmp, "entity", self.eid, PNG, "tip screenshot", "ana", read=lambda p: "Orla Quennell only had a\n\n\n\nhigh school diploma  ")
        self.assertEqual(status, commentimg.READ)
        row = self.con.execute("SELECT body, image_alt, image_path FROM comments WHERE id=?", (cid,)).fetchone()
        self.assertEqual(row[0], "tip screenshot"); self.assertEqual(row[1], "Orla Quennell only had a\n\nhigh school diploma")
        self.assertTrue(row[2].startswith("comments/images/") and (self.tmp / row[2]).is_file())
        hits = commentimg.search(self.con, ["quennell", "DIPLOMA"])
        self.assertEqual([(h["id"], h["in_image"], h["image"]) for h in hits], [(cid, True, True)])
        self.assertEqual(commentimg.search(self.con, ["quennell", "nowhere"]), [])
        self.assertTrue(commentimg.set_text(self.con, cid, "corrected text"))
        self.assertEqual(self.con.execute("SELECT image_ocr FROM comments WHERE id=?", (cid,)).fetchone()[0], commentimg.EDITED)

    def test_refuses_non_images_and_keeps_shared_files(self):
        with self.assertRaises(ValueError):
            commentimg.add(self.con, self.tmp, "entity", self.eid, b"<svg onload=alert(1)>", read=lambda p: "")
        a, s = commentimg.add(self.con, self.tmp, "entity", self.eid, PNG, read=lambda p: None)
        b, _ = commentimg.add(self.con, self.tmp, "entity", self.eid, PNG, read=lambda p: "")
        self.assertEqual(s, commentimg.NO_TOOL)
        rel = self.con.execute("SELECT image_path FROM comments WHERE id=?", (a,)).fetchone()[0]
        self.con.execute("DELETE FROM comments WHERE id=?", (a,)); commentimg.forget(self.con, self.tmp, rel)
        self.assertTrue((self.tmp / rel).is_file())                 # still used by the second comment
        self.con.execute("DELETE FROM comments WHERE id=?", (b,)); commentimg.forget(self.con, self.tmp, rel)
        self.assertFalse((self.tmp / rel).exists())

    def test_api_upload_view_and_search(self):
        from ui.api import comments, search
        routes = types.SimpleNamespace(r={}); routes.add = lambda m, p, f: routes.r.setdefault((m, p), f)
        ctx = types.SimpleNamespace(case_dir=self.tmp)
        comments.register(routes, ctx); search.register(routes, ctx)
        orig = commentimg.ocr; commentimg.ocr = lambda p: "Message from Orla Quennell"
        try:
            st, out = routes.r[("POST", r"/api/comments/image")](ctx, None, {"raw": PNG}, {"type": "entity", "id": self.eid, "caption": ""})
        finally:
            commentimg.ocr = orig
        self.assertEqual(st, 200, out)
        st, rows = routes.r[("GET", r"/api/comments")](ctx, None, None, {"type": "entity", "id": self.eid})
        self.assertEqual((rows[0]["image"], rows[0]["image_alt"]), (1, "Message from Orla Quennell"))
        st, bad = routes.r[("POST", r"/api/comments/image")](ctx, None, {"raw": b"not an image"}, {"type": "entity", "id": self.eid})
        self.assertEqual(st, 400)
        st, found = routes.r[("GET", r"/api/search")](ctx, None, None, {"q": "quennell"})
        self.assertEqual([c["id"] for c in found["comments"]], [out["id"]])
        import re
        m = re.match(r"/api/comments/([0-9a-f-]{36})/image", f"/api/comments/{out['id']}/image")
        st, raw = routes.r[("GET", r"/api/comments/([0-9a-f-]{36})/image")](ctx, m, None, None)
        self.assertEqual(st, 200)

if __name__ == "__main__":
    unittest.main()
