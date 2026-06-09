# CCT-with-Brightness Packets

Decoded Amaran Desktop control packets that set **correlated color temperature (CCT) together with brightness** in a single mesh write.

These are controller-originated (`src=1`) Bluetooth Mesh access messages using vendor opcode `0x26`. They were extracted from the captures in `logs/` by decrypting the network layer with the Amaran Desktop `mesh` table keys (`net_key` / `app_key` from `amaran.db`). Keys, raw dumps, and `amaran.db` are intentionally not committed.

## How these were found

All `logs/*.pcapng` captures were decoded with TShark and the live mesh keys, then filtered to opcode `0x26` payloads belonging to the CCT family (payloads ending in `0x82`) whose brightness byte is a real value rather than the `0x02` "no brightness" sentinel used by plain CCT writes.

Only `logs/amaran-desktop-color-changes.pcapng` contains CCT-with-brightness packets. The plain-CCT captures (`logs/amaran-desktop-cct.pcapng`, `logs/amaran-desktop-9.pcapng`) carry the same family but with brightness byte `0x02`.

## Payload layout

CCT-family opcode `0x26` access payload (11 bytes total):

```text
26 CK 00 00 00 00 TT LO HI BR 82
│  │  └────┬────┘ │  └─┬─┘ │  └─ family terminator (0x82 = CCT)
│  │       │      │    │    └──── brightness byte
│  │       │      │    └───────── CCT value, little-endian (LO, HI)
│  │       │      └────────────── tint / green-magenta byte
│  │       └───────────────────── four zero bytes
│  └──────────────────────────── checksum: sum(next 9 bytes) mod 256
└─────────────────────────────── vendor opcode 0x26
```

Confirmed field decoding:

- **CCT value** is little-endian in bytes `LO HI`:
  `cct_value = round(0x9F41 + (kelvin - 5000) * 8 / 5)`, i.e. `kelvin = 5000 + (cct_value - 0x9F41) * 5 / 8`.
- **Brightness byte** maps linearly: `brightness_byte = floor(percent * 2.5)`, i.e. `percent = round(brightness_byte / 2.5)`. This is the same brightness mapping used by the brightness-only and RGB+brightness families. Plain CCT writes (no brightness change) hold this byte at `0x02`.
- **Checksum** byte is `sum(of the 9 bytes after it) mod 256`.

Tint behavior in the brightness-present samples is recorded as **exact anchors only**. Unlike the plain-CCT family (where green/magenta scales the `TT` byte), these brightness-present anchors encode magenta by decrementing the CCT low byte and green by raising `TT` to `0xe0`. This is not yet generalized; see `docs/PROTOCOL_DECODING.md`.

## Captured packets

Capture: `logs/amaran-desktop-color-changes.pcapng`. Source `1` (controller) to destination `2` (Ace 25c fixture). Checksums verified.

| Frame | Setting | Access payload | Kelvin | Tint (`TT`) | Brightness |
| ---: | --- | --- | ---: | --- | ---: |
| `15970` | 6500K, G/M 0 | `26f30000000040a1a8e882` | ~6500K (`0xa8a1`) | `0x40` neutral | `0xe8` (~93%) |
| `30684` | 5000K, G/M 0 | `26800000000040419fde82` | ~5000K (`0x9f41`) | `0x40` neutral | `0xde` (~89%) |
| `31586` | 5000K, magenta +0.8 | `267f0000000040409fde82` | ~5000K (`0x9f40`) | `0x40` (anchor) | `0xde` (~89%) |
| `32377` | 5000K, green -0.5 | `262000000000e0419fde82` | ~5000K (`0x9f41`) | `0xe0` (anchor) | `0xde` (~89%) |

### Per-byte breakdown

```text
6500K, G/M 0, ~93%      26 f3 00 00 00 00 40 a1 a8 e8 82
5000K, G/M 0, ~89%      26 80 00 00 00 00 40 41 9f de 82
5000K, magenta+0.8,~89% 26 7f 00 00 00 00 40 40 9f de 82
5000K, green-0.5,  ~89% 26 20 00 00 00 00 e0 41 9f de 82
                        │  │  └── zeros ─┘ TT LO HI BR 82
                        op chk
```

## Repository cross-reference

These payloads are already encoded as fixtures in `src/studio_lighter/amaran_replay.py`:

- `AMARAN_CCT_6500K_BRIGHTNESS_93_ACCESS` = `26f30000000040a1a8e882`
- `AMARAN_CCT_5000K_BRIGHTNESS_89_ACCESS` = `26800000000040419fde82`
- `AMARAN_CCT_5000K_MAGENTA_0_8_BRIGHTNESS_89_ACCESS` = `267f0000000040409fde82`
- `AMARAN_CCT_5000K_GREEN_0_5_BRIGHTNESS_89_ACCESS` = `262000000000e0419fde82`

They are keyed in `AMARAN_CAPTURED_CCT_BRIGHTNESS_ACCESS` by `(kelvin, tint, brightness)` and produced by `build_cct_access(kelvin, tint, brightness=...)`.

## Reproduce

```shell
NET=$(sqlite3 ~/Library/Application\ Support/amaran\ Desktop/30484_secure_id/amaran.db "select net_key from mesh limit 1")
APP=$(sqlite3 ~/Library/Application\ Support/amaran\ Desktop/30484_secure_id/amaran.db "select app_key from mesh limit 1")
tshark -r logs/amaran-desktop-color-changes.pcapng \
  -o "uat:btmesh_nw_keys:\"0x$NET\",\"0x$APP\",\"0x00000000\"" \
  -Y "btmesh.access.decrypted && btmesh.src == 1" \
  -T fields -e btmesh.access.decrypted \
  | sort -u \
  | awk 'length($0)==22 && substr($0,21,2)=="82" && substr($0,19,2)!="02"'
```

The `awk` filter keeps CCT-family payloads (terminator byte `82`) whose brightness byte is not the `02` "no brightness" sentinel. It prints exactly the four packets documented above.
