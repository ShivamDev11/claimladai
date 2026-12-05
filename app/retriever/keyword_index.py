"""Small in-memory BM25 index over the knowledge-base chunks."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from app.kb.kb import KBChunk, KnowledgeBase

_TOKEN_RE = re.compile(r"\d+(?:\.\d+)+|[a-z0-9]+", re.IGNORECASE)
STOP_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by",
    "for", "from", "has", "have", "in", "into", "is", "it", "of", "on",
    "or", "that", "the", "their", "this", "to", "was", "were", "what",
    "when", "where", "which", "who", "with",
})


def normalize_token(token: str) -> str:
    if re.fullmatch(r"\d+(?:\.\d+)+", token):
        return token
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str, *, meaningful_only: bool = True) -> List[str]:
    tokens = [normalize_token(token.lower()) for token in _TOKEN_RE.findall(text)]
    if meaningful_only:
        tokens = [token for token in tokens if token not in STOP_WORDS]
    return tokens


@dataclass
class KeywordHit:
    chunk: KBChunk
    score: float
    rank: int


class KeywordIndex:
    def __init__(self) -> None:
        self.chunks: List[KBChunk] = []
        self._tokens: List[List[str]] = []
        self._frequencies: List[Counter[str]] = []
        self._document_frequency: Counter[str] = Counter()
        self._average_length = 0.0
        self.last_updated: str | None = None
        self._built = False

    def rebuild(self, chunks: Sequence[KBChunk], last_updated: str | None) -> None:
        self.chunks = list(chunks)
        self._tokens = [tokenize(chunk.text) for chunk in self.chunks]
        self._frequencies = [Counter(tokens) for tokens in self._tokens]
        self._document_frequency = Counter()
        for frequencies in self._frequencies:
            self._document_frequency.update(frequencies.keys())
        self._average_length = (
            sum(map(len, self._tokens)) / len(self._tokens) if self._tokens else 0.0
        )
        self.last_updated = last_updated
        self._built = True

    def ensure_current(self, kb: KnowledgeBase) -> None:
        updated = kb.stats().last_updated
        if not self._built or updated != self.last_updated:
            self.rebuild(kb.all_chunks(), updated)

    def search(
        self,
        query: str,
        k: int = 5,
        *,
        knowledge_category: Optional[str] = None,
        source_ids: Optional[set[str]] = None,
        doc_types: Optional[set[str]] = None,
        excluded_doc_types: Optional[set[str]] = None,
    ) -> List[KeywordHit]:
        terms = tokenize(query)
        if not terms or not self.chunks or k <= 0:
            return []

        total_documents = len(self.chunks)
        scored: List[Tuple[float, int]] = []
        for index, frequencies in enumerate(self._frequencies):
            chunk = self.chunks[index]
            if (
                knowledge_category
                and chunk.knowledge_category != knowledge_category
            ):
                continue
            if source_ids is not None and chunk.source_id not in source_ids:
                continue
            if doc_types is not None and chunk.doc_type not in doc_types:
                continue
            if excluded_doc_types is not None and chunk.doc_type in excluded_doc_types:
                continue
            score = 0.0
            length = len(self._tokens[index])
            for term in terms:
                term_frequency = frequencies.get(term, 0)
                if not term_frequency:
                    continue
                document_frequency = self._document_frequency[term]
                inverse_frequency = math.log(
                    1 + (total_documents - document_frequency + 0.5)
                    / (document_frequency + 0.5)
                )
                denominator = term_frequency + 1.5 * (
                    1 - 0.75 + 0.75 * length / max(self._average_length, 1.0)
                )
                score += inverse_frequency * term_frequency * 2.5 / denominator
            if score > 0:
                scored.append((score, index))

        scored.sort(key=lambda result: (-result[0], result[1]))
        return [
            KeywordHit(self.chunks[index], score, rank)
            for rank, (score, index) in enumerate(scored[:k], 1)
        ]


_INDEXES: Dict[str, KeywordIndex] = {}


def get_keyword_index(kb: KnowledgeBase) -> KeywordIndex:
    key = str(Path(kb._kb_dir).resolve())
    index = _INDEXES.setdefault(key, KeywordIndex())
    index.ensure_current(kb)
    return index
