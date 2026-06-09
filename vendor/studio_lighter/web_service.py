"""Business logic for the Studio Lighter web interface."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Any

from .constants import DEFAULT_VENDOR_COMPANY_ID, DEFAULT_VENDOR_MODEL_ID
from .amaran_replay import ReplayPacket
from .control import AppliedLightState, ApplyResult, build_local_mesh_state_packets
from .mesh_config import build_node_reset
from .mesh_crypto import encode_unsegmented_device_message
from .mesh_provisioning import provision_device
from .mesh_scan import find_mesh_device, scan_mesh_devices
from .mesh_state import allocate_unicast_address, ensure_mesh_network, next_sequence
from .models import Light, LightState, Scene, is_generic_device_name, normalize_model_label, resolve_provision_identity
from .proxy_session import ProxySession, ProxyStatus
from .service.controller import (
    apply_remembered_defaults,
    configure_node,
    remember_light_state,
    require_light,
)
from .storage import MeshNodeState, StateStore


@dataclass(frozen=True)
class LightView:
    address: str
    name: str
    model: str
    mesh_address: int | None
    current_state: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "name": self.name,
            "model": self.model,
            "mesh_address": self.mesh_address,
            "current_state": self.current_state,
        }


class WebService:
    def __init__(
        self,
        store: StateStore,
        *,
        proxy_session: ProxySession | None = None,
        default_proxy_address: str | None = None,
    ) -> None:
        self.store = store
        self.proxy = proxy_session or ProxySession()
        self.default_proxy_address = default_proxy_address
        self._lock = threading.Lock()

    def default_gateway(self) -> str | None:
        if self.default_proxy_address:
            return self.default_proxy_address
        state = self.store.load()
        if state.lights:
            return next(iter(state.lights))
        return None

    def proxy_status(self) -> dict[str, Any]:
        status = self.proxy.status()
        return {
            "connected": status.connected,
            "address": status.address,
            "error": status.error,
            "default_gateway": self.default_gateway(),
        }

    def connect_proxy(self, address: str | None = None, *, scan_timeout: float = 10.0) -> dict[str, Any]:
        gateway = address or self.default_gateway()
        if gateway is None:
            raise RuntimeError("no proxy address configured and no provisioned lights exist")
        status = self.proxy.connect(gateway, scan_timeout=scan_timeout)
        return {
            "connected": status.connected,
            "address": status.address,
            "error": status.error,
            "default_gateway": self.default_gateway(),
        }

    def list_lights(self) -> list[dict[str, Any]]:
        state = self.store.load()
        views = []
        for address, light in state.lights.items():
            current = state.current_states.get(address)
            views.append(
                LightView(
                    address=light.address,
                    name=light.name,
                    model=light.model,
                    mesh_address=light.mesh_address,
                    current_state=current.to_dict() if current else {},
                ).to_dict()
            )
        return views

    def update_light(self, address: str, *, name: str | None = None, model: str | None = None) -> dict[str, Any]:
        with self._lock:
            state = self.store.load()
            light = require_light(state.lights, address)
            updated = Light(
                name=name.strip() if name and name.strip() else light.name,
                model=normalize_model_label(model) if model is not None else light.model,
                address=light.address,
                mesh_address=light.mesh_address,
                device_uuid=light.device_uuid,
            )
            updated.validate()
            state.lights[address] = updated
            self.store.save(state)

        current = state.current_states.get(address)
        return LightView(
            address=updated.address,
            name=updated.name,
            model=updated.model,
            mesh_address=updated.mesh_address,
            current_state=current.to_dict() if current else {},
        ).to_dict()

    def scan_devices(self, *, timeout: float = 10.0) -> list[dict[str, Any]]:
        state = self.store.load()
        saved_addresses = {address.upper() for address in state.lights}
        devices = asyncio.run(scan_mesh_devices(timeout=timeout))
        return [
            {
                "address": device.address,
                "name": device.name,
                "generic_name": is_generic_device_name(device.name),
                "model": device.model,
                "provisioned": device.provisioned,
                "rssi": device.rssi,
                "saved": device.address.upper() in saved_addresses,
            }
            for device in devices
        ]

    def provision_light(
        self,
        *,
        address: str,
        name: str | None = None,
        model: str | None = None,
        skip_config: bool = False,
        scan_timeout: float = 10.0,
    ) -> dict[str, Any]:
        with self._lock:
            state = self.store.load()
            network = ensure_mesh_network(state)
            unicast_address = allocate_unicast_address(network)

            device_name = None
            device = asyncio.run(find_mesh_device(address, timeout=min(scan_timeout, 3.0)))
            if device is not None:
                if device.provisioned:
                    raise ValueError(
                        "this light is already mesh-provisioned; factory-reset it before provisioning it into Studio Lighter"
                    )
                device_name = device.name

            light_name, resolved_model = resolve_provision_identity(
                name=name,
                model=model,
                device_name=device_name,
            )
            result = asyncio.run(
                provision_device(
                    address=address,
                    network_key=bytes.fromhex(network.network_key),
                    application_key=bytes.fromhex(network.application_key),
                    unicast_address=unicast_address,
                    iv_index=network.iv_index,
                )
            )
            light = Light(
                name=light_name,
                model=resolved_model,
                address=address,
                mesh_address=unicast_address,
            )
            network.next_unicast_address = max(
                network.next_unicast_address,
                unicast_address + result.element_count,
            )
            light.validate()
            state.lights[light.address] = light
            state.mesh_nodes[light.address] = MeshNodeState(
                light_address=light.address,
                unicast_address=unicast_address,
                device_key=result.device_key.hex(),
                element_count=result.element_count,
                ble_address=address,
            )
            self.store.save(state)

            if not skip_config:
                args = type(
                    "Args",
                    (),
                    {
                        "scan_timeout": scan_timeout,
                        "listen": 1.0,
                        "delay": 0.4,
                        "verbose": False,
                    },
                )()
                configure_node(
                    args,
                    state,
                    light,
                    state.mesh_nodes[light.address],
                    company_id=DEFAULT_VENDOR_COMPANY_ID,
                    model_id=DEFAULT_VENDOR_MODEL_ID,
                    group_address=network.group_address,
                )
                self.store.save(state)

        return LightView(
            address=light.address,
            name=light.name,
            model=light.model,
            mesh_address=light.mesh_address,
            current_state={},
        ).to_dict()

    def apply_light_state(self, address: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            state = self.store.load()
            light = require_light(state.lights, address)
            light_state = LightState.from_dict(payload)
            light_state = apply_remembered_defaults(state, light.address, light_state)
            targets = [(light, light_state)]
            built = build_local_mesh_state_packets(state, targets)
            self.store.save(state)

        result = self._send_built(built)

        with self._lock:
            remember_light_state(state, light.address, light_state)
            self.store.save(state)
        return self._apply_result_to_dict(result, light_state)

    def list_scenes(self) -> list[dict[str, Any]]:
        state = self.store.load()
        return [
            {
                "name": scene.name,
                "light_count": len(scene.light_states),
                "light_states": {
                    address: light_state.to_dict()
                    for address, light_state in scene.light_states.items()
                },
            }
            for scene in state.scenes.values()
        ]

    def save_scene(self, name: str, light_states: dict[str, dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            state = self.store.load()
            parsed = {}
            for address, payload in light_states.items():
                require_light(state.lights, address)
                light_state = LightState.from_dict(payload)
                parsed[address] = light_state
            scene = Scene(name=name, light_states=parsed)
            scene.validate()
            state.scenes[scene.name] = scene
            self.store.save(state)
        return {
            "name": scene.name,
            "light_count": len(scene.light_states),
            "light_states": {
                address: light_state.to_dict()
                for address, light_state in scene.light_states.items()
            },
        }

    def apply_scene(self, name: str, *, delay_seconds: float = 0.0) -> dict[str, Any]:
        with self._lock:
            state = self.store.load()
            if name not in state.scenes:
                raise KeyError(f"unknown scene {name!r}")
            scene_obj = state.scenes[name]
            targets = [
                (
                    require_light(state.lights, address),
                    apply_remembered_defaults(state, address, light_state),
                )
                for address, light_state in scene_obj.light_states.items()
            ]
            built = build_local_mesh_state_packets(state, targets)
            self.store.save(state)

        result = self._send_built(built, delay_seconds=delay_seconds)

        with self._lock:
            for light, light_state in targets:
                remember_light_state(state, light.address, light_state)
            self.store.save(state)
        return self._apply_result_to_dict(result)

    def delete_scene(self, name: str) -> None:
        with self._lock:
            state = self.store.load()
            if name not in state.scenes:
                raise KeyError(f"unknown scene {name!r}")
            del state.scenes[name]
            self.store.save(state)

    def delete_light(self, address: str, *, force_local: bool = False) -> dict[str, Any]:
        with self._lock:
            state = self.store.load()
            if address not in state.lights:
                raise KeyError(f"unknown light address {address!r}")
            light = state.lights[address]
            packet = None if force_local else self._build_node_reset_packet(state, address)
            if packet is not None:
                self.store.save(state)

        gateway = None
        if packet is not None:
            gateway, _, _ = self._send_packets([packet])
            device = asyncio.run(find_mesh_device(address, timeout=5.0))
            if device is not None and device.provisioned:
                raise RuntimeError(
                    "mesh node reset was sent, but the light still advertises as provisioned; "
                    "use the light's hardware factory reset, then force-remove local state if needed"
                )

        with self._lock:
            state = self.store.load()
            if address not in state.lights:
                return {
                    "deleted": address,
                    "name": light.name,
                    "unprovisioned": not force_local,
                    "force_local": force_local,
                }
            del state.lights[address]
            state.mesh_nodes.pop(address, None)
            state.current_states.pop(address, None)
            state.presets = {
                name: preset
                for name, preset in state.presets.items()
                if preset.light_address != address
            }
            updated_scenes: dict[str, Scene] = {}
            for name, scene in state.scenes.items():
                light_states = {
                    light_address: light_state
                    for light_address, light_state in scene.light_states.items()
                    if light_address != address
                }
                if light_states:
                    updated_scenes[name] = Scene(name=name, light_states=light_states)
            state.scenes = updated_scenes
            self.store.save(state)

        if self.proxy.status().address == address:
            self.proxy.stop()

        return {
            "deleted": address,
            "name": light.name,
            "unprovisioned": not force_local,
            "force_local": force_local,
            "proxy_address": gateway,
        }

    def _build_node_reset_packet(self, state, address: str) -> ReplayPacket:
        if state.mesh_network is None:
            raise RuntimeError("no local mesh network exists; cannot unprovision light")
        light = require_light(state.lights, address)
        if light.mesh_address is None:
            raise RuntimeError(f"light {address!r} has no mesh address; cannot unprovision it")
        if address not in state.mesh_nodes:
            raise RuntimeError(f"no mesh node state for {address!r}; cannot unprovision it")

        network = state.mesh_network
        node = state.mesh_nodes[address]
        sequence = next_sequence(state)
        access_payload = build_node_reset()
        return ReplayPacket(
            name="config-node-reset",
            sequence=sequence,
            access_payload=access_payload,
            network_pdu=encode_unsegmented_device_message(
                network_key=bytes.fromhex(network.network_key),
                device_key=bytes.fromhex(node.device_key),
                access_payload=access_payload,
                sequence=sequence,
                source=network.provisioner_address,
                destination=light.mesh_address,
                iv_index=network.iv_index,
            ),
        )

    def _send_built(
        self,
        built: list[tuple[Light, LightState, ReplayPacket, int]],
        *,
        delay_seconds: float = 0.0,
    ) -> ApplyResult:
        packets = [packet for _, _, packet, _ in built]
        gateway, sent, notifications = self._send_packets(packets, delay_seconds=delay_seconds)
        applied = tuple(
            AppliedLightState(light=light, state=light_state, destination=mesh_destination, packet=packet)
            for light, light_state, packet, mesh_destination in built
        )
        return ApplyResult(
            proxy_address=gateway,
            applied=applied,
            sent=tuple(sent),
            notifications=tuple(notifications),
        )

    def _send_packets(
        self,
        packets: list[ReplayPacket],
        *,
        delay_seconds: float = 0.0,
    ) -> tuple[str, tuple, tuple]:
        gateway = self.proxy.status().address or self.default_gateway()
        if gateway is None:
            raise RuntimeError("no proxy gateway available; provision a light first")

        if not self.proxy.status().connected:
            self.proxy.connect(gateway, scan_timeout=10.0)

        sent, notifications = self.proxy.send_packets(
            packets,
            delay_seconds=delay_seconds,
            listen_seconds=0.0,
        )
        for sent_packet in sent:
            print(
                f"sent web {sent_packet.name}\tseq={sent_packet.sequence}"
                f"\tproxy={gateway}\tproxy_pdu={sent_packet.proxy_pdu.hex()}",
                flush=True,
            )
        return gateway, tuple(sent), tuple(notifications)

    def _apply_result_to_dict(
        self,
        result: ApplyResult,
        light_state: LightState | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "proxy_address": result.proxy_address,
            "applied": [
                {
                    "address": applied.light.address,
                    "name": applied.light.name,
                    "state": applied.state.to_dict(),
                    "destination": applied.destination,
                }
                for applied in result.applied
            ],
            "sent_count": len(result.sent),
        }
        if light_state is not None:
            payload["state"] = light_state.to_dict()
        return payload
