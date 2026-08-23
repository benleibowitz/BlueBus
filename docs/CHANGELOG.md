# Changelog

Keyed on the version string the device reports over the CLI (`VERSION`), e.g. `1.4.35-bl4`.
`MAJOR.MINOR.PATCH` is the upstream release number (`firmware/application/mappings.h`); the
`-blN` suffix (`FIRMWARE_FORK_TAG`, `lib/config.h`) is this fork's build counter — it increments
once per flashed build, not once per commit, so a version can span several commits (docs-only
changes, etc.) before it's actually flashed. Check this file before assuming a bug is fixed —
`GET ERR`/`VERSION` tell you what's *running*, this tells you what that version *contains*.

## 1.4.35-bl5 — 2026-08-23 (current)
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
