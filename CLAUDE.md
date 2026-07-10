# BlueBus — Claude orientation

BMW I-Bus ↔ Bluetooth adapter firmware. Target: **PIC24FJ1024GA606** (16-bit, 16 MHz),
toolchain **Microchip XC16**. Bluetooth via **BC127** (older) or **BM83** (newer).
I-Bus transceiver: Melexis TH3122. The unit emulates a **CD changer (CDC, 0x18)** and the
**telephone (TEL)** on the I-Bus.

## Start here (don't re-derive these)

- **`docs/RELEASING.md`** — version bump, build, and flashing procedure.
- **`docs/CHANGELOG.md`** — what each flashed `VERSION` string (e.g. `1.4.35-bl4`) actually
  contains. Add an entry here whenever `FIRMWARE_FORK_TAG` is bumped.
- **`docs/BUGS.md`** — living bug inventory (confidence-tagged, with `file:line` evidence). The
  triage order and the "frame-loss" reliability cluster (Tier A) live here.
- **`docs/IMPROVEMENTS.md`** — leverage-ranked backlog of larger initiatives (watchdog, host
  tests, CI, refactors). `docs/BUGS.md` cross-references it; keep them in sync.
- **`docs/DEVICE_ACCESS.md`** — device/console access notes.

## Build

Toolchain is installed: **XC16 v2.10** (`/opt/microchip/xc16/v2.10/bin`) + **MPLAB X v6.30**.
`make` alone fails — the `nbproject/Makefile-*.mk` are gitignored, so regenerate first:
```bash
/opt/microchip/mplabx/v6.30/mplab_platform/bin/prjMakefilesGenerator.sh firmware/application
PATH=/opt/microchip/xc16/v2.10/bin:$PATH make -C firmware/application CONF=application
```
Output hex: `firmware/application/dist/application/production/application.production.hex`.
- **DFP pin:** project needs `PIC24F-GA-GB_DFP` **v1.9.336** (`nbproject/configurations.xml`);
  installed under `~/.mchp_packs/`. If the generator says "Device pack missing", fetch that
  exact `.atpack` from packs.download.microchip.com and unzip into
  `~/.mchp_packs/Microchip/PIC24F-GA-GB_DFP/1.9.336/` (the `/opt` packs dir is root-owned).

## Flashing (gotchas that waste time if unknown)

- Use the project venv, **not** system pip: `uv pip install` here refuses a system install,
  so deps live in `.venv/` (created with `uv venv`). Run tools as
  `.venv/bin/python utility/console_firmware_tool.py ...`.
- Bootloader link is **115200 baud, odd parity**.
- The bootloader only listens in a **short window right after power-up**. The flash tool
  does not reset the device — it retries the platform request ~5× over ~6 s
  (`utility/console_firmware_tool.py:372-376`). So: start the tool, then **power-cycle the
  unit** to land in the window. "Is the device in bootloader mode?" = window missed, retry.
- `--getfw`/`--getbuild` speak the **bootloader** protocol (respond only in bootloader mode).
  Test the link to a **running app** with the CLI `VERSION` at 8N1 — not `--getfw`.
- **Headless flash leaves the unit in the bootloader** after the 100% write (the tool's final
  build-date + start-app steps don't complete). Boot the app with `... --start` (retry a couple
  times to catch the window). Consequence: **Build Date / `--getbuild` stays stale** — verify a
  flash took via the `VERSION` *string* (e.g. `1.4.33` → `1.4.34-bl1`), not the build date.
- Enter the bootloader without a terminal: send `BOOTLOADER\r` at 8N1, close, then run the
  flasher. The FT231X stays enumerated across the app reboot, so `/dev/ttyUSB0` persists.
- **The bootloader does ONE flash per fresh power-up.** Reusing an already-in-bootloader
  session handshakes (`Got Platform`) and erases, then **hangs forever after `Erasing
  Flash...`** — the retry/timeout only guards the *platform* request (`:372`); the wait for the
  erase-ack is an unguarded loop. Fix: `pkill -f console_firmware_tool`, then start the tool and
  **power-cycle** the unit for a clean window. (This is why "start tool, then power-cycle" is
  mandatory, not optional.)
- **Never open `/dev/ttyUSB0` while a flash runs.** A concurrent probe throws `multiple access
  on port` and crashes/corrupts the write mid-stream. Sequence *every* port access one at a
  time; for progress, read the flasher's **output file**, never the port.
- Tight window (`TIMEOUT=1`, 5 retries ≈ 6 s). For hands-on power-cycle timing, run a **copy**
  of the tool with `retries <= 5` bumped (e.g. 180) so the platform request keeps retrying.
