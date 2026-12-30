import datetime
import unittest
from unittest import mock

import amounts
import ask
import land
import rules

from citations import find_citations
from frozen import TODAY, FrozenTestCase
from rules import amounts_in, as_text, contract_value, day_of, decide, limits, required_sections


def result(question, sectors=None):
    return [(r["condition"][:28], r["above_threshold"], r["direct_award"], r["announced_award"]) for r in decide(question, sectors)]


class RulesTest(FrozenTestCase):
    """2026 amounts, so every question names the year."""

    def test_old_thing_traded_in(self):
        def value(question):
            return {r["value"] for r in rules.decide(question + " Direktvergabe durch die Gemeinde im Mai 2026?")}
        self.assertEqual(value("Wir tauschen den alten Bagger gegen einen neuen und zahlen 130 000 Euro drauf, der alte ist 40 000 Euro wert."), {170000})
        self.assertFalse(any(r["direct_award"] for r in rules.decide("Die Gemeinde tauscht im Mai 2026 den alten Bagger und zahlt 130 000 Euro drauf, der alte ist 40 000 Euro wert. Direktvergabe?")))
        self.assertEqual(value("Der neue Bagger kostet 150 000 Euro, der alte wird um 40 000 Euro in Zahlung genommen."), {150000})
        self.assertEqual(value("Wir tauschen den alten Bagger gegen einen neuen und zahlen 130 000 Euro drauf."), set())  # value of the old one unknown
        self.assertEqual(value("Der Austausch der Computer kostet 90 000 Euro."), {90000})

    def test_one_small_lot(self):
        def note(question):
            return rules.single_lot_note(question + " Darf die Stadt es im Mai 2026 direkt vergeben?")
        goods = note("Das Projekt kostet 1 Million Euro, davon ist ein Los für Möbel 70 000 Euro wert.")
        for part in ("höchstens 200 000 Euro", "unter 80 000 Euro", "§ 15 Abs. 4", "Unter dieser Bedingung Direktvergabe zulässig"):
            self.assertIn(part, goods)
        self.assertIn("nicht kleiner als 80 000 Euro", note("Das Projekt kostet 1 Million Euro, davon ist ein Los für Möbel 80 000 Euro wert."))
        self.assertIn("mehr als 20 %", note("Das Projekt kostet 300 000 Euro, davon ist ein Los für Möbel 70 000 Euro wert."))
        self.assertIn("1 200 000 Euro", note("Ein Bauvorhaben kostet insgesamt 6 Millionen Euro, das Los Malerarbeiten 90 000 Euro."))
        self.assertIn("§ 14 Abs. 4", note("Ein Bauvorhaben kostet insgesamt 2 Millionen Euro, das Los Malerarbeiten 90 000 Euro."))
        self.assertEqual(note("Zwei Lose zu 90 000 Euro und 80 000 Euro."), "")

    def test_several_authorities_buy_together(self):
        def value(question):
            return {r["value"] for r in decide(question + " Direktvergabe im Mai 2026?")}
        self.assertEqual(value("Die Gemeinde will zwei Nachbargemeinden gemeinsam mit ihr Möbel um je 60 000 Euro einkaufen lassen."), {180_000})
        self.assertEqual(value("Drei Gemeinden kaufen gemeinsam Möbel um je 60 000 Euro."), {180_000})
        self.assertEqual(value("Unsere Gemeinde kauft gemeinsam mit zwei anderen Gemeinden Laptops um jeweils 40 000 Euro."), {120_000})
        self.assertEqual(value("Zwei Gemeinden kaufen gemeinsam 100 Laptops um je 1 500 Euro."), {150_000})  # the price of one laptop
        self.assertEqual(value("Vier Gemeinden bestellen miteinander Streusplitt, auf jede entfallen 30 000 Euro."), {120_000})
        self.assertEqual(value("Drei Gemeinden kaufen unabhängig voneinander jeweils einen Rasenmäher um 50 000 Euro."), {50_000})
        for open_question in ("Vier Gemeinden bestellen Streusplitt bei einem Händler, auf jede entfallen 30 000 Euro.", "Mehrere Gemeinden kaufen gemeinsam Möbel um je 60 000 Euro.", "Zwei Gemeinden kaufen gemeinsam 3 Jahre lang Reinigung um je 20 000 Euro pro Jahr.",
                              "Zwei Gemeinden kaufen Möbel um je 90 000 Euro, jede für sich."):
            self.assertEqual(value(open_question), set(), open_question)

    def test_yearly_costs_after_a_purchase(self):
        def note(question):
            return rules.running_note(question + " Darf die Stadt im Mai 2026 direkt vergeben?")
        for question in ("Software um 130 000 Euro, danach fallen 20 000 Euro Wartung pro Jahr an.", "Software um 130 000 Euro und jährlich 20 000 Euro Wartung."):
            self.assertIn("= 150 000 Euro: Direktvergabe nicht zulässig, ganz gleich wie viele Jahre", note(question))
            self.assertIn("zählen nur 130 000 Euro: Direktvergabe zulässig", note(question))
            self.assertLessEqual({"§ 13", "§ 46"}, set(required_sections(question + " Direktvergabe?")))
        self.assertIn("weniger als 40 000 Euro ausmachen", note("Software um 100 000 Euro, die jährliche Wartung kostet 5 000 Euro."))
        for question, total in (("Software um 100 000 Euro mit monatlich 1 000 Euro Support für 3 Jahre.", 136_000), ("Software um 100 000 Euro und jährlich 5 000 Euro Wartung, unbefristet.", 120_000),
                                ("Kehrmaschine um 128 000 Euro und einen fünfjährigen Servicevertrag dazu um 4 000 Euro pro Jahr.", 148_000)):
            self.assertEqual({r["value"] for r in decide(question + " Direktvergabe im Mai 2026?")}, {total}, question)
            self.assertEqual(note(question), "")  # the duration is known, so there is one value
        earlier = "Die Stadt hat 2024 eine Software gekauft und zahlt seither 20 000 Euro Wartung pro Jahr. Jetzt will sie Bildschirme um 130 000 Euro kaufen. Direktvergabe?"
        self.assertEqual((rules.running_note(earlier), decide(earlier)), ("", []))  # the maintenance belongs to the earlier purchase
        for question in ("Software um 20 000 Euro pro Jahr und Wartung um 5 000 Euro pro Jahr.", "Möbel um 90 000 Euro.", "Wartung um 20 000 Euro pro Jahr."):
            self.assertEqual(note(question), "", question)

    def test_threshold_for_deadlines(self):
        question = "Wie lange muss die Angebotsfrist bei einem Bauauftrag der Gemeinde um {} Millionen Euro im Mai 2026 mindestens sein?"
        self.assertIn("nicht erreicht, also Unterschwellenbereich", rules.area_note(question.format(3)))
        self.assertIn("ist erreicht, also Oberschwellenbereich", rules.area_note(question.format(6)))
        self.assertEqual(required_sections(question.format(3)), ["§ 12", "§ 76"])
        self.assertEqual(required_sections(question.format(6)), ["§ 12", "§ 71"])
        self.assertIn("§ 247", required_sections(question.format(3), True))
        for other in ("Wie lange muss die Angebotsfrist mindestens sein?", "Darf die Gemeinde Möbel um 90 000 Euro direkt vergeben?"):
            self.assertEqual(rules.area_note(other), "", other)
        for name, title, area in (("§ 70", "Teilnahmeantragsfrist", "Ober"), ("§ 71", "Angebotsfrist", "Ober"), ("§ 75", "Teilnahmeantragsfrist", "Unter"), ("§ 76", "Angebotsfrist", "Unter"),
                                  ("§ 242", "Teilnahmeantragsfrist", "Ober"), ("§ 243", "Angebotsfrist", "Ober"), ("§ 247", "Fristen", "Unter")):
            self.assertRegex(rules.section(name), rf"{title}[^>]*>[^\n]*{area}schwellenbereich", name)

    def test_verdict_answers_the_question(self):
        beside = rules.verdict_beside_question
        may = "Darf eine Gemeinde ein bestehendes Gebäude um 190 000 Euro kaufen, ohne auszuschreiben?"
        self.assertIn("„Ja“", beside(may, "**Ergebnis:** Nein, die Gemeinde muss kein Vergabeverfahren durchführen."))
        self.assertIn("„Ja“", beside("Die Gemeinde lässt umbauen. Direkt vergeben?", "Ergebnis: Nein, es ist kein Vergabeverfahren durchzuführen."))
        for question, text in ((may, "Ergebnis: Ja, sie muss kein Vergabeverfahren durchführen."), (may, "Ergebnis: Nein, die Direktvergabe ist nicht zulässig. Ein Verfahren ist nötig."),
                               (may, "Ergebnis: Nein, sie darf nicht ohne Vergabeverfahren kaufen, eine Ausschreibung ist nötig."),
                               ("Muss die Gemeinde ausschreiben?", "Ergebnis: Nein, sie muss kein Vergabeverfahren durchführen.")):
            self.assertIsNone(beside(question, text), text)

    def test_second_purchase(self):
        question = "Wir haben als Gemeinde heuer schon Büromöbel um 90 000 Euro gekauft und wollen {} noch einmal dieselben um {} Euro. Direkt vergeben?"
        note = rules.again_note(question.format("im Mai 2026", "90 000"))
        self.assertIn("90 000 Euro + 90 000 Euro = 180 000 Euro, Direktvergabe nicht zulässig", note)
        self.assertIn("zählt nur sein Wert: 90 000 Euro, Direktvergabe zulässig", note)
        self.assertIn("§ 15 Abs. 2", note)
        self.assertIn("„Nein, wenn …; ja, wenn …“", note)
        self.assertIn("= 120 000 Euro, Direktvergabe zulässig", rules.again_note(question.format("im Mai 2026", "30 000")))
        self.assertNotIn("Nein, wenn", rules.again_note(question.format("im Mai 2026", "30 000")))
        self.assertLessEqual({"§ 13", "§ 15", "§ 46"}, set(required_sections(question.format("im Mai 2026", "90 000"))))
        later = rules.again_note("Die Stadt hat im Februar 2025 Möbel um 90 000 Euro gekauft und will jetzt weitere um 90 000 Euro. Direktvergabe?")
        self.assertIn("Grenze unter 140 000 Euro", later)  # the law of today, not that of the earlier purchase
        works = rules.again_note("Die Stadt hat den Umbau der Schule um 150 000 Euro vergeben und will im Mai 2026 noch weitere Bauarbeiten um 80 000 Euro direkt vergeben. Geht das?")
        self.assertIn("= 230 000 Euro, Direktvergabe nicht zulässig", works)
        self.assertNotIn("regelmäßig", works)
        for other in ("Die Stadt hat Möbel um 90 000 Euro gekauft. War die Direktvergabe zulässig?",
                      "Die Stadt hat einen Vertrag um 90 000 Euro vergeben und will ihn jetzt um 20 000 Euro erweitern. Direktvergabe?"):
            self.assertEqual(rules.again_note(other), "", other)

    def test_contract_became_dearer_after_the_award(self):
        question = "Unsere Bauleistung war um 180 000 Euro direkt vergeben, jetzt kostet sie wegen Mehrarbeiten {} Euro. War die Direktvergabe trotzdem zulässig?"
        note = rules.extra_note(question.format("260 000"))
        for part in ("nicht der spätere Preis", "§ 13 Abs. 3", "Mehrpreis 80 000 Euro, das sind 44 %", "15 %, hier 27 000 Euro (§ 365 Abs. 3 Z 1): überschritten"):
            self.assertIn(part, note)
        self.assertIn("15 %, hier 27 000 Euro (§ 365 Abs. 3 Z 1): eingehalten", rules.extra_note(question.format("207 000")))
        self.assertIn("überschritten", rules.extra_note(question.format("207 001")))
        self.assertLessEqual({"§ 13", "§ 46", "§ 365"}, set(required_sections(question.format("260 000"))))
        for added in ("Wir haben einen Bauauftrag um 180 000 Euro direkt vergeben. Dürfen wir jetzt Mehrarbeiten um 80 000 Euro einfach dazu beauftragen?",
                      "Direktvergabe um 180 000 Euro an den Baumeister, dann kamen Nachträge um 80 000 Euro dazu. Erlaubt?"):
            self.assertIn("kostet mit den Änderungen 260 000 Euro", rules.extra_note(added), added)
            self.assertEqual((decide(added), rules.again_note(added)), ([], ""), added)
        self.assertIn("10 %, hier 9 000 Euro", rules.extra_note("Die Stadt hat einen Reinigungsvertrag um 90 000 Euro vergeben und will ihn jetzt um 20 000 Euro erweitern. Direktvergabe?"))
        self.assertIn("Schon der vergebene Preis", rules.extra_note("Der Bauauftrag wurde um 220 000 Euro direkt vergeben, am Ende waren es 260 000 Euro. War das zulässig?"))
        for other in ("Der Bauauftrag wurde nach einem offenen Verfahren um 3 Millionen Euro vergeben, wegen Mehrarbeiten kostet er jetzt 4 Millionen Euro. Zulässig?",
                      "Ein Bauauftrag wurde auf 190 000 Euro geschätzt, das Angebot kommt mit 215 000 Euro herein. Darf die Gemeinde trotzdem direkt vergeben?",
                      "Wir haben Möbel um 90 000 Euro gekauft und wollen jetzt noch weitere um 60 000 Euro. Direktvergabe?",
                      "Wir haben die Planung um 60 000 Euro direkt vergeben und wollen jetzt die Bauarbeiten um 150 000 Euro direkt vergeben. Geht das?"):
            self.assertEqual(rules.extra_note(other), "", other)

    def test_other_procedures(self):
        note = rules.other_procedures_note
        for question in ("Darf die Stadt im Mai 2026 Möbel um 180 000 Euro direkt vergeben?", "Wir haben im Mai 2026 Möbel um 90 000 Euro gekauft und wollen jetzt noch weitere um 60 000 Euro. Direktvergabe?"):
            self.assertIn("nur bei Bauaufträgen unter 2 000 000 Euro zulässig (§ 43), bei Liefer- und Dienstleistungsaufträgen nie", note(question), question)
        self.assertRegex(note("Durfte die Stadt am 10. Februar 2025 Möbel um 180 000 Euro direkt vergeben?"), r"bei Bauaufträgen unter 1 000 000 Euro und bei Liefer- und Dienstleistungsaufträgen unter [\d ]+ Euro")
        for question in ("Darf die Stadt im Mai 2026 Möbel um 90 000 Euro direkt vergeben?", "Was ist ein Bauauftrag?", "Darf ein Sektorenauftraggeber im Mai 2026 Möbel um 180 000 Euro direkt vergeben?"):
            self.assertEqual(note(question), "", question)

    def test_conflict_of_interest(self):
        for question in ("Auftrag direkt an die Firma des Bürgermeisters vergeben?", "Auftrag an die Firma der Frau des Bürgermeisters?", "Die Tischlerei gehört dem Bruder unseres Amtsleiters.",
                         "Der Bieter ist mit dem Bürgermeister verwandt.", "An der Firma ist ein Gemeinderat beteiligt."):
            self.assertIn("§ 26", required_sections(question), question)
            self.assertIn("§ 199", rules.conflict_note(question, True))
        for question in ("Darf der Bürgermeister allein die Sanierung vergeben oder braucht er den Gemeinderat?", "Darf die Tochter der Gemeinde beauftragt werden?",
                         "Darf ein Betrieb von der Gemeinde beauftragt werden?", "Unser Bürgermeister will ein Wirtshaus erwerben."):
            self.assertEqual(rules.conflict_note(question), "", question)
        for name in ("§ 26", "§ 199"):
            self.assertIn("Vermeidung von Interessenkonflikten", rules.section(name))

    def test_english_words(self):
        self.assertIn("(unless, below)", ask.correction("Frage", [], "", "Nein, unless der Wert ist below 5 000 Euro.") or "")
        self.assertIsNone(ask.correction("Frage", [], "", "Die IT des AIT Austrian Institute of Technology ist also still ausgenommen, Open-House-Modell inklusive."))
        self.assertIsNone(ask.correction("Was heißt „without prejudice“?", [], "", "Without prejudice heißt unbeschadet."))
        self.assertIsNone(ask.correction("Frage", [{"file": "Anl. 9", "body": "Registrar of the Companies"}], "", "Im Register „the Companies“."))

    def test_amount_of_an_earlier_purchase(self):
        for question in ("Die Gemeinde hat Laptops um 135 000 Euro direkt gekauft und will jetzt vom selben Händler noch Zubehör dazu. Darf sie das direkt vergeben?",
                         "Wir haben Laptops um 135 000 Euro gekauft. Jetzt brauchen wir Monitore. Direkt vergeben?",
                         "Die Stadt hat Möbel um 100 000 Euro beschafft und möchte weitere Möbel kaufen. Direktvergabe?"):
            self.assertEqual(rules.decide(question), [], question)
            self.assertLessEqual({"§ 13", "§ 46"}, set(rules.required_sections(question)), question)
        note = rules.earlier_note("Die Gemeinde hat im Mai 2026 Laptops um 135 000 Euro gekauft und braucht jetzt noch Zubehör. Direkt vergeben?")
        self.assertIn("weniger als 5 000 Euro", note)
        self.assertIn("genau 5 000 Euro sind schon zu viel", note)
        self.assertIn("weniger als 140 000 Euro", note)
        self.assertIn("schon ohne den neuen Kauf", rules.earlier_note("Die Gemeinde hat im Mai 2026 Laptops um 150 000 Euro gekauft und braucht jetzt noch Zubehör. Direkt vergeben?"))
        for question in ("Eine Stadt hat im Mai 2026 einen Bauauftrag um 150 000 Euro direkt vergeben. War das zulässig?",
                         "Die Stadt hat im Mai 2026 Möbel um 150 000 Euro direkt vergeben. Können wir jetzt noch etwas dagegen tun?"):
            self.assertEqual({r["value"] for r in rules.decide(question)}, {150000}, question)
            self.assertEqual(rules.earlier_note(question), "", question)

    def test_authority_decides_threshold_not_direct_award(self):
        self.assertEqual(result("Ministerium, Dienstleistungsauftrag über 150 000 Euro ausschreiben, Mai 2026"), [("Auftraggeber in Anhang III g", True, False, False)])
        self.assertEqual(result("Eine Stadt vergibt im Mai 2026 Reinigung um 150.000 €"), [("Auftraggeber nicht in Anhang", False, False, False)])
        self.assertEqual(len(result("Lieferauftrag über 150 000 Euro im Mai 2026 vergeben")), 2)

    def test_limits_are_exclusive_except_annex_16(self):
        self.assertFalse(decide("Bauauftrag um 200 000 Euro direkt vergeben, Mai 2026")[0]["direct_award"])
        self.assertTrue(decide("Bauauftrag um 199 999 Euro direkt vergeben, Mai 2026")[0]["direct_award"])
        self.assertTrue(decide("Besondere Dienstleistung um 200 000 Euro direkt vergeben, Mai 2026")[0]["direct_award"])
        self.assertTrue(decide("Bauauftrag um 5 404 000 Euro ausschreiben, Mai 2026")[0]["above_threshold"])

    def test_sectors_and_years(self):
        self.assertEqual(result("Lieferungen um 190 000 Euro direkt vergeben, Mai 2026", True), [("", False, False, True)])
        self.assertEqual(limits(False, datetime.date(2024, 5, 1))["threshold"]["works"], 5_538_000)
        self.assertEqual(limits(True, datetime.date(2026, 5, 1))["threshold"]["goods"], 432_000)

    def test_open_or_unrelated_questions(self):
        self.assertEqual(len(decide("Kinderbetreuung um 180 000 Euro einer Gemeinde direkt vergeben")), 2)  # maybe Anhang XVI
        self.assertEqual(len(decide("Auftrag über 150 000 Euro direkt vergeben")), 3)  # kind and authority unknown
        for question in ("Wie hoch ist die Gebühr bei einem Auftragswert von einer Million Euro?", "Gebühr für Vergabe um 500 000 Euro?",
                         "Wie lange ist die Stillhaltefrist?", "Ist 100 000 Euro oder 200 000 Euro die Grenze der Direktvergabe?"):
            self.assertEqual(decide(question), [])

    def test_single_lot_decides_below_the_threshold(self):
        lots, one = decide("Der Neubau wird in drei Aufträge zu je 190 000 Euro geteilt. Darf die Gemeinde jeden direkt vergeben?")
        self.assertEqual((lots["direct_award"], one["direct_award"], lots["value"]), (True, False, 570_000))
        self.assertIn("§ 14 Abs. 4", lots["condition"])
        self.assertIn("190 000 Euro ist größer als 50 000 Euro", as_text([lots]))
        above, = decide("Möbel um 240 000 Euro in zwei Aufträge zu je 120 000 Euro teilen und die Gemeinde vergibt direkt?")
        self.assertFalse(above["direct_award"])  # from the threshold on, the total counts for every lot
        for text, expected in (("Reinigung in zwei Losen zu 90 000 Euro und 80 000 Euro", [(90_000, 1), (80_000, 1)]), ("vier Gewerke, jedes um 180 000 Euro", [(180_000, 4)]),
                               ("Laptops in zwei Losen zu je 130 000 Euro", [(130_000, 2)]), ("3000000 Lose zu je 5 000 Euro", [(5_000, 3_000_000)]), ("drei Lose um 300 000 Euro", []), ("Möbel um 90 000 Euro", [])):
            self.assertEqual(rules.lots_in(text), expected, text)
        for name in ("§ 14", "§ 15", "§ 16", "§ 187", "§ 188", "§ 189"):
            self.assertIn("im Unterschwellenbereich gilt als geschätzter Auftragswert der Wert des einzelnen Loses", rules.section(name))

    def test_kind_of_contract(self):
        kinds = lambda q: {r["contract"] for r in decide(q)}  # noqa: E731
        self.assertEqual(kinds("Bauaufsicht für den Schulbau der Gemeinde um 155 000 Euro direkt vergeben?"), {"Liefer- oder Dienstleistungsauftrag"})
        self.assertEqual(len(kinds("Die Gemeinde lässt einen Boden liefern und verlegen, 145 000 Euro, direkt vergeben?")), 2)
        self.assertEqual(kinds("Bauarbeiten der Gemeinde um 155 000 Euro direkt vergeben?"), {"Bauauftrag"})

    def test_contract_value(self):
        for question, services, expected in (
                ("4 000 Euro im Monat, unbefristet", True, 192_000), ("2 500 Euro monatlich auf 36 Monate", False, 90_000),
                ("3 000 Euro pro Monat für fünf Jahre", True, 144_000), ("30 000 Euro pro Jahr, Laufzeit 3 Jahre", True, 90_000),
                ("160 000 Euro inklusive 20 Prozent Umsatzsteuer", False, 133_333), ("Im Mai 2026 Möbel um 90 000 Euro", False, 90_000),
                ("drei Laptops um insgesamt 4 000 Euro", False, 4_000), ("120 000 Euro abzüglich 3 % Skonto inkl. 20 % USt", False, 100_000),
                ("120 000 Euro inkl. 20%iger USt", False, 100_000), ("120 000 Euro brutto (20 %)", False, 100_000), ("100 000 Euro mit Option auf weitere 60 000 Euro", True, 160_000),
                ("240 000 Euro in zwei Aufträge zu je 120 000 Euro", False, 240_000), ("drei Aufträge zu je 50 000 Euro", False, 150_000),
                ("20 Laptops zu je 1 500 Euro", False, 30_000), ("Möbel um 100 000 Euro netto (120 000 Euro brutto)", False, 100_000),
                ("30 000 Euro jährlich auf 5 Jahre", True, 120_000), ("3 200 Euro im Monat ohne feste Vertragsdauer", False, 153_600)):
            self.assertEqual(int(contract_value(question, services)[0]), expected, question)
        for question in ("200 Laptops zu 1 500 Euro", "zwanzig Sessel um 300 Euro", "130 000 Euro abzüglich 3 % Skonto inkl. USt", "Laptops um 1 500 Euro pro Stück", "Beratung, 150 Euro pro Stunde", "4 000 Euro im Monat", "160 000 Euro inkl. USt", "gesamt 6 Millionen Euro, das Los 90 000 Euro", "Budget 300 000 Euro, geschätzt 130 000 Euro"):
            self.assertIsNone(contract_value(question, True), question)

    def test_contract_value_cites_the_right_part_of_the_law(self):
        for sectors, services, expected in ((False, True, "§ 16 Abs. 2 Z 2"), (False, False, "§ 15 Abs. 1 Z 3"),
                                            (True, True, "§ 189 Abs. 2 Z 2"), (True, False, "§ 188 Abs. 1 Z 3")):
            self.assertIn(expected, contract_value("4 000 Euro im Monat, unbefristet", services, sectors)[1])

    def test_year_in_a_law_name_is_not_a_date(self):
        today = TODAY
        for question in ("Direktvergabe nach § 46 BVergG 2018?", "Was sagt das Bundesvergabegesetz 2018?", "bvergg2018 direktvergabe", "BGBl. I Nr. 65/2018",
                         "Gilt das BVergGKonz 2018?", "Welche Grenze galt 2017?", "Kosten 2020 Euro"):
            self.assertEqual(day_of(question), today, question)
        self.assertEqual(day_of("Welche Schwelle galt 2024 nach dem BVergG 2018?").year, 2024)

    def test_vat_boundary_and_sale(self):
        self.assertTrue(decide("Büromaterial um 160 000 Euro inklusive 20 Prozent Umsatzsteuer, Gemeinde, direkt vergeben?")[0]["direct_award"])
        for value, expected in (("2 000 000", False), ("1 999 999", True)):
            self.assertEqual(decide(f"Bauauftrag um {value} Euro im nicht offenen Verfahren ohne vorherige Bekanntmachung?")[0]["closed_award"], expected)
        self.assertEqual(decide("Wir verkaufen ein Auto um 160 000 Euro, ausschreiben?"), [])

    def test_three_offers(self):
        for value, wanted in (("45 000", "nicht bemühen (45 000 Euro ist kleiner als 50 000 Euro"), ("50 000", "nicht bemühen (50 000 Euro ist gleich"), ("50 001", "Direktvergabe bemühen (50 001 Euro ist größer als")):
            self.assertIn(wanted, as_text(decide(f"Darf die Gemeinde Möbel um {value} Euro direkt vergeben?")))
        self.assertNotIn("Um drei Angebote", as_text(decide("Darf die Gemeinde Möbel um 150 000 Euro direkt vergeben?")))

    def test_annex16_limits_when_the_kind_is_open(self):
        found = decide("Darf die Gemeinde die Verpflegung der Schüler um 280 000 Euro mit Bekanntmachung direkt vergeben?")
        self.assertEqual([r["announced_award"] for r in found if "Anhang XVI" in r["contract"]], [True])
        self.assertTrue(any("nicht in Anhang XVI" in r["condition"] for r in found))

    def test_procedure_for_works_only(self):
        self.assertIn("nur für Bauaufträge, § 43", as_text(decide("Welche Verfahren kommen für eine Dienstleistung der Stadt um 180 000 Euro in Betracht?")))
        self.assertNotIn("nur für Bauaufträge", as_text(decide("Welche Verfahren kommen für einen Bauauftrag der Stadt um 180 000 Euro in Betracht?")))

    def test_required_sections(self):
        for question, sectors, expected in (
                ("Reinigung um 20 000 Euro pro Jahr auf sechs Jahre direkt vergeben?", False, ["§ 16", "§ 46"]), ("Bauvorhaben, Los Malerarbeiten direkt vergeben?", False, ["§ 14"]),
                ("Bauvorhaben, Los Malerarbeiten direkt vergeben?", True, ["§ 187"]), ("Gebühr für einen Nachprüfungsantrag?", False, ["§ 327", "§ 343"]),
                ("Wie lange ist die Stillhaltefrist?", False, [])):
            self.assertEqual(required_sections(question, sectors), expected, question)

    def test_ways_to_write_amounts(self):
        for text in ("150k", "150 Tsd. Euro", "hundertfünfzigtausend Euro", "150.000 €", "0,15 Mio. Euro", "150 000 EUR", "einhundertfünfzigtausend Euro"):
            self.assertEqual(amounts_in(text), [150_000], text)
        for text in ("150.000,00 Euro", "150 000,00 Euro", "150’000 Euro", "150\u202f000 Euro", "150.000,- Euro", "150.000,-- €", "150.000.- Euro", "150 000 Euros",
                     "€ 150.000", "EUR 150.000,00", "€ 0,15 Mio.", "150 T€", "150 TEUR", "€ 150k"):
            self.assertEqual(amounts_in(text), [150_000], text)
        self.assertEqual(amounts_in("139.999,99 Euro, 1.500.000,50 € und zwei Millionen Euro"), [139_999.99, 1_500_000.5, 2_000_000])
        self.assertEqual(amounts_in("200 000 Euro 3 Lose, ab 1.3.2026 140 000 Euro"), [200_000, 140_000])
        for text in ("150,000 Euro", "Kosten in Euro 2026", "Euro 1.3.2026", "250,000.00 Euro"):  # unclear or no amount: never half a number
            self.assertEqual(amounts_in(text), [], text)

    def test_cents_decide(self):
        for text, allowed in (("250.000,00 Euro", False), ("€ 250.000", False), ("199.999,99 Euro", True), ("200.000,00 Euro", False)):
            self.assertEqual([r["direct_award"] for r in decide(f"Darf eine Gemeinde einen Bauauftrag um {text} direkt vergeben?")], [allowed], text)
        self.assertIn("199 999,99 Euro ist", rules.as_text(decide("Bauauftrag um 199.999,99 Euro direkt vergeben?")))
        for text in ("0 Euro", "0,00 Euro", "weniger als 200 000 Euro"):
            self.assertEqual(decide(f"Bauauftrag um {text} direkt vergeben?"), [], text)
        self.assertEqual(contract_value("EUR 100.000 netto (€ 120.000 brutto)", False)[0], 100_000)

    def test_range_is_decided_at_both_ends(self):
        for text in ("zwischen 135 000 und 145 000 Euro", "135.000 bis 145.000 Euro", "€ 135.000 – € 145.000"):
            found = decide(f"Gemeinde, Lieferauftrag um {text}, Direktvergabe?")
            self.assertEqual([(r["value"], r["direct_award"], "Ende der Spanne" in r["condition"]) for r in found], [(135_000, True, True), (145_000, False, True)], text)
        self.assertEqual([r["value"] for r in decide("Bauauftrag 2 - 150 000 Euro, Direktvergabe?")], [150_000])

    def test_changed_law_is_reported_not_guessed(self):
        caches = (rules.problem, rules.limits, rules.history)
        def forget():
            for f in caches:
                f.cache_clear()
        self.addCleanup(forget)
        original = amounts.section
        def renumbered(name, day=None):
            return original(name, day).replace("(2)", "(2neu)") if name == "§ 46" else original(name, day)
        forget()
        with mock.patch("rules.section", renumbered):
            self.assertIn("§ 46 Abs. 2", rules.problem())
            question = "Bauauftrag um 150 000 Euro direkt vergeben?"
            self.assertEqual(decide(question), [])
            self.assertIn("Betragsprüfung ist ausgefallen", ask.build_prompt(question, [], ""))
            self.assertIsNone(ask.correction(question, [], "", "Ja."))
        forget()
        self.assertEqual(rules.problem(), "")

    def test_citation_keeps_item(self):
        self.assertEqual(find_citations("§ 46 Abs. 2 Z 1")[0], {"text": "§ 46 Abs. 2 Z 1", "section": "§ 46", "absatz": "2", "ziffer": "1"})


