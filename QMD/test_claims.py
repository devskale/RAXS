import unittest
from unittest import mock

import ask
import claims
import land
import rules

HITS = [ask.law_document("§ 12"), ask.law_document("§ 46")]


class ClaimsTest(unittest.TestCase):
    def test_statements(self):
        found = claims.statements("## Prüfung nach § 46\n\nDie Grenze steht in § 46 Abs. 2 Z 2 BVergG 2018. Das gilt z. B. für die Reinigung von Schulen. "
                                  "Der Wert liegt **unter** dem Schwellenwert [1].\n")
        self.assertEqual(found, ["Die Grenze steht in § 46 Abs. 2 Z 2 BVergG 2018", "Der Wert liegt unter dem Schwellenwert [1]."])

    def test_evidence_is_complete_or_missing(self):
        self.assertEqual(claims.evidence("Der Wert liegt unter dem Schwellenwert [1].", HITS), [0])
        self.assertEqual(claims.evidence("Unzulässig nach § 46 Abs. 2 [1].", HITS), [1])
        self.assertEqual(claims.evidence("Unzulässig nach § 46 Abs. 2 und § 47.", HITS), [])

    @unittest.skipUnless(land.sections(), "corpus/land missing")
    def test_state_law_is_not_taken_for_the_same_number_of_the_federal_law(self):
        state = {"file": "WVRG 2020 § 19 Fristen", "state": "Wien", "law": "WVRG 2020", "section": "§ 19", "body": ""}
        hits = [ask.law_document("§ 19"), state]
        for claim, expected in (("Zehn Tage nach § 19 Abs. 1 WVRG 2020.", [1]), ("Zehn Tage [2] § 19 Abs. 1.", [1]), ("Gleichbehandlung nach § 19 Abs. 1 BVergG 2018.", [0]),
                                ("Zehn Tage nach § 19 Abs. 1.", []), ("Zehn Tage nach § 20 WVRG 2020.", [])):
            self.assertEqual(claims.evidence(claim, hits), expected, claim)
        self.assertEqual(claims.evidence("Zehn Tage nach § 19 WVRG 2020.", [hits[0]]), [])

    def test_wrong_statements_of_both_readings(self):
        text = "Die Grenze steht in § 46 Abs. 2 Z 2.\nDer Schwellenwert steht in § 12 Abs. 1.\nDie Direktvergabe ist nach § 46 zulässig."
        first, _, last = claims.statements(text)

        def model(said):
            return mock.patch.object(claims, "chat", side_effect=lambda messages, task: {"content": said(messages[0]["content"])})
        # numbers belong to the order of each reading
        with model(lambda prompt: "FALSCH 1: Grund" if f"1. {first}" in prompt else "FALSCH 1: Grund\nFALSCH 9: gibt es nicht"):
            self.assertEqual(claims.doubtful("?", text, HITS, ["zwölf", "sechsundvierzig"], ""), [first, last])
        with model(lambda prompt: "KEINE"):
            self.assertEqual(claims.doubtful("?", text, HITS, ["zwölf", "sechsundvierzig"], ""), [])
        with mock.patch.object(claims, "chat", side_effect=OSError):
            self.assertEqual(claims.doubtful("?", text, HITS, ["zwölf", "sechsundvierzig"], ""), [])

    def test_direct_award_note(self):
        decided = rules.decide("Die Gemeinde beauftragt eine Reinigungsfirma um 150 000 Euro, direkt vergeben?")
        self.assertIn("nicht zulässig (Liefer- oder Dienstleistungsauftrag: unter 140 000 Euro, § 46 Abs. 2 Z 2)", rules.direct_award_note("Ergebnis: Nein, ein Dienstleistungsauftrag.", decided))
        self.assertEqual(rules.direct_award_note("Direktvergabe nur unter 140 000 Euro.", decided), "")
        self.assertEqual(rules.direct_award_note("Text", []), "")
        self.assertEqual(rules.direct_award_note("Ergebnis: Ja, für besondere Dienstleistungsaufträge gilt eine höhere Grenze.", decided), "")
        self.assertEqual(rules.direct_award_note("Ergebnis: Das ist ein Bauauftrag.", decided), "")  # another kind than the rule assumes

    def test_no_note_for_an_exempt_contract(self):
        hit = HITS[0] | {"special": [{"key": "anwalt", "fits": True}]}
        question = "Darf die Stadt die Dienstleistung des Anwalts um 150 000 Euro direkt vergeben?"
        self.assertEqual(ask.remarks(question, [hit], "", "Ergebnis: Ja, ausgenommen."), "")
        self.assertIn("nicht zulässig", ask.remarks(question, HITS, "", "Ergebnis: unklar."))


if __name__ == "__main__":
    unittest.main()
