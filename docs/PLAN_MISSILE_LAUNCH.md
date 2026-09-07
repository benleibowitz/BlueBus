# Implementation plan — "Missile Launch" fun effect

**Status:** IMPLEMENTED on `feat/fun-missile-launch` as `1.4.40-bl10` (built 2026-09-06,
not flashed). See `docs/CHANGELOG.md`. Written 2026-08-28.
**Source item:** `docs/IMPROVEMENTS.md` ("James Bond entertainment menu"), first row.
**Scope decision:** one item only — Missile Launch.

> **What actually shipped differs from the plan below in two deliberate ways** (user
> decision, 2026-09-06): the trigger is a **hidden BMBT menu item** (`007` → `Q Branch`
> → `Missile Launch`), not the `MISSILE` CLI command §5-6 describe; and the effect
> lives entirely in `ui/bmbt.c` as a 5th scheduled task `BMBTTimerFunSequence`, so the
> `UI_EVENT_FUN_TEXT` routing in §2-3 was not needed (bmbt.c already owns
> `BMBTGTWriteTitle`). The EEPROM gate (§1), the sequencer table (§6), the countdown
> IKE-type branch and the "no getter, restore to `_OFF`" LED handling all carried over
> unchanged. The menu-select double-fire race §3 warns about is absorbed by the
> `funTicks != BMBT_FUN_OFF` re-entry guard.

---

## Context

`docs/IMPROVEMENTS.md:361-376` proposes a hidden BMBT submenu of ten cinematic items, each
with five effect variants. This plan implements only the first item.

**The doc's stated technical approach is wrong in three places.** All three verified against
the tree during planning; correcting them is most of the value of this document.

1. **`IBusCommandHazardLights()` does not exist.** `IMPROVEMENTS.md:376` names it as the
   hazard-flash primitive. What exists is `IBusCommandLMActivateBulbs()` (`lib/ibus.h:833`),
   which sends `IBUS_CMD_DIA_JOB_REQUEST` to `IBUS_DEVICE_LCM` — it puts the light control
   module into **diagnostic bulb-override mode**, must be re-asserted every 10 s
   (`handler/handler_ibus.c:2226`), is torn down with `IBusCommandDIATerminateDiag`, and
   supports only `BLINKER_LEFT`/`RIGHT`/`OFF` — there is no "both", so no true hazard flash.
   This also contradicts the doc's claim that "no actual vehicle systems modified".
   **Decision: lamps are out of scope.**
2. **BM83 has no beep and no mute/volume command.** The doc lists "BM83 beep sequence" and
   "3s BT audio mute". `lib/bt/bt_bm83.h:387-417` exposes only `BM83CommandMusicControl`
   (play/pause/next/prev). A real tone exists only on BC127 (`lib/bt/bt_bc127.c:1154`). This
   unit is BM83. **Decision: no audio effects.**
