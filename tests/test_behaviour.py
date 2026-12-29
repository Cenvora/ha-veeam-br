"""Behavioural tests: the integration running in Home Assistant against a fake VeeamClient.

Most of the older tests read the source; these run it. The fake stands in for veeam-br's
VeeamClient only — the coordinator, the platforms, the pruning and the config entry
lifecycle are the real ones — and answers each operation from a table the test controls.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant")

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState  # noqa: E402
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant.common import MockConfigEntry  # noqa: E402
from veeam_br import AuthError, SessionError, TransportError  # noqa: E402

from custom_components.veeam_br.api_version import ServerUnreachableError  # noqa: E402
from custom_components.veeam_br.auth_grace import AUTH_GRACE  # noqa: E402
from custom_components.veeam_br.const import DOMAIN  # noqa: E402

HOST = "vbr01.example.com"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components/veeam_br."""
    yield


# ---------------------------------------------------------------------------
# The fake server
# ---------------------------------------------------------------------------


def error(status: int, message: str = "refused", code: str = "AccessDenied"):
    """An Error model, as the generated operations return for a documented failure."""
    return SimpleNamespace(
        error_code=code, message=message, additional_properties={"status": status}
    )


def paged(items: list, cap: int | None = None):
    """A collection endpoint honouring skip/limit and reporting pagination.total.

    `cap` is a server answering with fewer than asked for, whatever the limit.
    """

    def answer(kwargs):
        skip = kwargs.get("skip") or 0
        limit = kwargs.get("limit") or 200
        if cap is not None:
            limit = min(limit, cap)
        return SimpleNamespace(
            data=items[skip : skip + limit], pagination=SimpleNamespace(total=len(items))
        )

    return answer


def job(job_id="job-1", name="Nightly VMs"):
    return SimpleNamespace(
        id=job_id,
        name=name,
        type_="Backup",
        status="Stopped",
        last_result="Success",
        last_run=None,
        next_run=None,
    )


def repository(repo_id, name, type_="LinuxLocal", extras=None):
    return SimpleNamespace(
        id=repo_id,
        name=name,
        description="",
        type_=type_,
        unique_id=None,
        additional_properties=extras or {},
    )


def repository_state(repo_id, capacity=200.0, free=180.0, used=20.0):
    return SimpleNamespace(
        id=repo_id,
        capacity_gb=capacity,
        free_gb=free,
        used_space_gb=used,
        is_online=True,
        is_out_of_date=False,
    )


class FakeServer:
    """Answers every operation from `responses`, keyed by (namespace, operation)."""

    def __init__(self) -> None:
        self.connect_error: BaseException | None = None
        self.calls: list[tuple[str, str, dict]] = []
        self.responses: dict[tuple[str, str], Any] = {
            ("jobs", "get_all_jobs_states"): paged([job()]),
            (
                "service",
                "get_server_info",
            ): SimpleNamespace(
                vbr_id="vbr-id",
                name="vbr01",
                build_version="13.0.1",
                patches=[],
                database_vendor="PostgreSql",
                sql_server_edition="",
                sql_server_version="",
                database_schema_version="",
                database_content_version="",
                platform="Linux",
            ),
            ("license_", "get_installed_license"): SimpleNamespace(
                status="Valid",
                edition="EnterprisePlus",
                type_="Perpetual",
                licensed_to="Example",
                support_id="",
                auto_update_enabled=True,
                cloud_connect="Disabled",
                free_agent_instance_consumption_enabled=False,
            ),
            ("repositories", "get_all_repositories"): paged(
                [
                    repository("repo-1", "Default Backup Repository"),
                    repository("repo-2", "Temp Local Repository", type_="WinLocal"),
                ]
            ),
            ("repositories", "get_all_repositories_states"): paged(
                [repository_state("repo-1"), repository_state("repo-2")]
            ),
            ("repositories", "get_all_scale_out_repositories"): paged([]),
            ("proxies", "get_all_proxies_states"): paged([]),
            # 1.2-rev1 has no proxy states endpoint
            ("proxies", "get_all_proxies"): paged([]),
            ("wan_accelerators", "get_all_wan_accelerators"): paged([]),
            ("high_availability_ha_cluster", "get_high_availability_cluster"): error(
                400, "HA cluster is not configured", "NotFound"
            ),
            ("malware_detection", "view_suspicious_activity_events"): paged([]),
            ("malware_detection", "get_malware_detection_objects"): paged([]),
            ("backups", "get_move_copy_sessions"): [],
            ("agents", "get_agents_recovery_appliances"): paged([]),
            ("security", "get_best_practices_compliance_result"): SimpleNamespace(items=[]),
            # Never run: the server answers 404
            ("security", "get_security_analyzer_session"): error(404, "No session", "NotFound"),
            # 1.3-rev3 (VBR 13.2) only
            ("security", "get_all_approval_events"): paged([]),
            ("security", "get_all_software_appliance_events"): paged([]),
        }

    def handle(self, namespace: str, operation: str, kwargs: dict) -> Any:
        self.calls.append((namespace, operation, kwargs))
        answer = self.responses.get((namespace, operation))
        if callable(answer):
            answer = answer(kwargs)
        if isinstance(answer, BaseException):
            raise answer
        return answer


