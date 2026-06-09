from __future__ import annotations

from dataclasses import dataclass

from .constants import MESH_PROVISIONING_SERVICE_UUID, MESH_PROXY_SERVICE_UUID
from .models import deduce_model_from_device_name


@dataclass(frozen=True)
class MeshScanDevice:
    name: str
    model: str
    address: str
    provisioned: bool
    rssi: int | None
    service_uuids: tuple[str, ...]


async def scan_mesh_devices(timeout: float = 10.0) -> list[MeshScanDevice]:
    try:
        from bleak import BleakScanner
    except ImportError as error:
        raise RuntimeError("Bleak is required for scanning. Install with `python3 -m pip install bleak`.") from error

    discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
    devices: list[MeshScanDevice] = []

    for device, advertisement in discovered.values():
        service_uuids = tuple(sorted(_normalize_uuid(uuid) for uuid in advertisement.service_uuids))
        if MESH_PROVISIONING_SERVICE_UUID not in service_uuids and MESH_PROXY_SERVICE_UUID not in service_uuids:
            continue

        name = advertisement.local_name or device.name or "Amaran mesh device"
        devices.append(
            MeshScanDevice(
                name=name,
                model=deduce_model_from_device_name(name),
                address=device.address,
                provisioned=MESH_PROXY_SERVICE_UUID in service_uuids,
                rssi=getattr(advertisement, "rssi", None),
                service_uuids=service_uuids,
            )
        )

    return sorted(devices, key=lambda item: (item.provisioned, item.name, item.address))


async def find_mesh_device(address: str, *, timeout: float = 10.0) -> MeshScanDevice | None:
    normalized = address.upper()
    for device in await scan_mesh_devices(timeout=timeout):
        if device.address.upper() == normalized:
            return device
    return None


def _normalize_uuid(uuid: str) -> str:
    value = uuid.lower()
    if len(value) == 4:
        return f"0000{value}-0000-1000-8000-00805f9b34fb"
    return value
