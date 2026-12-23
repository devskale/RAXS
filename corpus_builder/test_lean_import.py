import unittest

from lean_import import split_absaetze, split_long, structure


class SplitTest(unittest.TestCase):
    def test_splits_only_at_running_numbers(self):
        text = "§ 9. (1) Erster Absatz gemäß Abs. (3) mit Liste, a, b. (2) Zweiter. (2a) Eingefügt. (3) Dritter."
        parts = split_absaetze(text)
        self.assertEqual([nr for nr, _ in parts], ["1", "2", "2a", "3"])
        self.assertIn("mit Liste, a, b.", parts[0][1])

    def test_text_without_absatz_is_kept(self):
        self.assertEqual(split_absaetze("§ 7. Nur ein Satz."), [(None, "Nur ein Satz.")])

    def test_long_text_is_split_without_loss(self):
        text = " ".join(f"Satz Nummer {i} endet hier." for i in range(200))
        pieces = split_long(text)
        self.assertGreater(len(pieces), 1)
        self.assertEqual(" ".join(pieces), text)

    def test_structure_resets_lower_levels(self):
        toc = ("Inhaltsverzeichnis ; 2. TeilÖffentliche Auftraggeber ; 1. HauptstückGrundsätze ; § 4. | A ; "
               "3. TeilSektorenauftraggeber ; § 166. | B")
        self.assertEqual(structure(toc), {"§ 4": ["Öffentliche Auftraggeber", "Grundsätze"], "§ 166": ["Sektorenauftraggeber"]})


if __name__ == "__main__":
    unittest.main()
