"""The only way to the models. llminvoke does the work: retries, substitute models, endless loops, thinking and sampling per model.
Which model does what is set in config/models.yml.

Added here, because the model server is shared with other work: at most four requests at the same time and PER_MINUTE in a minute,
counted over all processes on this computer. An answer that was cut off is never used.

Env, all optional: QMD_OPENAI_BASE_URL (…/v1) and QMD_OPENAI_KEY instead of llminvoke's gateway and key store,
QMD_OPENAI_CHAT (provider@model) instead of the model for answers, QMD_MAX_REQUESTS (1 to 4).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import random
import tempfile
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

for ours, theirs in (("QMD_OPENAI_BASE_URL", "OPENAI_BASE_URL"), ("QMD_OPENAI_KEY", "OPENAI_API_KEY")):
    if os.environ.get(ours):
        os.environ[theirs] = os.environ[ours]
os.environ.setdefault("KONTEXT_MODELS_YML", str(Path(__file__).resolve().parents[1] / "config/models.yml"))

import llminvoke  # noqa: E402  reads the variables above
from llminvoke.config import ModelRef  # noqa: E402

SLOTS = max(1, min(4, int(os.environ.get("QMD_MAX_REQUESTS", "4"))))  # can be lowered, not raised
PER_MINUTE = 150  # the gateway allows more, but for all its users together
RESERVED = 30  # of these per minute, and one of the slots, are for embeddings: QMD gives up a search after 30 seconds
PACKAGE = "raxs"
SUBSTITUTES = True  # a benchmark turns this off: it must not measure another model than it says


class Unusable(ValueError):
    """The model answered, but the text is cut off or repeats itself without end."""


def folder() -> Path:
    path = Path(tempfile.gettempdir()) / f"raxs-model-slots-{os.getuid()}"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def in_time(now: float, limit: int) -> float:
    """Seconds to wait until one more request fits into the last minute; 0 also counts the request."""
    with (folder() / "minute").open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        recent = [t for t in map(float, f.read().split()) if now - 60 < t <= now]
        if len(recent) >= limit:
            return recent[-limit] + 60 - now
        f.seek(0)
        f.truncate()
        f.write("\n".join(map(str, [*recent, now])))
        return 0


@contextlib.contextmanager
def slot(embedding: bool = False) -> Iterator[None]:
    """Lock files: the system frees them if a process dies."""
    limit, mine = (PER_MINUTE, range(SLOTS)[::-1]) if embedding else (PER_MINUTE - RESERVED, range(max(1, SLOTS - 1)))
    while (wait := in_time(time.time(), limit)) > 0:
        time.sleep(wait + 0.05)
    while True:
        for i in mine:
            handle = (folder() / str(i)).open("w")
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                handle.close()
                continue
            try:
                yield
            finally:
                handle.close()
            return
        time.sleep(0.03 + random.random() * 0.05)


def config(task: str, think: bool | None = False):
    """`think`: None leaves it to the server."""
    found = llminvoke.resolve_model(PACKAGE, task=task)
    if task == "answer" and (model := os.environ.get("QMD_OPENAI_CHAT")):
        found = replace(found, primary=ModelRef.parse(model), backups=[b for b in found.backups if str(b) != model])
    if not SUBSTITUTES:
        found = replace(found, backups=[])
    return replace(found, thinking={None: None, True: "on", False: "off"}[think])


def events(messages: list[dict], think: bool | None = False, task: str = "answer", **options) -> Iterator[tuple[str, object]]:
    """llminvoke's events ("content", "tool_calls", "finish", …) while the model writes. OSError if no model answers, Unusable for a bad answer."""
    finish = None
    with slot():
        try:
            for kind, payload in llminvoke.iter_llm_events(messages=messages, config=config(task, think), vollstaendig=True, **options):
                finish = payload if kind == "finish" else finish
                yield kind, payload
        except llminvoke.LLMChainExhausted as e:
            raise ConnectionError(str(e)) from e
        except llminvoke.RepetitionLoop as e:
            raise Unusable(str(e)) from e
    if finish == "length":
        raise Unusable("cut off")


def chat(messages: list[dict], think: bool | None = False, task: str = "answer", **options) -> dict:
    """{"content", "tool_calls"}. A bad answer is asked for once more: such loops are chance."""
    for last in (False, True):
        try:
            text, calls = "", []
            for kind, payload in events(messages, think, task, **options):
                if kind == "content":
                    text += payload
                elif kind == "tool_calls":
                    calls = payload
            return {"role": "assistant", "content": text, **({"tool_calls": calls} if calls else {})}
        except Unusable:
            if last:
                raise
    raise AssertionError


def chat_json(prompt: str, task: str = "answer") -> dict:
    """The answer to one prompt as an object, ValueError if it is none."""
    found = json.loads(chat([{"role": "user", "content": prompt}], task=task, response_format={"type": "json_object"})["content"])
    if not isinstance(found, dict):
        raise ValueError("no JSON object")
    return found


def client():
    from openai import OpenAI

    found = llminvoke.resolve_model(PACKAGE)
    return OpenAI(base_url=found.base_url, api_key=found.bearer or "missing", timeout=8, max_retries=3)  # 0.3 s is usual, QMD waits 30 s: better ask again than wait for one that hangs


def embeddings(model: str, texts: list[str], role: str = "") -> list[list[float]]:
    """`role`: "query" or "passage", the prefix the embedding model was trained with. Without it the vectors are useless."""
    with slot(embedding=True):
        rows = client().embeddings.create(model=model, input=[f"{role}: {t}" if role else t for t in texts], encoding_format="float").data
    if len(rows) != len(texts):
        raise ValueError(f"expected {len(texts)} vectors, got {len(rows)}")
    return [r.embedding for r in sorted(rows, key=lambda r: r.index)]


def reachable() -> bool:
    try:
        return bool(client().with_options(timeout=4, max_retries=0).models.list().data)
    except Exception:
        return False
