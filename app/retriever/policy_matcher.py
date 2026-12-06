"""Deterministic policy clause and keyword matching."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.keyword_index import tokenize

_CLAUSE_RE = re.compile(r"\d+(?:\.\d+)+")
_NUMBERED_LINE_RE = re.compile(r"^\s*(\d+(?:\.\d+)+)\b")
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _clause_numbers(text: str | None) -> Set[str]:
    if not text:
        return set()
    return set(_CLAUSE_RE.findall(text.translate(_DEVANAGARI_DIGITS)))


def _has_exact_clause_reference(text: str | None, clause_number: str) -> bool:
    return clause_number in _clause_numbers(text)


def _item_identity(item: Dict[str, Any]) -> Tuple[str, str, str]:
    return (item["kind"], item.get("clause_ref") or "", item.get("verbatim") or "")


def _make_item(kind: str, value: Any, relevance: str, note: str) -> Dict[str, Any]:
    return {
        "kind": kind,
        "clause_ref": getattr(value, "clause_ref", None),
        "page": getattr(value, "page", None),
        "verbatim": getattr(value, "verbatim", None),
        "relevance": relevance,
        "match_notes": note,
    }


def _policy_items(policy: PolicyResult) -> List[Tuple[str, Any]]:
    return (
        [("waiting_period", item) for item in policy.waiting_periods]
        + [("exclusion", item) for item in policy.exclusions]
        + [("sub_limit", item) for item in policy.sub_limits]
        + [("co_payment", item) for item in policy.co_payments]
    )


def match_policy(
    policy: Optional[PolicyResult],
    letter: LetterResult,
) -> Dict[str, Any]:
    if policy is None:
        return {"policy_missing": True, "cited_clauses_status": [], "policy_evidence": []}

    cited_status: List[Dict[str, Any]] = []
    evidence: List[Dict[str, Any]] = []
    items = _policy_items(policy)
    for cited_text in letter.clauses_cited_by_insurer:
        cited_numbers = sorted(_clause_numbers(cited_text))
        for clause_number in cited_numbers:
            matches: List[Dict[str, Any]] = []
            for kind, value in items:
                if _has_exact_clause_reference(value.clause_ref, clause_number):
                    matches.append({
                        "kind": kind,
                        "clause_ref": value.clause_ref,
                        "page": value.page,
                        "verbatim": value.verbatim,
                    })
            for kind, value in (
                ("claim_intimation_rule", policy.claim_intimation_rules),
                ("grievance_process", policy.grievance_process),
            ):
                if not value.verbatim:
                    continue
                for line in value.verbatim.splitlines():
                    line_match = _NUMBERED_LINE_RE.match(line)
                    if line_match and line_match.group(1) == clause_number:
                        matches.append({
                            "kind": kind,
                            "clause_ref": line_match.group(1),
                            "page": value.page,
                            "verbatim": line.strip(),
                        })
            cited_status.append({
                "clause_number": clause_number,
                "found_in_policy": bool(matches),
                "matched_items": matches,
            })
            for match in matches:
                evidence.append({
                    **match,
                    "relevance": "cited_clause",
                    "match_notes": f"clause number matches cited clause {clause_number}",
                })

    category = getattr(letter.rejection_category, "value", letter.rejection_category)
    reason_tokens = set(tokenize(letter.rejection_reason_verbatim or ""))
    category_picks: List[Tuple[str, Any, str]] = []
    if category in ("pre_existing_disease", "waiting_period"):
        for item in policy.waiting_periods:
            item_type = (item.type or "").casefold()
            if category == "waiting_period" or any(
                term in item_type for term in ("pre-existing", "pre existing", "ped")
            ):
                category_picks.append(("waiting_period", item, "category_match"))
    elif category == "exclusion_clause":
        ranked: List[Tuple[int, Any]] = []
        for item in policy.exclusions:
            overlap = len(reason_tokens & set(tokenize(
                f"{item.title} {item.verbatim} {item.clause_ref or ''}"
            )))
            if overlap >= 1:
                ranked.append((overlap, item))
        ranked.sort(key=lambda entry: -entry[0])
        category_picks.extend(
            ("exclusion", item, "category_match") for _, item in ranked[:3]
        )
    elif category == "sub_limit_exceeded":
        category_picks.extend(
            [("sub_limit", item, "category_match") for item in policy.sub_limits]
            + [("co_payment", item, "category_match") for item in policy.co_payments]
        )

    if category in ("documents_missing", "delay_in_intimation"):
        text = policy.claim_intimation_rules.verbatim
        if text:
            category_picks.append((
                "claim_intimation_rules",
                policy.claim_intimation_rules,
                "category_match",
            ))
    if policy.grievance_process.verbatim:
        category_picks.append(("grievance_process", policy.grievance_process, "category_match"))

    existing = {_item_identity(item) for item in evidence}
    for kind, value, relevance in category_picks:
        item = _make_item(kind, value, relevance, "rejection category selects this policy section")
        if _item_identity(item) not in existing:
            evidence.append(item)
            existing.add(_item_identity(item))

    for kind, value in items:
        item = _make_item(kind, value, "keyword_match", "at least two meaningful words overlap")
        if _item_identity(item) in existing:
            continue
        overlap = reason_tokens & set(tokenize(
            f"{getattr(value, 'type', '')} {getattr(value, 'title', '')} "
            f"{getattr(value, 'item', '')} {getattr(value, 'verbatim', '')}"
        ))
        if len(overlap) >= 2:
            evidence.append(item)
            existing.add(_item_identity(item))

    return {
        "policy_missing": False,
        "cited_clauses_status": cited_status,
        "policy_evidence": evidence,
    }
