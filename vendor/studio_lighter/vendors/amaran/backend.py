from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ...control import build_local_mesh_state_packets
from ...models import Light, LightState
from ...storage import AppState


class VendorBackend(Protocol):
    vendor_id: str

    def build_packets(
        self,
        app_state: AppState,
        targets: list[tuple[Light, LightState]],
        *,
        destination: int | None = None,
    ):
        ...


@dataclass(frozen=True)
class AmaranBackend:
    vendor_id: str = "amaran.telink_mesh"

    def build_packets(
        self,
        app_state: AppState,
        targets: list[tuple[Light, LightState]],
        *,
        destination: int | None = None,
    ):
        return build_local_mesh_state_packets(app_state, targets, destination=destination)
