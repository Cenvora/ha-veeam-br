"""Support for Veeam Backup & Replication sensors."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DOMAIN,
    FEATURE_HA_CLUSTER,
    FEATURE_JOBS,
    FEATURE_LICENSE,
    FEATURE_PROXIES,
    FEATURE_REPOSITORIES,
    FEATURE_SERVICE,
    FEATURE_WAN_ACCELERATORS,
    check_api_feature_availability,
    configured_api_version,
)
from .entity import (
    VeeamEntity,
    endpoint_ok,
    ha_cluster_device_info,
    job_device_info,
    license_device_info,
    proxy_device_info,
    repository_device_info,
    security_device_info,
    server_device_info,
    sobr_device_info,
    wan_device_info,
)
from .pruning import forget_missing, reported_ids
from .security_analyzer import last_run_attributes

_LOGGER = logging.getLogger(__name__)

# Limit parallel updates to avoid overwhelming the Veeam API
PARALLEL_UPDATES = 1


APPLIANCE_EVENT_SENSORS = ("security_last_appliance_event", "security_appliance_events_24h")


def _drop_appliance_event_sensors(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the appliance event sensors from a Windows server that has reported no event.

    A Windows server reports appliance events only if it manages Infrastructure or Hardened
    Appliances. 0.9.0 created the sensors regardless, and they stayed unknown at 0.
    """
    registry = er.async_get(hass)
    for suffix in APPLIANCE_EVENT_SENSORS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{suffix}")
        if entity_id is not None:
            _LOGGER.info("Removing %s: this Windows server has no appliance events", entity_id)
            registry.async_remove(entity_id)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data["coordinator"]

    added_job_ids: set[str] = set()
    added_repository_ids: set[str] = set()
    added_sobr_ids: set[str] = set()
    added_proxy_ids: set[str] = set()
    added_wan_ids: set[str] = set()
    server_added = False
    license_added = False
    ha_cluster_added = False
    malware_events_added = False
    malware_objects_added = False
    move_copy_added = False
    recovery_appliances_added = False
    security_analyzer_added = False
    approval_events_added = False
    appliance_events_added = False

    @callback
    def _sync_entities() -> None:
        nonlocal server_added
        nonlocal license_added
        nonlocal ha_cluster_added
        nonlocal malware_events_added
        nonlocal malware_objects_added
        nonlocal move_copy_added
        nonlocal recovery_appliances_added
        nonlocal security_analyzer_added
        nonlocal approval_events_added
        nonlocal appliance_events_added

        if not coordinator.data:
            return

        # Get the configured API version
        api_version = configured_api_version(entry)

        new_entities = []

        # ---- JOB SENSORS (dynamic) - Each job becomes a device with multiple sensors ----
        # Jobs data comes from jobs API, only create if available
        if check_api_feature_availability(api_version, FEATURE_JOBS):
            for job in coordinator.data.get("jobs", []):
                job_id = job.get("id")
                if not job_id or job_id in added_job_ids:
                    continue

                # Create sensors for each job attribute
                new_entities.extend(
                    [
                        VeeamJobStatusSensor(coordinator, entry, job),
                        VeeamJobTypeSensor(coordinator, entry, job),
                        VeeamJobTargetSensor(coordinator, entry, job),
                        VeeamJobLastRunSensor(coordinator, entry, job),
                        VeeamJobNextRunSensor(coordinator, entry, job),
                        VeeamJobLastResultSensor(coordinator, entry, job),
                    ]
                )
                added_job_ids.add(job_id)

        # ---- REPOSITORY SENSORS (dynamic) ----
        # Each repository becomes a device with multiple sensors.
        # Repository data comes from repositories API, only create if available
        if check_api_feature_availability(api_version, FEATURE_REPOSITORIES):
            for repository in coordinator.data.get("repositories", []):
                repo_id = repository.get("id")
                if not repo_id or repo_id in added_repository_ids:
                    continue

                # Create sensors for each repository attribute
                new_entities.extend(
                    [
                        VeeamRepositoryTypeSensor(coordinator, entry, repository),
                        VeeamRepositoryDescriptionSensor(coordinator, entry, repository),
                        VeeamRepositoryCapacitySensor(coordinator, entry, repository),
                        VeeamRepositoryFreeSpaceSensor(coordinator, entry, repository),
                        VeeamRepositoryUsedSpaceSensor(coordinator, entry, repository),
                        VeeamRepositoryUsedSpacePercentSensor(coordinator, entry, repository),
                    ]
                )

                # Add immutability days sensor only if immutability is enabled
                if repository.get("is_immutable") and repository.get("immutability_days"):
                    new_entities.append(
                        VeeamRepositoryImmutabilityDaysSensor(coordinator, entry, repository)
                    )
                added_repository_ids.add(repo_id)
                _LOGGER.debug(
                    "Adding repository sensors for: %s (id: %s)",
                    repository.get("name"),
                    repo_id,
                )

        # ---- SOBR SENSORS (dynamic) - Each SOBR becomes a device with multiple sensors ----
        # SOBR data comes from repositories API, only create if available
        if check_api_feature_availability(api_version, FEATURE_REPOSITORIES):
            for sobr in coordinator.data.get("sobrs", []):
                sobr_id = sobr.get("id")
                if not sobr_id or sobr_id in added_sobr_ids:
                    continue

                # Create sensors for each SOBR attribute
                new_entities.extend(
                    [
                        VeeamSOBRDescriptionSensor(coordinator, entry, sobr),
                        VeeamSOBRExtentCountSensor(coordinator, entry, sobr),
                    ]
                )
                added_sobr_ids.add(sobr_id)
                _LOGGER.debug(
                    "Adding SOBR sensors for: %s (id: %s)",
                    sobr.get("name"),
                    sobr_id,
                )

        # ---- PROXY SENSORS (dynamic) - one device per backup proxy ----
        if check_api_feature_availability(api_version, FEATURE_PROXIES):
            for proxy in coordinator.data.get("proxies", []):
                proxy_id = proxy.get("id")
                if not proxy_id or proxy_id in added_proxy_ids:
                    continue

                new_entities.extend(
                    [
                        VeeamProxyTypeSensor(coordinator, entry, proxy),
                    ]
                )
                added_proxy_ids.add(proxy_id)
                _LOGGER.debug("Adding proxy sensors for: %s", proxy.get("name"))

        # ---- WAN ACCELERATOR SENSORS (dynamic) - one device per accelerator ----
        if check_api_feature_availability(api_version, FEATURE_WAN_ACCELERATORS):
            for accelerator in coordinator.data.get("wan_accelerators", []):
                wan_id = accelerator.get("id")
                if not wan_id or wan_id in added_wan_ids:
                    continue

                new_entities.append(VeeamWanAcceleratorCacheSensor(coordinator, entry, accelerator))
                added_wan_ids.add(wan_id)
                _LOGGER.debug("Adding WAN accelerator sensors for: %s", accelerator.get("name"))

        # ---- SERVER SENSORS (once) - Server info becomes a device with multiple sensors ----
        # Server data comes from service API, only create if available
        if (
            not server_added
            and coordinator.data.get("server_info")
            and check_api_feature_availability(api_version, FEATURE_SERVICE)
        ):
            new_entities.extend(
                [
                    VeeamServerBuildVersionSensor(coordinator, entry),
                    VeeamServerNameSensor(coordinator, entry),
                    VeeamServerPlatformSensor(coordinator, entry),
                    VeeamServerDatabaseVendorSensor(coordinator, entry),
                    VeeamServerSQLEditionSensor(coordinator, entry),
                    VeeamServerSQLVersionSensor(coordinator, entry),
                    VeeamServerLastSuccessfulPollSensor(coordinator, entry),
                ]
            )
            server_added = True

        # ---- LICENSE SENSORS (once) - License becomes a device with multiple sensors ----
        # License data comes from license_ API, only create if available
        if (
            not license_added
            and coordinator.data.get("license_info")
            and check_api_feature_availability(api_version, FEATURE_LICENSE)
        ):
            new_entities.extend(
                [
                    VeeamLicenseStatusSensor(coordinator, entry),
                    VeeamLicenseEditionSensor(coordinator, entry),
                    VeeamLicenseTypeSensor(coordinator, entry),
                    VeeamLicenseExpirationSensor(coordinator, entry),
                    VeeamLicenseSupportExpirationSensor(coordinator, entry),
                    VeeamLicenseLicensedToSensor(coordinator, entry),
                    VeeamLicenseSupportIDSensor(coordinator, entry),
                ]
            )

            # Instance-based licences only: a socket or capacity licence counts other units
            if coordinator.data["license_info"].get("instances_licensed") is not None:
                new_entities.extend(
                    [
                        VeeamLicenseInstancesLicensedSensor(coordinator, entry),
                        VeeamLicenseInstancesUsedSensor(coordinator, entry),
                    ]
                )
                if coordinator.data["license_info"].get("instances_used_percent") is not None:
                    new_entities.append(VeeamLicenseInstancesUsedPercentSensor(coordinator, entry))

            license_added = True

        # ---- HA CLUSTER SENSORS (once) - clustered servers on 1.3-rev2 and newer only ----
        if (
            not ha_cluster_added
            and coordinator.data.get("ha_cluster")
            and check_api_feature_availability(api_version, FEATURE_HA_CLUSTER)
        ):
            new_entities.extend(
                [
                    VeeamHAClusterLastOnlineSensor(coordinator, entry),
                    VeeamHAClusterEndpointSensor(coordinator, entry),
                ]
            )
            for node_key, node_label in (("primary", "Primary"), ("secondary", "Secondary")):
                new_entities.extend(
                    [
                        VeeamHAClusterNodeStateSensor(coordinator, entry, node_key, node_label),
                        VeeamHAClusterNodeRoleSensor(coordinator, entry, node_key, node_label),
                        VeeamHAClusterNodeLagSensor(coordinator, entry, node_key, node_label),
                    ]
                )
            ha_cluster_added = True
            _LOGGER.debug("Adding HA cluster sensors")

        # ---- SECURITY SENSORS (once) - malware events in every revision, detected objects
        # from 1.3-rev2; both None when the revision does not have them ----
        if not malware_events_added and coordinator.data.get("malware_events") is not None:
            new_entities.extend(
                [
                    VeeamLastMalwareEventSensor(coordinator, entry),
                    VeeamRecentMalwareEventsSensor(coordinator, entry),
                ]
            )
            malware_events_added = True
        if not malware_objects_added and coordinator.data.get("malware_objects") is not None:
            new_entities.extend(
                [
                    VeeamMalwareObjectsSensor(coordinator, entry, "infected", "Infected Objects"),
                    VeeamMalwareObjectsSensor(
                        coordinator, entry, "suspicious", "Suspicious Objects"
                    ),
                ]
            )
            malware_objects_added = True

        # 1.3-rev2, and only for an account the server lets ask: None otherwise
        if not move_copy_added and coordinator.data.get("move_copy_sessions") is not None:
            new_entities.append(VeeamMoveCopySessionsSensor(coordinator, entry))
            move_copy_added = True
        if (
            not recovery_appliances_added
            and coordinator.data.get("recovery_appliances") is not None
        ):
            new_entities.append(VeeamRecoveryAppliancesSensor(coordinator, entry))
            recovery_appliances_added = True
        # Every revision, for an account the server lets ask: None otherwise
        if not security_analyzer_added and coordinator.data.get("security_analyzer") is not None:
            new_entities.extend(
                [
                    VeeamBestPracticeViolationsSensor(coordinator, entry),
                    VeeamLastAnalyzerRunSensor(coordinator, entry),
                ]
            )
            security_analyzer_added = True
        # 1.3-rev3, for an account the server lets ask: None otherwise
        if not approval_events_added and coordinator.data.get("approval_events") is not None:
            new_entities.append(VeeamPendingApprovalsSensor(coordinator, entry))
            approval_events_added = True
        if not appliance_events_added and coordinator.data.get("appliance_events") is not None:
            new_entities.extend(
                [
                    VeeamLastApplianceEventSensor(coordinator, entry),
                    VeeamRecentApplianceEventsSensor(coordinator, entry),
                ]
            )
            appliance_events_added = True
        if (
            not appliance_events_added
            and coordinator.data.get("appliance_events") is None
            and (coordinator.data.get("server_info") or {}).get("platform") == "Windows"
        ):
            _drop_appliance_event_sensors(hass, entry)

        if new_entities:
            _LOGGER.debug("Adding %d Veeam sensors", len(new_entities))
            async_add_entities(new_entities)

        # Objects the server stopped reporting are removed by the shared sweep (pruning.py);
        # forgetting them here lets them be added again if they come back
        forget_missing(added_job_ids, reported_ids(coordinator.data, "jobs"))
        forget_missing(added_repository_ids, reported_ids(coordinator.data, "repositories"))
        forget_missing(added_sobr_ids, reported_ids(coordinator.data, "sobrs"))
        forget_missing(added_proxy_ids, reported_ids(coordinator.data, "proxies"))
        forget_missing(added_wan_ids, reported_ids(coordinator.data, "wan_accelerators"))

    # First attempt (after first refresh already ran)
    _sync_entities()

    # Future updates
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


