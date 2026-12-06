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

## Hardware probe — 2026-07-07 (bench, USB console, read-only)

Live `GET`/`VERSION` capture off the user's unit. Facts that constrain the hypotheses below:

- **Device firmware: `1.4.33`** (Serial 8852, HW rev 2, VIN DN88662). The source tree is
  **1.4.34** — so the tree-only fixes (B4 version-string overflow, `FIRMWARE_FORK_TAG`) are
  **not on this device**, and all `file:line` refs below are 1.4.34 numbering; expect small
  offsets vs. what's actually running.
- **`GET UI` → Navigation (`CONFIG_UI_BMBT`).** Confirms the unit runs the **BMBT** paths.
  So for B3/B5, wheel + radio next/prev share the single `RAD→CDC CHANGE_TRACK` path — they
  fail *together*, matching the user's "both dead at startup" report.
- **`GET ERR` → all trap counts 0, BC127 boot failures 0, last unexpected reset = `External
  (MCLR)`.** Caveat on scope: the trap counters (`cli.c:555-560`) are cumulative, so zero =
  no trap-type reset ever. But "Last Unexpected Reset Reason" is a **single last-value byte**
  (`ConfigGetSetting(CONFIG_POR_REASON)`, `cli.c:562`) and **watchdog/brown-out live only
  there, not in the trap counts** — this bench boot set it to MCLR, overwriting any prior
  value. So this does **not** rule out an in-car watchdog/brown-out during a B5 event. It
  does say: no trap-type crash on record, and the most recent reset was a normal MCLR.
- **`GET IBUS` produced `ERR_RTX[1]/[2]`** on the bench. `ERR_RTX` is `LogRaw` (unconditional,
  `lib/ibus.c:1180`), **not** gated by `SET LOG IBUS` — so seeing it is not evidence logging
  is on. On the single-wire I-Bus the TH3122 hears its own TX, so ERR_RTX means readback
  failed; on this **USB-only bench with no live bus** (GET IBUS got no GT/RAD identity
  replies) that is **ambiguous** — likely just an unpowered/undriven bus, not proof of the
  in-car A1 failure. Confirms the A3 retransmit path is live and observable; real A1/B3
  diagnosis still needs an **in-car capture with the bus live**.

### In-car capture — 2026-07-07 (`~/bluebus-capture-20260707-111348.log`, IBUS+UI+SYS logging)

- **B5 partially root-caused** → see B5. A monitor-control frame `… 4F 12/11` forces
  `displayMode = OFF`, which silently gates off both menu-select handling and the menu
  auto-recovery timer; `START_PLAYING` (source cycle) restores it. A second `4F 12` after the
  first cycle explains "sometimes twice." State hang confirmed (`GET ERR` = MCLR mid-freeze,
  no reboot). **But** the user runs CarPlay on a Carphonics TV module, so those `4F` frames
  are *legitimate* (TV really is active) — the open question is why the BlueBus menu is
  clickable while TV is active. A self-heal fix was tried and **reverted** (could draw over
  CarPlay).
- **Tier A exonerated for B3 & B5**: whole capture had **0 `ERR_RTX` / `TX Buffer Overflow` /
  `OERR`** (1 `ERR_COL`), and the CDC keepalive stayed healthy throughout. The intermittent
  menu/track bugs are **not** the frame-loss cluster. (Tier A may still matter for true
  mid-drive A1, not yet reproduced.)
- **B3 not reproduced** → see B3. Wheel→RAD→CDC forwarded 1:1 (7/7); any felt dead-press is
  downstream (AVRCP), needs a `SET LOG BT ON` cold-start capture.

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

**Breadcrumb ADDED 2026-07-10** (`fix/a6-b6-frameloss-breadcrumbs`): every TX overflow now
increments an EEPROM counter (`0xA7`, saturating) shown as `IBus TX Overflows` in `GET ERR`,
cleared by `RESET IBUS` — so mid-drive frame loss is visible after the fact, laptop-free.
The drop behavior itself is unchanged (real fix still needs the host-test harness).

**Partial mitigation 2026-12-06 (`1.4.43-bl16`, upstream `71f6c03`):** `IBUS_TX_BUFFER_SIZE`
24 → 32. Frames are still dropped silently once all 32 fill. The `IBus TX Overflows` counter
survives a flash, so readings from before and after `-bl16` are not comparable — `RESET IBUS`
after flashing to get a clean baseline.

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

**Breadcrumb ADDED 2026-07-10** (`fix/a6-b6-frameloss-breadcrumbs`): the abandonment branch —
which was previously **fully silent** (the last `ERR_RTX` log fires on the retry *before* the
give-up) — now logs `IBus: ERR_ABD` and increments an EEPROM counter (`0xA8`, saturating)
shown as `IBus TX Abandons` in `GET ERR`, cleared by `RESET IBUS`. The abandon behavior itself
is unchanged.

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

### A6. [CONFIRMED-IN-CODE · S2/S3 · FLAG FIX APPLIED 2026-07-10] UART RX overflow (OERR) loses frames + buggy flag bookkeeping

> **Flag-bookkeeping half FIXED 2026-07-10** (`fix/a6-b6-frameloss-breadcrumbs`): `rxError ^=`
> → `|=` for OERR/GERR and `uxsta ^= 0x2` → `&= ~0x2` (both sites) in `lib/uart.c`. The
> *frame-loss-under-overflow* half (OERR dropping bytes at all) is inherent hardware behavior
> mitigated only by the Tier A throughput work — still open.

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

### B3. [FIX VERIFIED IN CAR · 2026-07-08 · S2] Media transport (play/pause + first next/prev) dead while CarPlay owns the display — reactivation branch steals the first press

> **✅ VERIFIED (2026-07-08):** flashed as 1.4.34-bl2, confirmed working in the car.
> Both halves re-gate transport on *audio* ownership (`cdChangerFunction != IBUS_CDC_FUNC_NOT_PLAYING`)
> instead of *display* ownership:
> - **play/pause:** new block at top of `BMBTIBusBMBTButtonPress` (`ui/bmbt.c:3000-3009`),
>   negated-guarded (`!(playerMode==ACTIVE && videoSource==INTERNAL)`) so the in-ACTIVE
>   handler can't also fire — no double toggle.
> - **next/prev:** new FIRST branch in `BMBTIBusCDChangerStatus` (`ui/bmbt.c:3142-3161`),
>   handling `CHANGE_TRACK` before the reactivation branch → first tap skips, display stays
>   on CarPlay. Old `videoSource==INTERNAL`-gated track branch removed.

