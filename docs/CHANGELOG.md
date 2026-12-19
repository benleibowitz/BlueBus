# Changelog

Keyed on the version string the device reports over the CLI (`VERSION`), e.g. `1.4.35-bl4`.
`MAJOR.MINOR.PATCH` is the upstream release number (`firmware/application/mappings.h`); the
`-blN` suffix (`FIRMWARE_FORK_TAG`, `lib/config.h`) is this fork's build counter — it increments
once per flashed build, not once per commit, so a version can span several commits (docs-only
changes, etc.) before it's actually flashed. Check this file before assuming a bug is fixed —
`GET ERR`/`VERSION` tell you what's *running*, this tells you what that version *contains*.

## 1.4.43-bl16 — flashed 2026-12-19 (current on device), NOT YET VERIFIED IN CAR (branch `sync/1.4.43`)
Upstream sync: cherry-picks Ted's commits from `79f1f6c..upstream/master` (2026-08-27 →
2026-11-08, `cf63e71`) commit-by-commit with `-x`, so each can be reverted alone.
`FIRMWARE_VERSION_PATCH` 40 → 43. Clean XC16 `-Werror -Wall` build; `make -C sim test`
passes all five (after `make -C sim clean` — see the note at the end).

**EEPROM move — read before flashing:** upstream's Headless Mode takes **`0x66`**, the
byte `CONFIG_SETTING_FUN_MODE` used. FUN_MODE moves to **`0x6F`** (top of the 0x6x block,
clear of upstream's next allocations). `upgrade.c` copies an ON value from `0x66` to `0x6F`
for units coming from < 1.4.42, *before* upstream's 1.4.42 step writes `0x66 = OFF`. Every
`GET BYTE 66` / `SET BYTE 66 01` in the entries below now means **`6F`**.

- **FORK** Move FUN_MODE `0x66` → `0x6F` + migration (first commit on the branch).
- **UPSTREAM** `5ca5c94` Flash tools: build date is only written with `--writebuild`; the tool
  exits instead of hanging when the date write fails.
- **UPSTREAM** `a828b6f` EEPROM address width probed at boot (writes flag `0xBB` to `0x3FFF`
  once) instead of inferred from board revision. Rev 2 stays 16-bit.
- **UPSTREAM** `be9cf58` Source GT-impersonated frames as the VM on VM-only cars. Inert here
  (car has a GT/NAV).
- **UPSTREAM** `8fb6239` BM83 device name configurable from the CLI; stored at `0xC0`–`0xD7`.
- **UPSTREAM** `3174a55` 1.4.41 + whitespace.
- **UPSTREAM** `7bf0071` Bootloader 2.5 (EEPROM probe port). **Source only** — the bootloader
  is not reflashed by the normal app flash; nothing changes on the unit.
- **UPSTREAM** `9c8fbf1` RU locale. `ff8b419` BC127 name persistence (BM83 unit: inert).
- **UPSTREAM** `d04741f` Call-mode fixes — the call's TEL mode and the volume offset raised
  at call start are stored in the context and undone exactly at hang-up. **Directly relevant
  (TCU mode):** verify in-call volume returns to the pre-call level.
- **UPSTREAM** `f2387a1` Headless (no-BMBT) MFL control, `SET HEADLESS ON/OFF`, default OFF.
  Conflict with FUN_MODE resolved as above.
- **UPSTREAM** `71f6c03` **IBus TX ring 24 → 32** (partial mitigation for BUGS.md A2 — frames
  are still dropped when all 32 fill); GT scroller stops with ignition off; in-call volume
  no longer gated on UI mode; MID metadata on unpause.
- **UPSTREAM** `f4e946e` C43 + new-UI GT guard (inert unless C43 radio). `ConfigSetValue`
  now updates the value cache.
- **UPSTREAM** `20386e3` CLI: no more ANSI line clear; prompt deferred until logs go quiet.
  **`GET BYTE` now reads up to `0xB0`** (the `GET ERR` breadcrumb bytes); `SET BYTE` writes
  raw. Echo is unchanged, so the no-echo liveness test still holds.
- **UPSTREAM** `7dca7db` LM lighting: **LME38 tail-lamp bits swapped L/R**, Follow-Me-Home now
  lights tails too; LCM inner tails. Only matters with welcome/follow-me-home enabled.
- **UPSTREAM** `cf63e71` SDRS scaffolding (handlers only, not yet called).

Skipped: `30f3754` (CD53 device selection — conflicts in `menu_singleline.c`, CD53 UI only).
Not in this sync: `b308816` (v1 enclosure CAD, no firmware).

**Bench checks:** *before* flashing, on `-bl15`, run `GET BYTE 6F` (probably `0xFF`, never
written) and `GET BYTE 66`. After flashing: `VERSION` = `1.4.43-bl16`; `GET BYTE 6F` now equals
the old `0x66` value as `0x00`/`0x01` — the `0xFF → 0x00` change is what proves the migration
ran; `GET BYTE 66` = `0x00`. (The `Ran Upgrade` log line prints at first boot while the flasher
owns the port, so you won't see it.) `RESET IBUS` after flashing so the TX-overflow counter
starts from zero against the larger ring. BM83 should still advertise as `BlueBus`.
**Needs the car:** a call in TCU mode (volume restore), and the usual CDC/next-prev sanity.

**FIX (fork)** `ConfigGetBTDeviceName()` treats `0xFF` as end-of-string. `8fb6239` renames the
BM83 at every power-on when the first name byte is non-zero, and nothing initialises
`0xC0`–`0xD7`; on a unit whose region is erased (`0xFF`) that would have sent a 23×`0xFF`
rename every boot. The region can't be read over the CLI (`GET BYTE` stops at `0xB0`), so the
guard is defensive.

**Sim note:** the `sim/` Makefile has no header dependency tracking. After the `ibus.h`
TX-ring change, an incremental build produced a false `test_boot` failure (`sawTX`) from
stale objects with a mismatched `IBus_t` layout. Always `make -C sim clean` after a header
changes.

## 1.4.40-bl15 — flashed 2026-09-07, superseded by -bl16, NOT YET VERIFIED IN CAR
`BMBT_FUN_UNLOCK_TAPS` 7 → 2. The seven-tap handshake was confirmed working in the
car on `-bl14`; two taps is simply nicer to perform. Nothing else changed.

Two taps is still safe against an accidental unlock: the double-fire fallback cannot
reach this gesture (measured in the `-bl14` entry — worst-case 128 ms against a
~150 ms synthesis point), so one press is one tap and a stray press cannot arm it
alone. It is, of course, a smaller secret than seven.

**Bench-verified:** `VERSION` reports `1.4.40-bl15`; EEPROM `0x66` still `0x00`, so
the handshake remains the only way to the `007` row. **Needs the car:** that two taps
arm it — plus everything `-bl13` still owes, which has never been driven: the console
pacing, Back-mid-run abort, and a second launch replaying.

## 1.4.40-bl14 — flashed 2026-09-07, handshake verified in car, superseded by -bl15
Carries everything in `-bl13` (never flashed — the unit was disconnected) plus a
secret handshake for the Q Branch row. Flashed 2026-09-07; `VERSION` reports
`1.4.40-bl14` and EEPROM `0x66` was cleared to `0x00` (read back to confirm), so the
handshake is now the only way to reach the `007` row.

**Tap the About firmware-version row seven times.** Every row on Settings > About
except Back is inert (`BMBTSettingsUpdateAbout()` only ever handled Back), so the
taps are invisible until the seventh arms Q Branch. The seventh press overwrites
that row with `Q BRANCH ON` as acknowledgement; the next About draw writes the real
version back over it, so no restore logic is needed. Any other row in About, or
Back, resets the count, as does re-entering the menu.

The unlock is **RAM only** (`funUnlocked`, 1 bit) — it re-locks at every power up,
which is the point. `CONFIG_SETTING_FUN_MODE` (EEPROM `0x66`) is unchanged and
remains the persistent override for bench work; `BMBTFunAvailable()` is now the
single test both paths go through, replacing the three scattered
`ConfigGetSetting(CONFIG_SETTING_FUN_MODE)` checks.

Long-press was considered and rejected again: there is still no press-duration
logic in `ui/bmbt.c` (`menuPressedTicks` is a 3-bit missing-release fallback, not a
hold timer), and a new gesture would inherit the unfixed `BMBTIBusMenuSelect`
double-fire race.

**The double-fire race does not reach this gesture — measured, not assumed.** The
fallback that could synthesise a duplicate release (`BMBTTimerMenuSelection`,
`ui/bmbt.c:4101`) is armed only by a BMBT knob-release frame arriving while a press
is pending (`:3149-3155`), so the interval that races it is knob-release →
select-release, not select-press → select-release. Across all 30 real menu
selections in `~/bluebus-capture-*.log`: min 61 ms, median 80 ms, max 128 ms,
against a synthesis point of ~150 ms (2 ticks × `BMBT_MENU_SELECT_TIMER_INT` 75 ms,
timer reset on arm). Zero of 30 would double-fire; worst-case margin 22 ms. Seven
taps is therefore seven physical presses. The margin is thin enough to re-measure if
the gesture ever feels inconsistent, but no de-dupe is warranted today.

⚠️ **To test the handshake at all, clear the override first:** `SET BYTE 66 00`.
The bench unit has had `0x66 = 0x01` since -bl10, which makes the row visible
unconditionally and would mask the whole feature.

**`GET ERR` counters survive a flash — they are EEPROM info bytes, not RAM.**
Measured across this session: `BM83 Music Cmd w/o AVRCP` read 36 before the `-bl10`
flash and 50 after the `-bl14` flash, having accumulated straight through four
flashes; `IBus TX Overflows` held at 2 throughout. An earlier note in the `-bl11`
entry implied a flash zeroed them, which was wrong. Only `RESET BT` / `RESET IBUS`
clear the breadcrumbs, so capture them before running those, not before a flash.

**Bench-checkable:** `VERSION` shows `-bl14`; with `0x66 = 0x00` the `007` row is
absent from the main menu until the handshake. **Needs the car:** the tap count,
the `Q BRANCH ON` acknowledgement, that the row appears on returning to the main
menu, that it is gone after a power cycle — plus everything `-bl13` still owes
(console pacing, Back-mid-run abort, second launch replays).

## 1.4.40-bl13 — built 2026-09-06, RETIRED UNFLASHED (rolled into -bl14)
Missile Launch grows a launch console, loses its blind LED restore, and gains an
abort path. Built and host-tested only — the unit was disconnected before it could
be flashed, so `-bl12` is still what is running.

**Launch console.** The Q Branch menu rows are a far bigger canvas than the 9-char
title, so the sequence now paints them: `TARGET LOCKED` / `RANGE 400M` / `ARMED`
during the arm, `MISSILE AWAY` after the launch. One row per tick, never a burst —
the TX ring is 24 slots and drops silently (`docs/BUGS.md` A2). Every string is
<= `IBUS_DATA_GT_MKIII_MAX_IDX_LEN` (14), the row-canvas equivalent of the 9-char
title limit that clipped `-bl11`.

**Abort path (this was a real bug).** The sequence painted the title every tick
regardless of where the user had navigated: select Missile Launch, press Back, and
the countdown kept scribbling over whatever menu was on screen. `BMBTTimerFunSequence`
now bails when `menu != BMBT_MENU_007` or the display is off — and routes that through
the same `BMBTFunStandDown()` a normal ending uses, so an abort cannot leave residue
either. `BMBTTimerMenuWrite` is also disarmed at tick 0 so it cannot repaint Q Branch
over the console mid-flight.

**LED restored from real state.** `IBUS_TEL_LED_OFF` was a documented wart — there is
no getter, so the sequence handed the LED back dark and waited for a BT event to fix
it. The mapping in `handler_ibus.c:1047-1060` is now extracted as
`HandlerCommonTELLEDFromBTState()` in `handler_common.c` and called from both places,
so the two cannot drift. The arming blink is also skipped when telephony features are
off, keeping it symmetric with the restore.

Timing: `BMBT_FUN_TICKS_END` 32 → 35 (~8.75 s), stand-down on 34. An `IMPACT` beat was
built and then cut — `LAUNCHED` at t=6.75 s with `MISSILE AWAY` below it is the ending,
held 1.5 s.

**Verification so far:** compiles clean under XC16 and under the host simulator's
`-Wall -Wextra`; all five `sim` tests still pass. The tick map and the abort are
**unverified** — there is no end-to-end sim test of the sequence, and it has not run
on hardware. **Needs the car:** the console pacing (three rows across 750 ms may read
as a snap), that Back mid-run restores title, rows and LED, and that a second launch
still replays.

Also settled while planning further items: **this car has no PDC.** Across all nine
`~/bluebus-capture-*.log` files, `0x60` sources zero frames — the only traffic is the
IKE broadcasting to it with no reply — so `moduleStatus.PDC` has never been set. Any
future effect built on parking-sensor data is dead unless a reverse-gear capture proves
otherwise.

## 1.4.40-bl12 — flashed 2026-09-06 (current on device), verified in car
Text-only follow-up to `-bl11`: the effect strings were too long for the title field.

In-car, `-bl11`'s payoff rendered as `MISSILE A` — the GT title area cuts at **9**
characters and `BMBTGTWriteTitle()` does not truncate, it just sends the string and lets
the display cut it. `BMBT_DISPLAY_TEXT_LEN` / `BMBT_MAIN_AREA_LEN` (`ui/bmbt.h:17,117`)
were already 9; nothing enforced it on a literal. The countdown (`LAUNCH 5`, 8 chars) fit,
which is why only the payoff was reported — but tick 0's `MISSILE LAUNCH` had been showing
as `MISSILE L` since `-bl10` for the same reason.

- tick 0 payoff `MISSILE LAUNCH` → `MISSILE` (7)
- tick 23 payoff `MISSILE AWAY` → `LAUNCHED` (8), which also reads as the tail of the
  `LAUNCH 5 … LAUNCH 1` countdown

The 9-character ceiling is now stated in the `BMBTTimerFunSequence()` header comment, next
to the strings it governs — the next fun item will hit this otherwise.

**Bench-checkable:** `VERSION` shows `-bl12`; `GET BYTE 66` still `0x01`.
**Needs the car:** that no string is clipped, and the `-bl11` checks still hold (title
returns to `Bluetooth`; a second Missile Launch replays the whole sequence).

## 1.4.40-bl11 — flashed 2026-09-06, SUPERSEDED by -bl12 (payoff text was truncated)
Fixes the two defects the `-bl10` in-car test found in the Missile Launch sequence.

**1. The countdown had no payoff.** After the `1` the remaining steps were an IKE
numeric clear (low-IKE only), the LED off, and a state reset — all invisible on a
high-IKE car, so the effect just stopped. Added a launch step: tick 23 writes
`MISSILE AWAY` to the title, held ~1.75 s. `BMBT_FUN_TICKS_END` 25 → 32 (~8 s total);
the LED-off step moved 23 → 30 and the stand-down stays `BMBT_FUN_TICKS_END - 1`.

**2. The title never came back.** The stand-down set `mainDisplay.index = 0` /
`timeout = 0` and left the repaint to `BMBTTimerScrollDisplay`, which early-returns
unless `playerMode == ACTIVE && displayMode == ON && METADATA_MODE != OFF`
(`ui/bmbt.c:4241-4244`). This unit has `CONFIG_SETTING_METADATA_MODE` (`0x1D`) = `0x00`,
so the scroller never runs and the last countdown frame stayed on screen indefinitely.
The stand-down now writes the title itself, using the same content choice the RAD text
handler makes (`ui/bmbt.c:3920-3925`): `LOCALE_STRING_BLUETOOTH` when metadata is off or
playback is paused, otherwise `BMBTMainAreaRefresh()`. Deliberately **not** gated on
`playerMode` — we overwrote the title, so we own putting it back.

**This is a metadata-OFF bug, not a high-IKE bug.** High IKE only made it visible: with
metadata on, the scroller repaints and masks it. The fix covers both configurations.

Diagnosis evidence (read off the device before the fix): `GET BYTE 11` = `0xF1` → upper
nibble `0x0F` = `IBUS_IKE_TYPE_HIGH`, so the countdown took the title path, not the
cluster path; `GET BYTE 1D` = `0x00` = metadata off. The state machine itself was never
stuck — `funTicks` has exactly four writers and increments unconditionally each tick.

**Bench-checkable:** `VERSION` shows `-bl11`; `GET BYTE 66` still `0x01` (EEPROM survives
the flash). **Needs the car:** that the title returns to `Bluetooth` (not merely that it
changes), that `MISSILE AWAY` appears after the `1`, and that a second Missile Launch
immediately after runs the whole sequence again — that last one is the real regression
check on `funTicks` resetting.

## 1.4.40-bl10 — flashed 2026-09-06, SUPERSEDED by -bl11 (tested in car, two defects)
Hidden "Q Branch" fun menu with one item, **Missile Launch**
(`docs/PLAN_MISSILE_LAUNCH.md`; from the "James Bond entertainment menu" idea in
`docs/IMPROVEMENTS.md` on the mainline). Off by
default: a new EEPROM setting `CONFIG_SETTING_FUN_MODE` at `0x66` gates it, and only
`0x01` counts as on so a zeroed cell and a virgin `0xFF` both read as off — no
`upgrade.c` migration. Enable with `SET BYTE 66 01`; the `007` row then appears on the
BMBT main menu (index 3) leading to a `Q Branch` submenu.

Selecting Missile Launch runs a ~6 s cosmetic sequence on a 5th BMBT scheduled task
(`BMBTTimerFunSequence`, 250 ms tick, registered once, early-returns when idle):
BMBT title `MISSILE LAUNCH` → phone LED red-blink as "ARMED" → 5‑4‑3‑2‑1 countdown
(low IKE → cluster numeric field via `IBusCommandIKENumbericDisplayWrite`; high IKE →
`LAUNCH n` in the title) → cluster clear + LED to `IBUS_TEL_LED_OFF` → title handed
back to the scroller. One I-Bus frame per tick (well under the 24-slot TX ring,
`docs/BUGS.md` A2). **No vehicle actuator is touched.** `funTicks != BMBT_FUN_OFF`
drops a repeat selection, which also absorbs the known `BMBTIBusMenuSelect`
double-fire.

Departs from `PLAN_MISSILE_LAUNCH.md` in two ways, deliberately: it's a menu item, not
a `MISSILE` CLI command; and the countdown/effect strings are plain English literals
rather than `LOCALE_STRING_*` entries (a film gag is not worth 13-language table
churn). LED restore is unconditional `_OFF` — there is no getter — so the LED is
briefly off until the owning BT/HFP handler re-asserts it.

Flashed 2026-09-06 via the `BOOTLOADER` latch path. Post-flash bench check passed:
`VERSION` reports `1.4.40-bl10`, `GET BYTE 66` read `0x00` before and `0x01` after
`SET BYTE 66 01`, `GET UI` is `Navigation` (= BMBT, `ui/cli.c:1140`), so the `007` row
should be live. Carries the B7 AVRCP watchdog from `-bl9` (merge `ce2189d`), whose
in-car verification is still outstanding and now transfers to this build. Last `-bl9`
`GET ERR` reading taken before the flash: 0 traps, last reset External (MCLR),
BM83 Music Cmd w/o AVRCP 36, BM83 Command NAKs 37 (last 04 -> 01), AVRCP Recoveries 0,
IBus TX Overflows 2, TX Abandons 0.

**Bench-checkable:** `VERSION` shows `-bl10`; `007` row absent until `SET BYTE 66 01`;
selecting Missile Launch twice fast runs one sequence. **Needs the car:** the actual
countdown (live IKE) and the red LED blink (ANZV), and that the sequence leaves no
residue.

## 1.4.40-bl9 — flashed 2026-09-05 (current on device), NOT YET VERIFIED IN CAR
B7/H1 AVRCP half-connection recovery. Rebased onto the 1.4.40 sync; it was written against
1.4.35 and originally called itself `-bl7`, which the upstream sync has since taken. It was
then built once as `-bl8`, but a code review changed the watchdog's semantics before that hex
was ever flashed — so `-bl8` was retired unflashed rather than reused, to keep on-device
`VERSION` an unambiguous statement of what is running. **Nothing in this entry has been run
in the car.**

A *second* review round then changed the semantics again (see below), and this time the tag
was **not** retired. The `-bl8` → `-bl9` rule is about never letting two different hexes share
a `VERSION` string on a device; `-bl8` had to go because a `-bl8` hex existed and could have
been flashed by accident from a stale `dist/`. Here the `-bl9` hex was rebuilt in place before
anything was flashed anywhere, so no `-bl9` binary with the old semantics survives. If you find
one, discard it and rebuild rather than trusting the tag.

`HandlerTimerBTBM83AVRCPWatchdog` (BM83 only, 1 s tick) replaces the dead
`HandlerTimerBTBM83AVRCPPlaybackState` — which was never registered with the timer subsystem
and had no prototype, i.e. unreachable code, not a stub that ran. When A2DP is up, AVRCP is
down, **and a transport button press has actually failed**, it clears the metadata after 15 s
and disconnects; the scan timer then reconnects. It pointedly does *not* clear the active
device first — that would stand the watchdog down while leaving the scan timer gated shut if
the module ignored the disconnect, wedging both recovery paths until ignition off. Capped at 2
recoveries per ignition cycle, where the budget is restored only by ignition off (AVRCP
returning clears the debounce but does not re-arm the budget, so a device that keeps dropping
AVRCP cannot loop the link all drive), and it stands down for pairing mode, an in-flight
connection from either connect path, ignition off, and any active call or open SCO.

The requirement for a failed transport command is the correction from the second review round,
and it matters: the first cut fired on `avrcpId == 0` alone, the same flag this bug's earlier
work had explicitly stopped trusting for media transport because a lost BTM status event leaves
it stale-zero on a healthy link. Gating a *teardown* on it would have cut audio mid-song on a
working connection. Note this does not push the fix onto the driver: the autoplay path already
issues a play into a freshly opened A2DP link, so the "car is silent" face of B7 arms the
watchdog by itself. Only "audio plays, buttons dead" waits for a press. Two supporting changes came with it — `BM83ProcessEventAVCSpecificRsp` now
heals a stale `avrcpId` when an AVRCP response arrives (such a frame proves the channel is
open), and the watchdog gained a second branch for the mirror-image wedge, where a partially
delivered teardown leaves every profile down but `bt->status` stuck at `CONNECTED`, which
strands the scan timer. That case now forces the status back to `DISCONNECTED` after 30 s.

Earlier review findings folded in before the first flash: the two behaviours above, a
`bt->status == BT_STATUS_CONNECTING` stand-down (a scan-timer link-back sets that field, not
`context->btStatus`), and an `#error` coupling `HANDLER_BT_AVRCP_MAX_RECOVERIES` to the width
of the 2-bit `btAvrcpRecoveries` field. One finding was deferred with reasons — see the
"Known, deferred" note under B7 in `docs/BUGS.md`. New EEPROM breadcrumb `0xA9`
surfaced as `BM83 AVRCP Recoveries` in `GET ERR`, cleared by `RESET BT`.

**In-car test note:** the symptom no longer self-recovers untouched — press next/prev when it
appears, or the watchdog will never arm. See `docs/NEXT_B7_H1.md`.

Open items for whoever picks this up are in `docs/NEXT_B7_H1.md` — read it before flashing.

## 1.4.40-bl7 — flashed 2026-08-28, superseded by `-bl9` on 2026-09-05
Flashed as a single step rather than incrementally, so a regression here spans five
subsystems — revert candidates are the individual cherry-picks, listed below.
Post-flash bench state (before any drive test): all trap counters 0, last reset
`External (MCLR)` (the bootloader reset, expected), `IBus TX Overflows: 0`,
`IBus TX Abandons: 0`. RAD (P/N 6902718) and GT (P/N 6915035) both answer, so the
I-Bus is not deaf. EEPROM survived: serial 8852 intact and the B7 breadcrumbs carried
over from `-bl6` (`Music Cmd w/o AVRCP: 11`, `Command NAKs: 11`, last `04 -> 01`).
`GET BYTE 18` = `0x01` = `IBUS_GM_ZKE3_GM1` — **GM1 confirmed on this car**, which is
what makes the two guards below load-bearing.
Upstream sync: cherry-picks Ted's 10 commits from `b7ccd83..upstream/master` (2026-07-09 →
2026-08-16) onto the fork, in order and commit-by-commit so any single one can be reverted
in isolation. `FIRMWARE_VERSION_PATCH` moves 35 → 40 with upstream; no EEPROM migration was
needed (upstream's `config.h` additions are setting *values*, not addresses, so the fork's
breadcrumb bytes at `0xA2`–`0xA8` are untouched and stored settings stay valid).

Nothing here is verified in car yet. Build is clean under `-Werror -Wall`.

- **UPSTREAM** `9b58b56` menu_singleline configs out of order (MID single-line cosmetics).
- **UPSTREAM** `ecb70cf` Door-lock state machine — adds a `lockState` field and
  `IBusCommandGMDoorLockDriver()` (ZKE5 `LOCK_DRIVER` diagnostic job) to fix the driver door
  not locking on GM5. **Cannot fire on this car:** `lockState` is only set to `LOCKING` in the
  non-E38 branch of `HandlerIBusIKESpeedRPMUpdate` (`handler_ibus.c:1101`), and E38 takes
  `IBusCommandGMDoorCenterLockButton` instead. Runs parallel to — and does not write — the
  fork's `doorsLocked`, so the B6 guards are unaffected.
- **UPSTREAM** `1d0946d` Call-volume refactor — skips volume changes while call mode is
  active (E8x call-volume offset). Changes the `HandlerBTCallStatus` signature.
- **UPSTREAM** `d4fd7e9` KL-99 timeout — drop KL-99 if the radio goes quiet for 60 s so the
  unit can sleep. Relevant to this fork's power-off path; some radios never send a final
  stop-playing command.
- **UPSTREAM** `f71c38e` R5x GM/LM combo module fixes (Mini). Also a **prerequisite refactor**
  for the later park-lamp work: renames `IBUS_CMD_LCM_{REQ,RESP}_REDUNDANT_DATA` →
  `IBUS_CMD_{REQ,RESP}_REDUNDANT_DATA` and `IBUS_EVENT_LCM_REDUNDANT_DATA` →
  `IBUS_EVENT_REDUNDANT_DATA`, and adds the `IBUS_LM_ZKEBC1`/`ZKEBC1RD` IDs that
  `IBUS_LM_LM2_83` builds on. All fork references to the old names were upstream-original
  lines, so the rename carried cleanly — confirmed by the `-Werror` build, not just the merge.
- **UPSTREAM** `2b5596e` LM2_83 ident + rear park lamps as a comfort option (Marko Dujović).
- **UPSTREAM** `cdef64d` Write PDC distance from the NAVE source address.
- **UPSTREAM** `4ebccfb` Front + rear parking-lamp verbiage, ported to the single-line UI.
- **UPSTREAM** `3d4ef64` Fix rear parking lamps & LM IDs; bumps `FIRMWARE_VERSION_PATCH` to 40.
- **UPSTREAM** `79f1f6c` UOM/value conversions — KM→MI and C→F helpers in `utils.c`, vehicle
  config requested more often, and `BMBTIBusVehicleConfig` moved to
  `HandlerIBusIKEVehicleConfig` (−103 lines from `bmbt.c`). Touches the BMBT header
  temperature/speed path — **verify °C/°F and mi/km read correctly after flashing.**

The comfort *unlock* path needed no new guard: the GM5 `UnlockHigh`/`UnlockAll` calls
(`handler_ibus.c:929`, `:970`) already sit inside `E46 || E8X` branches, and E38 routes to the
central-lock toggle in both the POS_0 and POS_1 paths. A `CONFIG_GM_VARIANT` check there would
have been dead code on E38 and could have broken comfort unlock on E46/E8x before the variant
is identified. Two other guards *were* needed — both found by review of the merged result, and
both fixing upstream defects rather than merge damage:

- **FIX** Length-validate the redundant-data frame before reading the VIN
  (`handler_ibus.c:1824`). `f71c38e` made the GM a second source for command `0x54` alongside
  the LM (`ibus.c:275`), but unlike the sibling branches there (`LEN == 0x03`, `LEN == 0x0F`)
  it carries no length check, and `HandlerIBusRedundantData` reads DB1–DB5 (indices 4–8)
  unconditionally. A shorter GM `0x54` frame compares the checksum and trailing bytes as a VIN,
  and a false VIN change **wipes `CONFIG_VEHICLE_TYPE`, `CONFIG_GM_VARIANT`, `CONFIG_LM_VARIANT`,
  `CONFIG_UI_MODE` and `CONFIG_NAV_TYPE` from EEPROM — which survives a flash.** Now drops any
  frame shorter than `LEN 0x08`. Guarding in the handler covers both the new GM route and the
  pre-existing LM one, and can only reject frames that lack the bytes being read.
- **FIX** Arm the driver-door lock follow-up on a ZKE5 only (`handler_ibus.c:1098`).
  `ecb70cf` set `lockState = LOCKING` in the whole non-E38 `else` branch, but
  `IBusCommandGMDoorLockDriver()` emits the bare ZKE5 job `{0x0C, 0x47, 0x01}` with none of the
  vehicle/variant branching `IBusCommandGMDoorLockAll()` uses to pick its payload — a ZKE3/ZKE4
  would read that as sub-module `0x47` / job `0x01`. The arming now uses the same `E46 || E8X`
  test, so a Mini R5x, an E46 with a ZKE3, or an unidentified `vehicleType == 0x00` (reachable
  on this E38 via the VIN wipe above) cannot route into a ZKE5-only job.

## 1.4.35-bl6 — flashed 2026-08-27 (superseded by -bl7)
BT reconnect + device-identity cluster: B8, B10 and B12. **B8 and B12 are verified in car;
B10 shipped unverified** — its tap-gate code has never been exercised on hardware, and its
`menu_singleline.c` half (CD53/MID) cannot be tested on this unit at all, which runs BMBT.
Evidence and the remaining test steps are in `docs/archive/NEXT_B8_B10_B12.md`; capture logs at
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
  (`handler_ibus.c:887`); confirm on the bench. See `docs/archive/NEXT_B8_B10_B12.md`.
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
