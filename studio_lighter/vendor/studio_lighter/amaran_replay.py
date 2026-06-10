from __future__ import annotations

from dataclasses import dataclass

from .constants import (
    AMARAN_CCT_MAX_KELVIN,
    AMARAN_CCT_MAX_TINT,
    AMARAN_CCT_MIN_KELVIN,
    AMARAN_CCT_MIN_TINT,
    DEFAULT_GROUP_ADDRESS,
)
from .mesh_crypto import encode_unsegmented_access_message


AMARAN_GROUP_POWER_ON_ACCESS = bytes.fromhex("260e00000000000000000e")
AMARAN_GROUP_POWER_OFF_ACCESS = bytes.fromhex("260a00000000000000000a")
AMARAN_POWER_ON_ACCESS = bytes.fromhex("268d00000000000000018c")
AMARAN_POWER_OFF_ACCESS = bytes.fromhex("268c00000000000000008c")
# Backward-compatible aliases for older capture notes and tests.
AMARAN_STATUS_REFRESH_ACCESS = AMARAN_GROUP_POWER_ON_ACCESS
AMARAN_STATUS_POLL_ACCESS = AMARAN_GROUP_POWER_OFF_ACCESS
AMARAN_BLACK_ACCESS = bytes.fromhex("2624a00000000000000084")
AMARAN_RED_ACCESS = bytes.fromhex("261ea0000000000000fa84")
AMARAN_YELLOW_ACCESS = bytes.fromhex("26dca000000000803efa84")
AMARAN_WHITE_ACCESS = bytes.fromhex("268ba0000000a08f3efa84")
AMARAN_CYAN_ACCESS = bytes.fromhex("2691a0000000a08f3e0084")
AMARAN_BLUE_ACCESS = bytes.fromhex("26d3a0000000a00f000084")
AMARAN_PURPLE_ACCESS = bytes.fromhex("26cda0000000a00f00fa84")
AMARAN_ORANGE_ACCESS = bytes.fromhex("267da000000000401ffa84")
AMARAN_RGB_400000_ACCESS = bytes.fromhex("2622a00000000000c03e84")
AMARAN_RGB_40C000_ACCESS = bytes.fromhex("2661a00000000010ef3e84")
AMARAN_RGB_40C0FF_ACCESS = bytes.fromhex("2610a0000000a01fef3e84")
AMARAN_CCT_5000K_ACCESS = bytes.fromhex("26a40000000040419f0282")
AMARAN_CCT_5600K_ACCESS = bytes.fromhex("2668000000004001a30282")
# Green/magenta tint axis is symmetric around 0x40: 0x00 full magenta, 0x80 full
# green, with the CCT LSB nudging by one at the extremes. Endpoints captured in
# amaran-desktop-9.pcapng (TT sweep 0x00/0x20/0x40/0x80) and confirmed live.
AMARAN_CCT_5600K_MAGENTA_0_5_ACCESS = bytes.fromhex("2648000000002001a30282")
AMARAN_CCT_5600K_MAGENTA_1_ACCESS = bytes.fromhex("2627000000000000a30282")
AMARAN_CCT_5600K_GREEN_1_ACCESS = bytes.fromhex("26a9000000008002a30282")
AMARAN_CCT_5000K_BRIGHTNESS_89_ACCESS = bytes.fromhex("26800000000040419fde82")
AMARAN_CCT_6500K_BRIGHTNESS_93_ACCESS = bytes.fromhex("26f30000000040a1a8e882")
# CCT + brightness anchors from amaran-desktop-cct-changes.pcapng (annotated).
AMARAN_CCT_5000K_BRIGHTNESS_25_ACCESS = bytes.fromhex("26e00000000040419f3e82")
AMARAN_CCT_6500K_BRIGHTNESS_25_ACCESS = bytes.fromhex("26490000000040a1a83e82")
AMARAN_CCT_5000K_BRIGHTNESS_85_ACCESS = bytes.fromhex("26760000000040419fd482")
AMARAN_CCT_3200K_BRIGHTNESS_85_ACCESS = bytes.fromhex("262b00000000400194d482")
AMARAN_CCT_3200K_MAGENTA_1_BRIGHTNESS_85_ACCESS = bytes.fromhex("26ea00000000000094d482")
AMARAN_CCT_3200K_GREEN_1_BRIGHTNESS_85_ACCESS = bytes.fromhex("266c00000000800294d482")
# "Remove device" / factory unprovision command. After this is delivered to the
# fixture it leaves the mesh and re-advertises Mesh Provisioning service 0x1827.
AMARAN_REMOVE_DEVICE_ACCESS = bytes.fromhex("269d00000000000000009d")
AMARAN_BRIGHTNESS_11_ACCESS = bytes.fromhex("262a000000000000801b8f")
AMARAN_BRIGHTNESS_0_ACCESS = bytes.fromhex("268f00000000000000008f")
AMARAN_BRIGHTNESS_25_ACCESS = bytes.fromhex("264d000000000000803e8f")
AMARAN_BRIGHTNESS_50_ACCESS = bytes.fromhex("260c000000000000007d8f")
AMARAN_BRIGHTNESS_75_ACCESS = bytes.fromhex("26ca00000000000080bb8f")
AMARAN_BRIGHTNESS_85_ACCESS = bytes.fromhex("26e300000000000080d48f")
AMARAN_BRIGHTNESS_89_ACCESS = bytes.fromhex("26ed00000000000080de8f")
AMARAN_BRIGHTNESS_100_ACCESS = bytes.fromhex("268900000000000000fa8f")
AMARAN_RGB_000000_BRIGHTNESS_50_ACCESS = bytes.fromhex("26e3401f00000000000084")
AMARAN_RGB_FF0000_BRIGHTNESS_50_ACCESS = bytes.fromhex("26dd401f0000000000fa84")
AMARAN_RGB_00FF00_BRIGHTNESS_50_ACCESS = bytes.fromhex("26a1401f000000803e0084")
AMARAN_RGB_0000FF_BRIGHTNESS_50_ACCESS = bytes.fromhex("2692401f0000a00f000084")
AMARAN_RGB_00BB00_BRIGHTNESS_50_ACCESS = bytes.fromhex("26e0401f000000d02d0084")
AMARAN_RGB_00BBFF_BRIGHTNESS_50_ACCESS = bytes.fromhex("268f401f0000a0df2d0084")
AMARAN_RGB_000000_BRIGHTNESS_100_ACCESS = bytes.fromhex("2642803e00000000000084")
AMARAN_RGB_FF0000_BRIGHTNESS_100_ACCESS = bytes.fromhex("263c803e0000000000fa84")
AMARAN_RGB_00FF00_BRIGHTNESS_100_ACCESS = bytes.fromhex("2600803e000000803e0084")
AMARAN_RGB_0000FF_BRIGHTNESS_100_ACCESS = bytes.fromhex("26f1803e0000a00f000084")
AMARAN_RGB_00BB00_BRIGHTNESS_100_ACCESS = bytes.fromhex("263f803e000000d02d0084")
AMARAN_RGB_00BBFF_BRIGHTNESS_100_ACCESS = bytes.fromhex("26ee803e0000a0df2d0084")
AMARAN_RGB_FFFFFF_BRIGHTNESS_100_ACCESS = bytes.fromhex("26a9803e0000a08f3efa84")
AMARAN_HSIC_H0_S100_BRIGHTNESS_50_ACCESS = bytes.fromhex("2638000000051c19007d81")
AMARAN_HSIC_H60_S100_BRIGHTNESS_50_ACCESS = bytes.fromhex("26bf000000051c99077d81")
AMARAN_HSIC_H120_S100_BRIGHTNESS_50_ACCESS = bytes.fromhex("2647000000051c190f7d81")
AMARAN_HSIC_H240_S100_BRIGHTNESS_50_ACCESS = bytes.fromhex("2656000000051c191e7d81")
AMARAN_HSIC_H300_S100_BRIGHTNESS_50_ACCESS = bytes.fromhex("26dd000000051c99257d81")
AMARAN_HSIC_H360_S100_BRIGHTNESS_50_ACCESS = bytes.fromhex("2665000000051c192d7d81")
AMARAN_HSIC_H197_S100_BRIGHTNESS_50_ACCESS = bytes.fromhex("26f0000000051cb9187d81")
AMARAN_HSIC_H197_S50_BRIGHTNESS_50_ACCESS = bytes.fromhex("2663000000059cac187d81")
AMARAN_HSIC_H197_S50_BRIGHTNESS_89_ACCESS = bytes.fromhex("2644000000059cac98de81")
AMARAN_CAPTURED_RGB_ACCESS = {
    "000000": AMARAN_BLACK_ACCESS,
    "ff0000": AMARAN_RED_ACCESS,
    "ffff00": AMARAN_YELLOW_ACCESS,
    "ffffff": AMARAN_WHITE_ACCESS,
    "00ffff": AMARAN_CYAN_ACCESS,
    "0000ff": AMARAN_BLUE_ACCESS,
    "ff6600": AMARAN_ORANGE_ACCESS,
    "400000": AMARAN_RGB_400000_ACCESS,
    "40c000": AMARAN_RGB_40C000_ACCESS,
    "40c0ff": AMARAN_RGB_40C0FF_ACCESS,
}
AMARAN_CAPTURED_RGB_BRIGHTNESS_ACCESS = {
    ("000000", 50): AMARAN_RGB_000000_BRIGHTNESS_50_ACCESS,
    ("ff0000", 50): AMARAN_RGB_FF0000_BRIGHTNESS_50_ACCESS,
    ("00ff00", 50): AMARAN_RGB_00FF00_BRIGHTNESS_50_ACCESS,
    ("0000ff", 50): AMARAN_RGB_0000FF_BRIGHTNESS_50_ACCESS,
    ("00bb00", 50): AMARAN_RGB_00BB00_BRIGHTNESS_50_ACCESS,
    ("00bbff", 50): AMARAN_RGB_00BBFF_BRIGHTNESS_50_ACCESS,
    ("000000", 100): AMARAN_RGB_000000_BRIGHTNESS_100_ACCESS,
    ("ff0000", 100): AMARAN_RGB_FF0000_BRIGHTNESS_100_ACCESS,
    ("00ff00", 100): AMARAN_RGB_00FF00_BRIGHTNESS_100_ACCESS,
    ("0000ff", 100): AMARAN_RGB_0000FF_BRIGHTNESS_100_ACCESS,
    ("00bb00", 100): AMARAN_RGB_00BB00_BRIGHTNESS_100_ACCESS,
    ("00bbff", 100): AMARAN_RGB_00BBFF_BRIGHTNESS_100_ACCESS,
    ("ffffff", 100): AMARAN_RGB_FFFFFF_BRIGHTNESS_100_ACCESS,
}
AMARAN_CAPTURED_BRIGHTNESS_ACCESS = {
    0: AMARAN_BRIGHTNESS_0_ACCESS,
    11: AMARAN_BRIGHTNESS_11_ACCESS,
    25: AMARAN_BRIGHTNESS_25_ACCESS,
    50: AMARAN_BRIGHTNESS_50_ACCESS,
    75: AMARAN_BRIGHTNESS_75_ACCESS,
    85: AMARAN_BRIGHTNESS_85_ACCESS,
    89: AMARAN_BRIGHTNESS_89_ACCESS,
    100: AMARAN_BRIGHTNESS_100_ACCESS,
}
# Verified captured CCT + brightness vectors, all reproduced by build_cct_access.
# Tint endpoints (3200K, 85%) lock in the symmetric green/magenta encoding.
AMARAN_CAPTURED_CCT_BRIGHTNESS_ACCESS = {
    (5000, 0.0, 25): AMARAN_CCT_5000K_BRIGHTNESS_25_ACCESS,
    (6500, 0.0, 25): AMARAN_CCT_6500K_BRIGHTNESS_25_ACCESS,
    (5000, 0.0, 85): AMARAN_CCT_5000K_BRIGHTNESS_85_ACCESS,
    (3200, 0.0, 85): AMARAN_CCT_3200K_BRIGHTNESS_85_ACCESS,
    (3200, 1.0, 85): AMARAN_CCT_3200K_MAGENTA_1_BRIGHTNESS_85_ACCESS,
    (3200, -1.0, 85): AMARAN_CCT_3200K_GREEN_1_BRIGHTNESS_85_ACCESS,
    (5000, 0.0, 89): AMARAN_CCT_5000K_BRIGHTNESS_89_ACCESS,
    (6500, 0.0, 93): AMARAN_CCT_6500K_BRIGHTNESS_93_ACCESS,
}
AMARAN_CAPTURED_HSIC_ACCESS = {
    (0.0, 100.0, 50): AMARAN_HSIC_H0_S100_BRIGHTNESS_50_ACCESS,
    (60.0, 100.0, 50): AMARAN_HSIC_H60_S100_BRIGHTNESS_50_ACCESS,
    (120.0, 100.0, 50): AMARAN_HSIC_H120_S100_BRIGHTNESS_50_ACCESS,
    (197.0, 100.0, 50): AMARAN_HSIC_H197_S100_BRIGHTNESS_50_ACCESS,
    (240.0, 100.0, 50): AMARAN_HSIC_H240_S100_BRIGHTNESS_50_ACCESS,
    (300.0, 100.0, 50): AMARAN_HSIC_H300_S100_BRIGHTNESS_50_ACCESS,
    (360.0, 100.0, 50): AMARAN_HSIC_H360_S100_BRIGHTNESS_50_ACCESS,
    (197.0, 50.0, 50): AMARAN_HSIC_H197_S50_BRIGHTNESS_50_ACCESS,
    (197.0, 50.0, 89): AMARAN_HSIC_H197_S50_BRIGHTNESS_89_ACCESS,
}


