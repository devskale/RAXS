from __future__ import annotations

# NOTE: This file was moved from rag/tschanker.py to rax/chunk/tschanker.py.

try:
    from ofs.api import docs_list, read_document
except ImportError:
    docs_list = None
    read_document = None
from typing import List, Dict, Any
import json
import argparse
import sys
from datetime import datetime
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter
import tiktoken
import os
from pathlib import Path
import unicodedata

from rax.config import get as _get_config

# Default Configuration
DEFAULT_PROJEKT = "bvergg_2018"
DEFAULT_DOKUMENT = "BVergG_2018.pdf"
DEFAULT_PARSER = None  # None = OFS auto-selects highest-score parser


CHUNK_MAX_TOKENS = 800  # max tokens per chunk — keeps LLM synthesis under 60s


MAX_TOKENS = CHUNK_MAX_TOKENS
MIN_TOKENS = 20  # Skip chunks below this — noise (empty headings, image placeholders)
IMAGE_PLACEHOLDER = "<!-- image -->"
TOC_HEADINGS = {"Inhaltsverzeichnis", "Inhaltsübersicht", "Table of Contents", "Contents"}


def count_tokens(text: str, model: str = "cl100k_base") -> int:
    try:
        encoding = tiktoken.get_encoding(model)
        return len(encoding.encode(text))
    except Exception:
        return len(text) // 4


def _pre_clean(markdown_content: str) -> str:
    """
    Pre-clean markdown before chunking.
    - Remove <!-- image --> placeholders
    - Collapse consecutive blank lines to max 1
    - Strip leading/trailing whitespace
    """
    import re
    # Remove image placeholders
    cleaned = markdown_content.replace(IMAGE_PLACEHOLDER, '')
    # Collapse 3+ consecutive blank lines to 1
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()


def _build_breadcrumb(metadata: Dict[str, Any]) -> str:
    """Build heading breadcrumb from langchain metadata, e.g. '5. EIGNUNG > 5.1. ALLGEMEINES'."""
    parts = []
    for level in range(1, 7):
        key = f"Header {level}"
        if key in metadata:
            parts.append(metadata[key])
    return ' > '.join(parts) if parts else ''


