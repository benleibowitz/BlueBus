# Changelog

Keyed on the version string the device reports over the CLI (`VERSION`), e.g. `1.4.35-bl4`.
`MAJOR.MINOR.PATCH` is the upstream release number (`firmware/application/mappings.h`); the
`-blN` suffix (`FIRMWARE_FORK_TAG`, `lib/config.h`) is this fork's build counter — it increments
once per flashed build, not once per commit, so a version can span several commits (docs-only
changes, etc.) before it's actually flashed. Check this file before assuming a bug is fixed —
`GET ERR`/`VERSION` tell you what's *running*, this tells you what that version *contains*.

## 1.4.35-bl6 — flashed 2026-08-27 (current)
BT reconnect + device-identity cluster: B8, B10 and B12. **B8 and B12 are verified in car;
B10 shipped unverified** — its tap-gate code has never been exercised on hardware, and its
`menu_singleline.c` half (CD53/MID) cannot be tested on this unit at all, which runs BMBT.
Evidence and the remaining test steps are in `docs/NEXT_B8_B10_B12.md`; capture logs at
`~/bluebus-capture-20260827-b8-{positive-control,verified}.log`.
- **FIX (B8)** Auto-reconnect is no longer disarmed by pairing. `btSelectedDevice` is a 4-bit
  round-robin PDL cursor, and the `0xF` sentinel overloaded it with "suppress reconnect" —
  a flag that only one of four exits from pairing mode ever cleared, so a *successful* pairing
  left BlueBus unable to initiate any reconnect until the next reboot. The three guards
  (`handler/handler_bt.c:445`, `:917`, `:943`) now test `bt->discoverable == BT_STATE_OFF`,
  which is derived state. `HANDLER_BT_SELECTED_DEVICE_NONE` is retired; the cursor is now
  always a valid index. Covers pairing success, pairing error and pairing-mode-off. **A pairing
  *timeout* is not verifiably covered** — the BM83 may not emit `PAIRING_NOK`, and
  `LINK_STATE_STANDBY` does not clear `discoverable` (`bt_bm83.c:1314`). Not a regression (the
  old sentinel latched there too) and it now self-clears on ignition-off
  (`handler_ibus.c:887`); confirm on the bench. See `docs/NEXT_B8_B10_B12.md`.
- **FIX (B12)** The BMBT header no longer claims a connected device after a drop. It printed
  `pairedDevices[activeDevice.deviceIndex].deviceName` whenever the name was non-empty, and
  `BTClearActiveDevice()` zeroes `deviceIndex` — so a cleared record read as "paired device 0".
  Display and selection sites now gate on the new `BTHasActiveDevice()`.
- **FIX (B10)** The Devices-menu tap works again with one paired phone. The guard
  `activeDevice.deviceIndex != selectedDeviceId` was `0 != 0` after a disconnect, silently
  swallowing the tap. Fixed in both `ui/bmbt.c` and `ui/menu/menu_singleline.c`.
- **Known-unfixed, tracked:** a BM83 `POWER_OFF` still leaves a stale name in the header (no
  `BTClearActiveDevice` on that path), and `docs/BUGS.md` **B14** — `handler_ibus.c:988-991`
  indexes the PDL with an unbounded EEPROM byte. Note B8 could *write* `0x0F` into that byte,
  so a unit upgraded from `-bl5` may already hold a poison value.

## 1.4.35-bl5 — 2026-08-23
Diagnosed **and verified in-car** this session; see `docs/BUGS.md` B13. Verification: with
`PWROFF ON`, an ignition-off/on cycle produced a 183.8 s bus-silence gap (past the 61 s
teardown threshold) and I-Bus RX **resumed** afterwards, followed by `BMBT Detected` / `Ign On`
/ CDC re-registration. Zero `ERR_RTX`/`ERR_ABD`; `IBus TX Abandons: 0`. Pre-fix, that gap is
permanent.
- **FIX (B13)** The I-Bus UART is now **re-initialized when the transceiver powers back up**
  (`IBusRestartUART()`, `lib/ibus.c`; called from `HandlerTimerPoweroff`, `handler.c`).
  Previously, after 61 s of bus silence with `Auto-Power Off` on, `UARTDestroy()` unmapped the
  peripheral pin select and **nothing ever re-mapped it** — the unit went permanently deaf on
  the I-Bus until the PIC was reset. Because ignition state is learned from IKE frames, that
  one defect also killed CD-changer registration (radio showed tape/FM only), the Bluetooth
  auto-reconnect (gated on ignition), and the connectable re-arm — i.e. neither the car nor
  the phone could re-establish audio. Symptom signature: `ERR_RTX[1..3]` → `ERR_ABD` with zero
  RX on a live bus.
