from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESCCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .mesh_crypto import aes_cmac, k1, s1
from .constants import (
    MESH_PROVISIONING_DATA_IN_UUID,
    MESH_PROVISIONING_DATA_OUT_UUID,
    MESH_PROVISIONING_SERVICE_UUID,
)
PB_GATT_PROVISIONING_PDU = 0x03

PDU_INVITE = 0x00
PDU_CAPABILITIES = 0x01
PDU_START = 0x02
PDU_PUBLIC_KEY = 0x03
PDU_CONFIRMATION = 0x05
PDU_RANDOM = 0x06
PDU_DATA = 0x07
PDU_COMPLETE = 0x08
PDU_FAILED = 0x09

PROVISIONING_ERROR_NAMES = {
    0x01: "Invalid PDU",
    0x02: "Invalid Format",
    0x03: "Confirmation Failed",
    0x04: "Out of Resources",
    0x05: "Decryption Failed",
    0x06: "Unexpected Error",
    0x07: "Cannot Assign Addresses",
}


@dataclass(frozen=True)
class ProvisioningCapabilities:
    element_count: int
    algorithms: int
    public_key_type: int
    static_oob_type: int
    output_oob_size: int
    output_oob_action: int
    input_oob_size: int
    input_oob_action: int


@dataclass(frozen=True)
class ProvisioningSecrets:
    confirmation_salt: bytes
    confirmation_key: bytes
    provisioning_salt: bytes
    session_key: bytes
    session_nonce: bytes
    device_key: bytes


@dataclass(frozen=True)
class ProvisioningResult:
    device_key: bytes
    element_count: int


