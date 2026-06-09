"""Light platform for Studio Lighter."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ._vendor import install as install_vendor

install_vendor()

from studio_lighter import LightState

from .const import DOMAIN
from .coordinator import StudioLighterCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: StudioLighterCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        StudioLighterLight(coordinator, light)
        for light in coordinator.data.get("lights", [])
    )


class StudioLighterLight(CoordinatorEntity[StudioLighterCoordinator], LightEntity):
    """Home Assistant entity for one provisioned studio light."""

    _attr_supported_color_modes = {ColorMode.ONOFF, ColorMode.BRIGHTNESS, ColorMode.COLOR_TEMP, ColorMode.RGB}

    def __init__(self, coordinator: StudioLighterCoordinator, light: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._address = light["address"]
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
                return light
        return {"address": self._address, "current_state": {}}

    @property
    def available(self) -> bool:
        return bool(self._light.get("current_state") is not None)

    @property
    def is_on(self) -> bool | None:
        state = self._light.get("current_state", {})
        return state.get("on")

    @property
    def brightness(self) -> int | None:
        brightness = self._light.get("current_state", {}).get("brightness")
        if brightness is None:
            return None
        return round(int(brightness) * 255 / 100)

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._light.get("current_state", {}).get("cct")

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        rgb = self._light.get("current_state", {}).get("rgb")
        if not rgb:
            return None
        return tuple(int(rgb[index : index + 2], 16) for index in (0, 2, 4))

    @property
    def color_mode(self) -> ColorMode:
        state = self._light.get("current_state", {})
        if state.get("rgb"):
            return ColorMode.RGB
        if state.get("cct"):
            return ColorMode.COLOR_TEMP
        if state.get("brightness") is not None:
            return ColorMode.BRIGHTNESS
        return ColorMode.ONOFF

    async def async_turn_on(self, **kwargs: Any) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        color_temp_kelvin = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
        rgb_color = kwargs.get(ATTR_RGB_COLOR)
        state = LightState(
            on=True,
            brightness=round(int(brightness) * 100 / 255) if brightness is not None else None,
            cct=int(color_temp_kelvin) if color_temp_kelvin is not None else None,
            rgb="%02x%02x%02x" % tuple(rgb_color) if rgb_color else None,
        ).normalized()
        await self.coordinator.async_set_light_state(self._address, state)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_light_state(self._address, LightState(on=False))
