import unittest
from unittest import mock

import quick
from test_rules import FrozenTestCase


def sure(*, more=0, special=0, activity=5, p=1.0):
    """Stands in for the model: what it chooses for each of the three tasks."""
    choice = {quick.TOPIC_TASK: more, quick.PLAIN_TASK: special, quick.ACTIVITY_TASK: activity}
    return mock.patch.multiple(quick, read_amounts=lambda question: None, classify=mock.Mock(side_effect=lambda question, task, options: (choice[task], p)))


class QuickTest(FrozenTestCase):
    def text(self, question, sectors=None, **choices):
        with sure(**choices):
            found = quick.quick_answer(question, sectors)
        return found and found["text"]

    def test_verdict_and_conditions(self):
        text = self.text("Darf eine Gemeinde im Mai 2026 Laptops um 90 000 Euro direkt vergeben?")
        self.assertIn("Eine Direktvergabe ist zulässig.", text)
        self.assertIn("[1] § 46 Abs. 2 Z 2", text)
        self.assertIn("drei Angebote", text)
        self.assertNotIn("drei Angebote", self.text("Darf eine Gemeinde im Mai 2026 Laptops um 50 000 Euro direkt vergeben?"))
        self.assertNotIn("drei Angebote", self.text("Durfte eine Gemeinde im Mai 2024 Laptops um 90 000 Euro direkt vergeben?"))  # rule since 1.3.2026
        self.assertIn("geeignete Unternehmer bekannt", self.text("Bauauftrag um 1,8 Millionen Euro im Mai 2026, geht ein nicht offenes Verfahren ohne vorherige Bekanntmachung?"))

    def test_purpose_decides_about_sectors(self):
        question = "Darf die Stadt im Mai 2026 Ersatzteile für die Straßenbahn um 145 000 Euro direkt vergeben?"
        self.assertIn("§ 213", self.text(question, activity=1))
        self.assertIsNone(self.text(question))  # above the limit of § 46, see test_a_no_needs_an_explanation
        self.assertIn("§ 213", self.text(question, sectors=True))

    def test_silent_unless_everything_is_sure(self):
        question = "Darf eine Gemeinde im Mai 2026 Laptops um 90 000 Euro direkt vergeben?"
        for choices in ({"more": 1}, {"special": 1}, {"p": 0.7}):
            self.assertIsNone(self.text(question, **choices))
        for question in ("Wie hoch ist die Grenze, wenn die Gemeinde Laptops um 90 000 Euro direkt vergibt?", "Wie lange ist die Stillhaltefrist?",
                         "Darf man Möbel um 141 000 Euro direkt vergeben und wie viele Angebote braucht man?"):
            self.assertIsNone(self.text(question))

    def test_a_no_needs_an_explanation(self):
        self.assertIsNone(self.text("Straßenbau der Gemeinde um 230 000 Euro, Mai 2026: direkt vergeben?"))
        self.assertIn("nicht zulässig", self.text("Lieferauftrag einer Stadt um 160 000 Euro, Mai 2026: Direktvergabe mit vorheriger Bekanntmachung?"))

    def test_words_for_exemptions(self):
        for thing in ("Büroräume", "ein Grundstück", "die Dienstleistungskonzession", "ihre Tochterfirma", "drei Lose"):
            self.assertIsNone(self.text(f"Darf die Gemeinde im Mai 2026 Möbel und {thing} um 90 000 Euro direkt vergeben?"), thing)

    def test_words_for_an_earlier_purchase(self):
        for question in ("Die Gemeinde hat im Mai 2026 Laptops um 135 000 Euro direkt gekauft und will jetzt vom selben Händler noch Zubehör dazu. Darf sie das direkt vergeben?",
                         "Die Gemeinde hat im Mai 2026 Laptops um 135 000 Euro gekauft und braucht nun Monitore. Direkt vergeben?",
                         "Darf die Gemeinde im Mai 2026 weitere Laptops um 90 000 Euro direkt vergeben?",
                         "Darf die Gemeinde im Mai 2026 beim gleichen Händler Laptops um 90 000 Euro direkt kaufen?"):
            self.assertIsNone(self.text(question), question)
        self.assertIn("zulässig", self.text("Darf die Gemeinde im Mai 2026 Laptops samt Zubehör um 90 000 Euro direkt vergeben?"))

    def test_no_model_no_quick_answer(self):
        with mock.patch.object(quick, "read_amounts"), mock.patch.object(quick, "classify", side_effect=OSError):
            self.assertIsNone(quick.quick_answer("Darf eine Gemeinde im Mai 2026 Laptops um 90 000 Euro direkt vergeben?"))

    def test_both_orders_are_averaged(self):
        with mock.patch.object(quick, "choose", side_effect=lambda prompt, options: [0.9, 0.1] if options == ["a", "b"] else [0.3, 0.7]):
            choice, p = quick.choose_both("Frage", ["a", "b"])
        self.assertEqual(choice, 0)
        self.assertAlmostEqual(p, 0.8)


if __name__ == "__main__":
    unittest.main()
