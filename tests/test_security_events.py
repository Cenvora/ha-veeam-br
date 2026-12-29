"""Security events: four-eyes approval requests and Veeam Software Appliance events (1.3-rev3).

Runs the integration against the fake server in test_behaviour.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("pytest_homeassistant")

from homeassistant.const import STATE_OFF, STATE_ON  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from pytest_homeassistant.common import async_capture_events  # noqa: E402

from custom_components.veeam_br.const import DOMAIN  # noqa: E402
from custom_components.veeam_br.security_events import (  # noqa: E402
    EVENT_APPLIANCE,
    EVENT_APPROVAL_REQUESTED,
    REQUESTS_LISTED,
    ApplianceEventTracker,
    summarize_approvals,
)

from .test_behaviour import (  # noqa: E402
    auto_enable_custom_integrations,  # noqa: F401 - the fixture
    error,
    make_entry,
    paged,
    refresh,
    setup,
    state,
)

APPROVALS = ("security", "get_all_approval_events")
APPLIANCE = ("security", "get_all_software_appliance_events")
NOW = datetime.now(timezone.utc)


def approval(event_id: str, name: str, hours_until_expiry: float = 1.0, **extra):
    return SimpleNamespace(
        id=event_id,
        name=name,
        description=f"{name} description",
        state="Pending",
        created_by="VBR01\\veeam",
        creation_time=NOW - timedelta(hours=1),
        expiration_time=NOW + timedelta(hours=hours_until_expiry),
        **extra,
    )


def appliance_event(event_id: str, severity: str = "Warning", hours_ago: float = 1.0, **extra):
    return SimpleNamespace(
        id=event_id,
        name=f"appliance-{event_id}",
        description=f"{event_id} description",
        severity=severity,
        created_by="VBR01\\security",
        creation_time=NOW - timedelta(hours=hours_ago),
        received_time=NOW - timedelta(hours=hours_ago) + timedelta(minutes=5),
        **extra,
    )


def entity(hass: HomeAssistant, entry, domain: str, suffix: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{suffix}")


def calls(server, key) -> list[dict]:
    return [
        kwargs for namespace, operation, kwargs in server.calls if (namespace, operation) == key
    ]


async def test_pending_approvals_and_appliance_events_are_reported(
    hass: HomeAssistant,
    server,
) -> None:
    server.responses[APPROVALS] = paged(
        [
            approval("a-1", "Approve backup", hours_until_expiry=2),
            approval("a-2", "Approve restore", hours_until_expiry=0.5),
        ]
    )
    server.responses[APPLIANCE] = paged(
        [
            appliance_event("e-2", "Error", hours_ago=1),
            appliance_event("e-1", "Warning", hours_ago=3),
            appliance_event("e-0", "Info", hours_ago=5),
        ]
    )
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)

    pending = hass.states.get(entity(hass, entry, "sensor", "security_pending_approvals"))
    assert pending.state == "2"
    assert [r["id"] for r in pending.attributes["requests"]] == ["a-2", "a-1"]
    assert (
        pending.attributes["requests"][0]["expiration_time"]
        == (NOW + timedelta(hours=0.5)).isoformat()
    )
    # Who asked and why stay on the veeam_br_approval_requested event
    assert pending.attributes["requests"][0]["name"] == "Approve restore"
    for request in pending.attributes["requests"]:
        assert "created_by" not in request
        assert "description" not in request

    binary = hass.states.get(entity(hass, entry, "binary_sensor", "security_approval_pending"))
    assert binary.state == STATE_ON
    assert binary.attributes["requests"] == ["Approve restore", "Approve backup"]

    last = hass.states.get(entity(hass, entry, "sensor", "security_last_appliance_event"))
    assert last.state == (NOW - timedelta(hours=1)).isoformat(timespec="seconds")
    assert last.attributes["event_id"] == "e-2"
    assert last.attributes["severity"] == "Error"
    # Who and what stay off the entity: sign-in attempts would be readable by every user
    for key in ("name", "description", "created_by"):
        assert key not in last.attributes

    recent = hass.states.get(entity(hass, entry, "sensor", "security_appliance_events_24h"))
    assert recent.state == "3"
    assert recent.attributes["by_severity"] == {"Error": 1, "Warning": 1, "Info": 1}

    device = er.async_get(hass).async_get(last.entity_id).device_id
    for entity_id in (pending.entity_id, binary.entity_id, recent.entity_id):
        assert er.async_get(hass).async_get(entity_id).device_id == device


async def test_no_approvals_means_zero_and_off(hass: HomeAssistant, server) -> None:
    server.responses[APPROVALS] = paged([])
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)

    assert state(hass, entity(hass, entry, "sensor", "security_pending_approvals")) == "0"
    binary = entity(hass, entry, "binary_sensor", "security_approval_pending")
    assert state(hass, binary) == STATE_OFF


async def test_older_revisions_have_no_security_events(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)

    assert calls(server, APPROVALS) == []
    assert calls(server, APPLIANCE) == []
    assert entity(hass, entry, "sensor", "security_pending_approvals") is None
    assert entity(hass, entry, "binary_sensor", "security_approval_pending") is None
    assert entity(hass, entry, "sensor", "security_last_appliance_event") is None
    assert entity(hass, entry, "sensor", "security_appliance_events_24h") is None


async def test_a_refused_approval_endpoint_creates_nothing_and_is_not_retried(
    hass: HomeAssistant,
    server,
    caplog,
) -> None:
    server.responses[APPROVALS] = error(403, "Security Administrator only")
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)

    assert entity(hass, entry, "sensor", "security_pending_approvals") is None
    assert entity(hass, entry, "binary_sensor", "security_approval_pending") is None
    assert entity(hass, entry, "sensor", "security_last_appliance_event") is None
    assert entity(hass, entry, "sensor", "security_appliance_events_24h") is None
    assert any(record.levelname == "WARNING" for record in caplog.records)

    approval_calls = len(calls(server, APPROVALS))
    appliance_calls = len(calls(server, APPLIANCE))
    await refresh(hass, entry)

    assert len(calls(server, APPROVALS)) == approval_calls
    assert len(calls(server, APPLIANCE)) == appliance_calls


async def test_new_items_fire_on_the_bus_once(hass: HomeAssistant, server) -> None:
    approval_fired = async_capture_events(hass, EVENT_APPROVAL_REQUESTED)
    appliance_fired = async_capture_events(hass, EVENT_APPLIANCE)
    server.responses[APPROVALS] = paged([approval("a-1", "Approve backup")])
    server.responses[APPLIANCE] = paged([appliance_event("e-1")])
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)
    assert approval_fired == [], "the backlog at startup is not announced"
    assert appliance_fired == []

    server.responses[APPROVALS] = paged(
        [approval("a-2", "Approve restore"), approval("a-1", "Approve backup")]
    )
    server.responses[APPLIANCE] = paged([appliance_event("e-2"), appliance_event("e-1")])
    await refresh(hass, entry)
    await refresh(hass, entry)

    assert [e.data["id"] for e in approval_fired] == ["a-2"]
    assert [e.data["id"] for e in appliance_fired] == ["e-2"]


async def test_the_appliance_request_asks_for_the_last_day_newest_first(
    hass: HomeAssistant,
    server,
) -> None:
    server.responses[APPLIANCE] = paged([appliance_event("e-1")])
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)

    (request,) = calls(server, APPLIANCE)
    assert request["order_asc"] is False
    assert request["created_after_filter"] is not None


def test_summarize_approvals_sorts_by_expiration_and_caps_the_list() -> None:
    pending = [
        {"id": "late", "expiration_time": NOW + timedelta(hours=5)},
        {"id": "none", "expiration_time": None},
        {"id": "soon", "expiration_time": NOW + timedelta(hours=1)},
    ]
    summary = summarize_approvals(pending)

    assert summary["pending"] == 3
    assert [r["id"] for r in summary["requests"]] == ["soon", "late", "none"]
    assert summary["requests"][0]["expiration_time"] == (NOW + timedelta(hours=1)).isoformat()

    many = [
        {"id": f"r-{index}", "expiration_time": NOW + timedelta(hours=index)}
        for index in range(REQUESTS_LISTED + 10)
    ]
    summary = summarize_approvals(many)
    assert summary["pending"] == REQUESTS_LISTED + 10
    assert len(summary["requests"]) == REQUESTS_LISTED
    assert summary["requests"][0]["id"] == "r-0"


def test_appliance_event_tracker_keeps_the_latest_event() -> None:
    tracker = ApplianceEventTracker()
    first = {"id": "e-1", "creation_time": NOW}
    second = {"id": "e-2", "creation_time": NOW + timedelta(hours=1)}

    assert tracker.update([second, first]) == []
    assert tracker.last_event == second

    assert tracker.update([]) == []
    assert tracker.last_event == second, "a quiet poll keeps the latest event"

    third = {"id": "e-3", "creation_time": NOW + timedelta(hours=2)}
    assert tracker.update([third]) == [third]
    assert tracker.last_event == third


async def test_last_appliance_event_is_seeded_from_an_older_event(
    hass: HomeAssistant,
    server,
) -> None:
    """With nothing in the last day, the newest older event fills Last Appliance Event once."""

    def answer(kwargs):
        recent = kwargs.get("created_after_filter")
        return paged([] if recent else [appliance_event("old", "Info", 72)])(kwargs)

    server.responses[APPLIANCE] = answer
    fired = async_capture_events(hass, EVENT_APPLIANCE)
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)

    last_id = entity(hass, entry, "sensor", "security_last_appliance_event")
    expected = (NOW - timedelta(hours=72)).isoformat(timespec="seconds")
    assert state(hass, last_id) == expected
    assert hass.states.get(last_id).attributes["event_id"] == "old"
    assert state(hass, entity(hass, entry, "sensor", "security_appliance_events_24h")) == "0"

    await refresh(hass, entry)

    (seed,) = [kw for kw in calls(server, APPLIANCE) if not kw.get("created_after_filter")]
    assert seed["limit"] == 1
    assert seed["order_asc"] is False
    assert fired == [], "an old event is not new"
    assert state(hass, last_id) == expected


async def test_no_appliance_events_at_all_is_looked_up_once(
    hass: HomeAssistant,
    server,
) -> None:
    """A server with no events is not asked for the newest one on every poll."""
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)
    assert state(hass, entity(hass, entry, "sensor", "security_last_appliance_event")) == "unknown"

    await refresh(hass, entry)
    await refresh(hass, entry)

    unfiltered = [kw for kw in calls(server, APPLIANCE) if not kw.get("created_after_filter")]
    assert len(unfiltered) == 1


async def test_a_windows_server_without_appliance_events_gets_no_sensors(
    hass: HomeAssistant,
    server,
) -> None:
    """A Windows server with no appliance events of any age gets no appliance sensors."""
    server.responses[("service", "get_server_info")].platform = "Windows"
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)

    assert entity(hass, entry, "sensor", "security_last_appliance_event") is None
    assert entity(hass, entry, "sensor", "security_appliance_events_24h") is None
    assert entity(hass, entry, "sensor", "security_pending_approvals") is not None

    # An Infrastructure or Hardened Appliance it manages raises one: the sensors appear
    server.responses[APPLIANCE] = paged([appliance_event("e-1", hours_ago=0.5)])
    await refresh(hass, entry)

    last_id = entity(hass, entry, "sensor", "security_last_appliance_event")
    assert hass.states.get(last_id).attributes["event_id"] == "e-1"
    assert state(hass, entity(hass, entry, "sensor", "security_appliance_events_24h")) == "1"


async def test_a_windows_server_with_older_appliance_events_keeps_the_sensors(
    hass: HomeAssistant,
    server,
) -> None:
    """A Windows server managing appliances shows their events, even a quiet day after."""
    server.responses[("service", "get_server_info")].platform = "Windows"

    def answer(kwargs):
        recent = kwargs.get("created_after_filter")
        return paged([] if recent else [appliance_event("old", "Info", 72)])(kwargs)

    server.responses[APPLIANCE] = answer
    entry = make_entry(api_version="1.3-rev3")
    await setup(hass, entry)

    last_id = entity(hass, entry, "sensor", "security_last_appliance_event")
    assert hass.states.get(last_id).attributes["event_id"] == "old"
    assert state(hass, entity(hass, entry, "sensor", "security_appliance_events_24h")) == "0"


async def test_a_windows_server_loses_the_appliance_sensors_of_0_9_0(
    hass: HomeAssistant,
    server,
) -> None:
    """Sensors an earlier version created on a Windows server are removed."""
    entry = make_entry(api_version="1.3-rev3")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for suffix in ("security_last_appliance_event", "security_appliance_events_24h"):
        unique_id = f"{entry.entry_id}_{suffix}"
        registry.async_get_or_create("sensor", DOMAIN, unique_id, config_entry=entry)
    server.responses[("service", "get_server_info")].platform = "Windows"

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entity(hass, entry, "sensor", "security_last_appliance_event") is None
    assert entity(hass, entry, "sensor", "security_appliance_events_24h") is None


def _get_datetime_value():
    """The coordinator's nested get_datetime_value helper, lifted out of __init__.py."""
    import ast
    from datetime import datetime, timezone
    from pathlib import Path

    source = (
        Path(__file__).parent.parent / "custom_components" / "veeam_br" / "__init__.py"
    ).read_text(encoding="utf-8")
    node = next(
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef) and n.name == "get_datetime_value"
    )
    unset = object()
    namespace = {"datetime": datetime, "timezone": timezone, "UNSET": unset}
    exec(compile(ast.Module([node], []), "<helper>", "exec"), namespace)
    return namespace["get_datetime_value"], unset


def test_naive_event_times_are_stamped_utc():
    """Appliance events carry no zone; HA's timestamp sensors refuse naive datetimes."""
    from datetime import datetime, timedelta, timezone

    get_datetime_value, unset = _get_datetime_value()
    naive = datetime(2026, 11, 17, 17, 56, 53)
    assert get_datetime_value(naive) == naive.replace(tzinfo=timezone.utc)

    aware = datetime(2026, 11, 17, 17, 56, 53, tzinfo=timezone(timedelta(hours=-6)))
    assert get_datetime_value(aware) is aware
    assert get_datetime_value(None) is None
    assert get_datetime_value(unset) is None
