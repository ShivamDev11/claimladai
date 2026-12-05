"""Build deterministic searches from rejection category and letter language."""
from __future__ import annotations

from typing import List, Tuple

from app.reader.schemas import LetterResult
from app.retriever.settings import get_retriever_settings
from app.retriever.topics import REJECTION_CATEGORY_TOPICS, TOPICS


def build_queries(letter: LetterResult) -> List[Tuple[str, str]]:
    category = getattr(letter.rejection_category, "value", letter.rejection_category)
    names = REJECTION_CATEGORY_TOPICS.get(str(category), REJECTION_CATEGORY_TOPICS["unclear"])
    names = list(dict.fromkeys(names + ["grievance_and_ombudsman"]))
    queries: List[Tuple[str, str]] = [
        (name, TOPICS[name].queries[0])
        for name in names
        if TOPICS[name].queries
    ]
    queries.extend(
        (name, query)
        for name in names
        for query in TOPICS[name].queries[1:]
    )

    language = (letter.language or "").strip().casefold()
    reason = letter.rejection_reason_verbatim
    if reason and (language == "english" or language.startswith("en")):
        queries.append(("rejection_reason", reason[:200]))

    return queries[:get_retriever_settings().max_queries]