def build_rgb_access(rgb: str, *, brightness: int | None = None) -> bytes:
    """Build Amaran Desktop-style opcode 0x26 access payload for a hex RGB color."""
    normalized_rgb = normalize_rgb(rgb)
    red, green, blue = parse_rgb(normalized_rgb)
    if brightness is not None:
        _validate_brightness(brightness)
        return build_vendor_color_access(_build_rgb_brightness_tail(red, green, blue, brightness))

    return build_vendor_color_access(_build_rgb_tail(red, green, blue))


def build_cct_access(kelvin: int, tint: float = 0.0, *, brightness: int | None = None) -> bytes:
    """Build Amaran Desktop-style opcode 0x26 access payload for CCT mode."""
    if not AMARAN_CCT_MIN_KELVIN <= kelvin <= AMARAN_CCT_MAX_KELVIN:
        raise ValueError(
            f"CCT kelvin must be between {AMARAN_CCT_MIN_KELVIN} and {AMARAN_CCT_MAX_KELVIN}"
        )
    if not AMARAN_CCT_MIN_TINT <= tint <= AMARAN_CCT_MAX_TINT:
        raise ValueError(f"CCT tint must be between {AMARAN_CCT_MIN_TINT:g} and {AMARAN_CCT_MAX_TINT:g}")
    if brightness is not None:
        _validate_brightness(brightness)
        anchor = AMARAN_CAPTURED_CCT_BRIGHTNESS_ACCESS.get((kelvin, tint, brightness))
        if anchor is not None:
            return anchor

    # Neutral CCT captures advance by 0x10 per 10K and keep the low nibble at
    # 0x1. Letting 5K half-steps produce low nibble 0x9 makes some fixtures
    # render a green-tinted intermediate state.
    cct_value = 0x9F41 + (round((kelvin - 5000) / 10) * 0x10)
    # Tint is a symmetric axis centered on 0x40: +1.0 (magenta) -> 0x00,
    # -1.0 (green) -> 0x80. The CCT value nudges by one LSB at the extremes.
    tint_byte = round(0x40 - (tint * 0x40))
    cct_value -= round(tint)

    params_tail = bytes(
        [
            0x00,
            0x00,
            0x00,
            0x00,
            tint_byte,
            cct_value & 0xFF,
            (cct_value >> 8) & 0xFF,
            _brightness_to_payload_byte(brightness) if brightness is not None else 0x02,
            0x82,
        ]
    )
    return build_vendor_color_access(params_tail)


