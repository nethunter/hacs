from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..amaran_replay import AMARAN_REMOVE_DEVICE_ACCESS, ReplayPacket, build_raw_access_packet
from ..constants import DEFAULT_VENDOR_COMPANY_ID, DEFAULT_VENDOR_MODEL_ID
from ..control import AppliedLightState, ApplyResult, build_local_mesh_state_packets
from ..mesh_config import (
    build_appkey_add,
    build_composition_data_get,
    build_model_app_bind,
    build_model_subscription_add,
)
from ..mesh_crypto import encode_unsegmented_device_message
from ..mesh_provisioning import provision_device
from ..mesh_state import allocate_unicast_address, ensure_mesh_network, next_sequence
from ..models import (
    Light,
    LightState,
    MeshScanDevice,
    Preset,
    Scene,
    is_generic_device_name,
    normalize_model_label,
    resolve_provision_identity,
)
from ..proxy_session import AsyncProxySession, ProxyStatus
from ..storage import AppState, MeshNodeState, StateStore


@dataclass(frozen=True)
class ScannedDevice:
    name: str
    model: str | None
    address: str
    provisioned: bool
    saved: bool
    generic_name: bool
    rssi: int | None = None
    service_uuids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "name": self.name,
            "generic_name": self.generic_name,
            "model": self.model,
            "provisioned": self.provisioned,
            "rssi": self.rssi,
            "saved": self.saved,
            "service_uuids": self.service_uuids,
        }


