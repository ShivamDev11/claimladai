#!/usr/bin/env python
"""
scripts/kb_search.py — Search the knowledge base from the command line.

Usage:
    python scripts/kb_search.py "claim rejection time limit"
    python scripts/kb_search.py "grievance redressal" -k 3
    python scripts/kb_search.py "TPA obligations" --authority IRDAI --doc-type regulation
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import argparse
import textwrap

from app.kb.kb import KnowledgeBase


def main() -> None:
    parser = argparse.ArgumentParser(description="Search the knowledge base")
    parser.add_argument("query", help="Search query")
    parser.add_argument("-k", type=int, default=5, help="Number of results (default: 5)")
    parser.add_argument("--authority", help="Filter by authority")
    parser.add_argument("--doc-type", dest="doc_type", help="Filter by doc_type")
    parser.add_argument(
        "--knowledge-category",
        choices=("regulatory", "insurer_policy"),
        help="Filter by knowledge category",
    )
    parser.add_argument("--insurer", help="Filter by insurer")
    parser.add_argument("--product-name", dest="product_name", help="Filter by product")
    parser.add_argument("--uin", help="Filter by policy UIN")
    parser.add_argument("--full", action="store_true", help="Print complete chunk text without truncation")
    args = parser.parse_args()

    kb = KnowledgeBase()

    if not kb.is_ready():
        print("Knowledge base has not been built yet.")
        print("Run: python scripts/kb_ingest.py")
        sys.exit(1)

    filters = {}
    if args.authority:
        filters["authority"] = args.authority
    if args.doc_type:
        filters["doc_type"] = args.doc_type
    if args.knowledge_category:
        filters["knowledge_category"] = args.knowledge_category
    if args.insurer:
        filters["insurer"] = args.insurer
    if args.product_name:
        filters["product_name"] = args.product_name
    if args.uin:
        filters["uin"] = args.uin

    hits = kb.search(args.query, k=args.k, filters=filters if filters else None)

    if not hits:
        print("No results found.")
        return

    print(f"\nResults for: {args.query!r}\n")
    for i, hit in enumerate(hits, 1):
        if args.full:
            preview = hit.text
        else:
            preview = hit.text[:300]
            if len(hit.text) > 300:
                preview += "…"
        print(f"--- Result {i} (score: {hit.score:.4f}) ---")
        print(f"  Title:   {hit.title}")
        print(f"  Source:  {hit.source_id}")
        print(f"  Pages:   {hit.pages}")
        print(f"  Section: {hit.section_label or '(none)'}")
        print(f"  Text:    {preview}")
        print()


if __name__ == "__main__":
    main()
