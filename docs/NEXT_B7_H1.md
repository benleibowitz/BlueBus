# Handoff — B7/H1: AVRCP half-connection (A2DP up, control channel down)

**Status 2026-08-23:** confirmed live on the user's car, **not fixed**. This is the top open
item after B13 was fixed and verified (`1.4.35-bl5`). Read `docs/BUGS.md` B7 for the full
history; this file is the "pick it up cold" summary.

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
down while A2DP is up.

Caught live in a boot capture (`SET LOG BT ON`):

```
[280] WARNING: BT: Music Control 05 - AVRCP link unopened
[288] DEBUG: BM83: TX: AA 00 03 04 00 05 F4     ← cmd 0x04 MUSIC_CONTROL, DB 0x00, action 0x05
[435] DEBUG: IBus: RX[16]: 18 0E 68 39 00 82 …  ← CDC → RAD: STAT_STOP + FUNC_NOT_PLAYING
```

Counters over a single session: `Music Cmd w/o AVRCP` 132 → 139, `Command NAKs` 144 → 150,
**last NAK always `04 -> 01`** (`BM83_CMD_MUSIC_CONTROL` refused). It self-healed once the
phone reached a multi-profile link (`BT STATUS` → link state `0x06`).

**The radio-side consequence matters as much as the BT side:** with AVRCP down, BlueBus
reports `IBUS_CDC_STAT_STOP` / `IBUS_CDC_FUNC_NOT_PLAYING` to the RAD, so the head unit stays
muted *even if A2DP audio is flowing*. That is why the failure presents as "no sound" rather
than merely "buttons dead".

## The three firmware blind spots

1. **No watchdog.** `HandlerTimerBTBM83AVRCPPlaybackState`
   (`handler/handler_bt.c:1169`) is an **empty stub** — literally
   `if (context->bt->activeDevice.avrcpId != 0) { }`. It is the intended recovery hook and
   does nothing. Its timer is `avrcpRegisterStatusNotifierTimerId`
   (registered `handler_bt.c:153`; interval juggled at `:1146`/`:1151`; reset at
   `:662`, `:795`, `:807`).
2. **AVRCP is never explicitly requested on link-back.** `lib/bt.c:194-198` asks only for
   `BM83_DATA_LINK_BACK_PROFILES_A2DP` (`0x04`) or `_A2DP_HF` (`0x06`)
   (`lib/bt/bt_bm83.h:282-284`). If AVRCP does not come up alongside A2DP, nothing ever
   opens it.
3. **Commands are fired blind.** `BM83CommandMusicControl` (`lib/bt/bt_bm83.c:306`) logs and
   counts when `avrcpId == 0` but **still sends** (deliberate, from the `-bl3` work — a missed
   BTM status event must not itself kill transport). The module then NAKs, and the NAK is now
   parsed and counted, but nothing acts on it.

`avrcpId` is set by the BTM status events `AVRCP_CONN` / `AVRCP_DISCO` in
`BM83ProcessEventBTMStatus` (`lib/bt/bt_bm83.c`, the `BM83_DATA_BTM_STATUS_AVRCP_*` cases).

## Suggested fix direction (not yet designed in detail)

Two independent halves — **the second is probably higher leverage**:

1. **Implement the watchdog.** In `HandlerTimerBTBM83AVRCPPlaybackState`: if
   `a2dpId != 0 && avrcpId == 0` persists beyond N seconds, re-drive the link (re-issue
   link-back, or disconnect/reconnect). Needs a debounce so it cannot thrash, and must not
   fire while `btStatus == HANDLER_BT_STATUS_CONNECTING`.
2. **Decouple CDC play state from AVRCP.** Consider keying the CDC status sent to the RAD on
   **A2DP** (audio actually streaming) rather than on AVRCP-derived playback state, so a dead
   control channel cannot mute the car. This turns a total failure into a degraded one
   (audio plays, buttons dead) and is the difference between "no sound" and "minor annoyance".

Also worth checking: whether the BM83 accepts an explicit AVRCP bit in the link-back profile
mask (Microchip spec question — **not answerable from this tree**, do not guess).

## How to verify a fix

1. `SET LOG BT ON` (persists to EEPROM — arm before the drive).
2. `RESET BT` to zero the counters. **Capture `GET ERR` first** — reset destroys the evidence.
3. Cold start the car with the phone in range; repeat over several drives.
4. Pass = `Music Cmd w/o AVRCP` and `Command NAKs` stop climbing, and no
   `WARNING: BT: Music Control … AVRCP link unopened` in the capture.

Counters saturate at `0xFE`, so a pegged value means "≥254", not exactly 254.

## Traps that cost time in the last session

- **The BMBT header is not a connection signal** (B12, `ui/bmbt.c:729-734`): it prints paired
  device 0's name whenever that name is non-empty and never checks connection state. "BlueBus
  says it's connected" proves nothing.
- **`GET I2S` always fails on this board.** `WM88XXInit()` is gated to `BOARD_VERSION_ONE`
  (`main.c:112-114`); HW rev 2 has no WM8804. `DeviceID: 0000` / status `-100` is expected,
  not a fault. The DAC that matters is the PCM5122 (`GET DAC`, expect `Responded to Poll`).
- **`ERR_RTX` on a live in-car bus is not ambiguous** — that is B13 or open wiring, not noise.
  (Only on a bench with no bus is it meaningless.)
- Don't conflate this with **B8** (reconnect disarmed after pairing) or **B13** (fixed). B13's
  tell is `IBus TX Abandons` climbing; B7/H1's is `Music Cmd w/o AVRCP` climbing on a
  healthy bus.
