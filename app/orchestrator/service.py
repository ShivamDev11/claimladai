"""Decision logic that coordinates the existing ClaimLadai module services."""
from __future__ import annotations

from datetime import date, datetime, timezone
import uuid
from typing import Callable

from app.analyzer.analyzer import analyze_evidence_pack
from app.analyzer.schemas import ClaimAnalysis
from app.appeal.appeal import generate_appeal as generate_appeal_draft
from app.appeal.schemas import GeneratedAppeal
from app.orchestrator.schemas import (
    AgentEvent,
    InvestigationRecord,
    InvestigationResponse,
)
from app.orchestrator.store import InvestigationStore, store
from app.reader.extractor import extract_case_document, extract_policy
from app.reader.schemas import (
    ErrorResult,
    HistoricalAwardResult,
    LetterResult,
    PolicyResult,
)
from app.retriever.pack import build_evidence_pack
from app.retriever.schemas import EvidencePack
from app.retriever.topics import TOPICS

MAX_EVENTS_PER_INVESTIGATION = 100
_COVERAGE_HISTORY_CATEGORIES = {
    "pre_existing_disease",
    "waiting_period",
    "policy_lapsed",
}


def _document_activity_details(
    result: HistoricalAwardResult | LetterResult | PolicyResult,
    *,
    completed: bool,
) -> tuple[str, str]:
    if isinstance(result, HistoricalAwardResult):
        title = "Read historical Ombudsman award"
        description = (
            "The Module 1 reader classified the uploaded case document as a historical "
            "Ombudsman award and validated the structured extraction."
            if completed
            else "The Module 1 reader is classifying the uploaded case document and will "
            "label the timeline with the detected document type."
        )
        return title, description
    if isinstance(result, PolicyResult):
        title = "Read health insurance policy"
        description = (
            "The Module 1 reader validated the uploaded health insurance policy and "
            "returned structured policy evidence."
            if completed
            else "The Module 1 reader is processing the uploaded policy document."
        )
        return title, description

    title = "Read insurer rejection letter"
    description = (
        "The Module 1 reader classified the uploaded case document as an insurer "
        "rejection or repudiation letter and validated the structured extraction."
        if completed
        else "The Module 1 reader is classifying the uploaded case document and will "
        "label the timeline with the detected document type."
    )
    return title, description


def _policy_compatibility(
    award: HistoricalAwardResult,
    policy: PolicyResult | None,
) -> tuple[str, str | None]:
    if policy is None:
        return (
            "unverified",
            "No policy wording was supplied. The award may refer to a historical policy version; applicability cannot be verified.",
        )

    identifiers = (
        (award.policy_uin_mentioned, policy.uin),
        (award.policy_version_mentioned, policy.version_label),
    )
    mentioned_identifiers = [
        (award_value, policy_value)
        for award_value, policy_value in identifiers
        if award_value
    ]
    if any(not policy_value for _, policy_value in mentioned_identifiers):
        return (
            "unverified",
            "Compatibility cannot be established because the uploaded policy does not expose every UIN or version identifier mentioned in the award. Do not treat uploaded clauses as historical policy terms.",
        )
    comparable = [
        (award_value.strip().casefold(), policy_value.strip().casefold())
        for award_value, policy_value in mentioned_identifiers
    ]
    if any(award_value != policy_value for award_value, policy_value in comparable):
        return (
            "mismatch",
            "The uploaded policy's explicit UIN or version differs from the version mentioned in the award. Its clauses are not verified as applicable to this historical case.",
        )

    if not award.treatment_date or not policy.version_effective_date or not policy.version_end_date:
        return (
            "unverified",
            "Compatibility cannot be established: the award and policy do not provide a complete treatment date, matching explicit version identifier, and policy-version validity interval. Do not treat uploaded clauses as historical policy terms.",
        )

    if not comparable:
        return (
            "unverified",
            "Compatibility cannot be established because the award and uploaded policy do not share an explicit matching UIN or version identifier. Do not treat uploaded clauses as historical policy terms.",
        )

    try:
        treatment_date = date.fromisoformat(award.treatment_date)
        effective_date = date.fromisoformat(policy.version_effective_date)
        end_date = date.fromisoformat(policy.version_end_date)
    except ValueError:
        return (
            "unverified",
            "Compatibility cannot be established because one or more extracted validity dates are invalid. Do not treat uploaded clauses as historical policy terms.",
        )
    if effective_date > end_date:
        return (
            "mismatch",
            "The uploaded policy's stated validity interval is inconsistent. Its clauses are not verified as applicable to this historical case.",
        )
    if not effective_date <= treatment_date <= end_date:
        return (
            "mismatch",
            "The uploaded policy's explicit validity dates do not cover the treatment date stated in the award. Its clauses are not verified as applicable to this historical case.",
        )
    return "verified_match", None


