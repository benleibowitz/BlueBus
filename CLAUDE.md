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
- **`docs/NEXT_B7_H1.md`** — cold-start handoff for the top open bug (AVRCP half-connection).
- **`docs/archive/NEXT_B8_B10_B12.md`** — handoff for the BT reconnect / device-identity bugs.
- **`docs/NEXT_CALLING_MIC.md`** — correct calling settings for this car (TCU + Handsfree On,
  TEL adapter fitted) and the open faint-mic issue.
- **`docs/CAR_CAPTURE_BT.md`** — step-by-step BT-dropout capture + decision table.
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
- **Headless flash: the build-date write fails, but `--start` does boot the app.** Observed
  2026-08-27 flashing `-bl6`: `Could not write build date`, then `App Started`, app up
  unattended. (An earlier session saw the unit stranded in the bootloader — treat that as the
  fallback, not the rule; if it happens, re-run `--start`.) Either way **Build Date /
  `--getbuild` stays stale** — verify a flash took via the `VERSION` *string*, never the date.
  From the 1.4.43 sync on (upstream `5ca5c94`) the tool skips the build-date write unless
  `--writebuild` is given, so `--firmware … --start` goes straight to `App Started`. The
  untracked `utility/console_firmware_tool_longretry.py` is still a copy of the *old* tool.
- **`BOOTLOADER` latches — this is the easy path, no power-cycle needed.** The CLI command
  writes EEPROM `0x07 = 0x01` and resets (`ui/cli.c:575-582`); the bootloader reads that flag
  and **waits indefinitely**, so there is no 6-second window to hit. Sequence that works
  headless: send `BOOTLOADER\r` at 8N1 → close the port → `--firmware <hex> --start`. The
  FT231X stays enumerated across the reboot, so `/dev/ttyUSB0` persists. The power-cycle
  dance above is only needed when the app is **already dead or unreachable** — if the CLI
  answers `VERSION`, use `BOOTLOADER` instead.
  **The latch self-clears — no need to check it.** `main.c:150` calls
  `ConfigSetBootloaderMode(0x00)` unconditionally just before the event loop ("valid boot"),
  so any app that reaches the CLI has already cleared `0x07`. If the app answers after a
  flash, the next power-up will boot normally. You cannot read `0x07` back anyway:
  `GET BYTE` enforces `>= CONFIG_SETTING_START_ADDRESS` (`0x0F`, `ui/cli.c:630`), and the
  flag sits below that.
- EEPROM survives a flash — serial, UI mode, and all `SET` settings persist across `-blN`
  bumps. `strings` can't find the version in the ELF (PIC24 packs program-space strings);
  confirm a flash took via on-device `VERSION`, or by build-chain mtimes.
- **`GET ERR` counters survive a flash too** — they're EEPROM info bytes, not RAM. A reading
  taken after a flash is an accumulated total, not a fresh one (measured 2026-09-07:
  `BM83 Music Cmd w/o AVRCP` 36 → 50 across four flashes; `IBus TX Overflows` held at 2).
  Only `RESET BT` / `RESET IBUS` clear them. Traps and the reset reason likewise persist.
- **The bootloader does ONE flash per fresh power-up.** Reusing an already-in-bootloader
  session handshakes (`Got Platform`) and erases, then **hangs forever after `Erasing
  Flash...`** — the retry/timeout only guards the *platform* request (`:372`); the wait for the
  erase-ack is an unguarded loop. Fix: `pkill -f console_firmware_tool`, then get a **fresh**
  bootloader entry (`BOOTLOADER` from the app, or a power-cycle) before retrying — never point
  the tool at a session that already handshook.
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
- **Liveness test:** `CLIProcess` echoes every received byte unconditionally
  (`ui/cli.c:503-507`) — no DTR or `terminalReady` gate. So **no echo = the app isn't
  running**. A present-but-silent `/dev/ttyUSB0` usually means the PIC has no 12V: the
  FT231X is USB-bus-powered and enumerates on its own.
- When scripting the CLI, **send a bare `\r` first** and flush; a leftover partial line makes
  the next command return "Command not found".