class DeadlineTest(FrozenTestCase):
    HITS = [{"file": "WVRG 2020 § 19 Fristen für Nichtigerklärungsanträge", "body": "binnen 10 Tagen einzubringen, per Post binnen 15 Tagen. bis spätestens 7 Tage vor Ablauf der Angebotsfrist"}]

    def late(self, question, hits=None):
        result = rules.deadline_check(question, hits or self.HITS)
        return result and result["late"]

    def test_days_before_the_end(self):
        self.assertIs(self.late("Kann man die Ausschreibung noch 5 Tage vor Ende der Angebotsfrist anfechten?"), True)
        self.assertIs(self.late("Kann man die Ausschreibung noch zwei Wochen vor Ablauf der Angebotsfrist anfechten?"), False)
        self.assertIs(self.late("7 Tage vor Ende der Angebotsfrist?"), False)

    def test_time_since_knowledge(self):
        self.assertIs(self.late("Vor drei Wochen habe ich von der Direktvergabe erfahren"), True)
        self.assertIs(self.late("Vor 3 Tagen habe ich davon erfahren"), False)
        self.assertIsNone(self.late("Vor 12 Tagen habe ich davon erfahren"))  # post or electronic decides
        self.assertIsNone(self.late("Vor drei Wochen habe ich die Ausschreibung erhalten"))
        self.assertIsNone(self.late("Vor drei Wochen erfahren", [{"file": self.HITS[0]["file"], "body": "binnen 10 Tagen; bis zur Zuschlagserteilung"}]))

    def test_contradiction(self):
        decided = rules.decide("Winterdienst um 20 000 Euro pro Jahr, Vertrag auf sechs Jahre. Geht das direkt?")
        self.assertIn("80 000", rules.contradiction("48 × 20 000 Euro = **960 000 Euro**, also nein.", decided, None))
        self.assertIsNone(rules.contradiction("Der Auftragswert beträgt **80 000 Euro**.", decided, None))
        late = {"late": True, "text": "zu spät"}
        self.assertEqual(rules.contradiction("**Ergebnis: Ja,** noch möglich", [], late), "zu spät")
        self.assertIsNone(rules.contradiction("**Ergebnis: Nein**, zu spät", [], late))


