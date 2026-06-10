from __future__ import annotations

from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESCCM
from cryptography.hazmat.primitives.cmac import CMAC


@dataclass(frozen=True)
class NetworkKeys:
    nid: int
    encryption_key: bytes
    privacy_key: bytes


def aes_cmac(key: bytes, message: bytes) -> bytes:
    cmac = CMAC(algorithms.AES(key))
    cmac.update(message)
    return cmac.finalize()


def s1(message: bytes) -> bytes:
    return aes_cmac(bytes(16), message)


def k1(secret: bytes, salt: bytes, info: bytes) -> bytes:
    t = aes_cmac(salt, secret)
    return aes_cmac(t, info)


def k2(network_key: bytes, p: bytes = b"\x00") -> NetworkKeys:
    salt = s1(b"smk2")
    t = aes_cmac(salt, network_key)
    t1 = aes_cmac(t, p + b"\x01")
    t2 = aes_cmac(t, t1 + p + b"\x02")
    t3 = aes_cmac(t, t2 + p + b"\x03")
    material = (int.from_bytes(t1 + t2 + t3, "big") & ((1 << 263) - 1)).to_bytes(33, "big")
    return NetworkKeys(
        nid=material[0] & 0x7F,
        encryption_key=material[1:17],
        privacy_key=material[17:33],
    )


def k4(application_key: bytes) -> int:
    salt = s1(b"smk4")
    t = aes_cmac(salt, application_key)
    return aes_cmac(t, b"id6" + b"\x01")[-1] & 0x3F


def aes_ecb_encrypt(key: bytes, message: bytes) -> bytes:
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return encryptor.update(message) + encryptor.finalize()


def _validate_mesh_addresses(*, sequence: int, source: int, destination: int, iv_index: int, ttl: int) -> None:
    if not 0 <= sequence <= 0xFFFFFF:
        raise ValueError("sequence must fit in 24 bits")
    if not 0 <= source <= 0xFFFF:
        raise ValueError("source must fit in 16 bits")
    if not 0 <= destination <= 0xFFFF:
        raise ValueError("destination must fit in 16 bits")
    if not 0 <= iv_index <= 0xFFFFFFFF:
        raise ValueError("iv_index must fit in 32 bits")
    if not 0 <= ttl <= 0x7F:
        raise ValueError("ttl must fit in 7 bits")


def _encode_unsegmented_message(
    *,
    network_key: bytes,
    access_payload: bytes,
    sequence: int,
    source: int,
    destination: int,
    iv_index: int,
    ttl: int,
    application_nonce_prefix: bytes,
    lower_transport_prefix: bytes,
    encrypt_key: bytes,
) -> bytes:
    _validate_mesh_addresses(
        sequence=sequence,
        source=source,
        destination=destination,
        iv_index=iv_index,
        ttl=ttl,
    )

    keys = k2(network_key)
    ctl = 0

    sequence_bytes = sequence.to_bytes(3, "big")
    source_bytes = source.to_bytes(2, "big")
    destination_bytes = destination.to_bytes(2, "big")
    iv_index_bytes = iv_index.to_bytes(4, "big")

    application_nonce = application_nonce_prefix + sequence_bytes + source_bytes + destination_bytes + iv_index_bytes
    encrypted_access_payload = AESCCM(encrypt_key, tag_length=4).encrypt(
        application_nonce,
        access_payload,
        None,
    )
    lower_transport_pdu = lower_transport_prefix + encrypted_access_payload

    network_nonce = (
        b"\x00"
        + bytes([(ctl << 7) | ttl])
        + sequence_bytes
        + source_bytes
        + b"\x00\x00"
        + iv_index_bytes
    )
    encrypted_network_payload = AESCCM(keys.encryption_key, tag_length=4).encrypt(
        network_nonce,
        destination_bytes + lower_transport_pdu,
        None,
    )

    privacy_random = encrypted_network_payload[:7]
    pecb = aes_ecb_encrypt(keys.privacy_key, b"\x00" * 5 + iv_index_bytes + privacy_random)
    ctl_ttl_seq_src = bytes([(ctl << 7) | ttl]) + sequence_bytes + source_bytes
    obfuscated = bytes(left ^ right for left, right in zip(ctl_ttl_seq_src, pecb[:6]))

    ivi = (iv_index >> 31) & 0x01
    return bytes([(ivi << 7) | keys.nid]) + obfuscated + encrypted_network_payload


def encode_unsegmented_access_message(
    *,
    network_key: bytes,
    application_key: bytes,
    access_payload: bytes,
    sequence: int,
    source: int,
    destination: int,
    iv_index: int = 0,
    ttl: int = 6,
) -> bytes:
    """Encode an unsegmented Bluetooth Mesh access message as a Network PDU."""
    aid = k4(application_key)
    return _encode_unsegmented_message(
        network_key=network_key,
        access_payload=access_payload,
        sequence=sequence,
        source=source,
        destination=destination,
        iv_index=iv_index,
        ttl=ttl,
        application_nonce_prefix=b"\x01\x00",
        lower_transport_prefix=bytes([0x40 | aid]),
        encrypt_key=application_key,
    )


def encode_unsegmented_device_message(
    *,
    network_key: bytes,
    device_key: bytes,
    access_payload: bytes,
    sequence: int,
    source: int,
    destination: int,
    iv_index: int = 0,
    ttl: int = 6,
) -> bytes:
    """Encode an unsegmented Bluetooth Mesh device-key access message."""
    return _encode_unsegmented_message(
        network_key=network_key,
        access_payload=access_payload,
        sequence=sequence,
        source=source,
        destination=destination,
        iv_index=iv_index,
        ttl=ttl,
        application_nonce_prefix=b"\x02\x00",
        lower_transport_prefix=b"\x00",
        encrypt_key=device_key,
    )
