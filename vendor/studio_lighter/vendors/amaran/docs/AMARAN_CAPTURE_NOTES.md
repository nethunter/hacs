# Amaran Ace 25c Capture Notes

These notes summarize safe protocol observations from the local pairing/control capture. Do not copy real network keys, application keys, `amaran.db`, or raw packet dumps into this repo.

## Capture Summary

- Capture file: `logs/amaran-log.pcapng` (ignored by git via `*.pcapng`).
- Wireshark/TShark decodes the traffic as Nordic BLE, Bluetooth Mesh beacons, Bluetooth Mesh network PDUs, and ATT provisioning traffic.
- Observed traffic counts:
  - 5,262 total frames.
  - 520 Bluetooth Mesh beacon frames.
  - 287 Bluetooth Mesh network PDU frames.
  - 40 ATT frames.

## Device Discovery

- The same BLE advertiser appears throughout the capture.
- Before provisioning, the light advertises Mesh Proxy service UUID `0x1828`.
- During unprovisioned discovery, the light advertises Mesh Provisioning service UUID `0x1827`.
- Unprovisioned Device Beacon payload decodes with:
  - OOB information: `0x0000`.
  - A stable device UUID in the beacon.
  - URI hash values that vary in the capture.
- Secure Network Beacons are visible before provisioning traffic, with IV Index `0`.

## GATT Provisioning Shape

The provisioning connection starts after repeated unprovisioned beacons:

- Primary service discovery finds Mesh Provisioning service `0x1827`.
- Mesh Provisioning Data In characteristic is discovered as UUID `0x2adc`.
- Mesh Provisioning Data Out characteristic is discovered as UUID `0x2adb`.
- Notifications/indications are enabled on provisioning-related CCCD handles.
- Provisioning PDUs are written as ATT Write Commands to the Data In value handle.

Observed Data In write payload prefixes:

- `03 00 00`
- `03 02 00 00 00 00 00`
- `03 03 ...`
- `03 05 ...`

The leading `0x03` byte is the PB-GATT transaction start marker used by Bluetooth Mesh provisioning over GATT. The next byte is the provisioning PDU type.

## Network PDU Status

TShark decodes the mesh network envelope but does not decrypt the captured mesh network PDUs with the currently configured Wireshark key row.

Observed network PDU metadata:

- IVI: `0`.
- Captured NID values: `0x70` and `0x64`.
- Network source/destination/model fields are not available until the matching network key decrypts the network layer.

The currently configured key row derives a different Bluetooth Mesh NID than either captured NID. That suggests one of:

- The key row is not from this exact provisioning/control session.
- The capture includes traffic from a previous network before the shown key row was active.
- The key was copied from a different Amaran Desktop database row.

## Sidus `network.json` Check

The local Sidus Link container includes a `network.json` file with network/device metadata, but it does not expose explicit Bluetooth Mesh `netKey`/`appKey` fields.

Redacted extraction/testing results:

- Direct key-field search found no `netKey`, `appKey`, `deviceKey`, or IV index fields.
- The file contains a short network identifier, a network UUID, node metadata, and compact config blobs.
- Tested all direct 16-byte hex windows from the JSON plus common string derivations (`md5` and `sha256[:16]`) against the capture NIDs.
- Some derived candidates coincidentally matched NID `0x70` or `0x64`, but none decrypted the network layer in TShark.

Current conclusion: this Sidus `network.json` is useful for device metadata, but it is not sufficient to decrypt the captured Bluetooth Mesh network PDUs.

## Amaran Desktop Capture

Second capture: `logs/amaran-log-2.pcapng`.

The key row in Wireshark's `btmesh_nw_keys` file still did not match this capture. The working keys came from Amaran Desktop's local SQLite database:

- Database path: `~/Library/Application Support/amaran Desktop/30484_secure_id/amaran.db`.
- Table: `mesh`.
- Key columns: `net_key`, `app_key`.
- Fixture metadata table: `fixtures`.

Redacted decode results:

