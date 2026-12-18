"""
Index management: index, reindex, update, delete — with background execution.

Usage:
    from rax.index.manager import IndexManager

    mgr = IndexManager()

    # Status
    mgr.status()                        # what's indexed, what's pending

    # Index
    mgr.index_project("bvergg_2018")          # index all docs
    mgr.index_project("bvergg_2018", contextualize=False)  # fast (no LLM per chunk)
    mgr.index_all()                           # index every project

    # Update (only new/changed files)
    mgr.update_project("bvergg_2018")

    # Reindex (delete + full reindex)
    mgr.reindex_project("bvergg_2018")

    # Delete
    mgr.delete_project("bvergg_2018")         # remove entire project from DB
    mgr.delete_bidder("sample_tender", "Bidder A")
    mgr.delete_document("bvergg_2018", "BVergG_2018.pdf")

    # Background execution
    job = mgr.index_project_bg("bvergg_2018")
    job.is_alive()                      # check status
    job.join()                          # wait

All methods return a dict with {action, project, status, details, elapsed_s}.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ofs.api import list_bidders_for_project, list_projects
from rax.chunk.tschanker import chunk_document
from rax.config import get_db_connection_string
from rax.embed.embadder import EmbeddingGenerator

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None

logger = logging.getLogger(__name__)


@dataclass
class IndexResult:
    """Result of an indexing operation."""
    action: str
    project: str
    status: str  # "ok", "error", "skipped"
    details: str = ""
    chunks_indexed: int = 0
    chunks_skipped: int = 0
    chunks_failed: int = 0
    elapsed_s: float = 0.0
    errors: List[str] = field(default_factory=list)

    def __str__(self):
        sym = {"ok": "✅", "error": "❌", "skipped": "⊘", "partial": "⚠️"}.get(self.status, "?")
        return f"{sym} {self.action} {self.project}: {self.details or self.status} ({self.chunks_indexed} chunks, {self.elapsed_s:.1f}s)"


class IndexManager:
    """
    Manages the vector index: index, reindex, update, delete.

    Thread-safe. Background operations use threading (not asyncio)
    so they work in sync and async code alike.
    """

    def __init__(self, db_connection_string: Optional[str] = None, ofs_dir: str = ".dir"):
        self.db = db_connection_string or get_db_connection_string()
        self.ofs_dir = os.path.realpath(ofs_dir)
        self._gen: Optional[EmbeddingGenerator] = None
        self._active_jobs: List[threading.Thread] = []

    # ── generator (lazy singleton) ────────────────────────────────

    @property
    def gen(self) -> EmbeddingGenerator:
        if self._gen is None:
            self._gen = EmbeddingGenerator(self.db)
        return self._gen

    # ── filesystem helpers ────────────────────────────────────────

    def _project_dir(self, project: str) -> str:
        return os.path.join(self.ofs_dir, project)

    def _list_a_docs(self, project: str) -> List[str]:
        """List A/ (project-level) documents, excluding .json metadata."""
        a_dir = os.path.join(self._project_dir(project), "A")
        if not os.path.isdir(a_dir):
            return []
        return sorted(
            f for f in os.listdir(a_dir)
            if os.path.isfile(os.path.join(a_dir, f))
            and not f.startswith(".")
            and not f.endswith(".json")
        )

    def _list_bidders(self, project: str) -> List[str]:
        """List bidders, excluding 'Archiv'."""
        try:
            bidders = list(list_bidders_for_project(project))
            return [b for b in bidders if "Archiv" not in b]
        except Exception:
            return []

    def _list_bidder_docs(self, project: str, bidder: str) -> List[str]:
        """List documents for a bidder from filesystem."""
        b_dir = os.path.join(self._project_dir(project), "B", bidder)
        if not os.path.isdir(b_dir):
            return []
        return sorted(
            f for f in os.listdir(b_dir)
            if os.path.isfile(os.path.join(b_dir, f))
            and not f.startswith(".")
            and not f.endswith(".json")
        )

    def _all_projects(self) -> List[str]:
        """List real projects (skip test/Archiv/empty)."""
        resp = list_projects()
        skip = {"test", "Archiv"}
        return [p for p in resp["projects"] if p not in skip]

    # ── DB helpers ────────────────────────────────────────────────

    def _db_exec(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        """Execute a query and return results as list of dicts."""
        with psycopg2.connect(self.db) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, params)
                if cur.description:
                    return [dict(r) for r in cur.fetchall()]
                conn.commit()
                return []

    def _db_exec_write(self, sql: str, params: tuple = ()) -> int:
        """Execute a write query, return affected row count."""
        with psycopg2.connect(self.db) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                n = cur.rowcount
                conn.commit()
                return n

    # ── core: index a single file ─────────────────────────────────

    def _index_file(
        self,
        identifier: str,
        project: str,
        bidder: Optional[str] = None,
        contextualize: bool = True,
        progress: Optional[Callable] = None,
    ) -> tuple[int, int, int]:  # indexed, skipped, failed
        """
        Chunk + contextualize + embed + store a single file.

        When contextualize=True, processes chunks one-by-one:
          chunk → contextualize → embed → store (each committed immediately)
        This ensures partial progress survives interruptions.

        Returns (chunks_indexed, chunks_skipped, chunks_failed).
        """
        try:
            out = tempfile.mktemp(suffix=".json")
            r = chunk_document(identifier, out, skip_contextualize=not contextualize)

            if not r.get("success"):
                return (0, 0, 1)

            if r.get("skipped"):
                return (0, 1, 0)

            if not contextualize:
                # Old path: batch embed+store from file (no contextualization)
                count = self.gen.process_chunks_file(out)
                if progress:
                    progress(f"  +{count} chunks: {identifier}")
                return (count, 0, 0)

            # Incremental path: contextualize + embed + store chunk-by-chunk
            with open(out, 'r', encoding='utf-8') as f:
                data = json.load(f)

            metadata = data["metadata"]
            chunks = data["chunks"]
            doc_text = None  # loaded lazily for contextualization

            # Find which chunks already exist in DB (skip them on resume)
            existing_chunk_ids = set()
            try:
                rows = self._db_exec(
                    "SELECT chunk_id FROM document_embeddings "
                    "WHERE projekt_name = %s AND document_name = %s",
                    (metadata.get("projektname"), metadata.get("document_name"))
                )
                existing_chunk_ids = {str(r["chunk_id"]) for r in rows}
            except Exception:
                pass

            if existing_chunk_ids:
                logger.info(f"  {len(existing_chunk_ids)} chunks already in DB, skipping")

            indexed = 0
            failed = 0
            for i, chunk in enumerate(chunks):
                # Skip chunks already stored
                if str(chunk.get("chunk_id", i + 1)) in existing_chunk_ids:
                    indexed += 1
                    continue
                try:
                    content = chunk["content"]
                    # Contextualize this chunk
                    try:
                        from rax.rag.contextual import contextualize_chunk
                        if doc_text is None:
                            # Re-read document for full context
                            from ofs.api import read_document
                            doc_result = read_document(identifier, as_json=True)
                            doc_text = doc_result.get('content', '')
                        ctx, success = contextualize_chunk(
                            document_text=doc_text,
                            chunk_text=content,
                            heading=chunk.get('heading', ''),
                            document_name=metadata.get('document_name', ''),
                            projekt_name=project
                        )
                        content = ctx
                        chunk['contextualized'] = success
                    except Exception as e:
                        logger.warning(f"Contextualize failed for chunk {i}: {e}")
                        chunk['contextualized'] = False

                    chunk['content'] = content
                    chunk['size'] = len(content)

                    # Embed + store immediately
                    embedding = self.gen._generate_embedding(content)
                    from rax.embed.storage import store_embedding
                    store_embedding(self.db, chunk, embedding, metadata)
                    indexed += 1

                    if progress and (i + 1) % 5 == 0:
                        progress(f"  [{i+1}/{len(chunks)}] {identifier}")
                except Exception as e:
                    logger.warning(f"Failed chunk {i} in {identifier}: {e}")
                    failed += 1
                    continue

            if progress:
                progress(f"  +{indexed} chunks: {identifier} ({failed} failed)")
            return (indexed, 0, failed)

        except Exception as e:
            logger.warning(f"Failed to index {identifier}: {e}")
            return (0, 0, 1)

    # ── core: build file manifest ─────────────────────────────────

    def _manifest(
        self, project: str, include_bidders: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Build a list of all indexable files for a project.

        Each entry: {"identifier": str, "project": str, "bidder": str|None, "doc": str}
        """
        files = []

        # A/ documents
        for doc in self._list_a_docs(project):
            files.append({
                "identifier": f"{project}@{doc}",
                "project": project,
                "bidder": None,
                "doc": doc,
            })

        # B/ bidder documents
        if include_bidders:
            for bidder in self._list_bidders(project):
                for doc in self._list_bidder_docs(project, bidder):
                    files.append({
                        "identifier": f"{project}@{bidder}@{doc}",
                        "project": project,
                        "bidder": bidder,
                        "doc": doc,
                    })

        return files

    def _db_manifest(self, project: str) -> set:
        """Return set of (document_name, bieter_name|None) already indexed."""
        rows = self._db_exec(
            "SELECT DISTINCT document_name, bieter_name FROM document_embeddings WHERE projekt_name = %s",
            (project,),
        )
        return {(r["document_name"], r["bieter_name"]) for r in rows}

    # ── public API ────────────────────────────────────────────────

    def status(self, project: Optional[str] = None) -> Dict[str, Any]:
        """
        Show what's indexed. If project given, show per-bidder breakdown.
        Otherwise show all projects.
        """
        if project:
            rows = self._db_exec(
                "SELECT document_type, bieter_name, document_name, count(*) as cnt "
                "FROM document_embeddings WHERE projekt_name = %s "
                "GROUP BY document_type, bieter_name, document_name "
                "ORDER BY document_type, bieter_name, document_name",
                (project,),
            )
            total = sum(r["cnt"] for r in rows)
            fs_files = self._manifest(project)
            indexed_keys = {(r["document_name"], r["bieter_name"]) for r in rows}
            pending = [f for f in fs_files if (f["doc"], f["bidder"]) not in indexed_keys]
            return {
                "project": project,
                "total_chunks": total,
                "indexed_documents": len(indexed_keys),
                "filesystem_documents": len(fs_files),
                "pending_documents": len(pending),
                "pending": [{"doc": f["doc"], "bidder": f["bidder"]} for f in pending[:20]],
            }
        else:
            rows = self._db_exec(
                "SELECT projekt_name, document_type, count(*) as cnt "
                "FROM document_embeddings "
                "GROUP BY projekt_name, document_type "
                "ORDER BY projekt_name, document_type"
            )
            projects = {}
            for r in rows:
                p = r["projekt_name"]
                projects.setdefault(p, {"dokument": 0, "bieter": 0})[r["document_type"]] = r["cnt"]

            # Add filesystem info for projects not yet indexed
            for p in self._all_projects():
                if p not in projects:
                    manifest = self._manifest(p)
                    projects[p] = {"dokument": 0, "bieter": 0, "pending_files": len(manifest)}

            total = sum(
                v.get("dokument", 0) + v.get("bieter", 0) for v in projects.values()
            )
            return {"projects": projects, "total_chunks": total}

    def status_summary(self) -> str:
        """Human-readable one-line summary per project."""
        s = self.status()
        lines = []
        for p, info in sorted(s["projects"].items()):
            d = info.get("dokument", 0)
            b = info.get("bieter", 0)
            pending = info.get("pending_files", 0)
            if pending > 0:
                lines.append(f"  {p:40s} {d:>3} dok  {b:>3} bieter  ({pending} pending)")
            else:
                lines.append(f"  {p:40s} {d:>3} dok  {b:>3} bieter")
        lines.append(f"  {'TOTAL':40s} {s['total_chunks']:>3} chunks")
        return "\n".join(lines)

    # ── index ─────────────────────────────────────────────────────

    def index_project(
        self,
        project: str,
        include_bidders: bool = True,
        contextualize: bool = True,
        progress: Optional[Callable] = None,
    ) -> IndexResult:
        """Index all files for a project. Skips already-indexed files."""
        t0 = time.time()
        manifest = self._manifest(project, include_bidders)
        if not manifest:
            return IndexResult("index", project, "skipped", "no files found", elapsed_s=time.time() - t0)

        already = self._db_manifest(project)
        todo = [f for f in manifest if (f["doc"], f["bidder"]) not in already]

        if not todo:
            return IndexResult("index", project, "skipped", f"all {len(manifest)} files already indexed", elapsed_s=time.time() - t0)

        indexed = skipped = failed = 0
        for i, f in enumerate(todo, 1):
            if progress:
                progress(f"[{i}/{len(todo)}] {f['bidder'] or 'A'}/{f['doc'][:50]}")
            n_idx, n_skip, n_fail = self._index_file(
                f["identifier"], project, f["bidder"], contextualize, progress
            )
            indexed += n_idx
            skipped += n_skip
            failed += n_fail

        elapsed = time.time() - t0
        return IndexResult(
            "index", project, "ok" if failed == 0 else "error",
            f"{len(todo)} files: {indexed} chunks indexed, {skipped} skipped, {failed} failed",
            chunks_indexed=indexed, chunks_skipped=skipped, chunks_failed=failed,
            elapsed_s=elapsed,
        )

    def index_all(
        self, contextualize: bool = True, progress: Optional[Callable] = None
    ) -> List[IndexResult]:
        """Index all projects."""
        results = []
        for p in self._all_projects():
            r = self.index_project(p, contextualize=contextualize, progress=progress)
            results.append(r)
        return results

    # ── update ────────────────────────────────────────────────────

    def update_project(
        self,
        project: str,
        include_bidders: bool = True,
        contextualize: bool = True,
        progress: Optional[Callable] = None,
    ) -> IndexResult:
        """
        Update: index only new files (same as index_project — it skips existing).
        Alias for index_project with clearer intent.
        """
        return self.index_project(
            project, include_bidders=include_bidders,
            contextualize=contextualize, progress=progress,
        )

    def update_all(
        self, contextualize: bool = True, progress: Optional[Callable] = None
    ) -> List[IndexResult]:
        """Update all projects (index new files only)."""
        return self.index_all(contextualize=contextualize, progress=progress)

    # ── reindex ───────────────────────────────────────────────────

    def reindex_project(
        self,
        project: str,
        include_bidders: bool = True,
        contextualize: bool = True,
        progress: Optional[Callable] = None,
    ) -> IndexResult:
        """Delete all project embeddings, then full reindex."""
        t0 = time.time()
        n = self._db_exec_write(
            "DELETE FROM document_embeddings WHERE projekt_name = %s", (project,)
        )
        if progress:
            progress(f"Deleted {n} existing chunks for {project}")

        result = self.index_project(
            project, include_bidders=include_bidders,
            contextualize=contextualize, progress=progress,
        )
        result.action = "reindex"
        result.elapsed_s = time.time() - t0
        return result

    def reindex_all(
        self, contextualize: bool = True, progress: Optional[Callable] = None
    ) -> List[IndexResult]:
        """Reindex all projects."""
        results = []
        for p in self._all_projects():
            r = self.reindex_project(p, contextualize=contextualize, progress=progress)
            results.append(r)
        return results

    # ── delete ────────────────────────────────────────────────────

    def delete_project(self, project: str) -> IndexResult:
        """Remove all embeddings for a project."""
        t0 = time.time()
        n = self._db_exec_write(
            "DELETE FROM document_embeddings WHERE projekt_name = %s", (project,)
        )
        return IndexResult(
            "delete_project", project, "ok",
            f"deleted {n} chunks",
            chunks_indexed=0, chunks_skipped=n,
            elapsed_s=time.time() - t0,
        )

    def delete_bidder(self, project: str, bidder: str) -> IndexResult:
        """Remove all embeddings for a bidder in a project."""
        t0 = time.time()
        n = self._db_exec_write(
            "DELETE FROM document_embeddings WHERE projekt_name = %s AND bieter_name = %s",
            (project, bidder),
        )
        return IndexResult(
            "delete_bidder", project, "ok",
            f"deleted {n} chunks for bidder '{bidder}'",
            chunks_skipped=n, elapsed_s=time.time() - t0,
        )

    def delete_document(
        self, project: str, document: str, bidder: Optional[str] = None
    ) -> IndexResult:
        """Remove embeddings for a specific document."""
        t0 = time.time()
        if bidder:
            n = self._db_exec_write(
                "DELETE FROM document_embeddings WHERE projekt_name = %s AND document_name = %s AND bieter_name = %s",
                (project, document, bidder),
            )
        else:
            n = self._db_exec_write(
                "DELETE FROM document_embeddings WHERE projekt_name = %s AND document_name = %s AND (bieter_name IS NULL OR bieter_name = '')",
                (project, document),
            )
        return IndexResult(
            "delete_document", project, "ok",
            f"deleted {n} chunks for '{document}' (bidder={bidder})",
            chunks_skipped=n, elapsed_s=time.time() - t0,
        )

    # ── background execution ──────────────────────────────────────

    def _run_bg(self, fn, *args, **kwargs) -> threading.Thread:
        """Run fn(*args, **kwargs) in a background thread."""
        t = threading.Thread(target=fn, args=args, kwargs=kwargs, daemon=True)
        self._active_jobs.append(t)
        t.start()
        return t

    def index_project_bg(self, project: str, **kwargs) -> threading.Thread:
        """Index project in background."""
        return self._run_bg(self.index_project, project, **kwargs)

    def index_all_bg(self, **kwargs) -> threading.Thread:
        """Index all projects in background."""
        return self._run_bg(self.index_all, **kwargs)

    def reindex_project_bg(self, project: str, **kwargs) -> threading.Thread:
        """Reindex project in background."""
        return self._run_bg(self.reindex_project, project, **kwargs)

    def reindex_all_bg(self, **kwargs) -> threading.Thread:
        """Reindex all projects in background."""
        return self._run_bg(self.reindex_all, **kwargs)

    def update_all_bg(self, **kwargs) -> threading.Thread:
        """Update all projects in background."""
        return self._run_bg(self.update_all, **kwargs)

    @property
    def active_jobs(self) -> List[threading.Thread]:
        """Return list of still-running background threads."""
        self._active_jobs = [t for t in self._active_jobs if t.is_alive()]
        return self._active_jobs

    # ── repair ────────────────────────────────────────────────────

    def refresh_tsvector(self) -> int:
        """Re-populate content_tsvector for all rows."""
        n = self._db_exec_write(
            "UPDATE document_embeddings SET content_tsvector = "
            "to_tsvector('german', COALESCE(heading, '') || ' ' || COALESCE(content, '')) "
            "WHERE content_tsvector IS NULL"
        )
        return n

    def fix_context(self, project: Optional[str] = None, min_tokens: int = 0, progress: Optional[Callable] = None) -> IndexResult:
        """
        Re-contextualize chunks marked as non-contextualized.

        Phase 1: fix_context(project)           — all non-contextualized
        Phase 2: fix_context(project, min_tokens=100) — short chunks only
        Phase 3: fix_context(project)             — everything remaining

        Args:
            project: Optional project filter. None = all projects.
            min_tokens: Only contextualize chunks with token_count <= this value.
                        0 = all (default).
            progress: Optional progress callback.

        Returns:
            IndexResult with count of fixed chunks.
        """
        t0 = time.time()

        token_filter = "AND token_count <= %s " if min_tokens else ""

        # Find non-contextualized chunks
        if project:
            rows = self._db_exec(
                "SELECT id, projekt_name, bieter_name, document_name, heading, content, metadata "
                f"FROM document_embeddings WHERE contextualized = FALSE AND projekt_name = %s {token_filter}"
                "ORDER BY projekt_name, document_name",
                (project, min_tokens) if min_tokens else (project,)
            )
        else:
            rows = self._db_exec(
                "SELECT id, projekt_name, bieter_name, document_name, heading, content, metadata "
                f"FROM document_embeddings WHERE contextualized = FALSE {token_filter}"
                "ORDER BY projekt_name, document_name",
                (min_tokens,) if min_tokens else ()
            )

        if not rows:
            return IndexResult("fix_context", project or "*", "skipped",
                              "all chunks already contextualized", elapsed_s=time.time() - t0)

        total = len(rows)
        if total == 0:
            return IndexResult("fix_context", project or "*", "skipped",
                              "all matching chunks already contextualized", elapsed_s=time.time() - t0)

        eta_min = total * 2.2 / 60
        label = f"{total} chunks" + (f" (≤{min_tokens} tok)" if min_tokens else "")
        logger.info(f"fix_context: {label}, ETA ~{eta_min:.0f}min")
        if progress:
            progress(f"Found {label}, ETA ~{eta_min:.0f}min")

        fixed = 0
        failed = 0

        # Group by document for efficient context generation
        from collections import defaultdict
        by_doc: Dict[str, List[Dict]] = defaultdict(list)
        for row in rows:
            key = f"{row['projekt_name']}@{row['bieter_name'] or 'A'}@{row['document_name']}"
            by_doc[key].append(row)

        for doc_key, doc_rows in by_doc.items():
            # Read the original document text for contextualization
            projekt = doc_rows[0]["projekt_name"]
            bieter = doc_rows[0]["bieter_name"]
            doc_name = doc_rows[0]["document_name"]

            try:
                from ofs.api import read_document, read_meta
                if bieter:
                    identifier = f"{projekt}@{bieter}@{doc_name}"
                else:
                    identifier = f"{projekt}@{doc_name}"
                doc_text = read_document(identifier)
                if not doc_text:
                    doc_text = ""
                # Load strukt2meta sidecar metadata for richer context
                doc_meta = {}
                try:
                    meta_result = read_meta(identifier)
                    if meta_result.get('success'):
                        doc_meta = meta_result.get('meta', {})
                except Exception:
                    pass
            except Exception:
                doc_text = ""
                doc_meta = {}

            for i, row in enumerate(doc_rows):
                chunk_content = row["content"]

                # Strip old breadcrumb prefix if present
                if chunk_content.startswith("[") and "]\n" in chunk_content:
                    chunk_content = chunk_content.split("]\n", 1)[-1]

                try:
                    # Reserve 2 rate limit slots: context (LLM) + embed
                    from rax.rate_limit import tu_wait
                    tu_wait(n=2)

                    from rax.rag.contextual import generate_chunk_context
                    context, llm_ok = generate_chunk_context(
                        document_text=doc_text,
                        chunk_text=chunk_content,
                        _skip_rate_limit=True,  # tu_wait(n=2) already reserved both slots
                        doc_meta={
                            "kategorie": doc_meta.get("kategorie", ""),
                            "aussteller": doc_meta.get("aussteller", ""),
                            "dokumentname": doc_name,
                            "projekt": projekt,
                            "bieter": bieter or "keiner (A-Unterlage)",
                        },
                    )

                    if llm_ok and context:
                        new_content = f"{context}\n{chunk_content}"

                        # Re-embed (tu_wait already reserved the slot)
                        embedding = self.gen._generate_embedding(new_content, _skip_rate_limit=True)

                        # Update in DB
                        self._db_exec_write(
                            "UPDATE document_embeddings SET content = %s, embedding = %s, "
                            "content_tsvector = to_tsvector('german', COALESCE(heading, '') || ' ' || %s), "
                            "contextualized = TRUE WHERE id = %s",
                            (new_content, str(embedding), new_content, row["id"])
                        )
                        fixed += 1
                    else:
                        # LLM failed — mark with heading breadcrumb, keep contextualized=FALSE
                        parts = []
                        if projekt:
                            parts.append(f"Projekt: {projekt}")
                        if doc_name:
                            parts.append(f"Dokument: {doc_name}")
                        if row.get("heading"):
                            parts.append(f"Abschnitt: {row['heading']}")
                        if parts:
                            breadcrumb = f"[{' | '.join(parts)}]\n{chunk_content}"
                            self._db_exec_write(
                                "UPDATE document_embeddings SET content = %s, "
                                "content_tsvector = to_tsvector('german', COALESCE(heading, '') || ' ' || %s) "
                                "WHERE id = %s",
                                (breadcrumb, breadcrumb, row["id"])
                            )
                        failed += 1

                except Exception as e:
                    logger.warning(f"Failed to fix chunk {row['id']}: {e}")
                    failed += 1

                done = fixed + failed
                if done % 5 == 0 or done == total:
                    elapsed = time.time() - t0
                    rate = done / elapsed * 60 if elapsed > 0 else 0
                    remaining = (total - done) / rate if rate > 0 else 0
                    logger.info(f"  [{done}/{total}] fixed={fixed} failed={failed} "
                                f"rate={rate:.1f}/min eta={remaining:.0f}min")
                if progress and (done % 10 == 0 or done == total):
                    progress(f"  [{done}/{total}] fixed={fixed}, failed={failed}")

        elapsed = time.time() - t0
        return IndexResult(
            "fix_context", project or "*", "ok" if failed == 0 else "partial",
            f"{total} raw chunks: {fixed} fixed, {failed} failed ({elapsed/60:.1f}min)",
            chunks_indexed=fixed, chunks_failed=failed, elapsed_s=elapsed,
        )

    def fix_context_failed(self, project: Optional[str] = None) -> IndexResult:
        """
        Retry only chunks that previously failed contextualization.
        Queries DB for contextualized=FALSE chunks that have heading breadcrumb fallback
        (i.e. content starts with '['). Retries with fresh LLM context.
        """
        t0 = time.time()

        where_extra = "AND projekt_name = %s" if project else ""
        params = (project,) if project else ()

        rows = self._db_exec(
            f"SELECT id, projekt_name, bieter_name, document_name, heading, content "
            f"FROM document_embeddings WHERE contextualized = FALSE {where_extra} "
            f"ORDER BY projekt_name, document_name",
            params
        )

        if not rows:
            return IndexResult("fix_context_failed", project or "*", "skipped",
                              "no failed chunks to retry", elapsed_s=time.time() - t0)

        total = len(rows)
        logger.info(f"fix_context_failed: retrying {total} failed chunks")

        fixed = 0
        still_failed = 0

        # Group by document for context
        from collections import defaultdict
        by_doc: Dict[str, List[Dict]] = defaultdict(list)
        for row in rows:
            key = f"{row['projekt_name']}@{row['bieter_name'] or 'A'}@{row['document_name']}"
            by_doc[key].append(row)

        for doc_key, doc_rows in by_doc.items():
            projekt = doc_rows[0]["projekt_name"]
            bieter = doc_rows[0]["bieter_name"]
            doc_name = doc_rows[0]["document_name"]

            try:
                from ofs.api import read_document, read_meta
                identifier = f"{projekt}@{bieter}@{doc_name}" if bieter else f"{projekt}@{doc_name}"
                doc_text = read_document(identifier) or ""
                doc_meta = {}
                try:
                    meta_result = read_meta(identifier)
                    if meta_result.get('success'):
                        doc_meta = meta_result.get('meta', {})
                except Exception:
                    pass
            except Exception:
                doc_text = ""
                doc_meta = {}

            for row in doc_rows:
                chunk_content = row["content"]

                # Strip breadcrumb prefix
                if chunk_content.startswith("[") and "]\n" in chunk_content:
                    chunk_content = chunk_content.split("]\n", 1)[-1]

                try:
                    from rax.rate_limit import tu_wait
                    tu_wait(n=2)

                    from rax.rag.contextual import generate_chunk_context
                    context, llm_ok = generate_chunk_context(
                        document_text=doc_text,
                        chunk_text=chunk_content,
                        _skip_rate_limit=True,
                        doc_meta={
                            "kategorie": doc_meta.get("kategorie", ""),
                            "aussteller": doc_meta.get("aussteller", ""),
                            "dokumentname": doc_name,
                            "projekt": projekt,
                            "bieter": bieter or "keiner (A-Unterlage)",
                        },
                    )

                    if llm_ok and context:
                        new_content = f"{context}\n{chunk_content}"
                        embedding = self.gen._generate_embedding(new_content, _skip_rate_limit=True)
                        self._db_exec_write(
                            "UPDATE document_embeddings SET content = %s, embedding = %s, "
                            "content_tsvector = to_tsvector('german', COALESCE(heading, '') || ' ' || %s), "
                            "contextualized = TRUE WHERE id = %s",
                            (new_content, str(embedding), new_content, row["id"])
                        )
                        fixed += 1
                    else:
                        still_failed += 1

                except Exception as e:
                    logger.warning(f"Retry failed for chunk {row['id']}: {e}")
                    still_failed += 1

        elapsed = time.time() - t0
        return IndexResult(
            "fix_context_failed", project or "*",
            "ok" if still_failed == 0 else "partial",
            f"{total} failed chunks: {fixed} recovered, {still_failed} still failed ({elapsed/60:.1f}min)",
            chunks_indexed=fixed, chunks_failed=still_failed, elapsed_s=elapsed,
        )

    def fix_context_bg(self, project: Optional[str] = None) -> threading.Thread:
        """Re-contextualize raw chunks in background."""
        return self._run_bg(self.fix_context, project)

    def contextualization_stats(self) -> Dict[str, Any]:
        """Return contextualization coverage stats."""
        rows = self._db_exec(
            "SELECT projekt_name, "
            "  count(*) as total, "
            "  sum(CASE WHEN contextualized THEN 1 ELSE 0 END) as ctx, "
            "  count(*) - sum(CASE WHEN contextualized THEN 1 ELSE 0 END) as raw "
            "FROM document_embeddings GROUP BY projekt_name ORDER BY projekt_name"
        )
        return {r["projekt_name"]: {"total": r["total"], "contextualized": r["ctx"], "raw": r["raw"]} for r in rows}

    def resize(self, new_dims: Optional[int] = None) -> str:
        """Resize the embedding column. Clears all data. Must reindex after."""
        from rax.embed.storage import resize_embedding_column
        dims = new_dims or self.gen.embedding_dimensions
        resize_embedding_column(self.db, dims)
        # Also create HNSW index if dims <= 2000
        if dims <= 2000:
            try:
                conn = psycopg2.connect(self.db)
                conn.set_session(autocommit=True)
                with conn.cursor() as cur:
                    cur.execute("CREATE INDEX idx_embedding_cosine ON document_embeddings USING hnsw (embedding vector_cosine_ops)")
                conn.close()
                return f"Resized to {dims}D + HNSW index created"
            except Exception as e:
                return f"Resized to {dims}D, HNSW failed: {e}"
        return f"Resized to {dims}D (no HNSW — dims > 2000)"

    def vacuum(self) -> None:
        """VACUUM ANALYZE the embeddings table."""
        # VACUUM can't run inside a transaction, use autocommit
        conn = psycopg2.connect(self.db)
        conn.set_session(autocommit=True)
        with conn.cursor() as cur:
            cur.execute("VACUUM ANALYZE document_embeddings")
        conn.close()
        logger.info("VACUUM ANALYZE done")
