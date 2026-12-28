import datetime
import unittest

import land
import timespans
from frozen import FrozenTestCase

HITS = [{"file": "§ 354", "body": "(2) Anträge gemäß § 353 Abs. 1 sind binnen sechs Monaten ab dem Zeitpunkt einzubringen, in dem der Antragsteller vom Zuschlag bzw. vom Widerruf Kenntnis erlangt hat"}]


def late(question, hits=()):
    result = timespans.check(question, hits)
    return result and result["late"]


class AgeTest(FrozenTestCase):
    def test_two_dates(self):
        question = "Der Auszug darf bei der Angebotsöffnung am {} nicht älter als {} sein. Er ist vom {}. Verwendbar?"
        for opened, limit, issued, old in (("29.8.2024", "sechs Monate", "29.2.2024", False), ("29.8.2024", "sechs Monate", "28.2.2024", True),
                                           ("31.8.2026", "sechs Monate", "28.2.2026", False), ("15. Oktober 2026", "drei Monate", "14. Juli 2026", True),
                                           ("20.5.2026", "90 Tage", "19.2.2026", False), ("5.1.2026", "vier Wochen", "5.12.2025", True)):
            self.assertIs(late(question.format(opened, limit, issued)), old, (opened, issued))

        self.assertIs(late("Bei der Angebotsöffnung am 1.3.2026 nicht älter als 30 Tage. Sie wurde am 30.1.2026 ausgestellt."), False)

    def test_age_in_words(self):
        self.assertIs(late("Nachweise maximal 12 Monate alt. Vorgelegt wird einer, der ein Jahr alt ist."), False)
        self.assertIs(late("Verlangt: jünger als sechs Monate. Der Auszug ist sechs Monate alt."), True)
        self.assertIs(late("Nicht älter als ein Jahr. Vorgelegt wird ein 14 Monate alter Auszug."), True)
        self.assertIsNone(late("Höchstens zwei Monate alt. Der Auszug ist 60 Tage alt."))  # depends on the months

    def test_silent_if_not_clear(self):
        for question in ("Der Auszug ist acht Monate alt. Ein Höchstalter steht nicht in der Ausschreibung.",
                         "Angebotsöffnung am 15.10.2025, höchstens drei Monate alt. Die Bestätigung ist vom 5.8.2024, signiert am 20.10.2025.",
                         "Angebotsöffnung am 15.10.2025, nicht älter als drei Monate. Die Bestätigung ist vom 21.10.2025.",
                         "Angebotsöffnung am 31.2.2026, nicht älter als drei Monate, vom 1.1.2026."):
            self.assertIsNone(late(question), question)


