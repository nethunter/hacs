"""Studio Lighter Home Assistant integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from ._vendor import install as install_vendor
from .const import DOMAIN

install_vendor()

from .coordinator import HassStateStore, StudioLighterCoordinator  # noqa: E402

PLATFORMS = [Platform.LIGHT]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    store = HassStateStore(hass, entry)
    coordinator = StudioLighterCoordinator(hass, entry, store)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.controller.proxy.disconnect()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove every Studio Lighter light from the mesh before deleting the entry."""
    coordinator, transient = await _async_coordinator_for_entry(hass, entry)
    try:
        state = coordinator.store.load()
        addresses = list(state.lights)
        last_proxy = getattr(state, "proxy_address", None)
        addresses.sort(key=lambda address: address == last_proxy)
        for address in addresses:
            await coordinator.async_remove_light(address, reset_node=True)
    finally:
        if transient:
            await coordinator.controller.proxy.disconnect()


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_entry: DeviceEntry,
) -> bool:
    """Remove one Studio Lighter device from the mesh before HA removes it."""
    address = _address_from_device_entry(device_entry)
    if address is None:
        return False

    coordinator, transient = await _async_coordinator_for_entry(hass, entry)
    try:
        if address not in coordinator.store.load().lights:
            return True
        await coordinator.async_remove_light(address, reset_node=True)
    finally:
        if transient:
            await coordinator.controller.proxy.disconnect()
    return True


async def _async_coordinator_for_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> tuple[StudioLighterCoordinator, bool]:
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is not None:
        return coordinator, False

    store = HassStateStore(hass, entry)
    await store.async_load()
    return StudioLighterCoordinator(hass, entry, store), True


def _address_from_device_entry(device_entry: DeviceEntry) -> str | None:
    for domain, identifier in device_entry.identifiers:
        if domain == DOMAIN:
            return identifier
    return None
