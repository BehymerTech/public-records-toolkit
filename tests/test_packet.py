import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import packet

class Report(unittest.TestCase):
    def test_html_is_escaped_and_structured(self):
        md = "# T <script>\n\nA **bold** line\nwrapped.\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | <b>2</b> |\n"
        out = packet.to_html(md, "T")
        self.assertNotIn("<script>", out.split("<body>")[1]); self.assertIn("&lt;script&gt;", out)
        self.assertIn("<p>A <strong>bold</strong> line wrapped.</p>", out)
        self.assertIn("<ul><li>one</li><li>two</li></ul>", out)
        self.assertIn("<td>&lt;b&gt;2&lt;/b&gt;</td>", out)

    @unittest.skipUnless(packet.chrome(), "no Chrome or Chromium installed")
    def test_pdf_is_printed(self):
        pdf = packet.to_pdf(packet.to_html("# Report\n\nText.", "Report"))
        self.assertTrue(pdf.startswith(b"%PDF-"))

if __name__ == "__main__":
    unittest.main()
