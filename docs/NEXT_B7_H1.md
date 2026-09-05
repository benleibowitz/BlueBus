# Handoff — B7/H1: AVRCP half-connection (A2DP up, control channel down)

**Status 2026-09-05 (flashed):** recovery watchdog **flashed to the bench unit as
`1.4.40-bl9`** from branch `fix/b7-avrcp-watchdog` (commit `1a2945d`). *Running on the
device, but not yet verified in the car — no drive has exercised it.* A code review before
the first flash changed the watchdog's semantics in two ways (see "What is on this branch"),
so the briefly-built `-bl8` hex was retired unflashed and the tag moved to `-bl9`. Read
`docs/BUGS.md` B7 for the full history; this file is the "pick it up cold" summary.

> ### Read this before you touch anything
>
> **The device IS running this branch as of 2026-09-05.** `VERSION` reads `1.4.40-bl9`, and
> `GET ERR` shows the `BM83 AVRCP Recoveries` line, which only exists in this build — that
> line's presence is the quickest proof you are on the right firmware. If `VERSION` reads
> `-bl7` (the upstream 1.4.40 sync, which contains none of the B7 work), something reflashed
> the unit and every result below is meaningless.
>
> **Armed for the drive on 2026-09-05:** `SET LOG BT ON` is set, all `GET ERR` counters were
> zeroed with `RESET BT`, and autoplay is ON (`GET BYTE 40` = `0x01`) — so the silent-car
> variant will self-arm through the autoplay path without a button press.
>
> **This branch was rebased onto `master` on 2026-08-28** and has not been re-reviewed since.
> It was written against `1.4.35`, and originally called itself `-bl7` — a tag the upstream
> sync has since taken *and flashed*. It was then briefly `-bl8` (built, never flashed) and
> is now `-bl9`. Watch for both numbers in stale notes.
>
> **One merge hazard already bit and was fixed by hand:** `lib/config.h` auto-merged *wrongly*.
> Both sides made the identical `-bl6` -> `-bl7` edit, so git accepted it silently and produced
> a second build calling itself `1.4.40-bl7`. `git merge-tree` reported no conflict. If you
> rebase this branch again, **re-check `FIRMWARE_FORK_TAG` by eye** — a clean merge is not
> evidence the version is right.
>
> **What the rebase did and did not touch.** Only `docs/CHANGELOG.md` conflicted.
> `handler_bt.c`, `handler_common.h` and `config.h` auto-merged. The watchdog body came
> through intact, and its stand-downs read `bt->callStatus` / `bt->scoStatus` — BT-layer
> struct fields, *not* the `HandlerBTCallStatus` function that upstream's `1d0946d` call-volume
> refactor re-signatured, so there is no semantic drift there. EEPROM `0xA9` does not collide
> with the `0xA2`-`0xA8` block on master. Builds clean under `-Werror -Wall`. **A clean build
> and a successful flash are the only verification that has been done — no drive yet.**
>
> **Counters read off the device immediately before the `-bl9` flash** (2026-09-05, after a
> week on `-bl7`): `BM83 Music Cmd w/o AVRCP: 50`, `BM83 Command NAKs: 49 (Last: 04 -> 01)`,
> `BM83 Max Link DB: 0`, `IBus TX Overflows/Abandons: 0`. They were 11/11 at the `-bl7` flash
> on 2026-08-28, so the half-link fault fired ~39 more times in a week — **strong, current
> evidence the bug is live and frequent on this unit**, and a good reason to expect the
> watchdog to get exercised quickly. All counters were zeroed with `RESET BT` after the flash,
> so a fresh drive starts from 0.
>
> **Do not implement the AVRCP -> CDC decoupling.** An earlier version of this handoff ranked
> it as the higher-leverage half of the fix. It does not exist: `cdChangerFunction` only ever
> echoes the RAD's own CDC command (`lib/ibus.c:826-833`), and the `39 00 82` frame cited as
> evidence was boot state. That correction is already reflected below.

Unit: Serial 8852, HW rev **2** (⇒ **BM83**, not BC127), UI mode Navigation (BMBT), E38,
one paired phone (iPhone, PDL index 0, MAC `4C7975BAD117`).

---

## Symptom

