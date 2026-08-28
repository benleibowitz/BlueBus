# Handoff — B7/H1: AVRCP half-connection (A2DP up, control channel down)

**Status 2026-08-28:** recovery watchdog **implemented and built as `1.4.35-bl7`**, *not yet
flashed or verified in the car*. Read `docs/BUGS.md` B7 for the full history; this file is the
"pick it up cold" summary.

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

1. ~~**No watchdog.**~~ **FIXED in `-bl7`** — see below. (The old note that the stub ran on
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

## What shipped in `1.4.35-bl7`

`HandlerTimerBTBM83AVRCPWatchdog` (`handler/handler_bt.c`), replacing the dead
`HandlerTimerBTBM83AVRCPPlaybackState`. Registered BM83-only alongside the other BM83 timers
(`HandlerBTInit`), 1 s tick (`HANDLER_INT_BT_AVRCP_WATCHDOG`).

- Trigger: `a2dpId != 0 && avrcpId == 0` sustained for `HANDLER_BT_AVRCP_HALF_LINK_TIMEOUT`
  (15 s, debounced with a `TimerGetMillis()` stamp — AVRCP routinely lags A2DP on iOS).
- Action: `BTClearMetadata` + `BTClearActiveDevice` + `BTCommandDisconnect`. The existing scan
  timer reconnects via the normal link-back path; `BT_CONNECTION_TIMEOUT_MS` is the
  backpressure. This reuses the disconnect/reconnect primitive proven on this unit during the
  B8 work rather than re-issuing cmd `0x17` on a live ACL (unproven).
- Stand-downs: ignition off, `btStatus == HANDLER_BT_STATUS_CONNECTING`,
  `discoverable == BT_STATE_ON`, `callStatus != BT_CALL_INACTIVE`, `scoStatus == SCO_OPEN`.
- Anti-thrash: `HANDLER_BT_AVRCP_MAX_RECOVERIES` (2) **per ignition cycle**. A device that
  never opens AVRCP degrades to "audio plays, buttons dead" instead of looping forever. Budget
  restored when AVRCP comes up, or at ignition off.
- Breadcrumb: EEPROM `0xA9` `CONFIG_INFO_BT_AVRCP_RECOVERY_COUNTER` → `BM83 AVRCP Recoveries`
  in `GET ERR`, cleared by `RESET BT`. Saturates at `0xFE`.

## How to verify the fix

1. `SET LOG BT ON` (persists to EEPROM — arm before the drive).
2. **Capture `GET ERR` first**, then `RESET BT` to zero the counters.
3. Flash `-bl7` (see CLAUDE.md — `BOOTLOADER` latch path, no power-cycle needed).
4. Cold start the car with the phone in range; repeat over several drives.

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
~15 s) would mean `avrcpId` is going stale-zero on a healthy link — check whether an
`AVRCP_DISCO` is arriving without a matching reconnect.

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
