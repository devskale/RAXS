"""RAX index manager CLI.

Usage:
    rax status                              # show what's indexed
    rax status bvergg_2018                  # detailed per-project

    rax resize                              # reshape DB to match current embedding model
    rax reindex bvergg_2018                 # reindex project (no contextualization)
    rax reindex bvergg_2018 --ctx           # reindex with contextualization

    rax contextualize bvergg_2018           # contextualize all non-contextualized chunks
    rax contextualize bvergg_2018 --short   # phase 2: only chunks ≤100 tokens
    rax contextualize bvergg_2018 --all     # phase 3: everything remaining

    rax delete bvergg_2018                  # remove project from DB
    rax delete sample_tender --bidder BidderA  # remove specific bidder
    rax delete sample_tender --doc AAB.pdf     # remove specific document
"""

from __future__ import annotations

import argparse
import sys
import time

from rax.index.manager import IndexManager


def _progress(msg: str) -> None:
    print(f"  {msg}", flush=True)


def cmd_status(mgr: IndexManager, args: argparse.Namespace) -> None:
    if args.project:
        print(mgr.status(args.project))
    else:
        print(mgr.status_summary())
    # Show contextualization stats
    stats = mgr.contextualization_stats()
    if stats:
        print("\nContextualization:")
        for proj, s in stats.items():
            pct = s["contextualized"] * 100 // s["total"] if s["total"] else 0
            bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
            print(f"  {proj:40s} {bar} {s['contextualized']}/{s['total']} ({pct}%)")


def cmd_resize(mgr: IndexManager, args: argparse.Namespace) -> None:
    print(f"Current model: {mgr.gen.embedding_model} ({mgr.gen.embedding_dimensions}D)")
    print(f"Resizing...")
    result = mgr.resize(args.dims)
    print(f"  {result}")


def cmd_reindex(mgr: IndexManager, args: argparse.Namespace) -> None:
    project = args.project
    print(f"Reindexing {project} (contextualize={args.ctx})...")
    result = mgr.reindex_project(project, contextualize=args.ctx, progress=_progress)
    print(f"\n  {result}")


def cmd_contextualize(mgr: IndexManager, args: argparse.Namespace) -> None:
    project = args.project
    min_tokens = 100 if args.short else 0

    if args.short:
        print(f"Contextualizing {project} — short chunks only (≤100 tokens)...")
    elif args.all:
        print(f"Contextualizing {project} — all remaining chunks...")
    else:
        print(f"Contextualizing {project} — non-contextualized chunks...")

    result = mgr.fix_context(project, min_tokens=min_tokens, progress=_progress)
    print(f"\n  {result}")


def cmd_delete(mgr: IndexManager, args: argparse.Namespace) -> None:
    project = args.project
    if args.bidder:
        print(f"Deleting bidder '{args.bidder}' from {project}...")
        result = mgr.delete_bidder(project, args.bidder)
    elif args.doc:
        print(f"Deleting document '{args.doc}' from {project}...")
        result = mgr.delete_document(project, args.doc)
    else:
        print(f"Deleting entire project {project}...")
        result = mgr.delete_project(project)
    print(f"  {result}")


def cmd_vacuum(mgr: IndexManager, args: argparse.Namespace) -> None:
    print("Running VACUUM ANALYZE...")
    mgr.vacuum()
    print("  Done.")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="rax",
        description="RAX index manager — embed, search, contextualize",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # status
    p = sub.add_parser("status", help="Show indexed data overview")
    p.add_argument("project", nargs="?", help="Project name for detailed view")
    p.set_defaults(func=cmd_status)

    # resize
    p = sub.add_parser("resize", help="Resize embedding column to match current model")
    p.add_argument("--dims", type=int, default=None, help="Force dimensions (default: auto)")
    p.set_defaults(func=cmd_resize)

    # reindex
    p = sub.add_parser("reindex", help="Reindex project (delete + re-embed)")
    p.add_argument("project", help="Project name")
    p.add_argument("--ctx", action="store_true", help="Enable contextualization (slow)")
    p.set_defaults(func=cmd_reindex)

    # contextualize
    p = sub.add_parser("contextualize", help="Contextualize non-contextualized chunks")
    p.add_argument("project", help="Project name")
    p.add_argument("--short", action="store_true", help="Phase 2: only chunks ≤100 tokens")
    p.add_argument("--all", action="store_true", help="Phase 3: everything remaining")
    p.set_defaults(func=cmd_contextualize)

    # delete
    p = sub.add_parser("delete", help="Remove project/bidder/document from DB")
    p.add_argument("project", help="Project name")
    p.add_argument("--bidder", help="Delete specific bidder")
    p.add_argument("--doc", help="Delete specific document")
    p.set_defaults(func=cmd_delete)

    # vacuum
    p = sub.add_parser("vacuum", help="VACUUM ANALYZE the embeddings table")
    p.set_defaults(func=cmd_vacuum)

    args = parser.parse_args()

    print(f"RAX {mgr_command_info(args)}")
    mgr = IndexManager()
    t0 = time.time()
    args.func(mgr, args)
    elapsed = time.time() - t0
    if elapsed > 1:
        print(f"  ({elapsed:.1f}s)")


def mgr_command_info(args: argparse.Namespace) -> str:
    """One-line description for the command being run."""
    parts = [args.command]
    if hasattr(args, "project") and args.project:
        parts.append(args.project)
    if getattr(args, "ctx", False):
        parts.append("+ctx")
    if getattr(args, "short", False):
        parts.append("--short")
    return " ".join(parts)


if __name__ == "__main__":
    main()