class FakeApi:
    def __init__(self, server: FakeServer, namespace: str) -> None:
        self._server = server
        self._namespace = namespace

    def __getattr__(self, operation: str):
        async def call(client=None, **kwargs):
            return self._server.handle(self._namespace, operation, kwargs)

        return call


class FakeClient:
    """Stands in for custom_components.veeam_br.sdk.SdkClient."""

    server: FakeServer
    instances: list[FakeClient] = []

    def __init__(
        self,
        *,
        base_url,
        username,
        password,
        api_version,
        verify_tls,
        timeout,
        follow_redirects=False,
        unlimited_response=False,
    ):
        self.follow_redirects = follow_redirects
        self.unlimited_response = unlimited_response
        self.host = base_url
        self.api_version = api_version
        self.verify_ssl = verify_tls
        self.timeout = timeout
        self.closed = False
        FakeClient.instances.append(self)

    async def connect(self) -> None:
        if self.server.connect_error is not None:
            raise self.server.connect_error

    async def close(self) -> None:
        self.closed = True

    def api(self, namespace: str) -> FakeApi:
        return FakeApi(self.server, namespace)

    async def call(self, fn, **kwargs):
        return await fn(**kwargs)


@pytest.fixture
def server():
    """A fresh fake server, wired in as the client every entry gets."""
    fake = FakeServer()
    FakeClient.server = fake
    FakeClient.instances = []
    with patch("custom_components.veeam_br.SdkClient", FakeClient):
        yield fake


def make_entry(**data) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Veeam B&R ({HOST})",
        unique_id=f"{HOST}:{data.get('port', 443)}",
        data={
            "host": HOST,
            "port": 443,
            "username": "admin",
            "password": "secret",
            "verify_ssl": False,
            # Pinned, so setup does not probe the network for the version
            "api_version": "1.3-rev2",
            **data,
        },
    )


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data["coordinator"].async_refresh()
    await hass.async_block_till_done()


PAST_GRACE = AUTH_GRACE + timedelta(minutes=1)


def reauth_started(hass: HomeAssistant) -> bool:
    flows = hass.config_entries.flow.async_progress()
    return any(flow["context"]["source"] == SOURCE_REAUTH for flow in flows)


def state(hass: HomeAssistant, entity_id: str) -> str | None:
    current = hass.states.get(entity_id)
    return current.state if current else None


REPO_ONLINE = "binary_sensor.vbr_default_backup_repository_online"
REPO_CAPACITY = "sensor.vbr_default_backup_repository_capacity"
REPO_TYPE = "sensor.vbr_default_backup_repository_type"
REPO_RESCAN = "button.vbr_default_backup_repository_rescan"
TEMP_CAPACITY = "sensor.vbr_temp_local_repository_capacity"
TEMP_TYPE = "sensor.vbr_temp_local_repository_type"
TEMP_IMMUTABLE = "binary_sensor.vbr_temp_local_repository_immutable"
JOB_START = "button.vbr_job_nightly_vms_start"
CONNECTED = "binary_sensor.vbr_server_vbr01_connected"
HEALTH_OK = "binary_sensor.vbr_server_vbr01_health_ok"


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------


