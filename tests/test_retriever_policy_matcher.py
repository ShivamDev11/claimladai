from __future__ import annotations

from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.policy_matcher import match_policy


def _letter(category: str = "pre_existing_disease", cited=None, reason="waiting period"):
    return LetterResult(
        document_type="rejection_letter",
        language="English",
        rejection_category=category,
        rejection_reason_verbatim=reason,
        clauses_cited_by_insurer=cited or [],
    )


def _policy() -> PolicyResult:
    return PolicyResult(
        waiting_periods=[
            {
                "type": "TEST RULE pre-existing condition",
                "duration": "9 months",
                "clause_ref": "4.2",
                "page": 2,
                "verbatim": "TEST RULE clause 4.2 waiting-period content",
            }
        ],
        exclusions=[
            {
                "title": "TEST RULE overseas treatment",
                "clause_ref": "5.1",
                "page": 3,
                "verbatim": "TEST RULE overseas treatment exclusion text",
            }
        ],
        sub_limits=[
            {
                "item": "TEST RULE room limit",
                "limit": "TEST RULE synthetic limit",
                "clause_ref": "6.1",
                "page": 4,
                "verbatim": "TEST RULE room limit clause",
            }
        ],
        co_payments=[
            {
                "item": "TEST RULE contribution",
                "detail": "TEST RULE synthetic share",
                "clause_ref": "6.2",
                "page": 4,
                "verbatim": "TEST RULE contribution clause",
            }
        ],
        claim_intimation_rules={
            "verbatim": "7.1 TEST RULE intimation line\n7.2 TEST RULE second line",
            "page": 5,
        },
        grievance_process={
            "verbatim": "8.1 TEST RULE grievance line",
            "page": 6,
        },
    )


def test_extracts_ascii_hindi_and_devanagari_clause_numbers():
    letter = _letter(
        cited=["Clause 4.2", "धारा 7.1", "Section 12.3.1", "धारा ७.१"]
    )
    result = match_policy(_policy(), letter)

    assert [item["clause_number"] for item in result["cited_clauses_status"]] == [
        "4.2", "7.1", "12.3.1", "7.1",
    ]


def test_matches_clause_reference_and_numbered_rule_line_and_reports_missing():
    result = match_policy(_policy(), _letter(cited=["Clause 4.2", "Section 7.1", "Clause 9.9"]))
    statuses = {item["clause_number"]: item for item in result["cited_clauses_status"]}

    assert statuses["4.2"]["found_in_policy"]
    assert statuses["7.1"]["matched_items"][0]["verbatim"] == "7.1 TEST RULE intimation line"
    assert not statuses["9.9"]["found_in_policy"]


def test_clause_number_matching_requires_an_exact_numeric_match():
    policy = PolicyResult(
        exclusions=[
            {
                "title": "TEST RULE modern exclusion",
                "clause_ref": "4.4.24",
                "page": 8,
                "verbatim": "TEST RULE clause 4.4.24 exclusion wording",
            }
        ]
    )

    result = match_policy(policy, _letter(cited=["Clause 4.24"]))
    status = result["cited_clauses_status"][0]

    assert status["clause_number"] == "4.24"
    assert status["found_in_policy"] is False
    assert status["matched_items"] == []
    assert all(item["clause_ref"] != "4.4.24" for item in result["policy_evidence"] if item["relevance"] == "cited_clause")


def test_category_picks_are_deterministic():
    policy = _policy()
    for category in ("pre_existing_disease", "waiting_period"):
        result = match_policy(policy, _letter(category))
        assert any(item["relevance"] == "category_match" for item in result["policy_evidence"])

    exclusion = match_policy(
        policy,
        _letter("exclusion_clause", reason="TEST RULE overseas treatment"),
    )
    assert any(item["kind"] == "exclusion" and item["relevance"] == "category_match"
               for item in exclusion["policy_evidence"])

    limits = match_policy(policy, _letter("sub_limit_exceeded"))
    assert {item["kind"] for item in limits["policy_evidence"]} >= {"sub_limit", "co_payment"}

    for category in ("documents_missing", "delay_in_intimation"):
        result = match_policy(policy, _letter(category))
        assert any(item["kind"] == "claim_intimation_rules"
                   for item in result["policy_evidence"])
    assert any(item["kind"] == "grievance_process"
               for item in match_policy(policy, _letter("other"))["policy_evidence"])


def test_missing_policy_is_explicit():
    assert match_policy(None, _letter()) == {
        "policy_missing": True,
        "cited_clauses_status": [],
        "policy_evidence": [],
    }
