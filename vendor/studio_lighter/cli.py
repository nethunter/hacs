from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Sequence

from .adapters import AmaranMeshAdapter
from .constants import DEFAULT_VENDOR_COMPANY_ID, DEFAULT_VENDOR_MODEL_ID
from .control import ProtocolNotImplementedError
from .dev_tools import (
    add_replay_args,
    replay_power_on_off,
    send_blue_proxy,
    send_cct_proxy,
    send_power_on_off_proxy,
    send_raw_proxy,
    send_rgb_proxy,
)
from .mesh_config import build_appkey_add, build_composition_data_get, build_model_app_bind, build_model_subscription_add
from .mesh_crypto import encode_unsegmented_device_message
from .mesh_provisioning import provision_device
from .mesh_scan import find_mesh_device
from .mesh_proxy import send_packets_via_proxy
from .mesh_state import allocate_unicast_address, ensure_mesh_network, next_sequence
from .models import Light, LightState, Preset, Scene, resolve_provision_identity
from .service.controller import (
    apply_remembered_defaults,
    build_config_packets,
    configure_node,
    merge_light_state,
    remember_light_state,
    require_light,
)
from .storage import DEFAULT_STATE_PATH, MeshNodeState, StateStore
from .amaran_replay import ReplayPacket


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="studio-lighter")
    parser.add_argument(
        "--state-path",
        type=Path,
        default=DEFAULT_STATE_PATH,
        help=f"local state path (default: {DEFAULT_STATE_PATH})",
    )

    subcommands = parser.add_subparsers(dest="command", required=True)

    subcommands.add_parser("scan", help="scan for nearby Amaran mesh devices")

    provision = subcommands.add_parser("provision", help="record and provision an Amaran light")
    provision.add_argument("model", nargs="?", help="optional model label, e.g. 'Ace 25c' or ace-25c")
    provision.add_argument("--name", help="friendly light name")
    provision.add_argument("--address", required=True, help="BLE or mesh address")
    provision.add_argument("--debug-provision", action="store_true", help="print PB-GATT provisioning trace")
    provision.add_argument("--skip-config", action="store_true", help="skip AppKey/model configuration after provisioning")

    configure = subcommands.add_parser("configure", help="send AppKey/model config to a provisioned light")
    configure.add_argument("address", help="light address")
    add_config_args(configure)

    set_cmd = subcommands.add_parser("set", help="set on/off, CCT, tint, or RGB color")
    set_cmd.add_argument("address", help="light address")
    add_state_args(set_cmd)
    add_apply_args(set_cmd)

    preset = subcommands.add_parser("preset", help="manage presets")
    preset_subcommands = preset.add_subparsers(dest="preset_command", required=True)

    preset_save = preset_subcommands.add_parser("save", help="save a preset")
    preset_save.add_argument("name")
    preset_save.add_argument("address")
    add_state_args(preset_save)

    preset_apply = preset_subcommands.add_parser("apply", help="apply a saved preset")
    preset_apply.add_argument("name")
    add_apply_args(preset_apply)

    scene = subcommands.add_parser("scene", help="manage multi-light scenes")
    scene_subcommands = scene.add_subparsers(dest="scene_command", required=True)

    scene_save = scene_subcommands.add_parser("save", help="save a multi-light scene")
    scene_save.add_argument("name")
    scene_save.add_argument(
        "lights",
        nargs="+",
        metavar="LIGHT=STATE",
        help="light state, e.g. light-id=rgb=ff6600 or light-id=cct=5600,tint=0.5",
    )

    scene_apply = scene_subcommands.add_parser("apply", help="apply a saved scene")
    scene_apply.add_argument("name")
    add_apply_args(scene_apply)

    scene_show = scene_subcommands.add_parser("show", help="show a saved scene")
    scene_show.add_argument("name")

    scene_delete = scene_subcommands.add_parser("delete", help="delete a saved scene")
    scene_delete.add_argument("name")

    scene_subcommands.add_parser("list", help="list saved scenes")

    web_cmd = subcommands.add_parser("web", help="start the local web interface")
    web_cmd.add_argument("--host", default="127.0.0.1", help="bind address for the web server")
    web_cmd.add_argument("--port", type=int, default=8765, help="port for the web server")
    web_cmd.add_argument("--proxy-address", help="BLE address to use as the Mesh Proxy gateway")
    web_cmd.add_argument("--debug", action="store_true", help="run Flask in debug mode")
    web_cmd.add_argument(
        "--frontend-dev",
        action="store_true",
        help="start the Vite frontend dev server with hot reload",
    )
    web_cmd.add_argument("--frontend-port", type=int, default=5173, help="port for the Vite frontend dev server")

    dev = subcommands.add_parser("dev", help="development tools using Amaran Desktop mesh keys")
    dev_subcommands = dev.add_subparsers(dest="dev_command", required=True)

    replay = dev_subcommands.add_parser("replay-power", help="print captured power-on/off mesh packets")
    add_replay_args(replay)

    send_power = dev_subcommands.add_parser(
        "send-power-proxy",
        help="send captured power-on/off packets over Bluetooth Mesh Proxy GATT",
    )
    add_replay_args(send_power)
    add_dev_proxy_args(send_power)
    send_power.add_argument("--delay", type=float, default=1.0, help="delay between power-on and off writes")

    send_blue = dev_subcommands.add_parser(
        "send-blue-proxy",
        help="send the confirmed Amaran blue color command over Bluetooth Mesh Proxy GATT",
    )
    add_replay_args(send_blue)
    add_dev_proxy_args(send_blue)

    send_rgb = dev_subcommands.add_parser(
        "send-rgb-proxy",
        help="send an Amaran RGB color command over Bluetooth Mesh Proxy GATT",
    )
    add_replay_args(send_rgb)
    add_dev_proxy_args(send_rgb)
    send_rgb.add_argument("rgb", help="RGB color as 6-character hex, such as ff6600")

    send_cct = dev_subcommands.add_parser(
        "send-cct-proxy",
        help="send an Amaran CCT command over Bluetooth Mesh Proxy GATT",
    )
    add_replay_args(send_cct)
    add_dev_proxy_args(send_cct)
    send_cct.add_argument("kelvin", type=int, help="color temperature in kelvin, such as 5600")
    send_cct.add_argument(
        "--tint",
        type=float,
        default=0.0,
        help="green/magenta tint from -1.0 (green) to 1.0 (magenta); default is neutral",
    )

    send_raw = dev_subcommands.add_parser(
        "send-raw-proxy",
        help="send a raw Amaran access payload over Bluetooth Mesh Proxy GATT",
    )
    add_replay_args(send_raw)
    add_dev_proxy_args(send_raw)
    send_raw.add_argument("--access", help="full access payload hex, including opcode, e.g. 26d3...")
    send_raw.add_argument("--params-tail", help="9 parameter bytes after checksum; opcode 0x26 and checksum are added")
    send_raw.add_argument("--name", default="raw", help="label printed for the sent packet")

    return parser