async def test_setup_creates_prefixed_entities(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert state(hass, REPO_ONLINE) == STATE_ON
    assert state(hass, REPO_CAPACITY) == "200.0"
    assert state(hass, CONNECTED) == STATE_ON
    assert state(hass, HEALTH_OK) == STATE_ON
    assert hass.states.get("sensor.vbr_license_vbr01_status") is not None

    devices = {
        device.name
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    }
    assert "VBR Default Backup Repository" in devices
    assert "VBR Job Nightly VMs" in devices
    assert "VBR Server vbr01" in devices
    assert "VBR License vbr01" in devices


async def test_client_gets_a_timeout_and_the_tls_setting(hass: HomeAssistant, server) -> None:
    """A hung server must not stall the integration; verify_ssl reaches the SDK as a bool."""
    await setup(hass, make_entry())

    client = FakeClient.instances[-1]
    assert client.timeout == 30.0
    assert client.verify_ssl is False


async def test_the_sdk_guards_are_on_by_default(hass: HomeAssistant, server) -> None:
    await setup(hass, make_entry())

    client = FakeClient.instances[-1]
    assert client.follow_redirects is False
    assert client.unlimited_response is False


async def test_the_sdk_guards_can_be_turned_off(hass: HomeAssistant, server) -> None:
    await setup(hass, make_entry(follow_redirects=True, unlimited_response_size=True))

    client = FakeClient.instances[-1]
    assert client.follow_redirects is True
    assert client.unlimited_response is True


async def test_guard_options_override_entry_data(hass: HomeAssistant, server) -> None:
    entry = make_entry(follow_redirects=True)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={"follow_redirects": False})
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert FakeClient.instances[-1].follow_redirects is False


async def test_a_first_refused_login_is_retried(hass: HomeAssistant, server) -> None:
    """A restarting server refuses good credentials for a while, so don't ask yet."""
    server.connect_error = AuthError("Veeam login failed", 401)
    entry = make_entry()
    await setup(hass, entry)

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not reauth_started(hass)
    assert FakeClient.instances[-1].closed


async def test_refused_login_asks_for_new_credentials_after_the_grace(
    hass: HomeAssistant, server, freezer
) -> None:
    server.connect_error = AuthError("Veeam login failed", 401)
    entry = make_entry()
    await setup(hass, entry)

    freezer.tick(PAST_GRACE)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert reauth_started(hass)
    assert FakeClient.instances[-1].closed


async def test_a_login_ends_the_grace(hass: HomeAssistant, server, freezer) -> None:
    """Refusals either side of a good login are separate restarts, each with a grace."""
    server.connect_error = AuthError("Veeam login failed", 401)
    entry = make_entry()
    await setup(hass, entry)

    server.connect_error = None
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    freezer.tick(PAST_GRACE)
    server.connect_error = AuthError("Veeam login failed", 401)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not reauth_started(hass)


@pytest.mark.parametrize(
    "failure",
    [TransportError("All connection attempts failed"), TimeoutError(), OSError("no route")],
)
async def test_unreachable_server_is_retried(hass: HomeAssistant, server, failure) -> None:
    server.connect_error = failure
    entry = make_entry()
    await setup(hass, entry)

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert FakeClient.instances[-1].closed


async def test_undetectable_version_on_a_down_server_is_retried(
    hass: HomeAssistant, server
) -> None:
    """Falling back to a default while the server is down would pin the wrong revision."""
    entry = make_entry(api_version="auto")
    with patch(
        "custom_components.veeam_br.async_resolve_api_version",
        side_effect=ServerUnreachableError("nothing answered"),
    ):
        await setup(hass, entry)

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not FakeClient.instances, "no client should be created before the version is known"


async def test_unknown_pinned_version_is_a_clear_setup_error(hass: HomeAssistant, server) -> None:
    entry = make_entry(api_version="9.9-rev9")
    await setup(hass, entry)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.reason and "9.9-rev9" in entry.reason


async def test_unload_closes_the_client(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)
    client = FakeClient.instances[-1]

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert client.closed


# ---------------------------------------------------------------------------
# Polling
# ---------------------------------------------------------------------------