- More read-only probes: `GET PWROFF`, `BT LIST` (PDL), `BT STATUS` (live BM83 link state —
  needs `SET LOG BT ON` to see the reply). Writes: `REBOOT` (PIC reset, `UtilsReset()`),
  `RESET BT` / `RESET IBUS` (zero the `GET ERR` breadcrumbs — **capture `GET ERR` first**).
- **`GET BYTE <hex-addr>` reads any EEPROM setting byte, `SET BYTE <addr> <val>` writes one**
  (`ui/cli.c:628`, `:814`) — both **absent from the `HELP` text**, so they're easy to miss.
  Address range is `CONFIG_SETTING_START_ADDRESS..END_ADDRESS` (`0x0F..0x70`); from 1.4.43
  (upstream `20386e3`) `GET BYTE` reaches `0xB0`, so the `GET ERR` breadcrumbs at `0xA0`+ are
  readable raw. `0xC0`+ (BM83 name) is still out of reach. The map is in `lib/config.h`
  (e.g. `0x64` = `LAST_CONNECTED_DEVICE`). This is the only way to inspect or repair a
  corrupted setting without reflashing — and EEPROM survives a flash, so a bad byte persists.
- `SET LOG <BT|IBUS|SYS|UI> ON` persists to EEPROM, so arm it before a drive and it survives
  power cycles. `GET I2S` **always** fails on HW rev 2 (`WM88XXInit()` is gated to
  `BOARD_VERSION_ONE`, `main.c:128-130`; no WM8804 fitted) — `DeviceID: 0000` is expected.
  ⚠️ **`GET I2S` says nothing about whether S/PDIF output works.** The WM8804 is a *rev-1*
  part; rev 2 carries a **DIT4096** S/PDIF transmitter (`U9`) that `main.c:135-137` enables at
  boot under `BOARD_VERSION_TWO`. Do not read "no WM8804" as "no digital audio on rev 2" —
  that misreading cost a whole session (2026-09-05).
- **Firmware can lag the tree:** check on-device `VERSION` before trusting `file:line`
  (a bench unit was 1.4.33 vs. tree 1.4.34). Flash to match before diagnosing/fix-testing.
- **Is a reconnect BlueBus's or the phone's?** — the core B8-class question. With
  `SET LOG BT ON`, a BlueBus link-back is a TX of `AA 00 0A 17 05 FF <profiles> <MAC LE>`
  (cmd `0x17` = `BM83_CMD_PROFILES_LINK_BACK`), cadence ~10.4 s (`HANDLER_INT_DEVICE_SCAN` is
  5000 ms; every other tick is eaten by the `CONNECTING` early-return, `handler_bt.c:447`).
  **Always test reconnect logic with the phone's Bluetooth OFF** — iOS auto-reconnects on its
  own and will otherwise take the credit for the firmware's work.
- For in-car tests, run a **scripted background capture** on the port and have the user press
  buttons, then read the log yourself — far better than asking them to judge on-screen
  behaviour. Still one process on `/dev/ttyUSB0` at a time.