class InvestigationNotFoundError(LookupError):
    """Raised when an investigation ID is unknown or has been evicted."""


class InvalidInvestigationStateError(ValueError):
    """Raised when an operation is not valid for the current investigation."""


class ModuleExecutionError(RuntimeError):
    """Raised when an explicitly requested module action fails."""


class AgentOrchestrator:
    """Route investigations from validated module outputs and evidence quality."""

    def __init__(
        self,
        *,
        state_store: InvestigationStore | None = None,
        letter_reader: Callable = extract_case_document,
        policy_reader: Callable = extract_policy,
        evidence_retriever: Callable = build_evidence_pack,
        claim_analyzer: Callable = analyze_evidence_pack,
        appeal_generator: Callable = generate_appeal_draft,
    ) -> None:
        self._store = state_store or store
        self._letter_reader = letter_reader
        self._policy_reader = policy_reader
        self._evidence_retriever = evidence_retriever
        self._claim_analyzer = claim_analyzer
        self._appeal_generator = appeal_generator

    def investigate(
        self,
        letter_bytes: bytes,
        letter_filename: str,
        policy_bytes: bytes | None = None,
        policy_filename: str | None = None,
    ) -> InvestigationResponse:
        now = datetime.now(timezone.utc)
        record = InvestigationRecord(
            investigation_id=str(uuid.uuid4()),
            status="running",
            current_agent="ORCHESTRATOR",
            next_action="Read the supplied documents and assess information completeness.",
            created_at=now,
            updated_at=now,
        )
        self._store.save(record)
        self._event(
            record,
            "ORCHESTRATOR",
            "start_investigation",
            "DECISION",
            "Start document reading",
            "The investigation has no validated module outputs yet.",
        )
        self._read_documents(
            record,
            letter_bytes=letter_bytes,
            letter_filename=letter_filename,
            policy_bytes=policy_bytes,
            policy_filename=policy_filename,
        )
        self._execute_decisions(record)
        return self._response(record)

    def resume(
        self,
        investigation_id: str,
        *,
        letter_bytes: bytes | None = None,
        letter_filename: str | None = None,
        policy_bytes: bytes | None = None,
        policy_filename: str | None = None,
        retry_failed_step: bool = False,
    ) -> InvestigationResponse:
        record = self._get_record(investigation_id)
        has_updated_documents = letter_bytes is not None or policy_bytes is not None
        if record.status in ("completed", "running"):
            raise InvalidInvestigationStateError(
                f"Cannot resume an investigation in {record.status} state."
            )
        if (
            record.status == "failed"
            and record.current_agent == "DOCUMENT_AGENT"
            and not has_updated_documents
        ):
            raise InvalidInvestigationStateError(
                "The failed document-reading step requires an updated document upload."
            )
        if not has_updated_documents and not retry_failed_step:
            raise InvalidInvestigationStateError(
                "Supply an updated document or explicitly request a failed-step retry."
            )
        if record.status == "awaiting_user_input" and not has_updated_documents:
            raise InvalidInvestigationStateError(
                "A document containing the missing information is required to resume."
            )

        record.status = "running"
        record.current_agent = "ORCHESTRATOR"
        record.next_action = "Validate updated inputs and reassess the next step."
        record.missing_information = []
        record.evidence_conflicts = []
        record.analysis = None
        record.appeal = None
        record.appeal_status = "not_requested"
        if has_updated_documents:
            record.evidence_pack = None
        self._event(
            record,
            "ORCHESTRATOR",
            "resume_investigation",
            "DECISION",
            "Reassess supplied updates",
            "The user supplied updated source material or explicitly requested a failed-step retry.",
        )
        if has_updated_documents:
            self._read_documents(
                record,
                letter_bytes=letter_bytes,
                letter_filename=letter_filename,
                policy_bytes=policy_bytes,
                policy_filename=policy_filename,
            )
        self._execute_decisions(record)
        return self._response(record)

    def get(self, investigation_id: str) -> InvestigationResponse:
        return self._response(self._get_record(investigation_id))

    def generate_appeal(
        self,
        investigation_id: str,
        *,
        user_requested: bool,
    ) -> InvestigationResponse:
        if not user_requested:
            raise InvalidInvestigationStateError(
                "Appeal generation requires an explicit user request."
            )
        record = self._get_record(investigation_id)
        if record.analysis is None or record.evidence_pack is None:
            raise InvalidInvestigationStateError(
                "A validated claim analysis is required before an appeal draft."
            )
        if record.evidence_conflicts:
            raise InvalidInvestigationStateError(
                "Resolve evidence conflicts before requesting an appeal draft."
            )
        if record.appeal is not None:
            return self._response(record)

        record.current_agent = "APPEAL_SPECIALIST"
        self._event(
            record,
            "APPEAL_SPECIALIST",
            "generate_appeal_draft",
            "STARTED",
            "Generate a review-required draft",
            "The user explicitly called the appeal-generation action.",
        )
        try:
            appeal = self._appeal_generator(
                record.evidence_pack,
                record.analysis,
                letter=record.letter,
                policy=record.policy,
            )
            if not isinstance(appeal, GeneratedAppeal):
                appeal = GeneratedAppeal.model_validate(appeal)
        except Exception as exc:
            record.appeal_status = "failed"
            record.current_agent = "APPEAL_SPECIALIST"
            record.next_action = "Review the appeal module failure before retrying."
            self._event(
                record,
                "APPEAL_SPECIALIST",
                "generate_appeal_draft",
                "FAILED",
                "Appeal draft generation failed",
                "The existing appeal module did not return a valid draft.",
                metadata={"error_type": type(exc).__name__},
            )
            raise ModuleExecutionError(
                "The existing appeal generator could not create a draft."
            ) from exc

        if appeal.human_review_required is not True:
            raise ModuleExecutionError(
                "The appeal generator returned a draft without its required review gate."
            )
        record.appeal = appeal
        record.appeal_status = "draft_ready"
        record.current_agent = "APPEAL_SPECIALIST"
        record.next_action = "Edit and verify the draft. It has not been sent."
        self._event(
            record,
            "APPEAL_SPECIALIST",
            "generate_appeal_draft",
            "WAITING_FOR_APPROVAL",
            "Draft ready for human review",
            "Drafting was requested; the system will not submit it or contact the insurer.",
            metadata={"human_review_required": True},
        )
        self._save(record)
        return self._response(record)

    def _read_documents(
        self,
        record: InvestigationRecord,
        *,
        letter_bytes: bytes | None,
        letter_filename: str | None,
        policy_bytes: bytes | None,
        policy_filename: str | None,
    ) -> None:
        if letter_bytes is not None:
            record.current_agent = "DOCUMENT_AGENT"
            self._event(
                record,
                "DOCUMENT_AGENT",
                "read_rejection_letter",
                "STARTED",
                "Read supplied case document",
                "The Module 1 reader validates the supplied document type before extraction.",
            )
            try:
                result = self._letter_reader(letter_bytes, letter_filename or "upload")
                if isinstance(result, ErrorResult):
                    self._fail(
                        record,
                        "DOCUMENT_AGENT",
                        "read_rejection_letter",
                        result.error,
                        error_type=(
                            "UnsupportedDocumentType"
                            if result.error.startswith("Unsupported document type.")
                            else "ReaderError"
                        ),
                    )
                    record.next_action = result.error
                    return
                if isinstance(result, HistoricalAwardResult):
                    record.historical_award = result
                    record.letter = None
                    started_title, started_reason = _document_activity_details(
                        result, completed=False
                    )
                    completed_title, completed_reason = _document_activity_details(
                        result, completed=True
                    )
                else:
                    record.letter = LetterResult.model_validate(result)
                    record.historical_award = None
                    started_title, started_reason = _document_activity_details(
                        record.letter, completed=False
                    )
                    completed_title, completed_reason = _document_activity_details(
                        record.letter, completed=True
                    )
            except Exception as exc:
                self._fail(
                    record,
                    "DOCUMENT_AGENT",
                    "read_rejection_letter",
                    "The case document could not be classified or read.",
                    error_type=type(exc).__name__,
                )
                return
            record.events[-1].decision = started_title
            record.events[-1].reason = started_reason
            record.events[-1].metadata = {
                **record.events[-1].metadata,
                "document_type": (
                    record.historical_award.document_type
                    if record.historical_award is not None
                    else str(getattr(record.letter.document_type, "value", record.letter.document_type))
                ),
            }
            self._save(record)
            self._event(
                record,
                "DOCUMENT_AGENT",
                "read_rejection_letter",
                "COMPLETED",
                completed_title,
                completed_reason,
                metadata={
                    "document_type": (
                        record.historical_award.document_type
                        if record.historical_award is not None
                        else str(getattr(record.letter.document_type, "value", record.letter.document_type))
                    ),
                },
            )

        if policy_bytes is not None:
            record.current_agent = "DOCUMENT_AGENT"
            self._event(
                record,
                "DOCUMENT_AGENT",
                "extract_policy",
                "STARTED",
                "Read supplied policy document",
                "The existing Module 1 reader is processing the supplied file.",
            )
            try:
                result = self._policy_reader(policy_bytes, policy_filename or "upload")
                if isinstance(result, ErrorResult):
                    self._fail(
                        record,
                        "DOCUMENT_AGENT",
                        "extract_policy",
                        result.error,
                        error_type=(
                            "UnsupportedDocumentType"
                            if result.error.startswith("Unsupported document type.")
                            else "ReaderError"
                        ),
                    )
                    record.next_action = result.error
                    return
                record.policy = PolicyResult.model_validate(result)
            except Exception as exc:
                self._fail(
                    record,
                    "DOCUMENT_AGENT",
                    "extract_policy",
                    "The policy document could not be read.",
                    error_type=type(exc).__name__,
                )
                return
            started_title, started_reason = _document_activity_details(
                record.policy, completed=False
            )
            completed_title, completed_reason = _document_activity_details(
                record.policy, completed=True
            )
            record.events[-1].decision = started_title
            record.events[-1].reason = started_reason
            record.events[-1].metadata = {
                **record.events[-1].metadata,
                "document_type": str(getattr(record.policy.document_type, "value", record.policy.document_type)),
            }
            self._save(record)
            self._event(
                record,
                "DOCUMENT_AGENT",
                "extract_policy",
                "COMPLETED",
                completed_title,
                completed_reason,
                metadata={
                    "missing_field_count": len(record.policy.unreadable_or_missing),
                    "reader_flagged_review": record.policy.needs_user_action,
                    "document_type": str(getattr(record.policy.document_type, "value", record.policy.document_type)),
                },
            )

    def _execute_decisions(self, record: InvestigationRecord) -> None:
        if record.status == "failed":
            return
        if record.historical_award is not None:
            compatibility, warning = _policy_compatibility(
                record.historical_award,
                record.policy,
            )
            record.policy_compatibility = compatibility
            record.policy_compatibility_warning = warning
            record.status = "completed"
            record.current_agent = "ORCHESTRATOR"
            record.missing_information = []
            record.next_action = "Review the historical award findings, source references, and policy compatibility."
            self._event(
                record,
                "ORCHESTRATOR",
                "complete_historical_award_analysis",
                "DECISION",
                "Historical award extraction ready for review",
                "The award is presented as historical source material; uploaded policy applicability is reported separately.",
                metadata={"policy_compatibility": compatibility},
            )
            self._save(record)
            return
        missing = self._missing_fields(record)
        conflicts = self._source_conflicts(record)
        if missing:
            record.missing_information = missing
            self._pause(
                record,
                "awaiting_user_input",
                "ORCHESTRATOR",
                "Request missing source information",
                "Wait for the user to provide the required fields.",
                "A required field is missing or the document reader flagged an extraction for review.",
                metadata={"missing_fields": missing},
            )
            return
        if conflicts:
            record.evidence_conflicts = conflicts
            self._pause(
                record,
                "awaiting_human_review",
                "ORCHESTRATOR",
                "Pause on conflicting source information",
                "Wait for a person to reconcile the supplied sources.",
                "The supplied documents disagree on claim or policy identifiers.",
                metadata={"conflict_fields": conflicts},
            )
            return
        if record.letter is None:
            record.missing_information = ["Rejection letter"]
            self._pause(
                record,
                "awaiting_user_input",
                "ORCHESTRATOR",
                "Request required documents",
                "Wait for the missing source document.",
                "Both source documents are needed before evidence retrieval.",
                metadata={"missing_fields": record.missing_information},
            )
            return

        if record.evidence_pack is None:
            record.current_agent = "POLICY_RESEARCH_AGENT"
            self._event(
                record,
                "POLICY_RESEARCH_AGENT",
                "retrieve_policy_and_regulatory_evidence",
                "STARTED",
                "Retrieve relevant evidence",
                "The existing Module 3 retriever will build a validated evidence pack.",
            )
            try:
                record.evidence_pack = EvidencePack.model_validate(
                    self._evidence_retriever(record.letter, record.policy)
                )
            except Exception as exc:
                self._fail(
                    record,
                    "POLICY_RESEARCH_AGENT",
                    "retrieve_policy_and_regulatory_evidence",
                    "The evidence retriever failed; no analysis was generated.",
                    error_type=type(exc).__name__,
                )
                return
            if any("knowledge base has not been built" in warning.casefold()
                   for warning in record.evidence_pack.warnings):
                self._fail(
                    record,
                    "POLICY_RESEARCH_AGENT",
                    "retrieve_policy_and_regulatory_evidence",
                    "The knowledge base is unavailable; evidence retrieval cannot proceed.",
                    error_type="KnowledgeBaseUnavailable",
                )
                return

            sufficient = self._has_useful_evidence(record.evidence_pack)
            self._event(
                record,
                "POLICY_RESEARCH_AGENT",
                "retrieve_policy_and_regulatory_evidence",
                "COMPLETED",
                "Evidence pack validated",
                "Evidence quality is evaluated before the analyzer is considered.",
                metadata={
                    "policy_evidence_count": len(record.evidence_pack.policy_evidence),
                    "regulatory_evidence_count": len(record.evidence_pack.regulatory_evidence),
                    "low_confidence_count": len(record.evidence_pack.low_confidence_hits),
                    "useful_evidence_found": sufficient,
                },
            )
            if not sufficient:
                self._targeted_retrieval(record)
                if record.status != "running":
                    return

        if record.evidence_pack is None:
            return
        if not self._has_useful_evidence(record.evidence_pack):
            self._pause(
                record,
                "awaiting_human_review",
                "ORCHESTRATOR",
                "Pause because evidence remains insufficient",
                "Do not run the analyzer; request human review.",
                "A focused retrieval did not produce sufficiently reliable policy or regulatory evidence.",
                metadata={
                    "policy_evidence_count": len(record.evidence_pack.policy_evidence),
                    "regulatory_evidence_count": len(record.evidence_pack.regulatory_evidence),
                },
            )
            return
        if record.analysis is not None:
            record.status = "completed"
            record.current_agent = "ORCHESTRATOR"
            record.next_action = "Review the preliminary assessment and sources."
            self._save(record)
            return
        self._execute_analysis(record)

    def _execute_analysis(self, record: InvestigationRecord) -> None:
        record.current_agent = "CLAIM_INVESTIGATOR"
        self._event(
            record,
            "CLAIM_INVESTIGATOR",
            "analyze_evidence_pack",
            "STARTED",
            "Analyze validated evidence",
            "Module 4 runs only after required documents and useful evidence pass routing checks.",
        )
        try:
            analysis = ClaimAnalysis.model_validate(
                self._claim_analyzer(record.evidence_pack)
            )
            if analysis.case_id != record.evidence_pack.case_id:
                raise ValueError("Analyzer output case ID does not match the EvidencePack.")
            record.analysis = analysis
        except Exception as exc:
            self._fail(
                record,
                "CLAIM_INVESTIGATOR",
                "analyze_evidence_pack",
                "The analyzer failed; no final conclusion was recorded.",
                error_type=type(exc).__name__,
            )
            return
        self._event(
            record,
            "CLAIM_INVESTIGATOR",
            "analyze_evidence_pack",
            "COMPLETED",
            "Preliminary assessment validated",
            "The result is an AI-assisted assessment, not a legal decision.",
            metadata={
                "outcome": record.analysis.assessment.outcome,
                "human_review_required": record.analysis.needs_human_review,
            },
        )

        if (
            record.analysis.assessment.outcome == "CONFLICTING_EVIDENCE"
            or record.analysis.contradicting_evidence
        ):
            record.evidence_conflicts = [
                "The analyzer identified conflicting evidence; review its cited sources."
            ]
            self._pause(
                record,
                "awaiting_human_review",
                "ORCHESTRATOR",
                "Pause on conflicting evidence",
                "Request human review of the cited evidence before proceeding.",
                "The preliminary analysis reports conflicting evidence.",
                metadata={"conflict_count": len(record.evidence_conflicts)},
            )
            return
        if record.analysis.assessment.outcome == "INSUFFICIENT_EVIDENCE":
            self._pause(
                record,
                "awaiting_human_review",
                "ORCHESTRATOR",
                "Pause on insufficient evidence",
                "Request human review instead of reporting a definitive outcome.",
                "The preliminary analysis could not resolve the case from supplied evidence.",
                metadata={"missing_information_count": len(record.analysis.missing_information)},
            )
            return
        if record.analysis.missing_information or record.analysis.questions_for_user:
            record.missing_information = list(dict.fromkeys(
                [item.information for item in record.analysis.missing_information]
                + record.analysis.questions_for_user
            ))
            self._pause(
                record,
                "awaiting_user_input",
                "ORCHESTRATOR",
                "Request analyst-identified missing information",
                "Wait for user answers before continuing the investigation.",
                "Module 4 identified information that could change the preliminary assessment.",
                metadata={"missing_item_count": len(record.missing_information)},
            )
            return

        record.status = "completed"
        record.current_agent = "ORCHESTRATOR"
        record.next_action = "Review the preliminary assessment and sources."
        self._event(
            record,
            "ORCHESTRATOR",
            "complete_investigation",
            "DECISION",
            "Investigation ready for user review",
            "Evidence and analysis passed routing checks; no appeal was generated.",
        )
        self._save(record)

    def _targeted_retrieval(self, record: InvestigationRecord) -> None:
        assert record.letter is not None
        assert record.evidence_pack is not None
        topics = list(dict.fromkeys(
            item.topic for item in record.evidence_pack.not_found_topics
            if item.topic in TOPICS
        ))[:2]
        if not topics:
            category = getattr(record.letter.rejection_category, "value", "claim_review")
            topics = [
                topic for topic in (
                    "continuity_credit" if category in _COVERAGE_HISTORY_CATEGORIES
                    else "claim_repudiation_procedure",
                )
                if topic in TOPICS
            ]
        focused_queries = [
            (topic, TOPICS[topic].queries[0])
            for topic in topics
            if TOPICS[topic].queries
        ]
        if not focused_queries:
            self._event(
                record,
                "ORCHESTRATOR",
                "route_insufficient_evidence",
                "DECISION",
                "Do not retry retrieval",
                "No supported focused query could be derived from the retrieval status.",
            )
            return

        self._event(
            record,
            "ORCHESTRATOR",
            "route_insufficient_evidence",
            "DECISION",
            "Try one focused retrieval",
            "The initial pack reported missing topics and the rejection category supports a targeted search.",
            metadata={"topics": topics},
        )
        self._event(
            record,
            "POLICY_RESEARCH_AGENT",
            "focused_evidence_retrieval",
            "STARTED",
            "Search missing evidence topics",
            "The existing Module 3 retriever is called once with focused topic queries.",
            metadata={"topics": topics},
        )
        try:
            focused_pack = EvidencePack.model_validate(
                self._evidence_retriever(
                    record.letter,
                    record.policy,
                    additional_queries=focused_queries,
                )
            )
        except Exception as exc:
            self._fail(
                record,
                "POLICY_RESEARCH_AGENT",
                "focused_evidence_retrieval",
                "The focused evidence retrieval failed.",
                error_type=type(exc).__name__,
            )
            return
        if self._has_useful_evidence(focused_pack):
            record.evidence_pack = focused_pack
        self._event(
            record,
            "POLICY_RESEARCH_AGENT",
            "focused_evidence_retrieval",
            "COMPLETED",
            "Focused retrieval result validated",
            "Only validated retrieval output is retained for the next routing decision.",
            metadata={
                "useful_evidence_found": self._has_useful_evidence(focused_pack),
                "regulatory_evidence_count": len(focused_pack.regulatory_evidence),
                "policy_evidence_count": len(focused_pack.policy_evidence),
            },
        )

    def _missing_fields(self, record: InvestigationRecord) -> list[str]:
        missing: list[str] = []
        if record.letter is None:
            missing.append("Rejection letter")
        else:
            missing.extend(
                f"Letter field: {field.replace('_', ' ')}"
                for field in record.letter.unreadable_or_missing
            )
            missing.extend(
                f"Letter field: {item.field.replace('_', ' ')}"
                for item in record.letter.missing_fields
                if item.reason == "required_for_workflow"
                and item.field != "policy_number"
            )
            if record.letter.needs_user_action and not record.letter.unreadable_or_missing:
                missing.append("Rejection letter fields flagged for reader review")
            if record.letter.rejection_category == "unclear":
                missing.append("Clarified rejection reason")
        if record.policy is not None:
            missing.extend(
                f"Policy field: {field.replace('_', ' ')}"
                for field in record.policy.unreadable_or_missing
                if field != "policy_number"
            )
            missing.extend(
                f"Policy field: {item.field.replace('_', ' ')}"
                for item in record.policy.missing_fields
                if item.reason == "required_for_workflow"
                and item.field != "policy_number"
            )
            if record.policy.needs_user_action and not record.policy.unreadable_or_missing:
                missing.append("Policy fields flagged for reader review")
        if record.letter:
            category = getattr(record.letter.rejection_category, "value", record.letter.rejection_category)
            if category in _COVERAGE_HISTORY_CATEGORIES:
                if record.policy is None or not record.policy.policy_start_date:
                    missing.append("Policy start date")
                if record.policy is None or record.policy.continuous_coverage_years is None:
                    missing.append("Renewal/portability history (continuous coverage years)")
        return list(dict.fromkeys(missing))

    @staticmethod
    def _source_conflicts(record: InvestigationRecord) -> list[str]:
        if record.letter is None or record.policy is None:
            return []
        conflicts = []
        for label, letter_value, policy_value in (
            ("insurer name", record.letter.insurer_name, record.policy.insurer_name),
            ("policy number", record.letter.policy_number, record.policy.policy_number),
        ):
            if (
                letter_value
                and policy_value
                and letter_value.strip().casefold() != policy_value.strip().casefold()
            ):
                conflicts.append(f"{label.title()} differs between the supplied documents.")
        return conflicts

    @staticmethod
    def _has_useful_evidence(pack: EvidencePack) -> bool:
        return bool(
            pack.policy_evidence
            or any(item.confidence in ("high", "medium") for item in pack.regulatory_evidence)
        )

    def _fail(
        self,
        record: InvestigationRecord,
        agent: str,
        action: str,
        reason: str,
        *,
        error_type: str,
    ) -> None:
        record.status = "failed"
        record.current_agent = agent
        record.next_action = "Review the module failure and explicitly retry or provide an updated document."
        self._event(
            record,
            agent,
            action,
            "FAILED",
            reason,
            "The module failure was recorded without logging document content or provider credentials.",
            metadata={"error_type": error_type},
        )

    def _pause(
        self,
        record: InvestigationRecord,
        status: str,
        agent: str,
        action: str,
        decision: str,
        reason: str,
        *,
        metadata: dict | None = None,
    ) -> None:
        record.status = status
        record.current_agent = agent
        record.next_action = decision
        self._event(
            record,
            agent,
            action,
            "PAUSED",
            decision,
            reason,
            metadata=metadata,
        )

    def _event(
        self,
        record: InvestigationRecord,
        agent: str,
        action: str,
        status: str,
        decision: str,
        reason: str,
        *,
        metadata: dict | None = None,
    ) -> None:
        record.events.append(AgentEvent(
            event_id=str(uuid.uuid4()),
            investigation_id=record.investigation_id,
            agent_name=agent,
            action=action,
            decision=decision,
            reason=reason,
            status=status,
            timestamp=datetime.now(timezone.utc),
            metadata=metadata or {},
        ))
        if len(record.events) > MAX_EVENTS_PER_INVESTIGATION:
            record.events = record.events[-MAX_EVENTS_PER_INVESTIGATION:]
        record.updated_at = datetime.now(timezone.utc)
        self._save(record)

    def _get_record(self, investigation_id: str) -> InvestigationRecord:
        record = self._store.get(investigation_id)
        if record is None:
            raise InvestigationNotFoundError("Investigation not found.")
        return record

    def _save(self, record: InvestigationRecord) -> None:
        record.updated_at = datetime.now(timezone.utc)
        self._store.save(record)

    @staticmethod
    def _response(record: InvestigationRecord) -> InvestigationResponse:
        return InvestigationResponse.model_validate(record.model_dump())


orchestrator = AgentOrchestrator()
