import json, shlex, shutil, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
import ai_sweep
from datastore import aiprompt
from ui.api import aipass

GOOD = {"results": [{"id": aiprompt.TEST_ID, "result_md": "The board appointed Orla Quennell.", "proposals": [{"type": "fact", "quote": "The board appointed Orla Quennell as treasurer"}]}]}

class AiPrompt(unittest.TestCase):
    def setUp(self):
        self.case = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.case)

    def model(self, reply):
        """A stand-in for a model: a command that swallows the prompt and prints `reply`."""
        f = self.case / "model.py"; f.write_text(f"import sys; sys.stdin.read(); print({reply!r})")
        return f"{shlex.quote(sys.executable)} {shlex.quote(str(f))}"

    def test_the_instructions_can_be_edited_and_put_back_and_the_reply_format_stays(self):
        std = aiprompt.build(self.case, [], ["title"])
        self.assertEqual(std, ai_sweep.PROMPT.format(case=self.case, tool=aiprompt.TOOL, fields="title", synopsis="", tasks="[]"))
        text = "Work slowly in {case}. Keep {odd} braces and {{pairs}} as they are. " * 3
        a = aiprompt.save(self.case, text, 0, "ann"); p = aiprompt.build(self.case, [], ["title"])
        self.assertTrue(a["custom"]); self.assertIn(f"Work slowly in {self.case}. Keep {{odd}} braces and {{{{pairs}}}}", p); self.assertNotIn("You are the AI pass on one", p)
        for must in ("ENRICHMENTS.", "Reply with ONLY this JSON", "RULES.", "case_query.py"): self.assertIn(must, p)
        with self.assertRaises(aiprompt.Conflict): aiprompt.save(self.case, text + "late", 0)
        for bad in ("short", "x" * (aiprompt.MAX + 1)):
            with self.assertRaises(ValueError): aiprompt.save(self.case, bad, 1)
        with mock.patch.object(aiprompt, "INSTRUCTIONS", "New standard text."): self.assertTrue(aiprompt.current(self.case)["standard_changed"])
        self.assertFalse(aiprompt.current(self.case)["standard_changed"])
        b = aiprompt.save(self.case, None, 1, "bob")
        self.assertFalse(b["custom"]); self.assertEqual(aiprompt.build(self.case, [], ["title"]), std); self.assertEqual([v["by"] for v in b["history"]], ["bob", "ann"])

    def test_the_command_comes_from_the_environment_then_the_file_then_the_standard(self):
        with mock.patch.dict("os.environ"):
            aiprompt.os.environ.pop("PRT_AI_COMMAND", None)
            self.assertTrue(aiprompt.command(self.case)[0].startswith("claude -p"))
            (self.case / "config").mkdir(exist_ok=True); (self.case / "config" / "ai.yaml").write_text("command: my-model --api-key abc123secret\n")
            self.assertEqual(aiprompt.command(self.case), ("my-model --api-key abc123secret", "config/ai.yaml"))
            aiprompt.os.environ["PRT_AI_COMMAND"] = "other"; self.assertEqual(aiprompt.command(self.case)[0], "other")
        self.assertEqual(aiprompt.shown_command("my-model --api-key abc123secret -v"), "my-model --api-key [hidden] -v")

    def test_a_model_is_tested_the_way_the_pass_reads_it(self):
        good = aiprompt.test(self.case, cmd=self.model("```json\n" + json.dumps(GOOD) + "\n```"))
        self.assertTrue(good["ok"]); self.assertTrue(all(s["ok"] for s in good["steps"])); self.assertEqual(len(good["steps"]), 5)
        loose = json.loads(json.dumps(GOOD)); loose["results"][0]["proposals"][0]["quote"] = "The board has appointed Orla Quennell"
        r = aiprompt.test(self.case, cmd=self.model(json.dumps(loose))); self.assertTrue(r["ok"]); self.assertFalse(r["steps"][-1]["ok"])          # a note, not a failure
        for reply, n in (("Sure! Here is what I found.", 2), ('{"results": [{"id": "x", "result_md": "Orla Quennell"}]}', 3), ('{"results": "none"}', 3), (json.dumps({"results": [{"id": aiprompt.TEST_ID, "result_md": ""}]}), 4)):
            r = aiprompt.test(self.case, cmd=self.model(reply)); self.assertFalse(r["ok"]); self.assertFalse(r["steps"][n - 1]["ok"], reply); self.assertTrue(all(s["ok"] for s in r["steps"][:n - 1]))
        r = aiprompt.test(self.case, cmd="no-such-model-here"); self.assertEqual((r["ok"], len(r["steps"])), (False, 1))
        self.assertEqual(sorted(p.name for p in self.case.iterdir()), ["model.py"])                 # nothing is written to the case

    def test_the_api_is_for_administrators_and_runs_one_test_at_a_time(self):
        routes = {}
        aipass.register(SimpleNamespace(add=lambda meth, pat, fn: routes.__setitem__((meth, pat), fn)), None)
        ctx = SimpleNamespace(case_dir=self.case); call = lambda m, p, b=None: routes[(m, p)](ctx, None, b)
        self.assertEqual(call("PUT", "/api/aipass", {"text": "y" * 200, "version": 0})[0], 200); self.assertEqual(call("PUT", "/api/aipass", {"text": "z" * 200, "version": 0})[0], 409)
        self.assertEqual(call("PUT", "/api/aipass", {"text": ["z"], "version": 1})[0], 400); self.assertIn("y" * 200, call("GET", "/api/aipass/full")[1]["prompt"])
        with mock.patch.object(aipass.users, "count", return_value=2), mock.patch.object(aipass.who, "user", return_value={"role": "editor", "name": "ed"}):
            self.assertEqual((call("PUT", "/api/aipass", {})[0], call("POST", "/api/aipass/test", {})[0], call("GET", "/api/aipass")[1]["command"]), (403, 403, ""))
        with mock.patch.dict("os.environ", {"PRT_AI_COMMAND": self.model(json.dumps(GOOD))}):
            self.assertEqual(call("POST", "/api/aipass/test", {"text": "no"})[0], 400)
            self.assertEqual(call("POST", "/api/aipass/test", {})[0], 202)
            for _ in range(100):
                t = call("GET", "/api/aipass/test")[1]
                if not t.get("running"): break
                time.sleep(0.05)
        self.assertTrue(t["ok"])
