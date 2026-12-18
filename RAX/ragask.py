#!/usr/bin/env python3
"""
ragask.py — RAG query CLI with filter scopes

Three filter scopes:
  1. all       — everything in a project (AAB + all bidder docs). Default.
  2. project   — project-level docs only (AAB, Ausschreibung, etc.)
  3. bidders   — only bidder docs (document_type=bieter)
  4. document  — a single specific document

Usage examples:
  # All scope (default): search entire project including anonymized bidder docs
  uv run python ragask.py -q "Schwellenwerte Oberschwellenbereich" -f "bvergg_2018"
  uv run python ragask.py -q "Versicherungssumme" -f "sample_tender" --scope all

  # Project scope: only project-level documents
  uv run python ragask.py -q "Ausschreibungsfrist" -f "sample_tender" --scope project
  uv run python ragask.py -q "Worum geht es?" -f "sample_tender@AAB.pdf" --scope project

  # Bidders scope: only bidder documents (anonymized test procedures)
  uv run python ragask.py -q "ISO Zertifizierungen" -f "sample_tender" --scope bidders
  uv run python ragask.py -q "ISO Zertifizierungen" -f "sample_tender@BidderA" --scope bidders

  # Document scope: one specific document
  uv run python ragask.py -q "Betriebshaftpflicht" -f "sample_tender@BidderA@Versicherung.pdf" --scope document
  uv run python ragask.py -q "Worum geht es?" -f "bvergg_2018@BVergG_2018.pdf" --scope document

Filter string grammar: project(@bieter)(@doc)
  - One part:   project name → scope decides what's included
  - Two parts:  project@bidder or project@document (disambiguated by scope)
  - Three parts: project@bidder@document

Legacy flags (still supported):
  --fp  → alias for --scope project
  --fb  → alias for --scope bidders
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from typing import Dict, Any
import json

# Local imports: use the consolidated rax package
from rax.rag.synthesis import RAGSynthesizer
from rax.embed.embadder import validate_and_normalize_filters


# Recognized file extensions for heuristic disambiguation
_FILE_EXTENSIONS = frozenset([
    ".pdf", ".doc", ".docx", ".xlsx", ".xls", ".ppt", ".pptx",
    ".txt", ".csv", ".json", ".xml", ".jpg", ".jpeg", ".png",
])


def looks_like_filename(s: str) -> bool:
    """Check if string looks like a filename (has a known extension)."""
    s = s.strip().lower()
    return any(s.endswith(ext) for ext in _FILE_EXTENSIONS)


# Valid scope values
VALID_SCOPES = frozenset(["all", "project", "bidders", "document"])


def parse_filter_string(
    filter_str: str,
    scope: str = "all",
) -> Dict[str, Any]:
    """Parse filter grammar project(@bieter)(@doc) into a filters dict.

    Args:
        filter_str: Filter string like "project" or "project@bidder" or "project@bidder@doc.pdf"
        scope: One of 'all', 'project', 'bidders', 'document'. Controls how
              ambiguous 2-part filters are resolved.
    """
    parts = [p.strip() for p in filter_str.split("@") if p.strip()]
    filters: Dict[str, Any] = {}

    if not parts:
        return {}

    # Always set project if present
    filters["projekt_name"] = parts[0]

    if len(parts) == 1:
        # Only project name — scope controls inclusion
        return filters

    if len(parts) == 2:
        second = parts[1]
        if scope == "project":
            # Project-level doc: bare filename for project docs
            filters["document_name"] = second
        elif scope == "bidders":
            filters["bieter_name"] = second
        elif scope == "document":
            # Explicit document scope: always treat as document name
            filters["document_name"] = second
        else:
            # scope='all': heuristic disambiguation
            if looks_like_filename(second):
                filters["document_name"] = second
            else:
                filters["bieter_name"] = second
        return filters

    # 3+ parts: treat as project@bidder@doc (join the rest as document name)
    bidder = parts[1]
    doc_tail = "@".join(parts[2:])
    filters["bieter_name"] = bidder
    # Canonical bidder-level document name: project@bidder@document
    filters["document_name"] = f"{parts[0]}@{bidder}@{doc_tail}"
    return filters


def _apply_scope(raw_filters: Dict[str, Any], scope: str) -> Dict[str, Any]:
    """Apply scope semantics to raw filters before validation.

    Maps scope values to filter keys understood by validate_and_normalize_filters
    and hybrid_search:
      - 'project' → scope='projekt' (bieter_name IS NULL)
      - 'bidders' → scope='bieter'   (bieter_name IS NOT NULL)
      - 'document' → no extra scope key (document_name match is enough)
      - 'all' → no restrictions
    """
    if scope == "project":
        raw_filters["scope"] = "projekt"
    elif scope == "bidders":
        raw_filters["scope"] = "bieter"
    # 'document' and 'all': no additional scope restriction needed
    return raw_filters


def _execute_request(
    synth: RAGSynthesizer,
    *,
    query: str,
    filter_str: str | None,
    limit: int,
    scope: str,
    show: int | None,
) -> None:
    # Build filters from filter string
    raw_filters: Dict[str, Any] = {}
    if filter_str:
        raw_filters.update(parse_filter_string(filter_str, scope))

    # Apply scope semantics
    raw_filters = _apply_scope(raw_filters, scope)

    filters = validate_and_normalize_filters(raw_filters)

    res = synth.retrieve_and_synthesize(query=query, max_chunks=limit, filters=filters)
    chunks = res.get("source_chunks", [])

    # Dense chunks output
    if not chunks:
        print("NONE 0")
    else:
        for r in chunks:
            project = r.get("projekt_name") or "-"
            bidder = r.get("bieter_name") or "-"
            doc = r.get("document_name") or "-"
            sim = r.get("similarity", 0.0)
            heading = (r.get("heading") or "").strip()[:80]
            print(f"{project} / {bidder} / {doc} . {sim:.3f} :: {heading}")
            if show:
                src = (r.get("content_preview") or "").strip().replace("\n", " ")
                snippet = src[:show]
                if len(src) > show:
                    snippet += "..."
                print(f"    {snippet}")

    # LLM synthesized answer
    answer = (res.get("synthesized_answer") or "").strip()
    conf = res.get("confidence", 0.0)
    if answer:
        print(f"ANSWER (conf={conf:.2f}): {answer}")
    else:
        print(f"ANSWER (conf={conf:.2f}): -")


def main() -> int:
    logging.getLogger().setLevel(logging.ERROR)  # keep CLI quiet

    parser = argparse.ArgumentParser(description="Ask RAG with filter scopes")
    parser.add_argument("-q", "--query", help="Query text")
    parser.add_argument("-f", "--filter", help="Filter string: project(@bieter)(@doc)")
    parser.add_argument("--limit", "-k", type=int, default=10, help="Max chunks to retrieve")
    parser.add_argument("--show", nargs="?", const=100, type=int, help="Show up to N chars of each chunk's content (default 100)")
    parser.add_argument(
        "--scope", "-s",
        choices=["all", "project", "bidders", "document"],
        default="all",
        help=(
            "Filter scope: "
            "all=search entire project incl. bidders (default), "
            "project=project-level docs only, "
            "bidders=bidder docs only, "
            "document=single document"
        ),
    )
    parser.add_argument("--fp", action="store_true", help="Alias for --scope project")
    parser.add_argument("--fb", action="store_true", help="Alias for --scope bidders")
    parser.add_argument("--requests", "-R", nargs="?", const=os.path.join(os.path.dirname(__file__), "examples", "requests", "ragask_requests.json"), help="Run multiple requests from JSON file (default examples/requests/ragask_requests.json)")
    args = parser.parse_args()

    # Resolve scope from legacy flags
    scope = args.scope
    if args.fp:
        scope = "project"
    elif args.fb:
        scope = "bidders"

    synth = RAGSynthesizer()

    # Batch mode
    if args.requests:
        req_path = args.requests
        try:
            with open(req_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"❌ Failed to load requests file '{req_path}': {e}")
            return 1

        if not isinstance(data, list) or not data:
            print(f"❌ Requests file '{req_path}' is empty or invalid (expect a JSON list)")
            return 1

        for i, item in enumerate(data, 1):
            if not isinstance(item, dict):
                continue
            q = item.get("q") or item.get("query")
            fstr = item.get("f") or item.get("filter")
            k = int(item.get("k") or item.get("limit") or args.limit)
            item_scope = item.get("scope", scope)
            if item.get("fp"):
                item_scope = "project"
            elif item.get("fb"):
                item_scope = "bidders"
            show = item.get("show") if item.get("show") is not None else args.show
            if not q:
                continue
            print(f"? {q} | f={fstr or '-'} | k={k} scope={item_scope} show={show if show is not None else '-'}")
            _execute_request(synth, query=q, filter_str=fstr, limit=k, scope=item_scope, show=show)
        return 0

    # Single request mode
    if not args.query:
        print("❌ Missing required -q/--query when not using --requests")
        return 2
    _execute_request(synth, query=args.query, filter_str=args.filter, limit=args.limit, scope=scope, show=args.show)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
