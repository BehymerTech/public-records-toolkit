"""Office files: Word, Excel, PowerPoint and OpenDocument read with the standard library; older binary formats converted by LibreOffice first;
and an office file dropped in the dropbox filed with its text. The test files are built here by hand (and by LibreOffice when it is installed)."""
import io, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evhelp
from datastore import doctext, ingest, layout
from runner import pipeline

NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
      'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"')

def odf(kind, body):
    mime = {"odt": "text", "ods": "spreadsheet", "odp": "presentation"}[kind]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument." + mime)
        z.writestr("content.xml", f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {NS}><office:body>{body}</office:body></office:document-content>', zipfile.ZIP_DEFLATED)
    return buf.getvalue()

def docx(paras):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        z.writestr("word/document.xml", f'<w:document {w}><w:body>' + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paras) + "</w:body></w:document>")
    return buf.getvalue()

ODT = odf("odt", '<office:text><text:h>Minutes</text:h><text:p>Motion by Orla<text:s text:c="2"/>Quennell<text:tab/>carried</text:p></office:text>')
ODS = odf("ods", '<office:spreadsheet><table:table table:name="Pay"><table:table-row><table:table-cell><text:p>Name</text:p></table:table-cell><table:table-cell><text:p>Amount</text:p></table:table-cell></table:table-row>'
                 '<table:table-row><table:table-cell><text:p>Dunmorrow, Bram</text:p></table:table-cell><table:table-cell><text:p>1,200.00</text:p></table:table-cell><table:table-cell table:number-columns-repeated="1000"/></table:table-row></table:table>'
                 '<table:table table:name="Two"><table:table-row><table:table-cell><text:p>second sheet</text:p></table:table-cell></table:table-row></table:table></office:spreadsheet>')
ODP = odf("odp", '<office:presentation><draw:page><draw:frame><draw:text-box><text:p>Slide one</text:p></draw:text-box></draw:frame></draw:page><draw:page><draw:frame><draw:text-box><text:p>Slide two</text:p></draw:text-box></draw:frame></draw:page></office:presentation>')

class Office(unittest.TestCase):
    def test_opendocument_is_read_without_libreoffice(self):
        self.assertEqual(doctext.text(ODT, "m.odt"), ("Minutes\nMotion by Orla  Quennell\tcarried", "odt"))
        self.assertEqual(doctext.text(ODS, "p.ods"), ("Name\tAmount\nDunmorrow, Bram\t1,200.00\fsecond sheet", "ods"))
        self.assertEqual(doctext.text(ODP, "d.odp"), ("Slide one\fSlide two", "odp"))
        self.assertEqual(doctext.text(docx(["Riverton budget"]), "b.docx"), ("Riverton budget", "docx"))

    def test_an_older_format_needs_libreoffice_and_says_so(self):
        real = doctext.soffice
        doctext.soffice = lambda: ""
        try:
            self.assertEqual(doctext.text(b"\xd0\xcf\x11\xe0 not really", "old.doc"), ("", "libreoffice missing"))
        finally:
            doctext.soffice = real

    @unittest.skipUnless(doctext.soffice(), "LibreOffice is not installed")
    def test_older_formats_are_converted_by_libreoffice(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "memo.txt").write_text("Second by Ines Twinley\n")
            (Path(td) / "pay.csv").write_text("name,amount\nVarga,250\n")
            prof = f"-env:UserInstallation=file://{td}/profile"
            for src, fmt in (("memo.txt", "doc"), ("memo.txt", "rtf"), ("pay.csv", "xls")):
                subprocess.run([doctext.soffice(), prof, "--headless", "--convert-to", fmt, "--outdir", td, str(Path(td) / src)], capture_output=True, timeout=300)
            self.assertEqual(doctext.text((Path(td) / "memo.doc").read_bytes(), "memo.doc"), ("Second by Ines Twinley", "docx via LibreOffice"))
            self.assertEqual(doctext.text((Path(td) / "memo.rtf").read_bytes(), "memo.rtf")[0], "Second by Ines Twinley")
            self.assertEqual(doctext.text((Path(td) / "pay.xls").read_bytes(), "pay.xls"), ("name\tamount\nVarga\t250", "xlsx via LibreOffice"))

    def test_a_dropped_spreadsheet_is_filed_with_its_text(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        pipeline.accept(case, "Pay list.ods", ODS)
        res = pipeline.run_all(case, ROOT / "connectors", log=lambda m: None)
        self.assertEqual([r["status"] for r in res], ["done"], res)
        folder = next(layout.evidence_items_dir(case).glob(f"{res[0]['ev_id']}-*"))
        self.assertIn("Dunmorrow, Bram\t1,200.00", evhelp.read(folder, "text/Pay list.txt"))
        self.assertIn("Office file read as text: 2 part(s)", evhelp.read(folder, "content.md"))
        self.assertNotIn("OCR text can contain errors", evhelp.read(folder, "content.md"))

if __name__ == "__main__":
    unittest.main()
