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

class CaseHistory(unittest.TestCase):
    """Businesses and addresses often have few dated facts of their own; the timeline can also show when evidence about them was collected and when
    connections to them were added (dates of the investigation, offered as their own series)."""
    def test_evidence_about_a_record_and_connections_to_it_are_dated(self):
        con = sqlite3.connect(":memory:"); con.executescript(SCHEMA.read_text()); self.addCleanup(con.close)
        biz = store.add_entity(con, "Business", "Example Club Inc.")
        who = store.add_entity(con, "Person", "Ann Example")
        con.execute("INSERT INTO evidence(ev_id,title,collected,folder) VALUES ('EV-0001','State filing','2026-11-02','e/1'), ('EV-0002','Board minutes','2026-11-20','e/2'), ('EV-0003','Undated','','e/3')")
        con.execute("INSERT INTO facts(id,entity_id,field,value,source_evidence) VALUES (?,?,?,?,?)", (store.new_id(), biz, "business_status", "Active", "EV-0001"))
        con.execute("INSERT INTO facts(id,entity_id,field,value,source_evidence) VALUES (?,?,?,?,?)", (store.new_id(), biz, "agent", "X", "EV-0003"))
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,source_evidence,created) VALUES (?,?,?,?,?,?)", (store.new_id(), who, biz, "officer of", "EV-0002", "2026-11-21"))
        con.commit()
        self.assertEqual([(r[0], r[1], r[2]) for r in timeline.evidence_about(con, [biz])], [(biz, "2026-11-02", "EV-0001"), (biz, "2026-11-20", "EV-0002")])   # undated evidence left out
        self.assertEqual([(r[0], r[1], r[2], r[4]) for r in timeline.links_added(con, [biz])], [(biz, "2026-11-21", "officer of", "Ann Example")])
        self.assertEqual([(r[0], r[4]) for r in timeline.links_added(con, [who])], [(who, "Example Club Inc.")])            # from either end

if __name__ == "__main__":
    unittest.main()
