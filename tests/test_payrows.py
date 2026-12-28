import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import payrows as P

def short(rows):
    return [(r["name"], r["item"], r["amounts"]) for r in rows]

WRAPPED = """
                       POSITION   POSITION
#    NAME                                       LOCATION    ACTION       RATE              FUND   DATE
                       TYPE       TITLE
     Roe,                         Site Contact /                         $37.29 / hr              03/02/2026 -
F5                     DE                       Example     Extra Duty                     439
     Ada                          Building Lead                          NTE 15 hours             05/22/2026
     Wilbur-
F6                     DE         Coordinator   Example     New Hire     $91,127.00        001    07/01/2026
     Example,

     Ines

                                                                         $18.39 / hr
F7   Doe, Sam          PA         Aide          Example     New Hire                       001    11/12/2026
                                                                         [Step 1]
"""

class PayRows(unittest.TestCase):
    def test_a_wrapped_name_is_read_down_its_own_column_never_across(self):
        self.assertEqual(short(P.from_text(WRAPPED)), [("Roe, Ada", "F5", "$37.29"), ("Wilbur-Example, Ines", "F6", "$91,127.00"), ("Doe, Sam", "F7", "$18.39")])

    def test_a_surname_broken_over_two_lines_is_put_back_together(self):
        def row(top, sur):
            return f"#    NAME        POSITION     RATE\n\n     {top}\nC1   {sur}      Coach        $4,691.40\n     Ada\n"
        for top, sur, want in (("Le", "Roe,", "Le Roe, Ada"), ("Roe", "II,", "Roe II, Ada"), ("Poe", "-Roe,", "Poe-Roe, Ada"), ("Poe-", "Roe,", "Poe-Roe, Ada")):
            self.assertEqual([r["name"] for r in P.from_text(row(top, sur))], [want])
        self.assertEqual(P.from_text(row("", "II,")), [])

    def test_budget_columns_beside_the_rate_are_dropped(self):
        t = ("#    NAME            POSITION TITLE     RATE          ACTUAL       BUDGETED\n"
             "I1   Roe, Ada        Club Advisor       $517.85       $36,330.38   $700,000.00\n"
             "I2   Doe, Sam        Bus Driver         $16.00        $ -          $500,000.00\n")
        self.assertEqual(short(P.from_text(t)), [("Roe, Ada", "I1", "$517.85"), ("Doe, Sam", "I2", "$16.00")])
        flat = "# NAME POSITION TITLE RATE ACTUAL BUDGETED\nI1 Roe, Ada Club Advisor $517.85 $36,330.38 $700,000.00\n"
        self.assertEqual(short(P.from_text(flat)), [("Roe, Ada", "I1", "$517.85")])

    def test_what_is_not_a_person_or_cannot_be_told_is_left_out(self):
        t = ("#    NAME            POSITION           RATE\n"
             "A1   Roe,            Site Contact       $37.29\n"                        # no first name anywhere in the column
             "A2   Ready, Set, Grow                   $25.00\n"
             "A3   Analyst, Human Resources           $31.98\n")
        self.assertEqual(P.from_text(t), [])
        self.assertEqual(P.from_text("Lunch with Smith, Pat cost $12.00 and nothing else."), [])
        self.assertEqual(P.from_text("Vendor Name      Total\nRoe, Ada Consulting      $5,000.00\n"), [])

    def test_two_rates_are_kept_and_amounts_split_by_a_space_are_one(self):
        t = "B1 Roe, Ada Teacher Change of Salary $87,445.00 $105,000.00\nB2 Doe, Sam Teacher New Hire $60, 449.00 001\n"
        self.assertEqual([r["amounts"] for r in P.from_text(t)], ["$87,445.00 $105,000.00", "$60,449.00"])

    def test_tables_are_read_by_their_headings(self):
        rows = [["EMPLOYMENT"], ["#", "NAME", "POSITION", "RATE", "ACTUAL"], [], ["F1", "Roe, Ada", "Aide", "$18.00 / hr", "$9,000.00"], ["", "Vendor Name", "Total"], ["", "Doe, Sam", "$5.00"],
                ["#", "RECOMMENDATION", "POSITION", "RATE"], ["F2", "Sam Doe", "Mentor", "$517.85"], ["#", "LAST NAME", "FIRST NAME", "SALARY"], ["F3", "Poe", "Alex", "$31,000.00"]]
        self.assertEqual(short(P.from_table(rows)), [("Roe, Ada", "F1", "$18.00"), ("Doe, Sam", "F2", "$517.85"), ("Poe, Alex", "F3", "$31,000.00")])
        page = "<table><tr><td>#</td><td>NAME</td><td>RATE</td></tr><tr><td>C1</td><td><p>Roe,<br>Ada</p></td><td>$20.50 / hr</td></tr></table>"
        self.assertEqual(short(P.from_html(page)), [("Roe, Ada", "C1", "$20.50")])

    def test_the_same_line_in_the_agenda_and_its_attachment_counts_once(self):
        rows = P.collect([("agenda.html", "text", "C1 Roe, Ada New Hire $20.50\nC2 Roe, Ada Supplemental $20.50\n", "u"), ("list.pdf", "text", "C1 Roe, Ada New Hire $20.50\n", "v")], "2026-04-14")
        self.assertEqual([(r["item"], r["file"]) for r in rows], [("C1", "agenda.html"), ("C2", "agenda.html")])
        self.assertTrue(P.facts(rows, "k")[0]["known_only"]); self.assertNotIn("known_only", P.facts(rows, "k", "all")[0]); self.assertEqual(P.facts(rows, "k", "no"), [])

if __name__ == "__main__":
    unittest.main()