async def test_a_failed_endpoint_keeps_its_entities(hass: HomeAssistant, server) -> None:
    """The reported bug: one failed fetch deleted every repository entity."""
    entry = make_entry()
    await setup(hass, entry)
    registry = er.async_get(hass)
    assert registry.async_get(REPO_ONLINE)

    server.responses[("repositories", "get_all_repositories")] = TransportError("timed out")
    await refresh(hass, entry)

    assert registry.async_get(REPO_ONLINE), "a failed fetch must not delete entities"
    assert registry.async_get(REPO_RESCAN)
    assert state(hass, REPO_ONLINE) == STATE_UNAVAILABLE
    assert state(hass, HEALTH_OK) == STATE_OFF, "health reflects the failed endpoint"
    assert state(hass, CONNECTED) == STATE_ON, "the server itself still answered"

    server.responses[("repositories", "get_all_repositories")] = paged(
        [repository("repo-1", "Default Backup Repository")]
    )
    await refresh(hass, entry)
    assert state(hass, REPO_ONLINE) == STATE_ON
    assert state(hass, HEALTH_OK) == STATE_ON


async def test_an_error_model_is_a_failure_not_an_empty_list(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)

    server.responses[("repositories", "get_all_repositories")] = error(500, "internal error")
    await refresh(hass, entry)

    assert er.async_get(hass).async_get(REPO_ONLINE)
    assert entry.runtime_data["coordinator"].data["fetch_ok"]["repositories"] is False


async def test_an_empty_collection_prunes_nothing(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)

    server.responses[("repositories", "get_all_repositories")] = paged([])
    await refresh(hass, entry)

    assert er.async_get(hass).async_get(REPO_ONLINE), "empty looks exactly like an outage"


async def test_a_deleted_repository_is_pruned_and_can_come_back(
    hass: HomeAssistant, server
) -> None:
    entry = make_entry()
    await setup(hass, entry)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)

    server.responses[("repositories", "get_all_repositories")] = paged(
        [repository("repo-2", "Temp Local Repository", type_="WinLocal")]
    )
    await refresh(hass, entry)

    assert registry.async_get(REPO_ONLINE) is None
    assert registry.async_get(REPO_RESCAN) is None
    assert not [
        device
        for device in dr.async_entries_for_config_entry(devices, entry.entry_id)
        if (DOMAIN, "repository_repo-1") in device.identifiers
    ]
    assert registry.async_get(TEMP_TYPE), "the other repository is untouched"

    server.responses[("repositories", "get_all_repositories")] = paged(
        [
            repository("repo-1", "Default Backup Repository"),
            repository("repo-2", "Temp Local Repository", type_="WinLocal"),
        ]
    )
    await refresh(hass, entry)

    # Every platform re-adds it, the binary sensors included
    assert state(hass, REPO_ONLINE) == STATE_ON
    assert state(hass, REPO_CAPACITY) == "200.0"
    assert hass.states.get(REPO_RESCAN) is not None


async def test_a_repository_without_state_is_unavailable_not_unknown(
    hass: HomeAssistant, server, caplog
) -> None:
    """Temp Local Repository: listed, but missing from the states response."""
    server.responses[("repositories", "get_all_repositories_states")] = paged(
        [repository_state("repo-1")]
    )
    entry = make_entry()
    await setup(hass, entry)

    assert state(hass, TEMP_CAPACITY) == STATE_UNAVAILABLE
    assert state(hass, TEMP_TYPE) == "Windows (local)", "configuration fields still show"
    assert state(hass, TEMP_IMMUTABLE) == STATE_OFF, "Windows repositories cannot be immutable"
    assert "Temp Local Repository" in caplog.text and "not in the repository states" in caplog.text

    caplog.clear()
    await refresh(hass, entry)
    assert "not in the repository states" not in caplog.text, "reported once, not every poll"


async def test_collections_are_paged_to_the_end(hass: HomeAssistant, server) -> None:
    jobs = [job(f"job-{index}", f"Job {index}") for index in range(450)]
    # Asked for 10,000 at a time, the server answers 200: still paged to the total
    server.responses[("jobs", "get_all_jobs_states")] = paged(jobs, cap=200)
    entry = make_entry()
    await setup(hass, entry)

    assert len(entry.runtime_data["coordinator"].data["jobs"]) == 450
    calls = [call[2] for call in server.calls if call[1] == "get_all_jobs_states"]
    assert [call["skip"] for call in calls[:3]] == [0, 200, 400]
    assert {call["limit"] for call in calls} == {10000}