# ===========================
# MIXINS (shared logic for base classes)
# ===========================


class VeeamLicenseMixin:
    """Mixin providing shared license-related functionality."""

    coordinator: Any

    def __init__(self, coordinator, config_entry):
        """Initialize the mixin."""
        self._config_entry = config_entry

    def _license_info(self) -> dict[str, Any] | None:
        """Get license info from coordinator data."""
        return self.coordinator.data.get("license_info") if self.coordinator.data else None

    @property
    def available(self) -> bool:
        """Stale license data from before a failed fetch is not shown as current."""
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "license_info")
            and self._license_info() is not None
        )

    def _device_info(self) -> DeviceInfo:
        """Return device info for the Veeam license."""
        return license_device_info(self._config_entry, self.coordinator.data)


class VeeamRepositoryMixin:
    """Mixin providing shared repository-related functionality."""

    coordinator: Any

    def __init__(self, coordinator, config_entry, repository_data):
        """Initialize the mixin."""
        self._config_entry = config_entry
        self._repo_id = repository_data.get("id")
        self._repo_name = repository_data.get("name", "Unknown Repository")

    # Entities reading capacity or online state set this: those come from the repository
    # states endpoint, which can fail on its own or leave a repository out
    _needs_state = False

    def _repository(self) -> dict[str, Any] | None:
        """Get repository data from coordinator."""
        if not self.coordinator.data:
            return None
        for repo in self.coordinator.data.get("repositories", []):
            if repo.get("id") == self._repo_id:
                return repo
        return None

    @property
    def available(self) -> bool:
        """Unavailable, rather than unknown, when there is nothing current to show."""
        if not CoordinatorEntity.available.fget(self) or not endpoint_ok(
            self.coordinator.data, "repositories"
        ):
            return False
        repo = self._repository()
        if repo is None:
            return False
        return not self._needs_state or bool(repo.get("has_state", True))

    def _device_info(self) -> DeviceInfo:
        """Return device info for this repository."""
        return repository_device_info(self._repo_id, self._repo_name)


