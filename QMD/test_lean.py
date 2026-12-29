import json
import os
import subprocess
import unittest
from unittest import mock

import ask
import lean

QUESTION = ("Offenes Verfahren, eingeleitet am 2.6.2026, Angebotsöffnung am 14.7.2026. Nachweise dürfen höchstens sechs Monate alt sein. "
            "Vorgelegt wird ein Firmenbuchauszug vom 14.1.2026. Ist er verwendbar?")
FACTS = {"kind": "companyRegister", "procedure": "open", "initiatedOn": "2026-06-02", "eventOn": "2026-07-14", "laterOn": None, "issued": "2026-01-14", "limitMonths": 6,
         "limitOn": None, "checkedOn": None, "awardOn": None, "covers": "unknown", "newest": "unknown", "accurate": "unknown"}
SENTENCE = "Der Nachweis vom 14.1.2026 ist nach seinem Datum verwendbar. Maßgeblicher Tag: 14.7.2026."


def result(sentence=SENTENCE, status="certain", alternatives=(), ok=True):
    return {"ok": ok, "sentence": sentence, "case": {"finding": {"status": status}}, "alternatives": list(alternatives), "citations": ["§ 79 Abs. 1 Z 1 BVergG 2018", "§ 376 Abs. 6 Z 5 lit. a BVergG 2018"],
            "warnings": []}


class FactsTest(unittest.TestCase):
    """Only facts the question states may reach the program."""

    def test_right_facts_pass(self):
        self.assertEqual(lean.fits(QUESTION, FACTS), FACTS)

    def test_misread_facts_are_refused(self):
        for wrong in ({"issued": "2026-01-15"}, {"issued": None}, {"eventOn": None}, {"issued": "14.1.2026"}, {"issued": 5}, {"kind": "criminalRecord"}, {"limitMonths": None}, {"limitMonths": 3},
                      {"awardOn": "2026-09-01"}):
            self.assertIsNone(lean.fits(QUESTION, FACTS | wrong), wrong)

    def test_a_day_left_out_is_refused(self):
        self.assertIsNone(lean.fits(QUESTION + " Zuschlag ist am 1.9.2026.", FACTS))
        self.assertEqual(lean.fits(QUESTION + " Zuschlag ist am 1.9.2026.", FACTS | {"awardOn": "2026-09-01"})["awardOn"], "2026-09-01")

    def test_highest_age_must_be_one_the_program_can_count(self):
        for words in ("höchstens 180 Tage alt", "jünger als sechs Monate"):
            self.assertIsNone(lean.fits(QUESTION.replace("höchstens sechs Monate alt", words), FACTS), words)
        self.assertIsNotNone(lean.fits(QUESTION.replace("sechs Monate", "ein Jahr"), FACTS | {"limitMonths": 12}))

    def test_authority_extract_is_no_proof_of_the_bidder(self):
        """Measured: "Auskunft … nach § 35 LSD-BG zur Befugnis" was read as a proof of the Befugnis, and the sentence was wrong but sounded certain."""
        question = "Offenes Verfahren, eingeleitet am 2.6.2026, Angebotsöffnung am 14.7.2026. Unsere Auskunft nach § 35 LSD-BG zur Befugnis ist vom 2.2.2026. Verwendbar?"
        facts = FACTS | {"issued": "2026-02-02", "limitMonths": None}
        self.assertIsNone(lean.fits(question, facts | {"kind": "authorization"}))
        self.assertIsNotNone(lean.fits(question, facts | {"kind": "wageRecord"}))

    def test_state_nobody_mentioned_is_unknown(self):
        self.assertEqual(lean.fits(QUESTION, FACTS | {"newest": "yes", "covers": "no"}), FACTS)
        self.assertEqual(lean.fits(QUESTION + " Es gibt einen neueren.", FACTS | {"newest": "no"})["newest"], "no")

    def test_statement_about_the_day_must_not_be_overlooked(self):
        question = QUESTION + " Über den Tag der Angebotsöffnung sagt er nichts."
        self.assertIsNone(lean.fits(question, FACTS))
        self.assertEqual(lean.fits(question, FACTS | {"covers": "no"})["covers"], "no")

    def test_assumed_procedure_is_shown_as_such(self):
        self.assertNotIn("angenommen", lean.premises(QUESTION, FACTS))
        self.assertIn("offenes Verfahren (angenommen", lean.premises(QUESTION.replace("Offenes Verfahren", "Verfahren"), FACTS))

    def test_start_of_the_procedure(self):
        monthly = QUESTION.replace("am 2.6.2026", "im Juni 2026")
        self.assertEqual(lean.fits(monthly, FACTS | {"initiatedOn": "2026-06-01"})["initiatedOn"], "2026-06-01")
        unnamed = lean.fits(QUESTION.replace(", eingeleitet am 2.6.2026", ""), FACTS)
        self.assertIsNone(unnamed["initiatedOn"])
        self.assertEqual([c["initiatedOn"] for c in lean.variants(unnamed)], ["2026-02-28", "2026-07-14"])
        self.assertEqual([c["initiatedOn"] for c in lean.variants(unnamed | {"eventOn": "2025-07-14"})], ["2025-07-14"])


