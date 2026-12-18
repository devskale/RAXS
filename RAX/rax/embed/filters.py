"""Filter construction and normalization for search queries."""

from __future__ import annotations

from typing import Any, Dict, Optional


def validate_and_normalize_filters(filters: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Validate and normalize filter parameters for consistent handling.

    Supported filters:
        projekt_name: exact match on project name
        bieter_name: exact match on bidder name (string) or None for projekt-level only
        document_name: exact match on document name
        document_type: 'ausschreibung', 'bieter', 'dokument'
        scope: 'projekt' (bieter_name IS NULL) or 'bieter' (bieter_name IS NOT NULL)

    Args:
        filters: Raw filter dictionary

    Returns:
        Normalized filter dictionary
    """
    if not filters:
        return {}

    normalized = {}

    for key, value in filters.items():
        if key in ["projekt_name", "document_name", "parser_name"]:
            if value and isinstance(value, str):
                normalized[key] = value.strip()
        elif key == "bieter_name":
            # Allow None to mean "only projekt-level docs"
            if value is None:
                normalized["scope"] = "projekt"
            elif isinstance(value, str) and value.strip():
                normalized[key] = value.strip()
        elif key == "scope":
            if value in ("projekt", "bieter"):
                normalized["scope"] = value
        elif key == "document_type":
            if value in ["ausschreibung", "bieter", "dokument"]:
                normalized[key] = value

    return normalized


def create_filter_from_query(query: str) -> Dict[str, Any]:
    """
    Extract filter hints from query text for automatic filtering.

    Args:
        query: Search query text

    Returns:
        Extracted filters
    """
    filters = {}
    query_lower = query.lower()

    if "ausschreibung" in query_lower:
        filters["ausschreibung"] = True
    if "bieter" in query_lower:
        filters["bieter"] = True
    if "dokument" in query_lower:
        filters["dokument"] = True

    return filters


def determine_document_type(metadata: Dict[str, Any]) -> str:
    """
    Determine document type from OFS directory origin.

    Uses bietername from chunk metadata (set by tschanker.py from A/ vs B/ path):
      - bietername = "" or None → projekt-level doc from A/ directory
      - bietername = "Bidder A" → bidder doc from B/<bieter>/ directory

    Returns: 'ausschreibung', 'bieter', or 'dokument'
    """
    bieter_name = metadata.get("bietername")
    document_name = metadata.get("document_name", "").lower()

    # Bidder folder (B/<bieter>/) → always 'bieter'
    if bieter_name:
        return "bieter"

    # Projekt-level (A/ directory) → check for AAB/ausschreibung
    ausschreibung_patterns = ["aab", "ausschreibung", "tender", "rahmenvertrag"]
    if any(p in document_name for p in ausschreibung_patterns):
        return "ausschreibung"

    # Other projekt-level docs
    return "dokument"
