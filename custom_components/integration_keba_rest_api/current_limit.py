"""
Helpers for the station-wide current limit (ChargePointMaxProfile, stack 0).

An external load management via OCPP always takes priority: the integration
only writes the limit when no OCPP backend is configured and the profile is
not managed by one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from datetime import datetime

MIN_LIMIT_A = 6
DEFAULT_MAX_LIMIT_A = 32
OCPP_STOPPED = "STOPPED"
_DAYS = (
    "MONDAY",
    "TUESDAY",
    "WEDNESDAY",
    "THURSDAY",
    "FRIDAY",
    "SATURDAY",
    "SUNDAY",
)
_DAY_SECONDS = 24 * 3600


def _seconds(value: Any) -> int | None:
    """Parse HH:MM:SS (up to 24:00:00) into seconds since midnight."""
    if not isinstance(value, str):
        return None
    parts = value.split(":")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):  # noqa: PLR2004
        return None
    hours, minutes, seconds = (int(p) for p in parts)
    total = hours * 3600 + minutes * 60 + seconds
    if minutes > 59 or seconds > 59 or total > _DAY_SECONDS:  # noqa: PLR2004
        return None
    return total


def _items(profile: dict | None) -> list[dict]:
    """Return the profile items that are dicts."""
    items = profile.get("items") if isinstance(profile, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _current_a(item: dict) -> float | None:
    """Return maxCurrentOffered (mA) of an item in A."""
    value = item.get("maxCurrentOffered")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value * 0.001


def active_limit_a(profile: dict | None, now: datetime) -> float | None:
    """Return the limit in A of the item valid at `now`, or None."""
    day = _DAYS[now.weekday()]
    second = now.hour * 3600 + now.minute * 60 + now.second
    for item in _items(profile):
        days = item.get("daysOfWeek")
        start = _seconds(item.get("startTime"))
        stop = _seconds(item.get("stopTime"))
        if not isinstance(days, list) or day not in days:
            continue
        if start is None or stop is None or not start <= second < stop:
            continue
        current = _current_a(item)
        if current is not None:
            return current
    return None


def _is_single_all_day(profile: dict) -> bool:
    """Return True if the profile is exactly one item for all day, every day."""
    raw_items = profile.get("items")
    items = _items(profile)
    if not isinstance(raw_items, list) or len(raw_items) != 1 or len(items) != 1:
        return False
    item = items[0]
    days = item.get("daysOfWeek")
    return (
        _seconds(item.get("startTime")) == 0
        and _seconds(item.get("stopTime")) == _DAY_SECONDS
        and isinstance(days, list)
        and set(days) == set(_DAYS)
    )


def ocpp_block_reason(ocpp_status: str | None) -> str | None:
    """Return why an OCPP backend blocks local changes, or None if it does not."""
    if ocpp_status is None:
        return (
            "The OCPP status of the charging station is unknown, so this setting "
            "is left unchanged."
        )
    if ocpp_status != OCPP_STOPPED:
        return (
            f"An OCPP backend manages the charging station (status {ocpp_status}), "
            "so this setting is left to it."
        )
    return None


def write_block_reason(profile: dict | None, ocpp_status: str | None) -> str | None:
    """
    Return why the limit must not be written, or None if writing is allowed.

    Blocks when an OCPP backend is configured or its status is unknown, when
    the profile was created by an OCPP backend (ocppId), and when the profile
    has a time schedule that a single all-day limit would overwrite.
    """
    reason = ocpp_block_reason(ocpp_status)
    if reason is not None:
        return reason
    if profile is None:
        return None
    if profile.get("ocppId"):
        return "The current limit was set by the OCPP backend and is not changed."
    if not _is_single_all_day(profile):
        return (
            "The current limit has a time schedule. Change it in the KEBA app, "
            "so the schedule is not overwritten."
        )
    return None


def max_limit_a(wallboxes: dict) -> int:
    """Return the largest wallbox maxCurrent in whole A (default 32 A)."""
    limits = []
    for wallbox in wallboxes.values():
        value = wallbox.get("maxCurrent") if isinstance(wallbox, dict) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        limit = int(value // 1000)
        if limit >= MIN_LIMIT_A:
            limits.append(limit)
    return max(limits, default=DEFAULT_MAX_LIMIT_A)
