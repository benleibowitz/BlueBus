# BlueBus Bug Inventory

A living catalogue of **concrete defects** in the firmware, to be worked through
holistically over time. This complements `IMPROVEMENTS.md` (which is a leverage-ranked
backlog of larger *initiatives* — watchdog, host tests, CI, refactors). Where a bug is
already covered by an IMPROVEMENTS item, it's cross-referenced rather than duplicated.

## How to read this

Each entry has a **confidence** tag:

- **[CONFIRMED-IN-CODE]** — the defect is visible in the source; behaviour is wrong by
  inspection. Safe to fix under test.
- **[HYPOTHESIS]** — strongly suspected from code + symptoms, but needs a hardware repro
  / debug-UART capture to confirm the exact branch before fixing. Treat under
  `superpowers:systematic-debugging` — do not fix blind.

Every entry lists: symptom, evidence (`file:line`), why it matters, and how to confirm.
All line numbers are as of the audit on 2026-06-13/14 against `master` — re-verify before
editing, the files are large and shift.

Severity: **S1** safety/loss-of-core-function · **S2** intermittent loss of a feature ·
**S3** diagnostics/robustness · **S4** minor/cosmetic.

---

## Tier A — Reliability: the "intermittent weirdness in a car" cluster

These share a root theme: **IBus frames (especially the CDC keep-alive) get silently
dropped under bus load**, on both the TX and RX sides. They are the most likely cause of
the reported "next/prev sometimes stops working."

### A1. [HYPOTHESIS · S2] Steering-wheel / radio next-prev intermittently dead

**Symptom:** Every so often the wheel prev/next stop working; sometimes the radio
prev/next stop too. Self-recovers after a while.

**Mechanism (from prior session analysis):** Track next/prev depend on BlueBus remaining
the radio's *active CD changer*. In BMBT/MID-BMBT UI mode **both** the wheel and radio
buttons route through `RAD→CDC CHANGE_TRACK` — a single common path. In CD53 mode the
wheel comes in separately as an `MFL→TEL` event (`ui/cd53.c:606-627`,
`IBUS_MFL_BTN_EVENT_NEXT_REL`/`PREV_REL`), so wheel and radio can fail independently.
If a CDC poll-response/announce frame is dropped (see A2/A3/A6), the radio drops the
changer and all of its next/prev go dead until the announce timer re-registers it
(`HandlerTimerIBusCDCAnnounce`, `handler/handler_ibus.c:1995`).

**Confirm:** `SET LOG IBUS ON`, capture debug UART, reproduce. Look for
`TX Buffer Overflow`, `ERR_RTX[3]`, `ERR_COL`, `ERR_TMO`, or UART `OERR` firing right
before the buttons die. Whichever fires points at A2/A3/A6 respectively. Also note which
UI mode is in use and whether wheel-only or both-die.

**Discriminating question (still open):** when the wheel dies, does the radio's next/prev
still work at that moment, or do both die together?

---

### A2. [CONFIRMED-IN-CODE · S2] TX ring buffer silently drops frames when full

**Evidence:** `lib/ibus.c:1226-1229` — when the 24-slot TX ring
(`IBUS_TX_BUFFER_SIZE = 24`, `ibus.h:653`) is full, `IBusSendCommandInternal` logs
`TX Buffer Overflow` and `return`s. The frame is discarded with **no retry and no
caller notification**.

**Why it matters:** Bursty UI traffic (menu redraws, device lists, status text) plus the
periodic LM I/O battery-voltage poll (added in 1.4.33, runs even when comfort lighting is
off) can fill 24 slots. If the dropped frame is a CDC poll-response/announce, you get A1.

**Confirm / fix direction:** Count how deep the queue actually gets under menu navigation
(instrument `usedSlots`). Options: enlarge buffer, coalesce/throttle low-priority UI
frames, or make critical CDC frames priority + never-drop. Do under test.

---

### A3. [CONFIRMED-IN-CODE · S2] TX retransmit gives up silently after 3 tries

**Evidence:** `lib/ibus.c:1172-1186`. Single-wire loopback verify: if a sent frame isn't
read back within `IBUS_TX_LOOPBACK_TIMEOUT`, it retries up to `IBUS_TX_MAX_RETRIES = 3`
(`ibus.h:664,667`), then **abandons the frame** (`txBufferReadbackIdx = txBufferReadIdx;
txRetries = 0`) with only an `ERR_RTX` log.

**Why it matters:** Under sustained bus contention (collisions), a CDC response can be
dropped entirely → A1. The retry cap is reasonable; the silent abandonment of a
*critical* frame is the problem.

**Confirm:** `ERR_RTX[3]` in the log immediately before a button failure.

---

### A4. [CONFIRMED-IN-CODE · S2] High-priority TX insert can clobber the in-flight frame