**Symptom (user-reported):** When BlueBus owns the *audio* but CarPlay/TV owns the *display*
(the user's normal state — CarPlay on the nav screen via the Carphonics VM), media control is
dead:
- **play/pause won't work at all**,
- **next/prev doesn't work on the *first* tap, but works on the 2nd+ tap**,
- **after that 2nd next/prev tap, play/pause starts working too.**
Most visible at car start and after toggling BlueBus→CarPlay. Distinct from A1 (mid-drive
frame-loss) and B5 (menu clicks — fixed/verified).

**Root cause — CONFIRMED from capture `bluebus-capture-20260708-100008.log`** (SET LOG
IBUS+BT+UI, BlueBus→CarPlay switch, reproduced live). Two independent gates, both keyed on
**display** ownership when they should key on **audio** ownership. *(Line numbers below are
**pre-fix**; the reactivation branch is now at `:3179-3202` and the old track branch was
removed — see the fix note at the top of B3 for current locations.)*

1. **play/pause** (`ui/bmbt.c:2993` + `:2999`) sits inside `if (playerMode == BMBT_MODE_ACTIVE)`
   *and* requires `videoSource == BMBT_VIDEO_SOURCE_INTERNAL`. While CarPlay owns the display,
   `playerMode == INACTIVE` and `videoSource == EXTERNAL`, so the toggle never fires.
   *(Capture: PLAYPAUSE @620006 → zero BT activity.)*

2. **next/prev** — the real subtlety. `BMBTIBusCDChangerStatus` (`ui/bmbt.c:3121`) is an
   else-if chain. The **reactivation branch** (`:3142-3165`) fires when
   `cdChangerFunction == IBUS_CDC_FUNC_PLAYING && playerMode == INACTIVE` — which is exactly
   the CarPlay state (BlueBus owns audio, `cdChangerFunction` stays `PLAYING`/0x09, but
   `playerMode == INACTIVE`). So the **first `CHANGE_TRACK` is consumed by reactivation**: it
   sets `playerMode = ACTIVE`, `videoSource = INTERNAL`, and **writes the BlueBus menu to the
   GT** (`BMBTTriggerWriteMenu`) — but **does not change the track**. Only the **second**
   `CHANGE_TRACK` (now `playerMode == ACTIVE`) falls through to the real track branch
   (`:3166-3176`) and forwards to BT.

**Proof (redraw signature on the bus):** every first `CHANGE_TRACK` (`68 05 18 38 0A 00`)
after a switch is immediately followed by a full menu write to the GT — `68 .. 3B 21 61 ..`
frames for `Main Menu` / `Dashboard` / `Devices` / `Settings` (t=573233-573285 and
t=637177-637229). That is the `BMBTTriggerWriteMenu` fingerprint = reactivation branch,
**no** BT skip. The *second* tap (@661825) produces a BT AVRCP change and **only** small
`3B A5 62` now-playing updates — **no `3B 21 61` menu write** = the real track branch. So the
first tap always reactivates, the second always skips. (This corrects an earlier theory that
`videoSource` alone was the gate, and a summary note that `cdChangerFunction` was the
discriminator — it is *constant* `PLAYING` throughout, which is why it is the right *fix*
signal but not the working/dead *discriminator*.)

**Nasty side effect:** the reactivation redraw tries to paint the BlueBus menu over CarPlay
(it asserts `videoSource = INTERNAL` and writes the GT menu). The user does **not** want the
display yanked back to BlueBus when they skip a track while looking at CarPlay maps.

**Discriminator between the two switches in the capture** (why one switch felt like it
"worked"): only a **GT-sourced** `4F` monitor-control frame flips `context->status.videoSource`
EXTERNAL (VM-sourced `4F` is ignored since the B5 fix). Switch-1 (t=540226) saw only a
VM-sourced `4F`, switch-2 (t=590507) saw a **GT-sourced** `4F 12`. But this only changes
whether play/pause and the track *branch* are gated — the **first-tap-reactivation is present
in both** (redraw signature confirms it), so it is the dominant, always-present half of the bug.

**Why `cdChangerFunction` is the correct fix signal:** it is set only by the RAD's CDC
commands (`lib/ibus.c:762-769`): `START→PLAYING(0x09)`, `PAUSE→PAUSE(0x0C)`,
`STOP→NOT_PLAYING(0x02)`. `PLAYING`/`PAUSE` ⇒ the radio has the CDC (BlueBus) selected as its
audio source; `NOT_PLAYING` ⇒ deselected. So gating transport on
`cdChangerFunction == PLAYING (|| PAUSE)` forwards to BT exactly when BlueBus owns the audio
and stays silent when the radio is on FM/Tape/etc. — which is the safety the earlier note
worried about.

**Fix direction (decouple transport from display; DO NOT yank the display):**
- **play/pause:** forward `BTCommandPlaybackToggle` when BlueBus owns the audio
  (`cdChangerFunction == PLAYING`/`PAUSE`), independent of `playerMode`/`videoSource`. Take
  care not to double-toggle with the existing in-`ACTIVE` handler, and not to disturb the
  TEL/call handling that shares this function.
- **next/prev:** forward the track skip to BT whenever `cdChangerFunction == PLAYING`, and
  **do not** let a `CHANGE_TRACK` fall into the reactivation branch (handle `CHANGE_TRACK`
  before / independently of reactivation, or suppress reactivation's menu redraw when the
  display is externally owned) — so the first tap skips a track and the screen stays on CarPlay.

**Open item (does not block the fix):** what sets `playerMode = INACTIVE` on the switch into
CarPlay is not pinned to a single line (the GT `4F` handler `BMBTIBusMonitorStatus` doesn't
obviously touch it) — but the fix above does not depend on it, since it keys on
`cdChangerFunction`, not `playerMode`. For reference (pre-CarPlay CD53 path): `ui/cd53.c:228,
252, 271` gate forward-to-BT on `mode == CD53_MODE_ACTIVE`; not exercised here (UI = BMBT).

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

### B5. [FIX VERIFIED IN CAR · 2026-07-07 · S2] BMBT menu clicks dead after toggling out of CarPlay (Carphonics VM desyncs `displayMode`)

> **✅ VERIFIED (2026-07-07):** built (1.4.34-bl1) + flashed + tested in the car — menu
> clicking (Dashboard/Settings/Devices) now works after toggling out of CarPlay. Ready to
> merge `fix/b5-carplay-displaymode` → `master`. Details below.

> **⚠️ 2026-07-07 update — critical context + a reverted fix.** This user runs BlueBus
> alongside **Apple CarPlay via a Carphonics TV module** and is **in TV/video mode most of
> the time** (CarPlay on the nav screen). So the `4F` monitor-control frames that drive
> `displayMode = OFF` are **legitimate** (CarPlay really is the active video source) — *not*
> the "routine GT chatter" an earlier draft assumed. A fix that force-re-asserted
> `displayMode = ON` on any menu-select was **implemented and then REVERTED** because it could
> draw the BlueBus menu **over CarPlay**. See the fix section below. The displayMode mechanism
> is real; *why the BlueBus menu is visible/clickable while the firmware thinks TV is active*
> is **not yet understood** and needs another capture + the video-routing facts.

**Symptom (user-reported):** While navigating the BlueBus graphical menu (Devices /
Dashboard / Settings), knob-clicks stop registering entirely. Workaround: cycle the audio
source (Mode → Tape → FM → BlueBus), **sometimes twice**, and clicks work again.

**Confirmed a state hang, not a reset** (in-car trace `bluebus-capture-20260707-111348.log`):
`GET ERR` during the freeze returned `External (MCLR)`, the display never rebooted, and the
CDC poll/response keepalive (`68 03 18 01` → `18 04 68 02 00 [SELF]`) ran healthy straight
through. Also **exonerates Tier A** for this bug: 0 `ERR_RTX` / `TX Buffer Overflow` / `OERR`
in the whole capture (1 `ERR_COL`). Not frame-loss.

**Root cause (observed in the trace):** the GT periodically emits a monitor-control frame
`… 4F 12` (`IBUS_CMD_GT_MONITOR_CONTROL = 0x4F`, `lib/ibus.c:368-370`; DB1 low-nibble = 2).
`BMBTIBusMonitorStatus` treats that as "external video selected" and sets
`displayMode = BMBT_DISPLAY_OFF` (`bmbt.c:3314-3315` TV branch or `3329-3331` nibble-2 branch;
only runs while `playerMode == ACTIVE`, `3311`). With `displayMode == OFF`, **two things gate
off at once**:
1. `BMBTIBusMenuSelect` drops every release — the whole action block is under
   `if (displayMode == BMBT_DISPLAY_ON)` (`bmbt.c:3394`). The knob select frames still arrive
   on the bus (`3B 06 68 31 61 00 40 …`) but produce no menu redraw.
2. The auto-recovery timer `BMBTTimerMenuWrite` is also gated on `displayMode == ON`
   (`bmbt.c:4009-4010`), so `context->menu` never re-initialises either. The menu text stays
   on the GT (it holds the last write), so the user sees a live menu that ignores clicks.

The DB1 low-nibble is the video source (`lib/ibus.h:108-110`): `0 = NAV_GT`, `1 = TV`,
`2 = VM_GT`. **Both** frames this GT emits drive `displayMode` OFF — `4F 12` (nibble 2 =
VM_GT) via the nibble-2 branch (`bmbt.c:3375-3377`), and the paired `4F 11` (nibble 1 = TV)
via the TV branch (`bmbt.c:3360-3362`, which also returns). Nothing in the normal path turns
`displayMode` back **on** for these; only `START_PLAYING` (`bmbt.c:3133`) or a `DST == JNAV`
monitor frame (`bmbt.c:3367-3374`) does — which is why the **source cycle** recovers it.

**Why "sometimes twice" (this is the clincher, straight from the log):**
| t (ms)  | event                               | effect            |
|---------|-------------------------------------|-------------------|
| 130867  | `3B 04 F0 4F 12`                    | displayMode → OFF → freeze begins |
| 134680–255457 | ~20 knob selects (idx0/1/2)   | **no reaction** (no redraw) |
| 232775  | `START_PLAYING` (1st source cycle)  | displayMode → ON  |
| **244211** | `3B 04 F0 4F 12` **after** the START | **displayMode → OFF again** |
| 246262  | knob select                          | still dead        |
| 258445  | `START_PLAYING` (2nd source cycle)  | displayMode → ON  |
| 261066+ | knob selects                         | **work** (redraw ~147 ms later) — no `4F 12` intervened |

So the first cycle *did* re-enable clicks momentarily, but a spurious `4F 12` knocked
`displayMode` back OFF before the user clicked; the second cycle happened to have a clean
window. That non-determinism is exactly the "once or twice."

**The `4F` frames are legitimate (CarPlay), not chatter.** In the trace the monitor-control
frames break down as (DB1 low-nibble = video source, `ibus.h:108-110`):
- `… F0 4F 12` (VM_GT) and `… F0 4F 11` (TV) — from GT (`3B`) **and from `0xED`** (suspected
  Carphonics TV module) — each drives `displayMode = OFF`. With CarPlay as a real TV source,
  these are correct reports, not spurious.
- `3B 05 BB 4F 02` — **DST = JNAV (`0xBB`)** → the one branch that sets `displayMode = ON`
  (`bmbt.c:3367-3374`). Seen once at t=95594, i.e. during initial source-select, **not**
  during the freeze→recovery.

**Setup (user, 2026-07-07):** BlueBus runs alongside **Apple CarPlay on a Carphonics Video
Module** (I-Bus device `0xED = IBUS_DEVICE_VM`). The user toggles CarPlay on/off with the
radio **"telephone" button** (BMBT button `0x08/0x88`, seen as `F0 04 FF 48 08/88`). When
clicks are dead, the user has toggled **TV mode OFF** and the **BlueBus menu (Dashboard/
Devices/Settings) is what's physically on screen**.

**The toggle ↔ `4F` correlation (from the trace):** every TEL press is immediately followed by
monitor-control `4F` frames from the GT (`3B`) and/or VM (`0xED`), and they **always assert
TV/VM (nibble 1/2), in *both* toggle directions** — there is **no** NAV_GT (`4F 10`) frame and
**no** `0x45` screen-mode frame at the toggle points, and DB2 is constant `0x11`:

| TEL press (t) | `4F` after            | user-visible result |
|---------------|-----------------------|---------------------|
| 130856        | GT `4F 12`, VM `4F 11`| (toggling)          |
| 150427        | VM `4F 12`            | (toggling)          |
| 244200        | GT `4F 12`, VM `4F 11`| (toggling)          |

So when the user presses TEL to turn CarPlay **off** and show BlueBus, the VM **still** fires a
`4F` that `BMBTIBusMonitorStatus` reads as "external video active → `displayMode = OFF`"
(`bmbt.c:3360-3362`/`3375-3377`). **BlueBus disables its own UI at the exact moment it should
enable it.** Nothing (no NAV_GT frame, no JNAV frame) ever restores `displayMode = ON`, so
clicks stay dead until `START_PLAYING` (source cycle) overrides it.

**Option A (heal `displayMode` on menu-select) — CONFIRMED UNSAFE, permanently ruled out.**
The user has **no touchscreen** and drives CarPlay with the **same physical knob** (rotate =
move between on-screen elements, click = select). So knob use while CarPlay is displayed puts
the *same* `3B .. 68 31 61 ..` menu-select frames on the bus as BlueBus-menu use. BlueBus cannot
distinguish a CarPlay click from a BlueBus-menu click, so any "heal on click" fix would paint
the BlueBus menu over CarPlay mid-use. The reverted self-heal in `BMBTIBusMenuSelect` must not
be re-applied. `ui/bmbt.c` is back to stock.

**What's confirmed:** the failure mechanism (displayMode latched OFF gates the click handler
`3394` and recovery timer `4009-4010`); the TEL↔`4F` correlation; and that neither candidate
"video returned to nav-GT" signal exists (no NAV_GT `4F 10`, no `0x45` frame at toggles, VM
DB2 constant `0x11`).