def build_brightness_access(brightness: int) -> bytes:
    """Build a brightness-only opcode 0x26 payload."""
    _validate_brightness(brightness)
    return build_vendor_color_access(
        bytes(
            [
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                0x00,
                _brightness_fraction_marker(brightness),
                _brightness_to_payload_byte(brightness),
                0x8F,
            ]
        )
    )


def build_hsic_access(*, hue: float, saturation: float, brightness: int) -> bytes:
    """Return exact HSIC payloads decoded from captures.

    HSIC interpolation is intentionally not guessed yet; the current capture only
    proves three anchors around hue 197.
    """
    _validate_brightness(brightness)
    key = (float(hue), float(saturation), brightness)
    captured = AMARAN_CAPTURED_HSIC_ACCESS.get(key)
    if captured is not None:
        return captured
    if float(saturation) == 100.0 and brightness == 50:
        return build_vendor_color_access(_build_hsic_s100_brightness_50_tail(hue))
    raise ValueError("HSIC payload is only decoded for saturation 100 at brightness 50, plus captured anchors")


def parse_rgb(rgb: str) -> tuple[int, int, int]:
    value = normalize_rgb(rgb)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def normalize_rgb(rgb: str) -> str:
    value = rgb.removeprefix("#").lower()
    if len(value) != 6:
        raise ValueError("RGB value must be 6 hex characters")
    try:
        int(value, 16)
    except ValueError as error:
        raise ValueError("RGB value must contain only hex characters") from error
    return value