- Capture size: 32,509 frames.
- Bluetooth Mesh beacons: 935 frames.
- Bluetooth Mesh network PDUs: 187 frames.
- Decrypted network-layer rows using the Amaran Desktop DB mesh row: 165.
- The `fixtures` table maps `amaran Ace 25c #1` to node address `2`.

Important decoded addresses:

- `src=2`: Ace 25c fixture.
- `dst=1`: likely provisioner/controller node.
- `dst=65535`: all-nodes broadcast.
- `dst=49152`: group address from the Amaran Desktop `groups` table.

First decoded access payload groups:

| Source | Destination | Opcode | Parameters | Notes |
| --- | --- | --- | --- | --- |
| `2` | `65535` | `0x824e` | none | Repeated broadcast status-like access payload. |
| `2` | `1` | `0x0026` | `820300a434205f8c9c00` | Vendor/application payload; likely one control/status transaction. |
| `2` | `1` | `0x0031` | `337631303145` | ASCII-like payload bytes after opcode. |
| `1` | `49152` | `0x0026` | `0e00000000000000000e` | Controller/group-directed payload. |
| `2` | `1` | `0x0026` | `d30100000080568b7001` | Vendor/application payload. |
| `1` | `49152` | `0x0026` | `0a00000000000000000a` | Controller/group-directed payload. |
| `2` | `1` | `0x0026` | `bb00002dbca91f00000a` | Vendor/application payload. |

Some decrypted network messages still do not show access-layer opcodes. These are likely control messages or access messages that need additional segmentation/reassembly interpretation.

## Green-On / Off Replay

Third capture: `logs/amaran-log-3.pcapng`.

Scenario: provision one light in Amaran Desktop, turn it on where it shines light green, then turn it off.

Decoded controller-originated command payloads:

| Action | Source | Destination | Opcode | Parameters | Access payload |
| --- | --- | --- | --- | --- | --- |
| Green/on | `1` | `49152` | `0x0026` | `0e00000000000000000e` | `260e00000000000000000e` |
| Off | `1` | `49152` | `0x0026` | `0a00000000000000000a` | `260a00000000000000000a` |

The Python mesh encoder reproduces captured encrypted Network PDUs byte-for-byte for the observed sequence numbers:

- Green/on captured at sequence `645`.
- Off captured at sequence `646`.

The CLI can now emit equivalent Bluetooth Mesh Network PDUs:

```shell
studio-lighter replay-green --sequence 647
```

Use a sequence number higher than previous packets from the same source address. Reusing captured sequence numbers can trigger Bluetooth Mesh replay protection.

Transmit note: the command prints packet bytes only. macOS CoreBluetooth and Bleak do not expose raw Bluetooth Mesh advertising transmit. To send these packets, wrap each `network_pdu` as Bluetooth Mesh Message AD type `0x2a` using firmware on an nRF52840 or another adapter that can transmit raw BLE advertising data.

## Next Steps

1. Add an nRF52840 transmitter path for Bluetooth Mesh Message AD type `0x2a`.
2. Capture separate short traces for brightness, CCT, and RGB color.
3. Decode each trace with the Amaran Desktop `mesh` table keys and compare opcode `0x0026` parameters.
4. Map controller-originated packets (`src=1`) separately from fixture status packets (`src=2`).

## Confirmed Blue Command

Capture: `logs/amaran-desktop-6.pcapng`.

Scenario: pair, then change color to blue.

Confirmed controller-originated blue command:

| Action | Source | Destination | Opcode | Parameters | Access payload |
| --- | --- | --- | --- | --- | --- |
| Blue | `1` | `49152` | `0x0026` | `d3a0000000a00f000084` | `26d3a0000000a00f000084` |

The command was confirmed live over Bluetooth Mesh Proxy GATT with a fresh sequence number.

## Color Payload Checksum

Capture: `logs/amaran-desktop-7.pcapng`.

Scenario: change to black, then red.

New controller-originated color/control payloads:

