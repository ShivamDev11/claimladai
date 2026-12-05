#!/usr/bin/env python
"""Analyze a Module 3 evidence-pack JSON file."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from pydantic import ValidationError

from app.analyzer.analyzer import (
    AnalyzerModelError,
    AnalyzerUnavailableError,
    analyze_evidence_pack,
)
from app.analyzer.schemas import ClaimAnalysis
from app.analyzer.validator import AnalysisOutputError
from app.retriever.schemas import EvidencePack


def _read_json(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def _print_summary(analysis: ClaimAnalysis) -> None:
    print(f"Case: {analysis.case_id}")
    print(f"Assessment: {analysis.assessment.outcome}")
    print(f"Confidence: {analysis.confidence}")
    print(f"Human review needed: {analysis.needs_human_review}")
    print(f"\nSummary: {analysis.executive_summary.text}")
    print(f"\nExplanation: {analysis.assessment.explanation}")

    print("\nSupporting evidence:")
    for citation in analysis.supporting_evidence:
        print(
            f"  [{citation.evidence_id}] {citation.source_title or citation.evidence_type} "
            f"| {citation.page or 'page unavailable'}"
        )
        print(f"    {citation.excerpt[:200]}")
    if not analysis.supporting_evidence:
        print("  (none)")

    print("\nContradicting evidence:")
    for citation in analysis.contradicting_evidence:
        print(
            f"  [{citation.evidence_id}] {citation.source_title or citation.evidence_type} "
            f"| {citation.page or 'page unavailable'}"
        )
        print(f"    {citation.excerpt[:200]}")
    if not analysis.contradicting_evidence:
        print("  (none)")

    print("\nUncertain evidence:")
    for citation in analysis.uncertain_evidence:
        print(
            f"  [{citation.evidence_id}] {citation.source_title or citation.evidence_type}"
            f" | {citation.source_id or 'source unavailable'}"
            f" | {citation.page or 'page unavailable'}"
        )
        print(f"    {citation.excerpt[:200]}")
    if not analysis.uncertain_evidence:
        print("  (none)")

    print("\nMissing information:")
    for item in analysis.missing_information:
        print(f"  - {item.information}: {item.why_it_could_change_assessment}")
    if not analysis.missing_information:
        print("  (none)")

    print("\nWarnings:")
    for warning in analysis.warnings:
        print(f"  - {warning}")
    if not analysis.warnings:
        print("  (none)")
    print(f"\nDisclaimer: {analysis.disclaimer}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze a Module 3 evidence pack")
    parser.add_argument("--input", required=True, type=Path, help="EvidencePack JSON file")
    parser.add_argument("--out", type=Path, help="Write complete ClaimAnalysis JSON")
    parser.add_argument(
        "--debug-validation",
        action="store_true",
        help="Log sanitized validation failure details to stderr (model content is omitted)",
    )
    args = parser.parse_args()

    if args.debug_validation:
        debug_logger = logging.getLogger("app.analyzer.validator")
        debug_logger.setLevel(logging.DEBUG)
        debug_logger.addHandler(logging.StreamHandler(sys.stderr))
        debug_logger.propagate = False

    try:
        evidence_pack = EvidencePack.model_validate(_read_json(args.input))
        analysis = analyze_evidence_pack(evidence_pack)
    except (json.JSONDecodeError, OSError) as exc:
        parser.error(f"Cannot read input JSON: {exc}")
    except ValidationError as exc:
        parser.error(f"Input is not a valid EvidencePack: {exc}")
    except AnalyzerUnavailableError as exc:
        parser.error(str(exc))
    except (AnalyzerModelError, AnalysisOutputError) as exc:
        parser.error(f"Analysis failed: {exc}")

    _print_summary(analysis)
    if args.out:
        args.out.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
        print(f"\nComplete analysis written to {args.out}")


if __name__ == "__main__":
    main()
