"""Run: python3 -m unittest discover QMD"""
import json
import os
import unittest
from unittest import mock

from glossary import PATH, expand


class GlossaryTest(unittest.TestCase):
    def test_translates_practice_terms_including_inflection(self):
        self.assertIn("technisch und wirtschaftlich günstigste", expand("Wann gilt das Bestbieterprinzip?"))
        self.assertIn("Vorarbeiten", expand("Darf ein vorbefasster Bieter mitbieten?"))
        self.assertIn("Direktvergabe", expand("Ist eine freihändige Vergabe erlaubt?"))

    def test_leaves_other_questions_alone(self):
        for q in ("Was gilt für große Projekte?", "Wie lange ist die Stillhaltefrist?", "Welche Chargen?"):
            self.assertEqual(expand(q), q)

    def test_can_be_disabled(self):
        with mock.patch.dict(os.environ, {"SEARCH_GLOSSARY": "off"}):
            self.assertEqual(expand("Bestbieterprinzip"), "Bestbieterprinzip")

    def test_contains_no_section_numbers(self):
        for e in json.loads(PATH.read_text(encoding="utf-8"))["entries"]:
            self.assertNotIn("§", e["statute"])


if __name__ == "__main__":
    unittest.main()
