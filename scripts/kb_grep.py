#!/usr/bin/env python
"""
scripts/kb_grep.py — Case-insensitive keyword search over stored chunk texts.

Usage:
    python scripts/kb_grep.py "claim rejection"
    python scripts/kb_grep.py "pre-existing disease" --source irdai-master-health-2024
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
    parser = argparse.ArgumentParser(
        description="Case-insensitive keyword search over stored KB chunk texts without embeddings"
    )
    parser.add_argument("text", help="Search text/keyword")
    parser.add_argument("--source", dest="source_id", default=None, help="Filter by source ID")
    args = parser.parse_args()

    kb = KnowledgeBase()

    if not kb.is_ready():
        print("Knowledge base has not been built yet.")
        print("Run: python scripts/kb_ingest.py")
        sys.exit(1)

    matches = kb.grep(query=args.text, source_id=args.source_id)

    if not matches:
        print(f"No matches found for: {args.text!r}")
        return

    print(f"\nFound {len(matches)} match(es) for: {args.text!r}\n")
    for i, match in enumerate(matches, 1):
        print(f"--- Match {i} ---")
        print(f"  Source:  {match.source_id}")
        print(f"  Pages:   {match.pages}")
        print(f"  Snippet: {match.snippet}")
        print()


if __name__ == "__main__":
    main()