| Candidate Action | Source | Destination | Opcode | Parameters | Access payload |
| --- | --- | --- | --- | --- | --- |
| Black | `1` | `49152` | `0x0026` | `24a00000000000000084` | `2624a00000000000000084` |
| Red | `1` | `49152` | `0x0026` | `1ea0000000000000fa84` | `261ea0000000000000fa84` |

The first parameter byte is a checksum: sum of the following 9 parameter bytes modulo 256.

Examples:

- Blue tail `a0000000a00f000084` -> checksum `d3`.
- Black tail `a00000000000000084` -> checksum `24`.
- Red tail `a0000000000000fa84` -> checksum `1e`.
- Purple tail `a0000000a00f00fa84` -> checksum `cd`; confirmed live.
- Orange tail `a000000000401ffa84` -> checksum `7d`; confirmed live.

The CLI can now send arbitrary decoded opcode `0x26` payload tails:

```shell
studio-lighter send-raw-proxy --sequence 130021 --params-tail a0000000000000fa84
```

## Desktop RGB Payloads

Capture: `logs/amaran-desktop-8.pcapng`.

Scenario: Amaran Desktop sets RGB colors `000000`, `FF0000`, `FFFF00`, `FFFFFF`, `00FFFF`, and `0000FF`.

Decoded controller-originated color payloads:

| RGB | Source | Destination | Opcode | Parameters | Access payload |
| --- | --- | --- | --- | --- | --- |
| `000000` | `1` | `49152` | `0x0026` | `24a00000000000000084` | `2624a00000000000000084` |
| `FF0000` | `1` | `49152` | `0x0026` | `1ea0000000000000fa84` | `261ea0000000000000fa84` |
| `FFFF00` | `1` | `49152` | `0x0026` | `dca000000000803efa84` | `26dca000000000803efa84` |
| `FFFFFF` | `1` | `49152` | `0x0026` | `8ba0000000a08f3efa84` | `268ba0000000a08f3efa84` |
| `00FFFF` | `1` | `49152` | `0x0026` | `91a0000000a08f3e0084` | `2691a0000000a08f3e0084` |
| `0000FF` | `1` | `49152` | `0x0026` | `d3a0000000a00f000084` | `26d3a0000000a00f000084` |

The Desktop `0000FF` payload is the same captured blue command confirmed earlier. Live calibration showed it appears purplish-blue on the Ace 25c; a less-magenta visual blue used tail `a0000000a00f000040`.

The six Desktop RGB samples fit an additive byte mapping:

- Tail bytes start with `a0000000` and end with `84`.
- Blue contributes `a0` to byte 5 and `0f` to byte 6.
- Green contributes `80` to byte 6 and `3e` to byte 7.
- Red contributes `fa` to byte 8.

For an RGB color `(r, g, b)`, the current encoder applies a `0.75` midtone gamma to each 8-bit channel before scaling. This keeps the captured 0/255 Desktop anchors exact while making `ff6600` land on the live-confirmed orange payload.

It builds tail bytes:

```text
a0 00 00 00 gamma_scale(b, a0) gamma_scale(g, 80)+gamma_scale(b, 0f) gamma_scale(g, 3e) gamma_scale(r, fa) 84
```

Then it prefixes opcode `0x26` and the checksum byte.

## Captured Midtone RGB And CCT Payloads

Capture: `logs/amaran-desktop-cct.pcapng`.

Scenario: Amaran Desktop sets RGB colors `400000`, `40C000`, and `40C0FF`, then switches to 5000K CCT and 5600K CCT.

Decoded controller-originated payloads:

| Action | Source | Destination | Opcode | Parameters | Access payload |
| --- | --- | --- | --- | --- | --- |
| `400000` | `1` | `49152` | `0x0026` | `22a00000000000c03e84` | `2622a00000000000c03e84` |
| `40C000` | `1` | `49152` | `0x0026` | `61a00000000010ef3e84` | `2661a00000000010ef3e84` |
| `40C0FF` | `1` | `49152` | `0x0026` | `10a0000000a01fef3e84` | `2610a0000000a01fef3e84` |
| 5000K CCT | `1` | `49152` | `0x0026` | `a40000000040419f0282` | `26a40000000040419f0282` |
| 5600K CCT | `1` | `49152` | `0x0026` | `68000000004001a30282` | `2668000000004001a30282` |
| 5600K, magenta +0.5 | `1` | `49152` | `0x0026` | `48000000002001a30282` | `2648000000002001a30282` |
| 5600K, magenta +1.0 | `1` | `49152` | `0x0026` | `27000000000000a30282` | `2627000000000000a30282` |

