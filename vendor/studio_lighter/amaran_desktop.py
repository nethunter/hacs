from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path


DEFAULT_AMARAN_DB = Path.home() / "Library/Application Support/amaran Desktop/30484_secure_id/amaran.db"


@dataclass(frozen=True)
class AmaranMeshCredentials:
    network_key: bytes
    application_key: bytes


def load_mesh_credentials(path: Path = DEFAULT_AMARAN_DB) -> AmaranMeshCredentials:
    if not path.exists():
        raise FileNotFoundError(f"Amaran Desktop DB not found: {path}")

    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute("select net_key, app_key from mesh limit 1").fetchone()
    finally:
        connection.close()

    if row is None:
        raise ValueError("Amaran Desktop DB has no mesh key row")

    return AmaranMeshCredentials(
        network_key=_decode_hex_field(row["net_key"], "net_key"),
        application_key=_decode_hex_field(row["app_key"], "app_key"),
    )


def _decode_hex_field(value: object, field_name: str) -> bytes:
    if isinstance(value, bytes):
        raw = value
    else:
        raw = str(value).removeprefix("0x").replace(" ", "").strip()
        try:
            raw = bytes.fromhex(raw)
        except ValueError as error:
            raise ValueError(f"invalid {field_name} hex value") from error

    if len(raw) != 16:
        raise ValueError(f"{field_name} must be 16 bytes")
    return raw
