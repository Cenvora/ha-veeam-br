"""Binary sensors for Veeam Backup & Replication.

These live in their own platform rather than alongside the sensors on purpose. Home Assistant
derives an entity domain from the platform that creates it, so a BinarySensorEntity added by the
sensor platform lands in the sensor domain — where the binary-sensor device class wording never
applies and every state displays as a raw "on"/"off". In the binary_sensor domain the same
entities read as Connected/Disconnected, OK/Problem and Running/Not running.

Entities that existed under the sensor domain are removed as their replacements are created, so
one upgrade moves them rather than leaving two of everything.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    FEATURE_HA_CLUSTER,
    FEATURE_LICENSE,
    FEATURE_PROXY_STATES,
    FEATURE_REPOSITORIES,
    FEATURE_SERVICE,
    check_api_feature_availability,
    configured_api_version,
)
from .entity import VeeamEntity, server_device_info
from .pruning import forget_missing, reported_ids
from .sensor import (
    VeeamHAClusterMixin,
    VeeamLicenseMixin,
    VeeamProxyMixin,
    VeeamRepositoryMixin,
    VeeamSecurityMixin,
)

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 1


def _drop_superseded_sensor_entities(hass: HomeAssistant, entry: ConfigEntry, entities) -> None:
    """Remove the sensor-domain entities these binary sensors replace.

    Matching is by unique ID, which is unchanged — only the domain moves. Without this an
    upgrade would leave the old sensor.* entities behind as unavailable strays, since nothing
    provides them any more.
    """
    registry = er.async_get(hass)
    unique_ids = {entity.unique_id for entity in entities if entity.unique_id}

    for existing in list(er.async_entries_for_config_entry(registry, entry.entry_id)):
        if existing.domain != "sensor" or existing.unique_id not in unique_ids:
            continue
        _LOGGER.info(
            "Replacing %s with its binary_sensor equivalent; update any automation or "
            "dashboard that referenced it",
            existing.entity_id,
        )
        registry.async_remove(existing.entity_id)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Veeam binary sensors."""
    coordinator = entry.runtime_data["coordinator"]

    added_repository_ids: set[str] = set()
    added_proxy_ids: set[str] = set()
    server_added = False
    license_added = False
    ha_cluster_added = False
    malware_detected_added = False
    best_practices_added = False
    approval_pending_added = False

    @callback
    def _sync_entities() -> None:
        nonlocal server_added
        nonlocal license_added
        nonlocal ha_cluster_added
        nonlocal malware_detected_added
        nonlocal best_practices_added
        nonlocal approval_pending_added

        if not coordinator.data:
            return

        api_version = configured_api_version(entry)
        new_entities: list[BinarySensorEntity] = []

        if check_api_feature_availability(api_version, FEATURE_REPOSITORIES):
            for repository in coordinator.data.get("repositories", []):
                repo_id = repository.get("id")
                if not repo_id or repo_id in added_repository_ids:
                    continue

                new_entities.extend(
                    [
                        VeeamRepositoryOnlineStatusSensor(coordinator, entry, repository),
                        VeeamRepositoryOutOfDateSensor(coordinator, entry, repository),
                        VeeamRepositoryImmutableSensor(coordinator, entry, repository),
                        VeeamRepositoryAccessibleSensor(coordinator, entry, repository),
                        VeeamRepositoryCapacityWarningSensor(coordinator, entry, repository),
                        VeeamRepositoryCapacityCriticalSensor(coordinator, entry, repository),
                    ]
                )
                added_repository_ids.add(repo_id)

        # All three of these read fields that only the proxy states endpoint returns, and
        # that endpoint arrived in 1.3-rev0 — on an older server they would be permanently
        # unknown, so the entities are not created at all (issue #104).
        if check_api_feature_availability(api_version, FEATURE_PROXY_STATES):
            for proxy in coordinator.data.get("proxies", []):
                proxy_id = proxy.get("id")
                if not proxy_id or proxy_id in added_proxy_ids:
                    continue

                new_entities.extend(
                    [
                        VeeamProxyOnlineSensor(coordinator, entry, proxy),
                        VeeamProxyEnabledSensor(coordinator, entry, proxy),
                        VeeamProxyOutOfDateSensor(coordinator, entry, proxy),
                    ]
                )
                added_proxy_ids.add(proxy_id)

        if (
            not server_added
            and coordinator.data.get("server_info")
            and check_api_feature_availability(api_version, FEATURE_SERVICE)
        ):
            new_entities.extend(
                [
                    VeeamServerHealthOkSensor(coordinator, entry),
                    VeeamServerConnectedSensor(coordinator, entry),
                ]
            )
            server_added = True

        if (
            not license_added
            and coordinator.data.get("license_info")
            and check_api_feature_availability(api_version, FEATURE_LICENSE)
        ):
            new_entities.extend(
                [
                    VeeamLicenseAutoUpdateSensor(coordinator, entry),
                    VeeamLicenseCloudConnectSensor(coordinator, entry),
                ]
            )
            license_added = True

        if (
            not ha_cluster_added
            and coordinator.data.get("ha_cluster")
            and check_api_feature_availability(api_version, FEATURE_HA_CLUSTER)
        ):
            new_entities.extend(
                [
                    VeeamHAClusterOnlineSensor(coordinator, entry),
                    VeeamHAClusterFailoverInProgressSensor(coordinator, entry),
                    VeeamHAClusterMaintenanceSensor(coordinator, entry),
                ]
            )
            ha_cluster_added = True

        # Detected objects are 1.3-rev2 only: None on older revisions
        if not malware_detected_added and coordinator.data.get("malware_objects") is not None:
            new_entities.append(VeeamMalwareDetectedSensor(coordinator, entry))
            malware_detected_added = True
        if not best_practices_added and coordinator.data.get("security_analyzer") is not None:
            new_entities.append(VeeamBestPracticesSensor(coordinator, entry))
            best_practices_added = True
        # 1.3-rev3, for an account the server lets ask: None otherwise
        if not approval_pending_added and coordinator.data.get("approval_events") is not None:
            new_entities.append(VeeamApprovalPendingSensor(coordinator, entry))
            approval_pending_added = True

        if new_entities:
            _drop_superseded_sensor_entities(hass, entry, new_entities)
            _LOGGER.debug("Adding %d Veeam binary sensors", len(new_entities))
            async_add_entities(new_entities)

        # Removal itself is the shared sweep's job (pruning.py). Forgetting what it removed
        # is what lets these come back: without it an object that vanished for one poll
        # never regained its binary sensors until Home Assistant restarted.
        forget_missing(added_repository_ids, reported_ids(coordinator.data, "repositories"))
        forget_missing(added_proxy_ids, reported_ids(coordinator.data, "proxies"))

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class VeeamServerBinarySensorBase(VeeamEntity, BinarySensorEntity):
    """Base class for Veeam Server binary sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._attr_device_info = self._device_info()

    def _server_info(self) -> dict[str, Any] | None:
        return self.coordinator.data.get("server_info") if self.coordinator.data else None

    @property
    def available(self) -> bool:
        """Always available: these report the connection, so a failed poll is "off".

        CoordinatorEntity would mark them unavailable whenever an update fails, which is
        exactly when they have something to say — so they could never read "off".
        """
        return True

    def _device_info(self) -> DeviceInfo:
        """Return device info for the Veeam server."""
        return server_device_info(self._config_entry, self.coordinator.data)


class VeeamLicenseBinarySensorBase(VeeamLicenseMixin, VeeamEntity, BinarySensorEntity):
    """Base class for Veeam License binary sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamLicenseMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()


