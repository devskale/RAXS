import unittest

from readings_import import anchor, clean, parse

TEXT = """# Review-Bogen

Stand: 5. Jänner 2027. Text.

## L12. Schwellen

x

## L18. Bezugstag der „sechs“ Monate

§ 81 BVergG 2018 Abs. 2, RIS-Dokument `NOR1`:

Wortlaut [a.b]: „Diese Auskunft“

- **Unsere Lesart:** Das Gesetz sagt nicht, an welchem Tag die Auskunft höchstens sechs Monate alt sein darf, wir prüfen drei Tage (`eins`, `zwei`).
- **Auswirkung:** Fall `N-VS` bleibt offen. Bei Direktvergaben gilt das nicht.
- **In Lean:** `x`.
- **Frage an die Durchsicht:** Welcher Tag?

Ergebnis: ☐ zutreffend

## Protokoll

| Datum |
"""


class ReadingsImportTest(unittest.TestCase):
    def test_parse(self):
        as_of, found = parse(TEXT)
        self.assertEqual((as_of, [r["id"] for r in found], found[0]["sections"]), ("2027-01-05", ["L18"], ["§ 81"]))
        text = found[0]["text"]
        self.assertIn("**Folge:** Bei Direktvergaben gilt das nicht.", text)
        self.assertIn("drei Tage.", text)
        for gone in ("`", "Wortlaut", "In Lean", "Durchsicht", "Ergebnis", "N-VS", "Protokoll"):
            self.assertNotIn(gone, text)

    def test_changed_layout_stops(self):
        self.assertRaises(SystemExit, parse, "nichts")
        self.assertRaises(SystemExit, parse, "Stand: 5. Jänner 2027")

    def test_anchor(self):
        self.assertEqual(anchor("L21. Fehlende Signatur: behebbar?"), "l21-fehlende-signatur-behebbar")
        self.assertEqual(clean("- **Auswirkung:** Fälle `E-H-…`."), "")


if __name__ == "__main__":
    unittest.main()
