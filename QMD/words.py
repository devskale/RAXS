"""Word lists behind the rules, kept in config/question_words.json and config/bundeslaender.json."""
from __future__ import annotations

import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "config"
WORDS = json.loads((CONFIG / "question_words.json").read_text(encoding="utf-8"))
STATES = json.loads((CONFIG / "bundeslaender.json").read_text(encoding="utf-8"))["states"]


def either(name: str, whole: bool = False) -> str:
    """One pattern for a list; `whole` adds word boundaries around it."""
    pattern = "|".join(WORDS[name])
    return rf"\b(?:{pattern})\b" if whole else pattern