class StudioController:
    """Async service API used by the Home Assistant integration."""

    def __init__(
        self,
        store: StateStore,
        *,
        scanner: Callable[..., Awaitable[list[MeshScanDevice]]],
        ble_device_resolver: Callable[[str], Awaitable[Any]],
        proxy_session: AsyncProxySession | None = None,
        scan_cache_seconds: float = 30.0,
    ) -> None:
        self.store = store
        self.proxy = proxy_session or AsyncProxySession(ble_device_resolver=ble_device_resolver)
        self.scanner = scanner
        self.ble_device_resolver = ble_device_resolver
        self.scan_cache_seconds = scan_cache_seconds
        self._lock = asyncio.Lock()
        self._scan_cache: tuple[float, list[ScannedDevice]] | None = None

    async def __aenter__(self) -> "StudioController":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.proxy.disconnect()

    def proxy_status(self) -> ProxyStatus:
        return self.proxy.status()

    async def scan(self, *, timeout: float = 10.0, use_cache: bool = False) -> list[ScannedDevice]:
        now = time.monotonic()
        if use_cache and self._scan_cache is not None:
            cached_at, cached = self._scan_cache
            if now - cached_at <= self.scan_cache_seconds:
                return cached

        state = self.store.load()
        saved_addresses = {address.upper() for address in state.lights}
        devices = await self.scanner(timeout=timeout)
        scanned = [
            ScannedDevice(
                name=device.name,
                model=device.model,
                address=device.address,
                provisioned=device.provisioned,
                saved=device.address.upper() in saved_addresses,
                generic_name=is_generic_device_name(device.name),
                rssi=device.rssi,
                service_uuids=device.service_uuids,
            )
            for device in devices
        ]
        self._scan_cache = (now, scanned)
        return scanned

    def list_lights(self) -> list[dict[str, Any]]:
        state = self.store.load()
        return [_light_view(light, state.current_states.get(address)) for address, light in state.lights.items()]

    async def update_light(self, address: str, *, name: str | None = None, model: str | None = None) -> dict[str, Any]:
        async with self._lock:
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
        return _light_view(updated, state.current_states.get(address))

    async def provision(
        self,
        address: str,
        *,
        name: str | None = None,
        model: str | None = None,
        skip_config: bool = False,
        scan_timeout: float = 10.0,
        debug: bool = False,
    ) -> Light:
        async with self._lock:
            state = self.store.load()
            network = ensure_mesh_network(state)
            unicast_address = allocate_unicast_address(network)

            device_name = None
            device = await self._find_mesh_device(address, timeout=min(scan_timeout, 3.0))
            if device is not None:
                if device.provisioned:
                    raise ValueError(
                        "this light is already mesh-provisioned; factory-reset it before provisioning it into Studio Lighter"
                    )
                device_name = device.name

            provisioning_target = address
            if self.ble_device_resolver is not None:
                provisioning_target = await self.ble_device_resolver(address)
                if provisioning_target is None:
                    raise RuntimeError(f"{address} is not available from Home Assistant Bluetooth")

            light_name, resolved_model = resolve_provision_identity(
                name=name,
                model=model,
                device_name=device_name,
            )
            result = await provision_device(
                address=provisioning_target,
                network_key=bytes.fromhex(network.network_key),
                application_key=bytes.fromhex(network.application_key),
                unicast_address=unicast_address,
                iv_index=network.iv_index,
                debug=debug,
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
            self._scan_cache = None

        if not skip_config:
            await self.configure(light.address, scan_timeout=scan_timeout)
        return light

    async def configure(
        self,
        address: str,
        *,
        company_id: int = DEFAULT_VENDOR_COMPANY_ID,
        model_id: int = DEFAULT_VENDOR_MODEL_ID,
        group_address: int | None = None,
        scan_timeout: float = 10.0,
        listen_seconds: float = 1.0,
        delay_seconds: float = 0.4,
    ) -> tuple[list, list[bytes]]:
        async with self._lock:
            state = self.store.load()
            light = require_light(state.lights, address)
            if address not in state.mesh_nodes:
                raise RuntimeError(f"no mesh node state for {address!r}; run provision first")
            if state.mesh_network is None:
                raise RuntimeError("no local mesh network exists; run provision first")
            node = state.mesh_nodes[address]
            packets = build_config_packets(
                app_state=state,
                device_key=bytes.fromhex(node.device_key),
                network_key=bytes.fromhex(state.mesh_network.network_key),
                application_key=bytes.fromhex(state.mesh_network.application_key),
                source=state.mesh_network.provisioner_address,
                destination=light.mesh_address or node.unicast_address,
                element_address=node.unicast_address,
                group_address=group_address or state.mesh_network.group_address,
                iv_index=state.mesh_network.iv_index,
                company_id=company_id,
                model_id=model_id,
            )
            self.store.save(state)

        deadline = time.monotonic() + max(scan_timeout, 20.0)
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                await self.proxy.connect(address, scan_timeout=scan_timeout)
                sent, notifications = await self.proxy.send_packets(
                    packets,
                    delay_seconds=delay_seconds,
                    listen_seconds=listen_seconds,
                )
                break
            except Exception as error:
                last_error = error
                await self.proxy.disconnect()
                await asyncio.sleep(2.0)
        else:
            assert last_error is not None
            raise last_error

        self._remember_proxy(address)
        return sent, notifications

    async def ensure_proxy(self, *, for_light: str | None = None, scan_timeout: float = 3.0) -> str:
        status = self.proxy.status()
        if status.connected and status.address:
            return status.address

        state = self.store.load()
        if not state.lights:
            raise RuntimeError("no proxy gateway available; provision a light first")

        scanned = await self.scan(timeout=scan_timeout, use_cache=True)
        candidates = _rank_proxy_candidates(state, scanned, for_light=for_light)
        errors: list[str] = []
        for address in candidates:
            try:
                await self.proxy.connect(address, scan_timeout=scan_timeout)
                self._remember_proxy(address)
                return address
            except Exception as error:
                errors.append(f"{address}: {error}")

        raise RuntimeError("no reachable proxy gateway found" + (f" ({'; '.join(errors)})" if errors else ""))

    async def set_state(
        self,
        address: str,
        light_state: LightState,
        *,
        destination: int | None = None,
        delay_seconds: float = 0.0,
        listen_seconds: float = 0.0,
    ) -> ApplyResult:
        async with self._lock:
            state = self.store.load()
            light = require_light(state.lights, address)
            previous_state = state.current_states.get(light.address)
            resolved_state = apply_remembered_defaults(state, light.address, light_state)
            built = build_local_mesh_state_packets(
                state,
                _targets_with_power_on_if_needed([(light, previous_state, resolved_state)]),
                destination=destination,
            )
            remember_light_state(state, light.address, resolved_state)
            self.store.save(state)

        try:
            return await self._send_built(
                built,
                for_light=light.address,
                delay_seconds=delay_seconds,
                listen_seconds=listen_seconds,
            )
        except Exception:
            async with self._lock:
                state = self.store.load()
                if state.current_states.get(light.address) == merge_light_state(previous_state, resolved_state):
                    if previous_state is None:
                        state.current_states.pop(light.address, None)
                    else:
                        state.current_states[light.address] = previous_state
                    self.store.save(state)
            raise

    async def apply_scene(
        self,
        name: str,
        *,
        delay_seconds: float = 0.0,
        listen_seconds: float = 0.0,
    ) -> ApplyResult:
        async with self._lock:
            state = self.store.load()
            if name not in state.scenes:
                raise KeyError(f"unknown scene {name!r}")
            scene = state.scenes[name]
            targets = [
                (
                    require_light(state.lights, address),
                    state.current_states.get(address),
                    apply_remembered_defaults(state, address, light_state),
                )
                for address, light_state in scene.light_states.items()
            ]
            built = build_local_mesh_state_packets(state, _targets_with_power_on_if_needed(targets))
            for light, _previous_state, light_state in targets:
                remember_light_state(state, light.address, light_state)
            self.store.save(state)

        try:
            first_address = targets[0][0].address if targets else None
            return await self._send_built(
                built,
                for_light=first_address,
                delay_seconds=delay_seconds,
                listen_seconds=listen_seconds,
            )
        except Exception:
            async with self._lock:
                state = self.store.load()
                for light, previous_state, light_state in targets:
                    if state.current_states.get(light.address) == merge_light_state(previous_state, light_state):
                        if previous_state is None:
                            state.current_states.pop(light.address, None)
                        else:
                            state.current_states[light.address] = previous_state
                self.store.save(state)
            raise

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

    async def save_scene(self, name: str, light_states: dict[str, dict[str, Any]]) -> dict[str, Any]:
        async with self._lock:
            state = self.store.load()
            parsed = {}
            for address, payload in light_states.items():
                require_light(state.lights, address)
                parsed[address] = LightState.from_dict(payload)
            scene = Scene(name=name, light_states=parsed)
            scene.validate()
            state.scenes[scene.name] = scene
            self.store.save(state)
        return {
            "name": scene.name,
            "light_count": len(scene.light_states),
            "light_states": {address: light_state.to_dict() for address, light_state in scene.light_states.items()},
        }

    async def delete_scene(self, name: str) -> None:
        async with self._lock:
            state = self.store.load()
            if name not in state.scenes:
                raise KeyError(f"unknown scene {name!r}")
            del state.scenes[name]
            self.store.save(state)

    async def save_preset(self, name: str, address: str, light_state: LightState) -> Preset:
        async with self._lock:
            state = self.store.load()
            require_light(state.lights, address)
            preset = Preset(name=name, light_address=address, state=light_state)
            preset.validate()
            state.presets[preset.name] = preset
            self.store.save(state)
            return preset

    async def apply_preset(self, name: str, **kwargs: Any) -> ApplyResult:
        state = self.store.load()
        if name not in state.presets:
            raise KeyError(f"unknown preset {name!r}")
        preset = state.presets[name]
        return await self.set_state(preset.light_address, preset.state, **kwargs)

    async def remove_light(self, address: str, *, reset_node: bool = False) -> dict[str, Any]:
        async with self._lock:
            state = self.store.load()
            light = require_light(state.lights, address)
            packet = _build_remove_device_packet(state, address) if reset_node else None
            if packet is not None:
                self.store.save(state)

        gateway = None
        if packet is not None:
            result = await self._send_packets([packet], for_light=address)
            gateway = result[0]
            device = await self._find_mesh_device(address, timeout=5.0)
            if device is not None and device.provisioned:
                raise RuntimeError(
                    "mesh node reset was sent, but the light still advertises as provisioned; "
                    "use the light's hardware factory reset, then force-remove local state if needed"
                )

        async with self._lock:
            state = self.store.load()
            state.lights.pop(address, None)
            state.mesh_nodes.pop(address, None)
            state.current_states.pop(address, None)
            state.presets = {
                name: preset
                for name, preset in state.presets.items()
                if preset.light_address != address
            }
            state.scenes = _remove_light_from_scenes(state.scenes, address)
            if getattr(state, "proxy_address", None) == address:
                state.proxy_address = None
                await self.proxy.disconnect()
            self.store.save(state)
            self._scan_cache = None

        return {
            "deleted": address,
            "name": light.name,
            "unprovisioned": reset_node,
            "force_local": not reset_node,
            "proxy_address": gateway,
        }

    async def _find_mesh_device(self, address: str, *, timeout: float) -> MeshScanDevice | None:
        normalized = address.upper()
        return next(
            (
                scanned
                for scanned in await self.scanner(timeout=timeout)
                if scanned.address.upper() == normalized
            ),
            None,
        )

    async def _send_built(
        self,
        built: list[tuple[Light, LightState, ReplayPacket, int]],
        *,
        for_light: str | None,
        delay_seconds: float,
        listen_seconds: float,
    ) -> ApplyResult:
        gateway, sent, notifications = await self._send_packets(
            [packet for _, _, packet, _ in built],
            for_light=for_light,
            delay_seconds=delay_seconds,
            listen_seconds=listen_seconds,
        )
        applied = tuple(
            AppliedLightState(light=light, state=light_state, destination=mesh_destination, packet=packet)
            for light, light_state, packet, mesh_destination in built
        )
        return ApplyResult(proxy_address=gateway, applied=applied, sent=tuple(sent), notifications=tuple(notifications))

    async def _send_packets(
        self,
        packets: Iterable[ReplayPacket],
        *,
        for_light: str | None = None,
        delay_seconds: float = 0.0,
        listen_seconds: float = 0.0,
    ) -> tuple[str, list, list[bytes]]:
        gateway = await self.ensure_proxy(for_light=for_light)
        try:
            sent, notifications = await self.proxy.send_packets(
                packets,
                delay_seconds=delay_seconds,
                listen_seconds=listen_seconds,
            )
            return gateway, sent, notifications
        except Exception:
            await self.proxy.disconnect()
            gateway = await self.ensure_proxy(for_light=for_light)
            sent, notifications = await self.proxy.send_packets(
                packets,
                delay_seconds=delay_seconds,
                listen_seconds=listen_seconds,
            )
            return gateway, sent, notifications

    def _remember_proxy(self, address: str) -> None:
        state = self.store.load()
        state.proxy_address = address
        self.store.save(state)


def build_config_packets(
    *,
    app_state: AppState,
    device_key: bytes,
    network_key: bytes,
    application_key: bytes,
    source: int,
    destination: int,
    element_address: int,
    group_address: int,
    iv_index: int,
    company_id: int,
    model_id: int,
) -> list[ReplayPacket]:
    config_messages = [
        ("composition-data-get", build_composition_data_get()),
        ("appkey-add", build_appkey_add(netkey_index=0, appkey_index=0, application_key=application_key)),
        (
            "model-app-bind",
            build_model_app_bind(
                element_address=element_address,
                appkey_index=0,
                company_id=company_id,
                model_id=model_id,
            ),
        ),
        (
            "model-subscription-add",
            build_model_subscription_add(
                element_address=element_address,
                subscription_address=group_address,
                company_id=company_id,
                model_id=model_id,
            ),
        ),
    ]
    return [
        ReplayPacket(
            name=name,
            sequence=sequence,
            access_payload=access_payload,
            network_pdu=encode_unsegmented_device_message(
                network_key=network_key,
                device_key=device_key,
                access_payload=access_payload,
                sequence=sequence,
                source=source,
                destination=destination,
                iv_index=iv_index,
            ),
        )
        for name, access_payload, sequence in (
            (name, access_payload, next_sequence(app_state)) for name, access_payload in config_messages
        )
    ]


def apply_remembered_defaults(app_state: AppState, address: str, light_state: LightState) -> LightState:
    previous = app_state.current_states.get(address)
    if previous is None:
        return light_state

    if light_state.brightness is not None and _state_mode(light_state) is None:
        remembered = light_state.normalized()
        previous_mode = _state_mode(previous)
        if previous_mode == "cct":
            return LightState(
                on=remembered.on,
                brightness=remembered.brightness,
                cct=previous.cct,
                tint=previous.tint,
            )
        if previous_mode == "rgb":
            return LightState(
                on=remembered.on,
                brightness=remembered.brightness,
                rgb=previous.rgb,
            )
        if previous_mode == "hsic":
            return LightState(
                on=remembered.on,
                brightness=remembered.brightness,
                hue=previous.hue,
                saturation=previous.saturation,
            )
        return light_state

    if light_state.brightness is not None:
        return light_state

    if not _state_uses_brightness_payload(light_state):
        return light_state

    remembered = light_state.normalized()
    return LightState(
        on=remembered.on,
        brightness=previous.brightness,
        cct=remembered.cct,
        tint=remembered.tint,
        rgb=remembered.rgb,
        hue=remembered.hue,
        saturation=remembered.saturation,
    )


def remember_light_state(app_state: AppState, address: str, update: LightState) -> None:
    previous = app_state.current_states.get(address)
    app_state.current_states[address] = merge_light_state(previous, update)


def merge_light_state(previous: LightState | None, update: LightState) -> LightState:
    updated = update.normalized()
    mode = _state_mode(updated)
    return LightState(
        on=updated.on if updated.on is not None else (previous.on if previous else None),
        brightness=updated.brightness if updated.brightness is not None else (previous.brightness if previous else None),
        cct=updated.cct if mode == "cct" else (previous.cct if previous and mode is None else None),
        tint=updated.tint if mode == "cct" else (previous.tint if previous and mode is None else None),
        rgb=updated.rgb if mode == "rgb" else (previous.rgb if previous and mode is None else None),
        hue=updated.hue if mode == "hsic" else (previous.hue if previous and mode is None else None),
        saturation=updated.saturation if mode == "hsic" else (previous.saturation if previous and mode is None else None),
    ).normalized()


def require_light(lights: dict[str, Light], address: str) -> Light:
    if address not in lights:
        raise KeyError(f"unknown light address {address!r}; provision it first")
    return lights[address]


def _state_uses_brightness_payload(light_state: LightState) -> bool:
    return (
        light_state.rgb is not None
        or light_state.cct is not None
        or light_state.hue is not None
        or light_state.saturation is not None
    )


def _state_mode(light_state: LightState) -> str | None:
    if light_state.rgb is not None:
        return "rgb"
    if light_state.cct is not None:
        return "cct"
    if light_state.hue is not None or light_state.saturation is not None:
        return "hsic"
    return None


def _targets_with_power_on_if_needed(
    targets: list[tuple[Light, LightState | None, LightState]],
) -> list[tuple[Light, LightState]]:
    send_targets: list[tuple[Light, LightState]] = []
    for light, previous_state, light_state in targets:
        if _needs_power_on_before_control(previous_state, light_state):
            send_targets.append((light, LightState(on=True)))
        send_targets.append((light, light_state))
    return send_targets


def _needs_power_on_before_control(previous_state: LightState | None, light_state: LightState) -> bool:
    if previous_state is None or previous_state.on is not False:
        return False
    if light_state.on is False:
        return False
    return _state_uses_brightness_payload(light_state) or light_state.brightness is not None


def _rank_proxy_candidates(
    state: AppState,
    scanned: list[ScannedDevice],
    *,
    for_light: str | None,
) -> list[str]:
    saved = list(state.lights)
    scanned_by_address = {device.address.upper(): device for device in scanned if device.provisioned}
    last_proxy = getattr(state, "proxy_address", None)

    def score(address: str) -> tuple[int, int, int, int]:
        device = scanned_by_address.get(address.upper())
        visible = 1 if device is not None else 0
        rssi = device.rssi if device and device.rssi is not None else -999
        target = 1 if address == for_light else 0
        last = 1 if address == last_proxy else 0
        return (visible, target, rssi, last)

    return sorted(saved, key=score, reverse=True)


def _build_remove_device_packet(state: AppState, address: str) -> ReplayPacket:
    if state.mesh_network is None:
        raise RuntimeError("no local mesh network exists; cannot remove light from mesh")
    light = require_light(state.lights, address)
    if light.mesh_address is None:
        raise RuntimeError(f"light {address!r} has no mesh address; cannot remove it from mesh")

    network = state.mesh_network
    sequence = next_sequence(state)
    return build_raw_access_packet(
        network_key=bytes.fromhex(network.network_key),
        application_key=bytes.fromhex(network.application_key),
        access_payload=AMARAN_REMOVE_DEVICE_ACCESS,
        sequence=sequence,
        source=network.provisioner_address,
        destination=light.mesh_address,
        iv_index=network.iv_index,
        name="amaran-remove-device",
    )


def _remove_light_from_scenes(scenes: dict[str, Scene], address: str) -> dict[str, Scene]:
    updated: dict[str, Scene] = {}
    for name, scene in scenes.items():
        light_states = {
            light_address: light_state
            for light_address, light_state in scene.light_states.items()
            if light_address != address
        }
        if light_states:
            updated[name] = Scene(name=name, light_states=light_states)
    return updated


def _light_view(light: Light, current_state: LightState | None) -> dict[str, Any]:
    return {
        "address": light.address,
        "name": light.name,
        "model": light.model,
        "mesh_address": light.mesh_address,
        "current_state": current_state.to_dict() if current_state else {},
    }
