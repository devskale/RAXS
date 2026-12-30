import unittest
from unittest import mock

import notes

ENTRIES = [{"file": f"EB{y}-{n}-{i}.md", "id": f"EB{y}-{n}-{i}", "year": y, "date": f"{y}-03-21", "sections": [f"§ {n}"], "heading": f"Zu § {n}", "ris_url": "x"}
           for y, n, i in ((2018, 46, 1), (2018, 46, 2), (2018, 46, 3), (2018, 99, 1), (2026, 20, 1))]


class NotesTest(unittest.TestCase):
    def setUp(self):
        for name, value in (("by_id", {d["id"]: d for d in ENTRIES}), ("by_file", {notes.cases.key(d["file"]): d for d in ENTRIES}), ("text_of", "Text")):
            p = mock.patch.object(notes, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(notes.cases, "in_force_since", return_value={"§ 46": "2026-03-01", "§ 20": "2026-03-01"})
        p.start()
        self.addCleanup(p.stop)

    def test_only_passages_on_the_sections_found(self):
        with mock.patch.object(notes, "search", return_value=[{"file": f"qmd://notes/{d['file'].lower()}"} for d in ENTRIES]):
            found = notes.documents("Frage", ["§ 46", "§ 20"])
        self.assertEqual([h["note"] for h in found], ["EB2018-46-1", "EB2018-46-2", "EB2026-20-1"])
        self.assertEqual(notes.heading_note(found[0]), " (kein Gesetzestext; seither geändert: § 46)")
        self.assertEqual(notes.heading_note(found[2]), " (kein Gesetzestext)")
        self.assertIn("kein Gesetz", notes.prompt_note(found))
        self.assertEqual((notes.prompt_note([{"file": "§ 1"}]), notes.heading_note({"file": "§ 1"})), ("", ""))

    def test_amounts_of_2018_are_left_out(self):
        with mock.patch.object(notes, "text_of", return_value="Bis 50 000 Euro, 5,5 Millionen Euro oder EUR 100.000 binnen 30 Tagen nach § 46 Abs. 2. Norm Euro 6. Bis 130 000 bzw. 400 000 Euro."):
            old, new = notes.for_answer({"year": 2018}), notes.for_answer({"year": 2026})
        self.assertEqual(old.count("[Betrag von 2018"), 4)
        self.assertNotRegex(old, r"[35]0 000|100\.000|5,5")
        self.assertIn("binnen 30 Tagen nach § 46 Abs. 2.", old)
        self.assertIn("Norm Euro 6.", old)
        self.assertIn("50 000 Euro", new)

    def test_label(self):
        for sections, name in ((["§ 46"], "§ 46"), (["§ 43", "§ 44", "§ 45"], "§§ 43 bis 45"), (["§ 46", "§ 213"], "§§ 46 und 213"), (["§ 1", "§ 5", "§ 9"], "§§ 1, 5 und 9")):
            self.assertEqual(notes.about({"sections": sections}), name)


if __name__ == "__main__":
    unittest.main()
