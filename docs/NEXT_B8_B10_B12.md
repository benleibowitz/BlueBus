# Handoff — B8 / B10 / B12: BT reconnect + device-identity bugs

**Status 2026-08-25: all three are FIXED IN THE TREE and NOT YET FLASHED.** The rest of this
document is the design record for how they were fixed — read it only if a test fails or you
need the reasoning. **If you are starting cold, do the section immediately below and nothing
else.**

Unit: Serial 8852, HW rev **2** (BM83), BMBT UI, **one** paired phone at PDL index 0.

---

## ▶ NEXT SESSION — flash `-bl6` and verify, then merge

**Where the work is.** Branch `fix/b10-b12-device-identity-gate`, 6 commits, **not merged**.
Builds clean (`-Werror`); version string is `1.4.35-bl6`. Nothing has ever run on hardware —
every claim below is verified by inspection and compilation only.

### 1. Build and flash

Follow `docs/RELEASING.md` + the flashing gotchas in `CLAUDE.md`. Short version: if the app
answers `VERSION` on the CLI, use the easy path — send `BOOTLOADER\r` at 8N1, close the port,
then `.venv/bin/python utility/console_firmware_tool.py --firmware <hex> --start`. **Confirm
the flash took by the `VERSION` string reading `1.4.35-bl6`** — the build date stays stale.

### 2. Capture evidence BEFORE anything else

```
GET ERR          # capture first -- RESET BT destroys these counters
GET BYTE 64      # EEPROM LAST_CONNECTED_DEVICE (see step 5)
SET LOG BT ON    # persists to EEPROM, so arm it before the drive
```

### 3. Re-pair the phone, then run the three tests

Ignition **on** — several BT paths early-return when the firmware thinks it is off. Re-pairing
matters: under the old firmware the B8 sentinel only latched after a *successful* pairing, and
any reboot masked it.