async def test_a_collection_fits_one_request(hass: HomeAssistant, server) -> None:
    jobs = [job(f"job-{index}", f"Job {index}") for index in range(450)]
    server.responses[("jobs", "get_all_jobs_states")] = paged(jobs)
    entry = make_entry()
    await setup(hass, entry)

    calls = [call[2] for call in server.calls if call[1] == "get_all_jobs_states"]
    assert len(calls) == 1
    assert len(entry.runtime_data["coordinator"].data["jobs"]) == 450


async def test_a_rejected_session_is_retried_once(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)
    answers = [SessionError("undecodable"), paged([job()])]

    def once(kwargs):
        answer = answers.pop(0) if answers else paged([job()])
        return answer(kwargs) if callable(answer) else answer

    server.responses[("jobs", "get_all_jobs_states")] = once
    await refresh(hass, entry)

    assert entry.runtime_data["coordinator"].last_update_success


async def test_refused_credentials_mid_poll_start_reauth_after_the_grace(
    hass: HomeAssistant, server, freezer
) -> None:
    entry = make_entry()
    await setup(hass, entry)

    server.responses[("jobs", "get_all_jobs_states")] = AuthError("refused", 401)
    await refresh(hass, entry)
    assert not entry.runtime_data["coordinator"].last_update_success
    assert not reauth_started(hass)

    freezer.tick(PAST_GRACE)
    await refresh(hass, entry)
    assert reauth_started(hass)


async def test_connected_reads_off_when_nothing_answers(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)

    unreachable = TransportError("All connection attempts failed")
    for key in list(server.responses):
        server.responses[key] = unreachable
    await refresh(hass, entry)

    assert not entry.runtime_data["coordinator"].last_update_success
    assert state(hass, CONNECTED) == STATE_OFF, "must read off, not unavailable"
    assert state(hass, HEALTH_OK) == STATE_OFF
    assert er.async_get(hass).async_get(REPO_ONLINE), "an outage deletes nothing"


# ---------------------------------------------------------------------------
# Buttons
# ---------------------------------------------------------------------------


async def test_a_refused_button_press_raises(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)
    server.responses[("jobs", "start_job")] = error(400, "The job is already running")

    with pytest.raises(HomeAssistantError, match="already running"):
        await hass.services.async_call("button", "press", {"entity_id": JOB_START}, blocking=True)


async def test_a_failed_button_press_raises(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)
    server.responses[("repositories", "rescan_repositories")] = TransportError("timed out")

    with pytest.raises(HomeAssistantError, match="timed out"):
        await hass.services.async_call("button", "press", {"entity_id": REPO_RESCAN}, blocking=True)


async def test_a_successful_button_press_calls_the_operation(hass: HomeAssistant, server) -> None:
    entry = make_entry()
    await setup(hass, entry)
    server.responses[("jobs", "start_job")] = SimpleNamespace(id="session-1")

    await hass.services.async_call("button", "press", {"entity_id": JOB_START}, blocking=True)

    started = [call for call in server.calls if call[1] == "start_job"]
    assert started and started[0][2]["id"] == "job-1"


# ---------------------------------------------------------------------------
# Config flow
# ---------------------------------------------------------------------------


async def test_the_same_server_on_another_port_is_refused(hass: HomeAssistant, server) -> None:
    """13.1 answers on 443 and 9419; adding both duplicated every entity with _2."""
    make_entry().add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "host": HOST.upper(),
            "port": 9419,
            "username": "admin",
            "password": "secret",
            "verify_ssl": False,
            "api_version": "1.3-rev2",
        },
    )

    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


async def test_reconfigure_moves_the_unique_id(hass: HomeAssistant, server) -> None:
    entry = make_entry(port=9419)
    await setup(hass, entry)

    with patch("custom_components.veeam_br.config_flow.validate_input", return_value={}):
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": HOST,
                "port": 443,
                "username": "admin",
                "password": "secret",
                "verify_ssl": False,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] == "abort"
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == f"{HOST}:443"
    assert entry.data["port"] == 443


# ---------------------------------------------------------------------------
# License expiration
# ---------------------------------------------------------------------------

LICENSE = ("license_", "get_installed_license")


def expire_license(server: FakeServer, expiration: datetime) -> None:
    server.responses[LICENSE].expiration_date = expiration