- `--firmware … --start` flashes then boots in one shot. **Bump `FIRMWARE_FORK_TAG`**
  (`lib/config.h`, e.g. `-bl1`→`-bl2`) before each flash so on-device `VERSION` distinguishes
  the build — the only reliable check (build date stays stale).

## Reading the console (bench diagnostics, no car needed)

- The running app exposes an interactive CLI at **115200 8N1**. Safe **read-only** probes:
  `VERSION`, `GET UI` (active UI mode), `GET ERR` (traps + last reset reason), `GET IBUS`.
  Great for orientation before touching code. `SET *` persists to EEPROM — don't use blind.
- **Port perms:** `/dev/ttyUSB0` is `root:dialout`. If not in `dialout` (and sudo needs an
  interactive password), have the user run `sudo chmod a+rw /dev/ttyUSB0` (resets on replug).
- Drive the CLI non-interactively with `.venv/bin/python` (pyserial 3.5 present).
  `picocom`/`minicom` are **not** installed here — only `screen`.
- **Firmware can lag the tree:** check on-device `VERSION` before trusting `file:line`
  (a bench unit was 1.4.33 vs. tree 1.4.34). Flash to match before diagnosing/fix-testing.
- **In-car capture:** `.venv/bin/python utility/car_capture.py` (115200 8N1) logs to
  `~/bluebus-capture-*.log`, hides the DEBUG flood on-screen, exit **Ctrl-]**. Label events by
  typing `mark <text>` — unknown text echoes timestamped into the log (device replies "Command
  not found", expected). The logs contain binary; use **`grep -a`** to search them.

## Architecture orientation (for next/prev-type questions)

Track next/prev routing is **UI-mode dependent**, which explains several reported bugs:
- **BMBT / MID-BMBT:** both wheel and radio next/prev go through `RAD→CDC CHANGE_TRACK`
  (handled in `ui/bmbt.c`). Common path → they fail together.
- **CD53:** the wheel arrives separately as an `MFL→TEL` event (`ui/cd53.c:606-627`); the
  radio still goes via CDC → they can fail independently.
- Media transport (play/pause, next/prev) now keys on **audio** ownership
  (`cdChangerFunction != IBUS_CDC_FUNC_NOT_PLAYING` = radio has the CDC selected), **not**
  display ownership — see `docs/BUGS.md` B3 (fixed 2026-07-08; the old `videoSource == INTERNAL`
  gate killed media whenever CarPlay owned the screen).
- The I-Bus TX/RX path silently drops frames under load (24-slot TX ring + 3-retry abandon
  + UART OERR) — `docs/BUGS.md` Tier A; this is the leading suspect for intermittent CDC dropouts.
- Comfort-unlock has **two ignition paths** (`handler/handler_ibus.c`): **POS_0** fires on
  ignition→OFF, `doorsLocked==1`-guarded (safe); **POS_1** fires on KL15→KLR (key to pos 1) and
  on E38 is an **unguarded** central-lock TOGGLE → locks an already-unlocked car (`docs/BUGS.md`
  B6). Config: `SET COMFORT UNLOCK POS0|POS1|OFF` (persists to EEPROM).
- **GM variant matters and is not year-derivable** — don't assume (a 2001 740i turned out GM1,
  not GM5). GM1/GM4 have **no discrete unlock job** (central-lock TOGGLE only, DIA job `0x0B`);
  GM5 has explicit unlock (`0x42`/`0x43`, central-lock job `0x14`). Read it off the bus: the
  toggle/lock frame's job byte, or a `GM: ZKE3_GM1`/`_GM5` log line. `IBusCommandGMDoorUnlockHigh`
  sends the GM5 job unconditionally on E38 — unsafe on a GM1 module.

## Conventions

- Match existing C idioms; this is an established codebase.
- Commits: `[TAG] firmware: Summary` + bullet details, where TAG ∈ `FIX`, `IMP`, etc.
- Debugging: prefer root-cause + a debug-UART (`SET LOG IBUS ON`) capture over blind fixes;
  the firmware already logs the smoking guns (`TX Buffer Overflow`, `ERR_RTX`, `ERR_COL`,
  `ERR_TMO`, UART `OERR`).
- `.venv/` is untracked and not in `.gitignore`.
- The rtk/token-optimizer Bash hook mangles compound commands (multi-line `\`, `python -c`
  heredocs, `find -exec`). Put non-trivial logic in a scratchpad `.sh` and run `bash script.sh`.
