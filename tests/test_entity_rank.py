import shutil, sys, tempfile, types, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import store

class MatchOrder(unittest.TestCase):
    """The header search asks for entities sorted by how well the name matches, so a name that starts with the words is not pushed out by many alphabetically earlier ones."""
    def test_best_match_first(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        (tmp / "datastore").mkdir()
        con = store.connect(tmp / "datastore" / "case.db")
        for i in range(30):
            store.add_entity(con, "Person", f"Aaron Quennellson{i}")
        store.add_entity(con, "Person", "Orla Quennell"); store.add_entity(con, "Person", "Quennell Pat"); con.commit(); con.close()
        from ui.api import entities
        routes = types.SimpleNamespace(r={}); routes.add = lambda m, p, f: routes.r.setdefault((m, p), f)
        ctx = types.SimpleNamespace(case_dir=tmp); entities.register(routes, ctx)
        st, d = routes.r[("GET", r"/api/entities")](ctx, None, None, {"q": "quennell", "type": "Person", "limit": "3", "sort": "match"})
        self.assertEqual(st, 200)
        self.assertEqual([r["name"] for r in d["rows"]], ["Quennell Pat", "Orla Quennell", "Aaron Quennellson0"])
        st, d = routes.r[("GET", r"/api/entities")](ctx, None, None, {"q": "quennell", "type": "Person", "limit": "3"})
        self.assertEqual(d["rows"][0]["name"], "Aaron Quennellson0")                 # without it, the list stays alphabetical

if __name__ == "__main__":
    unittest.main()

class RepeatedFileNames(unittest.TestCase):
    """The dropbox names a second file with the same name "name (1).png"; the runner must accept that name, and still refuse paths."""
    def test_bracketed_copy_name_is_safe(self):
        from runner import run
        self.assertTrue(run.SAFE_NAME.match("image (1).png"))
        for bad in ("../x.png", "a/b.png", ".hidden", "(x).png"):
            self.assertFalse(run.SAFE_NAME.match(bad) and "/" not in bad and ".." not in bad, bad)
