import unittest

from lean_import import split_absaetze, split_long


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

    def test_list_numbers_stay_with_their_item(self):
        text = "; ".join(f"{i}. Punkt mit etwas Text" for i in range(1, 120)) + "."
        for piece in split_long(text):
            self.assertRegex(piece, r"^\d+\. Punkt")


if __name__ == "__main__":
    unittest.main()
