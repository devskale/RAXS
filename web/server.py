"""Website, JSON API and MCP server for questions about the BVergG 2018.

  uv run python server.py            # http://127.0.0.1:8090, this computer only

Questions are not stored or logged. Feedback is stored in web/data/ only if the user agrees.
Any address other than this computer needs a password in RAXS_WEB_PASSWORD (browser login, or Bearer for agents).
"""
from __future__ import annotations

import base64
import contextlib
import datetime
import json
import logging
import os
import secrets
import subprocess
import sys
import threading
from pathlib import Path
from typing import Literal

import certifi
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import core
from gateway import reachable

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"  # gitignored
HOST, PORT = os.environ.get("RAXS_WEB_HOST", "127.0.0.1"), int(os.environ.get("RAXS_WEB_PORT", "8090"))
PASSWORD = os.environ.get("RAXS_WEB_PASSWORD", "")
ALLOWED_HOSTS = ["127.0.0.1", "localhost", *filter(None, os.environ.get("RAXS_WEB_HOSTNAMES", "").split(","))]
Audience = Literal["auto", "public", "sectors"]
AUDIENCE_HELP = "auto: decided by the question; public: classic contracting authorities; sectors: Sektorenauftraggeber"
log = logging.getLogger("raxs")
MAX_FEEDBACK = 5_000_000  # bytes
answering = threading.BoundedSemaphore(3)  # the model server is shared


