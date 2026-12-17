import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import caserules, store

class CaseRules(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:")
        self.a = store.add_entity(self.con, "Person", "Orla Quennell")
        self.b = store.add_entity(self.con, "Person", "Bram Dunmorrow")
        self.link = store.new_id()
        self.con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status) VALUES (?,?,?,?,?)", (self.link, self.a, self.b, "associated", "rumored"))

    def test_rules_validate_and_check(self):
        with self.assertRaises(ValueError):
            caserules.add(self.con, "rumor", "entity", "nope")
        with self.assertRaises(ValueError):
            caserules.add(self.con, "withhold_term", "term", "ab")                       # too short to withhold safely
        lr = caserules.add(self.con, "ask_first", "link", self.link, "rumored tie", "founder decision")
        caserules.add(self.con, "rumor", "link", self.link, "rumor")
        caserules.add(self.con, "withhold_term", "term", "Quennell")
        self.assertEqual([r["kind"] for r in caserules.for_target(self.con, "entity", self.a)], ["ask_first", "rumor"])     # shown on both people it joins
        r = caserules.check(self.con, entities=[self.a])                                  # the link is not in the selection: nothing to stop
        self.assertEqual((r["blocked"], r["needs_signoff"]), ([], []))
        r = caserules.check(self.con, links=[self.link], file_texts={"EV-0001": "minutes naming QUENNELL", "EV-0002": "nothing"})
        self.assertEqual([x["rule_id"] for x in r["needs_signoff"]], [lr])
        self.assertEqual(r["rumor"], {("link", self.link): "rumor"})
        self.assertEqual(r["held_files"], ["EV-0001"])
        self.assertIn("Needs a sign-off", caserules.refusal(r))
        r = caserules.check(self.con, links=[self.link], signoffs={lr: "asked 2026-12-16"})
        self.assertEqual(caserules.refusal(r), "")
        self.assertEqual(caserules.redact("Orla Quennell and Quennellson", ["Quennell"]), ("Orla [withheld] and Quennellson", 1))
        caserules.update(self.con, lr, active=False, actor="t")
        self.assertEqual([h["what"] for h in caserules.history(self.con, lr)], ["created", "off"])

if __name__ == "__main__":
    unittest.main()
