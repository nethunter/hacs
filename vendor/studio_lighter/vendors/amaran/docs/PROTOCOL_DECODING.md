# Protocol Decoding Backlog

This document tracks Amaran Desktop control modes that are not yet fully encoded for the local mesh path.

## Confirmed payload families

| Mode | Opcode | Status | Notes |
| --- | --- | --- | --- |
| RGB | `0x26` | Implemented | Captured anchors in `amaran_replay.py` |
| CCT | `0x26` | Implemented | Little-endian kelvin field plus tint byte |
| CCT green/magenta tint | `0x26` | Implemented | Symmetric `TT` axis `0x00` magenta / `0x40` neutral / `0x80` green (`TT = round(0x40 - tint * 0x40)`, CCT LSB -/+1 at extremes). Confirmed in `cct-changes` + `amaran-desktop-9`. See `CCT_BRIGHTNESS_PACKETS.md` |
| CCT + brightness | `0x26` | Implemented | `brightness_byte = floor(percent * 2.5)`, independent of kelvin/tint; confirmed at 25%/85% across 3200/5000/6500K in `cct-changes` |
| Remove device | `0x26` | Decoded | `269d00000000000000009d` to the fixture unprovisions it; device then re-advertises Mesh Provisioning `0x1827`. Not wired to a CLI command (destructive) |
| Power on | `0x26` | Implemented | Access payload `260e00000000000000000e` |
| Power off | `0x26` | Implemented | Access payload `260a00000000000000000a` |
| Unicast power on | `0x26` | Implemented | Access payload `268d00000000000000018c` from `amaran-desktop-color-changes` |
| Unicast power off | `0x26` | Implemented | Access payload `268c00000000000000008c` from `amaran-desktop-color-changes` |
| Brightness only | `0x26` | Partial | Exact anchors for 0%, 11%, 25%, 50%, 75%, 85%, 89%, 100%; arbitrary interpolation still guarded |
| RGB + brightness | `0x26` | Implemented | Brightness prefix plus RGB channel bytes confirmed at 50% and 100% |
| HSIC | `0x26` | Partial | Saturation 100%, brightness 50% hue sweep implemented; saturation 50 remains anchor-only |

## Open decoding targets

Capture short, isolated Amaran Desktop traces for each row below. Decode controller-originated packets with `src=1` separately from fixture status packets with `src=2`.

| Target | Capture scenario | Decision to make |
| --- | --- | --- |
| Brightness-only interpolation | Capture stable 10% increments without slider drag noise | Explain why byte 7 alternates between `00` and `80` |
| Brightness + RGB | Live-test generic RGB-with-brightness colors | Confirm generated non-anchor colors on hardware |
| ~~Brightness + CCT~~ | Done - `logs/amaran-desktop-cct-changes.pcapng` | Resolved: brightness byte `floor(percent * 2.5)`, independent of kelvin/tint |
| ~~CCT tint mapping fix~~ | Done - `logs/amaran-desktop-cct-changes.pcapng` + `amaran-desktop-9.pcapng` | Resolved: `build_cct_access` now uses symmetric `TT = round(0x40 - tint * 0x40)` plus -/+1 CCT LSB at the extremes |
| HSIC hue | Live-test generated saturation 100 hue values | Confirm generated non-anchor hue values on hardware |
| HSIC saturation | Adjust saturation at fixed hue/CCT/tint | Generalize saturation bytes beyond 50/100 |
| HSIC CCT | Adjust CCT inside HSIC mode | Compare payload tails against plain CCT mode |
| HSIC green/magenta | Adjust +/- G inside HSIC mode | Compare against CCT tint bytes |
| Mode switch RGB -> HSIC | Switch modes without changing the visible look | Detect mode flag or payload prefix change |

## Acceptance criteria

1. At least one exact captured access payload per target row added as a named test fixture.
2. Live confirmation over Mesh Proxy GATT with a fresh sequence number.
3. CLI apply path wired only after fixture and live confirmation both pass.
4. Presets/scenes may store decoded fields before send support lands, but apply must raise a specific protocol-not-implemented error rather than silently ignoring values.

## Suggested capture filenames

- `logs/amaran-desktop-brightness.pcapng`
- `logs/amaran-desktop-hsic-hue.pcapng`
- `logs/amaran-desktop-hsic-sat.pcapng`
- `logs/amaran-desktop-hsic-cct.pcapng`
- `logs/amaran-desktop-hsic-tint.pcapng`
- `logs/amaran-desktop-mode-switch.pcapng`

Do not commit captures containing real mesh keys or local credentials.
