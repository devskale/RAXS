import unittest

from case_ingest import as_list, blocks, sections_of


class CaseIngestTest(unittest.TestCase):
    def test_sections_of(self):
        self.assertEqual(sections_of(["BVergG 2018 §151 Abs6", "BundesvergabeG 2018 §1, §2 Z5", "WVRG 2020 §28", "BVergG 2006 §3"]), ["§ 151", "§ 1", "§ 2"])

    def test_as_list(self):
        self.assertEqual(as_list({"item": "Ra 1/2"}), ["Ra 1/2"])
        self.assertEqual(as_list({"item": ["a", "b"]}), ["a", "b"])
        self.assertEqual(as_list(None), [])

    def test_spoken_twin_is_dropped(self):
        html = ('<div class="contentBlock"><h1 class="Titel">Rechtssatz</h1><p class="ErlText"><span aria-hidden="true">Nach § 20 Abs 1 gilt das.</span>'
                '<span class="sr-only">Nach Paragraph 20, Absatz eins gilt das.</span></p></div>')
        self.assertEqual(blocks(html), {"Rechtssatz": "Nach § 20 Abs 1 gilt das."})


if __name__ == "__main__":
    unittest.main()
