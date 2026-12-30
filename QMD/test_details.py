import unittest
from unittest import mock

import details
import gateway
import rules
from frozen import FrozenTestCase
from rules import decide


def answer(*roles: str, buyers: int = 1, similar: str = "nein", close: str = "") -> dict:
    return {"rollen": {str(i): r for i, r in enumerate(roles, 1)}, "auftraggeber": buyers, "gleichartig": similar, "nahestehend": close}


class DetailsTest(FrozenTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(details.KNOWN.clear)
        details.KNOWN.clear()

    def read(self, question: str, *said: dict) -> str:
        with mock.patch.object(gateway, "chat_json", side_effect=list(said) * (3 - len(said))):
            details.learn(question, rules.amounts_in(question))
        return question

    def value(self, question: str) -> set[float]:
        return {r["value"] for r in decide(question)}

    def test_only_a_reading_that_fits_counts(self):
        question = "Darf die Gemeinde Laptops um 90 000 Euro direkt vergeben?"
        for said in ([answer("preis", "teil")], [answer("unbekannt")], [answer("preis", buyers="2")], [answer("preis"), answer("teil")], [{}]):
            self.assertEqual(details.known(self.read(question, *said)), {}, said)
        with mock.patch.object(gateway, "chat_json", side_effect=ConnectionError):
            details.learn(question, [90_000.0])
        self.assertEqual(self.value(question), {90_000})  # the words decide as before
        self.assertEqual(details.known(self.read(question, answer("preis")))["roles"], [("preis", 90_000.0)])

    def test_joint_purchase(self):
        question = "Wir und zwei umliegende Orte schaffen zusammen Schulbänke an, jede Gemeinde zahlt 55 000 Euro. Reicht eine Direktvergabe?"
        self.assertEqual(self.value(self.read(question, answer("je_auftraggeber", buyers=3))), {165_000})
        details.KNOWN.clear()
        self.assertEqual(self.value(self.read(question, answer("je_auftraggeber", buyers=7))), set())  # no such number in the question

    def test_running_costs(self):
        question = self.read("Die Stadt schafft eine Telefonanlage um 125 000 Euro an, der Hersteller verlangt für Updates jedes Jahr 6 000 Euro, Vertrag auf drei Jahre. Direkt beauftragen?", answer("preis", "pro_jahr"))
        self.assertEqual(self.value(question), {143_000})
        question = self.read("Unsere Stadt kauft Tablets um 100 000 Euro und lässt sie um 50 000 Euro mehrere Jahre betreuen. Reicht eine Direktvergabe?", answer("preis", "pro_jahr"))
        self.assertEqual(rules.running_note(question), "")  # nothing says that it is paid every year
        question = self.read("Die Stadt schafft eine Telefonanlage um 125 000 Euro an, für Updates kommen jedes Jahr 16 000 Euro dazu. Direkt beauftragen?", answer("preis", "pro_jahr"))
        self.assertEqual(self.value(question), set())
        self.assertIn("= 141 000 Euro: Direktvergabe nicht zulässig", rules.running_note(question))

    def test_earlier_purchase(self):
        question = "Im Frühjahr haben wir als Gemeinde bereits Tablets für die Volksschule besorgt, 85 000 Euro. Im Herbst brauchen wir nochmals welche um 70 000 Euro. Geht das wieder direkt?"
        note = rules.again_note(self.read(question, answer("frueher", "preis", similar="ja")))
        self.assertIn("= 155 000 Euro, Direktvergabe nicht zulässig", note)
        self.assertIn("70 000 Euro, Direktvergabe zulässig", note)
        question = self.read("Letztes Jahr hat die Gemeinde die Schule um 190 000 Euro saniert, heuer will sie Laptops um 90 000 Euro kaufen. Darf sie direkt vergeben?", answer("frueher", "preis"))
        self.assertEqual((self.value(question), rules.again_note(question)), ({90_000}, ""))

    def test_old_thing_given_back(self):
        question = "Der Händler nimmt unseren alten Traktor um 25 000 Euro zurück, der neue steht mit 150 000 Euro in der Liste. Darf die Gemeinde direkt kaufen?"
        self.assertEqual(self.value(self.read(question, answer("altes_stueck", "preis"))), {150_000})
        question = "Für das neue Feuerwehrauto legen wir als Gemeinde 110 000 Euro hin und geben das alte im Wert von 20 000 Euro her. Direktvergabe?"
        self.assertEqual(self.value(self.read(question, answer("preis", "altes_stueck"))), set())  # may be the price or what is paid on top
        details.KNOWN.clear()
        self.assertEqual(self.value(self.read(question, answer("aufzahlung", "altes_stueck"))), {130_000})

    def test_part_of_a_project(self):
        question = self.read("Beim Schulneubau um insgesamt 9 Millionen Euro will die Stadt das Gewerk Bodenleger um 120 000 Euro gesondert vergeben. Direktvergabe?", answer("gesamtvorhaben", "teil"))
        self.assertIn("Ausnahme für kleine Lose (§ 14 Abs. 3)", rules.single_lot_note(question))
        self.assertIn("§ 14", rules.required_sections(question))

    def test_conflict_of_interest(self):
        question = "Der Amtsleiter hat Anteile an der IT-Firma, bei der die Gemeinde Server um 70 000 Euro kaufen will. Direktvergabe?"
        self.assertFalse(rules.conflict_of_interest(question))
        self.assertTrue(rules.conflict_of_interest(self.read(question, answer("preis", close="Amtsleiter"))))
        self.assertIn("§ 26", rules.required_sections(question))
        question = "Der Chef der Möbelfirma, die uns als Gemeinde um 48 000 Euro beliefern soll, heißt zufällig wie unser Bürgermeister, verwandt sind sie nicht. Direkt vergeben?"
        self.assertFalse(rules.conflict_of_interest(self.read(question, answer("preis", close="Bürgermeister"))))
        self.assertFalse(rules.conflict_of_interest("Darf die Gemeinde die Firma Huber beauftragen? Der Chef ist nicht mit dem Bürgermeister verwandt."))
        self.assertTrue(rules.conflict_of_interest("Darf die Gemeinde die Firma des Bürgermeisters beauftragen? Der Chef ist mit ihm nicht verwandt, sie gehört ihm."))
        question = "Eine Pflegeheim-GmbH gehört dem Land. Kann sie Betten um 200 000 Euro direkt kaufen?"
        for said in ("Land", "dem Land", "Bürgermeister"):  # an authority, or not in the question
            details.KNOWN.clear()
            self.assertFalse(rules.conflict_of_interest(self.read(question, answer("preis", close=said))), said)


if __name__ == "__main__":
    unittest.main()
