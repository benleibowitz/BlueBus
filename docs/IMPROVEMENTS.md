# BlueBus Improvement Backlog

This document is written for a future AI agent (or engineer) to pick up and execute.
Each item is self-contained: the problem, the evidence (with `file:line` references),
why it matters, a proposed approach, and how to verify it. Items are ordered by
**leverage** — reliability-per-effort, highest first.

## Project context (read first)

- **Target:** PIC24FJ1024GA606, 16-bit MCU @ 16 MHz, 1 MB Flash. BMW I-Bus integration
  firmware. Bluetooth via BC127 (older boards) or BM83 (newer). I-Bus transceiver is a
  Melexis TH3122.4.
- **I-Bus framing:** byte-oriented messages `<src><len><dst><cmd><data...><XOR>`.
- **Build:** `make -C firmware/application` (Makefile exists) or MPLAB X. Produces an
  Intel HEX. Toolchain is Microchip XC16.
- **Flashing / debug console:** single FT231XS USB-to-UART.
  - Bootloader (flashing): 115200 baud, **odd** parity. See `RELEASING.md`.
  - Running application debug CLI: 115200 baud, **8N1 (no parity)** — set in
    `firmware/application/main.c:104-105` (`UART_BAUD_115200`, `UART_PARITY_NONE`),
    system UART is module 3 (`mappings.h:29`). Open with `screen /dev/ttyUSB0 115200`.
- **Logging:** off by default, gated per-source and persisted to EEPROM. Enable from the
  `#` CLI prompt with `SET LOG IBUS ON` (sources: `BT`, `IBUS`, `SYS`, `UI`; see
  `firmware/application/ui/cli.c:828-851`). Log sinks to the system UART via
  `LogMessage()` in `firmware/application/lib/log.c`.
- **Versioning:** hand-bumped `#define`s in `firmware/application/mappings.h:116-118`
  (`FIRMWARE_VERSION_MAJOR/MINOR/PATCH`). EEPROM migration logic lives in
  `firmware/application/upgrade.c` (`UpgradeVersionCompare()`).
- **Current state of the tree (as of writing):** no unit tests, no CI, watchdog disabled.
  `firmware/application/ui/bmbt.c` is 4,124 lines (largest file); `lib/ibus.c` is 3,928.
- **Architecture note:** event-driven. Callbacks are registered via
  `EventRegisterCallback()` / fired via `EventTriggerCallback()` (`lib/event.h`).
  Periodic work runs on scheduled tasks via `TimerRegisterScheduledTask()` (`lib/timer.c`,
  intervals are in **milliseconds**).

---

## Tier 1 — Reliability (targets the "intermittent weirdness in a car" bugs)

### 1. Enable the hardware watchdog timer

**Problem:** The watchdog is disabled, so a hung handler requires a manual power cycle.

**Evidence:**
- `firmware/application/sysconfig.h:33` → `#pragma config FWDTEN = OFF`.
- The *reporting* half already exists: `CONFIG_POR_REASON_WDT 0x05`
  (`firmware/application/lib/config.h:103`) and a trap-count table surfaced in the CLI
  (`firmware/application/ui/cli.c:554-561`), plus "Last Unexpected Reset Reason" at
  `cli.c:577`.
- Reset-cause bits are already cleared/handled in `firmware/application/lib/utils.c:36-42`.

**Why it matters:** This is an unattended device in a car. Reported symptoms (IHKA/HVAC
restarts, tracked BC127 boot failures) are consistent with occasional lockups. A watchdog
turns "car needs a battery pull" into "unit self-recovers in <1 s."

**Approach:**
1. Enable the WDT. Either flip `FWDTEN` to a hardware-enabled mode in `sysconfig.h`, or
   enable software WDT (`SWDTEN`) at runtime after init so it is not armed during early
   bring-up. Current postscaler/prescaler (`WDTPS = PS32768`, `FWPSA = PR128`) imply a
   long timeout; pick a timeout comfortably longer than the slowest legitimate main-loop
   iteration (account for blocking I-Bus/BT operations) to avoid false resets.
