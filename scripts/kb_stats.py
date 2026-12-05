#!/usr/bin/env python
"""
scripts/kb_stats.py — Print knowledge base statistics.

Usage:
    python scripts/kb_stats.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from app.kb.kb import KnowledgeBase


def main() -> None:
    kb = KnowledgeBase()

    if not kb.is_ready():
        print("Knowledge base has not been built yet.")
        print("Run: python scripts/kb_ingest.py")
        sys.exit(1)

    stats = kb.stats()

    print(f"\nKnowledge Base Statistics")
    print(f"========================")
    print(f"Embedding model:    {stats.embed_model}")
    print(f"Embedding dimension: {stats.embed_dimension}")
    print(f"Total sources:      {stats.total_sources}")
    print(f"Total chunks:       {stats.total_chunks}")
    if stats.last_updated:
        print(f"Last updated:       {stats.last_updated}")
    print()

    if stats.per_source:
        print(f"{'Source ID':<30} {'Chunks':>7}  Fetched At")
        print("-" * 70)
        for sid, info in sorted(stats.per_source.items()):
            print(f"{sid:<30} {info['chunks']:>7}  {info.get('fetched_at', '')}")
        print()


if __name__ == "__main__":
    main()