- **In-car capture:** `.venv/bin/python utility/car_capture.py` (115200 8N1) logs to
  `~/bluebus-capture-*.log`, hides the DEBUG flood on-screen, exit **Ctrl-]**. Label events by
  typing `mark <text>` — unknown text echoes timestamped into the log (device replies "Command
  not found", expected). The logs contain binary; use **`grep -a`** to search them.
- **`sim/` builds the real firmware on the host — use it before burning a flash cycle.**
  `make -C sim test` compiles the whole `lib/`, `handler/` and `ui/` tree with gcc against a
  fake `<xc.h>`, stubbing only timer/uart/eeprom/i2c, and runs five tests. It catches far more
  than XC16 does (`-Wall -Wextra`), and `SimBootBMBT`/`SimTick`/`SimBusInject` plus a screen
  decoder can drive the UI headless. ⚠️ `sim/` is **untracked** — it may be absent, and it
  lives only in whichever worktree you copied it to. ⚠️ Its Makefile has **no header
  dependency tracking**: after any `.h` change run `make -C sim clean` first, or stale objects
  with a mismatched struct layout fail tests spuriously (2026-12-06: `ibus.h` TX ring 24→32
  gave a false `test_boot` `sawTX` failure).
- **The old captures are evidence — mine them instead of asking for a new drive.** Frames log
  as `IBus: RX[n]: <src> <len> <dst> <cmd> … <chk>` with a `[ms]` timestamp, so a short script
  over `~/bluebus-capture-*.log` yields a module inventory (which addresses ever *source* a
  frame), real button timings, and press/release pairings. That is how "this car has no PDC"
  and the menu-select double-fire margin were both settled without touching the car.

## Architecture orientation (for next/prev-type questions)

Track next/prev routing is **UI-mode dependent**, which explains several reported bugs:
- **BMBT / MID-BMBT:** both wheel and radio next/prev go through `RAD→CDC CHANGE_TRACK`
  (handled in `ui/bmbt.c`). Common path → they fail together.
- **CD53:** the wheel arrives separately as an `MFL→TEL` event (`ui/cd53.c:606-627`); the
  radio still goes via CDC → they can fail independently.
- **Writing to the GT screen has two silent length limits.** The title area cuts at **9**
  characters and the menu rows at **14** (`IBUS_DATA_GT_MKIII_MAX_IDX_LEN`) — and
  `BMBTGTWriteTitle()` does **not** truncate, it sends the string and lets the display clip
  it. `BMBT_DISPLAY_TEXT_LEN`/`BMBT_MAIN_AREA_LEN` are both 9. Nothing warns you; a too-long
  literal just appears cut. This cost two flash cycles on 2026-09-06.
- **Never hand the title back to the scroller to restore it.** `BMBTTimerScrollDisplay()`
  early-returns unless `playerMode == ACTIVE && displayMode == ON && METADATA_MODE != OFF`,
  so on a unit with metadata off (EEPROM `0x1D` = `0x00`) it never runs and whatever you left
  in the title stays there for good. Anything that borrows the title must write it back
  itself — mirror the RAD text handler: `LOCALE_STRING_BLUETOOTH` when metadata is off or
  playback is paused, else `BMBTMainAreaRefresh()`.
- **Menu selection: one press is one release, but only just.** `BMBTTimerMenuSelection()`
  synthesises a release if one goes missing, and is armed by a BMBT *knob-release* frame
  while a press is pending — so the interval that races it is knob-release → select-release,
  not press → release. Measured over 30 real selections: 61-128 ms against a ~150 ms
  synthesis point. Duplicate selects are therefore not a concern today, but the margin is
  ~22 ms, so re-measure before building anything that counts presses.
- Media transport (play/pause, next/prev) now keys on **audio** ownership
  (`cdChangerFunction != IBUS_CDC_FUNC_NOT_PLAYING` = radio has the CDC selected), **not**
  display ownership — see `docs/BUGS.md` B3 (fixed 2026-07-08; the old `videoSource == INTERNAL`
  gate killed media whenever CarPlay owned the screen).
- **Audio leaves the board two ways, and this car uses the digital one** (v2 schematic,
  `hardware/v2/BlueBus.sch`). Analog: BM83 → I2S → **PCM5122** (`U10`) → `SPKR_OUT_L/R` +
  `AGND` on **`J2`**, a 6-pin Molex. Digital: BM83 → I2S → **DIT4096** (`U9`) → `SPDIF_OUT` on
  **`J5`**, the board's only coax (**SMB**, shield on `GND_FLT`) → the DSP amp. Which one is
  live is `CONFIG_SETTING_DSP_INPUT_SRC` (EEPROM **`0x42`**; `0x01` = S/PDIF, `0x02` = analog,
  `0x00`/`0xFF` = neither, so BlueBus never commands the DSP and the source is silent).
  `GET BYTE 42` reads it. BlueBus re-sends `IBusCommandDSPSetMode` on every start-playing
  (`handler_ibus.c:532-541`, `:2103-2114`).
- **Worsening crackle/static is never a firmware symptom.** Code produces *clean* silence;
  noise that builds over seconds into a terminal pop is a contact or a supply. 2026-09-05: a
  bumped SMB coax on `J5` did exactly this (relocating the unit disturbed it) while every
  firmware-controlled thing stayed healthy — CDC registered, radio unmuted on the source, BT
  linked, FM clean. Reseating the coax fixed it. A degrading S/PDIF feed also plausibly
  explains the earlier `-bl7` "FM gain + distortion, cured by a restart" episode as a wedged
  DSP amp. **Check what moved before theorising about code** — SMB is snap-fit with no
  threaded retention and is the weak link under vibration.
- **`ERR_RTX` on a live in-car bus is a hard fault signal**, not the ambiguous bench reading:
  it means the I-Bus UART is unmapped (B13, fixed in `1.4.35-bl5`) or the wiring is open.
  `ERR_RTX[1..3]` → `ERR_ABD` with zero RX = BlueBus is deaf, which also kills CDC
  registration, ignition detection, and therefore the whole BT reconnect path.
- **XOR-init idiom, recurring trap:** `UARTInit` sets `uxmode`/`uxsta` with `^=`
  (`lib/uart.c:71-82`), so it is only correct against registers a `UARTDestroy` already
  zeroed — running it on a live module toggles the enable bits back *off*. Same family as
  `docs/BUGS.md` A6 (`rxError ^=`). Check for `^=` before reusing any init path.
- The I-Bus TX/RX path silently drops frames under load (32-slot TX ring, 24 before 1.4.43; 3-retry abandon;
  UART OERR) — `docs/BUGS.md` Tier A; this is the leading suspect for intermittent CDC dropouts.
- Comfort-unlock has **two ignition paths** (`handler/handler_ibus.c`): **POS_0** fires on
  ignition→OFF; **POS_1** fires on KL15→KLR (key to pos 1). Both are now `doorsLocked==1`-guarded
  (B6 fixed in `1.4.35-bl4`) — on E38 the job is a central-lock **TOGGLE**, so the guard is what
  stops it locking an already-unlocked car. Config: `SET COMFORT UNLOCK POS0|POS1|OFF`.
  ⚠️ **Unresolved:** a 2026-08-23 capture showed `Handler: Central Locks unlocked` firing **6×**
  across one ignition cycle, twice back-to-back. Repeated toggles may re-lock. Not investigated.
- **GM variant matters and is not year-derivable** — don't assume (a 2001 740i turned out GM1,
  not GM5). GM1/GM4 have **no discrete unlock job** (central-lock TOGGLE only, DIA job `0x0B`);
  GM5 has explicit unlock (`0x42`/`0x43`, central-lock job `0x14`). Read it off the bus: the
  toggle/lock frame's job byte, or a `GM: ZKE3_GM1`/`_GM5` log line. The caution applies to
  **new** call sites: sending a GM5 job to a GM1 module is unsafe. The existing GM5 calls are
  already gated and do **not** fire on E38 — `IBusCommandGMDoorUnlockHigh`/`UnlockAll`
  (`handler_ibus.c:929`, `:970`) sit inside `E46 || E8X` branches, and upstream's ZKE5
  `IBusCommandGMDoorLockDriver` (`:679`) only runs when `lockState == LOCKING`, which is set
  solely in the non-E38 branch (`:1101`). All three E38 paths route to
  `IBusCommandGMDoorCenterLockButton`. (Verified 2026-08-28; an earlier note here claimed
  `UnlockHigh` fired unconditionally on E38 — that was wrong.)

## Conventions

- Match existing C idioms; this is an established codebase.
- Commits: `[TAG] firmware: Summary` + bullet details, where TAG ∈ `FIX`, `IMP`, etc.
- Debugging: prefer root-cause + a debug-UART (`SET LOG IBUS ON`) capture over blind fixes;
  the firmware already logs the smoking guns (`TX Buffer Overflow`, `ERR_RTX`, `ERR_COL`,
  `ERR_TMO`, UART `OERR`).
- `.venv/` is untracked and not in `.gitignore`.
