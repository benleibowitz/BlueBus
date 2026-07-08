---
name: flash-firmware
description: Use when building and flashing BlueBus firmware to a device over USB — wraps the venv setup, bootloader power-up window, flash, and post-flash verification. Trigger phrases: "flash the firmware", "write firmware to the device", "upload to the BlueBus".
---

# Flash BlueBus firmware

Build a firmware HEX and write it to a connected BlueBus over the FT231XS USB-UART.
This skill exists because the bootloader only listens in a **brief window right after
power-up** and the flash tool does **not** reset the device — getting the timing and the
venv right is the whole game.

## 0. Preconditions

- Device connected via USB (`ls /dev/ttyUSB*` should show a port on Linux).
- A built HEX, or build one first (step 1).

## 1. Build (if you need a fresh HEX)

```bash
make -C firmware/application
```

Produces an Intel HEX in the build output dir (`firmware/application/dist/.../production/*.hex`
or the MPLAB X `application` config output). Note the exact path for step 3.

> XC16 must be installed for this to work. If `make` fails with a missing compiler, the
> build host doesn't have the Microchip toolchain — build in MPLAB X instead.

## 2. Set up the Python tool venv (once)

System pip is refused here. Use `uv`:

```bash
uv venv .venv
uv pip install --python .venv/bin/python -r utility/requirements.txt
```

Always invoke the tool as `.venv/bin/python utility/console_firmware_tool.py ...`.

## 3. Flash — the timing-critical part

The bootloader link is **115200 baud, odd parity**. The tool retries the platform
request ~5× over ~6 s (`utility/console_firmware_tool.py:372-376`) but never resets the
device, so **you** must land it in the window:

1. Start the tool:
   ```bash
   .venv/bin/python utility/console_firmware_tool.py --firmware path/to/firmware.hex
   ```
2. **Immediately power-cycle the unit** so it boots into the bootloader window while the
   tool is retrying.

If it times out with "Is the device in bootloader mode?" → the window was missed.
Re-run and power-cycle again.

### Low-risk link test before committing to a flash

```bash
.venv/bin/python utility/console_firmware_tool.py --getfw
```

(Same power-cycle-during-retry dance.) Confirms the link before you push a full image.

## 4. Verify after flashing

```bash
.venv/bin/python utility/console_firmware_tool.py --getfw
.venv/bin/python utility/console_firmware_tool.py --getbuild
```

`--getfw` should report the version you just flashed; `--getbuild` the build date.

## Gotchas

- "Is the device in bootloader mode?" = window missed, not a hardware fault. Retry.
- Don't use system `pip`/`python3` for the tool — only the `.venv/`.
- `.venv/` is untracked and not in `.gitignore`.
- See `docs/RELEASING.md` for the full release flow (version bump + migration) and `CLAUDE.md`
  for the canonical flashing notes this skill is derived from.
