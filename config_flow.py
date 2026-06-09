"""Config and options flows for Studio Lighter."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, OptionsFlowWithReload
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.storage import Store

from ._vendor import install as install_vendor

install_vendor()

from studio_lighter import AppState, StudioController
from studio_lighter.models import SUPPORTED_MODELS, UNKNOWN_MODEL

from .bluetooth import HassBluetoothAdapter
from .const import (
    CONF_ADD_ANOTHER,
    CONF_ADDRESS,
    CONF_LIGHT_NAME,
    CONF_MODEL,
    CONF_RESET_NODE,
    DOMAIN,
    ENTRY_STATE,
    STORAGE_KEY,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)

MODEL_OPTIONS = [UNKNOWN_MODEL, *sorted(SUPPORTED_MODELS)]
POST_PROVISION_CONFIG_TIMEOUT = 45.0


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
        self._bluetooth: HassBluetoothAdapter | None = None
        self._controller: StudioController | None = None
        self._existing_entry: ConfigEntry | None = None
        self._scan_task: asyncio.Task | None = None
        self._provision_task: asyncio.Task | None = None
        self._devices: list[dict[str, Any]] = []
        self._selected_address: str | None = None
        self._default_name: str | None = None
        self._default_model: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        current_entries = self._async_current_entries()
        if current_entries and self._existing_entry is None:
            self._existing_entry = current_entries[0]
            await self._async_load_entry_state(self._existing_entry)

        self._ensure_controller()
        if self._scan_task is None:
            self._scan_task = self.hass.async_create_task(self._async_scan())
        return self.async_show_progress(
            step_id="scan",
            progress_action="scan",
            progress_task=self._scan_task,
        )

    async def async_step_scan(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._scan_task is None:
            return await self.async_step_user()
        if not self._scan_task.done():
            return self.async_show_progress(
                step_id="scan",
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
        _LOGGER.warning(
            "Studio Lighter scan found %d devices; %d eligible for provisioning: %s",
            len(self._devices),
            len(_provisionable_devices(self._devices)),
            self._devices,
        )
        return self.async_show_progress_done(next_step_id="select")

    async def async_step_select(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        devices = _provisionable_devices(self._devices)
        if user_input and CONF_ADDRESS in user_input:
            self._selected_address = user_input[CONF_ADDRESS]
            selected = next((device for device in devices if device["address"] == self._selected_address), None)
            self._default_name = _default_light_name(selected, self._selected_address)
            self._default_model = selected["model"] if selected else None
            return await self.async_step_name()

        if not devices:
            _LOGGER.warning("Studio Lighter config flow has no eligible devices after scan: %s", self._devices)
            return self.async_abort(reason=_no_devices_reason(self._devices))

        choices = {device["address"]: _device_label(device) for device in devices}
        schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": address, "label": label}
                            for address, label in choices.items()
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                )
            }
        )
        return self.async_show_form(step_id="select", data_schema=schema)

    async def async_step_name(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._selected_address is None:
            return await self.async_step_user()

        if user_input and CONF_LIGHT_NAME in user_input:
            self._provision_task = self.hass.async_create_task(
                self._async_provision_light(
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
            data_schema=_name_schema(self._default_name or self._selected_address, self._default_model),
        )

    async def async_step_provision(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._provision_task is not None and not self._provision_task.done():
            return self.async_show_progress(
                step_id="provision",
                progress_action="provision",
                progress_task=self._provision_task,
            )
        if self._provision_task is None:
            return self.async_abort(reason="no_lights_configured")
        try:
            self._provision_task.result()
        except Exception:
            _LOGGER.exception("Studio Lighter provisioning failed")
            self._provision_task = None
            if self._store.load().lights:
                _LOGGER.warning(
                    "Studio Lighter provisioned a light but post-provision configuration failed; "
                    "creating the entry so mesh keys are not lost"
                )
                if self._existing_entry is not None:
                    await _async_update_entry_state(self.hass, self._existing_entry, self._store.load())
                    await self.hass.config_entries.async_reload(self._existing_entry.entry_id)
                    return self.async_abort(reason="light_added")
                return self.async_show_progress_done(next_step_id="more")
            return self.async_show_progress_done(next_step_id="provision_failed")
        self._provision_task = None
        if not self._store.load().lights:
            return self.async_abort(reason="no_lights_configured")
        if self._existing_entry is not None:
            await _async_update_entry_state(self.hass, self._existing_entry, self._store.load())
            await self.hass.config_entries.async_reload(self._existing_entry.entry_id)
            return self.async_abort(reason="light_added")
        return self.async_show_progress_done(next_step_id="more")

    async def async_step_provision_failed(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        return self.async_abort(reason="provision_failed")

    async def async_step_more(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input and CONF_ADD_ANOTHER in user_input:
            if user_input.get(CONF_ADD_ANOTHER):
                self._selected_address = None
                return await self.async_step_user()
            if not self._store.load().lights:
                return self.async_abort(reason="no_lights_configured")
            if self._existing_entry is not None:
                await _async_update_entry_state(self.hass, self._existing_entry, self._store.load())
                await self.hass.config_entries.async_reload(self._existing_entry.entry_id)
                return self.async_abort(reason="light_added")
            return self.async_create_entry(
                title="Studio Lighter",
                data={ENTRY_STATE: self._store.load().to_dict()},
            )

        return self.async_show_form(
            step_id="more",
            data_schema=vol.Schema({vol.Required(CONF_ADD_ANOTHER, default=False): bool}),
        )

    async def _async_scan(self) -> list[dict[str, Any]]:
        return [device.to_dict() for device in await self._require_controller().scan()]

    async def _async_provision_light(
        self,
        address: str,
        *,
        name: str | None,
        model: str | None,
    ) -> None:
        controller = self._require_controller()
        light = await controller.provision(
            address,
            name=name,
            model=model,
            skip_config=True,
        )
        _schedule_post_provision_config(
            self.hass,
            controller,
            light.address,
            entry=self._existing_entry,
            store=self._store,
        )

    async def _async_load_entry_state(self, entry: ConfigEntry) -> None:
        store: Store[dict[str, Any]] = Store(
            self.hass,
            STORAGE_VERSION,
            f"{STORAGE_KEY}.{entry.entry_id}",
        )
        stored = await store.async_load()
        self._store = _FlowStore(AppState.from_dict(stored or entry.data.get(ENTRY_STATE, {})))
        self._controller = None

    def _ensure_controller(self) -> None:
        if self._controller is not None:
            return
        self._bluetooth = HassBluetoothAdapter(self.hass)
        self._controller = StudioController(
            self._store,
            scanner=self._bluetooth.async_scan,
            ble_device_resolver=self._bluetooth.async_ble_device_from_address,
        )

    def _require_controller(self) -> StudioController:
        self._ensure_controller()
        assert self._controller is not None
        return self._controller

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> config_entries.OptionsFlow:
        return StudioLighterOptionsFlow(config_entry)


class StudioLighterOptionsFlow(OptionsFlowWithReload):
    """Add or remove lights after setup."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry
        self._store = _FlowStore(AppState.from_dict(config_entry.data.get(ENTRY_STATE, {})))
        self._bluetooth: HassBluetoothAdapter | None = None
        self._controller: StudioController | None = None
        self._state_loaded = False
        self._scan_task: asyncio.Task | None = None
        self._provision_task: asyncio.Task | None = None
        self._devices: list[dict[str, Any]] = []
        self._selected_address: str | None = None
        self._default_name: str | None = None
        self._default_model: str | None = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        await self._async_ensure_loaded_state()
        if user_input and "action" in user_input:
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
        await self._async_ensure_loaded_state()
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
        devices = _provisionable_devices(self._devices)
        if user_input and CONF_ADDRESS in user_input:
            self._selected_address = user_input[CONF_ADDRESS]
            selected = next((device for device in devices if device["address"] == self._selected_address), None)
            self._default_name = _default_light_name(selected, self._selected_address)
            self._default_model = selected["model"] if selected else None
            return await self.async_step_add_name()

        if not devices:
            return self.async_abort(reason=_no_devices_reason(self._devices))

        return self.async_show_form(
            step_id="add_select",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"value": device["address"], "label": _device_label(device)}
                                for device in devices
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_add_name(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._selected_address is None:
            return await self.async_step_add()
        if user_input and CONF_LIGHT_NAME in user_input:
            self._provision_task = self.hass.async_create_task(
                self._async_provision_light(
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
            data_schema=_name_schema(self._default_name or self._selected_address, self._default_model),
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
                if self._store.load().lights:
                    _LOGGER.warning(
                        "Studio Lighter provisioned a light but post-provision configuration failed; "
                        "saving the updated entry so mesh keys are not lost"
                    )
                    await self._async_update_entry_state()
                    return self.async_create_entry(title="Studio Lighter", data={})
                return self.async_show_progress_done(next_step_id="add_provision_failed")
            self._provision_task = None
        await self._async_update_entry_state()
        return self.async_create_entry(title="Studio Lighter", data={})

    async def async_step_add_provision_failed(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        return self.async_abort(reason="provision_failed")

    async def async_step_rescan(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        await self._require_controller().scan(use_cache=False)
        return self.async_create_entry(title="Studio Lighter", data={})

    async def async_step_remove(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        state = self._store.load()
        if user_input and CONF_ADDRESS in user_input:
            await self._require_controller().remove_light(
                user_input[CONF_ADDRESS],
                reset_node=bool(user_input.get(CONF_RESET_NODE, True)),
            )
            await self._async_update_entry_state()
            return self.async_create_entry(title="Studio Lighter", data={})

        return self.async_show_form(
            step_id="remove",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"value": address, "label": light.name}
                                for address, light in state.lights.items()
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Optional(CONF_RESET_NODE, default=True): bool,
                }
            ),
        )

    async def _async_scan(self) -> list[dict[str, Any]]:
        return [device.to_dict() for device in await self._require_controller().scan()]

    async def _async_provision_light(
        self,
        address: str,
        *,
        name: str | None,
        model: str | None,
    ) -> None:
        controller = self._require_controller()
        light = await controller.provision(
            address,
            name=name,
            model=model,
            skip_config=True,
        )
        _schedule_post_provision_config(
            self.hass,
            controller,
            light.address,
            entry=self._config_entry,
            store=self._store,
        )

    def _ensure_controller(self) -> None:
        if self._controller is not None:
            return
        self._bluetooth = HassBluetoothAdapter(self.hass)
        self._controller = StudioController(
            self._store,
            scanner=self._bluetooth.async_scan,
            ble_device_resolver=self._bluetooth.async_ble_device_from_address,
        )

    def _require_controller(self) -> StudioController:
        self._ensure_controller()
        assert self._controller is not None
        return self._controller

    async def _async_update_entry_state(self) -> None:
        await _async_update_entry_state(self.hass, self._config_entry, self._store.load())

    async def _async_ensure_loaded_state(self) -> None:
        if self._state_loaded:
            return
        store: Store[dict[str, Any]] = Store(
            self.hass,
            STORAGE_VERSION,
            f"{STORAGE_KEY}.{self._config_entry.entry_id}",
        )
        stored = await store.async_load()
        if stored:
            self._store = _FlowStore(AppState.from_dict(stored))
            self._controller = None
        self._state_loaded = True


def _device_label(device: dict[str, Any]) -> str:
    rssi = "" if device.get("rssi") is None else f" RSSI {device['rssi']}"
    source = f" via {device['source']}" if device.get("source") else ""
    return f"{device['name']} ({device['model'] or 'unknown'}) {device['address']}{rssi}{source}"


def _default_light_name(device: dict[str, Any] | None, address: str) -> str:
    if not device:
        return address
    model = device.get("model")
    if device.get("generic_name"):
        return model if model and model != "Unknown" else address
    return device["name"]


def _name_schema(default_name: str, default_model: str | None) -> vol.Schema:
    model = default_model if default_model in MODEL_OPTIONS else UNKNOWN_MODEL
    return vol.Schema(
        {
            vol.Required(CONF_LIGHT_NAME, default=default_name): str,
            vol.Required(CONF_MODEL, default=model): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[{"value": value, "label": value} for value in MODEL_OPTIONS],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


def _provisionable_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [device for device in devices if not device["provisioned"] and not device["saved"]]


def _no_devices_reason(devices: list[dict[str, Any]]) -> str:
    if any(not device["saved"] and device["provisioned"] for device in devices):
        return "already_provisioned"
    return "no_devices"


def _schedule_post_provision_config(
    hass: HomeAssistant,
    controller: StudioController,
    address: str,
    *,
    entry: ConfigEntry | None,
    store: _FlowStore,
) -> None:
    hass.async_create_task(
        _async_post_provision_config(
            hass,
            controller,
            address,
            entry=entry,
            store=store,
        )
    )


async def _async_post_provision_config(
    hass: HomeAssistant,
    controller: StudioController,
    address: str,
    *,
    entry: ConfigEntry | None,
    store: _FlowStore,
) -> None:
    try:
        await asyncio.wait_for(
            controller.configure(address),
            timeout=POST_PROVISION_CONFIG_TIMEOUT,
        )
    except Exception as error:
        _LOGGER.warning(
            "Studio Lighter provisioned %s but post-provision mesh configuration did not complete: %s",
            address,
            error,
        )
        return

    if entry is not None:
        await _async_update_entry_state(hass, entry, store.load())


async def _async_update_entry_state(hass, entry: ConfigEntry, state: AppState) -> None:
    state_dict = state.to_dict()
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, ENTRY_STATE: state_dict},
    )
    store: Store[dict[str, Any]] = Store(
        hass,
        STORAGE_VERSION,
        f"{STORAGE_KEY}.{entry.entry_id}",
    )
    await store.async_save(state_dict)
