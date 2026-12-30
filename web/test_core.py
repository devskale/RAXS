import datetime
import unittest
from unittest import mock

import core
from amounts import versions


def cited(text):
    return [c["section"] + (f"/{c['absatz']}" if c["absatz"] else "") for c in core.find_citations(text)]


class CitationTest(unittest.TestCase):
    def test_single_and_lists(self):
        self.assertEqual(cited("§ 46 Abs. 2 Z 1 und Anhang XVI, § 144 BVergG 2018"), ["§ 46/2", "Anl. 16", "§ 144"])
        self.assertEqual(cited("die §§ 4 Abs. 1, 5 bis 7, 20 Abs. 1 bis 4 und 9, 26 und 31 Abs. 11, 66"),
                         ["§ 4/1", "§ 5", "§ 6", "§ 7", "§ 20/1", "§ 26", "§ 31/11", "§ 66"])
        self.assertEqual(cited("§§ 342 Abs. 1, 350 Abs. 1 und 353 Abs. 1 und 2"), ["§ 342/1", "§ 350/1", "§ 353/1"])
        self.assertEqual(cited("§ 243 Abs. 1, 2 und 4 festgesetzt"), ["§ 243/1"])

    def test_other_laws_are_ignored(self):
        self.assertEqual(cited("§ 7 AVG, § 879 ABGB, § 100 Absatz 2 UGB, § 3 BVergGKonz 2018, § 153 des Strafgesetzbuches"), [])

    def test_keys(self):
        for name, expected in {"144": "§ 144", "§144": "§ 144", "Anhang XVI": "Anl. 16", "anhang iv": "Anl. 4", "Anl. 9": "Anl. 9"}.items():
            self.assertEqual(core.key(name), expected)
        self.assertRaises(KeyError, core.key, "../../etc/passwd")


class SearchTest(unittest.TestCase):
    """The index is not part of the repository, so the hits are given; texts, versions and references are real."""

    def search(self, section, absaetze, question="Frage", **options):
        hit = {"file": f"{section} {core.law()['sections'][section]['title']}", "absaetze": absaetze, "body": ""}
        with mock.patch.object(core, "retrieve", return_value=([hit], False)), mock.patch.object(core.cases, "documents", return_value=[]):
            result = core.search_law(question, **options)
        return result, result["results"][0]

    def test_wording_absaetze_and_references(self):
        _, r = self.search("§ 84", ["1", "99"])
        self.assertEqual(r["absaetze"], ["1"])
        self.assertIn("Anl. 10", [x["section"] for x in r["refers_to"]])

    def test_wording_of_the_day(self):
        name, old = next((n, v[-1]) for n, v in versions().items() if n in core.law()["sections"] and v)
        day = datetime.date.fromisoformat(old["to"])
        for result, r in (self.search(name, [], day=day), self.search(name, [], f"Einleitung am {day.day}.{day.month}.{day.year}")):
            self.assertEqual((result["on"], r["in_force_until"]), (old["to"], old["to"]))
            self.assertEqual(r["text"], core.text_in_force(name, day))
        self.assertNotIn("in_force_until", self.search(name, [])[1])


class QuickAnswerTest(unittest.TestCase):
    def test_fixed_text_passes_the_check(self):
        with mock.patch("quick.classify", side_effect=lambda question, task, options: (5 if len(options) == 6 else 0, 1.0)):
            result = core.ask_law("Darf eine Gemeinde Laptops um 90 000 Euro direkt vergeben?")
        self.assertTrue(result["quick"])
        self.assertTrue(result["citations"])
        self.assertNotIn("missing", [c["status"] for c in result["citations"]])


