import datetime
import unittest
from unittest import mock

import acts
import ask
import land
from frozen import FrozenTestCase


@unittest.skipUnless(acts.sections(), "corpus/bverggkonz_2018 or corpus/bverggvs_2012 missing")
class ActsTest(FrozenTestCase):
    def test_amounts_come_from_the_right_law(self):
        text = acts.facts("konzession", "Wert 600 000 Euro")
        self.assertIn("ab genau 5 404 000 Euro", text)
        self.assertIn("kennt keine Direktvergabe", text)
        self.assertIn("§ 22 Abs. 3 Z 4", text)
        self.assertNotRegex(text, r"1[45]0 000|200 000")
        text = acts.facts("verteidigung", "Das Bundesheer kauft Helme um 150 000 Euro. Direktvergabe?")
        for part in ("Bei Bauaufträgen: Direktvergabe unter 200 000 Euro", "Direktvergabe unter 150 000 Euro", "ab genau 432 000 Euro", "bis 75 000 Euro",
                     "150 000 Euro, bei Liefer- und Dienstleistungsaufträgen: Direktvergabe nicht zulässig, mit vorheriger Bekanntmachung zulässig, Unterschwellenbereich"):
            self.assertIn(part, text)
        self.assertNotIn("140 000", text)
        self.assertIn("149 000 Euro, bei Liefer- und Dienstleistungsaufträgen: Direktvergabe zulässig", acts.facts("verteidigung", "Das Bundesheer kauft Helme um 149 000 Euro. Direktvergabe?"))

    def test_former_wording(self):
        self.assertIn("Direktvergabe unter 75 000 Euro", acts.facts("verteidigung", "Das Verfahren wurde im Juni 2025 eingeleitet."))
        self.assertIn("5 538 000 Euro", acts.text_of("BVergGKonz 2018 § 11", datetime.date(2025, 6, 1)))
        self.assertIn("Fassung", acts.context_note("verteidigung", "Das Verfahren wurde im Juni 2025 eingeleitet."))

    def test_which_law(self):
        with mock.patch("quick.choose_both", return_value=(1, 1.0)) as asked:
            self.assertEqual(acts.which("Welche Frist nennt das BVergGVS 2012?"), "verteidigung")
            self.assertIsNone(acts.which("Darf die Gemeinde Laptops um 90 000 Euro direkt vergeben?"))
            self.assertEqual(acts.which("Ist die Kantine eine Dienstleistungskonzession?"), "konzession")
            asked.assert_not_called()
            self.assertEqual(acts.which("Gilt für die Konzession das BVergG 2018?"), "konzession")
            self.assertEqual(acts.which("Er lebt von den Eintritten.", {"konzession": True}), "konzession")
        for said in ((0, 1.0), (1, 0.5)):  # an ordinary contract, or another choice in the other order
            with mock.patch("quick.choose_both", return_value=said):
                self.assertIsNone(acts.which("Das Bundesheer kauft Büromöbel."))
        with mock.patch("quick.choose_both", side_effect=OSError):
            self.assertIsNone(acts.which("Das Bundesheer kauft Büromöbel."))

    def test_a_wavering_choice_is_asked_again(self):
        for choices, wanted in (([(2, 0.5), (2, 1), (2, 1)], "verteidigung"), ([(0, 0.5), (2, 1), (2, 1)], "verteidigung"), ([(0, 0.5), (0, 1), (2, 1)], None),
                                ([(2, 0.5), (2, 0.5), (2, 0.5)], None), ([(2, 0.5), (0, 0.5), (2, 1)], "verteidigung")):
            with mock.patch("quick.choose_both", side_effect=choices):
                self.assertEqual(acts.which("Das Bundesheer kauft Funkgeräte."), wanted)

    def test_prompt_has_no_rule_of_the_other_law(self):
        question = "Das Bundesheer kauft Munition um 145 000 Euro. Direktvergabe?"
        hits = [acts.hit("BVergGVS 2012 § 32", datetime.date.today()), ask.law_document("§ 9")]
        prompt = ask.build_prompt(question, hits, "")
        self.assertIn("[1] BVergGVS 2012 § 32 Direktvergabe", prompt)
        self.assertIn("[2] BVergG 2018 § 9 ", prompt)
        self.assertNotRegex(prompt, r"140 000 Euro|2\. Teil öffentliche Auftraggeber")
        self.assertIsNone(ask.correction(question, hits, "", "Ergebnis: Ja, 145 000 Euro liegen unter 150 000 Euro (§ 32 Abs. 2 BVergGVS 2012)."))
        self.assertIn("§ 13 Abs. 1", ask.correction(question, hits, "", "Ergebnis: Nein (§ 13 Abs. 1 BVergGVS 2012)."))
        self.assertIn("§ 999", ask.correction(question, hits, "", "Ergebnis: Ja (§ 999 BVergGVS 2012)."))

    def test_two_verdicts(self):
        self.assertIn("„Nein“", acts.two_verdicts("## Antwort\n\n**Direktvergabe: Nein.**\n\n148 000 Euro liegen darunter.\n\n**Ergebnis: Ja**, das ist zulässig."))
        self.assertIsNone(acts.two_verdicts("Nein, außer es gilt eine Ausnahme.\n\n**Ergebnis:** Nein, außer in den Fällen des § 22 Abs. 3."))
        self.assertIsNone(acts.two_verdicts("Die Grenze beträgt 150 000 Euro. Ergebnis: Ja."))

    def test_citations(self):
        supplied = ["BVergGKonz 2018 § 22"]
        found, rest = land.find_state_citations("§ 22 Abs. 2 BVergGKonz 2018, [1] § 22 Abs. 3, § 11 Abs. 1 und § 9 Abs. 1 Z 2 BVergG 2018", supplied, supplied)
        self.assertEqual([(c["section"], c["absatz"]) for c in found], [("BVergGKonz 2018 § 22", "2"), ("BVergGKonz 2018 § 22", "3"), ("BVergGKonz 2018 § 11", "1")])
        self.assertIn("§ 9 Abs. 1 Z 2 BVergG 2018", rest)
        self.assertIn("§ 327", land.find_state_citations("Zuständig nach § 327.", ["BVergGVS 2012 § 135"])[1])  # that law ends at § 150, so it is the BVergG 2018
        self.assertEqual([c for c in land.find_state_citations("§ 3 BVergGKonz 2018", [], [])[0] if "Konz" in c["section"]], [])


if __name__ == "__main__":
    unittest.main()
