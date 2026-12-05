#!/usr/bin/env python
"""Generate a review-required appeal draft from Module 3 and 4 JSON files."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from pydantic import ValidationError

from app.analyzer.schemas import ClaimAnalysis
from app.appeal.appeal import (
    AppealInputError,
    AppealModelError,
    AppealOutputError,
    AppealUnavailableError,
    generate_appeal,
)
from app.appeal.schemas import GenerateAppealRequest
from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.schemas import EvidencePack


def _read_json(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate a review-required appeal letter draft"
    )
    parser.add_argument("--analysis", required=True, type=Path, help="ClaimAnalysis JSON file")
    parser.add_argument("--evidence", required=True, type=Path, help="EvidencePack JSON file")
    parser.add_argument(
        "--letter",
        type=Path,
        help="Optional Module 1 LetterResult JSON file for additional extracted details",
    )
    parser.add_argument(
        "--policy",
        type=Path,
        help="Optional Module 1 PolicyResult JSON file for consistency checks",
    )
    parser.add_argument("--out", required=True, type=Path, help="Output appeal JSON file")
    args = parser.parse_args()

    try:
        evidence_pack = EvidencePack.model_validate(_read_json(args.evidence))
        analysis = ClaimAnalysis.model_validate(_read_json(args.analysis))
        letter = LetterResult.model_validate(_read_json(args.letter)) if args.letter else None
        policy = PolicyResult.model_validate(_read_json(args.policy)) if args.policy else None
        GenerateAppealRequest(
            evidence_pack=evidence_pack,
            analysis=analysis,
            letter=letter,
            policy=policy,
        )
        appeal = generate_appeal(
            evidence_pack,
            analysis,
            letter=letter,
            policy=policy,
        )
    except (json.JSONDecodeError, OSError) as exc:
        parser.error(f"Cannot read input JSON: {exc}")
    except ValidationError as exc:
        parser.error(f"Input does not match the required schema: {exc}")
    except AppealInputError as exc:
        parser.error(f"Input validation failed: {exc}")
    except AppealUnavailableError as exc:
        parser.error(str(exc))
    except (AppealModelError, AppealOutputError) as exc:
        parser.error(f"Appeal generation failed: {exc}")

    args.out.write_text(appeal.model_dump_json(indent=2), encoding="utf-8")
    print(appeal.plain_text_letter)
    print(f"\nStructured appeal written to {args.out}")


if __name__ == "__main__":
    main()