class VeeamRepositoryBinarySensorBase(VeeamRepositoryMixin, VeeamEntity, BinarySensorEntity):
    """Base class for Veeam Repository binary sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, repository_data):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamRepositoryMixin.__init__(self, coordinator, config_entry, repository_data)
        self._attr_device_info = self._device_info()

    def _get_free_space_percent(self) -> float | None:
        """Calculate free space percentage for the repository.

        Free space is calculated as (capacity - used) / capacity * 100
        to get the actual available space percentage.
        """
        repo = self._repository()
        if not repo:
            return None
        capacity = repo.get("capacity_gb")
        used = repo.get("used_space_gb")
        if capacity and capacity > 0 and used is not None:
            free = capacity - used
            return (free / capacity) * 100
        return None


class VeeamHAClusterBinarySensorBase(VeeamHAClusterMixin, VeeamEntity, BinarySensorEntity):
    """Base class for HA cluster binary sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamHAClusterMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()


class VeeamProxyBinarySensorBase(VeeamProxyMixin, VeeamEntity, BinarySensorEntity):
    """Base class for proxy binary sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, proxy_data):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamProxyMixin.__init__(self, coordinator, config_entry, proxy_data)
        self._attr_device_info = self._device_info()


class VeeamServerHealthOkSensor(VeeamServerBinarySensorBase):
    """Binary sensor for Veeam Server Health."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_health_ok"
        self._attr_name = "Health OK"

    def _compute_is_on(self) -> bool | None:
        """Healthy when the last poll worked and every endpoint answered in it."""
        if not self.coordinator.last_update_success:
            return False
        diagnostics = (self.coordinator.data or {}).get("diagnostics") or {}
        return bool(diagnostics.get("health_ok", True))

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        """Which endpoints failed, so "off" says where to look."""
        diagnostics = (self.coordinator.data or {}).get("diagnostics") or {}
        return {"failed_endpoints": diagnostics.get("failed_endpoints") or []}

    def _compute_icon(self) -> str:
        return "mdi:heart-pulse" if self.is_on else "mdi:heart-off"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamServerConnectedSensor(VeeamServerBinarySensorBase):
    """Binary sensor for Veeam Server Connection Status."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_server_connected"
        self._attr_name = "Connected"

    def _compute_is_on(self) -> bool | None:
        # Connection status reflects the current update status
        return self.coordinator.last_update_success

    def _compute_icon(self) -> str:
        return "mdi:lan-connect" if self.is_on else "mdi:lan-disconnect"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


# ===========================
# LICENSE SENSORS (single device)
# ===========================


class VeeamLicenseAutoUpdateSensor(VeeamLicenseBinarySensorBase):
    """Binary sensor for Veeam License Auto Update."""

    _attr_device_class = BinarySensorDeviceClass.UPDATE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_auto_update"
        self._attr_name = "Auto Update Enabled"

    def _compute_is_on(self) -> bool | None:
        license_info = self._license_info()
        if not license_info:
            return None
        value = license_info.get("auto_update_enabled")
        if value is None:
            return None
        return bool(value)

    _attr_icon = "mdi:update"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()


class VeeamLicenseCloudConnectSensor(VeeamLicenseBinarySensorBase):
    """Binary sensor for Veeam License Cloud Connect."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_license_cloud_connect"
        self._attr_name = "Cloud Connect Enabled"

    def _compute_is_on(self) -> bool | None:
        license_info = self._license_info()
        if not license_info:
            return None
        cloud_connect = license_info.get("cloud_connect")
        if cloud_connect is None:
            return None
        # cloud_connect is an enum string (e.g., "Enabled", "Disabled"), not a boolean
        return str(cloud_connect).lower() == "enabled"

    def _compute_icon(self) -> str:
        return "mdi:cloud-check" if self.is_on else "mdi:cloud-off"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