The `40C0FF` payload was confirmed live and matches the Amaran Desktop color. The generic RGB encoder keeps this and the other captured RGB samples as exact anchors before falling back to the current approximate interpolation.

The CCT values use a linear little-endian field in parameter bytes 6-7. Tint changes byte 5 on a symmetric green/magenta axis: `0x00` full magenta, `0x40` neutral, `0x80` full green. At the tint endpoints, the CCT field nudges by one LSB. The implementation calculates tint for any supported CCT value:

```text
cct_value = 0x9f41 + round((kelvin - 5000) / 10) * 0x10
tint_byte = round(0x40 - tint * 0x40)
cct_value -= round(tint)
tail = 00 00 00 00 tint_byte low(cct_value) high(cct_value) 02 82
```

This formula was confirmed live for 3200K (`2659000000004001940282`) and 6500K (`260d0000000040a1a80282`). Neutral CCT values must stay on the 10K protocol grid so the CCT low nibble remains `0x1`; 5K half-step values with low nibble `0x9` have been observed to render green on hardware.

Capture: `logs/amaran-desktop-9.pcapng` shows CCT tint adjustments at 5600K. The CLI currently exposes tint from `-1.0` (green) to `1.0` (magenta) and preserves the exact captured endpoints:

```text
5600K neutral       26 68 00 00 00 00 40 01 a3 02 82
5600K magenta +0.5  26 48 00 00 00 00 20 01 a3 02 82
5600K magenta +1    26 27 00 00 00 00 00 00 a3 02 82
5600K green -1      26 a9 00 00 00 00 80 02 a3 02 82
```

## Desktop Color Changes Capture

Capture: `logs/amaran-desktop-color-changes.pcapng`.

Scenario: annotated Amaran Desktop changes across power, CCT, brightness, RGB, and HSI/HSIC controls. The capture decrypted with the Amaran Desktop `mesh` table keys. Controller-originated packets below are writes to Mesh Proxy Data In.

| User action | Frame | Source | Destination | Access payload | Notes |
| --- | ---: | ---: | ---: | --- | --- |
| Turn off | `13939` | `1` | `2` | `268c00000000000000008c` | Unicast power-off payload |
| Turn on | `14648` | `1` | `2` | `268d00000000000000018c` | Unicast power-on payload |
| 6500K CCT | `15970` | `1` | `2` | `26f30000000040a1a8e882` | CCT 6500K with brightness byte `e8` |
| 85% brightness | `16660` | `1` | `2` | `26e300000000000080d48f` | Brightness-only payload |
| 11% brightness | `17379` | `1` | `2` | `262a000000000000801b8f` | Nearest brightness write before frame `17400` |
| 50% brightness | `18078` | `1` | `2` | `260c000000000000007d8f` | Brightness-only payload |
| Cyan `#00BBFF`, hue 197, sat 100 | `19348` | `1` | `2` | `26f0000000051cb9187d81` | HSI/HSIC payload family, brightness byte `7d` |
| Saturation 50% | `21176` | `1` | `2` | `2663000000059cac187d81` | Same HSI/HSIC family |
| Turn off | `22068` | `1` | `2` | `268c00000000000000008c` | Repeat confirms unicast power-off |
| Turn on | `22567` | `1` | `2` | `268d00000000000000018c` | Repeat confirms unicast power-on |
| RGB `00BB00`, brightness 50% | `25630` | `1` | `2` | `26e0401f000000d02d0084` | RGB payload with explicit brightness prefix |
| RGB `00BBFF`, brightness 50% | `26918` | `1` | `2` | `268f401f0000a0df2d0084` | Blue channel adds to RGB bytes |
| Brightness 89% | `28407` | `1` | `2` | `26ed00000000000080de8f` | Brightness byte `de` |
| Turn off | `29561` | `1` | `2` | `268c00000000000000008c` | Repeat confirms unicast power-off |
| Turn on | `30007` | `1` | `2` | `268d00000000000000018c` | Repeat confirms unicast power-on |
| 5000K CCT, G/M 0 | `30684` | `1` | `2` | `26800000000040419fde82` | CCT 5000K with brightness byte `de` |
| Magenta 0.8 | `31586` | `1` | `2` | `267f0000000040409fde82` | Captured as exact anchor |
| Green 0.5 | `32377` | `1` | `2` | `262000000000e0419fde82` | Captured as exact anchor |
| HSI hue 197, sat 50%, brightness 89% | `33371` | `1` | `2` | `2644000000059cac98de81` | HSI/HSIC payload with brightness byte `de` |