async def provision_device(
    *,
    address: Any,
    network_key: bytes,
    application_key: bytes,
    unicast_address: int,
    iv_index: int = 0,
    netkey_index: int = 0,
    attention_duration: int = 0,
    timeout: float = 15.0,
    debug: bool = False,
) -> ProvisioningResult:
    try:
        from bleak import BleakClient
        from bleak_retry_connector import establish_connection
    except ImportError as error:
        raise RuntimeError("Bleak and bleak-retry-connector are required for provisioning.") from error

    queue: asyncio.Queue[bytes] = asyncio.Queue()

    def handle_notification(_: int, data: bytearray) -> None:
        if debug:
            print(f"provision rx pb-gatt={bytes(data).hex()}")
        queue.put_nowait(bytes(data))

    client = await establish_connection(
        BleakClient,
        address,
        "Studio Lighter provisioning",
        use_services_cache=False,
        services=[MESH_PROVISIONING_SERVICE_UUID],
        timeout=timeout,
    )
    try:
        _require_characteristics(
            client,
            (MESH_PROVISIONING_DATA_IN_UUID, MESH_PROVISIONING_DATA_OUT_UUID),
            context="provisioning",
        )
        await client.start_notify(MESH_PROVISIONING_DATA_OUT_UUID, handle_notification)
        try:
            invite = build_invite_pdu(attention_duration)
            await _write_provisioning_pdu(client, invite, debug=debug)

            capabilities_pdu = await _read_provisioning_pdu(queue, PDU_CAPABILITIES, timeout)
            if debug:
                print(f"provision capabilities={capabilities_pdu.hex()}")
            capabilities = parse_capabilities_pdu(capabilities_pdu)
            if not capabilities.algorithms & 0x0001:
                raise RuntimeError("device does not support Bluetooth Mesh FIPS P-256 provisioning")
            if capabilities.public_key_type or capabilities.static_oob_type or capabilities.output_oob_size or capabilities.input_oob_size:
                raise RuntimeError("only no-OOB provisioning is implemented")

            start = build_start_pdu()
            await _write_provisioning_pdu(client, start, debug=debug)

            private_key = ec.generate_private_key(ec.SECP256R1())
            public_key = _public_key_bytes(private_key.public_key())
            public_key_pdu = bytes([PDU_PUBLIC_KEY]) + public_key
            await _write_provisioning_pdu(client, public_key_pdu, debug=debug)

            device_public_key_pdu = await _read_provisioning_pdu(queue, PDU_PUBLIC_KEY, timeout)
            if debug:
                print(f"provision device_public_key={device_public_key_pdu.hex()}")
            device_public_key = ec.EllipticCurvePublicKey.from_encoded_point(
                ec.SECP256R1(),
                b"\x04" + device_public_key_pdu[1:],
            )
            ecdh_secret = private_key.exchange(ec.ECDH(), device_public_key)

            confirmation_inputs = build_confirmation_inputs(
                invite_pdu=invite,
                capabilities_pdu=capabilities_pdu,
                start_pdu=start,
                provisioner_public_key_pdu=public_key_pdu,
                device_public_key_pdu=device_public_key_pdu,
            )
            confirmation_salt = s1(confirmation_inputs)
            confirmation_key = k1(ecdh_secret, confirmation_salt, b"prck")
            provisioner_random = os.urandom(16)
            auth_value = bytes(16)
            provisioner_confirmation = aes_cmac(confirmation_key, provisioner_random + auth_value)
            if debug:
                print(f"provision confirmation_inputs={confirmation_inputs.hex()}")
                print(f"provision confirmation_salt={confirmation_salt.hex()}")
                print(f"provision confirmation={provisioner_confirmation.hex()}")
            await _write_provisioning_pdu(
                client,
                bytes([PDU_CONFIRMATION]) + provisioner_confirmation,
                debug=debug,
            )

            device_confirmation_pdu = await _read_provisioning_pdu(queue, PDU_CONFIRMATION, timeout)
            if debug:
                print(f"provision device_confirmation={device_confirmation_pdu.hex()}")
                print(f"provision random={provisioner_random.hex()}")
            await _write_provisioning_pdu(client, bytes([PDU_RANDOM]) + provisioner_random, debug=debug)
            device_random_pdu = await _read_provisioning_pdu(queue, PDU_RANDOM, timeout)
            device_random = device_random_pdu[1:]

            expected_confirmation = aes_cmac(confirmation_key, device_random + auth_value)
            if device_confirmation_pdu[1:] != expected_confirmation:
                raise RuntimeError("device provisioning confirmation did not verify")

            provisioning_salt = s1(confirmation_salt + provisioner_random + device_random)
            session_key = k1(ecdh_secret, provisioning_salt, b"prsk")
            session_nonce = k1(ecdh_secret, provisioning_salt, b"prsn")[-13:]
            device_key = k1(ecdh_secret, provisioning_salt, b"prdk")

            provisioning_data = build_provisioning_data(
                network_key=network_key,
                netkey_index=netkey_index,
                flags=0,
                iv_index=iv_index,
                unicast_address=unicast_address,
            )
            encrypted_data = AESCCM(session_key, tag_length=8).encrypt(
                session_nonce,
                provisioning_data,
                None,
            )
            await _write_provisioning_pdu(client, bytes([PDU_DATA]) + encrypted_data, debug=debug)

            complete = await _read_provisioning_pdu(queue, (PDU_COMPLETE, PDU_FAILED), timeout)
            if complete[0] == PDU_FAILED:
                error_code = complete[1] if len(complete) > 1 else 0
                raise RuntimeError(_format_provisioning_error(error_code))

            return ProvisioningResult(device_key=device_key, element_count=capabilities.element_count)
        finally:
            await client.stop_notify(MESH_PROVISIONING_DATA_OUT_UUID)
    finally:
        await client.disconnect()


def build_invite_pdu(attention_duration: int = 0) -> bytes:
    if not 0 <= attention_duration <= 0xFF:
        raise ValueError("attention_duration must fit in one byte")
    return bytes([PDU_INVITE, attention_duration])


def build_start_pdu() -> bytes:
    # Algorithm=P-256, no OOB public key, no OOB authentication.
    return bytes([PDU_START, 0x00, 0x00, 0x00, 0x00, 0x00])


def parse_capabilities_pdu(pdu: bytes) -> ProvisioningCapabilities:
    if len(pdu) != 12 or pdu[0] != PDU_CAPABILITIES:
        raise ValueError("invalid provisioning capabilities PDU")
    return ProvisioningCapabilities(
        element_count=pdu[1],
        algorithms=int.from_bytes(pdu[2:4], "big"),
        public_key_type=pdu[4],
        static_oob_type=pdu[5],
        output_oob_size=pdu[6],
        output_oob_action=int.from_bytes(pdu[7:9], "big"),
        input_oob_size=pdu[9],
        input_oob_action=int.from_bytes(pdu[10:12], "big"),
    )