# ===========================
# REPOSITORY SENSORS (device per repository)
# ===========================


class VeeamRepositoryOnlineStatusSensor(VeeamRepositoryBinarySensorBase):
    """Binary sensor for Veeam Repository Online Status."""

    _needs_state = True

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_online"
        self._attr_name = "Online"

    def _compute_is_on(self) -> bool | None:
        repo = self._repository()
        if not repo:
            return None
        value = repo.get("is_online")
        if value is None:
            return None
        return bool(value)

    def _compute_icon(self) -> str:
        return "mdi:check-network" if self.is_on else "mdi:close-network"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


class VeeamRepositoryOutOfDateSensor(VeeamRepositoryBinarySensorBase):
    """Binary sensor for Veeam Repository Out of Date Status."""

    _needs_state = True

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_out_of_date"
        self._attr_name = "Out of Date"

    def _compute_is_on(self) -> bool | None:
        repo = self._repository()
        if not repo:
            return None
        value = repo.get("is_out_of_date")
        if value is None:
            return None
        return bool(value)

    def _compute_icon(self) -> str:
        return "mdi:alert-octagon" if self.is_on else "mdi:check-decagram"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


class VeeamRepositoryImmutableSensor(VeeamRepositoryBinarySensorBase):
    """Binary sensor for Veeam Repository Immutability."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_immutable"
        self._attr_name = "Immutable"

    def _compute_is_on(self) -> bool | None:
        repo = self._repository()
        if not repo:
            return None
        value = repo.get("is_immutable")
        if value is None:
            return None
        return bool(value)

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        # RepositorySettings or RetentionSettings; reported from API 1.3-rev3 (VBR 13.2)
        mode = (self._repository() or {}).get("immutability_mode")
        return {"immutability_mode": mode} if mode else {}

    def _compute_icon(self) -> str:
        return "mdi:lock" if self.is_on else "mdi:lock-open"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamRepositoryAccessibleSensor(VeeamRepositoryBinarySensorBase):
    """Binary sensor for Veeam Repository Accessible status."""

    _needs_state = True

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = f"{config_entry.entry_id}_repository_{self._repo_id}_accessible"
        self._attr_name = "Accessible"

    def _compute_is_on(self) -> bool | None:
        repo = self._repository()
        if not repo:
            return None
        value = repo.get("is_accessible")
        if value is None:
            return None
        return bool(value)

    def _compute_icon(self) -> str:
        return "mdi:folder-open" if self.is_on else "mdi:folder-lock"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


class VeeamRepositoryCapacityWarningSensor(VeeamRepositoryBinarySensorBase):
    """Binary sensor for Veeam Repository Capacity Warning (< 15% free)."""

    _needs_state = True

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = (
            f"{config_entry.entry_id}_repository_{self._repo_id}_capacity_warning"
        )
        self._attr_name = "Capacity Warning"

    def _compute_is_on(self) -> bool | None:
        free_percent = self._get_free_space_percent()
        if free_percent is None:
            return None
        return free_percent < 15

    def _compute_icon(self) -> str:
        return "mdi:alert" if self.is_on else "mdi:check-circle"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


class VeeamRepositoryCapacityCriticalSensor(VeeamRepositoryBinarySensorBase):
    """Binary sensor for Veeam Repository Capacity Critical (< 5% free)."""

    _needs_state = True

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, config_entry, repository_data):
        super().__init__(coordinator, config_entry, repository_data)
        self._attr_unique_id = (
            f"{config_entry.entry_id}_repository_{self._repo_id}_capacity_critical"
        )
        self._attr_name = "Capacity Critical"

    def _compute_is_on(self) -> bool | None:
        free_percent = self._get_free_space_percent()
        if free_percent is None:
            return None
        return free_percent < 5

    def _compute_icon(self) -> str:
        return "mdi:alert-circle" if self.is_on else "mdi:check-circle"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


# ===========================
# SOBR SENSORS (device per SOBR)
# ===========================


class VeeamHAClusterOnlineSensor(VeeamHAClusterBinarySensorBase):
    """Binary sensor for whether the HA cluster is online."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_online"
        self._attr_name = "Online"

    def _compute_is_on(self) -> bool | None:
        cluster = self._cluster()
        return cluster.get("is_online") if cluster else None

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()


