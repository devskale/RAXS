"""
Contextual Embeddings (Anthropic technique).

Before embedding each chunk, prepend a short LLM-generated context that
situates the chunk within its document. This fixes the "lost context" problem
where chunks like "18.12.2025, 10:00 Uhr" lose their meaning without the
heading "6.9. ANGEBOTSFRIST" above them.

Prompt template from Anthropic's Contextual Retrieval paper, adapted for German.

Retry logic: up to 3 attempts with exponential backoff (2s, 4s, 8s).
On persistent failure, returns (original_chunk, False) so the caller
can mark the chunk as non-contextualized for later regeneration.
"""
from __future__ import annotations

import logging
import time
from typing import Tuple

logger = logging.getLogger(__name__)

CONTEXT_PROMPT = """<dokument_meta>
Kategorie: {kategorie}
Aussteller: {aussteller}
Dokumentname: {dokumentname}
Projekt: {projekt}
Bieter: {bieter}
</dokument_meta>
<dokument>
{document}
</dokument>
Hier ist der Abschnitt, der im Gesamtdokument eingeordnet werden soll:
<abschnitt>
{chunk}
</abschnitt>
Gib einen kurzen, prägnanten Kontext auf Deutsch, der diesen Abschnitt im Gesamtdokument verortet und die Suchauffindbarkeit verbessert. Antworte nur mit dem Kontext und sonst nichts."""


def generate_chunk_context(
    document_text: str,
    chunk_text: str,
    max_doc_chars: int = 16000,
    llm_model: str | None = None,
    max_retries: int = 3,
    _skip_rate_limit: bool = False,
    doc_meta: dict = None,
) -> Tuple[str, bool]:
    """
    Generate a short context string for a chunk using an LLM.

    Returns (context_string, success).
    On failure after all retries, returns ("", False).

    Args:
        _skip_rate_limit: If True, skip tu_wait() on first attempt (caller pre-reserved).
        doc_meta: Optional dict with document metadata (kategorie, aussteller, etc.)
    """
    from rax import llm as _llm
    from rax.rate_limit import tu_wait

    llm_model = llm_model or _llm.DEFAULT_LLM

    meta = doc_meta or {}
    doc_preview = document_text[:max_doc_chars]
    prompt = CONTEXT_PROMPT.format(
        document=doc_preview,
        chunk=chunk_text,
        kategorie=meta.get("kategorie", "unbekannt"),
        aussteller=meta.get("aussteller", "unbekannt"),
        dokumentname=meta.get("dokumentname", ""),
        projekt=meta.get("projekt", ""),
        bieter=meta.get("bieter", "keiner (A-Unterlage)"),
    )

    for attempt in range(max_retries):
        try:
            if not _skip_rate_limit or attempt > 0:
                tu_wait()
                _skip_rate_limit = False  # retries need their own slot

            context = _llm.chat(
                messages=[{"role": "user", "content": prompt}],
                model=llm_model, temperature=0.0, max_tokens=200,
            )

            if not context or not context.strip():
                raise ValueError("Empty response from LLM")

            context = context.strip()

            if not context:
                raise ValueError("Empty response from LLM")

            # Safety: limit context length
            if len(context) > 500:
                context = context[:500]

            return context, True

        except Exception as e:
            if attempt < max_retries - 1:
                delay = 2.0 * (2 ** attempt)  # 2s, 4s, 8s
                logger.warning(
                    f"Context generation attempt {attempt + 1}/{max_retries} failed: {e}, "
                    f"retrying in {delay:.0f}s"
                )
                time.sleep(delay)
            else:
                logger.error(
                    f"Context generation failed after {max_retries} attempts: {e}"
                )

    return "", False


def contextualize_chunk(document_text: str, chunk_text: str, heading: str = "",
                        document_name: str = "", projekt_name: str = "",
                        bieter_name: str = "", doc_meta: dict = None) -> Tuple[str, bool]:
    """
    Add context to a chunk. Tries LLM with retries.

    Returns (contextualized_text, success).
    On LLM failure, uses heading breadcrumb as fallback and returns success=False.

    Args:
        doc_meta: Optional dict with strukt2meta metadata (kategorie, aussteller, name).
    """
    # Merge metadata for prompt: strukt2meta + caller-provided fields
    prompt_meta = {
        "kategorie": (doc_meta or {}).get("kategorie", ""),
        "aussteller": (doc_meta or {}).get("aussteller", ""),
        "dokumentname": document_name,
        "projekt": projekt_name,
        "bieter": bieter_name or "keiner (A-Unterlage)",
    }
    context, llm_ok = generate_chunk_context(document_text, chunk_text, doc_meta=prompt_meta)

    if llm_ok and context:
        return f"{context}\n{chunk_text}", True

    # Fallback: use metadata as context (NOT marked as contextualized)
    parts = []
    if projekt_name:
        parts.append(f"Projekt: {projekt_name}")
    if document_name:
        parts.append(f"Dokument: {document_name}")
    if heading:
        parts.append(f"Abschnitt: {heading}")

    if parts:
        return f"[{' | '.join(parts)}]\n{chunk_text}", False

    return chunk_text, False