Phone connects and believes it is playing; car is silent, or media transport (play/pause,
next/prev) does nothing. Sometimes self-heals after the phone completes a full link.
Historically "fixed" only by clearing pairings and re-pairing.

## What is confirmed

**H2 is dead. H1 is the live mechanism.** `GET ERR` → `BM83 Max Link DB: 0` throughout, so
the database-1 placement fixed in `-bl3` is not recurring. What *is* happening is AVRCP being
down while A2DP is up. Re-confirmed live on the unit 2026-08-27 (`Music Cmd w/o AVRCP: 4`,
`Command NAKs: 4 (Last: 04 -> 01)`, plus a live
`WARNING: BT: Music Control 05 - AVRCP link unopened` in a capture).

## The silence chain (corrected 2026-08-28)

```
RAD sends START_PLAYING
  → ibus->cdChangerFunction = IBUS_CDC_FUNC_PLAYING      (lib/ibus.c:831)
  → we answer STAT_PLAYING / FUNC_PLAYING, radio unmutes  (handler_ibus.c:224/:554)
  → BTCommandPlay → BM83CommandMusicControl
  → module NAKs (04 -> 01), phone never starts streaming
  → silence on an already-unmuted input
```

⚠️ **An earlier version of this file claimed the CDC status frame goes STOP/NOT_PLAYING
because AVRCP is down, and ranked "decouple CDC play state from AVRCP" as the higher-leverage
half of the fix. That was wrong, and there is nothing there to decouple.** `cdChangerFunction`
is written in only three places — `lib/ibus.c:99` (init), `lib/ibus.c:826-833` (verbatim echo
of the RAD's own `IBUS_COMMAND_CDC_REQUEST` DB1), `ui/cli.c:916/925` (manual override) — and
the only two callers of `IBusCommandCDCStatus` both derive status from it. The captured
`39 00 82` frame (`0x82` = `FUNC_NOT_PLAYING + 0x80`) was boot state before the RAD selected
the CDC, not evidence of AVRCP coupling. Do not implement that half.

## The three firmware blind spots

1. ~~**No watchdog.**~~ **ADDRESSED, flashed as `-bl9` on 2026-09-05** — see below. (The old note that the stub ran on
   `avrcpRegisterStatusNotifierTimerId` was also wrong: that id belongs to
   `HandlerTimerBTBM83AVRCPManager` (`handler_bt.c:153`). The stub was never registered and had
   no prototype — unreachable dead code.)
2. **AVRCP is never explicitly requested on link-back.** `lib/bt.c` asks only for
   `BM83_DATA_LINK_BACK_PROFILES_A2DP` (`0x04`) or `_A2DP_HF` (`0x06`)
   (`lib/bt/bt_bm83.h:282-284`). Whether the BM83 accepts an explicit AVRCP bit
   (`0x01` is unassigned in our header) is a **Microchip spec question — not answerable from
   this tree, do not guess.** Still open.
3. **Commands are fired blind.** `BM83CommandMusicControl` (`lib/bt/bt_bm83.c:306`) logs and
   counts when `avrcpId == 0` but **still sends** (deliberate, from the `-bl3` work — a missed
   BTM status event must not itself kill transport). The module NAKs; the NAK is parsed and
   counted. The watchdog is now what acts on the resulting state.

`avrcpId` is set by the BTM status events `AVRCP_CONN` / `AVRCP_DISCO`
(`lib/bt/bt_bm83.c:964-979`) and, for A2DP/HFP only, by
`BM83ProcessEventReportLinkBackStatus` (`:1439-1466`) — note that path never touches
`avrcpId`.

## What is on this branch (`1.4.40-bl9`, flashed 2026-09-05)

`HandlerTimerBTBM83AVRCPWatchdog` (`handler/handler_bt.c`), replacing the dead
`HandlerTimerBTBM83AVRCPPlaybackState`. Registered BM83-only alongside the other BM83 timers
(`HandlerBTInit`), 1 s tick (`HANDLER_INT_BT_AVRCP_WATCHDOG`).

- Trigger: `a2dpId != 0 && avrcpId == 0` **and `btAvrcpFaultSeen`**, sustained for
  `HANDLER_BT_AVRCP_HALF_LINK_TIMEOUT` (15 s, debounced with a `TimerGetMillis()` stamp —
  AVRCP routinely lags A2DP on iOS).
  **`avrcpId` alone is not a valid trigger and an earlier cut of this branch was wrong to use
  it.** It only mirrors BTM status events, so a lost `AVRCP_CONN` frame leaves it stale-zero on
  a working link — the exact reason blind spot 3 above says `Music_Control` still sends. Gating
  a *teardown* on it re-introduced the unreliability that fix removed. `btAvrcpFaultSeen`
  (1-bit, `HandlerContext_t`) is set by `HandlerBTBM83MusicControlNoAVRCP` — the driver pressed
  a transport button and it went into a link with no AVRCP. Corroboration before destruction.
  It also removes the need to distinguish "never opened" from "opened then closed": in both, a
  press has already failed, so both deserve the same recovery.
  **This does not mean a human must press a button.** `Music_Control` has firmware-initiated
  callers, and the important one is the autoplay path in `HandlerBTDeviceLinkConnected`
  (`handler_bt.c:525-531`): it runs on `BT_LINK_TYPE_A2DP` — which arrives in the half-link
  case — and with autoplay on and the CDC selected it issues `BTCommandPlay` into the
  AVRCP-less link, arming `btAvrcpFaultSeen` the moment the fault forms. So the silent-car
  variant is self-arming; only "audio plays, buttons dead" needs a press. **Cost, accepted:**
  with autoplay off or the CDC not selected, a fault noticed only via blank metadata arms
  nothing. The other two automatic callers (`:244-249` post-call resume, `:678-683` CDC-owner
  pause) both require `playbackStatus == PLAYING`, which implies an inbound AVRCP frame has
  arrived — and that frame runs the self-heal first, so they cannot arm on a merely stale flag.
- Self-heal (`lib/bt/bt_bm83.c`, top of `BM83ProcessEventAVCSpecificRsp`): an inbound AVRCP
  response while `avrcpId == 0` sets it to 1 — such a frame can only arrive over an open AVRCP
  channel. Fixes the stale flag at the one place that proves the link is alive. Leaves
  `bt->status` untouched and does **not** re-fire `BT_EVENT_DEVICE_LINK_CONNECTED` (that would
  replay connect side effects on an established link). The watchdog's healthy-link branch
  clears `btAvrcpFaultSeen`, so a self-heal disarms it as well as an `AVRCP_CONN` would.
- Action: `BTClearMetadata` + `BTCommandDisconnect`. The existing scan timer reconnects via
  the normal link-back path; `BT_CONNECTION_TIMEOUT_MS` is the backpressure. This reuses the
  disconnect/reconnect primitive proven on this unit during the B8 work rather than re-issuing
  cmd `0x17` on a live ACL (unproven).
  **It deliberately does NOT call `BTClearActiveDevice` first** (it did in `-bl8`; the review
  removed it). Only a BTM status event can clear `bt->status`, so zeroing `a2dpId` up-front
  would stand this watchdog down (`a2dpId == 0` early-return) while leaving the scan timer
  gated shut (`status != BT_STATUS_DISCONNECTED`) in exactly the case that matters — the
  module ignoring or NAKing the disconnect. That is no audio *and* no reconnect until ignition
  off, worse than the symptom. Leaving `a2dpId` set keeps the retry eligible; on the happy path
  `bt_bm83.c:1007-1010` (`ACL_DISCO`) sets the status and calls `BTClearActiveDevice` itself.
- **Wedged-status branch** — the case that reasoning does *not* cover. It assumes the module
  either honours the disconnect or ignores it wholesale. On a *partial* teardown the module
  clears `a2dpId` itself (`A2DP_DISCO`), while `bt->status` drops to `DISCONNECTED` only when
  `hfpId`/`a2dpId`/`avrcpId` are all zero **and** a disco event lands (end of the BTM status
  switch). A lost `HFP_DISCO`/`ACL_DISCO` therefore strands the unit at "all profiles down,
  status CONNECTED" — the scan timer is gated shut and `HandlerBTDeviceLinkDisconnected` only
  sets the TEL LED. So when `a2dpId == 0 && hfpId == 0 && avrcpId == 0 &&
  status == BT_STATUS_CONNECTED` holds for `HANDLER_BT_LINK_WEDGE_TIMEOUT` (30 s), the watchdog
  forces `BTClearActiveDevice` **and** `bt->status = BT_STATUS_DISCONNECTED` by hand —
  `BTClearActiveDevice` only zeroes `activeDevice`, and ungating the scan timer is the point.
  It shares `btAvrcpHalfLinkStamp` (the branches are mutually exclusive on `a2dpId`) but uses
  the longer timeout because `LINK_BACK_ACL` sets `CONNECTED` before any profile opens.
- Stand-downs: ignition off, `btStatus == HANDLER_BT_STATUS_CONNECTING`,
  `bt->status == BT_STATUS_CONNECTING` (added by the review — a scan-timer link-back sets that
  field, while `context->btStatus` is only ever written by the UI connect path at
  `handler.c:135`), `discoverable == BT_STATE_ON`, `callStatus != BT_CALL_INACTIVE`,
  `scoStatus == SCO_OPEN`.
- Anti-thrash: `HANDLER_BT_AVRCP_MAX_RECOVERIES` (2) **per ignition cycle**, and the budget is
  restored **only** at ignition off. A device that never opens AVRCP degrades to "audio plays,
  buttons dead" instead of looping forever. In `-bl8` the budget was also restored whenever
  AVRCP came up, which meant the cap bounded a contiguous half-link episode rather than the
  drive: a phone that repeatedly dropped AVRCP earned two fresh recoveries per drop and could
  loop the link all drive. AVRCP returning now clears the debounce stamp only. A
  `#if`/`#error` in `handler_common.h` couples the cap to the 2-bit `btAvrcpRecoveries` field.
  This "spent until ignition off" rule is only defensible *because* the trigger requires
  corroboration — an earlier cut charged the budget on any AVRCP gap, so two benign closures
  early in a drive could exhaust it before the real fault appeared. Each attempt also consumes
  `btAvrcpFaultSeen`, so the second recovery must be earned by another dead press rather than
  re-firing 15 s later on no new evidence.
- Known and deliberately deferred: with `pairedDevicesCount > 1` the recovery can come back on
  a *different* phone (`handler_bt.c:190-197`). Unreachable on this single-paired unit; see the
  "Known, deferred" note under B7 in `docs/BUGS.md`.
- Breadcrumb: EEPROM `0xA9` `CONFIG_INFO_BT_AVRCP_RECOVERY_COUNTER` → `BM83 AVRCP Recoveries`
  in `GET ERR`, cleared by `RESET BT`. Saturates at `0xFE`.

## How to verify the fix

**Steps 1-3 were completed on 2026-09-05** — the unit is flashed, logging is armed and the
counters are zeroed. Pick up at step 4.

1. ~~`SET LOG BT ON`~~ (done — persists to EEPROM, survives power cycles).
2. ~~**Capture `GET ERR` first**, then `RESET BT`~~ (done — pre-flash numbers are in the
   callout at the top of this file).
3. ~~Build this branch and flash `-bl9`~~ (done — `BOOTLOADER` latch path worked headless,
   `Could not write build date` as expected, then `App Started`). `VERSION` reads
   `1.4.40-bl9`; the build date stays stale and is never proof of a flash. Quickest
   re-check that the right build is on there: `GET ERR` shows a `BM83 AVRCP Recoveries`
   line, which `-bl7` does not have.
4. Cold start the car with the phone in range; repeat over several drives.
5. **If the symptom appears as dead buttons rather than silence, press next/prev.** The
   watchdog arms on a failed transport command, not on `avrcpId` alone. The silent-car variant
   arms itself through the autoplay path, but a link that streams audio with dead buttons will
   sit untouched until something is pressed — by design. Either way the sequence to expect is
   a `BT: Music Control %02X - AVRCP link unopened` line → ~15 s → `re-driving the link`.
   Autoplay is currently **ON** on this unit (`GET BYTE 40` = `0x01`; there is no
   `SET AUTOPLAY` CLI command — it lives at EEPROM `0x40` and is set from the menu), so the
   silent-car variant self-arms. Re-check that byte if the unit is ever reconfigured.
6. **Expect an audible dropout when it fires, and do not diagnose it as a new bug.** The
   recovery deliberately tears the link down, so audio cuts and stays silent while the scan
   timer reconnects — on the order of 10-20 s (`HANDLER_INT_DEVICE_SCAN` is 5000 ms with
   every other tick eaten by the `CONNECTING` early-return, plus link-back and
   `BT_CONNECTION_TIMEOUT_MS` 15000 ms as the backpressure). **Derived from the constants,
   never measured — no drive has run this code.** If the real gap is much longer, or it
   reconnects without audio, that is a finding worth writing down here.

Two distinct passes to look for:

- **Best case:** `Music Cmd w/o AVRCP`, `Command NAKs` and `BM83 AVRCP Recoveries` all stay
  at 0 — the half-link never occurred this drive. Proves nothing about the watchdog.
- **The one that matters:** `BM83 AVRCP Recoveries` is ≥ 1 and the capture shows
  `WARNING: BT: AVRCP down with A2DP up - re-driving the link` followed by
  `BT: Device Disconnected` → link-back → `BT: ARVCP Open`, **with audio working afterwards**.
  That is the watchdog doing its job.
- **Fail:** `AVRCP Recoveries` pegged at 2 with no `ARVCP Open` — the reconnect does not bring
  AVRCP up either, which would point at blind spot 2 (the link-back profile mask) and needs the
  Microchip spec answer.

Watch for a regression too: recoveries climbing during *normal* use (audio dropping out every
~15 s) would mean `avrcpId` is going stale-zero on a healthy link *and* the driver is pressing
transport buttons into it. Two new log lines separate the causes —
`WARNING: BT: AVRCP response with no link - healing avrcpId` means the self-heal caught a
missed BTM status event (expected occasionally; frequent = the BM83 UART is dropping status
frames, which is a different bug), and `WARNING: BT: Link stuck CONNECTED with no profiles -
clearing` means the wedge branch fired. Also compare the counters: `BM83 AVRCP Recoveries`
(`0xA9`) can only ever be ≤ `BM83 Music Ctrl w/o AVRCP` (`0xA2`) now, so `0xA2` climbing with
`0xA9` at 0 means the fault is being seen but the debounce or the cap is swallowing it.

**Weak positive control on the instrumentation (2026-09-05).** Hours after the `-bl9` flash a
CarPlay head unit stopped connecting, and `-bl9` was the obvious suspect. Across the whole
failure the counters stayed flat at `Music Cmd w/o AVRCP: 7` / `NAKs: 7` / `AVRCP Recoveries: 0`
and none of the three warnings above appeared. The cause turned out to be a half-seated
connector on the CarPlay unit, disturbed during unrelated interior-panel work; reseating it
fixed it. Two things worth keeping:
- **The counters and warnings correctly read zero through a real, unrelated fault.** That is
  only weak evidence — it shows they don't fire spuriously, not that they fire when they should
  — but it is the one on-hardware signal we have until a genuine half-link occurs.
- **`LogWarning` is ungated** (`lib/log.c:230-238` — no `ConfigGetLog` check), so the absence of
  those three lines is real evidence, not a logging-configuration artifact. Worth remembering
  before dismissing a quiet capture as "logging must be off".
- Timing coincidence is not causation: check what *physically* changed before blaming the flash.

## Traps that cost time in past sessions

- **The BMBT header is not a connection signal** — fixed in `-bl6` (B12), so it is trustworthy
  again, but don't trust older notes that relied on it.
- **`GET I2S` always fails on this board.** `WM88XXInit()` is gated to `BOARD_VERSION_ONE`
  (`main.c:112-114`); HW rev 2 has no WM8804. `DeviceID: 0000` / status `-100` is expected.
  The DAC that matters is the PCM5122 (`GET DAC`, expect `Responded to Poll`).
- **`ERR_RTX` on a live in-car bus is not ambiguous** — that is B13 (fixed in `-bl5`) or open
  wiring, not noise.
- Don't conflate this with **B8** (reconnect disarmed after pairing, fixed in `-bl6`) or
  **B13**. B13's tell is `IBus TX Abandons` climbing; B7/H1's is `Music Cmd w/o AVRCP` climbing
  on a healthy bus.