async def test_license_expiration_repair_follows_each_poll(hass: HomeAssistant, server) -> None:
    expire_license(server, dt_util.utcnow() + timedelta(days=10))
    entry = make_entry()
    await setup(hass, entry)
    issues = ir.async_get(hass)
    expiring = issues.async_get_issue(DOMAIN, f"license_expiring_{entry.entry_id}")
    assert expiring is not None
    assert expiring.severity == ir.IssueSeverity.WARNING
    assert expiring.translation_placeholders["days"] in {"9", "10"}

    # Expired is its own issue, so dismissing the early warning does not hide it
    expire_license(server, datetime(2020, 1, 1, tzinfo=timezone.utc))
    await refresh(hass, entry)
    assert issues.async_get_issue(DOMAIN, f"license_expiring_{entry.entry_id}") is None
    expired = issues.async_get_issue(DOMAIN, f"license_expired_{entry.entry_id}")
    assert expired.severity == ir.IssueSeverity.ERROR
    assert expired.translation_placeholders["date"] == "2020-01-01"

    # A poll that cannot read the license leaves the issue alone
    license_answer = server.responses[LICENSE]
    server.responses[LICENSE] = error(403)
    await refresh(hass, entry)
    assert issues.async_get_issue(DOMAIN, f"license_expired_{entry.entry_id}") is not None

    # Renewed: cleared on the next poll
    server.responses[LICENSE] = license_answer
    expire_license(server, datetime(2099, 1, 1, tzinfo=timezone.utc))
    await refresh(hass, entry)
    assert issues.async_get_issue(DOMAIN, f"license_expired_{entry.entry_id}") is None


async def test_a_license_without_an_expiration_date_raises_nothing(
    hass: HomeAssistant, server
) -> None:
    entry = make_entry()
    await setup(hass, entry)
    issues = ir.async_get(hass)
    for state in ("license_expiring", "license_expired"):
        assert issues.async_get_issue(DOMAIN, f"{state}_{entry.entry_id}") is None


async def test_license_expiration_repair_is_cleared_on_removal(hass: HomeAssistant, server) -> None:
    expire_license(server, datetime(2020, 1, 1, tzinfo=timezone.utc))
    entry = make_entry()
    await setup(hass, entry)
    issue_id = f"license_expired_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    await hass.config_entries.async_remove(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


# ---------------------------------------------------------------------------
# Review fixes: job status, absent fields, diagnostics
# ---------------------------------------------------------------------------


async def test_job_status_reports_what_the_job_is_doing(hass: HomeAssistant, server) -> None:
    """Status is the job's state; the outcome of the last run is on Last Result only."""
    entry = make_entry()
    await setup(hass, entry)
    assert state(hass, "sensor.vbr_job_nightly_vms_status") == "Stopped"
    assert state(hass, "sensor.vbr_job_nightly_vms_last_result") == "Success"

    running = job()
    running.status = "Running"
    server.responses[("jobs", "get_all_jobs_states")] = paged([running])
    await refresh(hass, entry)
    status = hass.states.get("sensor.vbr_job_nightly_vms_status")
    assert status.state == "Running"
    assert status.attributes["icon"] == "mdi:backup-restore"


async def test_fields_the_server_leaves_out_are_unknown_not_unset(
    hass: HomeAssistant, server
) -> None:
    """Generated models answer UNSET for an absent field, which getattr defaults never see."""
    from custom_components.veeam_br.sdk import UNSET

    info = server.responses[("service", "get_server_info")]
    info.sql_server_edition = UNSET
    info.sql_server_version = UNSET
    info.patches = UNSET
    license_data = server.responses[("license_", "get_installed_license")]
    license_data.auto_update_enabled = UNSET
    entry = make_entry()
    await setup(hass, entry)

    for entity_id in (
        "sensor.vbr_server_vbr01_sql_server_edition",
        "sensor.vbr_server_vbr01_sql_server_version",
    ):
        assert state(hass, entity_id) == "unknown"
    assert state(hass, "binary_sensor.vbr_license_vbr01_auto_update_enabled") == "unknown"
    assert state(hass, "sensor.vbr_server_vbr01_build_version") == "13.0.1"


async def test_diagnostics_download(hass: HomeAssistant, server) -> None:
    from custom_components.veeam_br.diagnostics import async_get_config_entry_diagnostics

    entry = make_entry()
    await setup(hass, entry)
    result = await async_get_config_entry_diagnostics(hass, entry)

    coordinator = result["coordinator"]
    assert coordinator["last_update_success"] is True
    assert coordinator["last_successful_poll"] is not None