| Test | Do this | Pass |
|---|---|---|
| **B12** | Connect the phone, turn phone Bluetooth **off**, look at the BlueBus header | Reads "No Device" (was: still showed the phone's name) |
| **B10** | While disconnected: BMBT → Devices → tap the phone | A connection attempt appears in the log (was: silent no-op) |
| **B8** | Connect, then turn phone Bluetooth **off for 2 minutes** and watch the log | Link-back attempts roughly every 5 s / per the 15 s `BT_CONNECTION_TIMEOUT_MS` backpressure (was: nothing at all) |

Phone Bluetooth **off** is what makes B8 clean — anything in the log is BlueBus-initiated,
with no iOS auto-reconnect to confuse it.

### 4. Two extra checks this fix introduced

- **Failed pairing, and Pairing Mode toggled off without pairing** → confirm link-back attempts
  resume in both cases. These are entrances the superseded plan would have missed.
- **⚠️ Pairing timeout — the one genuinely open question.** Enter Pairing Mode, walk away, let
  it expire, and watch the log for `BT: Pairing Error`. **If that line does NOT appear**, the
  BM83 stays silent on timeout, `bt->discoverable` sticks `ON`, and the reconnect gates stay
  shut until the next ignition-off. The fix is then one line — clear `discoverable` in the
  `LINK_STATE_STANDBY` case at `bt_bm83.c:1314`. See the correction under "The change" below.

### 5. Check for the poisoned EEPROM byte (B14)

`GET BYTE 64` reads `CONFIG_SETTING_LAST_CONNECTED_DEVICE`. **Expect `0x00`–`0x07`.** If it
reads **`0x0F`** (or anything `>= 0x08`), the old B8 sentinel poisoned it — `handler_bt.c:527`
persists the cursor and is not gated by the reconnect guard, so a latched `0xF` could be
written on a phone-initiated connect. `handler_ibus.c:988-991` then indexes `pairedDevices[15]`
on an 8-element array every ignition-on. Fix on the spot with `SET BYTE 64 00`, and note that
`-bl6` removes the *source* but cannot clean a byte that is already wrong. The bounds check
itself is **B14 in `docs/BUGS.md`, still unfixed.**

### 6. On success

Merge the branch to `master` with a message recording the in-car verification (see commit
`94c045e` for the house style), update the `1.4.35-bl6` CHANGELOG entry to drop its "NOT yet
flashed" line, and flip the B8/B10/B12 headings in `docs/BUGS.md` to `FIX VERIFIED IN CAR`.

**Then the next work item is `docs/NEXT_B7_H1.md`** (AVRCP half-connection — the "car is
silent" bug, and the highest-impact one left). Start with its half #2: key the CDC status sent
to the RAD on **A2DP** rather than AVRCP-derived playback state. That needs no Microchip spec
answer and turns a total failure into a degraded one. B12 being fixed is what makes B7
diagnosable at all — the header is now a trustworthy signal.

---

---

## Why these three are one work item

**B10 and B12 share a single root cause**, and B8 is independent but lives in the same
reconnect path, so they're worth doing in one pass with one bench session.

| | Defect | Root cause |
|---|---|---|
| **B8** | After a *successful* pairing, `btSelectedDevice` sticks at `NONE` — BlueBus stops initiating reconnects | `PAIRING_OK` never fires `BT_EVENT_PAIRING_STATUS` |
| **B10** | Devices-menu tap is a no-op with one paired phone | `deviceIndex` is *cleared to 0*, not invalidated |
| **B12** | Header claims a connected device whenever paired device 0 has a name | same as B10, plus no status check at all |

---

## Bench/car results — 2026-08-27, `1.4.35-bl6` flashed

Flashed in-car over USB via the `BOOTLOADER` latch path. `VERSION` confirms `1.4.35-bl6`;
EEPROM survived (UI mode and settings intact). Post-flash `GET ERR`: all traps 0, `IBus TX
Overflows/Abandons: 0`. `--start` booted the app on its own, contrary to the CLAUDE.md warning
that a headless flash strands the unit in the bootloader — build date still stale at `23/26`,
as expected.

| Check | Result |
|---|---|
| **B12** header goes to "No Device" on disconnect | ✅ **PASS** (in car) |
| Reconnect machinery alive (positive control) | ✅ **PASS** — see below |
| **B8** discriminating test | ✅ **PASS** (second run — see below) |
| **B10** on-screen Devices tap | ⏳ not tested |
| Pairing **timeout** → `BT: Pairing Error`? | ⏳ not tested — the one open question |
| **B14** poison byte (`GET BYTE 64`) | `0x00` before *and* after the flash — **not armed on this unit** |

**B12 also closed a design caveat.** The header showed the phone's name while connected, which
means `ACL_CONN` really does arrive and `activeDevice.status` really is set in the ordinary BM83
flow. That was the "set side" question left open at the bottom of this document. It does *not*
yet cover the `LINK_BACK_ACL` path, which needs a link-back rather than a fresh connect.

**Positive control (3.5 min capture, phone Bluetooth off throughout).** BlueBus emitted **19**
`BM83_CMD_PROFILES_LINK_BACK` frames —
`AA 00 0A 17 05 FF 06 17 D1 BA 75 79 4C F9` = cmd `0x17`, `LINK_BACK_MAC_ID`,
`PROFILES_A2DP_HF`, MAC little-endian `4C7975BAD117` (the iPhone). First one fired 52 ms after
`BT: Device Disconnected` (the `handler_bt.c:445` path), then every **10.42–10.43 s**.

> **Cadence correction:** the test plan below predicts "roughly every 5 s". Observed is
> **~10.43 s**, and that is correct, not a fault. `HANDLER_INT_DEVICE_SCAN` is 5000 ms
> (`handler_common.h:48`) and the attempt lands on every *other* tick — the intervening tick is
> consumed by the `btStatus == HANDLER_BT_STATUS_CONNECTING` early-return at `handler_bt.c:447`.

### ✅ B8 discriminating test — PASS (second run, same session)

Sequence: phone connected → **Pairing Mode on** (phone disconnects) → **Pairing Mode off**, with
nothing paired → phone Bluetooth **off** → 2-minute capture.

That entry latched the `-bl5` sentinel by *two* routes (`HandlerUICloseConnection`,
`handler.c:107`, and `PAIRING_STATUS(ON)`, `handler_bt.c:608`), and the toggle-off fires **no**
BM83 status event, so on `-bl5` nothing could have cleared it — the scan timer would have stood
down until a reboot.

Result: **5 link-back frames** at 787387 / 797812 / 808238 / 818665 / 829093 ms — the same
10.425–10.428 s cadence. On `-bl5` this capture is empty. Log:
`~/bluebus-capture-20260827-b8-verified.log`.

**Bonus confirmation:** `DEBUG: BT: Standby On` appears 5×, once per attempt — the
`handler_bt.c:917` standby re-arm branch is executing. That is the gate described above as
unable to self-rescue on `-bl5` (it was blocked by the very latch it needed to clear). So the
run exercises two of the three converted gates, and demonstrates that
`BM83CommandPairingDisable` (`bt_bm83.c:349`) does set `discoverable = OFF` synchronously —
the mechanism the whole fix rests on.

**Still open:** the **timeout** path. Toggling Pairing Mode off is not the same as letting it
expire; only the latter exercises the `LINK_STATE_STANDBY` gap. Enter Pairing Mode and walk
away, then check for `BT: Pairing Error`.

### Superseded — why the first run did not count

The capture above proves the reconnect path works on `-bl6`, but **`-bl5` would very likely have
behaved identically**, because the B8 sentinel was never latched: the unit was flashed (a reboot,
which resets the cursor to `0`) and then simply reconnected. No pairing, and no entry into
Pairing Mode. The precondition this document already warns about was not met.

**To actually discriminate**, with the phone connected: enter **Pairing Mode** from the Devices
menu (this is what fired `CLOSE_CONNECTION` and latched `NONE` on `-bl5`), pair **nothing**,
then either toggle it back off *or* let it expire — the two paths test different code — and then
leave the phone's Bluetooth off and watch. Link-back frames resuming = B8 fixed. Letting it
expire also answers the timeout question in the same run: no `BT: Pairing Error` line means the
`LINK_STATE_STANDBY` gap is real.

Also seen in the capture, unrelated and expected: one
`WARNING: BT: Music Control 05 - AVRCP link unopened` + `Command 04 NAK: 01` pair — that is
**B7/H1**, still open, matching the pre-flash counters (`Music Cmd w/o AVRCP: 4`, `NAKs: 4`).

---

## B8 — reconnect machinery disarmed by a successful pairing

**Mechanism.** `BM83_DATA_BTM_STATUS_PAIRING_ON` (`lib/bt/bt_bm83.c:879-884`) fires
`BT_EVENT_PAIRING_STATUS(ON)`; `HandlerBTPairingStatus` (`handler/handler_bt.c:604-612`)
parks `btSelectedDevice` at `HANDLER_BT_SELECTED_DEVICE_NONE` (`0xF`,
`handler/handler_common.h:20`). Only the `else` branch restores it to `0` — and
`PAIRING_OK` (`bt_bm83.c:894-900`) **fires no event at all**. Only `PAIRING_NOK`
(`:902-907`) does. So a *successful* pairing leaves the sentinel latched.

**What that disarms** — three guards keyed on `btSelectedDevice != NONE`:
1. `handler_bt.c:943` — `HandlerTimerBTScanDevices`, the 5 s reconnect poll. **BlueBus stops
   reaching out entirely.**
2. `handler_bt.c:917` — the standby branch that re-arms `BTCommandSetConnectable(ON)`.
3. `handler_bt.c:445` — reconnect from the disconnect handler (note `:444`, the
   `SetConnectable(ON)` call, runs *before* the guard, so it still fires).

**Second entrance:** `HandlerUICloseConnection` (`handler.c:103-113`), triggered by
`UI_EVENT_CLOSE_CONNECTION` when Pairing Mode is switched on with a device connected
(`ui/bmbt.c:3515-3517`), also parks it at `NONE`. Any fix must cover both.

**Third entrance (found 2026-08-24):** toggling Pairing Mode *off* again without pairing.
`ui/bmbt.c:3509-3511` only calls `BTCommandSetDiscoverable(OFF)`, and
`BM83ProcessEventBTMStatus` has **no** pairing-off/timeout case — the only pairing cases are
`PAIRING_ON` (`bt_bm83.c:879`), `PAIRING_OK` (`:894`) and `PAIRING_NOK` (`:902`). So no
`BT_EVENT_PAIRING_STATUS`/`OFF` ever fires and the sentinel stays latched until reboot.
Fix direction #1 below (fire the event from `PAIRING_OK`) does **not** cover this entrance —
only the scan-timer fallback does. Same for a `PAIRING_ON` that simply times out.

**The latch cannot self-rescue.** `handler_bt.c:916-917` — the `STANDBY_ON` branch that would
re-arm `BTCommandSetConnectable(ON)` and re-trigger the scan — is *itself* gated on
`btSelectedDevice != NONE`. The one path that could clear the condition is disabled by the
condition, which is why it persists for the rest of the ignition cycle.

**Note it is a half-lockout, not a full one.** On an ordinary drop the BM83 emits `ACL_DISCO`
(`bt_bm83.c:1007`), which fires `DEVICE_DISCONNECTED` (`:1015`) → `handler_bt.c:444` re-arms
connectable ungated. So the *phone* can still initiate. B8 costs BlueBus's own initiative.
There is also one ungated reconnect on the **ignition-on** transition
(`handler/handler_ibus.c:988-991` connects to `CONFIG_SETTING_LAST_CONNECTED_DEVICE`
regardless of the sentinel), so a latched unit still links back once per key cycle.

---

## B8 — agreed design (2026-08-24)

### Root cause, restated

`btSelectedDevice` is **not a user selection** — it is a 4-bit round-robin cursor over the PDL
(`handler/handler_common.h:139`; incremented `handler_bt.c:190`/`:195`, wrapped to
`0..pairedDevicesCount-1` at `:199`). The value `0xF` overloads that cursor with a second,
unrelated meaning: *"suppress auto-reconnect."* **The overload is the bug.** A cursor is reset
by ordinary operation; a suppression flag needs deliberate clearing, and only one of the four
exits from pairing mode clears it.

**All three `UI_EVENT_CLOSE_CONNECTION` call sites fire only on pairing-mode entry** —
`ui/cd53.c:363`, `ui/mid.c:474`, `ui/bmbt.c:3517`. There is no "user explicitly disconnected"
semantic anywhere in the tree. So the suppression the sentinel encodes is *exactly*
"the user is pairing", and the codebase already tracks that as derived state: `bt->discoverable`.

### The change

Replace the three latched-sentinel gates with the derived pairing state:

| Site | Today | Becomes |
|---|---|---|
| `handler_bt.c:445` | `btSelectedDevice != NONE` | `bt->discoverable == BT_STATE_OFF` |
| `handler_bt.c:917` | `btSelectedDevice != NONE` | `bt->discoverable == BT_STATE_OFF` |
| `handler_bt.c:943` | `btSelectedDevice != NONE` | `bt->discoverable == BT_STATE_OFF` |

Then drop the sentinel writes at `handler.c:107` and `handler_bt.c:608`/`:610`, and retire
`HANDLER_BT_SELECTED_DEVICE_NONE` (`handler_common.h:20`) entirely. `btSelectedDevice` goes
back to being purely a cursor, always in `0..pairedDevicesCount-1`.

This covers three of the four entrances outright — successful pairing (`bt_bm83.c:896`),
pairing error (`:904`) and pairing mode toggled off (`:349`) all end with
`discoverable == OFF`.

**⚠️ Correction 2026-08-25 — the pairing *timeout* entrance is NOT verifiably closed.** An
earlier revision of this section claimed all four; that was wrong and is retracted. There is no
BM83 status for pairing-off/timeout: the BTM status space has only `PAIRING_ON` (`0x01`),
`PAIRING_OK` (`0x03`) and `PAIRING_NOK` (`0x04`) (`bt_bm83.h:227-230`), and on the link-status
side `BM83ProcessEventReadLinkStatus` sets `discoverable = ON` for
`LINK_STATE_PAIRING_ON` (`:1312`) and `= OFF` only for the **connected** states (`:1330`) —
`LINK_STATE_STANDBY` (`:1314-1324`) leaves it untouched. So if pairing mode expires and the
module drops back to standby *without* emitting `PAIRING_NOK`, `bt->discoverable` stays `ON`
and the new gates stay shut. **Whether the BM83 emits `PAIRING_NOK` on timeout is a module
behaviour question — not answerable from this tree, do not guess.** Confirm on the bench:
enter Pairing Mode, walk away, and watch for `BT: Pairing Error` in the log.

Two things keep this from being serious, and neither existed before:
- **It is not a regression.** The old sentinel latched on that same timeout and cleared only on
  a reboot or a device tap (`handler.c:132`).
- **It self-heals every key cycle.** `handler/handler_ibus.c:887-888` forces
  `BTCommandSetDiscoverable(OFF)` on ignition-off whenever `discoverable == ON`, and a user
  toggling Pairing Mode off clears it immediately. The old latch survived both.

If the bench shows the BM83 stays silent on timeout, the fix is a local one: clear
`discoverable` in the `LINK_STATE_STANDBY` case at `bt_bm83.c:1314`, which is where the module
tells us pairing is over.

### Explicitly dropped from the earlier plan

- **The `PAIRING_OK` event is no longer needed.** `PAIRING_OK` already sets
  `bt->discoverable = BT_STATE_OFF` (`bt_bm83.c:896`), so suppression lifts on its own. Firing
  `BT_EVENT_PAIRING_STATUS` from that case would be redundant. *Do not implement both halves —
  the earlier "fix direction" above is superseded.*
- **The `CONFIG_SETTING_LAST_CONNECTED_DEVICE` fallback is not needed either.** It existed to
  give the scan timer something to try when the cursor was poisoned; with the cursor always
  valid there is nothing to fall back from. Seeding the cursor from that setting at
  `handler.c:40` is a *separate* preference improvement — keep it out of this diff.

### Decisions made

- **`HandlerBTPairingStatus` (`handler_bt.c:604-612`) is kept, trimmed to just
  `TimerTriggerScheduledTask(context->deviceScanTimerId)` on the `OFF` branch.** The sentinel
  writes go; the prompt retry after `PAIRING_NOK` stays. Without it the retry waits up to 5 s.
- **No UI files are touched.** An earlier draft proposed reordering
  `BTCommandSetDiscoverable(ON)` ahead of the `CLOSE_CONNECTION` trigger to avoid a race where
  `ACL_DISCO` lands while `discoverable` is still `OFF`. **That race does not exist:** both
  modules set `bt->discoverable` *synchronously at function entry*, before the command is even
  sent (`bt_bm83.c:333`, `bt_bc127.c:334`). By the time the async `ACL_DISCO` is parsed,
  `discoverable` is already `ON`.
- **`:526` cannot persist a poison index.** `ConfigSetSetting(LAST_CONNECTED_DEVICE,
  btSelectedDevice)` is safe because the cursor is wrapped at `:199` before every use. Worth
  re-checking after the gate at `:445` is removed, since that gate is what keeps `0xF` away
  from it today.

### New failure mode this trades for (accepted)

The gate now follows module state instead of a latch, so **if `bt->discoverable` ever sticks
`ON`, the same lockout returns by a different route.** This is still strictly better than
today: `BM83CommandPairingDisable` (`bt_bm83.c:349`) and `BC127CommandBtState`
(`bt_bc127.c:334`) both set it `OFF` locally and immediately, so a user toggling Pairing Mode
off always recovers — whereas today *nothing* short of a reboot does.

### Verification

Unchanged from the test plan below, plus one addition: after a **failed** pairing and after
toggling Pairing Mode **off without pairing**, confirm link-back attempts resume. Those are
the two entrances the superseded plan would have missed.

---

## B10 + B12 — `deviceIndex` is cleared, not invalidated

`BTClearActiveDevice` (`lib/bt/bt_common.c:26-28`) assigns `BTConnectionInit()`, which
`memset`s to zero (`:94-102`). So after **any** disconnect, `activeDevice.deviceIndex == 0`
— indistinguishable from "paired device 0 is active".

Consequences:
- **B12** — `BMBTHeaderWrite` (`ui/bmbt.c:729-734`) prints
  `pairedDevices[activeDevice.deviceIndex].deviceName` and tests only `strlen(...) > 0`.
  Never checks `activeDevice.status`, `bt->status`, or the profile ids.
- **B10** — `ui/bmbt.c:3541` only raises `UI_EVENT_INITIATE_CONNECTION` when
  `activeDevice.deviceIndex != selectedDeviceId`. With one phone (index 0) that is `0 != 0`
  → the tap does nothing, silently.
- **B10 also affects the CD53/MID menu** (resolved 2026-08-23, previously an open question):
  `ui/menu/menu_singleline.c:1353` has the **identical** guard, and `:1337` uses the same
  comparison to render "already connected". Fix both.
- Cosmetic sibling: the Devices-menu "connected" asterisk (`ui/bmbt.c:1056`) is painted on
  device 0 unconditionally.

### ⚠️ Design constraint — do NOT just add an out-of-range sentinel

`docs/BUGS.md` B10/B12 originally suggested giving `BTConnectionInit()` a
`deviceIndex = BT_DEVICE_INDEX_NONE` sentinel. **That is the wrong first move.** There are
**21 readers of `activeDevice.deviceIndex`**, and many use it directly as an array index into
`pairedDevices[]` with no bounds check — e.g. `ui/bmbt.c:729, 2006, 2852`,
`handler/handler_bt.c:507, 558, 1079`, `lib/bt.c:252`, `lib/bt/bt_bc127.c:606, 1650, 1776`,
`lib/bt/bt_bm83.c:1362`. An out-of-range sentinel turns every one of those into an
out-of-bounds read.

**Preferred fix:** leave the cleared value at `0` and gate the *display and selection* sites
on `activeDevice.status == BT_DEVICE_STATUS_CONNECTED` instead. That is a small, local change
at the four sites that actually care (`bmbt.c:729`, `:1056`, `:3541`,
`menu_singleline.c:1337`/`:1353`) and cannot break any indexing reader.

If a sentinel is still wanted later, it must be a separate audited pass over all 21 sites.

Caveat worth checking on hardware: `activeDevice.status` is only ever set to
`BT_DEVICE_STATUS_CONNECTED` at `bt_bm83.c:1030` (`ACL_CONN`) and `bt_bc127.c:1648, 1912`.
Confirm it is actually set in the ordinary BM83 connect flow before relying on it as the gate
— if `ACL_CONN` doesn't always arrive, gate on `a2dpId != 0` instead.

**Update 2026-08-24 — half of that caveat is now closed from code:**
- **Clear side: confirmed good.** `BM83_DATA_BTM_STATUS_ACL_DISCO` (`bt_bm83.c:1007`) calls
  `BTClearActiveDevice(bt)` at `:1010`, which `memset`s the whole `BTConnection_t` — so
  `status`, `a2dpId` and `deviceIndex` all fall together on a disconnect. A status gate
  cannot produce a false *positive*.
- **Set side: one concrete suspect remains.** `BM83_DATA_BTM_STATUS_LINK_BACK_ACL`
  (`:1038-1041`) sets `bt->status = BT_STATUS_CONNECTED` but **not**
  `activeDevice.status`. If an auto-reconnect can complete via link-back without a following
  `ACL_CONN` (`:1028`), a pure status gate would show "No Device" on a genuinely connected
  phone. Not yet observed — watch for it on the bench.
  An `|| a2dpId != 0` clause was written and then **dropped**: in that stale state
  `HandlerTimerBTScanDevices` (`handler_bt.c:942`) is blocked by
  `bt->status == BT_STATUS_DISCONNECTED` anyway, so a correct header would not make the tap
  work, and the clause was unvetted on BC127. The gate is therefore `status == CONNECTED`
  as originally prescribed, behind one helper (`BTHasActiveDevice`, `lib/bt/bt_common.c`) so
  the bench can retune it in one line if link-back really does skip `ACL_CONN`.
- **Residual B12 hole, not fixed.** `BM83_DATA_BTM_STATUS_POWER_OFF` (`bt_bm83.c:873-877`)
  sets `bt->status = BT_STATUS_OFF` but never calls `BTClearActiveDevice`, so
  `activeDevice.status` stays `CONNECTED`. The B12 test below (phone Bluetooth off →
  `ACL_DISCO`) is fixed; a BM83 **power-off** still leaves a stale name in the header.

**Mid-connect wrinkle for the selection sites.** `BTCommandConnect` (`lib/bt.c:188-189`)
calls `BTClearActiveDevice()` and *then* sets `deviceIndex`, so during CONNECTING the index is
valid while the status is not `CONNECTED`. That is correct for the header (shows "No Device"
mid-connect), but it means a gated `bmbt.c:3541` will re-fire `UI_EVENT_INITIATE_CONNECTION`
if the user taps the device again mid-connect. Confirm the 15 s `BT_CONNECTION_TIMEOUT_MS`
backpressure absorbs the repeat; not a blocker.

---

## How to verify (all deterministic, no waiting for an intermittent failure)

From `docs/CAR_CAPTURE_BT.md`, Tests A–C. Ignition must be **on** — several BT paths
early-return when the firmware thinks it is off.

- **B12** — connect the phone, turn phone Bluetooth **off**, look at the BlueBus header.
  Broken = still shows the phone's name. Fixed = "No Device".
- **B10** — while disconnected, BMBT → Devices → tap the phone. Broken = nothing happens.
  Fixed = a connection attempt appears in the log.
- **B8** — with `SET LOG BT ON`, connect, then turn phone Bluetooth **off for 2 minutes** and
  watch. The phone being off is what makes this clean: anything in the log is BlueBus-initiated,
  with no iOS auto-reconnect to confuse it. Broken = no link-back attempts at all.
  Fixed = attempts roughly every 5 s / per the 15 s `BT_CONNECTION_TIMEOUT_MS` backpressure.

Re-pair the phone before testing B8 — the sentinel only latches after a *successful* pairing,
and a reboot resets `btSelectedDevice` to 0 (`handler.c:40`), masking it.

## Traps

- **`RESET BT` zeroes the `GET ERR` breadcrumbs** — capture `GET ERR` before resetting.
  Counters saturate at `0xFE`.
- **The BMBT header is not a diagnostic signal** until B12 is fixed — that is the whole point
  of B12, and it misled a full round of diagnosis in the last session.
- Don't confuse a B8 symptom with **B13** (fixed): B13's tell is `IBus TX Abandons` climbing
  and `ERR_RTX` on a live bus; B8 shows a healthy bus with no link-back frames.
