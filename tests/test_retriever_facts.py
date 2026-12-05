from __future__ import annotations

from datetime import date

from app.reader.schemas import LetterResult, PolicyResult
from app.retriever.facts import (
    compute_facts,
    months_between,
    parse_date,
    parse_duration_to_months,
)


def _letter(**overrides):
    values = {
        "document_type": "rejection_letter",
        "language": "English",
        "rejection_category": "pre_existing_disease",
    }
    values.update(overrides)
    return LetterResult(**values)


def test_months_between_calendar_edges():
    assert months_between(date(2024, 1, 15), date(2024, 2, 14)) == (0, 30)
    assert months_between(date(2024, 1, 15), date(2024, 1, 30)) == (0, 15)
    assert months_between(date(2024, 2, 29), date(2025, 2, 28)) == (11, 30)


def test_date_and_duration_parsing():
    assert parse_date("2024-02-29") == date(2024, 2, 29)
    assert parse_date("29/02/2024") is None
    assert parse_duration_to_months("7 months") == 7
    assert parse_duration_to_months("2 years") == 24
    assert parse_duration_to_months("30 days") == 1
    assert parse_duration_to_months("1 year 6 months") == 18
    assert parse_duration_to_months("TEST RULE unknown") is None


def test_computed_facts_include_deadline_and_comparison_inputs():
    letter = _letter(
        admission_date="2024-01-15",
        discharge_date="2024-01-18",
        letter_date="2024-02-01",
        deadline_mentioned_in_letter="TEST RULE synthetic period of 2 months",
    )
    policy = PolicyResult(
        policy_start_date="2023-01-15",
        waiting_periods=[{
            "type": "TEST RULE PED",
            "duration": "9 months",
            "clause_ref": "4.2",
            "verbatim": "TEST RULE synthetic clause",
        }],
    )

    facts = compute_facts(letter, policy)
    assert facts["letter_stated_deadline_date"]["value"] == "2024-04-01"
    assert facts["hospital_stay_days"]["value"] == 3
    assert facts["comparison_inputs_ready"] is True
    assert facts["policy_months_at_admission"]["value"]["months"] == 12
    serialized = str(facts).lower()
    assert not any(word in serialized for word in ("justified", "unjustified", "valid", "invalid"))


def test_day_based_duration_is_marked_approximate():
    facts = compute_facts(
        _letter(),
        PolicyResult(waiting_periods=[{
            "type": "TEST RULE waiting",
            "duration": "30 days",
            "verbatim": "TEST RULE synthetic waiting period",
        }]),
    )
    assert facts["waiting_periods_parsed"]["value"][0]["approximate"] is True
