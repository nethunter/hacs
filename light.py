"""Light platform for Studio Lighter."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ._vendor import install as install_vendor

install_vendor()

from studio_lighter.constants import AMARAN_CCT_MAX_KELVIN, AMARAN_CCT_MIN_KELVIN
from studio_lighter import LightState

from .const import DOMAIN
from .coordinator import StudioLighterCoordinator

_LOGGER = logging.getLogger(__name__)

DEFAULT_CCT_KELVIN = 5600


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: StudioLighterCoordinator = hass.data[DOMAIN][entry.entry_id]
    known_addresses: set[str] = set()

    @callback
    def async_add_missing_lights() -> None:
        new_entities = []
        for light in coordinator.data.get("lights", []):
            address = light["address"]
            if address in known_addresses:
                continue
            known_addresses.add(address)
            new_entities.append(StudioLighterLight(coordinator, light))
        if new_entities:
            async_add_entities(new_entities)

    async_add_missing_lights()
    entry.async_on_unload(coordinator.async_add_listener(async_add_missing_lights))


class StudioLighterLight(CoordinatorEntity[StudioLighterCoordinator], LightEntity):
    """Home Assistant entity for one provisioned studio light."""

    _attr_min_color_temp_kelvin = AMARAN_CCT_MIN_KELVIN
    _attr_max_color_temp_kelvin = AMARAN_CCT_MAX_KELVIN

    def __init__(self, coordinator: StudioLighterCoordinator, light: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._address = light["address"]
        self._optimistic_state: dict[str, Any] | None = None
        self._attr_unique_id = f"{DOMAIN}_{self._address}"
        self._attr_name = light["name"]
        self._attr_device_info = {
            "identifiers": {(DOMAIN, self._address)},
            "name": light["name"],
            "model": light["model"],
            "manufacturer": "Amaran",
        }

    @property
    def _light(self) -> dict[str, Any]:
        for light in self.coordinator.data.get("lights", []):
            if light["address"] == self._address:
                if self._optimistic_state is not None:
                    return {**light, "current_state": self._optimistic_state}
                return light
        return {"address": self._address, "current_state": self._optimistic_state or {}}

    @property
    def available(self) -> bool:
        return bool(self._light.get("current_state") is not None)

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        return {ColorMode.COLOR_TEMP, ColorMode.RGB}

    @property
    def is_on(self) -> bool | None:
        state = self._light.get("current_state", {})
        return bool(state.get("on", False))

    @property
    def brightness(self) -> int | None:
        brightness = self._light.get("current_state", {}).get("brightness")
        if brightness is None:
            return None
        return round(int(brightness) * 255 / 100)

    @property
    def color_temp_kelvin(self) -> int | None:
        state = self._light.get("current_state", {})
        cct = state.get("cct")
        if cct is None and state.get("on") and not state.get("rgb"):
            return DEFAULT_CCT_KELVIN
        return int(cct) if cct is not None else None

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        rgb = self._light.get("current_state", {}).get("rgb")
        if not rgb:
            return None
        return tuple(int(rgb[index : index + 2], 16) for index in (0, 2, 4))

    @property
    def color_mode(self) -> ColorMode | None:
        state = self._light.get("current_state", {})
        if state.get("rgb"):
            return ColorMode.RGB
        if state.get("cct") is not None or state.get("on"):
            return ColorMode.COLOR_TEMP
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        color_temp_kelvin = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
        rgb_color = kwargs.get(ATTR_RGB_COLOR)
        if color_temp_kelvin is not None:
            rgb_color = None
        elif brightness is not None and rgb_color is None and self.color_mode == ColorMode.COLOR_TEMP:
            color_temp_kelvin = self.color_temp_kelvin
        state = LightState(
            on=True,
            brightness=round(int(brightness) * 100 / 255) if brightness is not None else None,
            cct=int(color_temp_kelvin) if color_temp_kelvin is not None else None,
            rgb="%02x%02x%02x" % tuple(rgb_color) if rgb_color else None,
        ).normalized()
        _LOGGER.debug("Studio Lighter turn_on kwargs=%s resolved_state=%s", kwargs, state.to_dict())
        await self._async_set_state(state)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_state(LightState(on=False))

    async def _async_set_state(self, state: LightState) -> None:
        previous = self._light.get("current_state", {})
        self._optimistic_state = _merge_state(previous, state.to_dict())
        self.async_write_ha_state()
        try:
            await self.coordinator.async_set_light_state(self._address, state)
        finally:
            self._optimistic_state = None
            self.async_write_ha_state()


def _merge_state(previous: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    merged = {**previous, **update}
    if "rgb" in update:
        merged.pop("cct", None)
        merged.pop("tint", None)
    if "cct" in update:
        merged.pop("rgb", None)
    return merged
