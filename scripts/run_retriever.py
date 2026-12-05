#!/usr/bin/env python
"""Build and display a Retriever evidence pack."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.pack import build_evidence_pack


def _load_json(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def _print_summary(pack) -> None:
    print(f"Case: {pack.case_id}")
    print("\nCited clauses:")
    if pack.cited_clauses_status:
        for item in pack.cited_clauses_status:
            print(f"  {item.clause_number}: found={item.found_in_policy}")
    else:
        print("  (none)")

    print("\nPolicy evidence:")
    if pack.policy_evidence:
        for item in pack.policy_evidence:
            preview = (item.verbatim or "")[:150]
            print(f"  {item.clause_ref or item.kind} | page {item.page or '?'} | {preview}")
    else:
        print("  (none)")

    print("\nRegulatory evidence:")
    grouped = {}
    for item in pack.regulatory_evidence:
        grouped.setdefault(item.topic, []).append(item)
    for topic, items in grouped.items():
        print(f"  {topic}:")
        for item in items:
            print(f"    {item.title} | pages {item.pages or '?'} | {item.confidence}")
            print(f"      {item.text[:150]}")

    print("\nTopics not found:")
    for item in pack.not_found_topics:
        print(f"  {item.topic}: {item.reason}")
    if not pack.not_found_topics:
        print("  (none)")
    print("\nComputed facts:")
    print(json.dumps(pack.computed_facts, ensure_ascii=False, indent=2, default=str))
    print("\nWarnings:")
    for warning in pack.warnings:
        print(f"  - {warning}")
    if not pack.warnings:
        print("  (none)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a claim evidence pack")
    parser.add_argument("--letter", required=True, type=Path, help="Module 1 letter JSON")
    parser.add_argument("--policy", type=Path, help="Optional Module 1 policy JSON")
    parser.add_argument("--no-vector", action="store_true", help="Use BM25 without embeddings")
    parser.add_argument("--out", type=Path, help="Write full evidence-pack JSON")
    args = parser.parse_args()

    letter = LetterResult.model_validate(_load_json(args.letter))
    policy = PolicyResult.model_validate(_load_json(args.policy)) if args.policy else None
    pack = build_evidence_pack(letter, policy, keyword_only=args.no_vector)
    _print_summary(pack)
    if args.out:
        args.out.write_text(
            pack.model_dump_json(indent=2),
            encoding="utf-8",
        )
        print(f"\nFull pack written to {args.out}")


if __name__ == "__main__":
    main()
