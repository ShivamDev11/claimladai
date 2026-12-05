from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.analyzer.schemas import AnalysisStatement, AnalyzeRequest, ClaimAnalysisDraft
from tests.analyzer_fixtures import make_draft, make_evidence_pack


def test_module3_evidence_pack_is_the_analyzer_request_schema():
    pack = make_evidence_pack()
    request = AnalyzeRequest.model_validate({
        "evidence_pack": pack.model_dump(mode="json"),
    })

    assert request.evidence_pack.case_id == pack.case_id


def test_factual_analysis_statements_require_evidence_ids():
    with pytest.raises(ValidationError):
        AnalysisStatement(
            text="TEST unsupported fact",
            basis="direct_fact",
            evidence_ids=[],
        )

    statement = AnalysisStatement(
        text="TEST missing detail",
        basis="missing_or_unverified",
    )
    assert statement.evidence_ids == []


def test_draft_rejects_unknown_assessment_outcomes_and_unexpected_fields():
    draft = make_draft(make_evidence_pack())
    draft["assessment"]["outcome"] = "DEFINITELY_APPROVED"
    with pytest.raises(ValidationError):
        ClaimAnalysisDraft.model_validate(draft)

    draft = make_draft(make_evidence_pack())
    draft["unsupported"] = "TEST injected field"
    with pytest.raises(ValidationError):
        ClaimAnalysisDraft.model_validate(draft)
