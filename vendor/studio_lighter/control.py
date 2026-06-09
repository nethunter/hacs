"""Local mesh control: packet building and proxy send orchestration."""

from __future__ import annotations

from dataclasses import dataclass

from .vendors.amaran.codec import (
    AMARAN_POWER_OFF_ACCESS,
    AMARAN_POWER_ON_ACCESS,
    ReplayPacket,
    build_brightness_access,
    build_cct_access,
    build_hsic_access,
    build_raw_access_packet,
    build_rgb_access,
)
from .mesh_state import next_sequence
from .models import Light, LightState
from .proxy_session import SentProxyPacket
from .storage import AppState


class ProtocolNotImplementedError(RuntimeError):
    """Raised when a LightState field is modeled but not yet encoded for mesh send."""


@dataclass(frozen=True)
class AppliedLightState:
    light: Light
    state: LightState
    destination: int
    packet: ReplayPacket


@dataclass(frozen=True)
class ApplyResult:
    proxy_address: str
    applied: tuple[AppliedLightState, ...]
    sent: tuple[SentProxyPacket, ...]
    notifications: tuple[bytes, ...]


def build_local_mesh_state_packet(
    app_state: AppState,
    light: Light,
    light_state: LightState,
    *,
    destination: int | None = None,
) -> tuple[ReplayPacket, int]:
    if app_state.mesh_network is None:
        raise RuntimeError("no local mesh network exists; run provision first")

    _validate_sendable_state(light_state)

    access_payload, name = _access_payload_for_state(light_state)

    network = app_state.mesh_network
    mesh_destination = destination or light.mesh_address or network.group_address
    sequence = next_sequence(app_state)
    packet = build_raw_access_packet(
        network_key=bytes.fromhex(network.network_key),
        application_key=bytes.fromhex(network.application_key),
        access_payload=access_payload,
        sequence=sequence,
        source=network.provisioner_address,
        destination=mesh_destination,
        iv_index=network.iv_index,
        name=name,
    )
    return packet, mesh_destination


def build_local_mesh_state_packets(
    app_state: AppState,
    targets: list[tuple[Light, LightState]],
    *,
    destination: int | None = None,
) -> list[tuple[Light, LightState, ReplayPacket, int]]:
    built: list[tuple[Light, LightState, ReplayPacket, int]] = []
    for light, light_state in targets:
        for packet_state in _packet_states_for_state(light_state):
            packet, mesh_destination = build_local_mesh_state_packet(
                app_state,
                light,
                packet_state,
                destination=destination,
            )
            built.append((light, packet_state, packet, mesh_destination))
    return built


def apply_states_via_local_mesh(
    app_state: AppState,
    targets: list[tuple[Light, LightState]],
    *,
    proxy_address: str | None = None,
    destination: int | None = None,
    scan_timeout: float = 10.0,
    delay_seconds: float = 0.0,
    listen_seconds: float = 0.0,
) -> ApplyResult:
    if not targets:
        raise ValueError("at least one light state is required")

    built = build_local_mesh_state_packets(app_state, targets, destination=destination)
    packets = [packet for _, _, packet, _ in built]
    gateway = proxy_address or targets[0][0].address

    sent, notifications = asyncio.run(
        _send_packets(
            packets,
            address=gateway,
            scan_timeout=scan_timeout,
            delay_seconds=delay_seconds,
            listen_seconds=listen_seconds,
        )
    )

    applied = tuple(
        AppliedLightState(light=light, state=state, destination=mesh_destination, packet=packet)
        for light, state, packet, mesh_destination in built
    )
    return ApplyResult(
        proxy_address=gateway,
        applied=applied,
        sent=tuple(sent),
        notifications=tuple(notifications),
    )


def _validate_sendable_state(light_state: LightState) -> None:
    if light_state.rgb and light_state.cct is not None:
        raise ValueError("light state cannot include both rgb and cct")
    if (light_state.hue is not None or light_state.saturation is not None) and light_state.brightness is None:
        raise ProtocolNotImplementedError("HSIC payloads currently require a decoded brightness anchor")
    if light_state.on is False and (light_state.rgb or light_state.cct is not None):
        # Power-off takes precedence; color fields are preserved in storage only.
        return
    if not light_state.to_dict():
        raise ValueError("light state must include at least one control field")


def _access_payload_for_state(light_state: LightState) -> tuple[bytes, str]:
    if light_state.on is False:
        return AMARAN_POWER_OFF_ACCESS, "power-off"

    if light_state.rgb:
        return build_rgb_access(light_state.rgb, brightness=light_state.brightness), f"rgb-{light_state.rgb}"

    if light_state.cct is not None:
        tint = light_state.tint if light_state.tint is not None else 0.0
        return build_cct_access(light_state.cct, tint=tint, brightness=light_state.brightness), f"cct-{light_state.cct}k"

    if light_state.hue is not None and light_state.saturation is not None and light_state.brightness is not None:
        return (
            build_hsic_access(
                hue=light_state.hue,
                saturation=light_state.saturation,
                brightness=light_state.brightness,
            ),
            f"hsic-h{light_state.hue:g}-s{light_state.saturation:g}",
        )

    if light_state.brightness is not None:
        return build_brightness_access(light_state.brightness), f"brightness-{light_state.brightness}"

    if light_state.on is True:
        return AMARAN_POWER_ON_ACCESS, "power-on"

    raise ValueError("light state must include --on, --off, --rgb, or --cct")


def _packet_states_for_state(light_state: LightState) -> list[LightState]:
    if light_state.on is False:
        return [light_state]
    control_state = LightState(
        brightness=light_state.brightness,
        cct=light_state.cct,
        tint=light_state.tint,
        rgb=light_state.rgb,
        hue=light_state.hue,
        saturation=light_state.saturation,
    ).normalized()
    control_states = _split_cct_brightness_state(control_state)
    if light_state.on is True and _has_non_power_controls(light_state):
        return [LightState(on=True), *control_states]
    if control_states != [control_state]:
        return control_states
    return [light_state]


def _split_cct_brightness_state(light_state: LightState) -> list[LightState]:
    if light_state.cct is None or light_state.brightness is None:
        return [light_state]
    return [
        LightState(brightness=light_state.brightness),
        LightState(cct=light_state.cct, tint=light_state.tint).normalized(),
    ]


def _has_non_power_controls(light_state: LightState) -> bool:
    return (
        light_state.brightness is not None
        or light_state.cct is not None
        or light_state.rgb is not None
        or (
            light_state.hue is not None
            and light_state.saturation is not None
            and light_state.brightness is not None
        )
    )
