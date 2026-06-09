# CCT-with-Brightness Packets

Decoded Amaran Desktop control packets that set **correlated color temperature (CCT) together with brightness** in a single mesh write.

These are controller-originated (`src=1`) Bluetooth Mesh access messages using vendor opcode `0x26`. They were extracted from the captures in `logs/` by decrypting the network layer with the Amaran Desktop `mesh` table keys (`net_key` / `app_key` from `amaran.db`). Keys, raw dumps, and `amaran.db` are intentionally not committed.

## How these were found

The CCT family was first decoded from `logs/amaran-desktop-color-changes.pcapng`, then corrected with the annotated `logs/amaran-desktop-cct-changes.pcapng` sweep. Plain-CCT captures (`logs/amaran-desktop-cct.pcapng`, `logs/amaran-desktop-9.pcapng`) carry the same family with brightness byte `0x02`.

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
  `cct_value = 0x9F41 + round((kelvin - 5000) / 10) * 0x10`, i.e. neutral CCT advances by 0x10 per 10K and keeps the low nibble at `0x1`. Captured neutral anchors follow this grid (`3200 -> 0x9401`, `5000 -> 0x9f41`, `5600 -> 0xa301`, `6500 -> 0xa8a1`). Do not emit 5K half-step low nibble `0x9`; live testing shows some fixtures render that as green.
- **Tint / green-magenta byte** is symmetric around neutral: `TT = round(0x40 - tint * 0x40)`, with `tint=1.0` full magenta -> `0x00`, `tint=0.0` neutral -> `0x40`, and `tint=-1.0` full green -> `0x80`. At the full tint endpoints, the CCT value nudges by one LSB: `cct_value -= round(tint)`.
- **Brightness byte** maps linearly: `brightness_byte = floor(percent * 2.5)`, i.e. `percent = round(brightness_byte / 2.5)`. This is independent of kelvin and tint. Plain CCT writes (no brightness change) hold this byte at `0x02`.
- **Checksum** byte is `sum(of the 9 bytes after it) mod 256`.

## Captured packets

Capture: `logs/amaran-desktop-cct-changes.pcapng` plus earlier `logs/amaran-desktop-color-changes.pcapng`. Source `1` (controller) to destination `2` (Ace 25c fixture). Checksums verified.

| Frame | Setting | Access payload | Kelvin | Tint (`TT`) | Brightness |
| ---: | --- | --- | ---: | --- | ---: |
| annotated | 5000K, G/M 0 | `26e00000000040419f3e82` | ~5000K (`0x9f41`) | `0x40` neutral | `0x3e` (~25%) |
| annotated | 6500K, G/M 0 | `26490000000040a1a83e82` | ~6500K (`0xa8a1`) | `0x40` neutral | `0x3e` (~25%) |
| annotated | 5000K, G/M 0 | `26760000000040419fd482` | ~5000K (`0x9f41`) | `0x40` neutral | `0xd4` (~85%) |
| annotated | 3200K, G/M 0 | `262b00000000400194d482` | ~3200K (`0x9401`) | `0x40` neutral | `0xd4` (~85%) |
| annotated | 3200K, magenta +1.0 | `26ea00000000000094d482` | ~3200K (`0x9400`) | `0x00` magenta | `0xd4` (~85%) |
| annotated | 3200K, green -1.0 | `266c00000000800294d482` | ~3200K (`0x9402`) | `0x80` green | `0xd4` (~85%) |
| `15970` | 6500K, G/M 0 | `26f30000000040a1a8e882` | ~6500K (`0xa8a1`) | `0x40` neutral | `0xe8` (~93%) |
| `30684` | 5000K, G/M 0 | `26800000000040419fde82` | ~5000K (`0x9f41`) | `0x40` neutral | `0xde` (~89%) |

### Per-byte breakdown

```text
5000K, G/M 0, ~25%       26 e0 00 00 00 00 40 41 9f 3e 82
3200K, G/M 0, ~85%       26 2b 00 00 00 00 40 01 94 d4 82
3200K, magenta +1, ~85%  26 ea 00 00 00 00 00 00 94 d4 82
3200K, green -1, ~85%    26 6c 00 00 00 00 80 02 94 d4 82
6500K, G/M 0, ~93%       26 f3 00 00 00 00 40 a1 a8 e8 82
                         │  │  └── zeros ─┘ TT LO HI BR 82
                         op chk
```

## Repository cross-reference

These payloads are encoded as fixtures in `studio_lighter/amaran_replay.py`:

- `AMARAN_CCT_5000K_BRIGHTNESS_25_ACCESS` = `26e00000000040419f3e82`
- `AMARAN_CCT_6500K_BRIGHTNESS_25_ACCESS` = `26490000000040a1a83e82`
- `AMARAN_CCT_5000K_BRIGHTNESS_85_ACCESS` = `26760000000040419fd482`
- `AMARAN_CCT_3200K_BRIGHTNESS_85_ACCESS` = `262b00000000400194d482`
- `AMARAN_CCT_3200K_MAGENTA_1_BRIGHTNESS_85_ACCESS` = `26ea00000000000094d482`
- `AMARAN_CCT_3200K_GREEN_1_BRIGHTNESS_85_ACCESS` = `266c00000000800294d482`
- `AMARAN_CCT_6500K_BRIGHTNESS_93_ACCESS` = `26f30000000040a1a8e882`
- `AMARAN_CCT_5000K_BRIGHTNESS_89_ACCESS` = `26800000000040419fde82`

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

The `awk` filter keeps CCT-family payloads (terminator byte `82`) whose brightness byte is not the `02` "no brightness" sentinel.