**CONFIRMED signal (labelled capture `bluebus-capture-20260707-153508.log`, 5/5 toggles):**
the **GT (`0x3B`) emits a `4F 12` monitor-control frame only when switching *to* CarPlay**;
switching *back* to BlueBus produces **no GT frame** — only the VM (`0xED`) heartbeat.

| TEL press (t) | GT `4F 12`? | labelled direction (marker + next action) |
|---------------|-------------|--------------------------------------------|
| 350832        | no (VM only)| → **BlueBus** (then Dashboard click)       |
| 417060        | **yes**     | → **CarPlay** (then knob use)              |
| 467937        | no (VM only)| → **BlueBus** (then click)                 |
| 523271        | **yes**     | → **CarPlay** (then knob)                  |
| 546876        | no (VM only)| → **BlueBus** (then click)                 |

Also confirmed: the knob emits `SELECT` frames in **both** CarPlay and BlueBus (e.g. SELECT i1
at t=310520 during CarPlay), which is why "heal on click" was correctly abandoned.

So the two authoritative facts for a fix:
- **`displayMode = OFF` should be driven only by the GT (`0x3B`) `4F` frame** (CarPlay shown).
  The VM (`0xED`) `4F` frames are the Carphonics module's own heartbeat and must be ignored for
  displayMode — they fire even after the user has switched back to nav-GT, and today they (and
  the GT one) hit `BMBTIBusMonitorStatus` with no source check.
- **Returning to BlueBus has no video-bus signal** — the only event is the **TEL button
  release** (`F0 04 FF 48 88`). Note the existing TEL handler (`bmbt.c:3050-3054`) is gated on
  `videoSource == BMBT_VIDEO_SOURCE_INTERNAL`, so it is **skipped while CarPlay is showing** —
  which is exactly why the return is never handled.

**Prior art in the tree:** BlueBus already has a Carphonics integration — the **DISPLAY button**
(`bmbt.c:3019-3036`) toggles CarPlay via `IBusCommandVMModeSet(CARPHONICS_ENABLE/DISABLE)` and,
on the OFF→ON branch, restores `displayMode`/`videoSource`, resets the menu, and repaints. This
user's hardware toggles CarPlay with the **telephone** button instead, which goes to the radio/VM
directly and bypasses that path — so BlueBus's `displayMode` desyncs. The fix mirrors the
DISPLAY-button restore, driven from the TEL button.