class DayOfTest(FrozenTestCase):
    def test_year_of_a_decision_is_not_the_year_of_the_contract(self):
        self.assertEqual(rules.day_of("Welche Schwellenwerte galten 2024?").year, 2024)
        self.assertEqual(rules.day_of("Wie hat der Verwaltungsgerichtshof 2024 zur Aufteilung entschieden?"), TODAY)


class DirectAwardVerdictTest(FrozenTestCase):
    def test_verdict_against_the_rule(self):
        decided = rules.decide("Darf eine Gemeinde die Architektenplanung für einen Schulbau um 180 000 Euro direkt vergeben?")
        self.assertTrue(rules.contradiction("**Ergebnis:** Ja, die Gemeinde darf die Planung um 180 000 Euro direkt vergeben.", decided, None))
        for text in ("**Ergebnis:** Nein, 180 000 Euro darf sie nicht direkt vergeben.", "Ergebnis: Ja, es muss ausgeschrieben werden, eine Direktvergabe ist nicht zulässig."):
            self.assertIsNone(rules.contradiction(text, decided, None))


class CorrectionTest(FrozenTestCase):
    def test_sector_case_answered_with_classic_rules(self):
        self.assertTrue(ask.uses_classic_rules("Die Laufzeit beträgt vier Jahre (§ 154 Abs. 4).\n*Hinweis:* Für Sektoren gilt § 315."))
        self.assertFalse(ask.uses_classic_rules("Acht Jahre (§ 315 Abs. 3).\n*Hinweis:* Sonst gilt § 154 Abs. 4."))

    @unittest.skipUnless(land.sections(), "corpus/land missing")
    def test_invented_state_section(self):
        hits = [{"file": "x", "state": "Wien", "law": "WVPVO 2020", "section": "§ 3", "title": "x", "body": ""}]
        self.assertIn("[1] = WVPVO 2020 § 3", ask.correction("Frage", hits, "", "25 % nach § 9 Abs. 1 WVPVO 2020") or "")
        self.assertIsNone(ask.correction("Frage", hits, "", "25 % nach § 3 Abs. 1 WVPVO 2020"))