class FindTest(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {"QMD_LEAN": "legal-demo"})
        patch.start()
        self.addCleanup(patch.stop)

    def find(self, results, facts=FACTS, question=QUESTION):
        done = subprocess.CompletedProcess([], 0, results if isinstance(results, str) else json.dumps({"results": results}), "")
        with mock.patch.object(lean, "chat_json", return_value={"asked": True, "certificates": 1, **facts}), mock.patch.object(lean.subprocess, "run", return_value=done) as run:
            return lean.find(question), run

    def test_sentence_is_taken_over_unchanged_with_its_premises(self):
        found, run = self.find([result()])
        self.assertTrue(found["text"].startswith(f"**{SENTENCE}**"))
        for part in ("Firmenbuchauszug und GISA-Auskunft, ausgestellt am 14.1.2026", "offenes Verfahren, eingeleitet am 2.6.2026", "Angebotsöffnung am 14.7.2026", "6 Monate", "nicht juristisch geprüft"):
            self.assertIn(part, found["text"])
        self.assertEqual(json.loads(run.call_args.kwargs["input"]), [FACTS])  # days and codes, not the question

    def test_month_of_the_start_is_not_shown_as_a_day(self):
        found, _ = self.find([result()], FACTS | {"initiatedOn": "2026-06-01"}, QUESTION.replace("am 2.6.2026", "im Juni 2026"))
        self.assertIn("eingeleitet im 6/2026", found["text"])

    def test_no_result_without_a_clear_one(self):
        unnamed = QUESTION.replace(", eingeleitet am 2.6.2026", "")
        self.assertIsNone(self.find([result(status="open")])[0])  # a fact is missing
        self.assertIsNotNone(self.find([result(status="open", alternatives=[{"conditions": [{"question": "counting"}]}])])[0])  # the law leaves it open
        self.assertIsNone(self.find([result(status="open", alternatives=[{"conditions": [{"question": "newest"}]}])])[0])
        self.assertIsNone(self.find([result(ok=False)])[0])
        self.assertIsNone(self.find([result(), result("Anders.")], question=unnamed)[0])  # old and new law differ
        self.assertIn("Tag der Einleitung nicht genannt", self.find([result(), result()], question=unnamed)[0]["text"])

    def test_other_subject_or_several_certificates(self):
        for other in ({"asked": False}, {"certificates": 2}, {"kind": None}, {"procedure": "unbekannt"}):
            self.assertIsNone(self.find([result()], FACTS | other)[0], other)

    def test_program_away(self):
        for broken in ("", "{}", '{"results": []}'):
            self.assertRaises(OSError, self.find, broken)
        with mock.patch.dict(os.environ, {"QMD_LEAN": "/gibt/es/nicht"}):
            self.assertRaises(OSError, lean.run, [FACTS])

    def test_other_questions_cost_nothing(self):
        with mock.patch.object(lean, "chat_json", side_effect=AssertionError):
            for question in ("Wie lange ist die Stillhaltefrist?", QUESTION.replace("Offenes Verfahren", "Offenes Verfahren eines Sektorenauftraggebers"),
                             QUESTION.split("Nachweise")[0] + "Der Firmenbuchauszug vom 3.3.2026 nennt einen anderen Geschäftsführer. Ist das Angebot auszuscheiden?",
                             "Zuschlag am 1.9.2026, Antrag am 5.9.2026: rechtzeitig?"):
                self.assertIsNone(lean.find(question))
            with mock.patch.dict(os.environ, {"QMD_LEAN": ""}):
                self.assertIsNone(lean.find(QUESTION))


class AnswerTest(unittest.TestCase):
    PROVEN = {"sentence": SENTENCE, "text": f"**{SENTENCE}**\n\n", "citations": ["§ 79 Abs. 1 Z 1 BVergG 2018", "§ 376 Abs. 6 Z 5 lit. a BVergG 2018"], "facts": FACTS}

    def test_answer_opens_with_the_sentence(self):
        with mock.patch.object(ask, "chat", return_value={"content": "Maßgeblich ist die Angebotsöffnung."}) as chat, mock.patch.object(ask, "doubts", return_value=[]):
            text = ask.answer(QUESTION, [], "", proven=self.PROVEN)
            self.assertEqual(text, f"**{SENTENCE}**\n\nMaßgeblich ist die Angebotsöffnung.")
            prompt = chat.call_args.args[0][0]["content"]
            self.assertIn("Schreibe nur die Erklärung dazu", prompt)
            ask.answer(QUESTION, [], "")
            self.assertNotIn("Schreibe nur die Erklärung dazu", chat.call_args.args[0][0]["content"])

    def test_sections_for_the_documents(self):
        self.assertEqual(lean.sections(self.PROVEN), ["§ 79"])
        self.assertEqual(lean.sections(None), [])


if __name__ == "__main__":
    unittest.main()
