"""Home Assistant Bluetooth adapter for Studio Lighter."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from ._vendor import install as install_vendor

install_vendor()

from studio_lighter.constants import MESH_PROVISIONING_SERVICE_UUID, MESH_PROXY_SERVICE_UUID
from studio_lighter.models import MeshScanDevice, deduce_model_from_device_name

_LOGGER = logging.getLogger(__name__)


class HassBluetoothAdapter:
    """Use Home Assistant's Bluetooth manager for discovery and device lookup."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def async_scan(self, *, timeout: float = 10.0) -> list[MeshScanDevice]:
        try:
            await bluetooth.async_request_active_scan(self.hass, duration=min(timeout, 5.0))
        except Exception as error:
            _LOGGER.debug("Studio Lighter Bluetooth active scan failed: %s", error)

        devices: dict[str, MeshScanDevice] = {}
        for service_info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            device = _mesh_scan_device_from_service_info(service_info)
            if device is not None:
                devices[device.address.upper()] = device

        return sorted(
            devices.values(),
            key=lambda item: (item.provisioned, item.name, item.address),
        )

    async def async_ble_device_from_address(self, address: str) -> Any:
        device = bluetooth.async_ble_device_from_address(self.hass, address, connectable=True)
        if device is not None:
            return device
        try:
            await bluetooth.async_request_active_scan(self.hass, duration=3.0)
        except Exception as error:
            _LOGGER.debug("Studio Lighter Bluetooth device refresh failed: %s", error)
        return bluetooth.async_ble_device_from_address(self.hass, address, connectable=True)


def _mesh_scan_device_from_service_info(service_info: Any) -> MeshScanDevice | None:
    service_uuids = tuple(
        sorted(_normalize_uuid(uuid) for uuid in getattr(service_info, "service_uuids", ()))
    )
    if MESH_PROVISIONING_SERVICE_UUID not in service_uuids and MESH_PROXY_SERVICE_UUID not in service_uuids:
        return None

    name = service_info.name or "Amaran mesh device"
    return MeshScanDevice(
        name=name,
        model=deduce_model_from_device_name(name),
        address=service_info.address,
        provisioned=(
            MESH_PROXY_SERVICE_UUID in service_uuids
            and MESH_PROVISIONING_SERVICE_UUID not in service_uuids
        ),
        rssi=service_info.rssi,
        service_uuids=service_uuids,
    )


def _normalize_uuid(uuid: str) -> str:
    value = uuid.lower()
    if len(value) == 4:
        return f"0000{value}-0000-1000-8000-00805f9b34fb"
    return value
