"""Config and options flows for Studio Lighter."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, OptionsFlowWithReload
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from ._vendor import install as install_vendor

install_vendor()

from studio_lighter import AppState, LightState, StudioController

from .const import (
    CONF_ADD_ANOTHER,
    CONF_ADDRESS,
    CONF_LIGHT_NAME,
    CONF_MODEL,
    CONF_RESET_NODE,
    DOMAIN,
    ENTRY_STATE,
)

_LOGGER = logging.getLogger(__name__)


class _FlowStore:
    def __init__(self, state: AppState | None = None) -> None:
        self.state = state or AppState()

    def load(self) -> AppState:
        return self.state

    def save(self, state: AppState) -> None:
        self.state = state


class StudioLighterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Provision lights and create the Studio Lighter config entry."""

    VERSION = 1

    def __init__(self) -> None:
        self._store = _FlowStore()
        self._controller = StudioController(self._store)
        self._scan_task: asyncio.Task | None = None
        self._provision_task: asyncio.Task | None = None
        self._devices: list[dict[str, Any]] = []
        self._selected_address: str | None = None
        self._default_name: str | None = None
        self._default_model: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._scan_task is None:
            self._scan_task = self.hass.async_create_task(self._async_scan())
        if not self._scan_task.done():
            return self.async_show_progress(
                step_id="user",
                progress_action="scan",
                progress_task=self._scan_task,
            )
        try:
            self._devices = self._scan_task.result()
        except Exception:
            _LOGGER.exception("Studio Lighter scan failed")
            self._scan_task = None
            return self.async_abort(reason="scan_failed")
        self._scan_task = None
        return self.async_show_progress_done(next_step_id="select")

    async def async_step_select(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        devices = [device for device in self._devices if not device["provisioned"] and not device["saved"]]
        if user_input is not None:
            self._selected_address = user_input[CONF_ADDRESS]
            selected = next((device for device in devices if device["address"] == self._selected_address), None)
            self._default_name = selected["name"] if selected else self._selected_address
            self._default_model = selected["model"] if selected else None
            return await self.async_step_name()

        if not devices:
            return self.async_abort(reason="no_devices")

        choices = {device["address"]: _device_label(device) for device in devices}
        schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN)
                )
            }
        )
        return self.async_show_form(step_id="select", data_schema=schema)

    async def async_step_name(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._selected_address is None:
            return await self.async_step_user()

        if user_input is not None:
            self._provision_task = self.hass.async_create_task(
                self._controller.provision(
                    self._selected_address,
                    name=user_input.get(CONF_LIGHT_NAME),
                    model=user_input.get(CONF_MODEL),
                )
            )
            return self.async_show_progress(
                step_id="provision",
                progress_action="provision",
                progress_task=self._provision_task,
            )

        return self.async_show_form(
            step_id="name",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LIGHT_NAME, default=self._default_name or self._selected_address): str,
                    vol.Optional(CONF_MODEL, default=self._default_model): str,
                }
            ),
        )

    async def async_step_provision(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._provision_task is not None and not self._provision_task.done():
            return self.async_show_progress(
                step_id="provision",
                progress_action="provision",
                progress_task=self._provision_task,
            )
        if self._provision_task is not None:
            try:
                self._provision_task.result()
            except Exception:
                _LOGGER.exception("Studio Lighter provisioning failed")
                self._provision_task = None
                return self.async_abort(reason="provision_failed")
            self._provision_task = None
        return self.async_show_progress_done(next_step_id="more")

    async def async_step_more(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            if user_input.get(CONF_ADD_ANOTHER):
                self._selected_address = None
                return await self.async_step_user()
            return self.async_create_entry(
                title="Studio Lighter",
                data={ENTRY_STATE: self._store.load().to_dict()},
            )

        return self.async_show_form(
            step_id="more",
            data_schema=vol.Schema({vol.Required(CONF_ADD_ANOTHER, default=False): bool}),
        )

    async def _async_scan(self) -> list[dict[str, Any]]:
        return [device.to_dict() for device in await self._controller.scan()]

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> config_entries.OptionsFlow:
        return StudioLighterOptionsFlow(config_entry)


class StudioLighterOptionsFlow(OptionsFlowWithReload):
    """Add or remove lights after setup."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self.config_entry = config_entry
        self._store = _FlowStore(AppState.from_dict(config_entry.data.get(ENTRY_STATE, {})))
        self._controller = StudioController(self._store)
        self._scan_task: asyncio.Task | None = None
        self._provision_task: asyncio.Task | None = None
        self._devices: list[dict[str, Any]] = []
        self._selected_address: str | None = None
        self._default_name: str | None = None
        self._default_model: str | None = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            action = user_input["action"]
            if action == "add":
                return await self.async_step_add()
            if action == "remove":
                return await self.async_step_remove()
            return await self.async_step_rescan()

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("action"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options={"add": "Add light", "remove": "Remove light", "rescan": "Re-scan"},
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_add(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._scan_task is None:
            self._scan_task = self.hass.async_create_task(self._async_scan())
        if not self._scan_task.done():
            return self.async_show_progress(
                step_id="add",
                progress_action="scan",
                progress_task=self._scan_task,
            )
        try:
            self._devices = self._scan_task.result()
        except Exception:
            _LOGGER.exception("Studio Lighter scan failed")
            self._scan_task = None
            return self.async_abort(reason="scan_failed")
        self._scan_task = None
        return self.async_show_progress_done(next_step_id="add_select")

    async def async_step_add_select(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        devices = [device for device in self._devices if not device["provisioned"] and not device["saved"]]
        if user_input is not None:
            self._selected_address = user_input[CONF_ADDRESS]
            selected = next((device for device in devices if device["address"] == self._selected_address), None)
            self._default_name = selected["name"] if selected else self._selected_address
            self._default_model = selected["model"] if selected else None
            return await self.async_step_add_name()

        if not devices:
            return self.async_abort(reason="no_devices")

        return self.async_show_form(
            step_id="add_select",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options={device["address"]: _device_label(device) for device in devices},
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_add_name(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._selected_address is None:
            return await self.async_step_add()
        if user_input is not None:
            self._provision_task = self.hass.async_create_task(
                self._controller.provision(
                    self._selected_address,
                    name=user_input.get(CONF_LIGHT_NAME),
                    model=user_input.get(CONF_MODEL),
                )
            )
            return self.async_show_progress(
                step_id="add_provision",
                progress_action="provision",
                progress_task=self._provision_task,
            )

        return self.async_show_form(
            step_id="add_name",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LIGHT_NAME, default=self._default_name or self._selected_address): str,
                    vol.Optional(CONF_MODEL, default=self._default_model): str,
                }
            ),
        )

    async def async_step_add_provision(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._provision_task is not None and not self._provision_task.done():
            return self.async_show_progress(
                step_id="add_provision",
                progress_action="provision",
                progress_task=self._provision_task,
            )
        if self._provision_task is not None:
            try:
                self._provision_task.result()
            except Exception:
                _LOGGER.exception("Studio Lighter provisioning failed")
                self._provision_task = None
                return self.async_abort(reason="provision_failed")
            self._provision_task = None
        self._async_update_entry_state()
        return self.async_create_entry(title="Studio Lighter", data={})

    async def async_step_rescan(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        await self._controller.scan(use_cache=False)
        return self.async_create_entry(title="Studio Lighter", data={})

    async def async_step_remove(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        state = self._store.load()
        if user_input is not None:
            await self._controller.remove_light(
                user_input[CONF_ADDRESS],
                reset_node=bool(user_input.get(CONF_RESET_NODE, False)),
            )
            self._async_update_entry_state()
            return self.async_create_entry(title="Studio Lighter", data={})

        return self.async_show_form(
            step_id="remove",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options={address: light.name for address, light in state.lights.items()},
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Optional(CONF_RESET_NODE, default=False): bool,
                }
            ),
        )

    async def _async_scan(self) -> list[dict[str, Any]]:
        return [device.to_dict() for device in await self._controller.scan()]

    def _async_update_entry_state(self) -> None:
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={**self.config_entry.data, ENTRY_STATE: self._store.load().to_dict()},
        )


def _device_label(device: dict[str, Any]) -> str:
    rssi = "" if device.get("rssi") is None else f" RSSI {device['rssi']}"
    return f"{device['name']} ({device['model'] or 'unknown'}) {device['address']}{rssi}"
