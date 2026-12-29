import datetime
import unittest
from unittest import mock

import rules
import special
from rules import as_text, contradiction, decide


class SpecialTest(unittest.TestCase):
    def test_every_provision_of_the_catalogue_is_in_the_law(self):
        for day in (datetime.date.today(), datetime.date(2019, 1, 1)):  # today's and the first wording
            for key, case in special.CASES.items():
                for name, absatz, start, *_ in case["public"] + case["sectors"]:
                    source, text = special.excerpt(name, absatz, start, day)
                    self.assertTrue(source and start in text, (key, name, absatz, start, day))

    def test_excerpt_holds_one_item_only(self):
        source, text = special.excerpt("§ 9", "1", "Arbeitsverträge", datetime.date(2026, 12, 28))
        self.assertEqual((source, text), ("§ 9 Abs. 1 Z 16", "(1) Dieses Bundesgesetz gilt nicht für … 16. Arbeitsverträge,"))

    def test_documents_and_note(self):
        day = datetime.date(2026, 12, 28)
        docs = special.documents_for(dict.fromkeys(["dringend"], True), "works", False, day)
        self.assertEqual([d["file"].split(" ")[1] for d in docs], ["35"])
        self.assertEqual(len(special.documents_for(dict.fromkeys(["dringend"], True), None, False, day)), 3)  # kind unknown: works, supplies and services
        self.assertIn("§ 206", special.documents_for(dict.fromkeys(["dringend"], True), "works", True, day)[0]["file"])
        full = {"file": docs[0]["file"], "body": "ganzer Paragraf"}
        merged = special.add([full], docs)
        self.assertEqual([d["body"] for d in merged], ["ganzer Paragraf"])
        self.assertIn("[1] § 35 Abs. 1 Z 4", special.prompt_note(merged))
        self.assertEqual(special.prompt_note([{"file": "§ 1", "body": ""}]), "")

    def test_choice_in_both_orders(self):
        with mock.patch.dict("os.environ", QMD_OPENAI_BASE_URL="x"), mock.patch("special.pick", side_effect=[(["dringend"], "works"), (["dringend", "zusatz"], "works")]):
            self.assertEqual(special.find("Der Kessel ist kaputt."), ({"dringend": True, "zusatz": False}, "works"))
        with mock.patch.dict("os.environ", QMD_OPENAI_BASE_URL="x"), mock.patch("special.pick", return_value=None):
            self.assertEqual(special.find("Ein Verein kauft Bälle."), ({"kaeufer": True}, None))  # the model is down

    def test_direct_award_needs_no_other_procedure(self):
        found = {"gelegenheit": True, "kaeufer": True}
        for question, keys in (("Darf die Stadt einen Lieferauftrag um 100 000 Euro direkt vergeben, die Firma ist in Konkurs?", ["kaeufer"]),
                               ("Darf die Stadt einen Lieferauftrag um 170 000 Euro direkt vergeben, die Firma ist in Konkurs?", ["gelegenheit", "kaeufer"]),
                               ("Verhandlungsverfahren der Stadt um 100 000 Euro für eine Lieferung aus einem Konkurs?", ["gelegenheit", "kaeufer"])):
            self.assertEqual(list(special.needed(question, found, rules.decide(question))), keys, question)

    def test_overlooked_provision(self):
        hits = special.documents_for(dict.fromkeys(["nureiner"], True), "services", False, datetime.date(2026, 12, 28))
        self.assertIn("§ 37 Abs. 1 Z 3", special.overlooked("Zulässig nach § 37 Abs. 1 Z 4 BVergG 2018.", hits))
        self.assertEqual(special.overlooked("Zulässig nach **§ 37 Abs. 1 Z 3** BVergG 2018.", hits), "")
        self.assertEqual(special.overlooked("Irgendetwas", [{"file": "§ 1", "body": ""}]), "")

    def test_decision_beforehand(self):
        hits = special.documents_for(dict.fromkeys(["dringend", "tochter"], True), "works", False, datetime.date(2026, 12, 28))
        with mock.patch("quick.choose_both", return_value=(0, 0.97)) as choice:
            special.judge("Ein Sturm hat das Dach abgedeckt.", hits)
        self.assertEqual(choice.call_count, 1)  # in-house awards have several conditions and stay open
        self.assertIn("Der Sachverhalt fällt darunter", special.prompt_note(hits))
        with mock.patch("quick.choose_both", return_value=(1, 0.9)):
            self.assertIn("§ 35 Abs. 1 Z 4", special.unfollowed("?", "Ergebnis: Nein.", hits))
        with mock.patch("quick.choose_both", return_value=(0, 0.9)):
            self.assertEqual(special.unfollowed("?", "Ergebnis: Ja.", hits), "")
            unsure = special.documents_for(dict.fromkeys(["dringend"], True), "works", False, datetime.date(2026, 12, 28))
            special.judge("?", unsure)
        self.assertNotIn("Vorprüfung", special.prompt_note(unsure))

    def test_exempt_contract_needs_no_contract_value(self):
        decided = decide("Miete um 5 000 Euro im Monat unbefristet, Direktvergabe?")
        self.assertIsNone(contradiction("Ergebnis: Nein, die Miete ist vom BVergG 2018 ausgenommen.", decided, None))
        self.assertEqual(contradiction("Ergebnis: Nein, das ist zu teuer.", decided, None), as_text(decided))


if __name__ == "__main__":
    unittest.main()
