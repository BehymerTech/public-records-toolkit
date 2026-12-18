import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import enrich

class Snippets(unittest.TestCase):
    """Triage shows a finding in full; a summary line is cut at a word with "…"; a quote shows "…" where it starts or stops inside a sentence."""
    def test_snippet_cuts_at_a_word(self):
        t = "On 2023-03-22 the clerk wrote that the vendor would be told its contract had not been approved, and that an outside review had been approved."
        s = enrich.snippet(t, 120)
        self.assertTrue(s.endswith("…") and len(s) <= 120)
        self.assertIn(s[:-1], t)
        self.assertTrue(t.startswith(s[:-1]) and t[len(s) - 1] == " ")          # the cut falls between words
        self.assertEqual(enrich.snippet("short", 120), "short")

    def test_quote_cuts(self):
        text = "Hello.\nOur counsel will be telling Orla Quennell that the contract has not been approved and that a review is under way.\nThanks."
        self.assertEqual(enrich.quote_cuts(text, "Our counsel will be telling Orla Quennell that the contract has not been"), (False, True))
        self.assertEqual(enrich.quote_cuts(text, "will be telling Orla  Quennell that the contract has not been approved and that a review is under way."), (True, False))
        self.assertEqual(enrich.quote_cuts(text, "Our counsel will be telling Orla Quennell that the contract has not been approved and that a review is under way."), (False, False))
        self.assertEqual(enrich.quote_cuts("", "the contract has not been"), (True, True))     # not found: judged on its own
        wrapped = "A contract was approved last night for an outside reviewer to look at IT.\nOur counsel will be telling Orla Quennell that the contract has not been\napproved and that a review is happening.\n"
        self.assertEqual(enrich.quote_cuts(wrapped, "Our counsel will be telling Orla Quennell that the contract has not been"), (False, True))   # a wrapped email line goes on
        listing = "Experience\nProgram Manager\nNorthwind Group · Full-time\nMar 2023 - May 2026\n"
        self.assertEqual(enrich.quote_cuts(listing, "Northwind Group · Full-time"), (False, False))                                             # a short line is whole

if __name__ == "__main__":
    unittest.main()
