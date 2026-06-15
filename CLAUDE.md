# BlueBus — Claude orientation

BMW I-Bus ↔ Bluetooth adapter firmware. Target: **PIC24FJ1024GA606** (16-bit, 16 MHz),
toolchain **Microchip XC16**. Bluetooth via **BC127** (older) or **BM83** (newer).
I-Bus transceiver: Melexis TH3122. The unit emulates a **CD changer (CDC, 0x18)** and the
**telephone (TEL)** on the I-Bus.

## Start here (don't re-derive these)

- **`RELEASING.md`** — version bump, build, and flashing procedure.
- **`BUGS.md`** — living bug inventory (confidence-tagged, with `file:line` evidence). The
  triage order and the "frame-loss" reliability cluster (Tier A) live here.
- **`IMPROVEMENTS.md`** — leverage-ranked backlog of larger initiatives (watchdog, host
  tests, CI, refactors). BUGS.md cross-references it; keep them in sync.
- **`DEVICE_ACCESS.md`** — device/console access notes.

## Build

```bash
make -C firmware/application      # or build the `application` config in MPLAB X
```
Produces an Intel HEX in the build output dir.

## Flashing (gotchas that waste time if unknown)

- Use the project venv, **not** system pip: `uv pip install` here refuses a system install,
  so deps live in `.venv/` (created with `uv venv`). Run tools as
  `.venv/bin/python utility/console_firmware_tool.py ...`.
- Bootloader link is **115200 baud, odd parity**.
- The bootloader only listens in a **short window right after power-up**. The flash tool
  does not reset the device — it retries the platform request ~5× over ~6 s
  (`utility/console_firmware_tool.py:372-376`). So: start the tool, then **power-cycle the
  unit** to land in the window. "Is the device in bootloader mode?" = window missed, retry.
- Low-risk link test before flashing: `... console_firmware_tool.py --getfw`.
- Verify after: `--getfw`, `--getbuild`.

## Architecture orientation (for next/prev-type questions)

Track next/prev routing is **UI-mode dependent**, which explains several reported bugs:
- **BMBT / MID-BMBT:** both wheel and radio next/prev go through `RAD→CDC CHANGE_TRACK`
  (handled in `ui/bmbt.c`). Common path → they fail together.
- **CD53:** the wheel arrives separately as an `MFL→TEL` event (`ui/cd53.c:606-627`); the
  radio still goes via CDC → they can fail independently.
- Track-change is gated on the unit being in active-playback mode (`CD53_MODE_ACTIVE` /
  BMBT `videoSource == INTERNAL`) — see BUGS.md B3 (cold-start first-press loss).
- The I-Bus TX/RX path silently drops frames under load (24-slot TX ring + 3-retry abandon
  + UART OERR) — BUGS.md Tier A; this is the leading suspect for intermittent CDC dropouts.

## Conventions

- Match existing C idioms; this is an established codebase.
- Commits: `[TAG] firmware: Summary` + bullet details, where TAG ∈ `FIX`, `IMP`, etc.
- Debugging: prefer root-cause + a debug-UART (`SET LOG IBUS ON`) capture over blind fixes;
  the firmware already logs the smoking guns (`TX Buffer Overflow`, `ERR_RTX`, `ERR_COL`,
  `ERR_TMO`, UART `OERR`).
- `.venv/` is untracked and not in `.gitignore`.