Decoded patterns:

- Unicast power uses payloads ending in `8c`, not the older group-directed `260e...` and `260a...` payloads.
- Brightness-only payloads end in `8f`. The second-to-last byte maps to `floor(percent * 2.5)`: 50% -> `7d`, 85% -> `d4`, 89% -> `de`.
- CCT-with-brightness payloads keep the CCT little-endian bytes and put the brightness byte before the final `82`.
- RGB-with-brightness uses a different prefix than the older RGB-only payload family. Only `00BB00` and `00BBFF` at 50% are implemented as exact anchors for now.
- HSI/HSIC uses a separate payload family ending in `81`. The capture proves anchors for hue `197` at saturation `100`/`50`, but not enough to interpolate arbitrary hue/saturation safely.

## Desktop RGB Brightness And HSI Sweep

Capture: `logs/amaran-desktop-rgb-changes.pcapng`.

Scenario: starting from on, brightness 50%, CCT 5000K, tint 0, then sweeping brightness endpoints, RGB colors at 100% and 50%, and HSI hue at saturation 100%.

| User action | Frame | Source | Destination | Access payload | Notes |
| --- | ---: | ---: | ---: | --- | --- |
| Starting brightness 50% | `3674` | `1` | `2` | `260c000000000000007d8f` | Brightness-only 50% |
| Brightness 0% | `6555` | `1` | `2` | `268f00000000000000008f` | Brightness-only 0% |
| Brightness 25% | `7317` | `1` | `2` | `264d000000000000803e8f` | Brightness-only 25% |
| Brightness 50% | `7889` | `1` | `2` | `260c000000000000007d8f` | Brightness-only 50% |
| Brightness 75% | `8283` | `1` | `2` | `26ca00000000000080bb8f` | Stable unicast write near annotated frame `8330` |
| Brightness 100% | `8517` | `1` | `2` | `268900000000000000fa8f` | Brightness-only 100% |
| RGB `FF0000`, brightness 100% | `9632` | `1` | `2` | `263c803e0000000000fa84` | RGB + brightness family |
| RGB `00FF00`, brightness 100% | `10551` | `1` | `2` | `2600803e000000803e0084` | RGB + brightness family |
| RGB `0000FF`, brightness 100% | `11190` | `1` | `2` | `26f1803e0000a00f000084` | RGB + brightness family |
| RGB `00BBFF`, brightness 100% | `13103` | `1` | `2` | `26ee803e0000a0df2d0084` | RGB + brightness family |
| RGB `00BB00`, brightness 100% | `13726` | `1` | `2` | `263f803e000000d02d0084` | RGB + brightness family |
| RGB `FFFFFF`, brightness 100% | `14466` | `1` | `2` | `26a9803e0000a08f3efa84` | RGB + brightness family |
| RGB `000000`, brightness 100% | `15130` | `1` | `2` | `2642803e00000000000084` | RGB + brightness family |
| RGB `000000`, brightness 50% | `17042` | `1` | `2` | `26e3401f00000000000084` | RGB + brightness family |
| RGB `0000FF`, brightness 50% | `17686` | `1` | `2` | `2692401f0000a00f000084` | RGB + brightness family |
| RGB `00BBFF`, brightness 50% | `18539` | `1` | `2` | `268f401f0000a0df2d0084` | RGB + brightness family |
| RGB `00BB00`, brightness 50% | `19151` | `1` | `2` | `26e0401f000000d02d0084` | RGB + brightness family |
| RGB `00FF00`, brightness 50% | `20045` | `1` | `2` | `26a1401f000000803e0084` | RGB + brightness family |
| RGB `FF0000`, brightness 50% | `20583` | `1` | `2` | `26dd401f0000000000fa84` | RGB + brightness family |
| HSI hue 0, sat 100%, brightness 50% | `22902` | `1` | `2` | `2638000000051c19007d81` | HSI/HSIC family |
| HSI hue 120, sat 100%, brightness 50% | `23591` | `1` | `2` | `2647000000051c190f7d81` | HSI/HSIC family |
| HSI hue 60, sat 100%, brightness 50% | `24452` | `1` | `2` | `26bf000000051c99077d81` | HSI/HSIC family |
| HSI hue 240, sat 100%, brightness 50% | `26553` | `1` | `2` | `2656000000051c191e7d81` | HSI/HSIC family |
| HSI hue 300, sat 100%, brightness 50% | `27608` | `1` | `2` | `26dd000000051c99257d81` | HSI/HSIC family |
| HSI hue 360, sat 100%, brightness 50% | `28288` | `1` | `2` | `2665000000051c192d7d81` | Annotated as 380; app appears clamped to 360 |

