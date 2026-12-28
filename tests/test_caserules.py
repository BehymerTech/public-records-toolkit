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
        lr = caserules.add(self.con, "ask_first", "link", self.link, "rumored tie", "investigator decision")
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

    def test_reference_only_lists_an_item_without_its_files(self):
        self.con.execute("INSERT INTO evidence(ev_id,slug,title,folder) VALUES ('EV-0007','x','A public record','evidence/items/EV-0007-x')")
        with self.assertRaises(ValueError):
            caserules.add(self.con, "reference_only", "entity", self.a)
        caserules.add(self.con, "reference_only", "evidence", "EV-0007", "public record")
        r = caserules.check(self.con, evidence=["EV-0007"])
        self.assertEqual((r["blocked"], r["reference_only"], caserules.refusal(r)), ([], ["EV-0007"], ""))

    def test_a_field_can_leave_only_with_an_approval(self):
        with self.assertRaises(ValueError):
            caserules.add(self.con, "rumor", "field", "home_address")
        with self.assertRaises(ValueError):
            caserules.add(self.con, "ask_first", "field", "Home Address")
        rid = caserules.add(self.con, "ask_first", "field", "home_address", "home addresses", "kept in the case; shared only when relevant")
        r = caserules.check(self.con, entities=[self.a], fields={"role"})                 # no address in the selection: nothing asked
        self.assertEqual((r["may_release"], "home_address" in r["fields"]), ([], True))
        r = caserules.check(self.con, entities=[self.a], fields={"role", "home_address"})
        self.assertEqual(([x["rule_id"] for x in r["may_release"]], "home_address" in r["fields"], caserules.refusal(r)), ([rid], True, ""))   # left out, never a refusal
        r = caserules.check(self.con, entities=[self.a], fields={"home_address"}, signoffs={rid: "investigator approved 2026-12-16: needed for service"})
        self.assertEqual((r["may_release"], "home_address" in r["fields"], r["signed"][0]["signoff"]), ([], False, "investigator approved 2026-12-16: needed for service"))

    def test_edit_a_rule_in_place(self):
        """A rule's kind, label, why and (for words or a fact field) its words can change; the checks for adding still apply and each change is logged."""
        ev = "EV-0001"
        self.con.execute("INSERT INTO evidence(ev_id,title,collected,folder) VALUES (?,?,?,?)", (ev, "voter extract", "2026-12-18", "EV-0001-x"))
        rid = caserules.add(self.con, "internal_only", "evidence", ev, "voter file", "never leaves")
        caserules.update(self.con, rid, kind="reference_only", note="public record: cite it, keep the file")
        r = caserules.rules(self.con)[0]
        self.assertEqual((r["kind"], r["label"], r["note"]), ("reference_only", "voter file", "public record: cite it, keep the file"))
        self.assertIn("internal_only -> reference_only", " ".join(x["detail"] for x in caserules.history(self.con, rid)))
        with self.assertRaises(ValueError):
            caserules.update(self.con, rid, kind="withhold_term")                  # a kind that does not fit an evidence item
        with self.assertRaises(ValueError):
            caserules.update(self.con, rid, target_id="EV-0002")                   # a rule on a record keeps its record
        t = caserules.add(self.con, "withhold_term", "term", "Quennell")
        caserules.update(self.con, t, target_id="Orla Quennell")
        self.assertEqual([x["target_id"] for x in caserules.rules(self.con) if x["id"] == t], ["Orla Quennell"])
        with self.assertRaises(ValueError):
            caserules.update(self.con, t, target_id="ab")                          # too short, as when adding
        caserules.add(self.con, "withhold_term", "term", "Dunmorrow")
        with self.assertRaises(ValueError):
            caserules.update(self.con, t, target_id="Dunmorrow")                   # would duplicate a rule in force

if __name__ == "__main__":
    unittest.main()
