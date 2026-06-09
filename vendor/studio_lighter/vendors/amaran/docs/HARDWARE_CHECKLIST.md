# Hardware Checklist

Use this checklist after the Telink mesh adapter can scan, provision, and send control packets.

## Setup

1. Factory-reset one supported Amaran light.
2. Turn on macOS Bluetooth.
3. Grant Bluetooth permission to the terminal or Python process if macOS prompts.
4. Keep Sidus Link closed while testing app-owned provisioning.

## Per-Light Flow

Run the flow for Pavo 60, Pavo 120, and Ace 25c.

1. `studio-lighter scan` shows the factory-reset light as unprovisioned.
2. `studio-lighter provision "<model>" --address <address>` provisions and persists the light.
3. `studio-lighter set <address> --brightness 0` turns output off or to minimum.
4. `studio-lighter set <address> --brightness 100` raises output to maximum.
5. `studio-lighter set <address> --cct 2700 --brightness 50` switches to warm white at mid brightness.
6. `studio-lighter set <address> --cct 6500 --brightness 100` switches to daylight at full brightness.
7. `studio-lighter set <address> --rgb ff6600 --brightness 50` changes RGB color on color-capable models.
8. Save a brightness-aware preset with `studio-lighter preset save interview-key <address> --cct 5200 --brightness 75`.
9. Apply the preset with `studio-lighter preset apply interview-key --proxy-address <address>`.
10. Save a brightness-aware scene with `studio-lighter scene save interview <address>=cct=5200,brightness=75`.
11. Apply the scene with `studio-lighter scene apply interview --proxy-address <address>`.

## Security

- Do not commit local state files containing real mesh keys.
- Do not commit `amaran.db`.
- Do not commit packet captures that include production keys.
