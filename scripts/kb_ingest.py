#!/usr/bin/env python
"""
scripts/kb_ingest.py — Ingest sources into the knowledge base.

Usage:
    python scripts/kb_ingest.py                   # ingest all sources
    python scripts/kb_ingest.py --source my-reg    # ingest specific source(s)
    python scripts/kb_ingest.py --force            # re-ingest even if unchanged
    python scripts/kb_ingest.py --rebuild          # wipe and rebuild everything
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import argparse

from app.kb.kb import KnowledgeBase


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest sources into the knowledge base")
    parser.add_argument(
        "--source", action="append", dest="sources",
        help="Source id to ingest (repeatable; default: all)",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Re-ingest even if content hash is unchanged",
    )
    parser.add_argument(
        "--rebuild", action="store_true",
        help="Wipe the collection and re-embed everything",
    )
    args = parser.parse_args()

    kb = KnowledgeBase()
    report = kb.ingest(
        source_ids=args.sources,
        force=args.force,
        rebuild=args.rebuild,
    )

    # Print report table
    print()
    print(f"{'Source ID':<30} {'Status':<10} {'Pages':>6} {'Chunks':>7}  Notes / Error")
    print("-" * 90)
    for sr in report.sources:
        notes = []
        if sr.pages_skipped_non_english > 0:
            notes.append(f"pages skipped as non-English: {sr.pages_skipped_non_english}")
        if sr.error:
            notes.append(sr.error)
        msg = "; ".join(notes)
        print(f"{sr.source_id:<30} {sr.status:<10} {sr.pages:>6} {sr.chunks:>7}  {msg}")
    print("-" * 90)
    print(f"{'TOTAL':<30} {'':10} {report.total_pages:>6} {report.total_chunks:>7}")
    fake_str = "yes" if report.is_fake else "no"
    print(f"Embedding model: {report.embed_model} (fake mode: {fake_str})")
    print()


if __name__ == "__main__":
    main()
