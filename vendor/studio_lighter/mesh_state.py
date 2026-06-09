from __future__ import annotations

import os

from .storage import AppState, MeshNetworkState


def ensure_mesh_network(state: AppState) -> MeshNetworkState:
    if state.mesh_network is None:
        state.mesh_network = MeshNetworkState(
            network_key=os.urandom(16).hex(),
            application_key=os.urandom(16).hex(),
        )
    return state.mesh_network


def allocate_unicast_address(network: MeshNetworkState, element_count: int = 1) -> int:
    address = network.next_unicast_address
    network.next_unicast_address += max(element_count, 1)
    if network.next_unicast_address > 0x7FFF:
        raise ValueError("no unicast addresses left in mesh network")
    return address


def next_sequence(state: AppState) -> int:
    state.sequence_counter += 1
    if state.sequence_counter > 0xFFFFFF:
        raise ValueError("mesh sequence counter exhausted")
    return state.sequence_counter
