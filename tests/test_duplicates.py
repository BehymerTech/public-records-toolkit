import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import duplicates as dup, merge, store, tags
from datastore.names import normalize_name as nn

def rs(a, b):
    return dup.person_reason(dup._parts(nn(a)[1]), dup._parts(nn(b)[1]))

class Reasons(unittest.TestCase):
    def test_the_five_person_patterns(self):
        self.assertEqual(rs("Roe, Casey", "Casey Roe"), ("same-name", "high"))
        self.assertEqual(rs("Casey A. Roe", "Casey Roe"), ("middle-name", "high"))
        self.assertEqual(rs("Casey A. Roe", "Casey Alan Roe"), ("middle-name", "high"))
        self.assertEqual(rs("J. Smith", "John Smith"), ("initial", "possible"))
        self.assertEqual(rs("Kaylin Tamsey", "Kaylina Tamsey"), ("one-letter", "possible"))
        self.assertEqual(rs("Tamsey Kaylin", "Kaylin Tamsey"), ("swapped", "possible"))

    def test_things_that_are_not_duplicates(self):
        self.assertIsNone(rs("Ezekiel Branch Jr.", "Ezekiel Branch"))           # father and son
        self.assertIsNone(rs("Casey Alan Roe", "Casey Blake Roe"))               # different middle names
        self.assertIsNone(rs("Jon Smith", "Jonathan Smith"))                     # no nickname guessing
        self.assertIsNone(rs("Ann Lee", "Bob Lee"))
        self.assertIsNone(rs("Al Roe", "Ed Roe"))                                # too short for the one-letter rule

