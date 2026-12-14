from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import config

_override_now: datetime | None = None


def now_utc() -> datetime:
    """Return the current UTC datetime (or the test-injected override)."""
    if _override_now is not None:
        return _override_now
    return datetime.now(timezone.utc)


def set_clock(dt: datetime | None) -> None:
    """Override the current UTC time for deterministic testing."""
    global _override_now
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    _override_now = dt.astimezone(timezone.utc) if dt is not None else None


@contextmanager
def frozen_time(dt: datetime):
    """Context manager to temporarily freeze now_utc() to a fixed datetime."""
    prev = _override_now
    set_clock(dt)
    try:
        yield
    finally:
        set_clock(prev)


def to_iso(dt: datetime) -> str:
    """Serialize a datetime to a canonical UTC ISO-8601 string."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    """Parse an ISO-8601 string into a timezone-aware UTC datetime."""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_local(value: str | datetime, tz_name: str | None = None) -> datetime:
    """Convert a UTC datetime or ISO string to the configured local timezone."""
    dt = parse_iso(value) if isinstance(value, str) else value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    tz = ZoneInfo(tz_name or config.TIMEZONE)
    return dt.astimezone(tz)


def format_local(value: str | datetime, tz_name: str | None = None) -> str:
    """Format a UTC timestamp in local time, e.g. '14 Dec 2026, 02:30 PM'."""
    local_dt = to_local(value, tz_name)
    return local_dt.strftime("%d %b %Y, %I:%M %p")


def format_local_time(value: str | datetime, tz_name: str | None = None) -> str:
    """Format only the local time, e.g. '02:30 PM'."""
    local_dt = to_local(value, tz_name)
    return local_dt.strftime("%I:%M %p")


def format_local_date(value: str | datetime, tz_name: str | None = None) -> str:
    """Format only the local date, e.g. 'Mon, 14 Dec 2026'."""
    local_dt = to_local(value, tz_name)
    return local_dt.strftime("%a, %d %b %Y")


def format_relative(value: str | datetime) -> str:
    """Return a concise human-readable relative time string compared to now_utc()."""
    dt = parse_iso(value) if isinstance(value, str) else value
    delta = dt - now_utc()
    total_min = int(delta.total_seconds() // 60)
    if total_min >= 0:
        if total_min < 60:
            return f"Starts in {total_min}m"
        hours = total_min // 60
        mins = total_min % 60
        if hours < 24:
            return f"Starts in {hours}h {mins}m" if mins else f"Starts in {hours}h"
        days = hours // 24
        return f"In {days} day{'s' if days != 1 else ''}"
    past_min = abs(total_min)
    if past_min < 60:
        return f"Started {past_min}m ago"
    hours = past_min // 60
    if hours < 24:
        return f"Started {hours}h ago"
    days = hours // 24
    return f"{days}d ago"