# ===========================
# JOB SENSORS (device per job)
# ===========================


class VeeamJobBaseSensor(VeeamEntity, SensorEntity):
    """Base class for Veeam Job sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, job_data):
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._job_id = job_data.get("id")
        self._job_name = job_data.get("name", "Unknown Job")
        self._attr_device_info = self._device_info()

    def _job(self) -> dict[str, Any] | None:
        if not self.coordinator.data:
            return None
        for job in self.coordinator.data.get("jobs", []):
            if job.get("id") == self._job_id:
                return job
        return None

    @property
    def available(self) -> bool:
        """Unavailable while the jobs fetch fails or the job is no longer reported."""
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "jobs")
            and self._job() is not None
        )

    def _device_info(self) -> DeviceInfo:
        """Return device info for this job."""
        return job_device_info(self._job_id, self._job_name)


class VeeamJobStatusSensor(VeeamJobBaseSensor):
    """Sensor for Veeam Job Status."""

    def __init__(self, coordinator, config_entry, job_data):
        super().__init__(coordinator, config_entry, job_data)
        self._attr_unique_id = f"{config_entry.entry_id}_job_{self._job_id}_status"
        self._attr_name = "Status"

    def _compute_native_value(self) -> str | None:
        job = self._job()
        if not job:
            return None
        status = job.get("status", "").lower()
        if status in ("running", "starting"):
            return "running"
        last_result = job.get("last_result", "").lower()
        return last_result if last_result else "unknown"

    def _compute_icon(self) -> str:
        state = self.native_value
        if state == "running":
            return "mdi:backup-restore"
        if state == "success":
            return "mdi:check-circle"
        if state == "warning":
            return "mdi:alert"
        if state == "failed":
            return "mdi:close-circle"
        return "mdi:cloud-sync"

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The unprettified API value, for automations that match exactly."""
        data = self._job()
        return {"raw_value": data.get("status_raw") if data else None}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamJobTypeSensor(VeeamJobBaseSensor):
    """Sensor for Veeam Job Type."""

    def __init__(self, coordinator, config_entry, job_data):
        super().__init__(coordinator, config_entry, job_data)
        self._attr_unique_id = f"{config_entry.entry_id}_job_{self._job_id}_type"
        self._attr_name = "Type"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        job = self._job()
        return job.get("type") if job else None

    _attr_icon = "mdi:file-tree"

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The unprettified API value, for automations that match exactly."""
        data = self._job()
        return {"raw_value": data.get("type_raw") if data else None}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamJobTargetSensor(VeeamJobBaseSensor):
    """Where the job writes to.

    API 1.3-rev2 reports the target by name, whatever the job type. Earlier revisions report
    only the backup repository, so that is shown instead; ``target_source`` says which.
    """

    def __init__(self, coordinator, config_entry, job_data):
        super().__init__(coordinator, config_entry, job_data)
        self._attr_unique_id = f"{config_entry.entry_id}_job_{self._job_id}_target"
        self._attr_name = "Target"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        job = self._job()
        if not job:
            return None
        return job.get("target_name") or job.get("repository_name")

    _attr_icon = "mdi:target"

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        job = self._job() or {}
        if job.get("target_name"):
            source = "target"
        elif job.get("repository_name"):
            source = "repository"
        else:
            source = None
        return {
            "target_source": source,
            "repository_name": job.get("repository_name"),
            "repository_id": job.get("repository_id"),
        }

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamJobLastRunSensor(VeeamJobBaseSensor):
    """Sensor for Veeam Job Last Run."""

    def __init__(self, coordinator, config_entry, job_data):
        super().__init__(coordinator, config_entry, job_data)
        self._attr_unique_id = f"{config_entry.entry_id}_job_{self._job_id}_last_run"
        self._attr_name = "Last Run"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    def _compute_native_value(self):
        job = self._job()
        return job.get("last_run") if job else None

    _attr_icon = "mdi:clock-start"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamJobNextRunSensor(VeeamJobBaseSensor):
    """Sensor for Veeam Job Next Run."""

    def __init__(self, coordinator, config_entry, job_data):
        super().__init__(coordinator, config_entry, job_data)
        self._attr_unique_id = f"{config_entry.entry_id}_job_{self._job_id}_next_run"
        self._attr_name = "Next Run"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    def _compute_native_value(self):
        job = self._job()
        return job.get("next_run") if job else None

    _attr_icon = "mdi:clock-end"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamJobLastResultSensor(VeeamJobBaseSensor):
    """Sensor for Veeam Job Last Result."""

    def __init__(self, coordinator, config_entry, job_data):
        super().__init__(coordinator, config_entry, job_data)
        self._attr_unique_id = f"{config_entry.entry_id}_job_{self._job_id}_last_result"
        self._attr_name = "Last Result"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        job = self._job()
        if not job:
            return None
        last_result = job.get("last_result", "").lower()
        return last_result if last_result else "unknown"

    def _compute_icon(self) -> str:
        state = self.native_value
        if state == "success":
            return "mdi:check-circle"
        if state == "warning":
            return "mdi:alert"
        if state == "failed":
            return "mdi:close-circle"
        return "mdi:help-circle"

    # ===========================
    # SERVER INFO SENSORS (single device)
    # ===========================

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The unprettified API value, for automations that match exactly."""
        data = self._job()
        return {"raw_value": data.get("last_result_raw") if data else None}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamServerBaseSensor(VeeamEntity, SensorEntity):
    """Base class for Veeam Server Info sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._attr_device_info = self._device_info()

    def _server_info(self) -> dict[str, Any] | None:
        return self.coordinator.data.get("server_info") if self.coordinator.data else None

    @property
    def available(self) -> bool:
        """Stale server details from before a failed fetch are not shown as current."""
        return CoordinatorEntity.available.fget(self) and endpoint_ok(
            self.coordinator.data, "server_info"
        )

    def _device_info(self) -> DeviceInfo:
        """Return device info for the Veeam server."""
        return server_device_info(self._config_entry, self.coordinator.data)


class VeeamServerBuildVersionSensor(VeeamServerBaseSensor):
    """Sensor for Veeam Server Build Version."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_build_version"
        self._attr_name = "Build Version"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        server_info = self._server_info()
        return server_info.get("build_version") if server_info else None

    _attr_icon = "mdi:tag"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamServerNameSensor(VeeamServerBaseSensor):
    """Sensor for Veeam Server Name."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_name"
        self._attr_name = "Server Name"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        server_info = self._server_info()
        return server_info.get("name") if server_info else None

    _attr_icon = "mdi:server"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamServerPlatformSensor(VeeamServerBaseSensor):
    """Sensor for Veeam Server Platform."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_platform"
        self._attr_name = "Platform"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        server_info = self._server_info()
        return server_info.get("platform") if server_info else None

    _attr_icon = "mdi:desktop-tower"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamServerDatabaseVendorSensor(VeeamServerBaseSensor):
    """Sensor for Veeam Server Database Vendor."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_database_vendor"
        self._attr_name = "Database Vendor"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        server_info = self._server_info()
        return server_info.get("database_vendor") if server_info else None

    _attr_icon = "mdi:database"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamServerSQLEditionSensor(VeeamServerBaseSensor):
    """Sensor for Veeam Server SQL Edition."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_sql_edition"
        self._attr_name = "SQL Server Edition"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        server_info = self._server_info()
        return server_info.get("sql_server_edition") if server_info else None

    _attr_icon = "mdi:database-settings"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamServerSQLVersionSensor(VeeamServerBaseSensor):
    """Sensor for Veeam Server SQL Version."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_sql_version"
        self._attr_name = "SQL Server Version"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        server_info = self._server_info()
        return server_info.get("sql_server_version") if server_info else None

    _attr_icon = "mdi:database-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamServerLastSuccessfulPollSensor(VeeamServerBaseSensor):
    """Sensor for Veeam Server Last Successful Poll."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_last_successful_poll"
        self._attr_name = "Last Successful Poll"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        """Most useful exactly when polling fails, so it stays available then."""
        return self.coordinator.data is not None

    def _compute_native_value(self):
        if not self.coordinator.data:
            return None
        diagnostics = self.coordinator.data.get("diagnostics")
        return diagnostics.get("last_successful_poll") if diagnostics else None

    _attr_icon = "mdi:clock-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamLicenseBaseSensor(VeeamLicenseMixin, VeeamEntity, SensorEntity):
    """Base class for Veeam License sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamLicenseMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()


class VeeamLicenseStatusSensor(VeeamLicenseBaseSensor):
    """Sensor for Veeam License Status."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_status"
        self._attr_name = "Status"

    def _compute_native_value(self) -> str | None:
        license_info = self._license_info()
        return license_info.get("status") if license_info else None

    def _compute_icon(self) -> str:
        state = self.native_value
        if state and state.lower() == "valid":
            return "mdi:license"
        if state and state.lower() == "expired":
            return "mdi:license-off"
        return "mdi:license"

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The unprettified API value, for automations that match exactly."""
        data = self._license_info()
        return {"raw_value": data.get("status_raw") if data else None}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamLicenseEditionSensor(VeeamLicenseBaseSensor):
    """Sensor for Veeam License Edition."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_edition"
        self._attr_name = "Edition"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        license_info = self._license_info()
        return license_info.get("edition") if license_info else None

    _attr_icon = "mdi:certificate"

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The unprettified API value, for automations that match exactly."""
        data = self._license_info()
        return {"raw_value": data.get("edition_raw") if data else None}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamLicenseTypeSensor(VeeamLicenseBaseSensor):
    """Sensor for Veeam License Type."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_type"
        self._attr_name = "Type"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        license_info = self._license_info()
        return license_info.get("type") if license_info else None

    _attr_icon = "mdi:file-document"

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The unprettified API value, for automations that match exactly."""
        data = self._license_info()
        return {"raw_value": data.get("type_raw") if data else None}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamLicenseExpirationSensor(VeeamLicenseBaseSensor):
    """Sensor for Veeam License Expiration Date."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_expiration"
        self._attr_name = "Expiration Date"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    def _compute_native_value(self):
        license_info = self._license_info()
        return license_info.get("expiration_date") if license_info else None

    _attr_icon = "mdi:calendar-end"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamLicenseSupportExpirationSensor(VeeamLicenseBaseSensor):
    """Sensor for Veeam License Support Expiration Date."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_support_expiration"
        self._attr_name = "Support Expiration Date"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    def _compute_native_value(self):
        license_info = self._license_info()
        return license_info.get("support_expiration_date") if license_info else None

    _attr_icon = "mdi:calendar-clock"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamLicenseLicensedToSensor(VeeamLicenseBaseSensor):
    """Sensor for Veeam License Licensed To."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_licensed_to"
        self._attr_name = "Licensed To"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        license_info = self._license_info()
        return license_info.get("licensed_to") if license_info else None

    _attr_icon = "mdi:account"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamLicenseSupportIDSensor(VeeamLicenseBaseSensor):
    """Sensor for Veeam License Support ID."""

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_support_id"
        self._attr_name = "Support ID"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        license_info = self._license_info()
        return license_info.get("support_id") if license_info else None

    _attr_icon = "mdi:identifier"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamRepositoryBaseSensor(VeeamRepositoryMixin, VeeamEntity, SensorEntity):
    """Base class for Veeam Repository sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, repository_data):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamRepositoryMixin.__init__(self, coordinator, config_entry, repository_data)
        self._attr_device_info = self._device_info()


class VeeamRepositoryTypeSensor(VeeamRepositoryBaseSensor):
    """Sensor for Veeam Repository Type."""

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_type"
        self._attr_name = "Type"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        repo = self._repository()
        return repo.get("type", "unknown") if repo else None

    def _compute_icon(self) -> str:
        repo = self._repository()
        if not repo:
            return "mdi:database"

        repo_type = (repo.get("type") or "").lower()
        if "linux" in repo_type:
            return "mdi:linux"
        if "win" in repo_type:
            return "mdi:microsoft-windows"
        if "cloud" in repo_type or "azure" in repo_type or "aws" in repo_type:
            return "mdi:cloud"
        if "scale" in repo_type or "sobr" in repo_type:
            return "mdi:server-plus"
        return "mdi:database"

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The unprettified API value, for automations that match exactly."""
        data = self._repository()
        return {"raw_value": data.get("type_raw") if data else None}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamRepositoryDescriptionSensor(VeeamRepositoryBaseSensor):
    """Sensor for Veeam Repository Description."""

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_description"
        self._attr_name = "Description"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        repo = self._repository()
        return repo.get("description", "") if repo else None

    _attr_icon = "mdi:text"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamRepositoryCapacitySensor(VeeamRepositoryBaseSensor):
    """Sensor for Veeam Repository Total Capacity."""

    _needs_state = True

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_capacity"
        self._attr_name = "Capacity"
        self._attr_native_unit_of_measurement = "GB"
        self._attr_device_class = SensorDeviceClass.DATA_SIZE
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_suggested_display_precision = 2

    def _compute_native_value(self) -> float | None:
        repo = self._repository()
        if not repo:
            return None
        return repo.get("capacity_gb")

    _attr_icon = "mdi:harddisk"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamRepositoryFreeSpaceSensor(VeeamRepositoryBaseSensor):
    """Sensor for Veeam Repository Free Space."""

    _needs_state = True

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_free_space"
        self._attr_name = "Free Space"
        self._attr_native_unit_of_measurement = "GB"
        self._attr_device_class = SensorDeviceClass.DATA_SIZE
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_suggested_display_precision = 2

    def _compute_native_value(self) -> float | None:
        repo = self._repository()
        if not repo:
            return None
        return repo.get("free_gb")

    _attr_icon = "mdi:database-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamRepositoryUsedSpaceSensor(VeeamRepositoryBaseSensor):
    """Sensor for Veeam Repository Used Space."""

    _needs_state = True

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_used_space"
        self._attr_name = "Used Space"
        self._attr_native_unit_of_measurement = "GB"
        self._attr_device_class = SensorDeviceClass.DATA_SIZE
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_suggested_display_precision = 2

    def _compute_native_value(self) -> float | None:
        repo = self._repository()
        if not repo:
            return None
        return repo.get("used_space_gb")

    _attr_icon = "mdi:database-alert"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamRepositoryUsedSpacePercentSensor(VeeamRepositoryBaseSensor):
    """Sensor for Veeam Repository Used Space Percentage."""

    _needs_state = True

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = (
            f"{config_entry.entry_id}_repository_{self._repo_id}_used_space_percent"
        )
        self._attr_name = "Used Percentage"
        self._attr_native_unit_of_measurement = "%"
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_suggested_display_precision = 1

    def _compute_native_value(self) -> float | None:
        repo = self._repository()
        if not repo:
            return None
        capacity = repo.get("capacity_gb")
        used = repo.get("used_space_gb")
        if capacity and capacity > 0 and used is not None:
            return round((used / capacity) * 100, 1)
        return None

    def _compute_icon(self) -> str:
        value = self.native_value
        if value is None:
            return "mdi:percent"
        if value >= 90:
            return "mdi:alert-circle"
        if value >= 75:
            return "mdi:alert"
        return "mdi:chart-arc"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()


