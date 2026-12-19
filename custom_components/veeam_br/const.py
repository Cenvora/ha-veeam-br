"""Constants for the Veeam Backup & Replication integration."""

from __future__ import annotations

# Absolute import: const.py loads standalone (the tests do), so it imports nothing relative
from collections.abc import Mapping
from typing import Any

from veeam_br import KNOWN_VERSIONS, supports

DOMAIN = "veeam_br"
DEFAULT_NAME = "Veeam Backup & Replication"

# Prefix for every device this integration creates. Entities use has_entity_name, so their
# entity IDs start with the device name; the prefix keeps them together and tells them apart
# from the Veeam Backup for Microsoft 365 integration, which uses "VB365 ".
DEVICE_NAME_PREFIX = "VBR"

# Configuration keys
CONF_VERIFY_SSL = "verify_ssl"
CONF_API_VERSION = "api_version"
CONF_FOLLOW_REDIRECTS = "follow_redirects"
CONF_UNLIMITED_RESPONSE = "unlimited_response_size"

# Defaults
# Veeam B&R 13.1 serves the REST API on 443 and no longer needs a dedicated port. 9419
# still answers on 13.1 for backward compatibility, but Veeam has said it will be removed in
# a future release, so new setups should start on 443. Existing entries keep whatever port
# they were configured with — this default only pre-fills the form.
DEFAULT_PORT = 443

# Pre-13.1 REST API port, still accepted by 13.1 and deprecated
LEGACY_PORT = 9419
DEFAULT_VERIFY_SSL = True
# veeam-br refuses redirects and caps each response body at 16 MiB. Both guards are on unless
# the user opts out
DEFAULT_FOLLOW_REDIRECTS = False
DEFAULT_UNLIMITED_RESPONSE = False

# Selector sentinel: probe the server for the newest API version it serves (see
# veeam_br.discovery). It is a user intent rather than a version and is stored on the entry
# as-is: every setup resolves it again, so a server upgrade or a veeam-br release that adds a
# newer revision is picked up on the next restart. The resolved value lives in
# entry.runtime_data (see configured_api_version).
AUTO_API_VERSION = "auto"


def _api_versions() -> dict[str, str]:
    """Each API version veeam-br speaks, oldest first, mapped to itself.

    The SDK's own table is the authority: a version it does not list cannot be spoken, and
    one it adds is offered without a change here. 0.x mapped each version to a package
    directory; 1.x serves every version from one client, so the value is the version.
    """
    return {version: version for version in KNOWN_VERSIONS}


# API version options, e.g. {"1.2-rev1": "1.2-rev1", ..., "1.3-rev3": "1.3-rev3"}
API_VERSIONS = _api_versions()

# Newest API revision veeam-br ships (1.3-rev2 is served by Veeam B&R 13.1, 1.3-rev3 by
# 13.2). Used when auto detection cannot tell, and for entries that predate the option. Users
# on older servers can pick an older revision; the config flow validates the connection, so
# a revision the server does not serve fails at setup rather than silently.
DEFAULT_API_VERSION = next(reversed(API_VERSIONS))


# Update interval
UPDATE_INTERVAL = 60  # seconds

# Seconds for one HTTP request. veeam-br applies it per request, so a hung server fails that
# call instead of stalling the integration.
REQUEST_TIMEOUT = 30.0

# Seconds for one whole poll. A poll makes a dozen requests and pages through large
# collections, so this is generous; it exists so that a poll can never run forever.
UPDATE_TIMEOUT = 240

# Seconds for logging in, during setup and in the config flow
CONNECT_TIMEOUT = 60

# Page size for every collection request, integration-wide: large, so that listing anything
# takes as few requests as possible. The 1.3 revisions default to 200 and silently drop
# anything beyond it. No maximum is documented, so collections are still paged until the
# reported total is reached, in case a server answers with fewer than asked for.
PAGE_LIMIT = 10000