class Tagging(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:"); self.addCleanup(self.con.close)
        c = self.con
        self.p = lambda name, **f: self._mk(name, **f)

    def _mk(self, name, state="", year=""):
        eid = store.add_entity(self.con, "Person", name)
        if state: store.add_fact(self.con, eid, "state_id", state)
        if year: store.add_fact(self.con, eid, "birth_year", year)
        return eid

    def tagged(self):
        return {r[0]: (r[1], r[2]) for r in self.con.execute("SELECT entity_id, source, basis FROM entity_tags WHERE tag_id='duplicate'")}

    def test_candidates_are_tagged_with_a_basis_naming_the_other_and_clean_pairs_are_not(self):
        a, b, c, d = self.p("Casey Roe"), self.p("Casey A. Roe"), self.p("Dana Fox"), self.p("Erin Fox")
        r = dup.refresh(self.con)
        self.assertEqual((r["pairs"], r["tagged"]), (1, 2))
        t = self.tagged()
        self.assertEqual(set(t), {a, b})
        self.assertIn("Casey A. Roe (middle-name, high)", t[a][1]); self.assertEqual(t[a][0], "rule")
        self.assertEqual(self.con.execute("SELECT label, important FROM tag_defs WHERE id='duplicate'").fetchone(), ("Duplicate?", 1))

    def test_records_that_prove_the_people_differ_stop_the_tag(self):
        self.p("Casey Roe", state="ZZ1111111"); self.p("Casey A. Roe", state="ZZ2222222")
        self.p("Lee Poe", year="1980"); self.p("Lee B. Poe", year="1991")
        self.assertEqual(dup.refresh(self.con)["pairs"], 0)
        self.p("Kim Moe", state="ZZ3333333"); self.p("Kim C. Moe")             # one has no ID: cannot be ruled out
        self.assertEqual(dup.refresh(self.con)["pairs"], 1)

    def test_ambiguous_name_buckets_are_never_offered(self):
        b = self.p("Casey Roe"); store.add_fact(self.con, b, "bucket", "unassigned"); self.p("Casey A. Roe")
        self.assertEqual(dup.refresh(self.con)["pairs"], 0)

    def test_dismissing_the_tag_sticks_and_a_merge_clears_it(self):
        a, b = self.p("Casey Roe"), self.p("Casey A. Roe")
        dup.refresh(self.con)
        tags.remove(self.con, a, "duplicate")                                  # "not a duplicate" on one side
        r = dup.refresh(self.con)
        self.assertEqual(self.tagged()[a][0], "suppressed"); self.assertEqual(self.tagged()[b][0], "rule")
        merge.merge(self.con, a, [b]); self.con.commit()
        dup.refresh(self.con)
        self.assertNotIn(b, self.tagged())
        self.assertEqual(dup.refresh(self.con)["pairs"], 0)

    def test_rerun_changes_nothing_and_stale_rule_tags_are_removed(self):
        a, b = self.p("Casey Roe"), self.p("Casey A. Roe")
        self.assertEqual(dup.refresh(self.con)["added"], 2); self.assertEqual(dup.refresh(self.con)["added"], 0)
        self.con.execute("UPDATE entities SET name='Zed Quill', name_key='zed quill' WHERE id=?", (b,))
        r = dup.refresh(self.con)
        self.assertEqual((r["removed"], self.tagged()), (2, {}))

    def test_businesses_and_addresses(self):
        con = self.con
        for typ, n in (("Business", "Acme Holdings, LLC"), ("Business", "ACME Holdings Inc."), ("Business", "Other Co"),
                       ("Address", "12 Main Street, Suite 4"), ("Address", "12 Main St Ste 4")):
            store.add_entity(con, "Business" if typ == "Business" else "Address", n)
        x, y = store.add_entity(con, "Business", "Maple Club"), store.add_entity(con, "Business", "The Maple Social Club")
        store.add_fact(con, x, "entity_no", "1234567"); store.add_fact(con, y, "entity_no", "1234567")
        reasons = sorted(r for _, _, r, _ in dup.candidates(con))
        self.assertEqual(reasons, ["same-entity-number", "same-name", "same-name"])

if __name__ == "__main__":
    unittest.main()

class AutoMerge(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:"); self.addCleanup(self.con.close)

    def ent(self, typ, name, **facts):
        e = store.add_entity(self.con, typ, name)
        for k, v in facts.items():
            store.add_fact(self.con, e, k, v)
        return e

    def names(self, typ):
        return sorted(r[0] for r in self.con.execute("SELECT name FROM entities WHERE type=?", (typ,)))

    def test_only_initial_and_clear_matches_are_high_and_the_rest_wait_for_a_person(self):
        self.ent("Person", "Angela L. Whitcomb"); self.ent("Person", "Angela Whitcomb", state_id="ZZ1111111")
        self.ent("Person", "Odessa Ashby-Williams"); self.ent("Person", "Odessa Williams")      # a hyphenated surname flattened by the key: a person decides
        self.ent("Person", "Quintavius Ashgrove Evans"); self.ent("Person", "Quintavius Evans")           # a whole extra word
        r = dup.merge_high(self.con)
        self.assertEqual([(m["kept"], m["lost"]) for m in r["merged"]], [("Angela Whitcomb", ["Angela L. Whitcomb"])])
        self.assertEqual(len(self.names("Person")), 5)
        self.assertEqual({c for *_, c in dup.candidates(self.con)}, {"possible"})

    def test_several_people_sharing_a_name_are_not_merged_on_the_name_alone(self):
        self.ent("Person", "John Carrow", state_id="ZZ1111111"); self.ent("Person", "John Carrow", state_id="ZZ2222222"); self.ent("Person", "John Carrow")
        self.assertEqual(dup.merge_high(self.con)["merged"], [])
        self.assertTrue(all(c == "possible" for *_, c in dup.candidates(self.con)))

    def test_businesses_merge_when_the_name_and_legal_ending_match_and_not_when_the_ending_differs(self):
        self.ent("Business", "Harbor Note Club Inc."); self.ent("Business", "Harbor Note Club, Inc.", ein="123456789")
        self.ent("Business", "Acme LLC"); self.ent("Business", "Acme Inc.")
        r = dup.merge_high(self.con)
        self.assertEqual(len(r["merged"]), 1); self.assertEqual(r["merged"][0]["kept"], "Harbor Note Club, Inc.")
        self.assertEqual(self.names("Business"), ["Acme Inc.", "Acme LLC", "Harbor Note Club, Inc."])

    def test_businesses_with_different_entity_numbers_are_never_joined_and_the_merge_can_be_undone(self):
        a = self.ent("Business", "Same Name Inc.", entity_no="111"); b = self.ent("Business", "Same Name, Inc.", entity_no="222")
        r = dup.merge_high(self.con)
        self.assertEqual((r["merged"], len(r["skipped"])), ([], 1)); self.assertIn("entity numbers", r["skipped"][0][1])
        c = self.ent("Business", "Other Co", entity_no="9"); d = self.ent("Business", "OTHER CO", entity_no="9")
        dup.merge_high(self.con)
        self.assertEqual(self.names("Business").count("Other Co") + self.names("Business").count("OTHER CO"), 1)
        mid = self.con.execute("SELECT id FROM merges").fetchone()[0]
        merge.undo(self.con, mid)
        self.assertEqual(len([n for n in self.names("Business") if n.lower() == "other co"]), 2)

    def test_dry_run_changes_nothing(self):
        self.ent("Person", "Angela L. Whitcomb"); self.ent("Person", "Angela Whitcomb")
        self.assertEqual(len(dup.merge_high(self.con, dry_run=True)["merged"]), 1)
        self.assertEqual(len(self.names("Person")), 2)

class Generations(unittest.TestCase):
    def test_a_family_with_several_generations_is_never_a_sure_match(self):
        con = store.connect(":memory:"); self.addCleanup(con.close)
        for n in ("Vince B. Marlow", "Vince Marlow", "Vince Marlow II", "Vince B. Marlow II", "Vince Marlow III"):
            store.add_entity(con, "Person", n)
        pairs = dup.candidates(con)
        self.assertTrue(pairs); self.assertEqual({c for *_, c in pairs}, {"possible"})
        self.assertEqual(dup.merge_high(con)["merged"], [])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entities").fetchone()[0], 5)



class TagClearsAfterMerge(Tagging):
    def test_merging_clears_the_tag_from_the_survivor_and_an_undo_brings_it_back(self):
        a, b = self.p("Casey Roe"), self.p("Casey A. Roe")
        dup.refresh(self.con); self.con.commit()
        self.assertEqual(set(self.tagged()), {a, b})
        res = merge.merge(self.con, a, [b])                                  # no dup.refresh call: the merge itself re-checks
        self.assertEqual(self.tagged(), {})
        merge.undo(self.con, res["merge_ids"][0])
        self.assertEqual(len(self.tagged()), 2)
