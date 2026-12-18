"""RAX — modular RAG toolkit

Utility:
    rax.fix_windows_console()  — call once from CLI entrypoints.
"""


def fix_windows_console() -> None:
    """Reconfigure stdout/stderr to UTF-8 on Windows (cp1252 can't handle emoji)."""
    import sys
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]


# Auto-fix on import so even one-liners (python -c) benefit.
fix_windows_console()


"""RAX — modular RAG toolkit (continued)

Package layout (planned):
- rax.orchestrate: project orchestration, CLI entrypoints
- rax.chunk: document reading and chunking
- rax.embed: embeddings + storage
- rax.rag: retrieval + synthesis

This package is introduced to gradually consolidate the codebase without breaking existing scripts.
"""