class VeeamHAClusterFailoverInProgressSensor(VeeamHAClusterBinarySensorBase):
    """Binary sensor for an in-progress failover."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_failover_in_progress"
        self._attr_name = "Failover In Progress"

    def _compute_is_on(self) -> bool | None:
        cluster = self._cluster()
        return cluster.get("is_failover_in_progress") if cluster else None

    def _compute_icon(self) -> str:
        return "mdi:swap-horizontal-bold" if self.is_on else "mdi:swap-horizontal"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


class VeeamHAClusterMaintenanceSensor(VeeamHAClusterBinarySensorBase):
    """Binary sensor for cluster maintenance mode."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry):
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_ha_cluster_maintenance"
        self._attr_name = "Maintenance In Progress"

    def _compute_is_on(self) -> bool | None:
        cluster = self._cluster()
        return cluster.get("is_maintenance_in_progress") if cluster else None

    def _compute_icon(self) -> str:
        return "mdi:wrench-clock" if self.is_on else "mdi:wrench"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


class VeeamProxyOnlineSensor(VeeamProxyBinarySensorBase):
    """Binary sensor for whether a proxy is online."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, config_entry, proxy_data):
        super().__init__(coordinator, config_entry, proxy_data)
        self._attr_unique_id = f"{config_entry.entry_id}_proxy_{self._proxy_id}_online"
        self._attr_name = "Online"

    def _compute_is_on(self) -> bool | None:
        proxy = self._proxy()
        return proxy.get("is_online") if proxy else None

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()


class VeeamProxyEnabledSensor(VeeamProxyBinarySensorBase):
    """Binary sensor for whether a proxy is enabled.

    Reported as enabled rather than disabled, so "on" is the healthy state and the tile colour
    matches every other sensor here.
    """

    def __init__(self, coordinator, config_entry, proxy_data):
        super().__init__(coordinator, config_entry, proxy_data)
        self._attr_unique_id = f"{config_entry.entry_id}_proxy_{self._proxy_id}_enabled"
        self._attr_name = "Enabled"

    def _compute_is_on(self) -> bool | None:
        proxy = self._proxy()
        if not proxy or proxy.get("is_disabled") is None:
            return None
        return not proxy["is_disabled"]

    def _compute_icon(self) -> str:
        return "mdi:play-circle" if self.is_on else "mdi:pause-circle"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()


class VeeamProxyOutOfDateSensor(VeeamProxyBinarySensorBase):
    """Binary sensor for a proxy running outdated components."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, config_entry, proxy_data):
        super().__init__(coordinator, config_entry, proxy_data)
        self._attr_unique_id = f"{config_entry.entry_id}_proxy_{self._proxy_id}_out_of_date"
        self._attr_name = "Out Of Date"

    def _compute_is_on(self) -> bool | None:
        proxy = self._proxy()
        return proxy.get("is_out_of_date") if proxy else None

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()


