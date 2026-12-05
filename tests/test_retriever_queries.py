from __future__ import annotations

from app.reader.schemas import LetterResult
from app.retriever.query_builder import build_queries
from app.retriever.settings import get_retriever_settings
from app.retriever.topics import REJECTION_CATEGORY_TOPICS


def _letter(category: str, language: str = "English") -> LetterResult:
    return LetterResult(
        document_type="rejection_letter",
        language=language,
        rejection_category=category,
        rejection_reason_verbatim="TEST RULE synthetic rejection reason",
    )


def test_categories_include_expected_topics_and_always_include_grievance():
    for category, expected in REJECTION_CATEGORY_TOPICS.items():
        names = {name for name, _ in build_queries(_letter(category))}
        assert names >= set(expected)
        assert "grievance_and_ombudsman" in names


def test_english_adds_one_reason_query_and_hindi_does_not(monkeypatch):
    monkeypatch.setenv("RETRIEVER_MAX_QUERIES", "20")
    get_retriever_settings.cache_clear()
    try:
        english = build_queries(_letter("other", "English"))
        hindi = build_queries(_letter("other", "Hindi"))
    finally:
        get_retriever_settings.cache_clear()

    reason_queries = [query for topic, query in english if topic == "rejection_reason"]
    assert reason_queries == ["TEST RULE synthetic rejection reason"]
    assert not any(topic == "rejection_reason" for topic, _ in hindi)


def test_query_cap_is_respected_and_extra_reason_is_dropped_last(monkeypatch):
    monkeypatch.setenv("RETRIEVER_MAX_QUERIES", "2")
    get_retriever_settings.cache_clear()
    try:
        queries = build_queries(_letter("pre_existing_disease"))
    finally:
        get_retriever_settings.cache_clear()

    assert len(queries) == 2
    assert all(topic != "rejection_reason" for topic, _ in queries)