2. Add `ClrWdt()` calls on the normal execution path — ideally one place in the main loop
   in `firmware/application/main.c`. Do **not** sprinkle `ClrWdt()` inside long blocking
   loops in a way that defeats the purpose; the goal is that a genuinely wedged handler
   fails to reach the clear.
3. On boot, the existing POR-reason logging will now record WDT resets — verify those get
   logged so field resets are visible.

**Verify:** Force a hang (e.g. a temporary `while(1);` behind a debug CLI command) and
confirm the unit resets within the timeout and reports `POR_REASON_WDT` on the next boot.
Confirm normal operation runs indefinitely with no spurious WDT resets (let it idle and
exercise menus/BT for an extended period).

**Risk:** A too-short timeout causes reset loops. Bias long, measure, then tighten.

---

### 2. Fix the menu select double-fire as a *pattern* (idempotent press/release)

**Problem:** Clicking BMBT menu items (Dashboard, Devices) "sometimes does nothing." Root
cause is a race in the menu select press/release state machine: the action fires on
*release*, the GT (Graphics Terminal) is unreliable about sending releases, and a fallback
timer synthesizes one — but the release path has **no idempotency guard**, so a *late*
real release fires the action a second time. For toggle-style items (Main↔Dashboard) the
two fires cancel out → screen unchanged → "nothing happened."

**Evidence (full diagnosis):**
- Release path with no PRESS-state check: `firmware/application/ui/bmbt.c:3384-3393`
  (`BMBTIBusMenuSelect()`). `selectedIdx < 0x40` is press; `>= 0x40` is release; release
  sets `menuState = REL` and dispatches the action unconditionally.
- Fallback timer is armed on the BMBT knob-release button event, only if
  `menuPressedTicks == OFF && menuState == PRESS`:
  `firmware/application/ui/bmbt.c:3003-3010`.
- Timer synthesizes a release after ~150 ms (2 ticks × 75 ms) and re-enters
  `BMBTIBusMenuSelect`: `firmware/application/ui/bmbt.c:3970-3993`. The discriminating log
  line is `LogDebug(LOG_SOURCE_IBUS, "Inject Index Press [%d]", ...)` at
  `bmbt.c:3978`.
- Timing constants: `bmbt.h` → `BMBT_MENU_SELECT_TIMER_INT 75` (ms),
  `BMBT_MENU_SELECT_TIMER_TIMEOUT 2`, `BMBT_MENU_SELECT_TIMER_OFF 0x07`,
  states `BMBT_MENU_STATE_REL 0` / `BMBT_MENU_STATE_PRESS 1`.

**The race, step by step:**
1. Click → GT sends press → `menuState = PRESS`, `menuPressedIdx` remembered.
2. Knob-release button event arms the fallback timer (`menuPressedTicks = 0`).
3. The real GT release is merely *late* (>150 ms), not missing.
4. Timer fires → synthesizes release → action runs once (e.g. `MAIN → DASHBOARD`),
   `menuPressedTicks` reset to OFF.
5. The late real GT release finally arrives → release path runs **again** with no guard →
   `BMBTMenuMain()` runs (`bmbt.c:3403-3404`) → `DASHBOARD → MAIN`. Net: no change.

**Two failure modes — confirm which on hardware before fixing the wrong one:**
- **Double-fire (common):** a failed click *is* preceded by `Inject Index Press [N]` in the
  IBUS log. Fix = idempotency guard below.
- **Lost click (different bug):** a failed click has *no* nearby `Inject Index Press`. Then
  the press was never consumed (timer never armed, or release fully missing). That needs a
  fix on the **arming** side, not the guard. Do not assume; check the log.

