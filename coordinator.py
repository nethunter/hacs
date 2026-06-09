"""Coordinator for the Studio Lighter Home Assistant integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from ._vendor import install as install_vendor

install_vendor()

from studio_lighter import AppState, StudioController
from studio_lighter.proxy_session import AsyncProxySession

from .bluetooth import HassBluetoothAdapter
from .const import DOMAIN, ENTRY_STATE, STORAGE_KEY, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


class HassStateStore:
    """Small adapter so StudioController can use Home Assistant persistence."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry.entry_id}")
        self._state = AppState.from_dict(entry.data.get(ENTRY_STATE, {}))

    async def async_load(self) -> None:
        data = await self._store.async_load()
        if data:
            self._state = AppState.from_dict(data)

    async def async_save(self) -> None:
        await self._store.async_save(self._state.to_dict())

    def load(self) -> AppState:
        return self._state

    def save(self, state: AppState) -> None:
        self._state = state


class StudioLighterCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Owns the controller and keeps HA entities in sync."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, store: HassStateStore) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN)
        self.entry = entry
        self.store = store
        self.bluetooth = HassBluetoothAdapter(hass)
        self.controller = StudioController(
            store,
            scanner=self.bluetooth.async_scan,
            ble_device_resolver=self.bluetooth.async_ble_device_from_address,
            proxy_session=AsyncProxySession(
                ble_device_resolver=self.bluetooth.async_ble_device_from_address,
            ),
        )

    async def _async_setup(self) -> None:
        await self.store.async_load()
        await self.store.async_save()
        if self.store.load().lights:
            try:
                await self.controller.ensure_proxy()
            except Exception as error:
                _LOGGER.debug("Initial Studio Lighter proxy selection failed: %s", error)

    async def _async_update_data(self) -> dict[str, Any]:
        return self._current_data()

    async def async_save_state(self) -> None:
        await self.store.async_save()

    async def async_set_light_state(self, address: str, payload) -> None:
        await self.controller.set_state(address, payload)
        await self.async_save_state()
        self.async_set_updated_data(self._current_data())
        try:
            await self.async_request_refresh()
        except Exception as error:
            _LOGGER.debug("Studio Lighter refresh after state update failed: %s", error)

    async def async_remove_light(self, address: str, *, reset_node: bool = False) -> None:
        await self.controller.remove_light(address, reset_node=reset_node)
        await self.async_save_state()
        await self.async_request_refresh()

    def _current_data(self) -> dict[str, Any]:
        return {
            "lights": self.controller.list_lights(),
            "proxy": self.controller.proxy_status(),
        }
