from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .control import apply_states_via_local_mesh
from .mesh_scan import scan_mesh_devices
from .models import Light, LightState
from .storage import AppState


@dataclass(frozen=True)
class ScanResult:
    name: str
    model: str | None
    address: str
    provisioned: bool
    rssi: int | None = None


class AmaranMeshAdapter:
    """Thin facade over local mesh scan and control."""

    def scan(self) -> list[ScanResult]:
        devices = asyncio.run(scan_mesh_devices())
        return [
            ScanResult(
                name=device.name,
                model=device.model,
                address=device.address,
                provisioned=device.provisioned,
                rssi=device.rssi,
            )
            for device in devices
        ]

    def apply_state(
        self,
        app_state: AppState,
        light: Light,
        state: LightState,
        *,
        proxy_address: str | None = None,
        destination: int | None = None,
        scan_timeout: float = 10.0,
        listen_seconds: float = 0.0,
    ):
        return apply_states_via_local_mesh(
            app_state,
            [(light, state)],
            proxy_address=proxy_address or light.address,
            destination=destination,
            scan_timeout=scan_timeout,
            listen_seconds=listen_seconds,
        )

    def apply_states(
        self,
        app_state: AppState,
        targets: list[tuple[Light, LightState]],
        *,
        proxy_address: str | None = None,
        scan_timeout: float = 10.0,
        delay_seconds: float = 0.0,
        listen_seconds: float = 0.0,
    ):
        return apply_states_via_local_mesh(
            app_state,
            targets,
            proxy_address=proxy_address,
            scan_timeout=scan_timeout,
            delay_seconds=delay_seconds,
            listen_seconds=listen_seconds,
        )
