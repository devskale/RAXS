import datetime
import unittest

from amounts import current, in_force, resolve_references

LAW = ("(1) wenn 1. bei A mindestens 144 000 Euro (Anm. 1) beträgt, 2. bei B 750 000 Euro beträgt, 3. bei C 5 548 000 Euro (Anm. 2). "
       "(____ Anm. 1: gemäß K, BGBl. II Nr. 1/2019, ab 1.1.2020: 139 000 Euro gemäß K, ab 1.1.2026: 140 000 Euro "
       "Anm. 2: ab 1.1.2020: 5 350 000 Euro ab 1.1.2026: 5 404 000 Euro)")


class AmountsTest(unittest.TestCase):
    def test_uses_amount_in_force_on_the_day(self):
        text = current(LAW, datetime.date(2026, 1, 1))
        self.assertIn("mindestens 140 000 Euro [geltender Betrag seit 1.1.2026]", text)
        self.assertIn("5 404 000 Euro", text)
        self.assertIn("750 000 Euro beträgt", text)
        for old in ("144 000", "139 000", "5 350 000"):
            self.assertNotIn(old, text)
        self.assertIn("139 000 Euro", current(LAW, datetime.date(2025, 12, 31)))

    def test_statutory_amount_before_first_notice(self):
        self.assertIn("144 000 Euro (Anm. 1)", current(LAW, datetime.date(2019, 5, 1)))
        self.assertEqual(in_force("Anm. 1: ab 1.1.2020: 1 Euro", datetime.date(2019, 1, 1)), {})

    def test_reference_to_threshold_becomes_amount(self):
        text = resolve_references("wenn der Wert den in § 12 Abs. 1 Z 1 genannten Betrag nicht erreicht", {"1": "140 000"})
        self.assertEqual(text, "wenn der Wert den in § 12 Abs. 1 Z 1 genannten Betrag [das sind 140 000 Euro, "
                         "für alle öffentlichen Auftraggeber, nicht nur jene in Anhang III] nicht erreicht")
        self.assertIn("Z 9 genannten", resolve_references("den in § 12 Abs. 1 Z 9 genannten Betrag", {"1": "1"}))


if __name__ == "__main__":
    unittest.main()
