"""Run: python3 -m unittest discover corpus_builder"""
import unittest

from ris_ingest import extract_paragraph_references, parse_ris_html

HTML = """<html><head><title>RIS Dokument</title></head><body><div class="contentBlock">
<h1 class="Titel">Kurztitel</h1><p>Mustergesetz</p></div><div class="contentBlock"><h1>Text</h1>
<h2 class="UeberschrPara AlignCenter">Fristen</h2><div class="MarginTop4"><h3 class="GldSymbol">
<span aria-hidden="true">§ 2.</span><span class="sr-only">Paragraph 2,</span></h3>
<p class="Abs">Es gilt <span aria-hidden="true">§ 7 Abs. 1</span><span class="sr-only">Paragraph 7, Absatz eins</span>:</p></div>
<ol class="wai-list"><li><div class="SymE1"><div><span aria-hidden="true">1.</span><span class="sr-only">Ziffer eins</span></div></div>
<div class="content"><div>erste<br/>Frist</div></div></li></ol></div>
<div class="contentBlock"><h1>Schlagworte</h1><p>Nicht im Text</p></div></body></html>"""


class ParseTest(unittest.TestCase):
    def test_text_block_only_without_screenreader_duplicates(self):
        title, body = parse_ris_html(HTML)
        self.assertEqual(title, "Fristen")
        for unwanted in ("Paragraph", "Ziffer", "Absatz eins", "Kurztitel", "Mustergesetz", "Nicht im Text"):
            self.assertNotIn(unwanted, body)
        self.assertIn("- 1. erste", body)
        self.assertIn("Frist", body)
        self.assertEqual(extract_paragraph_references(body, "§ 2"), ["§ 7"])


if __name__ == "__main__":
    unittest.main()