Decoded patterns:

- RGB-with-brightness tails start with a brightness prefix: 50% -> `40 1f`, 100% -> `80 3e`. The remaining RGB channel bytes match the older RGB family.
- Generic RGB-with-brightness can be built by using linear brightness scaling for the prefix and the existing RGB gamma/channel mapping for the color bytes.
- Brightness-only endpoints are still treated as captured anchors because the byte before the brightness byte varies between `00` and `80` in ways that need more explanation before interpolating arbitrary percentages.
- HSI hue at saturation 100% and brightness 50% encodes hue as little-endian `25 + hue * 32`, with hue clamped at 360. Saturation values below 100% still need more samples before general interpolation.

## Annotated CCT Sweep And Remove Device

Capture: `logs/amaran-desktop-cct-changes.pcapng` (packet comments mark the relevant frames).

This capture sweeps kelvin, brightness, and green/magenta tint, and is the authoritative source for the CCT field decoding in `CCT_BRIGHTNESS_PACKETS.md`. Key results:

- Brightness byte = `floor(percent * 2.5)`, independent of kelvin and tint (confirmed at 25%/85% across 3200/5000/6500K). `0x02` is the "brightness untouched" sentinel.
- The green/magenta tint byte `TT` is a symmetric axis: `0x00` full magenta, `0x40` neutral, `0x80` full green, i.e. `TT = round(0x40 - tint * 0x40)`, with the CCT little-endian value nudging -/+1 LSB at the extremes. This corrected the previously mislabeled `amaran-desktop-9.pcapng` endpoints (the full sweep there is `TT 0x00/0x20/0x40/0x80`).

Remove device:

| User action | Frame | Source | Destination | Access payload | Notes |
| --- | ---: | ---: | ---: | --- | --- |
| Remove device | `15885` | `1` | `2` | `269d00000000000000009d` | Vendor `0x26`, all-zero params, terminator `0x9d` |

After this single command the fixture leaves the mesh and starts advertising Mesh Provisioning service `0x1827` again (617 advertising frames follow), i.e. it returns to the unprovisioned/factory state. The later "Remove device as well?" annotation sits on a link-layer frame with no corresponding second vendor command - one command is sufficient. This command is decoded and stored as `AMARAN_REMOVE_DEVICE_ACCESS` but intentionally not wired to a CLI send because it is destructive.
