import shutil, sys, tempfile, unittest, hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
from test_pipeline import tiny_pdf

class Preview(unittest.TestCase):
    def test_only_real_pdfs_lose_the_sandbox_and_other_files_keep_it(self):
        from ui.api import files
        import types
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "investigation" / "evidence").mkdir(parents=True)
        (tmp / "investigation" / "evidence" / "ok.pdf").write_bytes(tiny_pdf("x"))
        (tmp / "investigation" / "evidence" / "fake.pdf").write_bytes(b"<html><script>alert(1)</script>")
        routes = []
        class R:
            def add(self, m, pat, fn): routes.append((pat, fn))
        ctx = types.SimpleNamespace(case_dir=tmp)
        files.register(R(), ctx)
        raw = next(fn for pat, fn in routes if pat.endswith("/raw"))
        s, ok = raw(ctx, None, None, {"path": "investigation/evidence/ok.pdf", "preview": "1"})
        self.assertNotIn("Content-Security-Policy", ok.headers)
        s, ok2 = raw(ctx, None, None, {"path": "investigation/evidence/ok.pdf"})
        self.assertIn("sandbox", ok2.headers["Content-Security-Policy"])
        s, bad = raw(ctx, None, None, {"path": "investigation/evidence/fake.pdf", "preview": "1"})
        self.assertIn("sandbox", bad.headers["Content-Security-Policy"])

if __name__ == "__main__":
    unittest.main()