# Features gated on the API revision, named by the SDK module that provides them. Named once
# here so the fetch, the entity gating and the pre-imports cannot disagree.
FEATURE_JOBS = "get_all_jobs_states"
FEATURE_REPOSITORIES = "get_all_repositories"
FEATURE_SERVICE = "get_server_info"
FEATURE_LICENSE = "get_installed_license"
FEATURE_PROXIES = "get_all_proxies"
FEATURE_WAN_ACCELERATORS = "get_all_wan_accelerators"
# The proxy states endpoint arrived in API 1.3-rev0 (VBR 13). On 1.2-rev1 only the
# configuration endpoint exists, so online/disabled/out-of-date are unknown there (#104).
FEATURE_PROXY_STATES = "get_all_proxies_states"
# enable_proxy/disable_proxy arrived in 1.3-rev0 as well
FEATURE_PROXY_ENABLE = "enable_proxy"
FEATURE_PROXY_DISABLE = "disable_proxy"
# High Availability cluster endpoints exist only from API 1.3-rev2 (VBR 13.1)
FEATURE_HA_CLUSTER = "get_high_availability_cluster"
FEATURE_HA_SWITCHOVER = "switchover_high_availability_cluster"
FEATURE_HA_FAILOVER = "failover_high_availability_cluster"
FEATURE_HA_SWITCHOVER_SPEC = "switchover_high_availability_cluster"
# Malware events exist in every revision; detected objects arrive in 1.3-rev2 (VBR 13.1)
FEATURE_MALWARE_EVENTS = "view_suspicious_activity_events"
FEATURE_MALWARE_OBJECTS = "get_malware_detection_objects"
# Move/copy backup sessions awaiting action, and managing them: 1.3-rev2 (VBR 13.1)
FEATURE_MOVE_COPY_SESSIONS = "get_move_copy_sessions"
FEATURE_MANAGE_MOVE_COPY = "manage_move_copy_session"
# Agent recovery appliances: 1.3-rev2 (VBR 13.1)
FEATURE_RECOVERY_APPLIANCES = "get_agents_recovery_appliances"
# Security & Compliance Analyzer: every revision
FEATURE_SECURITY_ANALYZER = "get_best_practices_compliance_result"
FEATURE_SECURITY_ANALYZER_LAST_RUN = "get_security_analyzer_session"
FEATURE_SECURITY_ANALYZER_START = "start_security_analyzer"
# Four-eyes approval requests and Veeam Software Appliance events: 1.3-rev3 (VBR 13.2)
FEATURE_APPROVAL_EVENTS = "get_all_approval_events"
FEATURE_APPLIANCE_EVENTS = "get_all_software_appliance_events"
FEATURE_JOB_START = "start_job"
FEATURE_JOB_STOP = "stop_job"
FEATURE_JOB_RETRY = "retry_job"
FEATURE_REPOSITORY_RESCAN = "rescan_repositories"
FEATURE_SOBR_EXTENT_MODES = "enable_scale_out_extent_maintenance_mode"

ALL_FEATURES = (
    FEATURE_JOBS,
    FEATURE_REPOSITORIES,
    FEATURE_SERVICE,
    FEATURE_LICENSE,
    FEATURE_PROXIES,
    FEATURE_WAN_ACCELERATORS,
    FEATURE_PROXY_STATES,
    FEATURE_PROXY_ENABLE,
    FEATURE_PROXY_DISABLE,
    FEATURE_HA_CLUSTER,
    FEATURE_HA_SWITCHOVER,
    FEATURE_HA_FAILOVER,
    FEATURE_HA_SWITCHOVER_SPEC,
    FEATURE_MALWARE_EVENTS,
    FEATURE_MALWARE_OBJECTS,
    FEATURE_MOVE_COPY_SESSIONS,
    FEATURE_MANAGE_MOVE_COPY,
    FEATURE_RECOVERY_APPLIANCES,
    FEATURE_SECURITY_ANALYZER,
    FEATURE_SECURITY_ANALYZER_LAST_RUN,
    FEATURE_SECURITY_ANALYZER_START,
    FEATURE_APPROVAL_EVENTS,
    FEATURE_APPLIANCE_EVENTS,
    FEATURE_JOB_START,
    FEATURE_JOB_STOP,
    FEATURE_JOB_RETRY,
    FEATURE_REPOSITORY_RESCAN,
    FEATURE_SOBR_EXTENT_MODES,
)


def check_api_feature_availability(api_version: str, feature: str) -> bool:
    """Whether the operation behind a FEATURE_* constant exists in the given API version.

    The answer comes from veeam-br's operation table (in memory, cached), so it is cheap
    enough for the event loop.
    """
    return operation_available(api_version, feature)


