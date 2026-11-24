"""View a moving 28-day horizon without rebasing immutable event records.

All persisted relative day and minute values remain measured from the original
control.week_start. Changing that anchor would corrupt confirmed sessions,
invitations, commitments and saved date-specific overrides.
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

HORIZON_DAYS = 28
MAX_STORED_DAY = 36524  # bounded absolute indices: ~100 years from anchor


def today_ist() -> date:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def planning_window(anchor: date | str, today: date | None = None) -> dict:
    anchor = date.fromisoformat(anchor) if isinstance(anchor, str) else anchor
    if anchor.weekday() != 0:
        raise ValueError("Immutable date anchor must be a Monday")
    current = today if today is not None else today_ist()
    monday = current - timedelta(days=current.weekday())
    start = max(anchor, monday)
    offset = (start - anchor).days
    if offset + HORIZON_DAYS - 1 > MAX_STORED_DAY:
        raise ValueError("Planning window exceeds supported date range")
    return {
        "week_start": anchor.isoformat(),  # backwards-compatible immutable anchor
        "planning_week_start": start.isoformat(),
        "window_start_day": offset,
        "window_end_day": offset + HORIZON_DAYS,
        "window_end_exclusive": (start + timedelta(days=HORIZON_DAYS)).isoformat(),
        "timezone": "Asia/Kolkata",
    }