def chunk_markdown_by_headings(markdown_content: str, max_tokens: int | None = None, min_tokens: int = MIN_TOKENS) -> List[Dict[str, Any]]:
    """
    Improved heading-based chunking for legal/structured German tender documents.

    Pipeline:
      1. Pre-clean — remove image placeholders, collapse blank lines
      2. Split on ## headings (langchain MarkdownHeaderTextSplitter)
      3. Merge empty parent headings into their first child
      4. Re-split oversized chunks with RecursiveCharacterTextSplitter
      5. Filter — skip chunks below min_tokens (noise)
      6. Enrich — add heading breadcrumb for context

    Args:
        markdown_content: Raw markdown from docling
        max_tokens: Maximum tokens per chunk (default from config)
        min_tokens: Minimum tokens per chunk (skip noise)
    """
    if max_tokens is None:
        max_tokens = MAX_TOKENS

    # Step 1: Pre-clean
    cleaned = _pre_clean(markdown_content)
    if not cleaned.strip():
        return []

    headers_to_split_on = [
        ("#", "Header 1"),
        ("##", "Header 2"),
        ("###", "Header 3"),
        ("####", "Header 4"),
        ("#####", "Header 5"),
        ("######", "Header 6"),
    ]

    markdown_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=headers_to_split_on,
        strip_headers=False
    )

    md_header_splits = markdown_splitter.split_text(cleaned)

    # Step 2: Merge empty parent headings into their child
    # If a section has only heading text (no body), merge it into the next section
    merged_splits = []
    i = 0
    while i < len(md_header_splits):
        doc = md_header_splits[i]
        body = doc.page_content.strip()
        # Remove heading lines to get pure body content
        body_lines = [l for l in body.split('\n') if not l.strip().startswith('#')]
        pure_body = '\n'.join(body_lines).strip()

        if not pure_body and i + 1 < len(md_header_splits):
            # This section is heading-only — prepend its heading to the next section
            next_doc = md_header_splits[i + 1]
            heading_text = body.strip()  # The heading line(s)
            # Merge: add parent heading + blank line + next section content
            merged_content = heading_text + '\n\n' + next_doc.page_content
            # Merge metadata: keep child's metadata (more specific)
            merged_metadata = {**doc.metadata, **next_doc.metadata}
            merged_splits.append(type('Doc', (), {
                'page_content': merged_content,
                'metadata': merged_metadata
            })())
            i += 2  # Skip both current and next (consumed)
        else:
            merged_splits.append(doc)
            i += 1

    # Step 2b: Merge small orphan chunks backward into the previous chunk.
    # Langchain splits on headings, so values like dates and reference numbers
    # end up as standalone chunks. Merging them back gives the previous section
    # the full context (heading + value + continuation).
    MIN_MERGE_TOKENS = 40  # below this, merge backward (very small stubs only)
    backward_merged = []
    for doc in merged_splits:
        tok = count_tokens(doc.page_content)
        if tok < MIN_MERGE_TOKENS and backward_merged:
            # Prepend this orphan into the previous chunk
            prev = backward_merged[-1]
            prev.page_content = prev.page_content.rstrip() + '\n\n' + doc.page_content.strip()
            # Don't update metadata — keep previous chunk's heading
        else:
            backward_merged.append(doc)
    merged_splits = backward_merged

    # Step 3: Re-split oversized chunks + build final list
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=max_tokens,
        chunk_overlap=50,
        length_function=count_tokens,
        separators=["\n\n", "\n", ". ", " ", ""]
    )

    chunks: List[Dict[str, Any]] = []

    for doc in merged_splits:
        # Extract heading and level from metadata
        heading = None
        level = 0
        for header_level in range(1, 7):
            header_key = f"Header {header_level}"
            if header_key in doc.metadata:
                heading = doc.metadata[header_key]
                level = header_level
                break
        if not heading:
            lines = doc.page_content.split('\n')
            for line in lines:
                if line.strip().startswith('#'):
                    level = len(line) - len(line.lstrip('#'))
                    heading = line.strip('#').strip()
                    break

        breadcrumb = _build_breadcrumb(doc.metadata)
        token_count = count_tokens(doc.page_content)

        if token_count <= max_tokens:
            chunks.append({
                'content': doc.page_content,
                'heading': heading,
                'level': level,
                'size': len(doc.page_content),
                'tokens': token_count,
                'metadata': doc.metadata,
                'breadcrumb': breadcrumb,
            })
        else:
            sub_chunks = text_splitter.split_text(doc.page_content)
            for j, sub_chunk in enumerate(sub_chunks):
                sub_token_count = count_tokens(sub_chunk)
                chunks.append({
                    'content': sub_chunk,
                    'heading': f"{heading} (Part {j+1})" if heading else f"Part {j+1}",
                    'level': level,
                    'size': len(sub_chunk),
                    'tokens': sub_token_count,
                    'metadata': {**doc.metadata, 'split_part': j+1, 'original_heading': heading},
                    'breadcrumb': breadcrumb,
                })

    # Step 4: Filter — remove chunks below min_tokens + TOC noise
    before = len(chunks)
    chunks = [c for c in chunks if c['tokens'] >= min_tokens]
    before2 = len(chunks)
    chunks = [c for c in chunks if c.get('heading', '') not in TOC_HEADINGS]
    filtered = before - len(chunks)
    if filtered > 0:
        import logging
        logging.getLogger(__name__).info(
            f"Filtered {filtered} chunks (below {min_tokens} tok: {before - before2}, TOC: {before2 - len(chunks)}, kept {len(chunks)})"
        )

    return chunks