class VeeamRepositoryImmutabilityDaysSensor(VeeamRepositoryBaseSensor):
    """Sensor for Veeam Repository Immutability Days."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = (
            f"{config_entry.entry_id}_repository_{self._repo_id}_immutability_days"
        )
        self._attr_name = "Immutability Days"
        self._attr_native_unit_of_measurement = "days"

    def _compute_native_value(self) -> int | None:
        repo = self._repository()
        if not repo:
            return None
        return repo.get("immutability_days")

    _attr_icon = "mdi:calendar-lock"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamSOBRMixin:
    """Mixin providing shared SOBR-related functionality."""

    coordinator: Any

    def __init__(self, coordinator, config_entry, sobr_data):
        """Initialize the mixin."""
        self._config_entry = config_entry
        self._sobr_id = sobr_data.get("id")
        self._sobr_name = sobr_data.get("name", "Unknown SOBR")

    def _sobr(self) -> dict[str, Any] | None:
        """Get SOBR data from coordinator."""
        if not self.coordinator.data:
            return None
        for sobr in self.coordinator.data.get("sobrs", []):
            if sobr.get("id") == self._sobr_id:
                return sobr
        return None

    @property
    def available(self) -> bool:
        """Unavailable while the SOBR fetch fails or the SOBR is no longer reported."""
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "sobrs")
            and self._sobr() is not None
        )

    def _device_info(self) -> DeviceInfo:
        """Return device info for this SOBR."""
        return sobr_device_info(self._sobr_id, self._sobr_name)


class VeeamSOBRBaseSensor(VeeamSOBRMixin, VeeamEntity, SensorEntity):
    """Base class for Veeam SOBR sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, sobr_data):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamSOBRMixin.__init__(self, coordinator, config_entry, sobr_data)
        self._attr_device_info = self._device_info()