class LawTest(unittest.TestCase):
    def test_question_the_texts_do_not_cover(self):
        steps = {"queries": [], "covered": "nein", "missing": ["Steuer- und Abgabenrecht"], "fixed": "Dazu habe ich keinen Text."}
        with mock.patch.object(core, "retrieve_case", return_value=([], "", steps)) as search, mock.patch.object(core, "events", side_effect=AssertionError):
            result = core.ask_law("Wie hoch ist die Hundeabgabe?")
            self.assertFalse(search.call_args.kwargs["always"])
        self.assertEqual((result["answer"], result["covered"], result["missing"]), (steps["fixed"], False, steps["missing"]))

    def test_unusable_answer_is_written_again(self):
        def model(messages, _runs=[0]):  # noqa: B006
            _runs[0] += 1
            yield "content", "halb" if _runs[0] == 1 else "Ergebnis: ganz"
            if _runs[0] == 1:
                raise core.Unusable("loop")
            yield "finish", "stop"
        hit = {"file": "§ 2: Begriffe", "body": "Text", "section": "§ 2"}
        with (mock.patch.object(core, "events", model), mock.patch.object(core, "retrieve_case", return_value=([hit], False, {"queries": []})),
              mock.patch.object(core, "describe", return_value=[]), mock.patch.object(core, "check", return_value={}),
              mock.patch.object(core, "doubts", return_value=[]), mock.patch.object(core, "correction", return_value=None)):
            found = list(core.ask_events("Was ist ein Bieter?"))
        kinds = [e["type"] for e in found]
        self.assertLess(kinds.index("rewrite"), len(kinds) - 1)
        self.assertEqual([e["text"] for e in found if e["type"] == "text"][:2], ["halb", "Ergebnis: ganz"])
        self.assertTrue(found[-1]["complete"])

    def test_doubts_about_a_discarded_text_are_not_shown(self):
        corrections = iter([None, "falsch", "falsch"])
        with (mock.patch.object(core, "events", lambda messages: iter([("content", "Text"), ("finish", "stop")])),
              mock.patch.object(core, "retrieve_case", return_value=([], "", {"queries": []})), mock.patch.object(core, "check", return_value={}),
              mock.patch.object(core, "doubts", return_value=["Satz der ersten Fassung"]), mock.patch.object(core, "correction", side_effect=lambda *a: next(corrections))):
            self.assertEqual(core.ask_law("Was ist ein Bieter?")["doubtful"], [])

    def test_sentence_from_lean_stands_above_every_version(self):
        proven = {"sentence": "Er ist verwendbar.", "text": "**Er ist verwendbar.**\n\n", "citations": ["§ 79 Abs. 1 Z 1 BVergG 2018"], "facts": {}}
        replies = iter(["Erste Fassung.", "Zweite Fassung."])
        with (mock.patch.object(core, "events", lambda _: iter([("content", next(replies)), ("finish", "stop")])), mock.patch.object(core, "doubts", return_value=[]),
              mock.patch.object(core, "retrieve_case", return_value=([], "", {"queries": [], "lean": proven})), mock.patch.object(core, "correction", side_effect=["Falsch.", None])):
            result = core.ask_law("Ist er verwendbar?")
        self.assertEqual(result["answer"], "**Er ist verwendbar.**\n\nZweite Fassung.")
        self.assertEqual([(c["section"], c["absatz"], c["status"]) for c in result["citations"]], [("§ 79", "1", "ok")])

    def test_day_before_this_law(self):
        day = datetime.date(2015, 1, 1)
        self.assertRaises(core.TooOld, core.get_section, "§ 46", day)
        self.assertRaises(core.TooOld, core.search_law, "Direktvergabe", day=day)
        self.assertNotIn("wording_note", core.get_section("§ 46", datetime.date(2019, 1, 1)))
        self.assertNotIn("wording_note", core.get_section("§ 46"))

    def test_outline_holds_every_section_once(self):
        def leaves(node):
            return [node["section"]] if "section" in node else [s for c in node["children"] for s in leaves(c)]
        self.assertEqual(leaves(core.outline()), list(core.law()["sections"]))

    def test_section_has_current_amounts(self):
        text = " ".join(p["text"] for p in core.get_section("46")["paragraphs"])
        self.assertRegex(text, r"den in § 12 Abs\. 1 Z 1 genannten Betrag \[das sind \d{3} 000 Euro")

    def test_check_marks_wrong_paragraph_and_quote(self):
        hits = [{"file": "§ 144 Stillhaltefrist und Zuschlagserteilung", "body": ""}]
        result = core.check("§ 144 Abs. 1, § 144 Abs. 9, § 999. „auf elektronischem Weg 10 Tage“, „auf elektronischem Weg 12 Tage“", hits)
        self.assertEqual([c["status"] for c in result["citations"]], ["ok", "missing", "missing"])
        self.assertEqual([q["status"] for q in result["quotes"]], ["ok", "missing"])

    def test_wrong_item_is_found(self):
        hits = [{"file": "§ 213 Direktvergabe", "body": ""}]
        wrong = core.check("Lieferungen unter **150 000 Euro** (§ 213 Abs. 2 Z 1)", hits)["citations"][0]
        self.assertEqual((wrong["status"], wrong["hint"]), ("wrong_item", "Z 2"))
        for text in ("Lieferungen unter 150 000 Euro (§ 213 Abs. 2 Z 2)", "Bau 200 000 Euro (§ 213 Abs. 2 Z 1), sonst 150 000 Euro (§ 213 Abs. 2 Z 2)"):
            self.assertEqual({c["status"] for c in core.check(text, hits)["citations"]}, {"ok"})
        self.assertEqual(core.check("§ 213 Abs. 2 Z 7", hits)["citations"][0]["status"], "wrong_item")

    def test_check_accepts_sections_named_in_the_context(self):
        hits = [{"file": "§ 144 Stillhaltefrist und Zuschlagserteilung", "body": ""}]
        self.assertEqual(core.check("§ 185 Abs. 1", hits)["citations"][0]["status"], "missing")
        self.assertEqual(core.check("§ 185 Abs. 1", hits, "§ 185 Abs. 1 (Sektorenauftraggeber): ...")["citations"][0]["status"], "mentioned")

    def test_every_section_is_readable_and_references_exist(self):
        for name in core.law()["sections"]:
            self.assertTrue(core.get_section(name)["paragraphs"])
            core.get_references(name)
        self.assertIn("§ 151", [r["section"] for r in core.get_references("46")["referred_to_by"]])