3. **Long-press access is unsafe to build.** The doc suggests "long-press Settings". No
   press-duration logic exists in `ui/bmbt.c` (`menuPressedTicks` is a missing-release
   fallback, not a hold timer), and `BMBTIBusMenuSelect()` has a known unfixed double-fire
   race (`IMPROVEMENTS.md` Tier 1 #2). A new gesture would inherit that bug.
   **Decision: CLI command, gated by an EEPROM byte.**

**Intended outcome:** typing `MISSILE` at the debug CLI plays a ~6 s launch sequence — themed
text on the BMBT, the phone LED blinking red as "ARMED", and a 5‑4‑3‑2‑1 countdown — then
restores everything. Off by default. Purely display/indicator level; no vehicle actuator is
touched.

The sequencer shape below is what makes the doc's other nine rows cheap to add later.

---

## Constraints discovered (these shape the design)

- **The I-Bus TX ring silently drops frames.** 24 slots; on overflow the frame is discarded
  with no retry and no caller notification (`docs/BUGS.md` A2, `lib/ibus.c:1226-1229`). A
  dropped *restore* frame is the real hazard — it strands the LED blinking or a number in the
  cluster. → Budget **≤1 frame per tick, ~1 frame/second**, and issue each restore step as
  its own tick rather than one burst.
- **Timer slots are tight but not exhausted.** `TIMER_TASKS_MAX` is 32 (`lib/timer.h:20`)
  with **31 registration call sites** — but that is call sites, not concurrent tasks: only
  one UI module inits (bmbt 4 / cd53 1 / mid 2), and `lib/wm88xx.c` is `BOARD_VERSION_ONE`-
  gated. Runtime count is comfortably under 32.
  **Do not register-on-demand.** On exhaustion `TimerRegisterScheduledTask` logs and
  **`return 0`** (`lib/timer.c:117-121`) — and 0 is a *valid slot index*, so storing it and
  later calling `TimerUnregisterScheduledTaskById(0)` would kill whatever owns slot 0.
  Register once at init and early-return when idle, as all four bmbt tasks already do.
- **`IBusCommandTELLED()` is write-only and already owned.** There is no getter, and
  `handler/handler_bt.c:449,554,602,1052` plus `handler/handler_ibus.c:975-1057` drive it from
  BT/HFP state. The effect cannot capture-and-restore the true LED state.
- **The cluster numeric field is a low-IKE feature.** Its only production caller gates on
  `ConfigGetIKEType() == IBUS_IKE_TYPE_LOW` (`handler/handler_ibus.c:1714-1728`); the high-IKE
  branch renders text instead. `IBUS_IKE_TYPE_LOW`/`_HIGH` are `lib/ibus.h:572-573`.
- **Title writes must branch on GT variant.** `BMBTGTWriteTitle()` (`ui/bmbt.c`) picks
  `IBusCommandGTWriteTitleArea()` for old UI but `IBusCommandGTWriteTitleIndex()` + a header
  flush when `gtVersion >= IBUS_GT_MKIII_NEW_UI && moduleStatus.NAV != 0`. Calling
  `GTWriteTitleArea` unconditionally from `cli.c` would display **nothing** on a new-UI GT.
- **`ui/cli.c` holds `IBus_t *ibus` and `BT_t *bt`** (`ui/cli.h:29-38`) and includes
  `event.h`, `config.h`, `timer.h` — but **no `ui/` header**. So the sequencer lives in
  `cli.c`, and the one thing it cannot do directly — write the BMBT title correctly — is
  routed to `bmbt.c` through the existing event system.

---

## Implementation

### 1. EEPROM enable gate — `firmware/application/lib/config.h`

Add one setting byte in the free range (last used is `0x65`
`CONFIG_SETTING_LM_IO_POLL_DISABLED_ADDRESS`; `CONFIG_SETTING_END_ADDRESS` is `0x70`):

```c
#define CONFIG_SETTING_FUN_MODE_ADDRESS 0x66
```

Read with the existing `ConfigGetSetting()`. **Treat only `CONFIG_SETTING_ON` (0x01) as
enabled**, so both a zeroed cell and a virgin `0xFF` read as off. This is why no `upgrade.c`
migration block is needed — the layout is unchanged and an unknown byte is safe by
construction.

Enable with the undocumented CLI writer already in the tree (`ui/cli.c:814`):
`SET BYTE 66 01`.

### 2. Text-routing event — `firmware/application/mappings.h`

The `UI_EVENT_*` block ends at 100 (`mappings.h:112-116`). `UI_EVENT_MAIN_DISPLAY_UPDATE` is
**not** handled by `bmbt.c` (only `cd53.c`, `mid.c`, `menu_singleline.c`), so add:

```c
#define UI_EVENT_FUN_TEXT 101
```

Payload is a `char *` cast to the event's data pointer, or `0` to mean "release the display".

### 3. BMBT side — `firmware/application/ui/bmbt.c`

Register a callback for `UI_EVENT_FUN_TEXT` alongside the existing `EventRegisterCallback`
calls (~`ui/bmbt.c:218`). The handler:

- With a text payload: call the existing `BMBTGTWriteTitle(context, text, 1)` — this is the
  whole reason the text is routed here, since it already picks the right GT variant and
  flushes — and set `context->mainDisplay.timeout` to hold the scroller off for the effect's
  duration (the countdown in `BMBTTimerScrollDisplay` is in 500 ms ticks).
- With a `0` payload: set `context->mainDisplay.index = 0`. **Required, not optional.**
  `BMBTTimerScrollDisplay` only rewrites a short title when `index == 0` and sets `index = 1`
  after writing — so without this reset the effect text would stay on screen until the next
  *track change*, not for 6 seconds.

### 4. Effect state — `firmware/application/ui/cli.h`

Add to `CLI_t` (line 29):

```c
uint8_t funTaskId;
uint8_t funTicks;  // CLI_FUN_OFF when idle
```

and near the other CLI defines:

```c
#define CLI_FUN_OFF       0xFF
#define CLI_FUN_TICK_MS   250
#define CLI_FUN_TICKS_END 24   // 24 * 250ms = 6s
```

`0xFF` as an idle sentinel matches the established idiom (`BMBT_MENU_HEADER_TIMER_OFF`,
`ui/bmbt.h:121`).

### 5. Registration + trigger — `firmware/application/ui/cli.c`

In `CLIInit`, next to `terminalReadyTaskId` (`ui/cli.c:43`), set `cli.funTicks = CLI_FUN_OFF`
and register the sequencer permanently:

```c
cli.funTaskId = TimerRegisterScheduledTask(&CLITimerFunSequence, &cli, CLI_FUN_TICK_MS);
```

Add a command branch alongside the existing ones (the chain around `ui/cli.c:766`,
`UtilsStricmp(msgBuf[0], "REBOOT")`):

```c
} else if (UtilsStricmp(msgBuf[0], "MISSILE") == 0) {
```

- If `ConfigGetSetting(CONFIG_SETTING_FUN_MODE_ADDRESS) != CONFIG_SETTING_ON` → reject as an
  unknown command. Keeps it genuinely hidden.
- If `cli.funTicks != CLI_FUN_OFF` → already running, ignore (re-entry guard).
- Otherwise `cli.funTicks = 0`.

Do **not** add it to `HELP` — consistent with `GET BYTE`/`SET BYTE`, deliberately absent from
`HELP` (noted in `CLAUDE.md`).

### 6. Sequencer — new `CLITimerFunSequence(void *ctx)` in `ui/cli.c`

Early-return when `funTicks == CLI_FUN_OFF`. Otherwise one frame per step:

| Tick | Elapsed | Action |
|------|---------|--------|
| 0  | 0 s | `EventTriggerCallback(UI_EVENT_FUN_TEXT, "MISSILE LAUNCH INITIATED")` |
| 1  | 0.25 s | `IBusCommandTELLED(ibus, IBUS_TEL_LED_RED_BLINK)` — `0x03`, the LED blinks **in hardware**, so one frame buys the whole effect |
| 2, 6, 10, 14, 18 | 0.5–4.5 s | countdown `5`,`4`,`3`,`2`,`1` at 1 Hz (every 4 ticks) |
| 22 | 5.5 s | `IBusCommandIKENumbericDisplayClear(ibus)` (low IKE only) |
| 23 | 5.75 s | `IBusCommandTELLED(ibus, IBUS_TEL_LED_OFF)` |
| 24 | 6 s | `EventTriggerCallback(UI_EVENT_FUN_TEXT, 0)`; `funTicks = CLI_FUN_OFF` |

**Countdown rendering branches on cluster type:**
- `ConfigGetIKEType() == IBUS_IKE_TYPE_LOW` → `IBusCommandIKENumbericDisplayWrite(ibus, n,
  IBUS_DATA_IKE_NUMERIC_X1)`. This exact call and mode constant are proven in production by
  the PDC visual-distance path (`handler/handler_ibus.c:1718-1723`); the helper BCD-encodes
  for you.
- High IKE → send the countdown as text through `UI_EVENT_FUN_TEXT` (`"LAUNCH IN 5"` …)
  instead. Avoids `IBusCommandIKECheckControlDisplayWrite`, which writes **persistent** text
  (`IBUS_DATA_IKE_CCM_WRITE_PERSIST_TEXT`, `0x36`) and would leave a fake warning in the dash
  if its clear were dropped.

**LED restore is `IBUS_TEL_LED_OFF`, not a captured value** — there is no getter. The owning
handlers re-assert the true state on the next BT/ignition event
(`handler/handler_ibus.c:1019-1057`), so the LED is briefly off until then. Note this in the
commit message; it is a deliberate accepted limitation, not an oversight.

Use plain English string literals, **not** new `LOCALE_STRING_*` entries: there are 96 locale
strings and adding one means editing the table for all 13 languages (`lib/locale.c`) for an
English-language film gag.

### 7. Release chores

Per `CLAUDE.md` / `docs/RELEASING.md`: bump `FIRMWARE_FORK_TAG` in `lib/config.h` before
flashing, and add a `docs/CHANGELOG.md` entry for the new tag. On-device `VERSION` is the only
reliable check that a flash took — the build date stays stale.

Also worth a one-line correction in `docs/IMPROVEMENTS.md:376` so the next reader isn't sent
after `IBusCommandHazardLights()` again.

---

## Files to touch

- `firmware/application/lib/config.h` — one setting address, `FIRMWARE_FORK_TAG` bump
- `firmware/application/mappings.h` — one event ID
- `firmware/application/ui/cli.h` — two `CLI_t` fields, three defines
- `firmware/application/ui/cli.c` — task registration, `MISSILE` branch, `CLITimerFunSequence()`
- `firmware/application/ui/bmbt.c` — one `EventRegisterCallback` + a short handler
- `docs/CHANGELOG.md`, `docs/IMPROVEMENTS.md` — entry + correction

No new source files. No changes to `lib/ibus.c` or any handler.

---

## Verification

**Build:** regenerate makefiles first — plain `make` fails because `nbproject/Makefile-*.mk`
are gitignored:
```bash
/opt/microchip/mplabx/v6.30/mplab_platform/bin/prjMakefilesGenerator.sh firmware/application
PATH=/opt/microchip/xc16/v2.10/bin:$PATH make -C firmware/application CONF=application
```

**Bench (no car) — what can genuinely be checked:**
- `VERSION` reports the new fork tag.
- `MISSILE` before enabling → rejected. `SET BYTE 66 01`, then `MISSILE` → accepted.
- `MISSILE` twice within 6 s → second ignored, no double sequence.
- With `SET LOG IBUS ON`, confirm cadence is ~1 frame/second and that `IBus TX Overflows` in
  `GET ERR` does **not** increment during a run.
- Power-cycle after a run → `GET ERR` shows no new traps; the setting persists.
- Log `TimerRegisteredTasksCount` once after init to confirm the real runtime task count is
  still under 32 with the new permanent task.

**Requires the car (not bench-verifiable):** the countdown needs a live IKE and the LED needs
the ANZV, so the 5‑4‑3‑2‑1 and the red blink can only be confirmed in the car with ignition
on. The BMBT title write needs BlueBus to own the screen. Arm `SET LOG IBUS ON` beforehand
(it persists to EEPROM) and read the capture afterwards rather than judging by eye.

**Characterise before trusting the countdown:** confirm this car's `ConfigGetIKEType()`. If it
reports `IBUS_IKE_TYPE_HIGH`, the numeric path is never exercised and the text fallback is
what actually ships — check which branch ran in the log before claiming the countdown works.

**Regression check:** the sequence must leave no residue — phone LED back under handler
control, cluster numeric field clear, and the track title scrolling normally again.

---

## Decisions taken during planning (for the next reader)

| Question | Decision |
|---|---|
| Lamp/hazard flash | **Out.** Only effect that touches a vehicle module; DIA bulb-override, no "both blinkers", contradicts the doc's own safety claim. |
| Audio (beep / mute) | **Out.** No BM83 primitive exists. |
| Check Control dash warning | **Out.** Writes persistent text; a dropped clear leaves a fake warning in the cluster. |
| Nav map slam-zoom | **Out.** Not selected. |
| Effects shipped | BMBT title text + phone LED red blink + 5‑4‑3‑2‑1 countdown. |
| Access | CLI `MISSILE`, gated on EEPROM `0x66`, off by default. No submenu, no long-press. |
| Other nine menu rows | Out of scope; the sequencer makes them cheap later. |
