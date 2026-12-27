import unittest
from unittest import mock

import cases
import readings

HITS = [{"file": "§ 78 Ausschlussgründe", "body": ""}, {"file": "Auslegung L30", "reading": "L30", "body": "LVwG 1.1.2020, LVwG-314-1/2020-S1 und BVwG W187 2008585-2 und VwGH 2005/04/0091"}]


class ReadingsTest(unittest.TestCase):
    def test_every_answer_that_uses_one_is_marked(self):
        for text in ("Geringfügig [2].", "Geringfügig [1, 2].", "Geringfügig [1 und 2]", "Laut Auslegung L30 geringfügig."):
            self.assertIn("nicht juristisch geprüft", readings.note(text, HITS), text)
        for text in ("Geringfügig [1].", "Geringfügig nach § 78 Abs. 2.", "[12] und L301"):
            self.assertEqual(readings.note(text, HITS), "", text)

    def test_source_the_model_does_not_name(self):
        self.assertIn("L30", readings.note("Es genügt (VwGH 2005/04/0091).", HITS))
        self.assertIn("L35", readings.note("Nach § 4 Abs. 1 KommStG ist das keine Betriebsstätte.", [{"file": "x", "reading": "L35", "body": "§ 4 KommStG"}]))
        elsewhere = [*HITS, {"file": "VwGH 15.12.2006, 2005/04/0091", "case": "J", "body": ""}]
        self.assertEqual(readings.note("Es genügt (VwGH 2005/04/0091).", elsewhere), "")

    def test_only_readings_on_a_found_section(self):
        self.assertTrue(readings.fits({"sections": ["§ 78"]}, {"§ 82", "§ 5"}))  # both about suitability
        self.assertTrue(readings.fits({"sections": ["§ 127"]}, {"§ 127"}))
        self.assertFalse(readings.fits({"sections": ["§ 78"]}, {"§ 12", "§ 144"}))
        self.assertFalse(readings.fits({"sections": ["§ 127"]}, {"§ 80"}))

    def test_no_corpus_no_readings(self):
        with mock.patch.object(readings, "by_id", dict):
            self.assertEqual(readings.documents("x", ["§ 78"]), [])

    def test_decisions_named_in_a_reading_are_not_invented(self):
        self.assertEqual(cases.invented("BVwG W187 2008585-2, VwGH 2005/04/0091, BVwG W139 9999999-1", HITS), ["W139 9999999-1"])
        self.assertNotIn("liegt nicht vor", cases.prompt_note(HITS, "Was sagt VwGH 2005/04/0091?"))


if __name__ == "__main__":
    unittest.main()