**Evidence:** `lib/ibus.c:1254-1267`. A high-priority message decrements
`txBufferReadIdx` **and** `txBufferReadbackIdx` to the new slot and writes there. This:
1. Abandons loopback verification of whatever frame `txBufferReadbackIdx` was tracking.
2. Does not reset `txRetries`, corrupting retry accounting for the next frame.
3. The buffer-full guard (`usedSlots`, line 1219-1226) is computed from
   `write/readIdx` *before* the decrement, so the priority path can move `readIdx` into a
   slot whose contents are still pending → frame loss/overwrite.

**Why it matters:** A priority frame issued while another frame is mid-send/awaiting
verify can silently destroy the earlier frame. Rare but exactly the kind of timing-
dependent loss behind A1.

**Confirm:** Hard to trigger on demand; review + a targeted host unit test of the ring
buffer state machine (ties into IMPROVEMENTS #3) is the right path.

---

### A5. [CONFIRMED-IN-CODE · S3] Preemptive CDC status only sent in BMBT/MID-BMBT modes

**Evidence:** `handler/handler_ibus.c:2026-2037` (`HandlerTimerIBusCDCSendStatus`) gates
the proactive status broadcast on `uiMode == CONFIG_UI_BMBT || CONFIG_UI_MID_BMBT`.
CD53 / MID-only installs don't get the preemptive keep-alive and lean entirely on the
announce-on-poll-timeout path (`HandlerTimerIBusCDCAnnounce`, line 1995).

**Why it matters:** Asymmetric robustness — CD53/MID users are more exposed to A1 when a
poll cycle is missed. May be intentional, but worth confirming it's not an oversight.

---

### A6. [CONFIRMED-IN-CODE · S2/S3] UART RX overflow (OERR) loses frames + buggy flag bookkeeping

**Evidence:** `lib/uart.c:158-214` (RX ISR).
- On hardware overflow (OERR), in-FIFO bytes are lost and the in-flight IBus frame is
  corrupted → checksum fail → frame dropped (RX-side analogue of A2/A3, feeds A1).
- **Flag toggling bug:** `uart->rxError ^= UART_ERR_OERR` (line 172) and
  `uart->rxError ^= UART_ERR_GERR` (line 178) use XOR to "set" a software error flag.
  If the same error occurs twice before `UARTReportErrors` clears `rxError`
  (`uart.c:218-240`), the bit cancels out and the error is under-reported. Note FERR/PERR
  correctly use `|=` (lines 185,188) — the inconsistency confirms `^=` is a mistake.
- **Fragile HW-bit clear:** `uart->registers->uxsta ^= 0x2` (lines 173,182) toggles the
  OERR hardware bit instead of `&= ~0x2`. Works only because they checked it's set;
  brittle idiom.

**Why it matters:** OERR under load both loses real data and mis-reports the diagnostics
you'd use to chase A1.

**Confirm:** `UART OERR` / `GERR` in the log under heavy bus traffic.

---

### A7. [CONFIRMED-IN-CODE · S3] RX char queue silently discards bytes when full

**Evidence:** `lib/char_queue.c:37-47` — `CharQueueAdd` drops the byte if
`size >= CHAR_QUEUE_SIZE`. Called from the RX ISR (`uart.c:175`).

**Why it matters:** If the main loop falls behind draining the RX queue, dropped bytes
corrupt the current frame → checksum fail → frame lost. Another contributor to A1. Also a
**possible non-atomic size race**: `CharQueueGetSize` reads both cursors while the ISR
advances `writeCursor`; worth auditing for a transient wrong-size read.

---

## Tier B — Input / UI state machines

### B1. [CONFIRMED-IN-CODE · S2] Menu select double-fire / lost-click

Already documented in detail — see **IMPROVEMENTS.md #2** (`bmbt.c:3384-3393`, the
synthesized-release timer, `BMBT_MENU_SELECT_TIMER_INT`). Listed here for completeness as
a tracked input bug. Two failure modes (double-fire vs lost-click); confirm which on the
IBUS log before fixing. Do under `superpowers:systematic-debugging`.

### B2. [HYPOTHESIS · S3] `seekMode` / CDC seek state can get stuck

**Evidence:** `handler/handler_ibus.c:484-527` toggles `context->seekMode`
(REV/FWD/NONE) on press/hold/release. If a release frame is dropped (A2/A6), the state can
latch and subsequent track changes misbehave.

**Confirm:** Reproduce a dropped seek-release in the log and observe whether the next
press is interpreted correctly. Candidate for the same idempotent press/release helper
proposed in IMPROVEMENTS #2.

### B3. [HYPOTHESIS · S2] First wheel/radio next-prev after entering the car is lost

**Symptom (user-reported):** On first getting in the car, the first steering-wheel
next/prev press often does nothing; every press after that works. "Priming" the unit with
one throwaway press makes it behave.

**Mechanism:** Track-change is gated on the unit already being in active-playback mode,
and the *same source-select / `START_PLAYING` event that activates the unit* is what the
radio sends around the time of first interaction. If the first `CHANGE_TRACK` arrives
before activation has been applied, it's silently dropped:
- **CD53:** `ui/cd53.c:226-241` — `CD53HandleUIButtonsNextPrev` only forwards to BT when
  `context->mode == CD53_MODE_ACTIVE`; otherwise nothing happens.
