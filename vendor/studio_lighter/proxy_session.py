"""Long-lived Mesh Proxy BLE connection for the web interface."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Iterable

from .amaran_replay import ReplayPacket
from .constants import MESH_PROXY_DATA_IN_UUID, MESH_PROXY_DATA_OUT_UUID, MESH_PROXY_SERVICE_UUID
from .mesh_proxy import SentProxyPacket, make_network_proxy_pdu


@dataclass(frozen=True)
class ProxyStatus:
    connected: bool
    address: str | None
    error: str | None = None


class ProxySession:
    """Maintains a reusable BleakClient connection to a Mesh Proxy gateway."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._client = None
        self._address: str | None = None
        self._error: str | None = None
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="proxy-session")
        self._thread.start()
        self._started = True

    def stop(self) -> None:
        if not self._started or self._loop is None:
            return
        future = asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)
        try:
            future.result(timeout=10.0)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._started = False
        self._loop = None
        self._thread = None

    def status(self) -> ProxyStatus:
        with self._lock:
            connected = self._client is not None and getattr(self._client, "is_connected", False)
            return ProxyStatus(connected=connected, address=self._address, error=self._error)

    def connect(self, address: str | None = None, *, scan_timeout: float = 10.0) -> ProxyStatus:
        self.start()
        assert self._loop is not None
        future = asyncio.run_coroutine_threadsafe(
            self._connect(address=address, scan_timeout=scan_timeout),
            self._loop,
        )
        future.result(timeout=scan_timeout + 15.0)
        return self.status()

    def send_packets(
        self,
        packets: Iterable[ReplayPacket],
        *,
        delay_seconds: float = 0.0,
        listen_seconds: float = 0.0,
    ) -> tuple[list[SentProxyPacket], list[bytes]]:
        packet_list = list(packets)
        with self._send_lock:
            self.start()
            assert self._loop is not None
            future = asyncio.run_coroutine_threadsafe(
                self._send_packets(
                    packet_list,
                    delay_seconds=delay_seconds,
                    listen_seconds=listen_seconds,
                ),
                self._loop,
            )
            return future.result(timeout=60.0)

    def _run_loop(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    async def _connect(self, *, address: str | None, scan_timeout: float) -> None:
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError as error:
            raise RuntimeError(
                "Bleak is required for proxy sending. Install with `python3 -m pip install bleak`."
            ) from error

        device = address
        if device is None:
            discovered = await BleakScanner.discover(
                timeout=scan_timeout,
                service_uuids=[MESH_PROXY_SERVICE_UUID],
            )
            if not discovered:
                raise RuntimeError("no Bluetooth Mesh Proxy devices advertising service 0x1828 were found")
            device = discovered[0]

        await self._disconnect()
        client = BleakClient(device)
        await client.connect()
        with self._lock:
            self._client = client
            self._address = device
            self._error = None

    async def _disconnect(self) -> None:
        with self._lock:
            client = self._client
            self._client = None
        if client is not None:
            try:
                if client.is_connected:
                    await client.disconnect()
            except Exception:
                pass

    async def _ensure_connected(self, *, scan_timeout: float = 10.0) -> None:
        with self._lock:
            client = self._client
            address = self._address
        if client is not None and client.is_connected:
            return
        await self._connect(address=address, scan_timeout=scan_timeout)

    async def _send_packets(
        self,
        packets: list[ReplayPacket],
        *,
        delay_seconds: float,
        listen_seconds: float,
    ) -> tuple[list[SentProxyPacket], list[bytes]]:
        await self._ensure_connected()
        with self._lock:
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
                    await self._ensure_connected()
                    with self._lock:
                        client = self._client
                    if client is None:
                        raise RuntimeError("proxy disconnected and could not reconnect")
                proxy_pdu = make_network_proxy_pdu(packet.network_pdu)
                await client.write_gatt_char(MESH_PROXY_DATA_IN_UUID, proxy_pdu, response=False)
                sent.append(SentProxyPacket(packet.name, packet.sequence, proxy_pdu))
                if delay_seconds > 0:
                    await asyncio.sleep(delay_seconds)
            if listen_seconds > 0:
                await asyncio.sleep(listen_seconds)
        except Exception as error:
            with self._lock:
                self._error = str(error)
            raise
        finally:
            if notify_started and client is not None:
                try:
                    await client.stop_notify(MESH_PROXY_DATA_OUT_UUID)
                except Exception:
                    pass

        return sent, notifications


class AsyncProxySession:
    """Async Mesh Proxy connection for Home Assistant and controller use."""

    def __init__(self) -> None:
        self._client = None
        self._address: str | None = None
        self._error: str | None = None
        self._lock = asyncio.Lock()

    def status(self) -> ProxyStatus:
        connected = self._client is not None and getattr(self._client, "is_connected", False)
        return ProxyStatus(connected=connected, address=self._address, error=self._error)

    async def connect(self, address: str, *, scan_timeout: float = 10.0) -> ProxyStatus:
        async with self._lock:
            await self._connect(address=address, scan_timeout=scan_timeout)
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
                        await self._connect(address=self._address, scan_timeout=10.0)
                        client = self._client
                        if client is None:
                            raise RuntimeError("proxy disconnected and could not reconnect")
                    proxy_pdu = make_network_proxy_pdu(packet.network_pdu)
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

    async def _connect(self, *, address: str | None, scan_timeout: float) -> None:
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError as error:
            raise RuntimeError(
                "Bleak is required for proxy sending. Install with `python3 -m pip install bleak`."
            ) from error

        device = address
        if device is None:
            discovered = await BleakScanner.discover(
                timeout=scan_timeout,
                service_uuids=[MESH_PROXY_SERVICE_UUID],
            )
            if not discovered:
                raise RuntimeError("no Bluetooth Mesh Proxy devices advertising service 0x1828 were found")
            device = discovered[0]

        await self._disconnect()
        client = BleakClient(device)
        await client.connect()
        self._client = client
        self._address = device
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
        if self._address is None:
            raise RuntimeError("proxy address has not been selected")
        await self._connect(address=self._address, scan_timeout=10.0)