class VeeamSOBRDescriptionSensor(VeeamSOBRBaseSensor):
    """Sensor for Veeam SOBR Description."""

    def __init__(self, coordinator, config_entry, sobr_data):
        super().__init__(coordinator, config_entry, sobr_data)
        self._attr_unique_id = f"{config_entry.entry_id}_sobr_{self._sobr_id}_description"
        self._attr_name = "Description"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> str | None:
        sobr = self._sobr()
        return sobr.get("description", "") if sobr else None

    _attr_icon = "mdi:information"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamSOBRExtentCountSensor(VeeamSOBRBaseSensor):
    """Sensor for Veeam SOBR Extent Count."""

    def __init__(self, coordinator, config_entry, sobr_data):
        super().__init__(coordinator, config_entry, sobr_data)
        self._attr_unique_id = f"{config_entry.entry_id}_sobr_{self._sobr_id}_extent_count"
        self._attr_name = "Extent Count"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _compute_native_value(self) -> int | None:
        sobr = self._sobr()
        if not sobr:
            return None
        extents = sobr.get("extents", [])
        return len(extents)

    _attr_icon = "mdi:counter"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


# ===========================
# HIGH AVAILABILITY CLUSTER (device per config entry)
#
# Only present on API 1.3-rev2 (VBR 13.1) and newer, and only when the server is actually
# clustered. Node roles come from Patroni: Leader, Replica, StandbyLeader, SyncStandby.
# ===========================