def add_state_args(parser: argparse.ArgumentParser) -> None:
    on_group = parser.add_mutually_exclusive_group()
    on_group.add_argument("--on", action="store_true", help="turn the light on")
    on_group.add_argument("--off", action="store_true", help="turn the light off")
    parser.add_argument("--brightness", type=int, help="brightness percentage from 0 to 100 (protocol decoding pending)")
    parser.add_argument("--cct", type=int, help="color temperature in kelvin")
    parser.add_argument(
        "--tint",
        type=float,
        help="CCT green/magenta tint from -1.0 (green) to 1.0 (magenta)",
    )
    parser.add_argument("--rgb", help="RGB color as 6-character hex, such as ff6600")
    parser.add_argument("--hue", type=float, help="HSIC hue from 0 to 360 (protocol decoding pending)")
    parser.add_argument(
        "--saturation",
        type=float,
        help="HSIC saturation from 0 to 100 (protocol decoding pending)",
    )


def add_apply_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--proxy-address", help="BLE address/identifier to use as the Mesh Proxy gateway")
    parser.add_argument(
        "--destination",
        type=lambda value: int(value, 0),
        help="mesh destination address; defaults to the light unicast address",
    )
    parser.add_argument("--scan-timeout", type=float, default=10.0, help="BLE scan timeout in seconds")
    parser.add_argument("--listen", type=float, default=0.5, help="seconds to keep the proxy connection open after writes")
    parser.add_argument("--delay", type=float, default=0.0, help="delay between proxy writes")
    parser.add_argument("--verbose", action="store_true", help="print proxy notifications and packet details")


