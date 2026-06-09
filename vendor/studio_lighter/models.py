from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .constants import AMARAN_CCT_MAX_KELVIN, AMARAN_CCT_MAX_TINT, AMARAN_CCT_MIN_KELVIN, AMARAN_CCT_MIN_TINT


UNKNOWN_MODEL = "Unknown"
SUPPORTED_MODELS = {"Pavo 60", "Pavo 120", "Ace 25c"}
GENERIC_DEVICE_NAMES = {"slck light", "slk light", "amaran mesh device"}

MODEL_ALIASES = {
    "ace-25c": "Ace 25c",
    "ace 25c": "Ace 25c",
    "pavo-60": "Pavo 60",
    "pavo 60": "Pavo 60",
    "pavo-60c": "Pavo 60",
    "pavo 60c": "Pavo 60",
    "pavo-120": "Pavo 120",
    "pavo 120": "Pavo 120",
    "pavo-120c": "Pavo 120",
    "pavo 120c": "Pavo 120",
    "unknown": UNKNOWN_MODEL,
}


def normalize_model_label(model: str | None) -> str:
    if model is None:
        return UNKNOWN_MODEL

    normalized = model.strip().lower().replace("_", "-")
    resolved = MODEL_ALIASES.get(normalized, model)
    if resolved != UNKNOWN_MODEL and resolved not in SUPPORTED_MODELS:
        supported = ", ".join(sorted(SUPPORTED_MODELS))
        raise ValueError(f"unsupported Amaran model {model!r}; supported models: {supported}, {UNKNOWN_MODEL}")
    return resolved


def deduce_model_from_device_name(device_name: str | None) -> str:
    if not device_name:
        return UNKNOWN_MODEL

    compact = (
        device_name.strip()
        .lower()
        .removeprefix("amaran ")
        .replace("-", "")
        .replace("_", "")
        .replace(" ", "")
    )
    for alias, model in MODEL_ALIASES.items():
        if model == UNKNOWN_MODEL:
            continue
        if alias.replace("-", "").replace(" ", "") in compact:
            return model
    for model in sorted(SUPPORTED_MODELS, key=len, reverse=True):
        if model.lower().replace(" ", "") in compact:
            return model
    return UNKNOWN_MODEL


def is_generic_device_name(device_name: str | None) -> bool:
    if not device_name:
        return True
    return device_name.strip().lower() in GENERIC_DEVICE_NAMES


def resolve_provision_identity(
    *,
    name: str | None,
    model: str | None,
    device_name: str | None,
) -> tuple[str, str]:
    resolved_model = normalize_model_label(model) if model is not None else deduce_model_from_device_name(device_name)

    if name is not None and name.strip() and not is_generic_device_name(name):
        resolved_name = name.strip()
    elif device_name and device_name.strip() and not is_generic_device_name(device_name):
        resolved_name = device_name.strip()
    else:
        resolved_name = resolved_model

    return resolved_name, resolved_model


@dataclass(frozen=True)
class MeshScanDevice:
    name: str
    model: str
    address: str
    provisioned: bool
    rssi: int | None
    service_uuids: tuple[str, ...]


@dataclass(frozen=True)
class LightState:
    on: bool | None = None
    brightness: int | None = None
    cct: int | None = None
    tint: float | None = None
    rgb: str | None = None
    hue: float | None = None
    saturation: float | None = None

    def validate(self) -> None:
        if self.brightness is not None and not 0 <= self.brightness <= 100:
            raise ValueError("brightness must be between 0 and 100")
        if self.cct is not None and not AMARAN_CCT_MIN_KELVIN <= self.cct <= AMARAN_CCT_MAX_KELVIN:
            raise ValueError(f"cct must be between {AMARAN_CCT_MIN_KELVIN}K and {AMARAN_CCT_MAX_KELVIN}K")
        if self.tint is not None and not AMARAN_CCT_MIN_TINT <= self.tint <= AMARAN_CCT_MAX_TINT:
            raise ValueError(f"tint must be between {AMARAN_CCT_MIN_TINT:g} and {AMARAN_CCT_MAX_TINT:g}")
        if self.hue is not None and not 0.0 <= self.hue <= 360.0:
            raise ValueError("hue must be between 0 and 360")
        if self.saturation is not None and not 0.0 <= self.saturation <= 100.0:
            raise ValueError("saturation must be between 0 and 100")
        if self.rgb is not None:
            value = self.rgb.removeprefix("#")
            if len(value) != 6 or any(char not in "0123456789abcdefABCDEF" for char in value):
                raise ValueError("rgb must be a 6-character hex value, such as ff6600")
        if self.rgb and self.cct is not None:
            raise ValueError("light state cannot include both rgb and cct")
        if (self.hue is not None) ^ (self.saturation is not None):
            raise ValueError("hue and saturation must be provided together for HSIC mode")

    def normalized(self) -> "LightState":
        rgb = self.rgb.removeprefix("#").lower() if self.rgb else None
        return LightState(
            on=self.on,
            brightness=self.brightness,
            cct=self.cct,
            tint=self.tint,
            rgb=rgb,
            hue=self.hue,
            saturation=self.saturation,
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self.normalized())
        return {key: value for key, value in data.items() if value is not None}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LightState":
        on = data.get("on")
        if on is not None:
            on = bool(on)
        state = cls(
            on=on,
            brightness=data.get("brightness"),
            cct=data.get("cct"),
            tint=data.get("tint"),
            rgb=data.get("rgb"),
            hue=data.get("hue"),
            saturation=data.get("saturation"),
        ).normalized()
        state.validate()
        return state


@dataclass(frozen=True)
class Light:
    name: str
    model: str
    address: str
    mesh_address: int | None = None
    device_uuid: str | None = None

    def validate(self) -> None:
        if self.model != UNKNOWN_MODEL and self.model not in SUPPORTED_MODELS:
            supported = ", ".join(sorted(SUPPORTED_MODELS))
            raise ValueError(f"unsupported Amaran model {self.model!r}; supported models: {supported}, {UNKNOWN_MODEL}")
        if not self.address:
            raise ValueError("address is required")
        if self.mesh_address is not None and not 1 <= self.mesh_address <= 0x7FFF:
            raise ValueError("mesh_address must be a unicast address")

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Light":
        light = cls(
            name=data["name"],
            model=data["model"],
            address=data["address"],
            mesh_address=data.get("mesh_address"),
            device_uuid=data.get("device_uuid"),
        )
        light.validate()
        return light


@dataclass(frozen=True)
class Preset:
    name: str
    light_address: str
    state: LightState

    def validate(self) -> None:
        if not self.name:
            raise ValueError("preset name is required")
        if not self.light_address:
            raise ValueError("light address is required")
        self.state.validate()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "light_address": self.light_address,
            "state": self.state.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Preset":
        preset = cls(
            name=data["name"],
            light_address=data["light_address"],
            state=LightState.from_dict(data["state"]),
        )
        preset.validate()
        return preset


@dataclass(frozen=True)
class Scene:
    name: str
    light_states: dict[str, LightState]

    def validate(self) -> None:
        if not self.name:
            raise ValueError("scene name is required")
        if not self.light_states:
            raise ValueError("scene must include at least one light")
        for address, state in self.light_states.items():
            if not address:
                raise ValueError("scene light address is required")
            state.validate()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "light_states": {
                address: state.to_dict()
                for address, state in self.light_states.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Scene":
        scene = cls(
            name=data["name"],
            light_states={
                address: LightState.from_dict(state)
                for address, state in data.get("light_states", {}).items()
            },
        )
        scene.validate()
        return scene