# ===========================
# SECURITY BINARY SENSORS (one device per server)
# ===========================


class VeeamMalwareDetectedSensor(VeeamSecurityMixin, VeeamEntity, BinarySensorEntity):
    """Problem while any backed-up object is marked Infected or Suspicious (1.3-rev2).

    The ``objects`` attribute lists the most recently detected ones, for a notification.
    """

    endpoint = "malware_objects"
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamSecurityMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()
        self._attr_unique_id = f"{config_entry.entry_id}_security_malware_detected"
        self._attr_name = "Malware Detected"

    def _compute_is_on(self) -> bool | None:
        security = self._security()
        if not security:
            return None
        return bool(security.get("infected") or security.get("suspicious"))

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        security = self._security() or {}
        return {
            "infected": security.get("infected"),
            "suspicious": security.get("suspicious"),
            "objects": security.get("objects") or [],
        }

    def _compute_icon(self) -> str:
        return "mdi:shield-alert" if self.is_on else "mdi:shield-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamBestPracticesSensor(VeeamSecurityMixin, VeeamEntity, BinarySensorEntity):
    """Problem while the Security & Compliance Analyzer reports any best practice violated."""

    endpoint = "security_analyzer"
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamSecurityMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()
        self._attr_unique_id = f"{config_entry.entry_id}_security_best_practices"
        self._attr_name = "Best Practices"

    def _compute_is_on(self) -> bool | None:
        analyzer = self._security()
        return bool(analyzer.get("violations")) if analyzer else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        analyzer = self._security() or {}
        return {"violating": [p.get("name") for p in analyzer.get("violating") or []]}

    def _compute_icon(self) -> str:
        return "mdi:shield-alert" if self.is_on else "mdi:shield-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()


class VeeamApprovalPendingSensor(VeeamSecurityMixin, VeeamEntity, BinarySensorEntity):
    """On while a four-eyes approval request awaits a decision (1.3-rev3)."""

    endpoint = "approval_events"
    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry):
        CoordinatorEntity.__init__(self, coordinator)
        VeeamSecurityMixin.__init__(self, coordinator, config_entry)
        self._attr_device_info = self._device_info()
        self._attr_unique_id = f"{config_entry.entry_id}_security_approval_pending"
        self._attr_name = "Approval Pending"

    def _compute_is_on(self) -> bool | None:
        approvals = self._security()
        return bool(approvals.get("pending")) if approvals else None

    def _compute_extra_state_attributes(self) -> dict[str, Any]:
        approvals = self._security() or {}
        return {"requests": [r.get("name") for r in approvals.get("requests") or []]}

    def _compute_icon(self) -> str:
        return "mdi:account-clock" if self.is_on else "mdi:account-check"

    def _update_attrs(self) -> None:
        super()._update_attrs()
        self._attr_is_on = self._compute_is_on()
        self._attr_icon = self._compute_icon()
        self._attr_extra_state_attributes = self._compute_extra_state_attributes()