def _scale_linear(percent: int, maximum: int) -> int:
    return round((percent / 100) * maximum)


def _build_rgb_tail(red: int, green: int, blue: int) -> bytes:
    return _build_rgb_tail_with_prefix(red, green, blue, 0xA0, 0x00)


def _build_rgb_brightness_tail(red: int, green: int, blue: int, brightness: int) -> bytes:
    return _build_rgb_tail_with_prefix(
        red,
        green,
        blue,
        _scale_linear(brightness, 0x80),
        _scale_linear(brightness, 0x3E),
    )


def _build_rgb_tail_with_prefix(red: int, green: int, blue: int, byte0: int, byte1: int) -> bytes:
    red_fixed = round(red * 1000 / 255)
    green_fixed = round(green * 1000 / 255)
    blue_fixed = round(blue * 4000 / 255)
    return bytes(
        [
            byte0,
            byte1,
            0x00,
            0x00,
            blue_fixed & 0xFF,
            ((green_fixed & 0x0F) << 4) | ((blue_fixed >> 8) & 0x0F),
            ((red_fixed & 0x03) << 6) | ((green_fixed >> 4) & 0x3F),
            (red_fixed >> 2) & 0xFF,
            0x84,
        ]
    )


def _build_hsic_s100_brightness_50_tail(hue: float) -> bytes:
    clamped_hue = min(max(float(hue), 0.0), 360.0)
    hue_value = round(25 + (clamped_hue * 32))
    return bytes(
        [
            0x00,
            0x00,
            0x00,
            0x05,
            0x1C,
            hue_value & 0xFF,
            (hue_value >> 8) & 0xFF,
            0x7D,
            0x81,
        ]
    )


