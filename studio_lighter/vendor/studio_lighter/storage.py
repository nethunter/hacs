from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .constants import DEFAULT_GROUP_ADDRESS
from .models import Light, LightState, Preset, Scene


DEFAULT_STATE_PATH = Path.home() / ".studio-lighter" / "state.json"


@dataclass
class MeshNetworkState:
    network_key: str
    application_key: str
    iv_index: int = 0
    provisioner_address: int = 1
    group_address: int = DEFAULT_GROUP_ADDRESS
    next_unicast_address: int = 2

    def to_dict(self) -> dict[str, Any]:
        return {
            "network_key": self.network_key,
            "application_key": self.application_key,
            "iv_index": self.iv_index,
            "provisioner_address": self.provisioner_address,
            "group_address": self.group_address,
            "next_unicast_address": self.next_unicast_address,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MeshNetworkState":
        return cls(
            network_key=str(data["network_key"]),
            application_key=str(data["application_key"]),
            iv_index=int(data.get("iv_index", 0)),
            provisioner_address=int(data.get("provisioner_address", 1)),
            group_address=int(data.get("group_address", DEFAULT_GROUP_ADDRESS)),
            next_unicast_address=int(data.get("next_unicast_address", 2)),
        )


@dataclass
class MeshNodeState:
    light_address: str
    unicast_address: int
    device_key: str
    element_count: int = 1
    device_uuid: str | None = None
    ble_address: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            key: value
            for key, value in {
                "light_address": self.light_address,
                "unicast_address": self.unicast_address,
                "device_key": self.device_key,
                "element_count": self.element_count,
                "device_uuid": self.device_uuid,
                "ble_address": self.ble_address,
            }.items()
            if value is not None
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MeshNodeState":
        return cls(
            light_address=str(data["light_address"]),
            unicast_address=int(data["unicast_address"]),
            device_key=str(data["device_key"]),
            element_count=int(data.get("element_count", 1)),
            device_uuid=data.get("device_uuid"),
            ble_address=data.get("ble_address"),
        )


@dataclass
class AppState:
    lights: dict[str, Light] = field(default_factory=dict)
    presets: dict[str, Preset] = field(default_factory=dict)
    scenes: dict[str, Scene] = field(default_factory=dict)
    current_states: dict[str, LightState] = field(default_factory=dict)
    sequence_counter: int = 0
    mesh_network: MeshNetworkState | None = None
    mesh_nodes: dict[str, MeshNodeState] = field(default_factory=dict)
    proxy_address: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "lights": {address: light.to_dict() for address, light in self.lights.items()},
            "presets": {name: preset.to_dict() for name, preset in self.presets.items()},
            "scenes": {name: scene.to_dict() for name, scene in self.scenes.items()},
            "current_states": {
                address: state.to_dict() for address, state in self.current_states.items()
            },
            "sequence_counter": self.sequence_counter,
            "mesh_network": self.mesh_network.to_dict() if self.mesh_network else None,
            "mesh_nodes": {
                address: node.to_dict() for address, node in self.mesh_nodes.items()
            },
            "proxy_address": self.proxy_address,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppState":
        return cls(
            lights={
                address: Light.from_dict(light)
                for address, light in data.get("lights", {}).items()
            },
            presets={
                name: Preset.from_dict(preset)
                for name, preset in data.get("presets", {}).items()
            },
            scenes={
                name: Scene.from_dict(scene)
                for name, scene in data.get("scenes", {}).items()
            },
            current_states={
                address: LightState.from_dict(state)
                for address, state in data.get("current_states", {}).items()
            },
            sequence_counter=int(data.get("sequence_counter", 0)),
            mesh_network=(
                MeshNetworkState.from_dict(data["mesh_network"])
                if data.get("mesh_network")
                else None
            ),
            mesh_nodes={
                address: MeshNodeState.from_dict(node)
                for address, node in data.get("mesh_nodes", {}).items()
            },
            proxy_address=data.get("proxy_address"),
        )


class StateStore:
    def __init__(self, path: Path = DEFAULT_STATE_PATH) -> None:
        self.path = path

    def load(self) -> AppState:
        if not self.path.exists():
            return AppState()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return AppState.from_dict(data)

    def save(self, state: AppState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(state.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
