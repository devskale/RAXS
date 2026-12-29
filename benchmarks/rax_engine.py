"""RAX (chunker, pgvector table, hybrid SQL) in the shared benchmark, with the shared embedding endpoint.

Run with RAX's environment: RAX/.venv/bin/python benchmarks/eval_retrieval.py --engine rax --mode whole-hybrid
Modes: <whole|abs>-<vector|hybrid|keyword>[-scope]
  whole/abs  one document per § or per Absatz
  scope      rules for Sektorenauftraggeber last unless the question mentions them (as in QMD/ask.py)
Env: RAX_PG_DSN (server only, e.g. postgresql://user:pw@localhost:5433; databases rax_whole/rax_abs are
created and refilled when the corpus changes), plus EMBED_* as in dense_engine.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "RAX"), str(ROOT / "QMD")]

from ask import SECTORS  # noqa: E402
from dense_engine import embed  # noqa: E402
from glossary import expand  # noqa: E402
from rax.chunk.tschanker import chunk_markdown_by_headings  # noqa: E402
from rax.embed.storage import setup_database, store_embedding  # noqa: E402
from rax.rag.hybrid import hybrid_search  # noqa: E402

LAW = {"whole": ROOT / "corpus/bvergg_2018", "abs": ROOT / "corpus/bvergg_2018_abs"}
LIBRARY = ROOT / "sample_libraries/abt_einkauf_muster"
WEIGHTS = {"vector": (1.0, 0.0), "hybrid": (0.5, 0.5), "keyword": (0.0, 1.0)}
stats = {"questions": 0, "with_keyword_hits": 0}
_ready: dict[str, str] = {}


def build(unit: str) -> str:
    dsn = os.environ["RAX_PG_DSN"].rstrip("/")
    db = f"{dsn}/rax_{unit}"
    rows = []
    for project, folder in (("bvergg_2018", LAW[unit]), (LIBRARY.name, LIBRARY)):
        for path in sorted(folder.glob("*.md")):
            text = re.sub(r"\A---\n.*?\n---\n", "", path.read_text(encoding="utf-8"), flags=re.S)
            for i, c in enumerate(chunk_markdown_by_headings(text)):
                rows.append((project, path.name, i, c))
    key = hashlib.sha256(json.dumps([os.environ["EMBED_MODEL"], [(p, f, i, c["heading"], c["content"]) for p, f, i, c in rows]]).encode()).hexdigest()
    conn = psycopg2.connect(f"{dsn}/postgres")
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (f"rax_{unit}",))
        if not cur.fetchone():
            cur.execute(f"CREATE DATABASE rax_{unit}")
    conn.close()
    with psycopg2.connect(db) as conn, conn.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS benchmark_state (key TEXT)")
        cur.execute("SELECT key FROM benchmark_state")
        if cur.fetchone() == (key,):
            return db
        cur.execute("DELETE FROM benchmark_state")
    vectors = embed([os.environ.get("EMBED_DOC_PREFIX", "") + c["content"] for *_, c in rows])
    setup_database(db, len(vectors[0]), reset=True)

    def store(item):
        (project, file, i, c), vector = item
        store_embedding(db, {"chunk_id": i, "heading": c["heading"], "heading_level": c["level"], "size": c["size"],
                             "tokens": c["tokens"], "content": c["content"], "metadata": c["metadata"]}, vector,
                        {"projektname": project, "document_name": file, "parser_name": "corpus"})

    with ThreadPoolExecutor(12) as pool:
        list(pool.map(store, zip(rows, vectors, strict=True)))
    with psycopg2.connect(db) as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM document_embeddings")
        stored = cur.fetchone()[0]
        if stored != len(rows):  # store_embedding only logs errors
            raise RuntimeError(f"RAX stored {stored} of {len(rows)} chunks")
        cur.execute("INSERT INTO benchmark_state VALUES (%s)", (key,))
    print(f"rax_{unit}: {stored} chunks", file=sys.stderr)
    return db


def search(question: str, collections: list[str], mode: str) -> list[str]:
    unit, kind, *flags = mode.split("-")
    db = _ready.get(unit) or _ready.setdefault(unit, build(unit))
    vec_w, kw_w = WEIGHTS[kind]
    filters = {"projekt_name": collections[0]} if len(collections) == 1 else None
    vector = embed([os.environ.get("EMBED_QUERY_PREFIX", "") + expand(question)])[0]
    hits = hybrid_search(db, vector, question, limit=60, filters=filters, vector_weight=vec_w, keyword_weight=kw_w)
    keyword_hits = [h for h in hits if h["keyword_rank"] != 9999]
    stats["questions"] += 1
    stats["with_keyword_hits"] += bool(keyword_hits)
    files = list(dict.fromkeys(h["document_name"] for h in (keyword_hits if kind == "keyword" else hits)))
    if "scope" in flags and not re.search("sektor", question, re.I):
        def sectors(f: str) -> bool:
            path = LAW[unit] / f
            return path.exists() and SECTORS in path.read_text(encoding="utf-8").split("\n---\n", 1)[0]
        files.sort(key=sectors)
    return files
