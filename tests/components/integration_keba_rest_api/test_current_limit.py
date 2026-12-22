"""Tests for the station current limit helpers."""

from datetime import UTC, datetime

import pytest

from custom_components.integration_keba_rest_api.current_limit import (
    active_limit_a,
    max_limit_a,
    ocpp_block_reason,
    write_block_reason,
)

ALL_DAYS = [
    "MONDAY",
    "TUESDAY",
    "WEDNESDAY",
    "THURSDAY",
    "FRIDAY",
    "SATURDAY",
    "SUNDAY",
]
ALL_DAY = {
    "startTime": "00:00:00",
    "stopTime": "24:00:00",
    "maxCurrentOffered": 16000,
    "daysOfWeek": ALL_DAYS,
}
SCHEDULE = {
    "name": "CPMP0",
    "items": [
        {
            "startTime": "08:00:00",
            "stopTime": "18:00:00",
            "maxCurrentOffered": 10000,
            "daysOfWeek": ["MONDAY", "TUESDAY"],
        },
        {
            "startTime": "18:00:00",
            "stopTime": "24:00:00",
            "maxCurrentOffered": 16500,
            "daysOfWeek": ["MONDAY"],
        },
    ],
}
# 2026-12-21 is a Monday, 2026-12-23 a Wednesday.
MONDAY_NOON = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("profile", "now", "expected"),
    [
        (None, MONDAY_NOON, None),
        ({"items": [ALL_DAY]}, MONDAY_NOON, 16.0),
        ({"items": [ALL_DAY]}, datetime(2026, 12, 21, 23, 59, 59, tzinfo=UTC), 16.0),
        (SCHEDULE, MONDAY_NOON, 10.0),
        (SCHEDULE, datetime(2026, 12, 21, 18, 0, 0, tzinfo=UTC), 16.5),
        (SCHEDULE, datetime(2026, 12, 21, 23, 59, 59, tzinfo=UTC), 16.5),
        (SCHEDULE, datetime(2026, 12, 21, 7, 59, 59, tzinfo=UTC), None),
        (SCHEDULE, datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC), None),
        ({"items": "x"}, MONDAY_NOON, None),
        ({}, MONDAY_NOON, None),
        ({"items": ["x", {**ALL_DAY, "startTime": "bad"}]}, MONDAY_NOON, None),
        ({"items": [{**ALL_DAY, "stopTime": "25:00:00"}]}, MONDAY_NOON, None),
        ({"items": [{**ALL_DAY, "maxCurrentOffered": "16000"}]}, MONDAY_NOON, None),
        ({"items": [{**ALL_DAY, "maxCurrentOffered": True}]}, MONDAY_NOON, None),
        ({"items": [{**ALL_DAY, "daysOfWeek": None}]}, MONDAY_NOON, None),
        ({"items": [{**ALL_DAY, "startTime": None}]}, MONDAY_NOON, None),
        ({"items": [{**ALL_DAY, "stopTime": "23:60:00"}]}, MONDAY_NOON, None),
    ],
)
def test_active_limit(profile, now, expected) -> None:
    """Test the limit of the item valid now, in A."""
    assert active_limit_a(profile, now) == expected


@pytest.mark.parametrize(
    ("profile", "ocpp_status", "match"),
    [
        (None, None, "OCPP status"),
        (None, "ONLINE", "OCPP backend"),
        (None, "OFFLINE", "OCPP backend"),
        (None, "PENDING", "OCPP backend"),
        ({"name": "CPMP0", "ocppId": "42", "items": [ALL_DAY]}, "STOPPED", "set by"),
        (SCHEDULE, "STOPPED", "time schedule"),
        (
            {"name": "CPMP0", "items": [{**ALL_DAY, "daysOfWeek": ["MONDAY"]}]},
            "STOPPED",
            "time schedule",
        ),
        (
            {"name": "CPMP0", "items": [{**ALL_DAY, "startTime": "01:00:00"}]},
            "STOPPED",
            "time schedule",
        ),
        ({"name": "CPMP0", "items": "x"}, "STOPPED", "time schedule"),
        ({"name": "CPMP0", "items": []}, "STOPPED", "time schedule"),
    ],
)
def test_write_block_reason(profile, ocpp_status, match) -> None:
    """Test writes are blocked for OCPP, unknown status and schedules."""
    reason = write_block_reason(profile, ocpp_status)
    assert reason is not None
    assert match in reason


@pytest.mark.parametrize(
    "profile",
    [
        None,
        {"name": "CPMP0", "items": [ALL_DAY]},
        {"name": "CPMP0", "ocppId": None, "items": [ALL_DAY]},
        {
            "name": "CPMP0",
            "items": [{**ALL_DAY, "daysOfWeek": list(reversed(ALL_DAYS))}],
        },
    ],
)
def test_write_allowed(profile) -> None:
    """Test writes are allowed without OCPP for none or one all-day item."""
    assert write_block_reason(profile, "STOPPED") is None


@pytest.mark.parametrize(
    ("wallboxes", "expected"),
    [
        ({}, 32),
        ({"1": {"maxCurrent": 16000}}, 16),
        ({"1": {"maxCurrent": 16000}, "2": {"maxCurrent": 32000}}, 32),
        ({"1": {"maxCurrent": 20500}}, 20),
        ({"1": {"maxCurrent": None}, "2": "x"}, 32),
        ({"1": {"maxCurrent": 3000}}, 32),
        ({"1": {"maxCurrent": True}}, 32),
    ],
)
def test_max_limit(wallboxes, expected) -> None:
    """Test the number maximum follows the largest wallbox maxCurrent (mA)."""
    assert max_limit_a(wallboxes) == expected


@pytest.mark.parametrize(
    ("ocpp_status", "match"),
    [
        (None, "OCPP status"),
        ("ONLINE", "OCPP backend"),
        ("OFFLINE", "OCPP backend"),
        ("PENDING", "OCPP backend"),
        ("STOPPED", None),
    ],
)
def test_ocpp_block_reason(ocpp_status, match) -> None:
    """Test OCPP blocks local changes unless the OCPP client is stopped."""
    reason = ocpp_block_reason(ocpp_status)
    if match is None:
        assert reason is None
    else:
        assert match in reason
