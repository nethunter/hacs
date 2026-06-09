from __future__ import annotations

CONFIG_COMPOSITION_DATA_GET = bytes.fromhex("8008")
CONFIG_APPKEY_ADD = bytes.fromhex("00")
CONFIG_MODEL_APP_BIND = bytes.fromhex("803d")
CONFIG_MODEL_SUBSCRIPTION_ADD = bytes.fromhex("801b")
CONFIG_NODE_RESET = bytes.fromhex("8049")


def build_composition_data_get(page: int = 0) -> bytes:
    if not 0 <= page <= 0xFF:
        raise ValueError("page must fit in one byte")
    return CONFIG_COMPOSITION_DATA_GET + bytes([page])


def build_appkey_add(*, netkey_index: int, appkey_index: int, application_key: bytes) -> bytes:
    if len(application_key) != 16:
        raise ValueError("application_key must be 16 bytes")
    return CONFIG_APPKEY_ADD + _pack_key_indexes(netkey_index, appkey_index) + application_key


def build_model_app_bind(
    *,
    element_address: int,
    appkey_index: int,
    model_id: int,
    company_id: int | None = None,
) -> bytes:
    payload = (
        CONFIG_MODEL_APP_BIND
        + _address_bytes(element_address)
        + appkey_index.to_bytes(2, "little")
    )
    if company_id is None:
        return payload + model_id.to_bytes(2, "little")
    return payload + company_id.to_bytes(2, "little") + model_id.to_bytes(2, "little")


def build_model_subscription_add(
    *,
    element_address: int,
    subscription_address: int,
    model_id: int,
    company_id: int | None = None,
) -> bytes:
    payload = (
        CONFIG_MODEL_SUBSCRIPTION_ADD
        + _address_bytes(element_address)
        + _address_bytes(subscription_address)
    )
    if company_id is None:
        return payload + model_id.to_bytes(2, "little")
    return payload + company_id.to_bytes(2, "little") + model_id.to_bytes(2, "little")


def build_node_reset() -> bytes:
    return CONFIG_NODE_RESET


def _pack_key_indexes(first: int, second: int) -> bytes:
    if not 0 <= first <= 0x0FFF or not 0 <= second <= 0x0FFF:
        raise ValueError("key indexes must fit in 12 bits")
    return bytes(
        [
            first & 0xFF,
            ((first >> 8) & 0x0F) | ((second & 0x0F) << 4),
            (second >> 4) & 0xFF,
        ]
    )


def _address_bytes(address: int) -> bytes:
    if not 0 <= address <= 0xFFFF:
        raise ValueError("address must fit in 16 bits")
    return address.to_bytes(2, "little")
