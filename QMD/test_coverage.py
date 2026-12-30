import re
import unittest
from unittest import mock

import coverage


class CoverageTest(unittest.TestCase):
    def check(self, question, covered="nein", missing=(), about="nein"):
        replies = iter([{"covered": covered, "missing": list(missing)}, {"handelt_davon": about}])
        self.searched = 0

        def search():
            self.searched += 1
            return [{"file": "§ 375 Strafbestimmungen", "absaetze": ["2"], "body": "(1) Eins.\n(2) Zwei."}]
        with mock.patch.object(coverage, "chat_json", side_effect=lambda prompt: next(replies)):
            return coverage.check(question, search)

    def test_a_no_takes_three_steps(self):
        self.assertEqual(self.check("Wie viel Urlaub steht mir zu?", missing=["arbeit"]), ("nein", [coverage.AREAS["arbeit"]["name"]]))
        self.assertEqual(self.check("Wie hoch ist die Geldstrafe?", missing=["strafrecht"], about="ja"), ("ja", []))  # the texts do deal with it
        self.assertEqual(self.check("Darf eine Pfarre ihr Dach sanieren lassen, ohne auszuschreiben?")[0], "ja")
        self.assertEqual(self.searched, 0)

    def test_doubt_means_the_usual_way(self):
        for said in ("ja", "unklar", "vielleicht", None):
            self.assertEqual(self.check("Wie viel Urlaub steht mir zu?", covered=said, missing=["arbeit"]), ("ja", []))
        with mock.patch.object(coverage, "chat_json", side_effect=ConnectionError):
            self.assertEqual(coverage.check("Wie viel Urlaub steht mir zu?", list), ("ja", []))
        with mock.patch.object(coverage, "chat_json", side_effect=[{"covered": "nein", "missing": []}, ValueError]):
            self.assertEqual(coverage.check("Wie viel Urlaub steht mir zu?", list), ("ja", []))

    def test_note_beside_an_answer(self):
        self.assertEqual(self.check("Wie wird eine Konzession vergeben?", "teilweise", ["konzession"]), ("teilweise", [coverage.AREAS["konzession"]["name"]]))
        self.assertEqual(self.check("Wie lange ist die Stillhaltefrist?", "teilweise", ["normen", "zivilrecht"]), ("ja", []))

    def test_only_names_from_the_list(self):
        said = self.check("Darf die Gemeinde die Hundeabgabe erhöhen?", missing=["Hundesteuergesetz", "steuer", "steuer"])
        self.assertEqual(said, ("nein", [coverage.AREAS["steuer"]["name"]]))
        self.assertIn("Steuer- und Abgabenrecht.", coverage.answer(said[1]))
        self.assertNotIn("Gebraucht", coverage.answer([]))
        for area in coverage.AREAS.values():
            re.compile(area.get("beside", ""))

    def test_excerpt_shows_what_matched(self):
        self.assertEqual(coverage.excerpt({"body": "(1) Eins.\n(2) Zwei.", "absaetze": ["2"]}), "(2) Zwei.")


if __name__ == "__main__":
    unittest.main()