def currency() -> dict:
    """Result of the last comparison with RIS."""
    try:
        return json.loads((DATA / "currency.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):  # not there yet or cut off while writing
        return {"checked": None, "current": None}


def git(*args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(core.ROOT), *args], capture_output=True, text=True, check=True, timeout=60,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip()


# The commit this process runs, read once: a later pull changes the checkout, not the running code.
code: dict = {"head": git("rev-parse", "HEAD"), "behind": None}


def check_code() -> None:
    """How many commits of the published main branch this process does not run yet; None if that cannot be told."""
    fetched = code["head"] and git("fetch", "--quiet", "origin", "main") is not None
    count = git("rev-list", "--count", f"{code['head']}..origin/main") if fetched else None
    code["behind"] = int(count) if count else None


def check_currency_daily(stop: threading.Event) -> None:
    while not stop.is_set():
        check_code()
        try:
            check_currency()
        except Exception:
            log.exception("RIS check failed")  # try again in an hour, never end the thread
        stop.wait(3600)


def check_currency() -> None:
    today = datetime.date.today().isoformat()
    if currency()["checked"] == today:
        return
    commands = [["check_current.py", "--corpus", str(core.CORPUS / core.LAW)]]
    commands += [["check_current.py", "--corpus", str(core.CORPUS / a["folder"]), "--gesetzesnummer", a["number"]] for a in core.acts.ACTS.values() if core.acts.sections()]
    commands += ([["land_ingest.py", "--check"]] if core.land.sections() else [])
    verdicts = []
    for name, *options in commands:  # one after the other, the RIS allows no parallel requests
        r = subprocess.run([sys.executable, str(core.ROOT / "corpus_builder" / name), *options],
                           capture_output=True, text=True, check=False, env={"SSL_CERT_FILE": certifi.where(), **os.environ})
        verdicts.append((r.stdout.strip().splitlines() or [""])[-1])
        if verdicts[-1] not in ("AKTUELL", "NICHT AKTUELL"):
            log.warning("%s failed: %s", name, r.stderr.strip()[-300:])
    verdict = "NICHT AKTUELL" if "NICHT AKTUELL" in verdicts else "AKTUELL" if set(verdicts) == {"AKTUELL"} else ""
    if verdict:  # otherwise RIS was unreachable: keep the old date
        DATA.mkdir(exist_ok=True)
        (DATA / "currency.json").write_text(json.dumps({"checked": today, "current": verdict == "AKTUELL"}), encoding="utf-8")


mcp = MCPServer("raxs", title="Vergaberecht Österreich", instructions=(
    "Austrian public procurement law (Bundesvergabegesetz 2018, BVergGKonz 2018 on concessions, BVergGVS 2012 on defence and security) and the review laws of the nine states, in German. Search in German. Amounts are the thresholds in force today. "
    "Cite section and Absatz and link ris_url. Automatically generated answers are not legal advice."))
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


@mcp.tool(annotations=READ_ONLY)
def search_law(question: str, audience: Audience = "auto", limit: int = 5, on: datetime.date | None = None) -> dict:
    """Find the sections of the BVergG 2018 that answer a German question. Returns full texts with date and RIS link, the Absätze that matched
    (best first) and the sections each one refers to.

    `on` (YYYY-MM-DD) returns the wording of that day: procedures keep the law of the day they were started.
    State law is held in today's wording only; `wording_note` marks a text that was not in force on that day."""
    try:
        return core.search_law(question[:1000], audience, max(1, min(limit, 10)), on)
    except core.TooOld as e:
        raise ToolError(str(e)) from None


@mcp.tool(annotations=READ_ONLY)
def get_section(section: str, on: datetime.date | None = None) -> dict:
    """`on` (YYYY-MM-DD) returns the wording of that day: procedures keep the law of the day they were started.

    Read one section or annex, e.g. "§ 144" or "Anhang XVI", for other laws with the short name, e.g. "BVergGKonz 2018 § 22", "BVergGVS 2012 § 32" or "WVRG 2020 § 19", split into Absätze.
    State law is held in today's wording only; `wording_note` marks a text that was not in force on that day."""
    try:
        return core.get_section(section, on)
    except core.TooOld as e:
        raise ToolError(str(e)) from None
    except KeyError:
        raise ToolError(f"No such section in the BVergG 2018: {section[:40]}") from None


@mcp.tool(annotations=READ_ONLY)
def get_references(section: str) -> dict:
    """Which sections does this one refer to, and which refer to it?"""
    try:
        return core.get_references(section)
    except KeyError:
        raise ToolError(f"No such section in the BVergG 2018: {section[:40]}") from None


@mcp.tool(annotations=READ_ONLY)
def ask_law(question: str, audience: Audience = "auto", detailed: bool = False) -> dict:
    """Answer a question with a local language model. Slower than search_law; every citation carries a check result.

    A question about one contract value only is answered at once by rule with a fixed text (`quick` is true); `detailed` asks for a written explanation."""
    try:
        with slot():
            return core.ask_law(question[:1000], audience, detailed=detailed)
    except HTTPException:
        raise ToolError("Busy, please try again in a moment.") from None


@contextlib.contextmanager
def slot():
    if not answering.acquire(timeout=20):
        raise HTTPException(429, "Gerade werden schon mehrere Fragen beantwortet. Bitte gleich noch einmal versuchen.")
    try:
        yield
    finally:
        answering.release()


mcp_app = mcp.streamable_http_app(streamable_http_path="/", stateless_http=True, json_response=True, host=HOST)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    stop = threading.Event()
    threading.Thread(target=check_currency_daily, args=(stop,), daemon=True).start()
    async with mcp_app.router.lifespan_context(mcp_app):
        yield
    stop.set()


app = FastAPI(title="Vergaberecht fragen", version="0.1.0", lifespan=lifespan,
              description="BVergG 2018: Suche, Gesetzestext und Antworten mit geprüften Fundstellen. MCP unter /mcp/.")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


@app.middleware("http")
async def login(request: Request, call_next):
    if PASSWORD:
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "basic":
            with contextlib.suppress(ValueError):
                value = base64.b64decode(value).decode().partition(":")[2]
        if not secrets.compare_digest(value.encode(), PASSWORD.encode()):
            return Response("Anmeldung nötig", 401, {"WWW-Authenticate": 'Basic realm="Vergaberecht"'})
    response = await call_next(request)
    if not request.url.path.startswith(("/docs", "/mcp")):
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class SearchRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    audience: Audience = Field("auto", description=AUDIENCE_HELP)
    limit: int = Field(5, ge=1, le=10)
    on: datetime.date | None = Field(None, description="Wording of this day (YYYY-MM-DD); default: the day the question names, else today")


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    audience: Audience = Field("auto", description=AUDIENCE_HELP)
    agent: bool = Field(False, description="Let the model search in several steps first (slower)")
    detailed: bool = Field(False, description="Always write an explanation, also for a pure amount question that a rule can answer at once")
    stream: bool = Field(False, description="One JSON event per line: decision, sources, step, text, check, error")


class Feedback(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    verdict: Literal["right", "wrong"]
    consent: Literal[True] = Field(description="The question is only stored if the user agrees")


@app.post("/api/search")
def api_search(body: SearchRequest) -> dict:
    try:
        return core.search_law(body.question, body.audience, body.limit, body.on)
    except core.TooOld as e:
        raise HTTPException(422, str(e)) from None


@app.get("/api/section/{section}")
def api_section(section: str, on: datetime.date | None = None) -> dict:
    try:
        result = core.get_section(section, on)
    except core.TooOld as e:
        raise HTTPException(422, str(e)) from None
    except KeyError:
        raise HTTPException(404, "Diesen Paragrafen gibt es hier nicht.") from None
    return {**result, "citations": core.section_citations(section if section in core.cases.by_id() or section in core.notes.by_id() else result["section"]), "references": core.get_references(section)}


@app.get("/api/outline")
def api_outline(law: Literal["bund", "land", "konzession", "verteidigung"] = "bund") -> dict:
    return core.state_outline() if law == "land" else core.outline(None if law == "bund" else law)


class Answer(StreamingResponse):
    """Frees the slot as soon as the reader leaves. Otherwise the generator stays at its last `yield`, and three reloads block the website."""

    def __init__(self, events):
        super().__init__(events, media_type="application/x-ndjson")
        self.events = events

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.events.close()


@app.post("/api/ask")
def api_ask(body: AskRequest):
    if not body.stream:
        with slot():
            return core.ask_law(body.question, body.audience, body.agent, body.detailed)

    def events():
        try:
            with slot():
                for event in core.ask_events(body.question, body.audience, body.agent, body.detailed):
                    yield json.dumps(event, ensure_ascii=False) + "\n"
        except HTTPException as e:
            yield json.dumps({"type": "error", "message": e.detail}) + "\n"
        except Exception:  # noqa: BLE001 - the browser must learn that the answer broke off
            log.exception("answer failed")
            yield json.dumps({"type": "error", "message": "Suche oder Sprachmodell sind gerade nicht erreichbar."}) + "\n"
    return Answer(events())


@app.post("/api/feedback", status_code=204)
def api_feedback(body: Feedback) -> None:
    DATA.mkdir(exist_ok=True)
    row = {"date": datetime.date.today().isoformat(), "question": body.question, "verdict": body.verdict}
    file = DATA / "feedback.jsonl"
    if file.exists() and file.stat().st_size > MAX_FEEDBACK:
        raise HTTPException(507, "Der Speicher für Rückmeldungen ist voll.")
    with file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


@app.get("/api/health")
def api_health() -> dict:
    return {"law": core.law()["name"], "as_of": core.law()["as_of"], "attribution": core.law()["attribution"], "ris_check": currency(),
            "model": reachable(), "git": code}


@app.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt() -> str:
    return f"""# Vergaberecht fragen

> Austrian public procurement law (Bundesvergabegesetz 2018), as of {core.law()['as_of']}. Texts are German; search in German.

- MCP (streamable HTTP, read-only): /mcp/ with search_law, get_section, get_references, ask_law
- OpenAPI: /openapi.json
- POST /api/search {{"question": "...", "audience": "auto|public|sectors", "on": "YYYY-MM-DD"}}: matching sections with text, date and RIS link, matching Absätze and references
- GET /api/section/144 or /api/section/Anhang XVI, the laws on concessions and on defence /api/section/BVergGKonz 2018 § 22 and /api/section/BVergGVS 2012 § 32, state law /api/section/WVRG 2020 § 19, a court decision, an interpretation (`L30`, not reviewed by a lawyer) or an explanatory note (`EB2018-46-1`, not law) by the `section` of a search result: one section, split into Absätze, with references; `?on=2025-06-30` returns the wording of that day (federal laws only, from 2018-08-21); `wording_note` marks a text that was not in force then
- POST /api/ask {{"question": "..."}}: generated answer; `citations[].status` is ok, mentioned, wrong_item, wrong_source or missing; `decision` is computed by rule

Prefer search and section, and cite section, Absatz and ris_url. Generated answers are not legal advice.
{core.law()['attribution']}
"""


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(HERE / "static/index.html")


@app.get("/{name}", include_in_schema=False)
def static(name: Literal["app.js", "map.js", "style.css"]) -> FileResponse:
    return FileResponse(HERE / "static" / name, headers={"Cache-Control": "no-cache"})


app.mount("/mcp", mcp_app)

if __name__ == "__main__":
    if HOST not in ("127.0.0.1", "localhost") and not PASSWORD:
        raise SystemExit("RAXS_WEB_PASSWORD setzen: ohne Passwort läuft der Server nur auf diesem Rechner.")
    if core.problem():
        log.error("Beträge im Gesetz nicht lesbar, die Betragsprüfung ist aus: %s", core.problem())
    uvicorn.run(app, host=HOST, port=PORT)