def warm_feature_cache(api_version: str) -> None:
    """Answer every feature question for this version up front. Blocking: run in an executor."""
    for feature in ALL_FEATURES:
        check_api_feature_availability(api_version, feature)


# API feature requirements mapping
# This mapping documents which API features (models/endpoints) are required for each entity type.
# It serves as reference documentation for developers - the FEATURE_* constants above are what
# the code passes to check_api_feature_availability().
API_FEATURE_REQUIREMENTS = {
    # Button features
    "job_start_button": FEATURE_JOB_START,
    "job_stop_button": FEATURE_JOB_STOP,
    "job_retry_button": FEATURE_JOB_RETRY,
    "job_enable_button": FEATURE_JOBS,  # Uses enable_job endpoint
    "job_disable_button": FEATURE_JOBS,  # Uses disable_job endpoint
    "repository_rescan_button": FEATURE_REPOSITORY_RESCAN,
    "sobr_extent_sealed_mode_button": FEATURE_SOBR_EXTENT_MODES,
    "sobr_extent_maintenance_mode_button": FEATURE_SOBR_EXTENT_MODES,
    # Data sources (for sensors)
    "jobs_data": FEATURE_JOBS,
    "repositories_data": FEATURE_REPOSITORIES,
    "sobr_data": FEATURE_REPOSITORIES,  # SOBRs use repositories API
    "license_data": FEATURE_LICENSE,
    "server_data": FEATURE_SERVICE,
    "proxy_data": FEATURE_PROXIES,
    # Proxy state (online/disabled/out-of-date) and the enable/disable operations:
    # API 1.3-rev0 (VBR 13) and newer only
    "proxy_state_data": FEATURE_PROXY_STATES,
    "proxy_enable_button": FEATURE_PROXY_ENABLE,
    "proxy_disable_button": FEATURE_PROXY_DISABLE,
    "wan_accelerator_data": FEATURE_WAN_ACCELERATORS,
    # High Availability cluster: API 1.3-rev2 (VBR 13.1) and newer only
    "ha_cluster_data": FEATURE_HA_CLUSTER,
    "ha_cluster_switchover_button": FEATURE_HA_SWITCHOVER,
    "ha_cluster_failover_button": FEATURE_HA_FAILOVER,
    # Malware detection: events in every revision, detected objects from 1.3-rev2
    "malware_events_data": FEATURE_MALWARE_EVENTS,
    "malware_objects_data": FEATURE_MALWARE_OBJECTS,
}


def configured_api_version(entry) -> str:
    """The API version to talk to this server with.

    CONF_API_VERSION may hold AUTO_API_VERSION, which is a user intent rather than a version:
    it means "use the newest revision this server serves", resolved during setup so a server
    upgrade or a newer veeam-br is picked up on the next restart. The resolved value is kept in
    entry.runtime_data, so platforms and entities read it from there rather than re-detecting.

    Falls back to DEFAULT_API_VERSION when asked before setup has resolved anything, which is
    the same answer detection would give if probing found nothing.
    """
    runtime = getattr(entry, "runtime_data", None)
    if isinstance(runtime, dict):
        resolved = runtime.get("api_version")
        if resolved and resolved != AUTO_API_VERSION:
            return resolved

    stored = entry.options.get(
        CONF_API_VERSION, entry.data.get(CONF_API_VERSION, DEFAULT_API_VERSION)
    )
    return DEFAULT_API_VERSION if stored == AUTO_API_VERSION else stored


def operation_available(api_version: str, operation: str) -> bool:
    """Whether ``operation`` (snake_case) exists in ``api_version``; the SDK's Rust core decides.

    A server newer than every version this SDK knows keeps what the newest one had.
    """
    return supports(api_version, operation)


def client_guards(
    data: Mapping[str, Any], options: Mapping[str, Any] | None = None
) -> dict[str, bool]:
    """The veeam-br guard opt-outs for SdkClient; options take precedence over data."""
    merged = {**data, **(options or {})}
    return {
        "follow_redirects": bool(merged.get(CONF_FOLLOW_REDIRECTS, DEFAULT_FOLLOW_REDIRECTS)),
        "unlimited_response": bool(merged.get(CONF_UNLIMITED_RESPONSE, DEFAULT_UNLIMITED_RESPONSE)),
    }