@unittest.skipUnless(core.notes.by_id(), "corpus/notes missing")
class NoteTest(unittest.TestCase):
    def test_every_note_can_be_opened(self):
        for name, d in core.notes.by_id().items():
            page = core.get_section(name)
            self.assertTrue(page["paragraphs"])
            self.assertLessEqual({c["section"] for c in core.section_citations(name)}, set(d["sections"]))
            self.assertLessEqual({r["section"] for r in core.get_references(name)["refers_to"]}, set(d["sections"]))  # some are repealed by now

    def test_note_over_the_api(self):
        import server
        self.assertEqual(server.api_section("EB2018-46-1")["section"], "Erläuterungen 2018 zu § 46")

    def test_note_is_no_statute(self):
        name = "EB2018-46-1"
        hit = {"file": "Erläuterungen 2018 zu § 46", "note": name, "title": "", "date": "2018-03-21", "ris_url": "x", "changed": ["§ 46"], "body": core.notes.text_of(core.notes.by_id()[name])}
        self.assertFalse(core.describe([hit])[0]["law"])
        self.assertEqual(core.check("[1] § 46 Abs. 1", [hit])["citations"][0]["status"], "missing")  # the section itself was not supplied


@unittest.skipUnless(core.readings.by_id(), "corpus/readings missing")
class ReadingTest(unittest.TestCase):
    def test_every_reading_opens_and_says_it_is_not_reviewed(self):
        for name, d in core.readings.by_id().items():
            page = core.get_section(name)
            self.assertIs(page["reviewed"], False)
            self.assertFalse([p for p in page["paragraphs"] if "**" in p["text"] or p["text"].startswith("|")])
            core.get_references(name)
            core.section_citations(name)
            hit = {"file": "Auslegung", "reading": name, "title": d["title"], "url": d["url"], "body": core.readings.text_of(d)}
            self.assertIs(core.describe([hit])[0]["reviewed"], False)


@unittest.skipUnless(core.acts.sections(), "corpus/bverggkonz_2018 or corpus/bverggvs_2012 missing")
class OtherFederalLawTest(unittest.TestCase):
    def test_every_section_opens(self):
        for name in core.acts.sections():
            page = core.get_section(name)
            self.assertTrue(page["paragraphs"] and page["ris_url"])
        self.assertEqual([len(core.outline(act)["children"]) > 2 for act in core.acts.ACTS], [True, True])

    def test_former_wording(self):
        page = core.get_section("BVergGVS 2012 § 32", datetime.date(2025, 6, 1))
        self.assertIn("75 000 Euro", " ".join(p["text"] for p in page["paragraphs"]))
        self.assertEqual(page["in_force_until"], "2026-02-27")

    def test_a_bare_section_means_the_same_law(self):
        cited = {c["section"] for c in core.section_citations("BVergGKonz 2018 § 25")}
        self.assertIn("BVergGKonz 2018 § 22", cited)
        self.assertFalse([s for s in cited if s.startswith("§")])
        self.assertIn("BVergGKonz 2018 § 22", [r["section"] for r in core.get_references("BVergGKonz 2018 § 25")["refers_to"]])

    def test_citations_of_both_laws_are_kept_apart(self):
        hits = [core.acts.hit("BVergGKonz 2018 § 22", datetime.date.today()), {"file": "§ 9 Ausgenommene Vergabeverfahren", "body": core.law()["sections"]["§ 9"]["raw"]}]
        got = core.check("Bekannt zu machen (§ 22 Abs. 2 BVergGKonz 2018, [1] § 22 Abs. 99). Ausgenommen: § 9 Abs. 1 Z 2 BVergG 2018. Vgl. § 50 Abs. 1 BVergGKonz 2018.", hits)["citations"]
        self.assertEqual({(c["section"], c["absatz"], c["status"]) for c in got},
                         {("BVergGKonz 2018 § 22", "2", "ok"), ("BVergGKonz 2018 § 22", "99", "missing"), ("§ 9", "1", "ok"), ("BVergGKonz 2018 § 50", "1", "missing")})
        self.assertEqual(core.describe(hits)[0]["section"], "BVergGKonz 2018 § 22")


