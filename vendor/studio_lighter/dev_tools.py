"""Development-only replay and Amaran Desktop proxy send helpers."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from .amaran_desktop import DEFAULT_AMARAN_DB, load_mesh_credentials
from .amaran_replay import (
    ReplayPacket,
    build_blue_packet,
    build_cct_access,
    build_power_on_off_packets,
    build_raw_access_packet,
    build_rgb_access,
    build_vendor_color_access,
)
from .constants import DEFAULT_GROUP_ADDRESS
from .mesh_proxy import make_network_proxy_pdu, send_packets_via_proxy


def add_replay_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--amaran-db",
        type=Path,
        default=DEFAULT_AMARAN_DB,
        help=f"Amaran Desktop DB path (default: {DEFAULT_AMARAN_DB})",
    )
    parser.add_argument(
        "--sequence",
        type=int,
        required=True,
        help="first 24-bit mesh sequence number; must be higher than previous sends",
    )
    parser.add_argument("--source", type=int, default=1, help="source unicast address")
    parser.add_argument("--destination", type=int, default=DEFAULT_GROUP_ADDRESS, help="group/unicast destination")
    parser.add_argument("--iv-index", type=int, default=0, help="Bluetooth Mesh IV index")
    parser.add_argument("--ttl", type=int, default=6, help="Bluetooth Mesh TTL")


def build_replay_packets(args: argparse.Namespace) -> list[ReplayPacket]:
    credentials = load_mesh_credentials(args.amaran_db)
    return build_power_on_off_packets(
        network_key=credentials.network_key,
        application_key=credentials.application_key,
        first_sequence=args.sequence,
        source=args.source,
        destination=args.destination,
        iv_index=args.iv_index,
        ttl=args.ttl,
    )


def replay_power_on_off(args: argparse.Namespace) -> int:
    packets = build_replay_packets(args)

    print("Emit each network_pdu as Bluetooth Mesh Message AD type 0x2a.")
    print("For proxy GATT, write proxy_pdu to Mesh Proxy Data In characteristic 0x2add.")
    for packet in packets:
        proxy_pdu = make_network_proxy_pdu(packet.network_pdu)
        print(
            "\t".join(
                [
                    packet.name,
                    f"seq={packet.sequence}",
                    f"access={packet.access_payload.hex()}",
                    f"network_pdu={packet.network_pdu.hex()}",
                    f"mesh_message_ad_type=0x{packet.mesh_message_ad_type:02x}",
                    f"proxy_pdu={proxy_pdu.hex()}",
                ]
            )
        )
    return 0


async def _send_desktop_packets(args: argparse.Namespace, packets: list[ReplayPacket]) -> tuple[list, list[bytes]]:
    return await send_packets_via_proxy(
        packets,
        address=args.address,
        scan_timeout=args.scan_timeout,
        delay_seconds=getattr(args, "delay", 0.0),
        listen_seconds=args.listen,
    )


def send_power_on_off_proxy(args: argparse.Namespace) -> int:
    packets = build_replay_packets(args)
    sent, notifications = asyncio.run(_send_desktop_packets(args, packets))
    for packet in sent:
        print(f"sent {packet.name}\tseq={packet.sequence}\tproxy_pdu={packet.proxy_pdu.hex()}")
    _print_notifications(notifications, verbose=args.verbose)
    return 0


def send_blue_proxy(args: argparse.Namespace) -> int:
    credentials = load_mesh_credentials(args.amaran_db)
    packet = build_blue_packet(
        network_key=credentials.network_key,
        application_key=credentials.application_key,
        sequence=args.sequence,
        source=args.source,
        destination=args.destination,
        iv_index=args.iv_index,
        ttl=args.ttl,
    )
    sent, notifications = asyncio.run(_send_desktop_packets(args, [packet]))
    for sent_packet in sent:
        print(f"sent {sent_packet.name}\tseq={sent_packet.sequence}\tproxy_pdu={sent_packet.proxy_pdu.hex()}")
    _print_notifications(notifications, verbose=args.verbose)
    return 0


def send_rgb_proxy(args: argparse.Namespace) -> int:
    credentials = load_mesh_credentials(args.amaran_db)
    access_payload = build_rgb_access(args.rgb)
    packet = build_raw_access_packet(
        network_key=credentials.network_key,
        application_key=credentials.application_key,
        access_payload=access_payload,
        sequence=args.sequence,
        source=args.source,
        destination=args.destination,
        iv_index=args.iv_index,
        ttl=args.ttl,
        name=f"rgb-{args.rgb.removeprefix('#').lower()}",
    )
    sent, notifications = asyncio.run(_send_desktop_packets(args, [packet]))
    for sent_packet in sent:
        print(
            f"sent {sent_packet.name}\tseq={sent_packet.sequence}"
            f"\taccess={access_payload.hex()}\tproxy_pdu={sent_packet.proxy_pdu.hex()}"
        )
    _print_notifications(notifications, verbose=args.verbose)
    return 0


def send_cct_proxy(args: argparse.Namespace) -> int:
    credentials = load_mesh_credentials(args.amaran_db)
    access_payload = build_cct_access(args.kelvin, tint=args.tint)
    packet = build_raw_access_packet(
        network_key=credentials.network_key,
        application_key=credentials.application_key,
        access_payload=access_payload,
        sequence=args.sequence,
        source=args.source,
        destination=args.destination,
        iv_index=args.iv_index,
        ttl=args.ttl,
        name=f"cct-{args.kelvin}k-tint-{args.tint:g}",
    )
    sent, notifications = asyncio.run(_send_desktop_packets(args, [packet]))
    for sent_packet in sent:
        print(
            f"sent {sent_packet.name}\tseq={sent_packet.sequence}"
            f"\taccess={access_payload.hex()}\tproxy_pdu={sent_packet.proxy_pdu.hex()}"
        )
    _print_notifications(notifications, verbose=args.verbose)
    return 0


def send_raw_proxy(args: argparse.Namespace) -> int:
    if bool(args.access) == bool(args.params_tail):
        raise ValueError("provide exactly one of --access or --params-tail")

    if args.access:
        access_payload = bytes.fromhex(args.access)
    else:
        access_payload = build_vendor_color_access(bytes.fromhex(args.params_tail))

    credentials = load_mesh_credentials(args.amaran_db)
    packet = build_raw_access_packet(
        network_key=credentials.network_key,
        application_key=credentials.application_key,
        access_payload=access_payload,
        sequence=args.sequence,
        source=args.source,
        destination=args.destination,
        iv_index=args.iv_index,
        ttl=args.ttl,
        name=args.name,
    )
    sent, notifications = asyncio.run(_send_desktop_packets(args, [packet]))
    for sent_packet in sent:
        print(f"sent {sent_packet.name}\tseq={sent_packet.sequence}\tproxy_pdu={sent_packet.proxy_pdu.hex()}")
    _print_notifications(notifications, verbose=args.verbose)
    return 0


def _print_notifications(notifications: list[bytes], *, verbose: bool) -> None:
    if not verbose:
        return
    for index, notification in enumerate(notifications, 1):
        print(f"proxy notification {index}: {notification.hex()}")