class VeeamHAClusterMixin:
    """Mixin providing shared HA cluster functionality."""

    coordinator: Any

    def __init__(self, coordinator, config_entry):
        """Initialize the mixin."""
        self._config_entry = config_entry

    def _cluster(self) -> dict[str, Any] | None:
        """Get HA cluster data from coordinator data."""
        return self.coordinator.data.get("ha_cluster") if self.coordinator.data else None

    def _node(self, which: str) -> dict[str, Any] | None:
        """Get one cluster node ("primary" or "secondary")."""
        cluster = self._cluster()
        return cluster.get(which) if cluster else None

    @property
    def available(self) -> bool:
        """A cluster that stops being reported should not keep showing stale values."""
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "ha_cluster")
            and self._cluster() is not None
        )

    def _device_info(self) -> DeviceInfo:
        """Return device info for the HA cluster."""
        return ha_cluster_device_info(self._config_entry, self.coordinator.data)


class VeeamHAClusterBaseSensor(VeeamHAClusterMixin, VeeamEntity, SensorEntity):
    """Base class for HA cluster sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamHAClusterMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()


class VeeamHAClusterLastOnlineSensor(VeeamHAClusterBaseSensor):
    """Sensor for when the cluster was last online."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_last_online"
        self._attr_name = "Last Online"

    def _compute_native_value(self):
        cluster = self._cluster()
        return cluster.get("last_online_time") if cluster else None

    _attr_icon = "mdi:clock-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


class VeeamHAClusterEndpointSensor(VeeamHAClusterBaseSensor):
    """Sensor for the cluster endpoint."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_endpoint"
        self._attr_name = "Cluster Endpoint"

    def _compute_native_value(self) -> str | None:
        cluster = self._cluster()
        return cluster.get("cluster_endpoint") if cluster else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        cluster = self._cluster() or {}
        return {
            "dns_name": cluster.get("cluster_dns_name"),
            "cross_subnet_mode": cluster.get("is_cross_subnet_mode"),
            "endpoint_migration_in_progress": cluster.get("is_endpoint_migration_in_progress"),
        }

    _attr_icon = "mdi:ip-network"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamHAClusterNodeSensorBase(VeeamHAClusterBaseSensor):
    """Base class for a sensor reporting on one cluster node."""

    def __init__(self, coordinator, config_entry, node_key, node_label):
        super().__init__(coordinator, config_entry)
        self._node_key = node_key
        self._node_label = node_label

    def _node_data(self) -> dict[str, Any] | None:
        return self._node(self._node_key)

    @property
    def available(self) -> bool:
        return CoordinatorEntity.available.fget(self) and self._node_data() is not None


class VeeamHAClusterNodeStateSensor(VeeamHAClusterNodeSensorBase):
    """Sensor for a node's replication state."""

    def __init__(self, coordinator, config_entry, node_key, node_label):
        super().__init__(coordinator, config_entry, node_key, node_label)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_{node_key}_state"
        self._attr_name = f"{node_label} Node State"

    def _compute_native_value(self) -> str | None:
        node = self._node_data()
        return node.get("state") if node else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        node = self._node_data() or {}
        return {
            "name": node.get("name"),
            "role": node.get("role"),
            "ip_address": node.get("ip_address"),
            "fqdn": node.get("fqdn"),
            "timeline": node.get("timeline"),
            "external_endpoint": node.get("external_endpoint"),
        }

    def _compute_icon(self) -> str:
        state = (self.native_value or "").lower()
        if state in ("running", "streaming"):
            return "mdi:database-check"
        if state in ("crashed", "initdbfailed", "restartfailed", "startfailed", "stopfailed"):
            return "mdi:database-alert"
        if state == "stopped":
            return "mdi:database-off"
        return "mdi:database-clock"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamHAClusterNodeRoleSensor(VeeamHAClusterNodeSensorBase):
    """Sensor for a node's cluster role."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, node_key, node_label):
        super().__init__(coordinator, config_entry, node_key, node_label)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_{node_key}_role"
        self._attr_name = f"{node_label} Node Role"

    def _compute_native_value(self) -> str | None:
        node = self._node_data()
        return node.get("role") if node else None

    def _compute_icon(self) -> str:
        leader = (self.native_value or "").lower() == "leader"
        return "mdi:crown" if leader else "mdi:account-group"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()


class VeeamHAClusterNodeLagSensor(VeeamHAClusterNodeSensorBase):
    """Sensor for a node's replication lag."""

    _attr_native_unit_of_measurement = "MB"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry, node_key, node_label):
        super().__init__(coordinator, config_entry, node_key, node_label)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_{node_key}_lag"
        self._attr_name = f"{node_label} Node Lag"

    def _compute_native_value(self) -> int | float | None:
        node = self._node_data()
        lag = node.get("lag_mb") if node else None
        return lag if isinstance(lag, (int, float)) else None

    _attr_icon = "mdi:timer-sand"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()


# ===========================
# LICENSE USAGE (instance-based licensing)
#
# Only created when the server reports an instanceLicenseSummary. Socket and capacity
# licenses count different units, so instance sensors would be meaningless for them.
# ===========================


class VeeamLicenseInstancesLicensedSensor(VeeamLicenseBaseSensor):
    """Sensor for the number of licensed instances."""

    _attr_native_unit_of_measurement = "instances"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_instances_licensed"
        self._attr_name = "Instances Licensed"

    def _compute_native_value(self):
        license_info = self._license_info()
        return license_info.get("instances_licensed") if license_info else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        license_info = self._license_info() or {}
        return {
            "package": license_info.get("package"),
            "new_instances": license_info.get("instances_new"),
            "rental_instances": license_info.get("instances_rental"),
        }

    _attr_icon = "mdi:counter"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamLicenseInstancesUsedSensor(VeeamLicenseBaseSensor):
    """Sensor for the number of licensed instances in use."""

    _attr_native_unit_of_measurement = "instances"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_instances_used"
        self._attr_name = "Instances Used"

    def _compute_native_value(self):
        license_info = self._license_info()
        return license_info.get("instances_used") if license_info else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """The per-type breakdown, which is small and stable.

        The full workload list is deliberately not exposed: a large estate has thousands of
        entries, and state attributes are recorded on every update.
        """
        license_info = self._license_info() or {}
        attributes: dict[str, Any] = {
            "protected_workloads": license_info.get("instance_workload_count"),
        }
        for item in license_info.get("instance_objects") or []:
            name = (item.get("type") or "unknown").lower().replace(" ", "_")
            attributes[name] = item.get("used")
        return attributes

    _attr_icon = "mdi:counter"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamLicenseInstancesUsedPercentSensor(VeeamLicenseBaseSensor):
    """Sensor for how much of the instance licence is consumed."""

    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_instances_used_percent"
        self._attr_name = "Instances Used Percentage"

    def _compute_native_value(self):
        license_info = self._license_info()
        return license_info.get("instances_used_percent") if license_info else None

    def _compute_icon(self) -> str:
        value = self.native_value
        if value is None:
            return "mdi:gauge"
        if value >= 90:
            return "mdi:gauge-full"
        if value >= 70:
            return "mdi:gauge-low"
        return "mdi:gauge"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()