- **IMP (B13)** Quiet-bus time is now measured from `max(rxLastStamp, ibusPowerOnStamp)` via a
  new `HandlerContext_t.ibusPowerOnStamp`, so the timeout can't stay permanently satisfied
  while the module is deaf by construction. Net effect: `IBUS_EN` cycling drops from 1 Hz
  forever (with a dead UART) to ~1 s per 62 s (with a working one).

## 1.4.35-bl4 — 2026-07-10
Bench-verified via `VERSION` + `GET ERR`. B6 fixed but not verified in-car (skipped by choice).
- **FIX (A6)** UART RX error flags no longer self-cancel (`rxError ^=` was XOR, so a repeated
  error before the flag was read cancelled its own bit) — `lib/uart.c`. Diagnostic-visibility
  fix only; the underlying OERR byte loss is a hardware limit and stays open.
- **FIX (B6)** POS_1 comfort-unlock now guarded on `doorsLocked==1`, mirroring the POS_0 path —
  `handler/handler_ibus.c`. Previously an unguarded central-lock TOGGLE could **lock** an
  already-unlocked E38/GM1 car when the key was turned to position 1.
- **IMP (A2/A3)** I-Bus TX Overflow / TX Abandon counters now persist to EEPROM, surfaced in
  `GET ERR`, cleared by the new `RESET IBUS` command — makes mid-drive frame loss visible after
  the fact instead of only in a live capture.

## 1.4.35-bl3 — 2026-07-10
Bench + in-car verified.
- **FIX (B7)** BM83 `Music_Control` now targets the phone's actual linked database (0 or 1)
  instead of a hardcoded 0 — root cause of play/pause/next/prev going dead after a re-pair
  landed the phone on database 1, fixable in the past only by clearing/re-pairing Bluetooth.
  Added a "Max Link DB" EEPROM breadcrumb plus NAK / no-AVRCP counters (`GET ERR`, `RESET BT`).

## 1.4.34-bl2 — 2026-07-08
- **FIX (B3)** Media transport (play/pause/next/prev) works again while CarPlay owns the
  display — track routing now keys on **audio** ownership (`cdChangerFunction`) instead of
  `videoSource == INTERNAL`, which had been killing media whenever CarPlay owned the screen.

## 1.4.34-bl1 — 2026-06-14
- **FIX** Version-string buffer overflow fixed; introduced `FIRMWARE_FORK_TAG`, the personal-fork
  build suffix this changelog is keyed on.

## 1.4.35 (upstream) — 2026-06-18
- CLI: input stays pinned to the bottom of the terminal; `LogRawDebug` reworked into a
  byte-array-dump-only function.

## 1.4.34 (upstream) — 2026-04-21
- Comfort: proper unlock-request state machine (issues a central unlock on the ZKE5 so the trunk
  opens), Follow Me Home / Welcome Home lighting implemented, LSZ battery-voltage calculation fix.

## 1.4.33 (upstream) — 2026-04-16
- PDC display BCD fix on Low OBC, battery voltage on Nav UI, volume-lowering-in-reverse fix,
  pairing-index fix for new-device name display, E83/E85/E86 auto-lock fixes, temperature
  display fix, MID track-change fix.

---

## Maintaining this file

Bump `FIRMWARE_FORK_TAG` (`lib/config.h`) before every flash — already required, see
`docs/RELEASING.md` — and add an entry here in the same commit. Bug IDs (`A6`, `B7`, ...) refer
to `docs/BUGS.md`.