def _validate_brightness(brightness: int) -> None:
    if not 0 <= brightness <= 100:
        raise ValueError("brightness must be between 0 and 100")


def _brightness_to_payload_byte(brightness: int) -> int:
    # Captured values map brightness percent to floor(percent * 2.5).
    return int(brightness * 250 / 100)


def _brightness_fraction_marker(brightness: int) -> int:
    return 0x80 if brightness % 2 else 0x00


@dataclass(frozen=True)
class ReplayPacket:
    name: str
    sequence: int
    access_payload: bytes
    network_pdu: bytes

    @property
    def mesh_message_ad_type(self) -> int:
        return 0x2A


def build_power_on_off_packets(
    *,
    network_key: bytes,
    application_key: bytes,
    first_sequence: int,
    source: int = 1,
    destination: int = DEFAULT_GROUP_ADDRESS,
    iv_index: int = 0,
    ttl: int = 6,
) -> list[ReplayPacket]:
    """Build captured Amaran power-on and power-off access packets."""
    return [
        _build_packet(
            name="power-on",
            access_payload=AMARAN_POWER_ON_ACCESS,
            sequence=first_sequence,
            network_key=network_key,
            application_key=application_key,
            source=source,
            destination=destination,
            iv_index=iv_index,
            ttl=ttl,
        ),
        _build_packet(
            name="power-off",
            access_payload=AMARAN_POWER_OFF_ACCESS,
            sequence=first_sequence + 1,
            network_key=network_key,
            application_key=application_key,
            source=source,
            destination=destination,
            iv_index=iv_index,
            ttl=ttl,
        ),
    ]


