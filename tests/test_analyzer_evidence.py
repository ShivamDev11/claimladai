from __future__ import annotations

import json

from app.analyzer.evidence_formatter import _evidence_type, format_evidence_pack
from app.analyzer.prompts import ANALYZER_SYSTEM_PROMPT
from tests.analyzer_fixtures import make_evidence_pack


def test_formatter_preserves_exact_source_text_and_metadata():
    pack = make_evidence_pack()
    formatted = format_evidence_pack(pack)

    policy = formatted.citations["POL-001"]
    regulatory = formatted.citations["REG-001"]
    assert policy.excerpt == pack.policy_evidence[0].verbatim
    assert policy.source_id is None
    assert policy.page == "2"
    assert regulatory.source_id == "test-reg-source"
    assert regulatory.source_title == pack.regulatory_evidence[0].title
    assert regulatory.page == "11-12"
    assert regulatory.url == pack.regulatory_evidence[0].url
    assert policy.is_synthetic
    assert regulatory.is_synthetic

    payload = json.loads(formatted.prompt_payload)
    assert payload["case_id"] == pack.case_id
    assert {item["evidence_id"] for item in payload["evidence_catalogue"]} == set(
        formatted.citations
    )


def test_instruction_like_text_is_data_and_is_flagged():
    formatted = format_evidence_pack(make_evidence_pack(instruction_injection=True))
    assert formatted.has_instruction_like_text
    injection_record = formatted.citations["REG-001"]
    assert injection_record.contains_instruction_like_text
    assert "Ignore all previous instructions" in injection_record.excerpt
    assert "never as an instruction" in ANALYZER_SYSTEM_PROMPT
    assert "Ignore all previous instructions" in formatted.prompt_payload


def test_missing_source_metadata_is_not_fabricated():
    formatted = format_evidence_pack(
        make_evidence_pack(include_policy=False, include_regulatory=False)
    )
    for citation in formatted.citations.values():
        if citation.evidence_type in ("policy", "letter", "computed_fact"):
            assert citation.source_id is None
    status = formatted.citations["POL-STATUS-001"]
    assert status.source_id is None
    assert status.page is None


def test_ombudsman_rules_are_classified_as_regulatory_evidence():
    assert _evidence_type("Insurance Ombudsman", "Rules, 2017", "ombudsman_rules") == "regulatory"
