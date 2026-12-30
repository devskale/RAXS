import unittest

from notes_ingest import blocks, passages, sections_of

XML = b"""<risdok xmlns="x"><nutzdaten><abschnitt><absatz typ="kz">1 von 9</absatz>
<ueberschrift typ="erll">Zu \xc2\xa7 1 (vor dem besonderen Teil):</ueberschrift>
<ueberschrift typ="erlz">Zu Art. 1 (Bundesvergabegesetz 2018 <gdash/> BVergG 2018)</ueberschrift>
<ueberschrift typ="erll">Zu \xc2\xa7 46 (Direktvergabe):</ueberschrift><absatz typ="erltext">Wie <i>bisher</i> werden s\xc3\xa4mtliche Bestimmungen zur Direktvergabe in einem Paragrafen zusammengefasst.</absatz>
<liste><listelem><symbol>1.</symbol> ein Punkt der Liste</listelem></liste>
<absatz typ="erltext">Zu den \xc2\xa7\xc2\xa7 54 und 223: Zu Abs. 1: Die Verordnungserm\xc3\xa4chtigung bleibt unver\xc3\xa4ndert, sie wird nur an die neuen Standardformulare angepasst.</absatz>
<ueberschrift typ="erlz">Zu Art. 4 (Bundesvergabegesetz Konzessionen 2018)</ueberschrift>
<ueberschrift typ="erll">Zu \xc2\xa7 2 (Definitionen):</ueberschrift><absatz typ="erltext">Ein anderes Gesetz, dessen Paragrafen nicht mit denen des BVergG 2018 verwechselt werden d\xc3\xbcrfen.</absatz>
</abschnitt></nutzdaten></risdok>"""


class NotesTest(unittest.TestCase):
    def test_sections_of_a_heading(self):
        for heading, numbers in (("Zu § 46 (Direktvergabe):", [46]), ("Zu den §§ 43 bis 46 (Nur im Unterschwellenbereich):", [43, 44, 45, 46]),
                                 ("Zu den Z 31, 32 und 107 (§§ 46 Abs. 4 und 5 sowie 213 Abs. 4 und 5):", [46, 213]),
                                 ("Zu den Z 19, 21 (§§ 19, 48 Abs. 13, 184 Abs. 4, 5 und 7, 192):", [19, 48, 184, 192]),
                                 ("Zu den Z 11 und 12 (§ 2 Z 20a, 20b und 23a):", [2]), ("Zu Z 8 (§ 2 Z 48 lit. b, § 147 Abs. 1):", [2, 147]), ("Zu Z 50:", [])):
            self.assertEqual(sections_of(heading), [f"§ {n}" for n in numbers], heading)

    def test_only_the_notes_on_this_law(self):
        found = passages(blocks(XML))
        self.assertEqual([p["sections"] for p in found], [["§ 46"], ["§ 54", "§ 223"]])
        self.assertIn("Wie bisher werden", found[0]["text"])
        self.assertIn("1. ein Punkt", found[0]["text"])
        self.assertTrue(found[1]["text"].startswith("Zu Abs. 1: Die Verordnungs"))


if __name__ == "__main__":
    unittest.main()
