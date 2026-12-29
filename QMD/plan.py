"""Turns a concrete case into search queries in the wording of the law.

"Reinigung, 4 000 Euro im Monat, unbefristet, direkt vergeben?" needs § 16 (contract value of open-ended services),
but shares no idea with its text. A small model call names the legal questions behind the case; the search does the rest.
"""
from __future__ import annotations

import json
import os
import urllib.request

from words import WORDS

# §§ 170 to 175
ACTIVITIES = WORDS["sector_activities"]  # activity: section that defines it
PROMPT = """Du bereitest eine Suche im österreichischen Bundesvergabegesetz 2018 vor. Beantworte die Frage nicht.
Zerlege sie in die Rechtsfragen, die man nachschlagen muss, und formuliere jede als kurze Suchanfrage im Wortlaut eines Gesetzes.

Denke an Vorfragen, die der Fall nur andeutet, zum Beispiel:
- laufende Zahlungen, Miete, Optionen, Verlängerung, Umsatzsteuer, Aufteilung oder Lose: Berechnung des geschätzten Auftragswertes für diese Auftragsart
- eigene Tochterfirma: Ausnahme für kontrollierte Rechtsträger
- mehrteilige Frage: jeder Teil bekommt eine eigene Suchanfrage
- „ab wann“, „sofort“, „schon“: die Frist, die davor abgelaufen sein muss, und wann es keine gibt
- „darf“, „muss“: die Regel und ihre Ausnahme

purpose: Wer braucht die gekaufte Leistung und wofür, in höchstens zehn Wörtern (zum Beispiel "Amt der Gemeinde für Verwaltung").
activity: Zu welcher Tätigkeit gehört genau dieser Zweck, nicht der Auftraggeber sonst? Erlaubte Werte:
"strom", "gas", "waerme", "wasser" (Versorgungsnetze), "verkehr" (Betrieb von Bahn, U-Bahn, Straßenbahn, Linienbus oder Seilbahn für die Allgemeinheit, nicht Straßen, Wege, Verkehrszeichen, Schneeräumung und Schülertransport), "flughafen", "hafen", "post",
"brennstoffe" (Förderung von Öl, Gas, Kohle) oder "keine". Dient der Auftrag nicht dieser Tätigkeit, sondern zum Beispiel der allgemeinen
Verwaltung einer Gemeinde, dann "keine". Wer Strom, Gas, Wärme oder Wasser nur für eigene Gebäude kauft, übt keine solche Tätigkeit aus. Ist der Auftraggeber kein solcher Betreiber oder nicht genannt, dann "keine".

review: "ja", wenn es darum geht, eine Entscheidung des Auftraggebers überprüfen zu lassen (Nachprüfung, Anfechtung, Beschwerde, sich wehren, zuständiges Gericht,
Fristen, Kosten oder Dauer dafür), sonst "nein".

Frage: {question}

Antworte als JSON: {{"purpose": "...", "activity": "keine", "review": "nein", "queries": ["höchstens vier Suchanfragen mit je 4 bis 14 Wörtern, ohne Paragrafennummern und ohne Beträge"]}}"""


def plan(question: str) -> dict:
    """{"queries": [...], "sector": bool, "review": bool}; if the model fails twice, "failed" is set and search works on the question alone."""
    empty = {"queries": [], "sector": False, "review": False}
    if not os.environ.get("QMD_OPENAI_BASE_URL"):
        return empty
    body = {"model": os.environ["QMD_OPENAI_CHAT"], "temperature": 0, "max_tokens": 300, "response_format": {"type": "json_object"},
            "chat_template_kwargs": {"enable_thinking": False}, "messages": [{"role": "user", "content": PROMPT.format(question=question)}]}
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("QMD_OPENAI_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(os.environ["QMD_OPENAI_BASE_URL"].rstrip("/") + "/chat/completions", json.dumps(body).encode(), headers)
    for _ in range(2):
        try:
            with urllib.request.urlopen(request, timeout=60) as resp:
                result = json.loads(json.load(resp)["choices"][0]["message"]["content"])
            queries = [q.strip()[:200] for q in result["queries"] if isinstance(q, str) and q.strip()][:4]
            return {"queries": queries, "sector": result.get("activity") in ACTIVITIES, "activity_section": ACTIVITIES.get(result.get("activity")), "review": result.get("review") == "ja"}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return {**empty, "failed": True}
