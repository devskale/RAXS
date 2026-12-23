"""Translate everyday procurement terms into the wording of the statute (config/search_glossary.json)."""
from __future__ import annotations

import json
import os
import re
from functools import cache
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "config" / "search_glossary.json"


@cache
def _entries() -> list[tuple[re.Pattern[str], str]]:
    entries = json.loads(PATH.read_text(encoding="utf-8"))["entries"]
    # allow German inflection endings (Bestbieterprinzips, vorbefasster), whole words only
    return [(re.compile(r"(?<!\w)(?:" + "|".join(re.escape(t).replace(r"\ ", r"(?:e[nrs]?)?\s+") for t in e["terms"])
                        + r")(?:e?s|e[nrms]?|n)?(?!\w)", re.I), e["statute"]) for e in entries]


def matches(question: str) -> list[tuple[str, str]]:
    """(term as used in the question, statute wording) for every glossary hit."""
    if os.environ.get("SEARCH_GLOSSARY") == "off":
        return []
    return [(m.group(), statute) for pattern, statute in _entries() if (m := pattern.search(question))]


def expand(question: str) -> str:
    hits = matches(question)
    return f"{question} ({'; '.join(s for _, s in hits)})" if hits else question
