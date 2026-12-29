"""Four-eyes approval requests and Veeam Software Appliance events (API 1.3-rev3, VBR 13.2).

Approval requests (``/security/approvalEvents``) are operations that four-eyes authorization
holds until a second administrator approves or rejects them. Each poll asks for the ones still
Pending: those are what someone has to act on. A request first seen after startup is fired on
the Home Assistant bus.

Appliance events (``/security/softwareApplianceEvents``) are what Veeam Software, Infrastructure
and Hardened Appliances report: sign-in attempts and account locks, changes by the security
officer, storage alerts. Each poll asks for the last day's, newest first, like malware events.

Both endpoints are open to the Backup Administrator and Security Administrator roles only.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .tracking import NewItemTracker, with_iso_times

# Fired on the Home Assistant bus for every pending approval request first seen after startup
EVENT_APPROVAL_REQUESTED = "veeam_br_approval_requested"
# Fired on the Home Assistant bus for every appliance event first seen after startup
EVENT_APPLIANCE = "veeam_br_appliance_event"

# How far back each poll looks for appliance events; also the window of the 24-hour count
APPLIANCE_RECENT_HOURS = 24

# How many pending requests Pending Approvals lists in its attributes. The count is exact.
REQUESTS_LISTED = 25
# What Pending Approvals shows of each request. Who asked and why stay on the
# veeam_br_approval_requested event: entity attributes are readable by every Home Assistant user
# and kept by the recorder.
REQUEST_ATTRIBUTE_FIELDS = ("id", "name", "state", "creation_time", "expiration_time")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def parse_approval_event(
    event: Any,
    get_enum_value: Callable[..., Any],
    get_uuid_value: Callable[[Any], str | None],
    get_datetime_value: Callable[[Any], Any],
) -> dict[str, Any] | None:
    event_id = get_uuid_value(getattr(event, "id", None))
    if not event_id:
        return None
    return {
        "id": event_id,
        "name": _text(getattr(event, "name", None)),
        "description": _text(getattr(event, "description", None)),
        "state": get_enum_value(getattr(event, "state", None), None),
        "created_by": _text(getattr(event, "created_by", None)),
        "creation_time": get_datetime_value(getattr(event, "creation_time", None)),
        "expiration_time": get_datetime_value(getattr(event, "expiration_time", None)),
    }


def parse_appliance_event(
    event: Any,
    get_enum_value: Callable[..., Any],
    get_uuid_value: Callable[[Any], str | None],
    get_datetime_value: Callable[[Any], Any],
) -> dict[str, Any] | None:
    event_id = get_uuid_value(getattr(event, "id", None))
    if not event_id:
        return None
    return {
        "id": event_id,
        # Includes the appliance's host name
        "name": _text(getattr(event, "name", None)),
        "description": _text(getattr(event, "description", None)),
        "severity": get_enum_value(getattr(event, "severity", None), None),
        # Empty for events the appliance raised itself
        "created_by": _text(getattr(event, "created_by", None)),
        "creation_time": get_datetime_value(getattr(event, "creation_time", None)),
        "received_time": get_datetime_value(getattr(event, "received_time", None)),
    }


def summarize_approvals(pending: list[dict[str, Any]]) -> dict[str, Any]:
    """The pending count, and the requests closest to expiring first, for the entity attributes."""

    def expires(request: dict[str, Any]) -> float:
        value = request.get("expiration_time")
        return value.timestamp() if value is not None else float("inf")

    ordered = sorted(pending, key=expires)
    return {
        "pending": len(pending),
        "requests": [
            with_iso_times({field: request.get(field) for field in REQUEST_ATTRIBUTE_FIELDS})
            for request in ordered[:REQUESTS_LISTED]
        ],
    }


def summarize_appliance_events(
    recent: list[dict[str, Any]], last_event: dict[str, Any] | None
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for event in recent:
        severity = event.get("severity") or "Unknown"
        counts[severity] = counts.get(severity, 0) + 1
    return {
        "last_event": last_event,
        "recent_count": len(recent),
        "recent_by_severity": counts,
    }


class ApplianceEventTracker(NewItemTracker):
    """New appliance events across polls, and the latest one seen.

    The latest event outlives the 24-hour window, so Last Appliance Event keeps its value
    through a quiet day instead of going unknown. After a restart nothing has been seen yet,
    so the coordinator looks up the newest event of any age once and passes it to seed().
    """

    def __init__(self) -> None:
        super().__init__()
        self.last_event: dict[str, Any] | None = None
        self.seeded = False

    def seed(self, event: dict[str, Any] | None) -> None:
        """Take the newest event of any age, looked up once; a poll's events win over it."""
        self.seeded = True
        if self.last_event is None:
            self.last_event = event

    def update(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Take one poll's events, newest first; return those not seen before."""
        if items:
            self.last_event = items[0]
        return super().update(items)