**Fix (APPLIED 2026-07-07, unverified — needs an MPLAB X build + on-hardware capture).**
Two changes, applied directly (user chose no config gate; it's a personal-fork / CarPlay setup):
1. **`lib/ibus.c` `IBusHandleVMMessage`** — removed the `IBUS_CMD_GT_MONITOR_CONTROL` branch so
   the **VM (`0xED`) heartbeat no longer drives `displayMode`/`ibus->videoSource`** (comment left
   in place). The **GT** path (`IBusHandleGTMessage`) remains the authority. This also closes the
   `ibus->videoSource` leak (only reader is `bmbt.c:3314`). No-op for stock installs (their `4F`
   comes from the GT, not a VM).
2. **`ui/bmbt.c` `BMBTIBusBMBTButtonPress`** — on **`IBUS_DEVICE_BMBT_BUTTON_TEL_PRESS` while
   `displayMode == OFF` AND `context->ibus->videoSource == IBUS_VIDEO_SOURCE_VM_GT` AND
   `callStatus == BT_CALL_INACTIVE`** (inside the existing `playerMode == ACTIVE` block), restore
   `displayMode = ON` + `videoSource = INTERNAL`, reset menu, `BMBTSetRADMenuStatus(…OFF)`, and
   repaint (`BMBTTriggerWriteHeader` + `BMBTTriggerWriteMenu`). Keyed on the **press** (not
   release) so the pre-toggle `displayMode` is read before the GT `4F` lands; skips while a call
   is ringing/active. **No `IBusCommandVMModeSet`** — the button already toggled the VM in
   hardware.
   - **The `videoSource == VM_GT` guard is essential (code review catch):** `displayMode == OFF`
     alone also means a *genuine external TV* (`videoSource == TV`, `= 1`) or a DISPLAY-button
     hide — forcing ON there would draw the BlueBus menu over real external video (the earlier
     reverted regression). CarPlay = VM_GT (`= 2`), set by the GT's `4F 12` going in and never
     rewritten coming back (the VM write was removed in change 1), so the guard fires on
     return-from-CarPlay only. Verified 5/5 against the labelled capture (350832/467937/546876
     OFF+VM_GT→restore; 417060/523271 ON→skip). Symbols + brace/paren balance checked; **not yet
     compiled (no XC16 locally) or run**.

**Verify:** MPLAB X build → flash 1.4.34 → in the car, CarPlay → TEL to BlueBus → click a menu
item immediately. Expect: clicks work without a source cycle. With `SET LOG UI/IBUS ON`, the VM
`4F` frames should no longer precede a freeze, and the menu repaints right after the TEL press.
Regression checks: (a) TEL still answers an incoming call while CarPlay is up; (b) going *to*
CarPlay (TEL while BlueBus shown) still hides BlueBus (GT `4F 12` path); (c) the DISPLAY-button
toggle still works.

> **Note on the Capture-1 "sometimes twice" table above:** those `4F 12` at t=130856/244211 were
> **GT** frames — under the confirmed rule they were *real* toggles to CarPlay, not spurious
> re-breaks. That table predates the labelled understanding; the CONFIRMED section is authoritative.

### B6. [CONFIRMED-IN-CODE + REPRODUCED · 2026-07-08 · S2] Comfort-unlock POS_1 locks an already-unlocked car on E38 (unguarded central-lock toggle)

**Symptom (user-reported, E38 / 2001 740i):** the "comfort unlock" feature is unreliable —
sometimes it does nothing, and sometimes, **when the doors are already unlocked, it locks
them** on an ignition cycle. Reproduced by the user: car off + doors unlocked → turn ignition
on, then off → **doors locked**.

**Root cause — CONFIRMED in code + REPRODUCED from capture** (`~/bluebus-capture-20260708-154909.log`,
SET LOG IBUS+SYS). Comfort-unlock has two independent trigger paths in
`HandlerIBusIgnitionStatus` (`handler/handler_ibus.c`), keyed on the `COMFORT UNLOCK` config:

- **POS_0** (`handler_ibus.c:892-909`) fires on **ignition → OFF**, guarded by
  `doorsLocked == 1`. On E38 the "unlock" is `IBusCommandGMDoorCenterLockButton` — a central-lock
  **TOGGLE** (GM1/GM4 have no discrete unlock job; only GM5 has `0x42`/`0x43`). The guard makes it
  safe: it only toggles when the doors are actually locked.
- **POS_1** (`handler_ibus.c:924-943`) fires on the **KL15→KLR** transition (engine-off → key
  position 1), and for E38 fires the **same TOGGLE with NO lock-state guard** (`:931`). So if the
  car is already unlocked when the key lands on position 1, the toggle **locks it**. This is the bug.

**Capture proof:** doors last reported unlocked (`7A 10`, `doorsLocked == 0`) throughout; ignition
went `03` (KL15) → `01` (KLR); the adapter then transmitted the central-lock toggle
`3F 06 00 0C 00 0B 01 3F [SELF]` (job byte `0x0B` = `ZKE3_GM1_JOB_CENTRAL_LOCK`, confirming the
module is **GM1**); GM then reported `7A 20` = **locked**, "Central Locks locked". The auto-lock
path (`HandlerIBusIKESpeedRPMUpdate:1068`) is speed-gated and did not fire (stationary). So the
lock came solely from the unguarded POS_1 toggle.

**"Sometimes does nothing" half:** same path — the single toggle frame is dropped (Tier A
frame-loss) or the car is already in the target state.

**Note on config vs. code:** the user *described* the feature as "unlock when ignition is switched
off" (POS_0 semantics), but the unit is actually configured **POS_1**. POS_1 on E38 is inherently
unsafe (unguarded toggle), so this is partly a misconfiguration.

**Config workaround (no flash) — recommended, given to user 2026-07-08:**
`SET COMFORT UNLOCK POS0` (CLI, persists to EEPROM; `ui/cli.c:814-817`). POS_0 already contains the
`doorsLocked == 1` guard, fires on ignition-off (matching the user's described intent), and will
**not** toggle an already-unlocked car. Verify in-driveway: unlock w/ fob → ign on→off → stays
unlocked; lock w/ fob → ign on→off → unlocks.

**Code fix APPLIED 2026-07-10** (`fix/a6-b6-frameloss-breadcrumbs`): the POS_1 path now carries
the same `context->gmState.doorsLocked == 1` guard as POS_0 (`handler/handler_ibus.c`, POS_1
branch; hazard comment updated). In the reproduced case `doorsLocked` was 0, so the guard would
have suppressed the unwanted lock. Note the unit is configured POS_0 since 2026-07-08, so
in-car verification of the POS_1 guard requires temporarily setting `SET COMFORT UNLOCK POS1`. **Do NOT** substitute the GM5 discrete-unlock job (`IBusCommandGMDoorUnlockHigh`,
job `0x42`) on this car — it is a **GM1** module and `IBusCommandGMDoorUnlockHigh` (`lib/ibus.c:2060-2080`)
sends the GM5 job unconditionally for E38, which is risky on GM1.

**Residual (ties to Tier A):** even guarded, both paths trust the cached `doorsLocked` flag, which
only updates on GM door-status frames (`handler_ibus.c:738-763`). A dropped GM frame → stale flag →
stale-low (won't unlock, "does nothing") or stale-high (could still wrongly toggle→lock). Narrower,
frame-loss-dependent — not the deterministic every-time lock of unguarded POS_1. Full elimination is
the Tier A reliability work.

**Code comments added 2026-07-08** at both paths (`handler_ibus.c` POS_0 guard note + POS_1 hazard
note) cross-referencing this entry.

---

### B7. [RECOVERY FLASHED AS 1.4.40-bl9 · NOT YET VERIFIED IN CAR · 2026-09-05 · S2] All media transport dead after car start; survives ignition cycles; only clear-pairings + re-pair fixes it

**Symptom (user-reported, 2026-07-09):** on starting the car, play/pause and prev/next were
dead **everywhere** — both the CarPlay and BlueBus displays, every press including the first.
Cycling sources (FM → tape → BlueBus), turning the car off and on, and killing/restarting
Apple Music all did nothing. The only cure: clear the iPhone pairing on BlueBus, forget the
Bluetooth device on the iPhone, re-pair.

**Where the failure lives — the BT/AVRCP hop, not the I-Bus.** The I-Bus/UI routing paths are
UI-mode- and source-dependent (see A1, B3) and would not produce an identical dead-everywhere
failure; and re-pairing (which touches nothing on the I-Bus side) fixed it. The presses were
reaching the adapter and dying between the BM83 and the phone. (Unit is HW rev 2 = **BM83**;
`bt.type = UtilsGetBoardVersion()`, `lib/bt.c:34`, `BT_BTM_TYPE_BM83 = BOARD_VERSION_TWO`,
`lib/bt/bt_common.h:19`.)

**Why ignition cycles couldn't fix it:** BlueBus + BM83 run on constant battery power.
Ignition-off only sets not-connectable and disconnects (`handler/handler_ibus.c:880-890`);
the BM83 is powered on once at PIC boot (`handler/handler_bt.c:834`, `BT_EVENT_BOOT`) and is
**never reset or power-cycled in normal operation**. A wedged module state — or a corrupt
pairing record on the phone — rides through every ignition cycle.

**Why re-pairing "fixed" it (three remedies bundled):** on BM83, the Clear Pairings menu
action is `BM83CommandRestore` — MMI factory-restore erasing the module PDL/EEPROM config
(`ui/bmbt.c:3522-3531`, `lib/bt/bt_bm83.c:594-602`). So the fix simultaneously (1) reset the
module state, (2) wiped its pairing list, (3) forced a fresh key exchange with the phone. Any
one could have been the actual cure — which is why the mechanism is still HYPOTHESIS.

**Firmware blind spots — CONFIRMED-IN-CODE.** On the BM83, media transport is fire-and-forget
with no detection and no recovery path for a broken AVRCP channel:

1. `BM83CommandMusicControl` sends `Music_Control` with the link database index **hardcoded to
   `0x00`** and never checks AVRCP state (`lib/bt/bt_bm83.c:306-310`). Every other BM83 command
   uses the tracked `bt->activeDevice.deviceId & 0xF`. The BC127 path, by contrast, guards on
   `avrcpId != 0` and logs `BT: Unable to ... - AVRCP link unopened` (`lib/bt/bt_bc127.c:126-133`).
   The BM83 path has neither the guard nor the log.
2. The BM83's `Command_ACK` events are received but the status byte is **never inspected**
   (`lib/bt/bt_bm83.c:1626-1629`) — a module NAK on a music command is invisible.
3. Reconnect (link-back) requests only the A2DP/HFP profiles (`lib/bt.c:194-198`,
   `BM83_DATA_LINK_BACK_PROFILES_*`). If AVRCP doesn't come up alongside, nothing ever opens
   it — and the intended watchdog `HandlerTimerBTBM83AVRCPPlaybackState` is an **empty stub**
   (`handler/handler_bt.c:1109-1114`: `if (avrcpId != 0) { }`).

**Two candidate mechanisms (identical symptom either way):**

> **H1 OBSERVED LIVE 2026-08-23.** A boot capture caught
> `WARNING: BT: Music Control 05 - AVRCP link unopened` followed by
> `BM83: TX: AA 00 03 04 00 05` — the firmware firing `Music_Control` into an unopened AVRCP
> link. BlueBus then reported CDC status `39 00 82` (STOP / `FUNC_NOT_PLAYING`) to the RAD,
> so the radio stayed silent even though the phone believed it was playing. It self-healed
> once the phone completed a multi-profile link (`BT STATUS` → link state `0x06`).
> Counters over one session: `Music Cmd w/o AVRCP` 132 → 139, `Command NAKs` 144 → 150
> (last always `04 -> 01`, i.e. `MUSIC_CONTROL` refused). `BM83 Max Link DB: 0` throughout,
> so H2 remains dead and **H1 is the live mechanism**. The unimplemented watchdog
> (`HandlerTimerBTBM83AVRCPPlaybackState`, an empty stub) is the missing recovery.

- **H1 (most likely): half-connection — A2DP up, AVRCP down.** Either the iPhone's pairing
  record went stale (classic iOS failure mode, cured only by forget + re-pair) or the BM83's
  AVRCP task wedged. Firmware can neither see it (blind spots 1-2) nor heal it (blind spot 3).
- **H2: multipoint database mismatch.** The BM83 reports which link database (0/1) a device
  occupies (`deviceId = data[BM83_FRAME_DB1]`, `lib/bt/bt_bm83.c:901,910`). If the phone's link
  landed in database 1, the hardcoded-`0x00` `Music_Control` targets an empty slot indefinitely
  while audio on DB 1 plays fine.

**Discriminating question — ANSWERED (user, 2026-07-09):** music **was still playing** while
the buttons were dead, and steering-wheel volume up/down worked. So: A2DP alive → **control
channel dead while audio lived (H1/H2 confirmed; "whole connection down" ruled out)**. The
volume detail also exonerates the input side: MFL volume goes MFL→RAD directly on the I-Bus
(never through BlueBus), so the wheel and bus were healthy — only the CDC-routed media
commands died, at the BT hop.

**Secondary discriminator — ANSWERED (user, 2026-07-09): H2 is now the leading mechanism.**
The display showed the **correct title** during the failure (no track change was observed —
long song — so "title updates on skip" is untested). This is strong evidence, because stale
RAM is ruled out: metadata is cleared on every ignition-on (`handler/handler_ibus.c:976-978`)
and on disconnect (`handler/handler_bt.c:421`), so the correct title was fetched **fresh that
session over AVRCP** (`BM83CommandAVRCPGetElementAttributesAll`). That command addresses the
**tracked** link database (`deviceId & 0xF`, `lib/bt/bt_bm83.c:73`) — while `Music_Control`
is the one command hardcoding DB `0x00` (`lib/bt/bt_bm83.c:308`). So AVRCP was up and serving
metadata on the phone's actual database; only the command aimed at the hardcoded database was
dead. Everything fits H2: the phone's link landed on **database 1** (`deviceId` set from the
A2DP/HFP conn events, `bt_bm83.c:901,910`), metadata → DB 1 worked, `Music_Control` → DB 0
no-op'd, and the PDL wipe + re-pair "fixed" it by landing the fresh pairing back on DB 0.
H1 (AVRCP fully down) is now disfavored — it would have left the title blank.

**Confirm (next occurrence — capture BEFORE re-pairing):**

1. `SET LOG BT ON`, press next a few times. The BM83 RX debug shows whether `BT: ARVCP Open`
   ever appeared this session, and how `Music_Control` is acknowledged.
2. Then power-cycle **only BlueBus** (fuse pull / unplug). If a module reboot alone fixes it
   without re-pairing → module-side wedge, and "reset the BM83 on ignition-off" is the right
   fix. If not → phone-side pairing record.

**Fix APPLIED 2026-07-09; FLASHED + BENCH-VERIFIED 2026-07-10 as `1.4.35-bl3`; IN-CAR
regression check PASSED 2026-07-10** (`VERSION` reports the new tag; `GET ERR` shows all
three breadcrumb lines at 0; `RESET BT` accepted; transport buttons work normally with the
phone connected):

- `BM83CommandMusicControl` now targets `deviceId & 0xF` instead of hardcoded `0x00`
  (kills H2 outright; matches every sibling command), and logs + counts when
  `avrcpId == 0` — it still **sends** (unlike BC127's hard gate) so a missed BTM status
  event can't itself kill media transport (`lib/bt/bt_bm83.c`, `BM83CommandMusicControl`).
- `Command_ACK` status is now parsed; NAKs are logged (`BT: Command %02X NAK: %02X`) and
  raise `BT_EVENT_CMD_NAK` (`lib/bt/bt_bm83.c`, BM83Process ACK branch).
- **EEPROM breadcrumbs** at `0xA2-0xA5` (`lib/config.h`, "BT diagnostic breadcrumbs"):
  music-cmd-without-AVRCP counter, NAK counter (both saturate at 0xFE), last NAK cmd +
  status. Persisted by `HandlerBTBM83CommandNAK` / `HandlerBTBM83MusicControlNoAVRCP`
  (`handler/handler_bt.c`), read via new `ConfigGetInfoByte` /
  `ConfigSetInfoCounterIncrement` (`lib/config.c`; erased-EEPROM `0xFF` reads as 0, so no
  migration needed). Surfaced in **`GET ERR`** (BM83 units only) and zeroed with the new
  **`RESET BT`** CLI command (`ui/cli.c`). → Next occurrence is diagnosable after the fact:
  plug in at home, `GET ERR`, read the verdict.
- **Max-link-DB breadcrumb** (`0xA6`, added 2026-07-09): `HandlerBTDeviceLinkConnected`
  records the highest linked database a device has ever occupied. This makes a *silent
  success* visible: if H2's DB-1 placement recurs, the fixed `Music_Control` absorbs it and
  the buttons keep working — but `GET ERR` → `BM83 Max Link DB: 1` proves the condition
  really occurs in this car and the fix earned its keep. `0` forever ≈ H2 never re-fired.

**Anecdotal side observation (2026-07-10, unverified):** since the incident's clear-pairings
+ re-pair, the user reports much less A2DP patchiness — previously audio skipped depending on
phone position in the car, with only one clear spot. The flashed code changes have no
plausible RF-level mechanism, but the *incident remedy* does: Clear Pairings on BM83 is a
factory restore (the module's first full reset in a long time, since it otherwise never
reboots — see above), and the PDL wipe removed any ghost/second link the module may have been
juggling. A zombie ACL sharing bandwidth with the A2DP stream would degrade audio exactly
this way — and would also be consistent with H2's database-1 placement. Watch whether the
patchiness returns; if it does, check `BM83 Max Link DB` in `GET ERR` before doing anything.

- Recovery: if `a2dpId != 0 && avrcpId == 0` persists >N seconds, re-drive the connection
  (implement the empty `HandlerTimerBTBM83AVRCPPlaybackState` stub, cf. D2); and/or reset the
  BM83 across long ignition-off periods so stale module state can't persist for days.

**RECOVERY WATCHDOG FLASHED AS `1.4.40-bl9` (2026-09-05) — RUNNING, BUT NOT YET VERIFIED IN
THE CAR.** No drive has exercised it. All counters were zeroed with `RESET BT` after the
flash, so anything you read now accumulated post-`-bl9`.

**How to read `Music Cmd w/o AVRCP` — it counts commands, not episodes.**
`BM83CommandMusicControl` (`lib/bt/bt_bm83.c:306-313`) increments it on *every* `Music_Control`
issued while `avrcpId == 0`, so one episode of a driver jabbing next/prev five times counts
five. Do not read the raw number as a count of half-link events; it is a chronic-ness
indicator, nothing finer. `BM83 AVRCP Recoveries` (`0xA9`) is the per-episode counter — the
ratio between the two is the only way to tell "one bad link, lots of presses" from "the fault
keeps recurring."

**Observed rate, and why it is not a `-bl7` regression (2026-09-05).** Readings on this unit:
`4` on 2026-08-27, `11` at the `-bl7` flash on 2026-08-28, `50` immediately before the `-bl9`
flash on 2026-09-05. That is ~5/day across the eight days on the upstream 1.4.40 sync versus
~7/day the day before it. Same order, so the sync did not make the half-link more frequent —
worth knowing, because "did the upstream merge break this?" is otherwise the obvious
suspicion. The practical consequence is that the fault is frequent enough to exercise the
watchdog within a drive or two, so verification should take days, not weeks.

`HandlerTimerBTBM83AVRCPWatchdog` (`handler/handler_bt.c`, replacing the dead
`HandlerTimerBTBM83AVRCPPlaybackState` stub) runs every 1 s on BM83 units only. It has two
branches — a half-link recovery and a wedged-status escape — plus a stale-flag self-heal that
lives in `lib/bt/bt_bm83.c`.

**The trigger is a real dead button press, not `avrcpId`.** The first cut fired on
`a2dpId != 0 && avrcpId == 0` alone, which was wrong: `avrcpId` only mirrors BTM status
events, and a lost `AVRCP_CONN` frame leaves it stale at zero on a link that is working
perfectly — *the very reason `BM83CommandMusicControl` was un-gated from it above*. Gating a
link teardown on the same unreliable flag would cut audio mid-song on a healthy link. So the
watchdog now also requires `btAvrcpFaultSeen`, set by `HandlerBTBM83MusicControlNoAVRCP` when
the driver actually issues a `Music_Control` into a link with no AVRCP. That is the moment
the fault is both real and user-visible. It also makes "AVRCP opened then closed" safe to
treat identically to "AVRCP never opened" — in both, a press has already done nothing — so no
separate ever-opened state is needed.

**The silent-car face of B7 self-arms; it does not wait for a press.** `Music_Control` has
three firmware-initiated callers besides the UI button paths, and one of them is exactly this
failure: `HandlerBTDeviceLinkConnected` (`handler_bt.c:525-531`) fires on `BT_LINK_TYPE_A2DP`
— which *does* arrive in the half-link case — and with `CONFIG_SETTING_AUTOPLAY == ON` and
`cdChangerFunction == IBUS_CDC_FUNC_PLAYING` issues `BTCommandPlay`. With `avrcpId == 0` that
sets `btAvrcpFaultSeen` at the very moment A2DP opens without AVRCP. So the autoplay/silent-car
variant arms the watchdog on its own; only the "audio streams but buttons are dead" variant
needs the driver to press something.

**Accepted cost:** with autoplay off (or the CDC not selected), a driver who notices the fault
only through blank track metadata and never presses a transport button gets no automatic
recovery. That is a better trade than spurious mid-song teardowns.

The converse — firmware arming `btAvrcpFaultSeen` with no real fault — is bounded by the
self-heal. The other two automatic callers (`handler_bt.c:244-249`, post-call resume;
`handler_bt.c:678-683`, the CDC-ownership pause) both require
`playbackStatus == BT_AVRCP_STATUS_PLAYING`, which can only have been set by an inbound AVRCP
frame — and that frame now repairs a stale `avrcpId` before either can run. So on a healthy
link with a merely stale flag, the flag is already fixed by the time those fire.

**Stale-flag self-heal:** `BM83ProcessEventAVCSpecificRsp` (`lib/bt/bt_bm83.c`) sets
`avrcpId = 1` if an AVRCP response arrives while the flag reads zero — such a frame can only
come over an open AVRCP channel, so this repairs the missed-status-event case at the one
place that proves the link is alive. It deliberately leaves `bt->status` alone and does not
re-trigger `BT_EVENT_DEVICE_LINK_CONNECTED` (that would replay connect side effects on an
established link). The watchdog's healthy-link branch clears `btAvrcpFaultSeen`, so the
self-heal disarms it too.

**Half-link branch:** once corroborated, `a2dpId != 0 && avrcpId == 0` persisting for
`HANDLER_BT_AVRCP_HALF_LINK_TIMEOUT` (15 s) clears the metadata and issues
`BTCommandDisconnect`; the scan timer reconnects via the normal link-back path
(`BT_CONNECTION_TIMEOUT_MS` supplies the backpressure). Stand-downs: ignition off,
`btStatus == HANDLER_BT_STATUS_CONNECTING`, `bt->status == BT_STATUS_CONNECTING` (a scan-timer
link-back sets the latter, not the former), `discoverable == BT_STATE_ON`, and any active call
or open SCO channel. `btAvrcpFaultSeen` survives those stand-downs — a fault seen before a call
is still a fault after it — but the debounce restarts. Capped at
`HANDLER_BT_AVRCP_MAX_RECOVERIES` (2) **per ignition cycle**, restored only by ignition off:
now that each attempt costs a fresh dead press to arm, a device that burns both is one we
cannot fix, and re-arming would only loop the link. The attempt consumes `btAvrcpFaultSeen`,
so the second recovery has to be earned by another dead press rather than re-firing 15 s later
on no new evidence. It does **not** call `BTClearActiveDevice`: only a BTM status event can
clear `bt->status`, so zeroing `a2dpId` up-front would stand the branch down while leaving the
scan timer gated shut (`status != BT_STATUS_DISCONNECTED`) if the module ignored the
disconnect. Leaving `a2dpId` set keeps the retry eligible, and `ACL_DISCO` does the clearing on
the happy path.

**Wedged-status branch (the mirror-image failure):** the "leave `a2dpId` set" reasoning only
covers a *fully* ignored disconnect. On a partial teardown the module clears `a2dpId` itself
(`BM83_DATA_BTM_STATUS_A2DP_DISCO`), while `bt->status` returns to `DISCONNECTED` only when
`hfpId`, `a2dpId` *and* `avrcpId` are all zero **and** a disco event accompanies it
(`bt_bm83.c`, end of the BTM status switch). A lost `HFP_DISCO`/`ACL_DISCO` therefore strands
the unit at "all profiles down, status CONNECTED" — scan timer gated shut, no audio, no
reconnect until ignition off. The watchdog now detects exactly that and forces
`BTClearActiveDevice` + `bt->status = BT_STATUS_DISCONNECTED` (the former only zeroes
`activeDevice`; ungating the scan timer is the whole point). Debounced on the same
`btAvrcpHalfLinkStamp` — the two branches are mutually exclusive on `a2dpId` — but with a
longer `HANDLER_BT_LINK_WEDGE_TIMEOUT` (30 s), because `LINK_BACK_ACL` sets `CONNECTED` before
any profile opens and a slow phone is legitimately profile-less for a while.

New EEPROM breadcrumb `0xA9` (`CONFIG_INFO_BT_AVRCP_RECOVERY_COUNTER`), shown as
`BM83 AVRCP Recoveries` in `GET ERR` and zeroed by `RESET BT`. Read it together with
`BM83 Music Ctrl w/o AVRCP` (`0xA2`): with the corroboration gate, recoveries can only ever be
a subset of the no-AVRCP presses, and `0xA2` climbing while `0xA9` stays at 0 means the fault
is being seen but the debounce or the cap is swallowing it.

**Known, deferred (2026-08-28): with more than one paired device the recovery can come back
on the wrong phone.** If `STANDBY_ON` fires after the watchdog's disconnect
(`powerState = BT_STATE_STANDBY`, `lib/bt/bt_bm83.c:996`), the next `HandlerBTConnect` hits
`handler_bt.c:190-197` — `powerState == BT_STATE_STANDBY && pairedDevicesCount > 1 &&
btStatus != CONNECTING` → `btSelectedDevice++` — so the reconnect targets the next PDL entry
rather than the device that was half-linked, and two recoveries could land two devices away.
**Not fixed, deliberately:** the guard requires `pairedDevicesCount > 1` and this car has a
single paired phone, so it is unreachable on the unit under test, and it was never confirmed
that `STANDBY_ON` fires on this path at all. The fix would have to edit the device-selection
logic that *every* reconnect runs through — including the link-back the B7 verification
depends on. Revisit after a Pass, or when a second phone is paired.

**Two claims in the 2026-08-23 notes above were wrong — corrected 2026-08-28:**

1. **"BlueBus reported CDC status `39 00 82` … so the radio stayed silent."** There is no
   AVRCP→CDC coupling to break. `cdChangerFunction` is written in exactly three places —
   `lib/ibus.c:99` (init), `lib/ibus.c:826-833` (verbatim echo of the RAD's own
   `IBUS_COMMAND_CDC_REQUEST` DB1), and `ui/cli.c:916/925` (manual override) — and both
   senders of `IBusCommandCDCStatus` (`handler_ibus.c:224`, `:554`, the only two callers)
   derive `status`/`function` from it plus the requested command. The lone `playbackStatus`
   reference in `handler_ibus.c:463` is *outbound* (whether to send `BTCommandPause`). The
   captured `39 00 82` frame (`0x82` = `IBUS_CDC_FUNC_NOT_PLAYING + 0x80`) was ordinary boot
   state before the RAD had selected the CDC. **The real silence chain is:** RAD sends
   `START_PLAYING` → we correctly answer `STAT_PLAYING`/`FUNC_PLAYING` and the radio unmutes →
   `BTCommandPlay` → `BM83CommandMusicControl` is NAKed (`04 -> 01`) → the phone never starts
   streaming → silence on an already-unmuted input.
2. **"the intended watchdog … its timer is `avrcpRegisterStatusNotifierTimerId`."** That timer
   id belongs to `HandlerTimerBTBM83AVRCPManager` (`handler_bt.c:153-157`).
   `HandlerTimerBTBM83AVRCPPlaybackState` was never registered with the timer subsystem and had
   no prototype in `handler_bt.h` — it was unreachable dead code, not a stub that ran and did
   nothing. Its docstring's "ensure that autoplay is run correctly" is already handled at
   `handler_bt.c:515-521` (`CONFIG_SETTING_AUTOPLAY`); the unused `btAutoplay` context bitfield
   is a separate dead field, not a second bug.

---

### B8. [FIX VERIFIED IN CAR · 1.4.35-bl6 · 2026-08-27 · S2] Auto-reconnect machinery is permanently disarmed by a *successful* pairing (`btSelectedDevice` stuck at `NONE`)

**Symptom (user report, 2026-08-23):** every so often Bluetooth drops (or fails to connect)
and nothing recovers it short of clearing pairings + restarting BT on the iPhone + re-pairing
from scratch. Distinct from B7 — there, audio kept playing and only *transport* was dead.
Here the **link itself** is gone.

**Evidence — the sticky sentinel:**

- `lib/bt/bt_bm83.c:879-884` — `BM83_DATA_BTM_STATUS_PAIRING_ON` fires
  `BT_EVENT_PAIRING_STATUS` with `BT_STATE_ON`.
- `handler/handler_bt.c:604-612` (`HandlerBTPairingStatus`) — on `ON` it sets
  `context->btSelectedDevice = HANDLER_BT_SELECTED_DEVICE_NONE` (`0xF`,
  `handler/handler_common.h:20`); only the `else` branch restores it to `0`.
- `lib/bt/bt_bm83.c:894-900` — `BM83_DATA_BTM_STATUS_PAIRING_OK` (pairing **succeeded**)
  does **not** fire `BT_EVENT_PAIRING_STATUS` at all. Only `PAIRING_NOK`
  (`:902-907`) does. → after a successful pairing `btSelectedDevice` stays `NONE`.

**What that disarms** — three guards all key on `btSelectedDevice != NONE`:

1. `handler/handler_bt.c:943` — `HandlerTimerBTScanDevices`, the 5 s / 60 s reconnect poll.
   With `NONE` it never calls `HandlerBTConnect`. **BlueBus stops initiating reconnects.**
2. `handler/handler_bt.c:917` — `HandlerBTBM83BootStatus`'s standby branch, which is what
   re-arms `BTCommandSetConnectable(BT_STATE_ON)` when the module falls back to standby.
   **The module is not made connectable again**, so the phone cannot initiate either.
3. `handler/handler_bt.c:445` — `HandlerBTDeviceDisconnected` skips `HandlerBTConnect`
   (it does still call `SetConnectable(ON)` at `:444`, before the guard).

**Scope — this is a half-lockout, not a full one.** Connectable is deliberately turned
**off** once a device is fully linked (`handler/handler_bt.c:529`, single-device design).
But on an ordinary drop the BM83 emits `ACL_DISCO` (`lib/bt/bt_bm83.c:1007`), and because
the prior `bt->status` was `CONNECTED` that fires `BT_EVENT_DEVICE_DISCONNECTED` (`:1015`)
→ `handler/handler_bt.c:444` re-arms connectable **ungated**. So the *phone* can still
initiate. What B8 costs is **BlueBus's own ability to initiate a reconnect** — guards (1)
and (2) above. The car never reaches out again; recovery depends entirely on the phone.

⚠️ Therefore B8 does **not** by itself explain "the phone can't connect either." That
requires additionally either (a) a **missed** disconnect event — no `ACL_DISCO`/`STANDBY_ON`,
so `:444` never runs and connectable stays off — or (b) a phone-side link-key mismatch,
which no firmware change fixes. Code reading cannot separate those; see the capture below.

**Known recoveries** (consistent with the user's experience):
- Re-pairing — creates a fresh link directly, bypassing the disarmed machinery.
- Ignition **off → on** — `handler/handler_ibus.c:981` calls `BTCommandSetConnectable(ON)`
  and then `BTCommandConnect()` on the last-connected device, both **ungated** by
  `btSelectedDevice`. ⚠️ **`SET IGNITION ALWAYS ON` removes this rescue**
  (`handler/handler_ibus.c:477` keeps the internal status pinned, so the off→on edge in
  `HandlerIBusIKEIgnitionStatus` never fires). Confirm the user's setting.
- **BMBT → Devices → select the phone** — `ui/bmbt.c:3541-3547` raises
  `UI_EVENT_INITIATE_CONNECTION` → `HandlerUIInitiateConnection` (`handler.c:127-133`)
  writes a real index into `btSelectedDevice`, re-arming everything. **But it is guarded by
  `activeDevice.deviceIndex != selectedDeviceId` (`ui/bmbt.c:3541`), and
  `BTClearActiveDevice` resets `deviceIndex` to `0` on every disconnect
  (`lib/bt/bt_common.c:26-28`, `BTConnectionInit` memsets to 0).** So for the common
  single-phone case (device index 0) the guard is `0 != 0` → **false, and selecting the
  phone does nothing at all.** Tracked as B10 — it makes the obvious in-car workaround a
  no-op for exactly the users who need it.

**Same trap, second entrance:** `handler.c:103-113` (`HandlerUICloseConnection`, fired by
`UI_EVENT_CLOSE_CONNECTION` when Pairing Mode is switched on with a device connected,
`ui/bmbt.c:3515-3517`) also parks `btSelectedDevice` at `NONE`.

**Fix direction (not yet applied):** fire `BT_EVENT_PAIRING_STATUS` / `BT_STATE_OFF` from
the `PAIRING_OK` case as well — or, more robustly, stop using `NONE` as a *persistent*
state: treat it as "no manual selection" and let the scan timer fall back to
`CONFIG_SETTING_LAST_CONNECTED_DEVICE` instead of standing down. Needs a bench repro
(pair a phone, then force a link drop, and watch whether `HandlerBTConnect` ever runs)
before flashing.

**Confirm on hardware — this capture is the discriminator.** `SET LOG BT ON` across a
failure, then read the disconnect moment:
- `BT: Device Disconnected` / `BT: Standby On` **present**, but no link-back attempts
  afterwards → **B8 is live** (BlueBus stood down; connectable was re-armed, so the phone
  should still be able to get in — if it can't, something else is also wrong).
- **No disconnect line at all** → the event was missed, `:444` never ran, connectable is
  still off → a *different* bug, and the true cause of "phone can't connect."
- **`BT: Power Off` with no boot lines after it** → **B11**, which supersedes this entry as
  the explanation for the 2026-08-23 incident (module off, nothing turns it back on).
Grab `GET ERR` (the 0xA2-0xA6 BT breadcrumbs) and `VERSION` before the drive.

---

### B9. [CONFIRMED-IN-CODE · 2026-08-23 · S4] NULL deref in `BM83ProcessEventReadLinkStatus`'s standby branch

`lib/bt/bt_bm83.c:1322` fires `EventTriggerCallback(BT_EVENT_BOOT_STATUS, 0)` — a NULL data
pointer — while every sibling caller passes a real one (`:891`, `:1000`,
`lib/bt/bt_bc127.c:2086` is the BC127 handler's own). The consumer
`HandlerBTBM83BootStatus` (`handler/handler_bt.c:911`) dereferences unconditionally:
`uint8_t type = *data;`. On PIC24 address `0` is SFR space, so this reads garbage rather
than trapping — the standby re-arm of connectable is then silently skipped.

**Severity is low only by luck of reachability:** `BM83ProcessEventReadLinkStatus` is
reached solely from `BM83_EVT_READ_LINK_STATUS_REPLY` (`:1669`), and the only caller of
`BM83CommandReadLinkStatus` is the manual CLI command at `ui/cli.c:377`. It does not fire
in the car. Fix alongside B8 — one-line: pass `&state` like the BTM-status path does.

---

### B10. [FIX SHIPPED IN 1.4.35-bl6 · NOT YET VERIFIED ON HARDWARE · 2026-08-27 · S3] BMBT "select a device" is a no-op when only one phone is paired

`ui/bmbt.c:3541` only raises `UI_EVENT_INITIATE_CONNECTION` when
`context->bt->activeDevice.deviceIndex != selectedDeviceId`. On disconnect,
`BTClearActiveDevice` (`lib/bt/bt_common.c:26-28`) replaces `activeDevice` with a
zero-initialised `BTConnectionInit()` (`:94-102`), so `deviceIndex` becomes **0**. A user
with one paired phone (index 0) who taps it in the Devices menu hits `0 != 0` → the event
never fires and nothing happens — no reconnect, and no feedback that the tap was ignored.

The guard's intent is "don't re-connect the device we're already on", but it uses a field
that is *cleared* rather than *invalidated*, so "disconnected" and "device 0 is active" are
indistinguishable.

**Open question RESOLVED 2026-08-23: yes, the CD53/MID menu has the same bug.**
`ui/menu/menu_singleline.c:1353` carries the identical guard, and `:1337` uses the same
comparison to render "already connected". Fix both.

**Fix direction — corrected 2026-08-23.** An out-of-range `deviceIndex` sentinel (this
entry's original suggestion) is **unsafe**: there are 21 readers of
`activeDevice.deviceIndex` and many index `pairedDevices[]` with no bounds check
(`ui/bmbt.c:729, 2006, 2852`, `handler/handler_bt.c:507, 558, 1079`, `lib/bt.c:252`,
`lib/bt/bt_bc127.c:606, 1650, 1776`, `lib/bt/bt_bm83.c:1362`). Prefer leaving the cleared
value at `0` and gating the display/selection sites on
`activeDevice.status == BT_DEVICE_STATUS_CONNECTED`. See `docs/archive/NEXT_B8_B10_B12.md`.
Pairs with B8 — together they remove every in-car recovery short of an ignition cycle or a
re-pair.

---

### B11. [CONFIRMED-IN-CODE · 2026-08-23 · S2 · NOT the 2026-08-23 cause] BM83 power-off is a dead end — the boot watchdog is deleted after the first boot and the real power-off event never re-arms it

> **Superseded as the incident explanation by B13.** Live `GET ERR` on the unit showed
> `BM83 Command NAKs: 144 (Last: 04 -> 01)` — the module had been *alive and refusing*
> commands, contradicting this entry's prediction that a powered-off module would show 0
> NAKs. The real cause of the 2026-08-23 lockout was the I-Bus UART teardown (B13). The
> structural defect below is still real and worth fixing, but downgraded to S2 and no longer
> the lead hypothesis.

**Symptom (user report, 2026-08-23, in car):** BlueBus's screen claimed it was connected to
the phone; the **iPhone** showed no connection and its connect attempt returned "connection
unsuccessful". Clearing pairings on BlueBus, toggling Pairing Mode off/on, and cycling
Bluetooth on the phone did not help — **BlueBus never appeared in the iPhone's device list
at all.** A device that cannot be discovered even in pairing mode is not "wedged link
state"; it is a module that is not on the air.

**Evidence — the recovery path exists but is disarmed:**

1. `handler/handler_bt.c:1185-1215` (`HandlerTimerBTBM83ManagePowerState`) is exactly the
   right watchdog: while `bt->powerState == BT_STATE_OFF` it walks the `BT_RST` / `BT_MFB`
   hardware boot sequence to bring the module back.
2. `handler/handler_bt.c:890-895` (`HandlerBTBM83Boot`, on `BT_EVENT_BOOT`) calls
   `TimerUnregisterScheduledTaskById(context->bm83PowerStateTimerId)` — **deleting that
   watchdog** as soon as the module boots once. `handler/handler_bt.c:158` is the *only*
   registration; nothing ever re-registers it.
3. The power-off notification that actually occurs in the field —
   `BM83ProcessEventBTMStatus`'s `BM83_DATA_BTM_STATUS_POWER_OFF`
   (`lib/bt/bt_bm83.c:873-877`) — sets `powerState = BT_STATE_OFF` and
   `status = BT_STATUS_OFF` and **does not fire `BT_EVENT_BOOT`**. Its twin in
   `BM83ProcessEventReadLinkStatus` (`:1303-1309`) *does*, with the comment
   "Call the boot event so we can turn the BT Module back on" — but that function is only
   reachable from the manual CLI command (see B9).

**Net:** once the BM83 reports itself powered off after the initial boot, **nothing turns it
back on.** No watchdog (deleted at step 2), no boot event (step 3). Every subsequent command
— `BM83CommandPairingEnable`, `BM83CommandRestore`, link-back — is written into a UART that
nothing is listening to. The module stays dark until the **PIC** reboots, which in normal
operation never happens (BlueBus is on constant battery; see B7).

**Recovery:** cut power to the BlueBus (fuse / disconnect) and re-power. PIC reset →
`BT_EVENT_BOOT` → `BM83CommandPowerOn` → PDL read → connectable.

**Scope caveat — this covers a module that *reports* `POWER_OFF`.** A module that wedges
while still reporting powered-on leaves `powerState == BT_STATE_ON`, and even a restored
watchdog would not fire. The `SET LOG BT ON` capture is what separates the two: look for
`BT: Power Off` with **no** boot lines after it. If `BT: Power Off` never appears, this
entry is not the incident's cause and the silent-wedge branch is.

**Corroborating breadcrumb:** a powered-off module does not NAK, it simply stops answering.
So `GET ERR` showing **`BM83 Command NAKs: 0`** alongside this symptom *supports* B11; a
non-zero NAK count with a recent MMI action as the last command would instead mean the
module was alive and refusing, pointing elsewhere.

**Fix direction (drafted, not applied):** stop deleting the watchdog — either drop the
`TimerUnregisterScheduledTaskById` call in `HandlerBTBM83Boot` and let
`HandlerTimerBTBM83ManagePowerState` idle harmlessly while `powerState != BT_STATE_OFF`, or
re-register it from the `BTM_STATUS` `POWER_OFF` case. Adding
`EventTriggerCallback(BT_EVENT_BOOT, 0)` to `lib/bt/bt_bm83.c:873-877` would also work but
re-powers via a command rather than the RST/MFB lines, so it cannot recover a module that
has stopped parsing UART. Prefer restoring the watchdog. **Test on the bench before
flashing** — B5's reverted self-heal is the precedent for why an unattended recovery loop
in this area needs a hardware repro first.

**Bonus: this also fixes a latent timer-slot clobber (S4).** `TimerUnregisterScheduledTaskById`
memsets the slot (`lib/timer.c:164-168`) and `TimerRegisterScheduledTask` **reuses empty
slots** (`lib/timer.c:105-115`), while `context->bm83PowerStateTimerId` keeps the stale
index. Runtime registrations exist (`handler/handler_ibus.c:1753` and `:1830`, the PDC
distance timer, registered on entering reverse), so a *second* `BT_EVENT_BOOT` — e.g. the
module rebooting after an MMI restore — would silently unregister whatever task had taken
the freed slot. Removing the unregister call eliminates this for free.

---

### B12. [FIX VERIFIED IN CAR · 1.4.35-bl6 · 2026-08-27 · S3] BMBT header claims a connected device whenever device 0 has a name — connection state is never checked

**This is why the user's screen said "connected to Ben's iPhone" while the phone disagreed.**
It is a display defect, **not** evidence of stale connection state in RAM — do not use that
screen as a diagnostic signal.

`ui/bmbt.c:729-734` (`BMBTHeaderWrite`):

```c
BTPairedDevice_t *dev = &context->bt->pairedDevices[context->bt->activeDevice.deviceIndex];
if (strlen(dev->deviceName) > 0) {
    BMBTHeaderWriteDeviceName(context, dev->deviceName);
} else {
    BMBTHeaderWriteDeviceName(context, LocaleGetText(LOCALE_STRING_NO_DEVICE));
}
```

The only test is whether the name string is non-empty. `activeDevice.status`,
`bt->status`, and the profile ids are all ignored. And `BTClearActiveDevice`
(`lib/bt/bt_common.c:26-28`) resets `deviceIndex` to **0** on every disconnect
(`BTConnectionInit` memsets, `:94-102`) — so after any disconnect the header indexes
paired device 0 and prints its name as though it were connected.

Same root cause as **B10**: `deviceIndex` is *cleared* to a valid index rather than
*invalidated*, so "disconnected" is indistinguishable from "device 0 is active". The
Devices menu has the identical flaw — the "connected" asterisk at `ui/bmbt.c:1056`
(`idx == context->bt->activeDevice.deviceIndex`) is painted on device 0 unconditionally.

**Fix direction:** gate the header and the asterisk on
`activeDevice.status == BT_DEVICE_STATUS_CONNECTED`. Cheap, local, and it restores the
display's value as a diagnostic. (Do **not** reach for an out-of-range `deviceIndex`
sentinel — see the corrected note under B10.) Plan: `docs/archive/NEXT_B8_B10_B12.md`.

---

---

### B13. [CONFIRMED-IN-CODE + REPRODUCED + MITIGATED ON DEVICE · 2026-08-23 · S1] Auto-Power Off permanently destroys the I-Bus UART after 61 s of bus silence — latching, recoverable only by a PIC reset

**This is the root cause of the recurring "BlueBus is dead when I get back in the car"
family, and it supersedes B11 as the explanation for the 2026-08-23 incident.**
Diagnosed live on the user's unit (`1.4.35-bl4`, Serial 8852) with the car's ignition on.

**Observed on the device, before the fix:**

- `SET LOG IBUS ON` + 20 s passive listen → **zero bytes**, in a running car with the radio
  powered and the bus demonstrably chattering.
- `GET IBUS` → `ERR_RTX[1]`, `ERR_RTX[2]`, `ERR_RTX[3]`, `ERR_ABD` — BlueBus queues frames,
  never reads them back, and abandons them (the A3 path).
- Radio offered only **tape and FM**: no CD source, i.e. the CDC was never registered.
- 75 s watch with BT logging on and one paired device in standby → **zero link-back
  attempts**.
- `GET PWROFF` → **`Auto-Power Off: On`**.

**Mechanism (all CONFIRMED-IN-CODE):**

1. `HandlerTimerPoweroff` (`handler.c:150-171`) runs every `HANDLER_INT_POWEROFF` = **1000 ms**
   (`handler/handler_common.h:59`).
2. With `CONFIG_SETTING_AUTO_POWEROFF == ON`, once `TimerGetMillis() - ibus->rxLastStamp`
   exceeds `HANDLER_POWER_TIMEOUT_MILLIS` = **61000 ms** (`handler_common.h:88`) it calls
   `UARTDestroy(IBUS_UART_MODULE)` and drops `IBUS_EN = 0`.
3. `UARTDestroy` (`lib/uart.c:103-125`) **unmaps the peripheral pin select** — `_U1RXR = 0`
   for RX and `UtilsSetRPORMode(uart->txPin, 0)` for TX. The UART is now electrically
   disconnected from its pins.
4. The next tick takes the `else` branch: `IBUS_EN = 1; powerStatus = HANDLER_POWER_ON;` —
   and **nothing re-initializes the UART.** `UARTInit` for the I-Bus exists in exactly one
   place, `IBusInit()` (`lib/ibus.c:46`), called once from `main.c:124`.
5. So RX is now impossible → `rxLastStamp` can never advance → the 61 s condition stays true
   **forever**, and the handler just toggles `IBUS_EN` once a second in perpetuity.
6. TX is still queued and "transmitted" into unmapped pins, so the loopback readback never
   arrives → `ERR_RTX[1..3]` → `ERR_ABD` (`lib/ibus.c:1194-1213`). That is precisely the
   signature observed.

**Why it latches in normal use:** park the car, the bus goes quiet, 61 s elapse, the UART is
destroyed. It never comes back — not on ignition-on, not on any menu action. Only a **PIC
reset** (power cycle, or the `REBOOT` CLI command) restores it. It doesn't fire every time
because the bus doesn't always stay silent for 61 consecutive seconds before you return,
which is exactly why the symptom reads as intermittent.

**Downstream consequences — this one defect produces the whole reported symptom set:**

- **Radio loses the CD changer** (tape/FM only): the CDC announce and poll responses never
  reach the RAD.
- **Bluetooth never reconnects:** BlueBus learns ignition state from IKE frames. With no RX,
  `ibus->ignitionStatus` stays `IBUS_IGNITION_OFF`, so `HandlerTimerBTScanDevices`
  (`handler/handler_bt.c:940-942`) early-returns on every 5 s tick. Measured: 0 attempts in 75 s.
- **The phone can't connect either:** the ignition-on path (`handler/handler_ibus.c:981`)
  that calls `BTCommandSetConnectable(BT_STATE_ON)` never fires, so the module stays
  non-connectable from the last successful link (`handler_bt.c:529`). This is the full
  lockout B8 could not account for on its own — and it explains "nothing I can do to get it
  back other than clearing pairings and re-pairing", since pairing mode is the one path that
  doesn't depend on connectable being re-armed.
- **A stale BMBT header** ("connected to Ben's iPhone" while the phone disagrees): the GT
  retains the last text written to it indefinitely, so the screen keeps showing whatever was
  painted before the bus died. Compounded by B12, which never checks connection state anyway.

**Session evidence recorded 2026-08-23 (after the fix):** `GET ERR` now reads
`IBus TX Abandons: 3` — up from 0 earlier the same session. Those three abandons are this
bug's fingerprint: frames queued and thrown away while the UART was unmapped. A non-zero
abandon count with a healthy bus is the after-the-fact tell that B13 latched at some point.

**Mitigation applied on the device 2026-08-23:** `SET PWROFF OFF`, then `REBOOT`. Verified
immediately after: I-Bus RX flowing (IKE `80`, GT `3B`, RAD `68`, LCM `D0`), `RAD→CDC` poll
`68 03 18 01` answered by `18 04 68 02 00` `[SELF]`, GT track-title writes, and
`BT: Device Connected` — the phone re-linked on its own within ~15 s of boot. Cost of the
workaround: the TH3122 stays enabled, so standby current is slightly higher.

**Fix WRITTEN + COMPILES 2026-08-23 — NOT flashed, NOT verified on hardware.** Approach (a),
re-initialize on wake, chosen over "stop tearing the UART down" because `IBUS_EN` gates a
*regulator* (`main.c:83`): the TH3122 really does lose power, and a UART TX pin idles high,
so releasing the pins is genuine backfeed protection worth keeping.

- **`IBusRestartUART(IBus_t *)`** (`lib/ibus.c`, declared in `lib/ibus.h`) re-runs `UARTInit`
  with the same parameters, re-registers the module handler, and clears the partial RX frame.
  Two hazards handled explicitly, both commented in place:
  - It builds into a **local** and drops `SetUARTRXIE` before assigning to `ibus->uart`.
    `UARTInit` enables the RX interrupt before returning while `UARTModules[]` still points
    at the old struct, so a direct assignment could take an interrupt into a half-copied
    `UART_t` and a torn `CharQueue`.
  - It is only correct **after** a `UARTDestroy`. `UARTInit` sets the module enable bits with
    `^=`, so running it on a live UART toggles them back off — the same trap as A6.
- **`HandlerTimerPoweroff`** (`handler.c`) now calls it on the wake branch, and measures
  quiet time from `max(ibus->rxLastStamp, ibusPowerOnStamp)` using a new
  `HandlerContext_t.ibusPowerOnStamp` (`handler/handler_common.h`). The second half is
  load-bearing: while powered down we are deaf by construction, so `rxLastStamp` can never
  advance and the timeout would stay permanently satisfied. A separate stamp was used rather
  than back-dating `rxLastStamp` because two other consumers read that field as a literal
  last-byte time (`lib/ibus.c:1116` TX idle gating, `:1177` RX frame assembly timeout).

**Duty cycle, so the numbers don't read as a new problem:** today the broken code toggles
`IBUS_EN` at **1 Hz forever** with a dead UART. Fixed, it is ~1 s off per 62 s with a working
UART — the change *reduces* regulator cycling.

**VERIFIED IN CAR 2026-08-23 as `1.4.35-bl5`.** Procedure: flash, `SET PWROFF ON`,
`SET LOG IBUS ON`, capture across an ignition-off/on cycle. Result:

- I-Bus RX flowed normally to `t=157.4s`, then a **183.8 s gap** (key out) — comfortably past
  the 61 s threshold, so the poweroff timer fired and tore the UART down.
- **RX resumed at `t=341.2s`**, followed by `INFO: BMBT Detected`, `DEBUG: Ign On`, and
  `Handler: Send CDC status preemptively` — the CDC re-registered with the radio on its own.
- Zero `ERR_RTX` / `ERR_ABD` / `ERR_COL` / `OERR` across the whole capture, and `GET ERR`
  still reads `IBus TX Abandons: 0` with `Auto-Power Off: On`.

On the pre-fix firmware that gap is **permanent** — this is the decisive discriminator, since
the recovery half of the cycle is exactly what could not be tested on the bench. Add a host
regression test once the harness exists (IMPROVEMENTS #3): "destroy + wake leaves the I-Bus
able to RX".

**Note for future triage:** `ERR_RTX` on a *powered, in-car* bus is a strong tell for this
bug. `docs/BUGS.md`'s earlier reading of `ERR_RTX` as "ambiguous, probably an undriven bench
bus" (2026-07-07 probe note) is correct only on the bench — in the car it means the UART is
gone or the wiring is open.

---

### B14. [CONFIRMED-IN-CODE · 2026-08-24 · S2] Unchecked PDL index from EEPROM on ignition-on

**Symptom (predicted):** out-of-bounds read, and a connect attempt against garbage, on the
ignition-on transition. Could present as a hang, a trap, or a silent failure to link back on
the first key cycle after pairing.

**Evidence.** `handler/handler_ibus.c:988-991`:

```c
if (context->bt->pairedDevicesCount > 0) {
    uint8_t lastDevice = ConfigGetSetting(CONFIG_SETTING_LAST_CONNECTED_DEVICE);
    BTPairedDevice_t *dev = &context->bt->pairedDevices[lastDevice];
    BTCommandConnect(context->bt, dev);
}
```

`lastDevice` is used as an index into `pairedDevices[BT_MAX_PAIRINGS]` (**8** entries,
`lib/bt/bt_common.h:67, 305`) with **no bounds check**. `ConfigGetSetting`
(`lib/config.c:422-432`) validates only the *setting address*, never the *value* — it returns
the raw EEPROM byte. An erased EEPROM byte reads `0xFF`, giving `pairedDevices[255]`, roughly
`255 * sizeof(BTPairedDevice_t)` bytes past the array.

**Reachability.** The guard is `pairedDevicesCount > 0`, which says nothing about
`LAST_CONNECTED_DEVICE`. That setting is only written on a *fully* established link —
`handler_bt.c:520-527` requires both `a2dpId != 0` and `avrcpId != 0`. So a unit that has
paired but never completed an A2DP+AVRCP link (**exactly the B7/H1 failure mode**) can reach
ignition-on with pairings present and the byte never initialised. EEPROM survives reflashing,
so this is not cleared by an update.

**Why it matters:** B7/H1 is the very condition that leaves the byte unwritten, so the two
bugs are mutually reinforcing on the same unit.

**⚠️ B8 actively poisoned this value (pre-`-bl6`).** `handler_bt.c:527` persists
`context->btSelectedDevice` into `LAST_CONNECTED_DEVICE`, and that write is **not** gated by
the reconnect guard at `:445`. So under the old sentinel scheme: pairing succeeds → cursor
latches at `0xF` → the *phone* initiates a connection → both `a2dpId` and `avrcpId` come up →
`0x0F` is written to EEPROM. The next ignition-on then reads `pairedDevices[15]` on an
8-element array. **The B8 fix removes this source (the cursor can no longer hold `0xF`), but it
does not clean an already-poisoned EEPROM byte** — a unit that has been running the latched
firmware may hold `0x0F` right now, and EEPROM survives reflashing. Worth reading off the
bench before assuming the fix is sufficient; B14's bounds check is still required.

**Fix:** bound the value before use — `if (lastDevice >= context->bt->pairedDevicesCount)
{ lastDevice = 0; }` — and consider having `ConfigGetSetting` callers that index arrays do the
same. Note `upgrade.c:123`, `ui/cli.c:1044`, `ui/bmbt.c:3530` and
`ui/menu/menu_singleline.c:340` all reset it to `0x00` on "clear pairings", so the poison value
only survives on a unit that has never done that.

**Found:** while designing the B8 fix (`docs/archive/NEXT_B8_B10_B12.md`); not part of that diff.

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
2. **A6 flag-toggling fix — DONE 2026-07-10** (`^=` → `|=`, HW-bit clear; frame-loss half
   still open). Same pass also added the **A2/A3 frame-loss breadcrumbs** (`IBus TX
   Overflows` / `IBus TX Abandons` in `GET ERR`, `RESET IBUS`) and the **B6 POS_1 guard**.
2b. **B7 visibility hardening — DONE 2026-07-09** (avrcpId log, `Command_ACK` parsing,
   `Music_Control` DB index un-hardcoded, EEPROM breadcrumbs via `GET ERR` / `RESET BT`).
   Remaining: flash + in-car verification, then the deferred AVRCP recovery half (see B7).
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