def analyze_chunks(chunks: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not chunks:
        return {
            'num_chunks': 0,
            'avg_size': 0,
            'min_size': 0,
            'max_size': 0,
            'total_size': 0,
            'avg_tokens': 0,
            'min_tokens': 0,
            'max_tokens': 0,
            'total_tokens': 0,
            'total_size': 0
        }

    sizes = [chunk['size'] for chunk in chunks]
    tokens = [chunk['tokens'] for chunk in chunks]

    return {
        'num_chunks': len(chunks),
        'avg_size': sum(sizes) / len(sizes),
        'min_size': min(sizes),
        'max_size': max(sizes),
        'total_size': sum(sizes),
        'avg_tokens': sum(tokens) / len(tokens),
        'min_tokens': min(tokens),
        'max_tokens': max(tokens),
        'total_tokens': sum(tokens)
    }



import logging
from typing import Optional
logger = logging.getLogger(__name__)


def chunk_document(identifier: str, output_path: str, parser: Optional[str] = None, skip_contextualize: bool = False) -> Dict[str, Any]:
    """
    Read a document via OFS, chunk it by headings, write chunks JSON.

    Uses OFS score-based parser selection when parser=None.
    Skips documents with parse_quality.score=0.

    Args:
        identifier: Document identifier (e.g. 'bvergg_2018@BVergG_2018.pdf' or
                    'sample_tender@AnonymizedBidderA@document.pdf')
        output_path: Path to write chunks JSON
        parser: Force a specific parser, or None for auto-select

    Returns:
        Dict with keys: success, skipped, quality_score, chunk_count, parser, error
    """
    parts = identifier.split('@')
    project = parts[0]
    bieter_name = ""
    document_name = identifier  # fallback
    if len(parts) == 3:
        bieter_name = parts[1]
        document_name = parts[2]
    elif len(parts) == 2:
        document_name = parts[1]
    else:
        return {"success": False, "error": f"Invalid identifier: {identifier}"}

    try:
        doc_result = read_document(identifier, parser=parser, as_json=True)
        if not doc_result.get('success', False):
            return {"success": False, "error": doc_result.get('error', 'unknown')}

        # Check parse quality — skip score=0 documents
        from ofs.parse_quality import read_quality_score
        md_path = doc_result.get('path')
        quality_score = read_quality_score(md_path) if md_path else None
        actual_parser = doc_result.get('parser', parser or 'unknown')

        if quality_score == 0:
            logger.info(f"Skipping {identifier}: parse_quality.score=0")
            chunks_data = {
                "metadata": {
                    "projektname": project,
                    "bietername": bieter_name,
                    "parser_name": actual_parser,
                    "document_name": document_name,
                    "quality_score": 0,
                    "skipped": True,
                    "skip_reason": "parse_quality score is 0",
                },
                "chunks": []
            }
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(chunks_data, f, ensure_ascii=False, indent=2)
            return {"success": True, "skipped": True, "quality_score": 0,
                    "chunk_count": 0, "parser": actual_parser}

        doc = doc_result['content']
        if quality_score is not None:
            logger.info(f"Parse quality: {quality_score}/5 (parser: {actual_parser})")

        # Load strukt2meta sidecar metadata (kategorie, aussteller, name, begründung)
        doc_meta = {}
        try:
            from ofs.api import read_meta as _read_meta
            meta_result = _read_meta(identifier)
            if meta_result.get('success'):
                doc_meta = meta_result.get('meta', {})
                logger.info(f"Loaded doc metadata: kategorie={doc_meta.get('kategorie')}, aussteller={doc_meta.get('aussteller')}")
        except (ImportError, Exception) as e:
            logger.debug(f"No sidecar metadata for {identifier}: {e}")

        chunks = chunk_markdown_by_headings(doc, max_tokens=MAX_TOKENS)
        stats = analyze_chunks(chunks)

        chunks_data = {
            "metadata": {
                "projektname": project,
                "bietername": bieter_name,
                "parser_name": actual_parser,
                "document_name": document_name,
                "quality_score": quality_score,
                "chunking_method": "heading_based",
                "size_unit": "characters",
                "token_unit": "tokens",
                "parameters": {
                    "method": "by_heading",
                    "heading_levels": [1, 2, 3, 4, 5, 6],
                    "min_size": stats['min_size'],
                    "max_size": stats['max_size'],
                    "avg_size": stats['avg_size'],
                    "total_chunks": stats['num_chunks'],
                    "total_size": stats['total_size'],
                    "max_tokens_limit": MAX_TOKENS,
                    "avg_tokens": stats['avg_tokens'],
                    "min_tokens": stats['min_tokens'],
                    "max_tokens": stats['max_tokens'],
                    "total_tokens": stats['total_tokens']
                },
                "created_at": datetime.now().isoformat(),
                "library_used": "langchain_text_splitters.MarkdownHeaderTextSplitter"
            },
            "chunks": []
        }

        if skip_contextualize:
            # Skip contextualization — caller will handle it chunk-by-chunk
            for chunk in chunks:
                chunk['contextualized'] = False
        else:
            # Contextualize chunks: add LLM-generated context to each chunk
            # This fixes the "lost context" problem (Anthropic Contextual Retrieval)
            try:
                from rax.rag.contextual import contextualize_chunk
                doc_text = doc_result['content']
                contextualized_count = 0
                failed_count = 0
                for i, chunk in enumerate(chunks):
                    ctx, success = contextualize_chunk(
                        document_text=doc_text,
                        chunk_text=chunk['content'],
                        heading=chunk.get('heading', ''),
                        document_name=document_name,
                        projekt_name=project
                    )
                    chunk['content'] = ctx
                    chunk['size'] = len(ctx)
                    chunk['contextualized'] = success
                    if success:
                        contextualized_count += 1
                    else:
                        failed_count += 1
                    if (i + 1) % 10 == 0:
                        logger.info(f"Contextualized {i+1}/{len(chunks)} chunks ({failed_count} failed, will retry later)")
                logger.info(f"Contextualized {contextualized_count}/{len(chunks)} chunks ({failed_count} failed, marked for later retry)")
                # Recompute stats after contextualization
                stats = analyze_chunks(chunks)
            except Exception as e:
                logger.warning(f"Contextualization failed (chunks remain usable): {e}")
                # Mark all as non-contextualized
                for chunk in chunks:
                    chunk['contextualized'] = False

        for i, chunk in enumerate(chunks):
            chunks_data["chunks"].append({
                "chunk_id": i + 1,
                "heading": chunk['heading'] or 'None',
                "heading_level": chunk['level'],
                "size": chunk['size'],
                "tokens": chunk['tokens'],
                "metadata": chunk['metadata'],
                "content": chunk['content']
            })

        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(chunks_data, f, indent=2, ensure_ascii=False)

        logger.info(f"Chunked {identifier}: {len(chunks)} chunks -> {output_path}")
        return {"success": True, "skipped": False, "quality_score": quality_score,
                "chunk_count": len(chunks), "parser": actual_parser}

    except Exception as e:
        logger.error(f"Failed to chunk {identifier}: {e}")
        return {"success": False, "error": str(e)}


def _resolve_identifier(project: str, document: str) -> str:
    """Resolve a bare document name to an OFS identifier."""
    if '@' in document:
        return document

    project_docs = docs_list(project)
    doc_list = project_docs.get('documents', []) if isinstance(project_docs, dict) else project_docs
    doc_names = [doc['name'] if isinstance(doc, dict) else doc for doc in doc_list]

    def norm(s: str) -> str:
        try:
            return unicodedata.normalize('NFC', s)
        except Exception:
            return s

    requested_norm = norm(document)
    name_map = {norm(name): name for name in doc_names}
    selected = name_map.get(requested_norm) or \
               {norm(name).lower(): name for name in doc_names}.get(requested_norm.lower())
    if not selected:
        pdf_docs = [n for n in doc_names if n.lower().endswith('.pdf')]
        selected = (pdf_docs or doc_names or [None])[0]
        if selected:
            print(f"Warning: '{document}' not found, falling back to '{selected}'", flush=True)
        else:
            raise ValueError("No documents available in project")
    return f"{project}@{selected}"


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(description='Chunk documents using tschanker')
    parser.add_argument('--project', default=DEFAULT_PROJEKT, help='Project name')
    parser.add_argument('--document', default=DEFAULT_DOKUMENT, help='Document name')
    parser.add_argument('--parser', default=DEFAULT_PARSER, help='Parser to use')
    parser.add_argument('--output', default='tschanks.json', help='Output JSON file path')
    args = parser.parse_args()

    identifier = _resolve_identifier(args.project, args.document)
    result = chunk_document(identifier, args.output, parser=args.parser)

    if result['success']:
        if result.get('skipped'):
            print(f"Skipped (quality=0): {identifier}")
        else:
            print(f"=== CHUNKS SAVED TO {args.output} ===")
            print(f"Total chunks saved: {result['chunk_count']}")
    else:
        print(f"Error: {result.get('error')}")
        exit(1)


if __name__ == '__main__':
    main()