# ===========================
# BACKUP PROXIES (device per proxy)
#
# get_all_proxies_states carries both the configuration and the live state, so one call feeds
# every entity here.
# ===========================


class VeeamProxyMixin:
    """Mixin providing shared proxy functionality."""

    coordinator: Any

    def __init__(self, coordinator, config_entry, proxy_data):
        """Initialize the mixin."""
        self._config_entry = config_entry
        self._proxy_id = proxy_data.get("id")
        self._proxy_name = proxy_data.get("name", "Unknown")

    def _proxy(self) -> dict[str, Any] | None:
        """Get this proxy from coordinator data."""
        if not self.coordinator.data:
            return None
        for proxy in self.coordinator.data.get("proxies", []):
            if proxy.get("id") == self._proxy_id:
                return proxy
        return None

    @property
    def available(self) -> bool:
        """A proxy removed from the server should not keep reporting."""
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "proxies")
            and self._proxy() is not None
        )

    def _device_info(self) -> DeviceInfo:
        """Return device info for this proxy."""
        return proxy_device_info(self._proxy_id, self._proxy_name)


class VeeamProxyBaseSensor(VeeamProxyMixin, VeeamEntity, SensorEntity):
    """Base class for proxy sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, proxy_data):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamProxyMixin.__init__(self, coordinator, config_entry, proxy_data)
        self._attr_device_info = self._device_info()


class VeeamProxyTypeSensor(VeeamProxyBaseSensor):
    """Sensor for the proxy type."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, proxy_data):
        super().__init__(coordinator, config_entry, proxy_data)
        self._attr_unique_id = f"{config_entry.entry_id}_proxy_{self._proxy_id}_type"
        self._attr_name = "Type"

    def _compute_native_value(self) -> str | None:
        proxy = self._proxy()
        return proxy.get("type") if proxy else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        proxy = self._proxy() or {}
        return {
            "raw_value": proxy.get("type_raw"),
            "host": proxy.get("host_name"),
            "description": proxy.get("description"),
        }

    _attr_icon = "mdi:transit-connection-variant"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


# ===========================
# WAN ACCELERATORS (device per accelerator)
#
# There is no states endpoint for these, so this is configuration only.
# ===========================


class VeeamWanAcceleratorMixin:
    """Mixin providing shared WAN accelerator functionality."""

    coordinator: Any

    def __init__(self, coordinator, config_entry, accelerator_data):
        """Initialize the mixin."""
        self._config_entry = config_entry
        self._wan_id = accelerator_data.get("id")
        self._wan_name = accelerator_data.get("name", "Unknown")

    def _accelerator(self) -> dict[str, Any] | None:
        if not self.coordinator.data:
            return None
        for accelerator in self.coordinator.data.get("wan_accelerators", []):
            if accelerator.get("id") == self._wan_id:
                return accelerator
        return None

    @property
    def available(self) -> bool:
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "wan_accelerators")
            and self._accelerator() is not None
        )

    def _device_info(self) -> DeviceInfo:
        """Return device info for this WAN accelerator."""
        return wan_device_info(self._wan_id, self._wan_name)


class VeeamWanAcceleratorCacheSensor(VeeamWanAcceleratorMixin, VeeamEntity, SensorEntity):
    """Sensor for the configured cache size."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry, accelerator_data):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamWanAcceleratorMixin.__init__(self, coordinator, config_entry, accelerator_data)
        self._attr_device_info = self._device_info()
        self._attr_unique_id = f"{config_entry.entry_id}_wan_{self._wan_id}_cache_size"
        self._attr_name = "Cache Size"

    def _compute_native_value(self):
        accelerator = self._accelerator()
        return accelerator.get("cache_size") if accelerator else None

    def _compute_native_unit_of_measurement(self) -> str | None:
        """Veeam reports the unit alongside the number rather than fixing it."""
        accelerator = self._accelerator() or {}
        unit = accelerator.get("cache_size_unit")
        # Home Assistant expects the symbol, and Veeam spells it out
        return {"TB": "TB", "GB": "GB", "MB": "MB"}.get(unit, unit)

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        accelerator = self._accelerator() or {}
        return {
            "cache_folder": accelerator.get("cache_folder"),
            "traffic_port": accelerator.get("traffic_port"),
            "streams": accelerator.get("streams_count"),
            "high_bandwidth_mode": accelerator.get("high_bandwidth_mode"),
            "description": accelerator.get("description"),
        }

    _attr_icon = "mdi:database-clock"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_native_unit_of_measurement = self._compute_native_unit_of_measurement()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


# ===========================
# SECURITY SENSORS (one device per server)
# ===========================


class VeeamSecurityMixin:
    """Shared by the Security device's entities; ``endpoint`` is the data key each reads."""

    coordinator: Any
    endpoint = "malware_events"

    def __init__(self, coordinator, config_entry):
        self._config_entry = config_entry

    def _security(self) -> dict[str, Any] | None:
        return self.coordinator.data.get(self.endpoint) if self.coordinator.data else None

    @property
    def available(self) -> bool:
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, self.endpoint)
            and self._security() is not None
        )

    def _device_info(self) -> DeviceInfo:
        return security_device_info(self._config_entry, self.coordinator.data)