@unittest.skipUnless(core.land.sections(), "corpus/land missing")
class StateLawTest(unittest.TestCase):
    def test_same_number_in_both_laws_is_kept_apart(self):
        hits = [{"file": "§ 19 x", "body": ""}, {"file": "x", "state": "Wien", "law": "WVRG 2020", "section": "§ 19", "title": "x", "body": ""}]
        text = "Die Frist beträgt 10 Tage (§ 19 Abs. 1 WVRG 2020, [2] § 19 Abs. 99). Schwellenwerte: § 19 Abs. 1 BVergG 2018. § 24 K-VergRG 2018."
        got = [(c["section"], c["absatz"], c["status"]) for c in core.check(text, hits)["citations"]]
        self.assertEqual(got, [("WVRG 2020 § 19", "1", "ok"), ("WVRG 2020 § 19", "99", "missing"), ("K-VergRG 2018 § 24", None, "missing"), ("§ 19", "1", "ok")])

    def test_wrong_source_is_found(self):
        hits = [{"file": "x", "state": "Vorarlberg", "law": "Vlbg. VNG", "section": s, "title": "x", "body": b} for s, b in (("§ 1", "Geltung"), ("§ 7", "Fristen, siehe § 4"))]
        got = core.check("Zehn Tage [2] § 1 Abs. 1 Vlbg. VNG. Gilt für Gemeinden [1] § 1 Vlbg. VNG.", hits)["citations"]
        self.assertEqual([(c["status"], c.get("hint")) for c in got], [("wrong_source", "§ 7"), ("ok", None)])

    @unittest.skipUnless(core.cases.by_id(), "corpus/cases missing")
    def test_court_decisions(self):
        hit = next(d for d in core.cases.by_id().values() if core.cases.changed_since(d))
        hits = [{"file": core.cases.label(hit), "case": hit["id"], "number": hit["number"], "date": hit["date"], "changed": ["§ 46"], "ris_url": "", "body": core.cases.text_of(hit)}]
        got = core.check(f"So {core.cases.label(hit)} [1], anders VwGH Ra 2020/04/9999.", hits)["citations"]
        self.assertEqual([(c["section"], c["status"]) for c in got if c.get("case")], [(hit["id"], "ok"), ("Ra 2020/04/9999", "missing")])
        page = core.get_section(hit["id"])
        self.assertTrue(page["older_wording"] and page["decided"] == hit["date"])
        self.assertEqual(core.describe(hits)[0]["label"], core.cases.label(hit))

    def test_states(self):
        self.assertEqual(core.land.wanted("Frist für die Nachprüfung in Wiener Neustadt"), ["Niederösterreich"])
        self.assertEqual(core.land.wanted("Nachprüfung gegen ein Bundesministerium in Wien"), [])
        self.assertEqual(len(core.land.wanted("Kann man die Entscheidung unserer Gemeinde anfechten?")), 9)
        self.assertEqual(core.land.wanted("Darf die Stadt Wien direkt vergeben?"), [])

    def test_newer_state_law_says_so(self):
        name, since = next((n, d["effective_from"]) for n, d in core.land.sections().items() if d["effective_from"] > "2019-01-01")
        self.assertIn("gilt erst seit", core.get_section(name, datetime.date(2019, 1, 1))["wording_note"])
        self.assertNotIn("wording_note", core.get_section(name, datetime.date.fromisoformat(since)))

    def test_every_state_section_opens(self):
        for name in core.land.sections():
            self.assertTrue(core.get_section(name)["paragraphs"])


if __name__ == "__main__":
    unittest.main()