**Approach (for the double-fire mode):** Make a press consume exactly once. At the top of
the release path in `BMBTIBusMenuSelect`, before mutating state or dispatching:
```c
// release path (selectedIdx >= 0x40)
if (context->status.menuState != BMBT_MENU_STATE_PRESS) {
    return;                    // press already consumed (e.g. synthesized release fired) — ignore duplicate
}
context->status.menuState = BMBT_MENU_STATE_REL;
context->menuPressedTicks = BMBT_MENU_SELECT_TIMER_OFF;
selectedIdx = selectedIdx & 0x0F;
// ... existing dispatch ...
```
This makes whichever release arrives first (real or synthesized) win, and ignores the
duplicate. It does not change recovery behavior for genuinely-missing releases.

**Caution:** Verify no legitimate flow depends on processing a release while
`menuState != PRESS`. The guards already present at `bmbt.c:3558`, `3760`, `3774` are about
**screen redraw / buffer restore**, not action dispatch — they are unrelated and must stay.
The TEL submenu paths return early before the generic release dispatch.

**Bigger win (optional, larger effort):** the same press/release/debounce logic is
conceptually duplicated across `bmbt.c`, `ui/mid.c`, `ui/cd53.c`. Extracting a small shared
"consume-once input" helper would prevent this entire bug class rather than patching one
call site. See also Tier 4 #7 (data-driven menu dispatch), which removes the toggle-back
foot-gun at the source.