def build_provisioning_data(
    *,
    network_key: bytes,
    netkey_index: int,
    flags: int,
    iv_index: int,
    unicast_address: int,
) -> bytes:
    if len(network_key) != 16:
        raise ValueError("network_key must be 16 bytes")
    if not 0 <= netkey_index <= 0x0FFF:
        raise ValueError("netkey_index must fit in 12 bits")
    if not 0 <= flags <= 0xFF:
        raise ValueError("flags must fit in one byte")
    if not 0 <= iv_index <= 0xFFFFFFFF:
        raise ValueError("iv_index must fit in 32 bits")
    if not 1 <= unicast_address <= 0x7FFF:
        raise ValueError("unicast_address must be a unicast address")

    return (
        network_key
        + netkey_index.to_bytes(2, "big")
        + bytes([flags])
        + iv_index.to_bytes(4, "big")
        + unicast_address.to_bytes(2, "big")
    )


def build_confirmation_inputs(
    *,
    invite_pdu: bytes,
    capabilities_pdu: bytes,
    start_pdu: bytes,
    provisioner_public_key_pdu: bytes,
    device_public_key_pdu: bytes,
) -> bytes:
    """Build confirmation inputs from provisioning PDU parameters, excluding type bytes."""
    _require_pdu(invite_pdu, PDU_INVITE)
    _require_pdu(capabilities_pdu, PDU_CAPABILITIES)
    _require_pdu(start_pdu, PDU_START)
    _require_pdu(provisioner_public_key_pdu, PDU_PUBLIC_KEY)
    _require_pdu(device_public_key_pdu, PDU_PUBLIC_KEY)
    return (
        invite_pdu[1:]
        + capabilities_pdu[1:]
        + start_pdu[1:]
        + provisioner_public_key_pdu[1:]
        + device_public_key_pdu[1:]
    )


def wrap_pb_gatt_pdu(provisioning_pdu: bytes) -> bytes:
    return bytes([PB_GATT_PROVISIONING_PDU]) + provisioning_pdu


def unwrap_pb_gatt_pdu(data: bytes) -> bytes:
    if not data or data[0] != PB_GATT_PROVISIONING_PDU:
        raise ValueError("not a complete PB-GATT provisioning PDU")
    return data[1:]


def _public_key_bytes(public_key: ec.EllipticCurvePublicKey) -> bytes:
    encoded = public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    if encoded[0] != 0x04 or len(encoded) != 65:
        raise ValueError("unexpected P-256 public key encoding")
    return encoded[1:]


def _require_pdu(pdu: bytes, pdu_type: int) -> None:
    if not pdu or pdu[0] != pdu_type:
        raise ValueError(f"expected provisioning PDU type 0x{pdu_type:02x}")


def _format_provisioning_error(error_code: int) -> str:
    name = PROVISIONING_ERROR_NAMES.get(error_code, "Unknown")
    return f"device provisioning failed with error code {error_code} ({name})"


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


async def _write_provisioning_pdu(client: object, pdu: bytes, *, debug: bool = False) -> None:
    wrapped = wrap_pb_gatt_pdu(pdu)
    if debug:
        print(f"provision tx pb-gatt={wrapped.hex()}")
    await client.write_gatt_char(MESH_PROVISIONING_DATA_IN_UUID, wrapped, response=False)


async def _read_provisioning_pdu(
    queue: asyncio.Queue[bytes],
    pdu_type: int | tuple[int, ...],
    timeout: float,
) -> bytes:
    expected = (pdu_type,) if isinstance(pdu_type, int) else pdu_type
    while True:
        raw = await asyncio.wait_for(queue.get(), timeout=timeout)
        pdu = unwrap_pb_gatt_pdu(raw)
        if pdu and pdu[0] == PDU_FAILED:
            error_code = pdu[1] if len(pdu) > 1 else 0
            raise RuntimeError(_format_provisioning_error(error_code))
        if pdu and pdu[0] in expected:
            return pdu
