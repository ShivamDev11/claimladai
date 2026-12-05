"""Bounded in-process storage for investigation state and event timelines."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import RLock

from app.orchestrator.schemas import InvestigationRecord


class InvestigationStore:
    """Keep at most a fixed number of active investigations in process memory."""

    def __init__(self, max_investigations: int = 100, max_age_hours: int = 24) -> None:
        self._max_investigations = max_investigations
        self._max_age = timedelta(hours=max_age_hours)
        self._records: dict[str, InvestigationRecord] = {}
        self._lock = RLock()

    def save(self, record: InvestigationRecord) -> None:
        with self._lock:
            self._purge_expired()
            self._records[record.investigation_id] = record.model_copy(deep=True)
            while len(self._records) > self._max_investigations:
                oldest_id = next(iter(self._records))
                del self._records[oldest_id]

    def get(self, investigation_id: str) -> InvestigationRecord | None:
        with self._lock:
            self._purge_expired()
            record = self._records.get(investigation_id)
            return record.model_copy(deep=True) if record is not None else None

    def _purge_expired(self) -> None:
        cutoff = datetime.now(timezone.utc) - self._max_age
        expired = [
            record_id
            for record_id, record in self._records.items()
            if record.created_at < cutoff
        ]
        for record_id in expired:
            del self._records[record_id]


store = InvestigationStore()
