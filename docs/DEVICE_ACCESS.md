# Connecting to a BlueBus: Logs & Firmware Updates

Practical guide for connecting a BlueBus to a computer, viewing its debug logs, and
flashing new firmware. For the release/versioning process see `RELEASING.md`; for the
improvement backlog see `IMPROVEMENTS.md`.

## Three things to know first

- **One USB cable.** The BlueBus has an onboard FT231XS USB-to-UART. Plugged in, it
  enumerates as `/dev/ttyUSB0` on Linux (`/dev/tty.usbserial*` on macOS, `COMx` on Windows).
- **Only one program can own the port at a time.** You cannot run a serial monitor and the
  firmware tool at once — quit the terminal before flashing, and vice versa.
- **The port runs at two different settings depending on mode:**
  - Running application's debug console: **115200 baud, 8N1 (no parity)**
    (`firmware/application/main.c:104-105`).
  - Bootloader (for flashing): **115200 baud, odd parity**
    (`utility/console_firmware_tool.py:224`).

  The tools handle this for you — it's just why you use a plain terminal for logs and the
  Python tool for flashing.

---

## 0. One-time setup (Linux)

```bash
# Allow serial access without sudo (log out/in once after this)
sudo usermod -aG dialout $USER

# Install the flashing tool's dependencies
pip install -r utility/requirements.txt    # pyserial, intelhex, tk_tools

# Confirm the device is detected when plugged in
ls /dev/ttyUSB*                            # expect /dev/ttyUSB0
```

If `ls` shows nothing, the board isn't enumerating — fix the USB connection before anything
else.

---

## 1. View logs (device running normally)

Open a plain serial terminal at **115200 8N1**:

```bash
screen /dev/ttyUSB0 115200
# (picocom/minicom are NOT installed on this box — only `screen`)
# non-interactive alternative: drive the CLI with .venv/bin/python + pyserial
```

You get a `#` prompt — an interactive CLI, not just a log stream.

**Logs are OFF by default.** Enable the source(s) you need (persisted to EEPROM, survives
reboot):

```
SET LOG IBUS ON      # I-Bus traffic — use this for the menu-select bug
SET LOG BT ON        # Bluetooth
SET LOG SYS ON       # system
SET LOG UI ON        # UI
```

Turn off with e.g. `SET LOG IBUS OFF`. Sources and syntax are defined in
`firmware/application/ui/cli.c:828-851`. Each log line is timestamped in milliseconds
(`firmware/application/lib/log.c`, via `TimerGetMillis()`).

**Save a log to a file** (best for sharing a trace):

```bash
picocom -b 115200 /dev/ttyUSB0 | tee menu-bug.log
```

**Quit the terminal** (required before flashing — it holds the port):
- `screen`:  `Ctrl-A` then `K` then `y`
- `picocom`: `Ctrl-A` then `Ctrl-X`

---

## 2. Update the firmware

### a. Build the .hex (only if you changed code)

```bash
make -C firmware/application
```

MPLAB project name is `BlueBusApplication`, configuration `application`, so the output
lands in:

```
firmware/application/dist/application/production/
```

Confirm the exact filename (the `make` run also prints it):

```bash
find firmware/application/dist -name "*.hex"
# typically: dist/application/production/BlueBusApplication.production.hex
```

### b. Put the device into bootloader mode

The bootloader only listens for a brief window after reset, so **start the reset, then the
tool catches it.** Two ways to trigger the reset:

- **From the CLI (easiest):** at the `#` prompt type `BOOTLOADER` (reboots straight into the
  bootloader — `firmware/application/ui/cli.c:484-491`), then immediately quit the terminal
  (`Ctrl-A K`) to free the port, then run the flash command below.
- **Power-cycle:** start the flash command first, then power-cycle the BlueBus so the tool
  catches the bootloader window.

### c. Flash

```bash
python3 utility/console_firmware_tool.py \
    --firmware firmware/application/dist/application/production/BlueBusApplication.production.hex
```

- Port auto-detects; add `--port /dev/ttyUSB0` to force it.
- Expected output: `Got Platform: ...` → `Erasing Flash...` → progress bar → app starts.
- If it stalls and prints **"Is the device in bootloader mode?"**, the bootloader window
  closed before the tool connected — re-trigger the reset (step b) and retry.

### d. Other tool commands (also need bootloader mode)

```bash
python3 utility/console_firmware_tool.py --getfw      # current firmware version
python3 utility/console_firmware_tool.py --getbuild   # build date
python3 utility/console_firmware_tool.py --start      # boot the app without flashing
```

A GUI alternative exists: `python3 utility/gui_firmware_tool.py`.

---

## Typical end-to-end loop (e.g. debugging the menu-select bug)

1. `screen /dev/ttyUSB0 115200` → `SET LOG IBUS ON` → reproduce (click Dashboard
   repeatedly), watch for `Inject Index Press [N]` around a failed click → `Ctrl-A K` to
   quit.
2. Edit code → `make -C firmware/application`.
3. At the `#` prompt type `BOOTLOADER`, quit the terminal, run the flash command.
4. Reconnect with `screen` to confirm the fix.

---

## Notes / unknowns to verify on the hardware

- Whether the board exposes the FT231XS as a direct USB port or via a pigtail/adapter is a
  hardware detail not in the firmware source — confirm physically.
- The exact `.hex` filename under `dist/application/production/` is the conventional MPLAB
  name; verify with the `find` command above after the first build, since no hex was present
  in the tree when this was written.
- Flashing currently has no read-back verification step (see `IMPROVEMENTS.md` #6). A bad
  flash can brick the head unit — don't interrupt an in-progress flash.
