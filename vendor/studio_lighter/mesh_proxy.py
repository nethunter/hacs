from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Iterable

from .amaran_replay import ReplayPacket
from .constants import MESH_PROXY_DATA_IN_UUID, MESH_PROXY_DATA_OUT_UUID, MESH_PROXY_SERVICE_UUID


MESH_PROXY_NETWORK_PDU_TYPE = 0x00


@dataclass(frozen=True)
class SentProxyPacket:
    name: str
    sequence: int
    proxy_pdu: bytes


async def send_packets_via_proxy(
    packets: Iterable[ReplayPacket],
    *,
    address: str | None = None,
    scan_timeout: float = 10.0,
    delay_seconds: float = 1.0,
    listen_seconds: float = 0.0,
) -> tuple[list[SentProxyPacket], list[bytes]]:
    try:
        from bleak import BleakClient, BleakScanner
    except ImportError as error:
        raise RuntimeError("Bleak is required for proxy sending. Install with `python3 -m pip install bleak`.") from error

    device = address
    if device is None:
        discovered = await BleakScanner.discover(
            timeout=scan_timeout,
            service_uuids=[MESH_PROXY_SERVICE_UUID],
        )
        if not discovered:
            raise RuntimeError("no Bluetooth Mesh Proxy devices advertising service 0x1828 were found")
        device = discovered[0]

    sent: list[SentProxyPacket] = []
    notifications: list[bytes] = []

    def handle_notification(_: int, data: bytearray) -> None:
        notifications.append(bytes(data))

    async with BleakClient(device) as client:
        if listen_seconds > 0:
            await client.start_notify(MESH_PROXY_DATA_OUT_UUID, handle_notification)
        for packet in packets:
            proxy_pdu = make_network_proxy_pdu(packet.network_pdu)
            await client.write_gatt_char(MESH_PROXY_DATA_IN_UUID, proxy_pdu, response=False)
            sent.append(SentProxyPacket(packet.name, packet.sequence, proxy_pdu))
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
        if listen_seconds > 0:
            await asyncio.sleep(listen_seconds)
            try:
                await client.stop_notify(MESH_PROXY_DATA_OUT_UUID)
            except Exception:
                # CoreBluetooth occasionally reports an unknown stop-notify error
                # after successful writes; keep captured notifications available.
                pass
    return sent, notifications


def make_network_proxy_pdu(network_pdu: bytes) -> bytes:
    # SAR=Complete Message (0b00), Message Type=Network PDU (0x00).
    return bytes([MESH_PROXY_NETWORK_PDU_TYPE]) + network_pdu
