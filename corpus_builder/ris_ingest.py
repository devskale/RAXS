#!/usr/bin/env python3
"""
Step 0 — Shared RIS OGD API v2.6 Corpus Builder (Engine-neutral: works for QMD and RAX).

Fetches consolidated Austrian federal laws (e.g., BVergG 2018) from the official
Austrian RIS OGD REST API v2.6 (https://data.bka.gv.at/ris/api/v2.6/Bundesrecht)
and emits:
  1. One clean Markdown file with YAML frontmatter per § / article
  2. A deterministic cross-reference graph (references_graph.json: forward + backlinks)
  3. A corpus manifest (manifest.json) with source fingerprints

Fair-use defaults (per Austrian BKA RIS OGD guidelines):
  - Serial requests only (no concurrency)
  - >= 2.1s delay between HTTP requests (<= 0.5 req/s)
  - Custom User-Agent header

Usage:
  # Fetch consolidated BVergG 2018 into ../corpus/bvergg_2018
  python corpus_builder/ris_ingest.py --law "BVergG 2018" --out corpus/bvergg_2018

  # Quick smoke test (first 15 paragraphs only)
  python corpus_builder/ris_ingest.py --law "BVergG 2018" --out corpus/bvergg_2018 --limit 15

  # Fetch Schwellenwerteverordnung
  python corpus_builder/ris_ingest.py --law "Schwellenwerteverordnung" --out corpus/schwellenwerte_vo

Zero third-party dependencies required (Python 3.12+ stdlib only).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

RIS_API_BASE = "https://data.bka.gv.at/ris/api/v2.6/Bundesrecht"
USER_AGENT = os.environ.get("RIS_USER_AGENT", "ris-corpus-builder/0.2")
DEFAULT_DELAY_S = 2.1  # BKA fair-use limit: max 0.5 req/s


# ---------------------------------------------------------------------------
# Minimal HTML -> clean Markdown/text converter (stdlib only)
# ---------------------------------------------------------------------------

class _RISHTMLToText(HTMLParser):
    """Extract the statute text from a RIS Bundesrecht HTML document.

    RIS documents consist of <h1>-labelled blocks (Kurztitel, Typ, Index, ..., Text).
    Only the "Text" block is kept. Screen-reader duplicates (class "sr-only") are dropped,
    list symbols ("1.", "a)") stay on the same line as their content.
    """

    VOID_TAGS = {"br", "img", "hr", "meta", "link", "input", "col"}
    SKIP_TAGS = {"script", "style", "head", "nav"}
    HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__()
        self._stack: list[tuple[str, bool, str]] = []  # (tag, skipped, class)
        self._h1: list[str] | None = None
        self._title: list[str] | None = None
        self._in_text = False
        self._parts: list[str] = []
        self.titles: list[str] = []

    @property
    def _skipping(self) -> bool:
        return bool(self._stack) and self._stack[-1][1]

    def _inside_list_item(self) -> bool:
        return any(tag == "li" for tag, _, _ in self._stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        cls = dict(attrs).get("class") or ""
        if tag in self.VOID_TAGS:
            if tag == "br" and self._in_text and not self._skipping:
                self._parts.append("\n")
            return
        skip = self._skipping or tag in self.SKIP_TAGS or "sr-only" in cls.split()
        inside_li = self._inside_list_item()
        self._stack.append((tag, skip, cls))
        if skip:
            return
        if tag == "h1":
            self._h1 = []
        elif not self._in_text:
            return
        elif "GldSymbol" in cls:
            self._parts.append("\n\n")
        elif tag in self.HEADINGS:
            self._parts.append("\n\n" + "#" * int(tag[1]) + " ")
            if "UeberschrPara" in cls:
                self._title = []
        elif tag == "li":
            depth = sum(t == "li" for t, _, _ in self._stack) - 1
            self._parts.append("\n" + "  " * depth + "- ")
        elif tag in {"td", "th"}:
            self._parts.append(" | ")
        elif tag == "tr" or (tag in {"p", "div"} and not inside_li):
            self._parts.append("\n\n")
        elif "Schlussteil" in cls:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if not any(t == tag for t, _, _ in self._stack):
            return
        while self._stack:
            open_tag, skipped, _ = self._stack.pop()
            if open_tag == tag:
                break
        if skipped:
            return
        if tag == "h1" and self._h1 is not None:
            self._in_text = "".join(self._h1).strip() == "Text"
            self._h1 = None
        elif tag in self.HEADINGS and self._in_text:
            if self._title is not None:
                self.titles.append(re.sub(r"\s+", " ", "".join(self._title)).strip())
                self._title = None
            self._parts.append(" " if tag == "h3" else "\n\n")
        elif tag == "div" and self._in_text:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._skipping:
            return
        text = re.sub(r"\s+", " ", data)
        if self._h1 is not None:
            self._h1.append(text)
        elif self._in_text:
            self._parts.append(text)
            if self._title is not None:
                self._title.append(text)

    def get_text(self) -> str:
        lines = []
        for line in "".join(self._parts).split("\n"):
            indent = re.match(r" *(?=- )", line)
            lines.append((indent.group() if indent else "") + re.sub(r" {2,}", " ", line).strip())
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse_ris_html(html: str) -> tuple[str, str]:
    """Return (title, body markdown) of a RIS paragraph document."""
    parser = _RISHTMLToText()
    parser.feed(html)
    parser.close()
    return (parser.titles[-1] if parser.titles else ""), parser.get_text()


# ---------------------------------------------------------------------------
# Cross-reference & German legal keyword extraction (deterministic)
# ---------------------------------------------------------------------------

# Matches "§ 144", "§ 78 Abs. 1 Z 4", "§§ 12 bis 15", "§ 2 Z 15 lit. a"
_REF_PATTERN = re.compile(
    r"§§?\s*(\d+[a-z]?)(?:\s*(?:bis|-|und)\s*(\d+[a-z]?))?"
    r"(?:\s*Abs\.?\s*(\d+[a-z]?))?"
    r"(?:\s*Z\.?\s*(\d+[a-z]?))?",
    re.IGNORECASE,
)

# Common Austrian procurement German compound stems to surface in frontmatter
# (helps SQLite FTS5 / lexical engines without a German decompounder)
_COMPOUND_PARTS = json.loads((Path(__file__).resolve().parents[1] / "config/question_words.json").read_text(encoding="utf-8"))["compound_parts"]


def extract_paragraph_references(text: str, self_section: str = "") -> list[str]:
    """Deterministically extract unique normalized § references from statute text."""
    refs: set[str] = set()
    self_num = self_section.replace("§", "").strip().lower()
    for m in _REF_PATTERN.finditer(text):
        p1 = m.group(1)
        p2 = m.group(2)
        if p1 and p1.lower() != self_num:
            refs.add(f"§ {p1}")
        if p2 and p2.lower() != self_num:
            refs.add(f"§ {p2}")
    return sorted(refs, key=lambda r: (int(re.sub(r"[^0-9]", "", r) or 0), r))


def extract_german_compound_hints(text: str) -> list[str]:
    """Extract matched German legal root stems for better FTS5/BM25 recall on compounds."""
    lower = text.lower()
    return sorted({stem for stem in _COMPOUND_PARTS if stem in lower})


# ---------------------------------------------------------------------------
# RIS OGD API v2.6 Client
# ---------------------------------------------------------------------------

def _certificates() -> ssl.SSLContext | None:
    """The Python that uv installs finds none on a Mac; its environment brings certifi along."""
    try:
        import certifi
    except ImportError:
        return None
    return None if os.environ.get("SSL_CERT_FILE") else ssl.create_default_context(cafile=certifi.where())


def _http_get(url: str, delay_s: float, last_call: list[float]) -> bytes:
    """Rate-limited serial HTTP GET adhering to BKA RIS fair-use rules."""
    elapsed = time.monotonic() - last_call[0]
    if last_call[0] > 0 and elapsed < delay_s:
        time.sleep(delay_s - elapsed)

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_certificates()) as resp:
            data = resp.read()
    finally:
        last_call[0] = time.monotonic()
    return data


def _extract_doc_records(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """Extract document list and total hit count from RIS v2.6 JSON response."""
    root = payload.get("OgdSearchResult", {})
    docs_result = root.get("OgdDocumentResults", {})
    hits_info = docs_result.get("Hits", {})
    total_hits = int(hits_info.get("#text", 0)) if isinstance(hits_info, dict) else int(hits_info or 0)

    refs = docs_result.get("OgdDocumentReference", [])
    if isinstance(refs, dict):
        refs = [refs]
    return refs or [], total_hits


def _first_content_url(content_refs: Any, preferred_type: str = "Html") -> str | None:
    """Pick preferred fulltext URL (Html/Xml) from RIS ContentReference structure."""
    if isinstance(content_refs, dict):
        content_refs = [content_refs]
    if not isinstance(content_refs, list):
        return None

    fallback = None
    for ref in content_refs:
        if not isinstance(ref, dict):
            continue
        urls = ref.get("Urls", {}).get("ContentUrl", [])
        if isinstance(urls, dict):
            urls = [urls]
        for u in urls:
            if not isinstance(u, dict):
                continue
            dtype = str(u.get("DataType", ""))
            url = u.get("Url")
            if not url:
                continue
            if dtype.lower() == preferred_type.lower():
                return str(url)
            if fallback is None and dtype.lower() in {"html", "xml"}:
                fallback = str(url)
    return fallback


def _slugify(s: str, max_len: int = 60) -> str:
    s = s.replace("§", "par_").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    s = s.replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue")
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", s).strip("_")
    return s[:max_len] or "doc"


def _yaml_escape(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def _render_markdown(meta: dict[str, Any], body: str) -> str:
    """Render engine-neutral Markdown document with structured YAML frontmatter."""
    lines = ["---"]
    for key in [
        "doc_id", "law", "section", "title", "breadcrumb",
        "effective_from", "effective_to", "as_of", "doknr", "ris_url", "sha256",
    ]:
        val = meta.get(key)
        if val:
            lines.append(f"{key}: {_yaml_escape(str(val))}")

    for list_key in ["references", "compound_hints"]:
        items = meta.get(list_key) or []
        if items:
            formatted = ", ".join(_yaml_escape(str(x)) for x in items)
            lines.append(f"{list_key}: [{formatted}]")
        else:
            lines.append(f"{list_key}: []")

    lines.append("---")
    lines.append("")
    heading = f"# {meta['law']} — {meta['section']}"
    if meta.get("title"):
        heading += f": {meta['title']}"
    lines.append(heading)
    if meta.get("breadcrumb"):
        lines.append(f"\n> {meta['breadcrumb']}")
    lines.append("")
    lines.append(body.strip())
    lines.append("")
    return "\n".join(lines)


def fetch_law(
    law: str,
    out_dir: Path,
    as_of: str | None = None,
    limit: int | None = None,
    delay_s: float = DEFAULT_DELAY_S,
) -> dict[str, Any]:
    """Fetch a consolidated Austrian federal law from RIS OGD API v2.6."""
    out_dir.mkdir(parents=True, exist_ok=True)
    as_of = as_of or date.today().isoformat()
    last_call = [0.0]
    cache_dir = out_dir.parent / ".ris_cache"
    cache_dir.mkdir(exist_ok=True)
    seen = 0
    skipped: list[str] = []

    page = 1
    written_docs: list[dict[str, Any]] = []
    forward_graph: dict[str, list[str]] = {}
    backlinks: dict[str, list[str]] = {}

    print(f"Fetching '{law}' (Stichtag: {as_of}) from RIS OGD API v2.6 (delay={delay_s}s)...")

    while True:
        params = {
            "Applikation": "BrKons",
            "Titel": law,
            "FassungVom": as_of,
            "DokumenteProSeite": "OneHundred",
            "Seitennummer": str(page),
        }
        url = f"{RIS_API_BASE}?{urllib.parse.urlencode(params)}"
        raw = _http_get(url, delay_s, last_call)
        payload = json.loads(raw.decode("utf-8"))
        refs, total_hits = _extract_doc_records(payload)

        if page == 1:
            print(f"  RIS reported {total_hits} documents matching '{law}'.")
        if not refs:
            break

        seen += len(refs)
        for ref in refs:
            if limit is not None and len(written_docs) >= limit:
                break

            data = ref.get("Data", {})
            meta_root = data.get("Metadaten", {})
            br = meta_root.get("Bundesrecht", {})
            tech = meta_root.get("Technisch", {})
            doknr = str(tech.get("ID", ""))

            br_kons = br.get("BrKons", {}) if isinstance(br.get("BrKons"), dict) else {}
            kurztitel = str(br.get("Kurztitel") or law)
            paragraf = str(br_kons.get("ArtikelParagraphAnlage") or "").strip()
            abschnitt = str(br_kons.get("Typ") or "").strip()
            inkraft = str(br_kons.get("Inkrafttretensdatum") or "")
            ausserkraft = str(br_kons.get("Ausserkrafttretensdatum") or "")
            dok_url = str(meta_root.get("Allgemein", {}).get("DokumentUrl") or "")

            section_label = paragraf or "Titel"
            if section_label == "§ 0":  # table of contents, no statute text
                continue
            content_url = _first_content_url(
                data.get("Dokumentliste", {}).get("ContentReference"),
                preferred_type="Html",
            )
            if not content_url:
                continue

            # Cache raw HTML so parser changes never require re-fetching from RIS
            cache_file = cache_dir / f"{doknr}.html"
            if doknr and cache_file.exists():
                html_bytes = cache_file.read_bytes()
            else:
                html_bytes = _http_get(content_url, delay_s, last_call)
                if doknr:
                    cache_file.write_bytes(html_bytes)
            title, body = parse_ris_html(html_bytes.decode("utf-8", errors="replace"))
            if not body:
                skipped.append(section_label)
                continue
            title = title[:120]

            refs_found = extract_paragraph_references(body, self_section=section_label)
            compound_hints = extract_german_compound_hints(f"{title}\n{body}")
            sha = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]

            doc_id = f"{_slugify(kurztitel, 30)}:{section_label}"
            filename = f"{len(written_docs)+1:04d}_{_slugify(section_label, 25)}_{_slugify(title, 35)}.md"
            file_path = out_dir / filename

            doc_meta = {
                "doc_id": doc_id,
                "law": kurztitel,
                "section": section_label,
                "title": title,
                "breadcrumb": " > ".join(p for p in [kurztitel, abschnitt, section_label] if p),
                "effective_from": inkraft,
                "effective_to": ausserkraft,
                "as_of": as_of,
                "doknr": doknr,
                "ris_url": dok_url or content_url,
                "sha256": sha,
                "references": refs_found,
                "compound_hints": compound_hints,
            }

            file_path.write_text(_render_markdown(doc_meta, body), encoding="utf-8")

            forward_graph[section_label] = refs_found
            for target in refs_found:
                backlinks.setdefault(target, []).append(section_label)

            written_docs.append({
                "file": filename,
                "doc_id": doc_id,
                "section": section_label,
                "title": title,
                "sha256": sha,
                "references_count": len(refs_found),
            })
            print(f"  [{len(written_docs):>3}] {section_label:12s} -> {filename} ({len(refs_found)} refs)", flush=True)

        if (limit is not None and len(written_docs) >= limit) or seen >= total_hits:
            break
        page += 1

    # Write deterministic cross-reference graph + corpus manifest
    graph = {
        "law": law,
        "as_of": as_of,
        "forward": forward_graph,
        "backlinks": {k: sorted(set(v)) for k, v in sorted(backlinks.items())},
    }
    (out_dir / "references_graph.json").write_text(
        json.dumps(graph, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    manifest = {
        "law": law,
        "as_of": as_of,
        "document_count": len(written_docs),
        "documents": written_docs,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    if skipped:
        print(f"  WARNING: no text extracted for: {', '.join(skipped)}", file=sys.stderr)
    print(f"Done: {len(written_docs)} documents written to {out_dir}")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Step 0: Build engine-neutral Austrian legal corpus from RIS OGD API v2.6"
    )
    parser.add_argument("--law", default="BVergG 2018", help="Law title query (default: 'BVergG 2018')")
    parser.add_argument("--out", type=Path, default=Path("corpus/bvergg_2018"), help="Output directory")
    parser.add_argument("--as-of", default=None, help="Validity date YYYY-MM-DD (default: today)")
    parser.add_argument("--limit", type=int, default=None, help="Max number of paragraphs to fetch (for quick tests)")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY_S, help="Delay between requests in seconds (>=2.0)")
    args = parser.parse_args()

    if args.delay < 2.0:
        print("Warning: BKA RIS fair-use requires >= 2.0s delay; clamping to 2.0s.", file=sys.stderr)
        args.delay = 2.0

    try:
        fetch_law(
            law=args.law,
            out_dir=args.out,
            as_of=args.as_of,
            limit=args.limit,
            delay_s=args.delay,
        )
        return 0
    except urllib.error.URLError as e:
        print(f"Network error contacting RIS OGD API: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
