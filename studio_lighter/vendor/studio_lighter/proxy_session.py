"""Home Assistant mesh proxy BLE session."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable

from .amaran_replay import ReplayPacket
from .constants import MESH_PROXY_DATA_IN_UUID, MESH_PROXY_DATA_OUT_UUID, MESH_PROXY_SERVICE_UUID

MESH_PROXY_NETWORK_PDU_TYPE = 0x00


@dataclass(frozen=True)
class ProxyStatus:
    connected: bool
    address: str | None
    error: str | None = None


@dataclass(frozen=True)
class SentProxyPacket:
    name: str
    sequence: int
    proxy_pdu: bytes


class AsyncProxySession:
    """Async Mesh Proxy connection backed by Home Assistant Bluetooth discovery."""

    def __init__(self, *, ble_device_resolver: Callable[[str], Awaitable[Any]]) -> None:
        self._client = None
        self._address: str | None = None
        self._error: str | None = None
        self._lock = asyncio.Lock()
        self.ble_device_resolver = ble_device_resolver

    def status(self) -> ProxyStatus:
        connected = self._client is not None and getattr(self._client, "is_connected", False)
        return ProxyStatus(connected=connected, address=self._address, error=self._error)

    async def connect(self, address: str, *, scan_timeout: float = 10.0) -> ProxyStatus:
        async with self._lock:
            await self._connect(address=address)
            return self.status()

    async def disconnect(self) -> None:
        async with self._lock:
            await self._disconnect()

    async def send_packets(
        self,
        packets: Iterable[ReplayPacket],
        *,
        delay_seconds: float = 0.0,
        listen_seconds: float = 0.0,
    ) -> tuple[list[SentProxyPacket], list[bytes]]:
        async with self._lock:
            await self._ensure_connected()
            client = self._client
            if client is None:
                raise RuntimeError("proxy is not connected")

            sent: list[SentProxyPacket] = []
            notifications: list[bytes] = []

            def handle_notification(_: int, data: bytearray) -> None:
                notifications.append(bytes(data))

            notify_started = False
            if listen_seconds > 0:
                await client.start_notify(MESH_PROXY_DATA_OUT_UUID, handle_notification)
                notify_started = True

            try:
                for packet in packets:
                    if not client.is_connected:
                        await self._connect(address=self._address)
                        client = self._client
                        if client is None:
                            raise RuntimeError("proxy disconnected and could not reconnect")
                    proxy_pdu = _make_network_proxy_pdu(packet.network_pdu)
                    await client.write_gatt_char(MESH_PROXY_DATA_IN_UUID, proxy_pdu, response=False)
                    sent.append(SentProxyPacket(packet.name, packet.sequence, proxy_pdu))
                    if delay_seconds > 0:
                        await asyncio.sleep(delay_seconds)
                if listen_seconds > 0:
                    await asyncio.sleep(listen_seconds)
            except Exception as error:
                self._error = str(error)
                raise
            finally:
                if notify_started and client is not None:
                    try:
                        await client.stop_notify(MESH_PROXY_DATA_OUT_UUID)
                    except Exception:
                        pass

            return sent, notifications

    async def _connect(self, *, address: str | None) -> None:
        try:
            from bleak import BleakClient
            from bleak_retry_connector import establish_connection
        except ImportError as error:
            raise RuntimeError("Bleak and bleak-retry-connector are required for Bluetooth connections.") from error

        if address is None:
            raise RuntimeError("proxy address has not been selected")

        device = await self.ble_device_resolver(address)
        if device is None:
            raise RuntimeError(f"{address} is not available from Home Assistant Bluetooth")

        await self._disconnect()
        client = await establish_connection(
            BleakClient,
            device,
            "Studio Lighter proxy",
            use_services_cache=False,
            services=[MESH_PROXY_SERVICE_UUID],
        )
        _require_characteristics(
            client,
            (MESH_PROXY_DATA_IN_UUID, MESH_PROXY_DATA_OUT_UUID),
            context="proxy",
        )
        self._client = client
        self._address = address
        self._error = None

    async def _disconnect(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            try:
                if client.is_connected:
                    await client.disconnect()
            except Exception:
                pass

    async def _ensure_connected(self) -> None:
        client = self._client
        if client is not None and client.is_connected:
            return
        await self._connect(address=self._address)


def _make_network_proxy_pdu(network_pdu: bytes) -> bytes:
    # SAR=Complete Message (0b00), Message Type=Network PDU (0x00).
    return bytes([MESH_PROXY_NETWORK_PDU_TYPE]) + network_pdu


def _require_characteristics(client: object, required: tuple[str, ...], *, context: str) -> None:
    available = _available_characteristic_uuids(client)
    missing = [uuid for uuid in required if uuid not in available]
    if missing:
        raise RuntimeError(
            f"Bluetooth Mesh {context} characteristics missing: {', '.join(missing)}; "
            f"available characteristics: {', '.join(sorted(available)) or 'none'}"
        )


def _available_characteristic_uuids(client: object) -> set[str]:
    services = getattr(client, "services", None)
    if services is None:
        return set()
    characteristics = getattr(services, "characteristics", None)
    if isinstance(characteristics, dict):
        return {str(characteristic.uuid).lower() for characteristic in characteristics.values()}
    found: set[str] = set()
    for service in services:
        for characteristic in getattr(service, "characteristics", ()):
            found.add(str(characteristic.uuid).lower())
    return found