def add_dev_proxy_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--address", help="BLE address/identifier; scans for Mesh Proxy if omitted")
    parser.add_argument("--scan-timeout", type=float, default=10.0, help="BLE scan timeout in seconds")
    parser.add_argument("--listen", type=float, default=0.0, help="seconds to listen for Mesh Proxy Data Out notifications after writes")
    parser.add_argument("--verbose", action="store_true", help="print proxy notifications")


def add_config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scan-timeout", type=float, default=10.0, help="BLE scan timeout in seconds")
    parser.add_argument("--listen", type=float, default=1.0, help="seconds to listen for Mesh Proxy Data Out notifications")
    parser.add_argument("--delay", type=float, default=0.4, help="delay between config writes")
    parser.add_argument("--verbose", action="store_true", help="print proxy notifications")
    parser.add_argument(
        "--company-id",
        type=lambda value: int(value, 0),
        default=DEFAULT_VENDOR_COMPANY_ID,
        help="vendor company ID",
    )
    parser.add_argument(
        "--model-id",
        type=lambda value: int(value, 0),
        default=DEFAULT_VENDOR_MODEL_ID,
        help="vendor model ID",
    )
    parser.add_argument("--group-address", type=lambda value: int(value, 0), help="subscription group address")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store = StateStore(args.state_path)
    adapter = AmaranMeshAdapter()

    try:
        if args.command == "scan":
            return scan(adapter)
        if args.command == "provision":
            return provision(args, store)
        if args.command == "configure":
            return configure_light(args, store)
        if args.command == "set":
            return set_light(args, store, adapter)
        if args.command == "preset":
            return preset(args, store, adapter)
        if args.command == "scene":
            return scene(args, store, adapter)
        if args.command == "dev":
            return dev(args)
        if args.command == "web":
            return run_web(args, store)
    except (FileNotFoundError, KeyError, RuntimeError, ValueError, ProtocolNotImplementedError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    parser.error("unknown command")
    return 2


def run_web(args: argparse.Namespace, store: StateStore) -> int:
    from .web import run_server

    run_server(
        store,
        host=args.host,
        port=args.port,
        debug=args.debug,
        proxy_address=args.proxy_address,
        frontend_dev=args.frontend_dev,
        frontend_port=args.frontend_port,
    )
    return 0


def scan(adapter: AmaranMeshAdapter) -> int:
    results = adapter.scan()
    if not results:
        print("No Amaran mesh devices found.")
        return 0

    for result in results:
        status = "provisioned" if result.provisioned else "unprovisioned"
        model = result.model or "unknown model"
        rssi = "" if result.rssi is None else f"\trssi={result.rssi}"
        print(f"{result.address}\t{model}\t{result.name}\t{status}{rssi}")
    return 0


def provision(args: argparse.Namespace, store: StateStore) -> int:
    state = store.load()
    network = ensure_mesh_network(state)
    unicast_address = allocate_unicast_address(network)

    device_name = None
    if args.model is None or args.name is None:
        device = asyncio.run(find_mesh_device(args.address))
        if device is not None:
            device_name = device.name

    light_name, model = resolve_provision_identity(
        name=args.name,
        model=args.model,
        device_name=device_name,
    )
    result = asyncio.run(
        provision_device(
            address=args.address,
            network_key=bytes.fromhex(network.network_key),
            application_key=bytes.fromhex(network.application_key),
            unicast_address=unicast_address,
            iv_index=network.iv_index,
            debug=args.debug_provision,
        )
    )
    light = Light(
        name=light_name,
        model=model,
        address=args.address,
        mesh_address=unicast_address,
    )
    network.next_unicast_address = max(
        network.next_unicast_address,
        unicast_address + result.element_count,
    )
    light.validate()
    state.lights[light.address] = light
    state.mesh_nodes[light.address] = MeshNodeState(
        light_address=light.address,
        unicast_address=unicast_address,
        device_key=result.device_key.hex(),
        element_count=result.element_count,
        ble_address=args.address,
    )
    store.save(state)
    print(
        f"Provisioned {light.name} at {light.address} "
        f"mesh_address={unicast_address} elements={result.element_count}."
    )
    if args.skip_config:
        print("Skipped AppKey/model configuration.")
    else:
        configure_node(
            args,
            state,
            light,
            state.mesh_nodes[light.address],
            company_id=DEFAULT_VENDOR_COMPANY_ID,
            model_id=DEFAULT_VENDOR_MODEL_ID,
            group_address=network.group_address,
        )
        store.save(state)
    return 0


def configure_light(args: argparse.Namespace, store: StateStore) -> int:
    state = store.load()
    light = require_light(state.lights, args.address)
    if args.address not in state.mesh_nodes:
        raise RuntimeError(f"no mesh node state for {args.address!r}; run provision first")
    if state.mesh_network is None:
        raise RuntimeError("no local mesh network exists; run provision first")

    node = state.mesh_nodes[args.address]
    configure_node(
        args,
        state,
        light,
        node,
        company_id=args.company_id,
        model_id=args.model_id,
        group_address=args.group_address or state.mesh_network.group_address,
    )
    store.save(state)
    return 0


def set_light(args: argparse.Namespace, store: StateStore, adapter: AmaranMeshAdapter) -> int:
    state = store.load()
    light = require_light(state.lights, args.address)
    light_state = apply_remembered_defaults(state, light.address, state_from_args(args))
    result = adapter.apply_state(
        state,
        light,
        light_state,
        proxy_address=args.proxy_address,
        destination=args.destination,
        scan_timeout=args.scan_timeout,
        listen_seconds=args.listen,
    )
    remember_light_state(state, light.address, light_state)
    store.save(state)
    print_apply_result(result, verbose=args.verbose)
    print(f"Applied state to {light.name}: {light_state.to_dict()}")
    return 0


def preset(args: argparse.Namespace, store: StateStore, adapter: AmaranMeshAdapter) -> int:
    if args.preset_command == "save":
        return save_preset(args, store)
    if args.preset_command == "apply":
        return apply_preset(args, store, adapter)
    raise ValueError("unknown preset command")


def scene(args: argparse.Namespace, store: StateStore, adapter: AmaranMeshAdapter) -> int:
    if args.scene_command == "save":
        return save_scene(args, store)
    if args.scene_command == "apply":
        return apply_scene(args, store, adapter)
    if args.scene_command == "show":
        return show_scene(args, store)
    if args.scene_command == "delete":
        return delete_scene(args, store)
    if args.scene_command == "list":
        return list_scenes(store)
    raise ValueError("unknown scene command")


def dev(args: argparse.Namespace) -> int:
    if args.dev_command == "replay-power":
        return replay_power_on_off(args)
    if args.dev_command == "send-power-proxy":
        return send_power_on_off_proxy(args)
    if args.dev_command == "send-blue-proxy":
        return send_blue_proxy(args)
    if args.dev_command == "send-rgb-proxy":
        return send_rgb_proxy(args)
    if args.dev_command == "send-cct-proxy":
        return send_cct_proxy(args)
    if args.dev_command == "send-raw-proxy":
        return send_raw_proxy(args)
    raise ValueError("unknown dev command")


def save_preset(args: argparse.Namespace, store: StateStore) -> int:
    app_state = store.load()
    require_light(app_state.lights, args.address)
    light_state = state_from_args(args)
    preset = Preset(name=args.name, light_address=args.address, state=light_state)
    preset.validate()
    app_state.presets[preset.name] = preset
    store.save(app_state)
    print(f"Saved preset {preset.name}.")
    return 0


def apply_preset(args: argparse.Namespace, store: StateStore, adapter: AmaranMeshAdapter) -> int:
    app_state = store.load()
    if args.name not in app_state.presets:
        raise KeyError(f"unknown preset {args.name!r}")
    preset = app_state.presets[args.name]
    light = require_light(app_state.lights, preset.light_address)
    light_state = apply_remembered_defaults(app_state, light.address, preset.state)
    result = adapter.apply_state(
        app_state,
        light,
        light_state,
        proxy_address=args.proxy_address,
        destination=args.destination,
        scan_timeout=args.scan_timeout,
        listen_seconds=args.listen,
    )
    remember_light_state(app_state, light.address, light_state)
    store.save(app_state)
    print_apply_result(result, verbose=args.verbose)
    print(f"Applied preset {preset.name} to {light.name}.")
    return 0


def save_scene(args: argparse.Namespace, store: StateStore) -> int:
    app_state = store.load()
    light_states = {
        address: state
        for address, state in (parse_scene_light_spec(spec) for spec in args.lights)
    }
    for address in light_states:
        require_light(app_state.lights, address)

    scene = Scene(name=args.name, light_states=light_states)
    scene.validate()
    app_state.scenes[scene.name] = scene
    store.save(app_state)
    print(f"Saved scene {scene.name} with {len(scene.light_states)} lights.")
    return 0


def apply_scene(args: argparse.Namespace, store: StateStore, adapter: AmaranMeshAdapter) -> int:
    app_state = store.load()
    if args.name not in app_state.scenes:
        raise KeyError(f"unknown scene {args.name!r}")

    scene_obj = app_state.scenes[args.name]
    targets = [
        (
            require_light(app_state.lights, address),
            apply_remembered_defaults(app_state, address, light_state),
        )
        for address, light_state in scene_obj.light_states.items()
    ]
    proxy_address = args.proxy_address or next(iter(scene_obj.light_states))
    result = adapter.apply_states(
        app_state,
        targets,
        proxy_address=proxy_address,
        scan_timeout=args.scan_timeout,
        delay_seconds=args.delay,
        listen_seconds=args.listen,
    )
    for light, light_state in targets:
        remember_light_state(app_state, light.address, light_state)
    store.save(app_state)
    print_apply_result(result, verbose=args.verbose, scene_name=scene_obj.name)
    print(f"Applied scene {scene_obj.name} to {len(scene_obj.light_states)} lights via one proxy connection.")
    return 0


def show_scene(args: argparse.Namespace, store: StateStore) -> int:
    app_state = store.load()
    if args.name not in app_state.scenes:
        raise KeyError(f"unknown scene {args.name!r}")

    scene_obj = app_state.scenes[args.name]
    print(f"{scene_obj.name}\t{len(scene_obj.light_states)} lights")
    for address, light_state in scene_obj.light_states.items():
        light = app_state.lights.get(address)
        name = light.name if light else "unknown light"
        print(f"  {address}\t{name}\t{light_state.to_dict()}")
    return 0


def delete_scene(args: argparse.Namespace, store: StateStore) -> int:
    app_state = store.load()
    if args.name not in app_state.scenes:
        raise KeyError(f"unknown scene {args.name!r}")
    del app_state.scenes[args.name]
    store.save(app_state)
    print(f"Deleted scene {args.name}.")
    return 0


def list_scenes(store: StateStore) -> int:
    app_state = store.load()
    if not app_state.scenes:
        print("No scenes saved.")
        return 0

    for scene_obj in app_state.scenes.values():
        print(f"{scene_obj.name}\t{len(scene_obj.light_states)} lights")
    return 0


def parse_scene_light_spec(spec: str) -> tuple[str, LightState]:
    if "=" not in spec:
        raise ValueError("scene light specs must look like ADDRESS=rgb=ff6600")

    address, raw_state = spec.split("=", 1)
    if not address or not raw_state:
        raise ValueError("scene light specs must include both address and state")

    values: dict[str, int | float | str | bool] = {}
    for item in raw_state.split(","):
        if "=" not in item:
            raise ValueError(f"invalid scene state item {item!r}; expected key=value")
        key, value = item.split("=", 1)
        if key == "on":
            values["on"] = value.lower() in {"1", "true", "yes", "on"}
        elif key == "off":
            values["on"] = not (value.lower() in {"1", "true", "yes", "on"})
        elif key in {"brightness", "cct"}:
            values[key] = int(value)
        elif key in {"tint", "hue", "saturation"}:
            values[key] = float(value)
        elif key == "rgb":
            values[key] = value
        else:
            raise ValueError(f"unknown scene state key {key!r}")

    on = values.get("on")
    if not isinstance(on, bool):
        on = None

    light_state = LightState(
        on=on,
        brightness=values.get("brightness") if isinstance(values.get("brightness"), int) else None,
        cct=values.get("cct") if isinstance(values.get("cct"), int) else None,
        tint=values.get("tint") if isinstance(values.get("tint"), float) else None,
        rgb=values.get("rgb") if isinstance(values.get("rgb"), str) else None,
        hue=values.get("hue") if isinstance(values.get("hue"), float) else None,
        saturation=values.get("saturation") if isinstance(values.get("saturation"), float) else None,
    ).normalized()
    if not light_state.to_dict():
        raise ValueError("scene light state cannot be empty")
    light_state.validate()
    return address, light_state


def print_apply_result(result, *, verbose: bool, scene_name: str | None = None) -> None:
    prefix = "scene" if scene_name else "sent"
    for applied, sent_packet in zip(result.applied, result.sent, strict=True):
        label = f"{prefix} {sent_packet.name}" if scene_name else f"sent {sent_packet.name}"
        line = (
            f"{label}\tseq={sent_packet.sequence}"
            f"\tdst=0x{applied.destination:04x}\tproxy={result.proxy_address}"
        )
        if verbose:
            line += (
                f"\taccess={applied.packet.access_payload.hex()}"
                f"\tproxy_pdu={sent_packet.proxy_pdu.hex()}"
            )
        print(line)
        if scene_name:
            print(f"Applied scene {scene_name} to {applied.light.name}: {applied.state.to_dict()}")
    if verbose:
        for index, notification in enumerate(result.notifications, 1):
            print(f"proxy notification {index}: {notification.hex()}")


def state_from_args(args: argparse.Namespace) -> LightState:
    on: bool | None = None
    if getattr(args, "on", False):
        on = True
    elif getattr(args, "off", False):
        on = False

    light_state = LightState(
        on=on,
        brightness=args.brightness,
        cct=args.cct,
        tint=args.tint,
        rgb=args.rgb,
        hue=args.hue,
        saturation=args.saturation,
    ).normalized()
    if not light_state.to_dict():
        raise ValueError("provide at least one control field such as --on, --off, --rgb, or --cct")
    light_state.validate()
    return light_state


if __name__ == "__main__":
    raise SystemExit(main())