class VeeamSecurityBaseSensor(VeeamSecurityMixin, VeeamEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamSecurityMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()


class VeeamLastMalwareEventSensor(VeeamSecurityBaseSensor):
    """When the latest malware event was detected, with what it was about."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_security_last_malware_event"
        self._attr_name = "Last Malware Event"

    def _event(self) -> dict[str, Any] | None:
        return (self._security() or {}).get("last_event")

    def _compute_native_value(self):
        event = self._event()
        return event.get("detection_time") if event else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        event = self._event() or {}
        creation_time = event.get("creation_time")
        return {
            "event_id": event.get("id"),
            "type": event.get("type"),
            "severity": event.get("severity"),
            "state": event.get("state"),
            "source": event.get("source"),
            "machine": event.get("machine"),
            "details": event.get("details"),
            "engine": event.get("engine"),
            "created_by": event.get("created_by"),
            "creation_time": creation_time.isoformat() if creation_time else None,
        }

    _attr_icon = "mdi:shield-bug"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamRecentMalwareEventsSensor(VeeamSecurityBaseSensor):
    """How many malware events the last 24 hours brought, by severity in the attributes."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:shield-alert-outline"

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_security_malware_events_24h"
        self._attr_name = "Malware Events (24h)"

    def _compute_native_value(self) -> int | None:
        security = self._security()
        return security.get("recent_count") if security else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        return {"by_severity": (self._security() or {}).get("recent_by_severity") or {}}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamMalwareObjectsSensor(VeeamSecurityBaseSensor):
    """How many backed-up objects are currently marked Infected, or Suspicious (1.3-rev2)."""

    endpoint = "malware_objects"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry, severity: str, name: str):
        super().__init__(coordinator, config_entry)
        self._severity = severity
        self._attr_unique_id = f"{config_entry.entry_id}_security_{severity}_objects"
        self._attr_name = name

    def _compute_native_value(self) -> int | None:
        security = self._security()
        return security.get(self._severity) if security else None

    def _compute_icon(self) -> str:
        return "mdi:biohazard" if self._severity == "infected" else "mdi:shield-search"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()


class VeeamPendingApprovalsSensor(VeeamSecurityBaseSensor):
    """How many four-eyes approval requests await a decision (1.3-rev3)."""

    endpoint = "approval_events"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_security_pending_approvals"
        self._attr_name = "Pending Approvals"

    def _compute_native_value(self) -> int | None:
        approvals = self._security()
        return approvals.get("pending") if approvals else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        return {"requests": (self._security() or {}).get("requests") or []}

    def _compute_icon(self) -> str:
        return "mdi:account-clock" if self.native_value else "mdi:account-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamLastApplianceEventSensor(VeeamSecurityBaseSensor):
    """When the latest Veeam Software Appliance event was raised (1.3-rev3)."""

    endpoint = "appliance_events"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:server-security"

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_security_last_appliance_event"
        self._attr_name = "Last Appliance Event"

    def _event(self) -> dict[str, Any] | None:
        return (self._security() or {}).get("last_event")

    def _compute_native_value(self):
        event = self._event()
        return event.get("creation_time") if event else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        event = self._event() or {}
        return {
            "event_id": event.get("id"),
            "name": event.get("name"),
            "description": event.get("description"),
            "severity": event.get("severity"),
            "created_by": event.get("created_by"),
            "received_time": received.isoformat()
            if (received := event.get("received_time"))
            else None,
        }

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamRecentApplianceEventsSensor(VeeamSecurityBaseSensor):
    """How many appliance events the last 24 hours brought, by severity (1.3-rev3)."""

    endpoint = "appliance_events"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:server-security"

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_security_appliance_events_24h"
        self._attr_name = "Appliance Events (24h)"

    def _compute_native_value(self) -> int | None:
        events = self._security()
        return events.get("recent_count") if events else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        return {"by_severity": (self._security() or {}).get("recent_by_severity") or {}}

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


# ===========================
# MOVE/COPY SESSIONS AWAITING ACTION (server device, 1.3-rev2)
# ===========================


class VeeamMoveCopySessionsSensor(VeeamServerBaseSensor):
    """How many backup moves or copies are waiting for a decision, and which.

    Settle one with the ``veeam_br.manage_move_copy_session`` action and a session ID from
    the ``sessions`` attribute.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_move_copy_sessions"
        self._attr_name = "Move/Copy Sessions Awaiting Action"

    def _sessions(self) -> dict[str, Any] | None:
        return self.coordinator.data.get("move_copy_sessions") if self.coordinator.data else None

    @property
    def available(self) -> bool:
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "move_copy_sessions")
            and self._sessions() is not None
        )

    def _compute_native_value(self) -> int | None:
        sessions = self._sessions()
        return sessions.get("count") if sessions else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        return {"sessions": (self._sessions() or {}).get("sessions") or []}

    def _compute_icon(self) -> str:
        return "mdi:swap-horizontal-circle" if self.native_value else "mdi:swap-horizontal"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


# ===========================
# RECOVERY APPLIANCES (server device, 1.3-rev2)
# ===========================


class VeeamRecoveryAppliancesSensor(VeeamServerBaseSensor):
    """How many agent recovery appliances are connected, with every known one listed."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_recovery_appliances"
        self._attr_name = "Recovery Appliances Connected"

    def _appliances(self) -> dict[str, Any] | None:
        return self.coordinator.data.get("recovery_appliances") if self.coordinator.data else None

    @property
    def available(self) -> bool:
        return (
            CoordinatorEntity.available.fget(self)
            and endpoint_ok(self.coordinator.data, "recovery_appliances")
            and self._appliances() is not None
        )

    def _compute_native_value(self) -> int | None:
        appliances = self._appliances()
        return appliances.get("connected") if appliances else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        appliances = self._appliances() or {}
        return {
            "disconnected": appliances.get("disconnected"),
            "unverified": appliances.get("unverified"),
            "appliances": appliances.get("appliances") or [],
        }

    _attr_icon = "mdi:lifebuoy"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


# ===========================
# SECURITY & COMPLIANCE ANALYZER (security device, every revision)
# ===========================


class VeeamBestPracticeViolationsSensor(VeeamSecurityBaseSensor):
    """How many best practices the analyzer found violated, and which."""

    endpoint = "security_analyzer"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_security_best_practice_violations"
        self._attr_name = "Best Practice Violations"

    def _compute_native_value(self) -> int | None:
        analyzer = self._security()
        return analyzer.get("violations") if analyzer else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        analyzer = self._security() or {}
        return {
            "violating": analyzer.get("violating") or [],
            "by_status": analyzer.get("counts") or {},
            "by_group": analyzer.get("violations_by_group") or {},
        }

    def _compute_icon(self) -> str:
        return "mdi:shield-alert" if self.native_value else "mdi:shield-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamLastAnalyzerRunSensor(VeeamSecurityBaseSensor):
    """When the Security & Compliance Analyzer last finished, or started if still running."""

    endpoint = "security_analyzer"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clipboard-check-outline"

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_security_last_analyzer_run"
        self._attr_name = "Last Analyzer Run"

    def _last_run(self) -> dict[str, Any] | None:
        return (self._security() or {}).get("last_run")

    def _compute_native_value(self):
        last_run = self._last_run()
        if not last_run:
            return None
        return last_run.get("ended") or last_run.get("started")

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        return last_run_attributes(self._last_run())

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_native_value = self._compute_native_value()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()