**Verify:** With `SET LOG IBUS ON`, repeatedly click Dashboard until the pre-fix build
reproduces "nothing happened" with a preceding `Inject Index Press`. After the fix, the
same sequence always navigates exactly once. Add a host-side unit test for the state
machine (see Tier 2 #3).

**This item should be done under the `superpowers:systematic-debugging` discipline** — the
hardware log confirming which failure mode is occurring is Phase 1 evidence; do not skip it.

---

## Tier 2 — Catch regressions before they reach the car

### 3. Unit-test the hardware-independent logic on the host

**Problem:** Zero automated tests. The trickiest, most regression-prone code is pure logic
that does not need the PIC to run.

**Evidence / candidates:**
- I-Bus frame parse/build + XOR checksum: `firmware/application/lib/ibus.c`.
- PDC **BCD decode** — was a real shipped bug (fixed in 1.4.33; "Binary Coded Decimals with
  a multiplier bit-mask"). Pure function, perfect for tests.
- Config/EEPROM migration: `firmware/application/upgrade.c` (`UpgradeVersionCompare()`).
- Menu select state machine (Tier 1 #2) — encode the press/release/timer transitions as a
  testable unit.

**Why it matters:** Both the PDC BCD bug and the menu double-fire are the kind of logic
error a handful of host tests would have caught before flashing.

**Approach:** Stand up a minimal host test harness (compile the pure modules with the host
compiler, stub the hardware headers). Keep hardware-touching code isolated behind the
existing lib boundaries so the pure parts link without PIC peripherals. Start with
~15-20 tests covering I-Bus checksum round-trip, BCD/PDC decode vectors, and config
migration version comparisons. Use any lightweight C test approach (a tiny assert-based
runner is fine; no heavy framework required).

**Verify:** `make test` (new target) runs green on the host. Add a deliberately wrong BCD
vector to confirm a test actually fails when the logic regresses.

---

### 4. Add a compile-only CI check

**Problem:** No CI. Build breaks are discovered at the car with a USB cable. (`.github/`
has no workflows; only `.serena/` project files exist.)

**Approach:** Add a GitHub Actions workflow that installs XC16 and runs
`make -C firmware/application` (and `firmware/bootloader` if desired) on every push/PR.
Fail the build on compiler errors/warnings-as-errors where practical. Once Tier 2 #3 lands,
add `make test` to the same workflow.

**Verify:** Open a PR that intentionally breaks the build; CI goes red. Revert; CI green.

---

## Tier 3 — Field diagnosability

### 5. On-device event ring buffer + boot-time dump

**Problem:** Logs are off by default and require tethering a serial cable at the exact
moment an intermittent bug occurs. Useless for "sometimes the menu does nothing" in a
moving car.

**Approach:** Add a small fixed-size ring buffer that always records the last N significant
events (I-Bus commands, state transitions, BT events) regardless of the `SET LOG` settings.
Expose a `GET LOG` (or similar) CLI command in `firmware/application/ui/cli.c` to dump it.
On a trap or WDT reset (Tier 1 #1), auto-print the buffer alongside the POR reason that is
already captured (`cli.c:577`, `config.h:103`). Keep it RAM-cheap and lock-free for the
single-core MCU.

**Why it matters:** Converts "couldn't reproduce on the bench" into "here are the last 50
events before it froze."

**Verify:** Trigger a known fault, reconnect, confirm `GET LOG` shows the lead-up and the
boot dump prints after a WDT reset.

---

### 6. Post-flash verify and known-good rollback

**Problem:** A bad flash bricks the head unit in the car. The upload path
(`utility/console_firmware_tool.py`, documented in `RELEASING.md`) was not observed to read
back and verify the written image.

**Approach:** After flashing, read back a CRC (or the version/build bytes) and confirm it
matches the source HEX before jumping to the app. Investigate keeping a known-good image to
roll back to if verification fails. Surface a clear pass/fail to the operator.

**Verify:** Corrupt a byte in a test image and confirm the tool refuses to start the app and
reports a mismatch.

---

## Tier 4 — Maintainability (slower burn, larger effort)

### 7. Split `bmbt.c` and make menu dispatch data-driven

**Problem:** `firmware/application/ui/bmbt.c` is 4,124 lines mixing UI rendering, menu
navigation, and the telephone submenu. The action dispatch is a long `if/else` chain where
each item hard-codes both its forward action and its toggle-back behavior — that chain is
exactly where the Dashboard "cancels out" foot-gun lives.

**Approach:** Replace the dispatch chain with a table mapping `menu index → handler`, which
removes the hand-written toggle-back logic, then extract the telephone submenu and the
menu-dispatch table into separate translation units. Do this *after* Tier 1 #2 so behavior
is correct before it is restructured, and lean on the Tier 2 #3 state-machine tests to prove
no behavior changed.

**Verify:** Tests green, manual menu walk-through unchanged, file split compiles and links.

---

### 8. Thin HAL over the two Bluetooth stacks

**Problem:** `firmware/application/lib/bt/bt_bc127.c` (2,396 lines) and `bt_bm83.c`
(1,750 lines) are parallel implementations. Recent pairing/ACL-disconnect fixes had to touch
this seam, which is the classic "fixed one stack, forgot the other" divergence risk.

**Approach:** Define a thin common interface for the operations the application actually uses
(pairing, connect/disconnect, playback control, device list) and route both stacks through
it, so bug fixes and features are written once.

**Verify:** Both BC127 and BM83 boards still pair, connect, stream, and report device names
correctly; the recent ACL-disconnect / device-index fixes still hold on both.

---

## Suggested sequencing

1. **#1 (watchdog)** and **#2 (menu idempotency guard)** — small, self-contained, immediate
   payoff. Do #2 under systematic-debugging with the hardware log confirming the failure
   mode first.
2. **#3 + #4 (host tests + compile CI)** — the investment that stops you re-fixing the same
   classes of bug.
3. **#5 + #6 (ring-buffer diagnostics + flash verify)** — make field issues debuggable and
   flashing safe.
4. **#7 + #8 (bmbt split, BT HAL)** — structural cleanup, lower urgency, do after tests exist
   so refactors are safe.

## Conventions for whoever picks this up

- Match surrounding code style; this is a C codebase with existing idioms.
- Commit messages in this repo follow `[TAG] firmware: Summary` with bullet details
  (see `git log`). Tags seen: `[IMP]`, `[FIX]`.
- Bump `mappings.h:116-118` and add an `upgrade.c` migration block if EEPROM layout changes
  (see `RELEASING.md`).
- Don't claim a fix works without the verification step for that item actually passing.
