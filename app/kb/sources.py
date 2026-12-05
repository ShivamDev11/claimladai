"""
app/kb/sources.py — Load and validate data/sources.yaml.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

import yaml

from app.kb.settings import get_kb_settings

# Valid doc_type values
VALID_DOC_TYPES = frozenset({
    "regulation",
    "master_circular",
    "circular",
    "guideline",
    "ombudsman_rules",
    "ombudsman_award",
    "policy_wording",
    "cis",
    "other",
})
REGULATORY_DOC_TYPES = frozenset({
    "regulation",
    "master_circular",
    "circular",
    "guideline",
    "ombudsman_rules",
    "ombudsman_award",
    "other",
})
INSURER_POLICY_DOC_TYPES = frozenset({"policy_wording", "cis"})
VALID_KNOWLEDGE_CATEGORIES = frozenset({"regulatory", "insurer_policy"})


def category_for_doc_type(doc_type: str) -> str:
    """Return the default KB category; legacy ``other`` remains regulatory."""
    if doc_type in INSURER_POLICY_DOC_TYPES:
        return "insurer_policy"
    return "regulatory"


@dataclass
class Source:
    id: str
    title: str
    authority: str
    doc_type: str
    url: str
    local_file: Optional[str] = None
    effective_date: Optional[str] = None
    language: str = "en"
    topics: List[str] = field(default_factory=list)
    languages_to_keep: List[str] = field(default_factory=list)
    insurer: Optional[str] = None
    product_name: Optional[str] = None
    uin: Optional[str] = None
    publication_date: Optional[str] = None
    version: Optional[str] = None
    document_status: Optional[str] = None
    knowledge_category: str = "regulatory"


class SourceValidationError(Exception):
    """Raised when sources.yaml has validation errors."""

    def __init__(self, errors: List[str]):
        self.errors = errors
        super().__init__(
            "Source validation errors:\n" + "\n".join(f"  - {e}" for e in errors)
        )


def load_sources(yaml_path: str | Path, settings=None) -> List[Source]:
    """Load and validate sources from a YAML file.

    Parameters
    ----------
    yaml_path : path to sources.yaml
    settings : optional KBSettings override (used in tests)

    Returns
    -------
    List of validated Source objects.

    Raises
    ------
    SourceValidationError if any validation errors are found.  All errors
    are collected and reported together.
    """
    if settings is None:
        settings = get_kb_settings()

    path = Path(yaml_path)
    if not path.exists():
        raise FileNotFoundError(f"Sources file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if data is None:
        return []

    # Support both top-level list and {"sources": [...]}
    if isinstance(data, dict):
        entries = data.get("sources", [])
    elif isinstance(data, list):
        entries = data
    else:
        raise SourceValidationError(["sources.yaml must contain a list or a mapping with a 'sources' key"])

    if entries is None:
        entries = []

    if not isinstance(entries, list):
        raise SourceValidationError(["'sources' must be a list"])

    errors: List[str] = []
    sources: List[Source] = []
    seen_ids: set[str] = set()

    required_fields = {"id", "title", "authority", "doc_type", "url"}

    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(f"Entry {idx}: must be a mapping")
            continue

        source_id = entry.get("id", f"<entry {idx}>")

        # Check required fields
        for field_name in required_fields:
            if field_name not in entry or not entry[field_name]:
                errors.append(f"[{source_id}] missing required field: {field_name}")

        # Duplicate id check
        raw_id = entry.get("id")
        if raw_id:
            if raw_id in seen_ids:
                errors.append(f"[{raw_id}] duplicate id")
            seen_ids.add(raw_id)

        # doc_type check
        doc_type = entry.get("doc_type")
        if doc_type and doc_type not in VALID_DOC_TYPES:
            errors.append(
                f"[{source_id}] invalid doc_type '{doc_type}'; "
                f"must be one of: {', '.join(sorted(VALID_DOC_TYPES))}"
            )

        knowledge_category = entry.get(
            "knowledge_category",
            category_for_doc_type(doc_type) if doc_type else "regulatory",
        )
        if knowledge_category not in VALID_KNOWLEDGE_CATEGORIES:
            errors.append(
                f"[{source_id}] invalid knowledge_category '{knowledge_category}'; "
                f"must be one of: {', '.join(sorted(VALID_KNOWLEDGE_CATEGORIES))}"
            )
        elif doc_type in INSURER_POLICY_DOC_TYPES and knowledge_category != "insurer_policy":
            errors.append(
                f"[{source_id}] doc_type '{doc_type}' must use "
                "knowledge_category 'insurer_policy'"
            )
        elif doc_type in REGULATORY_DOC_TYPES and knowledge_category != "regulatory":
            errors.append(
                f"[{source_id}] doc_type '{doc_type}' must use "
                "knowledge_category 'regulatory'"
            )
        elif knowledge_category == "insurer_policy" and doc_type not in INSURER_POLICY_DOC_TYPES:
            errors.append(
                f"[{source_id}] insurer_policy sources must use doc_type "
                "'policy_wording' or 'cis'"
            )

        # URL validation
        url = entry.get("url")
        if url:
            parsed = urlparse(url)
            if parsed.scheme != "https":
                errors.append(f"[{source_id}] url must use https (got '{parsed.scheme}')")
            elif parsed.hostname:
                if not settings.is_domain_allowed(parsed.hostname):
                    errors.append(
                        f"[{source_id}] url host '{parsed.hostname}' is not in "
                        f"ALLOWED_DOMAINS ({settings.allowed_domains}) and does not end with .gov.in"
                    )

        # Build the Source if we have enough info (even with errors, to
        # allow partial loading during development)
        if all(entry.get(f) for f in required_fields):
            topics = entry.get("topics", [])
            if isinstance(topics, str):
                topics = [topics]
            langs_to_keep = entry.get("languages_to_keep")
            if langs_to_keep is None:
                lang = entry.get("language", "en")
                langs_to_keep = [lang] if lang else ["en"]
            elif isinstance(langs_to_keep, str):
                langs_to_keep = [langs_to_keep]
            sources.append(
                Source(
                    id=entry["id"],
                    title=entry["title"],
                    authority=entry["authority"],
                    doc_type=entry["doc_type"],
                    url=entry["url"],
                    local_file=entry.get("local_file"),
                    effective_date=entry.get("effective_date"),
                    language=entry.get("language", "en"),
                    topics=topics or [],
                    languages_to_keep=langs_to_keep,
                    insurer=entry.get("insurer"),
                    product_name=entry.get("product_name"),
                    uin=entry.get("UIN", entry.get("uin")),
                    publication_date=entry.get("publication_date"),
                    version=entry.get("version"),
                    document_status=entry.get("document_status"),
                    knowledge_category=knowledge_category,
                )
            )

    if errors:
        raise SourceValidationError(errors)

    return sources
