import sqlite3, unittest
from pathlib import Path
from datastore import store
from ui.api import timeline

SCHEMA = Path(__file__).resolve().parents[1] / "datastore" / "schema.sql"

class Referenced(unittest.TestCase):
    def test_an_address_shows_the_dates_of_the_businesses_filed_there(self):
        con = sqlite3.connect(":memory:"); con.executescript(SCHEMA.read_text()); self.addCleanup(con.close)
        addr = store.add_entity(con, "Address", "9 Sample Ave 00001")
        biz = store.add_entity(con, "Business", "Example Club Inc.")
        other = store.add_entity(con, "Business", "Elsewhere LLC")
        for ent, field, value, rel in ((biz, "address_on_filing", "9 Sample Ave 00001", addr), (biz, "filed_or_agent_effective", "10/06/2017 (inc.); 7/7/2022", None),
                                       (biz, "irs_ruling_year", "2019", None), (other, "filed_or_agent_effective", "1/1/2001", None), (biz, "business_status", "Active", None)):
            con.execute("INSERT INTO facts(id,entity_id,field,value,related_entity_id) VALUES (?,?,?,?,?)", (store.new_id(), ent, field, value, rel))
        con.commit()
        got = sorted((r[1], r[2], r[7]) for r in timeline.referenced(con, [addr]))
        self.assertEqual(got, [("2017-10-06", "incorporated", "Example Club Inc."), ("2019", "IRS ruling year", "Example Club Inc."), ("2022-07-07", "filing effective", "Example Club Inc.")])
        self.assertEqual(timeline.referenced(con, [biz]), [])            # nothing points at the business, and the unrelated business is not pulled in

if __name__ == "__main__":
    unittest.main()
