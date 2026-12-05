"""Date and duration computations without interpretation."""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any, Dict, Optional, Tuple

from app.reader.schemas import LetterResult, PolicyResult

_DURATION_PART_RE = re.compile(
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>days?|months?|years?)",
    re.IGNORECASE,
)


def parse_date(value: str | None) -> Optional[date]:
    if not value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, month_zero_based = divmod(month_index, 12)
    month = month_zero_based + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def months_between(start: date, end: date) -> Tuple[int, int]:
    if end < start:
        months, days = months_between(end, start)
        return -months, -days
    months = (end.year - start.year) * 12 + end.month - start.month
    anniversary = _add_months(start, months)
    if end.day < start.day:
        months -= 1
        anniversary = _add_months(start, months)
    return months, (end - anniversary).days


def parse_duration_to_months(text: str | None) -> Optional[float]:
    if not text:
        return None
    matches = list(_DURATION_PART_RE.finditer(text))
    if not matches or "".join(match.group(0) for match in matches).replace(" ", "") == "":
        return None
    remainder = _DURATION_PART_RE.sub("", text)
    if remainder.strip(" ,;andAND"):
        return None

    total = 0.0
    for match in matches:
        value = float(match.group("value"))
        unit = match.group("unit").lower()
        if unit.startswith("year"):
            total += value * 12
        elif unit.startswith("month"):
            total += value
        else:
            total += value / 30
    return int(total) if total.is_integer() else total


def _duration_is_approximate(text: str) -> bool:
    return any(match.group("unit").lower().startswith("day") for match in _DURATION_PART_RE.finditer(text))


def _deadline_date(letter_date: date, text: str) -> Optional[date]:
    matches = list(_DURATION_PART_RE.finditer(text or ""))
    if not matches:
        return None
    duration_text = matches[0].group(0)
    parsed = _DURATION_PART_RE.fullmatch(duration_text.strip())
    if parsed is None:
        return None
    amount = float(parsed.group("value"))
    unit = parsed.group("unit").lower()
    if unit.startswith("day"):
        if not amount.is_integer():
            return None
        return letter_date + timedelta(days=int(amount))
    if unit.startswith("month"):
        if not amount.is_integer():
            return None
        return _add_months(letter_date, int(amount))
    return None


def compute_facts(letter: LetterResult, policy: Optional[PolicyResult]) -> Dict[str, Any]:
    facts: Dict[str, Any] = {}
    policy_months = None
    pre_existing_waiting = False

    if policy:
        start = parse_date(policy.policy_start_date)
        admission = parse_date(letter.admission_date)
        if start is not None and admission is not None:
            elapsed_months, leftover_days = months_between(start, admission)
            policy_months = elapsed_months
            facts["policy_months_at_admission"] = {
                "value": {"months": elapsed_months, "leftover_days": leftover_days},
                "inputs": {
                    "policy_start_date": policy.policy_start_date,
                    "admission_date": letter.admission_date,
                },
                "method": "complete calendar months with leftover days",
                "caveats": [
                    "Continuous coverage can start earlier than this policy's start date (renewals, portability); confirm with the policyholder."
                ],
            }

        parsed_waiting = []
        for item in policy.waiting_periods:
            parsed_months = parse_duration_to_months(item.duration)
            parsed_waiting.append({
                "type": item.type,
                "duration": item.duration,
                "clause_ref": item.clause_ref,
                "parsed_months": parsed_months,
                "approximate": _duration_is_approximate(item.duration),
            })
            item_type = item.type.casefold()
            if parsed_months is not None and any(
                term in item_type for term in ("pre-existing", "pre existing", "ped")
            ):
                pre_existing_waiting = True
        facts["waiting_periods_parsed"] = {
            "value": parsed_waiting,
            "inputs": {"waiting_periods": [item.model_dump() for item in policy.waiting_periods]},
            "method": "duration text converted to months; day-based values use 30 days per month",
            "caveats": ["Day-based conversions are approximate."],
        }

    letter_date = parse_date(letter.letter_date)
    deadline = _deadline_date(letter_date, letter.deadline_mentioned_in_letter or "") if letter_date else None
    if deadline is not None:
        facts["letter_stated_deadline_date"] = {
            "value": deadline.isoformat(),
            "inputs": {
                "letter_date": letter.letter_date,
                "deadline_mentioned_in_letter": letter.deadline_mentioned_in_letter,
            },
            "method": "add the stated day or calendar-month duration to letter_date",
            "caveats": [],
        }

    admission = parse_date(letter.admission_date)
    discharge = parse_date(letter.discharge_date)
    if admission is not None and discharge is not None:
        facts["hospital_stay_days"] = {
            "value": (discharge - admission).days,
            "inputs": {
                "admission_date": letter.admission_date,
                "discharge_date": letter.discharge_date,
            },
            "method": "discharge date minus admission date",
            "caveats": [],
        }

    facts["comparison_inputs_ready"] = bool(
        policy_months is not None and pre_existing_waiting
    )
    return facts