- **BMBT:** `ui/bmbt.c:3137-3147` — `CHANGE_TRACK` only forwards when
  `context->status.videoSource == BMBT_VIDEO_SOURCE_INTERNAL`. The `START_PLAYING` branch
  just above (`bmbt.c:3125-3136`) is what sets `videoSource = INTERNAL` /
  `playerMode = ACTIVE`. A first press racing ahead of that branch is dropped.

A secondary contributor: even once active, the BT side (AVRCP) may not be connected/
playing yet on cold start, so an early `BTCommandPlaybackTrackNext` goes nowhere.

**Distinct from A1:** this is a deterministic *cold-start / first-press* race, not the
intermittent mid-drive frame-loss of A1. Different cause, different fix.

**Confirm:** IBUS log on entering the car — does the first `CHANGE_TRACK` arrive while
mode != ACTIVE (CD53) / videoSource != INTERNAL (BMBT), or while AVRCP is not yet
connected? That decides UI-state-race vs BT-not-ready.

**Fix direction (do not fix blind):** if a `CHANGE_TRACK` arrives while not-yet-active,
either apply activation and then forward the command, or ensure the unit marks itself
active as soon as it is the radio's selected source — rather than dropping the event.

### B4. [CONFIRMED-IN-CODE · S2 · FIXED] Version-string buffer overflow in About menu

`ConfigGetFirmwareVersionString()` (`lib/config.c`) wrote with `snprintf(version, 9, ...)`,
but the single-line About menu passed a **6-byte** buffer
(`ui/menu/menu_singleline.c:846`, `char firmwareVersion[6]`). For the current version
`"1.4.34"` (7 bytes incl. NUL) that is a **1-byte stack overflow today**, and it would grow
with a two-digit-or-longer tail. Root cause: the `snprintf` size and the caller buffer
sizes had **drifted apart** — three CLI callers and the BMBT caller used `[9]`, this one
used `[6]`, and the format function assumed `9`.

**Fix (applied, unverified — needs an MPLAB X build):** introduced a single source of truth
`CONFIG_FIRMWARE_VERSION_STRING_SIZE` (`lib/config.h`); `ConfigGetFirmwareVersionString()`
and all five callers (cli.c ×3, bmbt.c, menu_singleline.c) now use it. Shipped together
with the personal-fork version tag (`FIRMWARE_FORK_TAG`), which is why the size grew to 16.
This is exactly the class of defect the `firmware-reviewer` agent is set up to catch
(buffer/`snprintf`-size drift).

---

## Tier C — Recently "fixed" areas to re-verify (regression risk)

These were addressed in 1.4.33 / recent commits; flagged for a confirming pass since the
fixes were symptom-level and there are no regression tests yet (IMPROVEMENTS #3).

- **C1 [S3]** Volume lowering when in reverse — "Fix to hopefully address" (commit
  c156db2 wording suggests it was not fully confirmed). Re-verify on hardware.
- **C2 [S3]** Auto-locks for E83/E85/E86 — "Attempt to fix" (c156db2). Confirm.
- **C3 [S3]** MID not responding to track changes (c156db2). Confirm still holds.
- **C4 [S3]** Temperature display for BMBT/Nav UI (c156db2). Confirm.
- **C5 [S3]** PDC BCD decode (1.4.33) — was a real shipped bug; prime candidate for a host
  unit test (IMPROVEMENTS #3) to lock it down.
- **C6 [S3]** BT pairing / IBus TX overflow on re-wiring device menu (adc3c97) — directly
  related to A2; verify the menu no longer bursts the TX queue.

---

## Tier D — Lower-level / smaller

- **D1 [S4]** Stale `@TODO`s left in hot paths: `lib/ibus.c:423` ("Refactor this"),
  `lib/ibus.c:2283` (hard-coded `14` for older UI — magic constant, "come up with a better
  solution"). Low risk but flagged.
- **D2 [S4]** `lib/bt/bt_bm83.c:40,63,94` — function docs are literal `TODO`; the BM83
  stack is less documented than BC127 (ties into IMPROVEMENTS #8, HAL unification).

---

## Suggested triage order

1. **Confirm A1 on hardware** (one debug-UART capture decides which of A2/A3/A4/A6/A7 is
   the dominant frame-loss path). This is the highest-value single action.
2. **A6 flag-toggling fix** (`^=` → `|=`) — trivial, and it un-blinds the diagnostics you
   need for everything else in Tier A.
3. **A2/A3 + A7** under host unit tests of the ring buffer / queue (pairs with
   IMPROVEMENTS #3) so the fix is provable and doesn't regress.
4. **A4** ring-buffer priority race — review + test.
5. **B1/B2** input idempotency, then the **Tier C** confirmation pass.

## Conventions

- Match surrounding C style and existing idioms.
- Fix root cause, not symptom (`superpowers:systematic-debugging`); add a failing
  host test first where feasible (`superpowers:test-driven-development`).
- Commit format: `[FIX] firmware: Summary` + bullet details (repo convention).
- Update this file's confidence tags as items are confirmed/fixed; link the commit.