class SecondCorrectionTest(FrozenTestCase):
    def test_source_number_is_not_the_section(self):
        import ask
        hits = [{"file": "x", "body": ""}, {"file": "Bgld. VergRSG § 20 Entscheidungsfristen", "state": "Burgenland", "law": "Bgld. VergRSG", "section": "§ 20", "body": "Anträge gemäß § 12 Abs. 1"}]
        self.assertEqual(ask.wrong_numbers("sechs Wochen [2] § 4 Abs. 1 Bgld. VergRSG", hits), ["Quelle [2] ist Bgld. VergRSG § 20, nicht § 4"])
        for fine in ("[2] § 20 Abs. 1", "[2] § 12 Abs. 1", "[1] § 4", "[2] § 327 BVergG 2018"):
            self.assertEqual(ask.wrong_numbers(fine, hits), [], fine)

    def test_year_of_decisions(self):
        import cases
        for question, year in (("Wie hat der Verwaltungsgerichtshof 2024 entschieden?", "2024"), ("Was sagt der VwGH zum BVergG 2018?", None),
                               ("Bauauftrag 2024 vergeben", None), ("Was steht in VwGH Ra 2021/04/0127 aus 2024?", None)):
            self.assertEqual(cases.asked_year(question), year, question)

    def test_kind_of_contract_is_named(self):
        import ask
        text = ask.correction("Darf eine Gemeinde die Architektenplanung für einen Schulbau um 180 000 Euro direkt vergeben?", [], "",
                              "Bauauftrag. **Ergebnis: Ja**, die Gemeinde darf sie im Wege der Direktvergabe vergeben.")
        self.assertIn("Der Auftrag ist: Liefer- oder Dienstleistungsauftrag", text or "")


class EveryMonthTest(FrozenTestCase):
    def test_open_end_in_other_words(self):
        value = lambda q: {r["value"] for r in decide(q)}  # noqa: E731
        for end in ("ein Ende ist nicht vereinbart", "ein Enddatum wurde nicht festgelegt", "es gibt keine Laufzeit", "unbefristet"):
            self.assertEqual(value(f"Für die Reinigung zahlt die Stadt jeden Monat 2 800 Euro, {end}. Direktvergabe?"), {134_400}, end)
        self.assertEqual(value("Für die Reinigung zahlt die Stadt jeden Monat 2 800 Euro. Direktvergabe?"), set())  # not 2 800 Euro in all
        self.assertEqual(value("Für die Reinigung zahlt die Stadt jedes Jahr 30 000 Euro, Vertrag auf drei Jahre. Direktvergabe?"), {90_000})
        self.assertEqual(value("Unsere Gemeinde kauft jedes Jahr Streusalz um 80 000 Euro. Darf sie direkt vergeben?"), {80_000})


if __name__ == "__main__":
    unittest.main()