class DeclarationTest(FrozenTestCase):
    def test_time_since_knowledge(self):
        for question, expected in (("Ich habe vor sieben Monaten vom Zuschlag erfahren. Kann ich noch eine Feststellung beantragen?", True),
                                   ("Seit fünf Monaten wissen wir vom Zuschlag. Feststellungsantrag?", False),
                                   ("Vor sechs Monaten vom Zuschlag erfahren. Feststellungsantrag?", None),
                                   ("Vor 26 Wochen vom Zuschlag erfahren. Feststellungsantrag?", None),
                                   ("Vor sieben Monaten kam der Zuschlag, erfahren haben wir es vor zwei Wochen. Feststellungsantrag?", None),
                                   ("Vor sieben Monaten vom Zuschlag erfahren. Nachprüfungsantrag?", None)):
            self.assertIs(late(question, HITS), expected, question)
        self.assertIsNone(late("Ich habe vor sieben Monaten vom Zuschlag erfahren. Feststellungsantrag?"))  # no provision found

    def test_source_is_named(self):
        self.assertIn("(§ 354 Abs. 2 BVergG 2018)", timespans.check("Vor sieben Monaten vom Zuschlag erfahren. Feststellungsantrag?", HITS)["text"])

    @unittest.skipUnless(land.sections(), "corpus/land missing")
    def test_state_laws_word_it_alike(self):
        self.assertEqual({land.sections()[n]["state"] for n in land.sections() if timespans.DECLARATION.search(land.text_of(n))},
                         {"Burgenland", "Kärnten", "Niederösterreich", "Oberösterreich", "Salzburg", "Tirol", "Wien"})

    @unittest.skipUnless(land.sections(), "corpus/land missing")
    def test_state_law_without_planning(self):
        self.assertEqual(land.wanted("Die Stadt Wien hat den Zuschlag erteilt. Können wir das noch feststellen lassen?"), ["Wien"])

    @unittest.skipUnless(land.sections(), "corpus/land missing")
    def test_section_without_absatz(self):
        for name, cited in (("Oö. VergRSG 2006 § 13", "(§ 13 Oö. VergRSG 2006)"), ("WVRG 2020 § 29", "(§ 29 Abs. 2 WVRG 2020)")):
            entry = land.sections()[name]
            hit = {"file": name, "state": entry["state"], "law": entry["short"], "section": entry["section"], "body": land.text_of(name)}
            self.assertIn(cited, timespans.check("Vor sieben Monaten vom Zuschlag erfahren. Feststellungsantrag?", [hit])["text"])

    def test_dates(self):
        question = "Vom Zuschlag haben wir am 14.1.2026 erfahren, den Feststellungsantrag haben wir am {} eingebracht."
        self.assertIs(late(question.format("14.7.2026"), HITS), False)
        self.assertIs(late(question.format("3.8.2026"), HITS), True)
        self.assertIsNone(late(question.format("16.7.2026"), HITS))  # the last day can be a holiday
        self.assertIs(late("Am 14.1.2026 haben wir vom Zuschlag erfahren. Geht eine Feststellung?", HITS), True)


class ContradictionTest(unittest.TestCase):
    def test_answers(self):
        old, fine = ({"kind": "age", "late": late, "text": "x"} for late in (True, False))
        over, open_ = ({"kind": "declaration", "late": late, "text": "x"} for late in (True, False))
        for text, question, result, wrong in (
                ("**Ergebnis: Nein**, sie ist zu alt.", "Verwendbar?", fine, True), ("**Ergebnis: Ja**, sie ist nicht zu alt.", "Verwendbar?", fine, False),
                ("Ergebnis: Nein, er ist nicht zu alt.", "Ist er zu alt?", fine, False), ("Ergebnis: Ja, er ist zu alt.", "Ist er zu alt?", old, False),
                ("Ergebnis: Ja, verwendbar.", "Verwendbar?", old, True), ("Ergebnis: Ja, er muss nachreichen, das Dokument ist zu alt.", "Muss er nachreichen?", old, False),
                ("**Ergebnis: Ja, die Sechsmonatsfrist ist gewahrt.**", "Geht das noch?", over, True), ("Ergebnis: Nein, verspätet.", "Geht das noch?", over, False),
                ("Ergebnis: Ja, der Antrag ist verspätet.", "Ist er verspätet?", over, False), ("Ergebnis: Nein, die Frist ist abgelaufen.", "Geht das noch?", open_, True),
                ("Ergebnis: Ja, noch rechtzeitig.", "Geht das noch?", open_, False),
                ("Ergebnis: Nein, reicht nicht. Sie ist 91 Tage alt und übersteigt das Höchstalter.", "Reicht das?", fine, True),
                ("Er ist somit älter als sechs Monate. Ergebnis: Nein, er passt nicht.", "Passt er?", fine, True),
                ("Er ist nicht älter als sechs Monate. Ergebnis: Nein, wegen des Rückstands.", "Alles in Ordnung?", fine, False),
                ("Sie ist nicht zu alt. Ergebnis: Nein, wegen des Rückstands nicht.", "Alles in Ordnung?", fine, False)):
            self.assertEqual(bool(timespans.contradiction(text, question, result)), wrong, (text, question))


class ShiftTest(unittest.TestCase):
    def test_short_months(self):
        self.assertEqual(timespans.shift(datetime.date(2026, 8, 31), -6), datetime.date(2026, 2, 28))
        self.assertEqual(timespans.shift(datetime.date(2025, 12, 15), 2), datetime.date(2026, 2, 15))


if __name__ == "__main__":
    unittest.main()