def build_green_on_off_packets(**kwargs) -> list[ReplayPacket]:
    """Deprecated alias for build_power_on_off_packets."""
    return build_power_on_off_packets(**kwargs)


def build_blue_packet(
    *,
    network_key: bytes,
    application_key: bytes,
    sequence: int,
    source: int = 1,
    destination: int = DEFAULT_GROUP_ADDRESS,
    iv_index: int = 0,
    ttl: int = 6,
) -> ReplayPacket:
    return _build_packet(
        name="blue",
        access_payload=AMARAN_BLUE_ACCESS,
        sequence=sequence,
        network_key=network_key,
        application_key=application_key,
        source=source,
        destination=destination,
        iv_index=iv_index,
        ttl=ttl,
    )


def build_vendor_color_access(params_tail: bytes) -> bytes:
    """Build opcode 0x26 color/control payload from 9 bytes after checksum."""
    if len(params_tail) != 9:
        raise ValueError("params_tail must be exactly 9 bytes")
    checksum = sum(params_tail) & 0xFF
    return bytes([0x26, checksum]) + params_tail


def build_raw_access_packet(
    *,
    network_key: bytes,
    application_key: bytes,
    access_payload: bytes,
    sequence: int,
    source: int = 1,
    destination: int = DEFAULT_GROUP_ADDRESS,
    iv_index: int = 0,
    ttl: int = 6,
    name: str = "raw",
) -> ReplayPacket:
    return _build_packet(
        name=name,
        access_payload=access_payload,
        sequence=sequence,
        network_key=network_key,
        application_key=application_key,
        source=source,
        destination=destination,
        iv_index=iv_index,
        ttl=ttl,
    )


def _build_packet(
    *,
    name: str,
    access_payload: bytes,
    sequence: int,
    network_key: bytes,
    application_key: bytes,
    source: int,
    destination: int,
    iv_index: int,
    ttl: int,
) -> ReplayPacket:
    return ReplayPacket(
        name=name,
        sequence=sequence,
        access_payload=access_payload,
        network_pdu=encode_unsegmented_access_message(
            network_key=network_key,
            application_key=application_key,
            access_payload=access_payload,
            sequence=sequence,
            source=source,
            destination=destination,
            iv_index=iv_index,
            ttl=ttl,
        ),
    )
