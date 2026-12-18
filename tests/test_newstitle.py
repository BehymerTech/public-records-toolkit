"""News articles are titled with the outlet, the article's date and its headline (datastore/newstitle.py)."""
import unittest
from datastore import newstitle as n, store

PAGE = ("HOMES\n\n https://www.northwindgazette.com/news/e3cc4cb6\n\n"
        "Riverton board member Orla Quennell barred from permit after Northwind ruling\n Pat Roe - Staff Writer\n Dec 18, 2026\n\n"
        "Riverton board member Orla Quennell said she had no comment.")


SITES = {**n.OUTLETS, "northwindgazette.com": "Northwind Gazette", "riverton-ledger.com": "Riverton Ledger"}


class NewsTitle(unittest.TestCase):
    def test_pdf_saved_from_a_news_site(self):
        self.assertEqual(n.title("", "Riverton board member Orla Quennell barred from permit after Northwind ruling | Local | northwindgazette.com", PAGE, SITES),
                         'Northwind Gazette, Dec. 18, 2026: "Riverton board member Orla Quennell barred from permit after Northwind ruling"')

    def test_site_name_ending_and_entities_are_removed(self):
        t = "Who&#039;s in charge at Riverton? A look back - Riverton Ledger"
        self.assertEqual(n.title("https://riverton-ledger.com/whos-in-charge/1", t, "Who's in charge at Riverton? A look back. Posted Feb. 12, 2010", SITES),
                         'Riverton Ledger, Feb. 12, 2010: "Who\'s in charge at Riverton? A look back"')

    def test_not_news_or_headline_not_in_text(self):
        self.assertEqual(n.title("https://example.org/a", "Riverton board member Orla Quennell barred | Example", PAGE.replace("northwindgazette.com", "example.org"), SITES), "")
        self.assertEqual(n.title("", "Press reports, Nov. 5 to Nov. 18 on Riverton", PAGE, SITES), "")         # a compiled bundle's own title is not a headline
        self.assertEqual(n.title("", "", PAGE, SITES), "")
        self.assertEqual(n.title("", "Riverton board member Orla Quennell barred from permit after Northwind ruling | Local", PAGE), "")   # not a news site for this case

    def test_retitle_an_existing_item_logs_the_change(self):
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as d:
            con = store.connect(":memory:")
            folder = "evidence/items/EV-0001-x"
            p = pathlib.Path(d) / folder / "originals"; p.mkdir(parents=True)
            (pathlib.Path(d) / "config").mkdir()
            (pathlib.Path(d) / "config" / "news-sites.yaml").write_text("northwindgazette.com: Northwind Gazette\n")
            (p / "page.html").write_text("<html><title>Riverton board member Orla Quennell barred from permit after Northwind ruling | Local | northwindgazette.com</title></html>")
            con.execute("INSERT INTO evidence(ev_id,slug,title,type,tier,source_location,folder,content_md) VALUES ('EV-0001','x','saved page.pdf','document','T3','dropbox: x',?,'# saved page.pdf\n\nbody')", (folder,))
            con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('f1','EV-0001','evidence/items/EV-0001-x/text/page.txt','text',?)", (PAGE,))
            new = n.retitle(con, d, "EV-0001", "joe")
            self.assertTrue(new.startswith("Northwind Gazette, Dec. 18, 2026:"))
            self.assertEqual(con.execute("SELECT title FROM evidence WHERE ev_id='EV-0001'").fetchone()[0], new)
            self.assertIn("Earlier title: saved page.pdf", con.execute("SELECT content_md FROM evidence WHERE ev_id='EV-0001'").fetchone()[0])
            self.assertEqual(con.execute("SELECT action FROM evidence_events WHERE ev_id='EV-0001'").fetchone()[0], "retitled")
            self.assertEqual(n.retitle(con, d, "EV-0001", "joe"), "")                                  # already right: nothing to do
