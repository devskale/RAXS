"""Amounts checked by hand against the Bundesgesetzblatt (II 211/2018, 605/2020, 34/2023, 148/2023, 202/2023, 405/2023, 167/2025)."""
import datetime
import unittest

from amounts import section
from period import period
from rules import decide, limits, limits_text

D = datetime.date


class PeriodTest(unittest.TestCase):
    def test_dates_in_questions(self):
        today = D.today()
        for text, expected in (
            ("Bauauftrag 2019", (D(2019, 1, 1), D(2019, 12, 31))), ("im Februar 2026", (D(2026, 2, 1), D(2026, 2, 28))),
            ("eingeleitet am 28.2.2026", (D(2026, 2, 28),) * 2), ("am 1. März 2026", (D(2026, 3, 1),) * 2), ("2026-03-01", (D(2026, 3, 1),) * 2),
            ("vor dem 1.3.2026", (D(2026, 2, 28),) * 2), ("nach dem 28. Februar 2026", (D(2026, 3, 1),) * 2), ("bis Ende 2025", (D(2025, 12, 31),) * 2),
            ("Verfahren im Dezember 2025 eingeleitet, Zuschlag im April 2026", (D(2025, 12, 1), D(2025, 12, 31))),
            ("zwischen Februar und März 2026", (D(2026, 2, 1), D(2026, 3, 31))), ("02/2026", (D(2026, 2, 1), D(2026, 2, 28))), ("Anfang 2026", (D(2026, 1, 1), D(2026, 2, 28))), ("Grenze 2025 und heute", (D(2025, 1, 1), today)),
            ("2015", None), ("vor dem 21.8.2018", None), ("im Jahr 2018", (D(2018, 8, 21), D(2018, 12, 31))),
            ("BVergG 2018", (today, today)), ("Schwellenwerteverordnung 2023", (today, today)), ("2020 Euro", (today, today)),
            ("BGBl. II Nr. 167/2025", (today, today)), ("VwGH 2024 zur Direktvergabe", (today, today)), ("Was gilt?", (today, today))):
            self.assertEqual(period(text), expected, text)


class FormerWordingTest(unittest.TestCase):
    def test_limits_of_every_period(self):
        for day, direct, closed, announced_goods in (
            (D(2018, 8, 21), 100_000, 100_000, 130_000), (D(2022, 12, 31), 100_000, 100_000, 130_000), (D(2023, 1, 1), 50_000, 80_000, 130_000),
            (D(2023, 2, 6), 50_000, 80_000, 130_000), (D(2023, 2, 7), 100_000, 100_000, 130_000), (D(2025, 7, 21), 100_000, 100_000, 130_000),
            (D(2025, 7, 22), 143_000, 143_000, 143_000), (D(2026, 2, 28), 143_000, 143_000, 143_000)):
            found = limits(False, day)
            self.assertEqual((found["direct"]["works"], found["direct"]["goods"]), (direct, direct), day)
            self.assertEqual((found["closed"]["goods"], found["announced"]["goods"], found["announced"]["works"]), (closed, announced_goods, 500_000), day)
            self.assertEqual(found["closed"]["works"], 300_000 if D(2023, 1, 1) <= day <= D(2023, 2, 6) else 1_000_000, day)
            self.assertEqual((found["direct"]["annex16"], found["announced"]["annex16"]), (100_000, 150_000))
            sector = limits(True, day)
            self.assertEqual(sector["direct"]["goods"], 75_000 if direct == 50_000 else direct, day)
            self.assertEqual((sector["announced"]["goods"], sector["announced"]["works"], sector["direct"]["annex16"]), (200_000, 500_000, 150_000))
        now = limits(False, D(2026, 3, 1))
        self.assertEqual((now["direct"], now["announced"]["works"], now["closed"]), ({"works": 200_000, "goods": 140_000, "annex16": 200_000}, 2_000_000, {"works": 2_000_000}))

    def test_verdict_follows_the_start_of_the_procedure(self):
        def verdicts(q):
            return [r["direct_award"] for r in decide(q)]
        self.assertEqual(verdicts("Eine Gemeinde hat 2019 einen Bauauftrag um 150 000 Euro direkt vergeben, zulässig?"), [False])
        self.assertEqual(verdicts("Darf eine Gemeinde einen Bauauftrag um 150 000 Euro direkt vergeben?"), [True])
        for day, limit in (("28.2.2026", 143_000), ("1.3.2026", 140_000)):
            result = decide(f"Gemeinde, Lieferauftrag um 120 000 Euro, eingeleitet am {day}, Direktvergabe?")
            self.assertEqual([(r["direct_award"], r["direct_limit"]) for r in result], [(True, limit)])
        self.assertEqual(verdicts("Gemeinde, Lieferauftrag um 141 000 Euro im Februar 2026, Direktvergabe?"), [True])
        both = decide("Bauauftrag um 150 000 Euro einer Gemeinde aus 2026, Direktvergabe?")
        self.assertEqual([(r["direct_award"], r["condition"]) for r in both],
                         [(False, "Verfahren eingeleitet vom 1.1.2026 bis 28.2.2026"), (True, "Verfahren eingeleitet ab 1.3.2026")])
        self.assertEqual(decide("Bauauftrag um 150 000 Euro aus 2015, Direktvergabe?"), [])

    def test_source_and_text(self):
        self.assertIn("100 000 Euro [statt 50 000 nach der Schwellenwerteverordnung 2018] nicht erreicht", section("§ 46", D(2019, 5, 1)))
        self.assertNotIn("Anm.", section("§ 46", D(2023, 1, 15)))
        self.assertEqual(decide("Gemeinde, Bauauftrag um 90 000 Euro 2024, Direktvergabe?")[0]["direct_source"], "§ 46 Abs. 2 in Verbindung mit der Schwellenwerteverordnung 2023")
        self.assertEqual(limits_text("Wie hoch ist die Grenze der Direktvergabe?"), "")
        both = limits_text("Welcher Schwellenwert gilt 2026 für Lieferaufträge eines Bundesministeriums?").split("\n")
        self.assertEqual([("Bundesministerien 140 000 Euro (§ 12 Abs. 1 Z 1)" in line) for line in both], [True, True])
        self.assertEqual(limits_text("Wie hoch war die Grenze der Direktvergabe 2023?").count("eingeleitet"), 2)


if __name__ == "__main__":
    unittest.main()
