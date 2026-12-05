"""Search-only topic vocabulary. These phrases are retrieval aids, not rules."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Topic:
    name: str
    queries: List[str]
    anchor_words: List[str]
    answer_pattern: Optional[str] = None


_DURATION = r"\b\d+(?:\.\d+)?\s*(?:days?|months?|years?)\b"

TOPICS: Dict[str, Topic] = {
    "pre_existing_waiting_period": Topic(
        "pre_existing_waiting_period",
        ["pre-existing disease waiting period", "waiting period for pre-existing conditions"],
        ["pre-existing", "pre existing", "waiting period", "PED"],
        _DURATION,
    ),
    "continuity_credit": Topic(
        "continuity_credit",
        ["continuity credit for health insurance", "portability and migration waiting period credit"],
        ["continuity", "portability", "migration", "credit"],
        _DURATION,
    ),
    "claim_repudiation_procedure": Topic(
        "claim_repudiation_procedure",
        ["claim repudiation procedure and insurer communication", "grounds and process for claim rejection"],
        ["repudiation", "claim", "rejection", "communication"],
    ),
    "waiting_period_duration": Topic(
        "waiting_period_duration",
        ["health insurance waiting period duration", "waiting periods applicable to a policy"],
        ["waiting period", "months", "days"],
        _DURATION,
    ),
    "claim_documents": Topic(
        "claim_documents",
        ["documents required for health insurance claim", "claim documents submission"],
        ["documents", "claim", "records", "bills"],
    ),
    "claim_settlement_timeline": Topic(
        "claim_settlement_timeline",
        ["health insurance claim settlement timeline", "time taken to process and settle a claim"],
        ["claim", "settlement", "timeline", "days"],
        _DURATION,
    ),
    "late_intimation": Topic(
        "late_intimation",
        ["late intimation of hospitalisation claim", "delay in notifying insurer about hospitalization"],
        ["intimation", "delay", "hospitalisation", "hospitalization"],
        _DURATION,
    ),
    "non_disclosure_misrepresentation": Topic(
        "non_disclosure_misrepresentation",
        ["non-disclosure or misrepresentation in insurance proposal", "policyholder disclosure and claim repudiation"],
        ["non-disclosure", "misrepresentation", "proposal", "disclosure"],
    ),
    "exclusions_and_standard_definitions": Topic(
        "exclusions_and_standard_definitions",
        ["health insurance exclusions and standard definitions", "policy exclusion clause interpretation"],
        ["exclusion", "definition", "policy", "clause"],
    ),
    "sub_limits_and_copayment": Topic(
        "sub_limits_and_copayment",
        ["health insurance sub-limits and co-payment", "limits and co-payment in health insurance claims"],
        ["sub-limit", "sub limit", "co-payment", "copayment"],
    ),
    "grace_period_and_renewal": Topic(
        "grace_period_and_renewal",
        ["health insurance renewal grace period", "policy renewal and continuity of coverage"],
        ["grace period", "renewal", "continuity"],
        _DURATION,
    ),
    "grievance_and_ombudsman": Topic(
        "grievance_and_ombudsman",
        [
            "complaint to insurer grievance redressal and Insurance Ombudsman",
            "who may complain to Insurance Ombudsman and time to approach",
            "Insurance Ombudsman complaint timelines and procedure",
        ],
        ["grievance", "complaint", "Insurance Ombudsman", "complain"],
        _DURATION,
    ),
}

REJECTION_CATEGORY_TOPICS: Dict[str, List[str]] = {
    "pre_existing_disease": [
        "pre_existing_waiting_period", "continuity_credit", "claim_repudiation_procedure",
    ],
    "waiting_period": [
        "waiting_period_duration", "continuity_credit", "claim_repudiation_procedure",
    ],
    "documents_missing": [
        "claim_documents", "claim_repudiation_procedure", "claim_settlement_timeline",
    ],
    "delay_in_intimation": ["late_intimation", "claim_repudiation_procedure"],
    "non_disclosure": ["non_disclosure_misrepresentation", "claim_repudiation_procedure"],
    "exclusion_clause": [
        "exclusions_and_standard_definitions", "claim_repudiation_procedure",
    ],
    "not_medically_necessary": ["claim_repudiation_procedure", "claim_settlement_timeline"],
    "sub_limit_exceeded": ["sub_limits_and_copayment", "claim_repudiation_procedure"],
    "policy_lapsed": ["grace_period_and_renewal", "claim_repudiation_procedure"],
    "network_issue": ["claim_repudiation_procedure", "claim_settlement_timeline"],
    "other": ["claim_repudiation_procedure", "claim_settlement_timeline"],
    "unclear": ["claim_repudiation_procedure", "claim_settlement_timeline"],
}


def answer_pattern_matches(pattern: Optional[str], text: str) -> bool:
    return bool(pattern and re.search(pattern, text, flags=re.IGNORECASE))
