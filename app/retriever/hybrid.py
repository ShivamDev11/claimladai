"""Vector and BM25 retrieval with reciprocal-rank fusion."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple, Type

from app.kb.kb import KnowledgeBase
from app.retriever.keyword_index import KeywordIndex, get_keyword_index
from app.retriever.schemas import (
    InsurerPolicyEvidence,
    KnowledgeEvidence,
    OmbudsmanDecisionEvidence,
    RegulatoryEvidence,
)
from app.retriever.settings import get_retriever_settings
from app.retriever.topics import TOPICS, Topic, answer_pattern_matches

RRF_CONSTANT = 60


def reciprocal_rank_fusion(
    vector_ids: Sequence[str],
    keyword_ids: Sequence[str],
    constant: int = RRF_CONSTANT,
) -> Dict[str, float]:
    scores: Dict[str, float] = {}
    for ranking in (vector_ids, keyword_ids):
        for rank, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (constant + rank)
    return scores


def _chunk_key(chunk: Any) -> Tuple[str, str, Optional[int], Optional[int]]:
    return (
        getattr(chunk, "source_id", ""),
        getattr(chunk, "text", ""),
        getattr(chunk, "page_start", None),
        getattr(chunk, "page_end", None),
    )


@dataclass
class _Candidate:
    chunk: Any
    vector_score: Optional[float] = None
    vector_rank: Optional[int] = None
    keyword_rank: Optional[int] = None
    rrf_score: float = 0.0
    from_vector: bool = False
    from_keyword: bool = False


def _topic_definition(topic_name: str, query: str) -> Topic:
    return TOPICS.get(
        topic_name,
        Topic(topic_name, [query], []),
    )


def _pages(page_start: Optional[int], page_end: Optional[int]) -> str:
    if page_start is None:
        return str(page_end) if page_end is not None else ""
    if page_end is None or page_start == page_end:
        return str(page_start)
    return f"{page_start}-{page_end}"


def _to_evidence(
    topic: str,
    candidate: _Candidate,
    topic_def: Topic,
    evidence_model: Type[KnowledgeEvidence],
) -> KnowledgeEvidence:
    chunk = candidate.chunk
    text = getattr(chunk, "text", "")
    anchors = [
        anchor for anchor in topic_def.anchor_words
        if anchor.casefold() in text.casefold()
    ]
    if candidate.from_vector and candidate.from_keyword and anchors:
        confidence = "high"
    elif candidate.from_vector and candidate.from_keyword:
        confidence = "medium"
    elif candidate.from_keyword and anchors:
        confidence = "medium"
    else:
        confidence = "low"
    answers_topic = (
        answer_pattern_matches(topic_def.answer_pattern, text)
        if topic_def.answer_pattern
        else True
    )
    return evidence_model(
        topic=topic,
        source_id=getattr(chunk, "source_id", ""),
        title=getattr(chunk, "title", ""),
        authority=getattr(chunk, "authority", ""),
        doc_type=getattr(chunk, "doc_type", ""),
        knowledge_category=getattr(chunk, "knowledge_category", "regulatory"),
        url=getattr(chunk, "url", ""),
        pages=_pages(
            getattr(chunk, "page_start", None),
            getattr(chunk, "page_end", None),
        ),
        section_label=getattr(chunk, "section_label", None),
        text=text,
        insurer=getattr(chunk, "insurer", None),
        product_name=getattr(chunk, "product_name", None),
        uin=getattr(chunk, "uin", None),
        publication_date=getattr(chunk, "publication_date", None),
        effective_date=getattr(chunk, "effective_date", None),
        version=getattr(chunk, "version", None),
        document_status=getattr(chunk, "document_status", None),
        vector_score=candidate.vector_score,
        vector_rank=candidate.vector_rank,
        keyword_rank=candidate.keyword_rank,
        rrf_score=candidate.rrf_score,
        confidence=confidence,
        anchors_matched=anchors,
        answers_topic=answers_topic,
    )


def _retrieve_category_evidence(
    kb: KnowledgeBase,
    queries: Sequence[Tuple[str, str]],
    *,
    knowledge_category: str,
    evidence_model: Type[KnowledgeEvidence],
    doc_types: Optional[set[str]] = None,
    excluded_doc_types: Optional[set[str]] = None,
    source_ids: Optional[set[str]] = None,
    keyword_only: bool = False,
    keyword_index: Optional[KeywordIndex] = None,
) -> Dict[str, Any]:
    settings = get_retriever_settings()
    index = keyword_index or get_keyword_index(kb)
    chunks = kb.all_chunks()
    id_by_key = {_chunk_key(chunk): chunk.chunk_id for chunk in chunks}
    chunks_by_id = {chunk.chunk_id: chunk for chunk in chunks}
    topic_queries: Dict[str, List[str]] = {}
    topic_candidates: Dict[str, Dict[str, _Candidate]] = {}

    for topic_name, query in queries:
        topic_queries.setdefault(topic_name, []).append(query)
        candidates = topic_candidates.setdefault(topic_name, {})
        vector_search = getattr(kb, "search_category", None)
        if keyword_only:
            vector_hits = []
        elif vector_search:
            vector_hits = vector_search(
                query,
                k=settings.top_k,
                knowledge_category=knowledge_category,
                source_id=next(iter(source_ids)) if source_ids and len(source_ids) == 1 else None,
                source_ids=source_ids if source_ids and len(source_ids) > 1 else None,
                doc_type=next(iter(doc_types)) if doc_types and len(doc_types) == 1 else None,
                excluded_doc_types=excluded_doc_types,
            )
        else:
            vector_hits = kb.search(query, k=settings.top_k)
        keyword_hits = index.search(
            query,
            k=settings.top_k,
            knowledge_category=knowledge_category,
            source_ids=source_ids,
            doc_types=doc_types,
            excluded_doc_types=excluded_doc_types,
        )
        vector_ids: List[str] = []
        keyword_ids: List[str] = []

        for rank, hit in enumerate(vector_hits, 1):
            chunk_id = id_by_key.get(_chunk_key(hit))
            if chunk_id is None:
                continue
            chunk = chunks_by_id[chunk_id]
            if (
                chunk.knowledge_category != knowledge_category
                or (source_ids is not None and chunk.source_id not in source_ids)
                or (doc_types is not None and chunk.doc_type not in doc_types)
                or (excluded_doc_types is not None and chunk.doc_type in excluded_doc_types)
            ):
                continue
            vector_ids.append(chunk_id)
            candidate = candidates.setdefault(
                chunk_id, _Candidate(chunks_by_id[chunk_id])
            )
            candidate.from_vector = True
            if candidate.vector_rank is None or rank < candidate.vector_rank:
                candidate.vector_rank = rank
                candidate.vector_score = hit.score

        for hit in keyword_hits:
            chunk_id = hit.chunk.chunk_id
            if (
                hit.chunk.knowledge_category != knowledge_category
                or (source_ids is not None and hit.chunk.source_id not in source_ids)
                or (doc_types is not None and hit.chunk.doc_type not in doc_types)
                or (excluded_doc_types is not None and hit.chunk.doc_type in excluded_doc_types)
            ):
                continue
            keyword_ids.append(chunk_id)
            candidate = candidates.setdefault(
                chunk_id, _Candidate(hit.chunk)
            )
            candidate.from_keyword = True
            if candidate.keyword_rank is None or hit.rank < candidate.keyword_rank:
                candidate.keyword_rank = hit.rank

        rrf = reciprocal_rank_fusion(vector_ids, keyword_ids)
        for chunk_id, score in rrf.items():
            candidate = candidates.get(chunk_id)
            if candidate is not None:
                candidate.rrf_score += score

    evidence_hits: List[KnowledgeEvidence] = []
    low_confidence: List[KnowledgeEvidence] = []
    topics_found: List[str] = []
    not_found: List[Dict[str, Any]] = []
    seen_chunks: set[str] = set()

    for topic_name, topic_candidate_map in topic_candidates.items():
        topic_def = _topic_definition(topic_name, topic_queries[topic_name][0])
        ranked = sorted(
            topic_candidate_map.items(),
            key=lambda entry: (-entry[1].rrf_score, entry[0]),
        )[:3]
        evidence = [
            _to_evidence(topic_name, candidate, topic_def, evidence_model)
            for _, candidate in ranked
        ]
        sufficient = [
            hit for hit in evidence
            if hit.confidence in ("high", "medium")
            and (not topic_def.answer_pattern or hit.answers_topic)
        ]
        if sufficient:
            topics_found.append(topic_name)
        else:
            reason = (
                "No retrieved chunk contains a concrete value for this topic"
                if topic_def.answer_pattern
                else "No retrieved chunk has sufficient matching evidence"
            )
            not_found.append({
                "topic": topic_name,
                "reason": reason,
                "queries_tried": topic_queries[topic_name],
            })

        for (chunk_id, _), hit in zip(ranked, evidence):
            if hit.confidence == "low":
                low_confidence.append(hit)
            elif hit in sufficient and chunk_id not in seen_chunks:
                if len(evidence_hits) < settings.max_evidence:
                    evidence_hits.append(hit)
                    seen_chunks.add(chunk_id)

    return {
        "evidence": evidence_hits,
        "topics_found": topics_found,
        "not_found_topics": not_found,
        "low_confidence_hits": low_confidence,
        "mode": "keyword_only" if keyword_only else "hybrid",
    }


def retrieve_regulatory_evidence(
    kb: KnowledgeBase,
    queries: Sequence[Tuple[str, str]],
    *,
    keyword_only: bool = False,
    keyword_index: Optional[KeywordIndex] = None,
) -> Dict[str, Any]:
    result = _retrieve_category_evidence(
        kb,
        queries,
        knowledge_category="regulatory",
        evidence_model=RegulatoryEvidence,
        excluded_doc_types={"ombudsman_award", "policy_wording", "cis"},
        keyword_only=keyword_only,
        keyword_index=keyword_index,
    )
    result["regulatory_evidence"] = result.pop("evidence")
    return result


def retrieve_ombudsman_decision_evidence(
    kb: KnowledgeBase,
    queries: Sequence[Tuple[str, str]],
    *,
    keyword_only: bool = False,
    keyword_index: Optional[KeywordIndex] = None,
) -> List[OmbudsmanDecisionEvidence]:
    result = _retrieve_category_evidence(
        kb,
        queries,
        knowledge_category="regulatory",
        evidence_model=OmbudsmanDecisionEvidence,
        doc_types={"ombudsman_award"},
        keyword_only=keyword_only,
        keyword_index=keyword_index,
    )
    return result["evidence"]


def retrieve_insurer_policy_evidence(
    kb: KnowledgeBase,
    queries: Sequence[Tuple[str, str]],
    source_ids: set[str],
    *,
    keyword_only: bool = False,
    keyword_index: Optional[KeywordIndex] = None,
) -> List[InsurerPolicyEvidence]:
    result = _retrieve_category_evidence(
        kb,
        queries,
        knowledge_category="insurer_policy",
        evidence_model=InsurerPolicyEvidence,
        source_ids=source_ids,
        keyword_only=keyword_only,
        keyword_index=keyword_index,
    )
    return result["evidence"]
