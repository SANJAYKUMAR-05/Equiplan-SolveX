"""Server-side scheduling time guard for draft, queue and confirmation.

All event days are immutable offsets from control.week_start. Check Asia/Kolkata
event start instants against the current moving 28-day planning window. This
module never rewrites persisted plans or confirmations.
"""
from datetime import datetime, time, timedelta, date
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from equiplan_v1.domain import Option
from .planning_window import planning_window

IST = ZoneInfo("Asia/Kolkata")


def ist_now() -> datetime:
    return datetime.now(IST)


def ensure_schedulable(options, anchor: date | str, *, stage: str) -> None:
    """Reject expired/out-of-window enabled candidates; do not alter old records.

    stage='draft' is input validation (422).
    stage='queue' or 'approval' means the previously valid data is now stale (409).
    Disabled candidates are not schedulable and can be retained for audit/history.
    """
    now = ist_now().astimezone(IST)
    if stage not in ("draft", "queue", "approval"):
        raise ValueError("Unknown scheduling validation stage")
    original = date.fromisoformat(anchor) if isinstance(anchor, str) else anchor
    window = planning_window(original, today=now.date())
    for raw in options:
        option = raw if isinstance(raw, Option) else Option.model_validate(raw)
        if not option.enabled:
            continue
        actual_date = original + timedelta(days=option.day)
        if not (window["window_start_day"] <= option.day < window["window_end_day"]):
            raise HTTPException(
                422 if stage == "draft" else 409,
                f"Candidate {option.id}: {actual_date.isoformat()} is outside the active 28-day planning window; refresh and choose an upcoming date.",
            )
        start = datetime.combine(actual_date, time(hour=option.start // 60, minute=option.start % 60), tzinfo=IST)
        if start <= now:
            raise HTTPException(
                422 if stage == "draft" else 409,
                f"Candidate {option.id}: event start {start.strftime('%Y-%m-%d %H:%M IST')} has passed; choose a future start time.",
            )
